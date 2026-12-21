"""Versioned, separately enrolled SingGate links. No native cluster write actions."""
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import parse_qs, urlsplit

LIMIT = 32
MAX_REPLY = 256 << 10
_LOCK = threading.RLock()
_TICKETS = {}
_MEMBER_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,96}")
_KEY = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9._-]{1,48}")
_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}(?:\.[0-9]{1,6})?")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_HOST = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]{0,251}[a-zA-Z0-9])?")


def _panel():
    import panel
    return panel


def _public(raw):
    addr = ipaddress.ip_address(raw)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast and addr != ipaddress.ip_address("168.63.129.16")


def _host(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        return _public(value)
    except ValueError:
        return bool(_HOST.fullmatch(value) and "." in value and ".." not in value and
                    not value.lower().endswith((".local", ".localhost")))


def origin(value):
    if not isinstance(value, str) or len(value) > 300 or any(c in value for c in "#%?\\\r\n\t "):
        raise ValueError("origin")
    u = urlsplit(value)
    h = u.hostname or ""
    port = u.port or 443
    if u.scheme != "https" or u.username is not None or u.path not in ("", "/") or not _host(h) or not 1 <= port <= 65535 or u.netloc.endswith(":"):
        raise ValueError("origin")
    try:
        ip = ipaddress.ip_address(h)
        h = str(ip.ipv4_mapped or ip) if isinstance(ip, ipaddress.IPv6Address) else str(ip)
    except ValueError:
        h = h.lower()
    return "https://" + (f"[{h}]" if ":" in h else h) + (f":{port}" if port != 443 else "")


def _path():
    return os.path.join(_panel().CS_ROOT, "bridge.json")


def _links():
    try:
        with open(_path(), encoding="utf-8") as f:
            result = json.loads(f.read(65537))
    except FileNotFoundError:
        return {}
    if not isinstance(result, dict) or len(result) > LIMIT:
        raise ValueError("links")
    return result


def bridge_has_link(peer):
    try:
        with _LOCK:
            return peer in _links()
    except (OSError, ValueError):
        return False


class _PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        own = urlsplit(origin(_panel().local_cluster_url())).hostname
        if self.host == own:
            raise OSError("self")
        current = {x[4][0] for x in socket.getaddrinfo(own, 443, type=socket.SOCK_STREAM)}
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not addresses or not current or any(not _public(a[4][0]) or a[4][0] in current for a in addresses):
            raise OSError("destination")
        # Connect to the checked address, but authenticate the original DNS name.
        af, st, proto, _, address = addresses[0]
        sock = socket.socket(af, st, proto)
        try:
            sock.settimeout(5)
            sock.connect(address)
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def call_peer(peer, key, action, member=""):
    u = urlsplit(peer)
    connection = _PinnedHTTPS(u.hostname, u.port or 443, timeout=5, context=ssl.create_default_context())
    try:
        headers = {
            "Authorization": "Bearer " + key, "X-Bridge-Product": "clashgate",
            "X-Bridge-Origin": origin(_panel().local_cluster_url()), "Accept": "application/json",
        }
        if member:
            headers["X-Bridge-Member"] = member
        connection.request("POST", "/api/bridge/v1/" + action, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("remote")
        data = response.read(MAX_REPLY + 1)
        if len(data) > MAX_REPLY:
            raise ValueError("response")
        obj = json.loads(data)
        if not isinstance(obj, dict) or obj.get("product") != "singgate" or not _VERSION.fullmatch(str(obj.get("version",""))):
            raise ValueError("response")
        return obj
    finally:
        connection.close()


def mh_proxy(n):
    """Strict conversion from the v1 common subset; nothing else is forwarded."""
    if not isinstance(n, dict):
        return None
    name, kind, server, port, password = (n.get(k) for k in ("name", "kind", "server", "port", "password"))
    if not _NAME.fullmatch(str(name or "")) or not _host(server) or type(port) is not int or not 1 <= port <= 65535:
        return None
    if not isinstance(password, str) or not 1 <= len(password.encode()) <= 256 or any(x in password for x in "\r\n\x00"):
        return None
    out = {"name": name, "type": kind, "server": server, "port": port, "password": password, "udp": True}
    if kind == "shadowsocks":
        if any(n.get(k) for k in ("sni", "uuid", "cc")):
            return None
        return {**out, "type": "ss", "cipher": "aes-256-gcm"}
    if kind not in ("hysteria2", "tuic", "anytls") or not _host(n.get("sni")):
        return None
    out["sni"] = n["sni"]
    if kind != "anytls":
        out["alpn"] = ["h3"]
    if kind == "tuic":
        if not _UUID.fullmatch(str(n.get("uuid", ""))) or n.get("cc") not in ("bbr", "cubic", "new_reno"):
            return None
        out.update({"uuid": n["uuid"], "congestion-controller": n["cc"], "udp-relay-mode": "native"})
    elif n.get("uuid") or n.get("cc"):
        return None
    return out


def neutral(row):
    name, kind = row["name"], row["kind"]
    bare = {"name": name, "kind": kind}
    cli = row.get("client") or {}
    types = {"shadowsocks":"ss","hysteria2":"hysteria2","anytls":"anytls","tuic":"tuic"}
    if kind not in types or cli.get("type") != types[kind] or row.get("pending_reload") or row.get("pending_delete"):
        return bare
    if cli.get("obfs") or cli.get("plugin") or cli.get("skip-cert-verify"):
        return bare
    if kind == "shadowsocks" and cli.get("cipher") != "aes-256-gcm":
        return bare
    if kind in ("hysteria2","tuic") and cli.get("alpn") not in (None, ["h3"]):
        return bare
    if kind == "tuic" and (cli.get("udp-relay-mode") not in (None,"native") or cli.get("reduce-rtt")):
        return bare
    obj = {**bare, **{k:cli[k] for k in ("server","port","password","sni","uuid") if k in cli}}
    if kind == "tuic":
        obj["cc"] = cli.get("congestion-controller") or "bbr"
    return obj if mh_proxy(obj) else bare


def _reply(h, status, data):
    return h.send(status, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8", {"Cache-Control":"no-store"})


def _revoke(cg, peer):
    with cg._SESSION_LOCK:
        for tok, entry in list(cg.Panel.sessions.items()):
            if entry.get("bridge_peer") == peer:
                cg.Panel.sessions.pop(tok, None)
        cg._save_sessions_file(cg.Panel.sessions)


def _native_links():
    links = {}
    for row in _panel().load_cluster()["links"][:LIMIT]:
        try:
            links[origin(row.get("url"))] = row
        except ValueError:
            continue
    return links


def _native_login(supplied):
    target = origin(supplied)
    row = _native_links().get(target)
    if target != supplied or not row:
        raise ValueError("not a native member")
    result = _panel().cluster_call(row, "/api/cluster/sso", {}, timeout=6)
    token = result.get("token", "")
    current = _native_links().get(target)
    if not isinstance(token, str) or not _MEMBER_TOKEN.fullmatch(token) or not current or current.get("key") != row.get("key"):
        raise ValueError("bad member result")
    return target + "/cluster-login?token=" + token


def _valid_member_url(url, target):
    prefix = target + "/cluster-login?token="
    return isinstance(url,str) and url.startswith(prefix) and _MEMBER_TOKEN.fullmatch(url[len(prefix):])


class BridgeRoutesMixin:
    def do_bridge_peer(self, action):
        auth = self.headers.get("Authorization","")
        peer = self.headers.get("X-Bridge-Origin", "")
        fail = lambda: _reply(self,403,{"ok":False})
        if (not self.is_https() or urlsplit(self.path).query or action not in ("snapshot","sso","members","member-sso") or
                self.headers.get("X-Bridge-Product") != "singgate" or not auth.startswith("Bearer ") or not _KEY.fullmatch(auth[7:])):
            return fail()
        cg = _panel()
        try:
            with _LOCK:
                key = _links().get(peer,"")
                if not hmac.compare_digest(key,auth[7:]):
                    return fail()
                if action == "sso":
                    now = time.monotonic()
                    for item in list(_TICKETS):
                        if _TICKETS[item][1] <= now:
                            _TICKETS.pop(item)
                    if len(_TICKETS) >= LIMIT * 2:
                        return fail()
                    ticket = secrets.token_hex(32)
                    _TICKETS[ticket] = (peer,now+30)
                    return _reply(self,200,{"product":"clashgate","version":cg.VERSION,"token":ticket})
            nodes = []
            data = {"product":"clashgate","version":cg.VERSION}
            if action == "member-sso":
                data["url"] = _native_login(self.headers.get("X-Bridge-Member",""))
            else:
                if action == "snapshot":
                    with cg.LOCK:
                        rows = self._local_inbounds_summary()
                        # Do not publish draft-only listeners or credentials.
                        nodes = [neutral(n) for n in rows if not n.get("pending_reload") and not n.get("pending_delete")]
                data.update({"nodes":nodes,"members":list(_native_links())})
            with _LOCK:
                still = hmac.compare_digest(_links().get(peer,""),key)
            if not still or len(nodes)>256 or len(json.dumps(data).encode())>MAX_REPLY:
                return fail()
            return _reply(self,200,data)
        except (OSError, ValueError, TypeError, cg.ClusterError):
            return fail()

    def do_bridge_login(self):
        q = parse_qs(urlsplit(self.path).query)
        token = (q.get("token") or [""])[0]
        if not self.is_https() or set(q)!={"token"} or not _KEY.fullmatch(token):
            return self.redirect("/login")
        cg = _panel()
        current, sess = self.session()
        with _LOCK:
            entry = _TICKETS.pop(token,None)
            if not entry or time.monotonic() >= entry[1] or not bridge_has_link(entry[0]):
                return self.redirect("/login")
            if sess and not sess.get("bridge_peer") and not sess.get("cluster_peer"):
                return self.redirect("/")
            if current:
                cg.forget_session(current)
            t = secrets.token_urlsafe(32)
            cg.remember_session(t,{"csrf":secrets.token_urlsafe(24),"exp":time.time()+cg.SESSION_TTL,"bridge_peer":entry[0]})
            return self.redirect("/",self._session_cookie(t))

    def do_bridge_manage(self,sess,form):
        cg = _panel()
        fail = lambda: _reply(self,400,{"ok":False})
        if not self.is_https():
            return fail()
        action = form.get("action","")
        if action != "list" and (sess.get("bridge_peer") or sess.get("cluster_peer")):
            return fail()   # A linked session cannot relay sign-in or enroll another peer.
        try:
            own = origin(cg.local_cluster_url())
            with _LOCK:
                links = _links()
                if action == "list":
                    return _reply(self,200,{"ok":True,"links":list(links)})
                peer = origin(form.get("origin",""))
                if peer == own:
                    return fail()
                key = links.get(peer,"")
                if action in ("save","remove"):
                    if action == "save":
                        new = form.get("key","")
                        if not _KEY.fullmatch(new) or peer not in links and len(links)>=LIMIT or any(p!=peer and hmac.compare_digest(v,new) for p,v in links.items()):
                            return fail()
                        links[peer] = new
                    elif peer not in links:
                        return fail()
                    else:
                        links.pop(peer)
                    cg.atomic_write(_path(),json.dumps(links),0o600)
                    for item,v in list(_TICKETS.items()):
                        if v[0] == peer:
                            _TICKETS.pop(item)
                    _revoke(cg,peer)
            if action == "remove":
                cg._prune_cluster_client_nodes(instances={_source(peer)})
            if action in ("save","remove"):
                return _reply(self,200,{"ok":True,"links":list(links)})
            if not key:
                return fail()
            if action == "unimport":
                _import(peer,key,form.get("name",""),None)
                return _reply(self,200,{"ok":True})
            if action not in ("open","read","import","members","open-member"):
                return fail()
            if action == "open-member":
                target = origin(form.get("member",""))
                if target in (peer,own):
                    return fail()
                body = call_peer(peer,key,"member-sso",target)
            else:
                body = call_peer(peer,key,{"open":"sso","members":"members"}.get(action,"snapshot"))
            with _LOCK:
                if not hmac.compare_digest(_links().get(peer,""),key):
                    return fail()
            if action == "open-member":
                url = body.get("url")
                if not _valid_member_url(url,target):
                    return fail()
                return _reply(self,200,{"ok":True,"url":url})
            if action == "open":
                t = body.get("token","")
                if not _KEY.fullmatch(t):
                    return fail()
                return _reply(self,200,{"ok":True,"url":peer+"/bridge/v1/login?token="+t})
            rows = body.get("nodes")
            raw_members = body.get("members")
            if not isinstance(rows,list) or len(rows)>256 or not isinstance(raw_members,list) or len(raw_members)>LIMIT:
                return fail()
            members, views, proxies = [], [], {}
            for n in rows:
                if not isinstance(n,dict) or not isinstance(n.get("name"),str) or not n["name"] or len(n["name"].encode()) > 256 or any(c in n["name"] for c in "\r\n\x00") or n["name"] in proxies:
                    return fail()
                proxy = mh_proxy(n)
                proxies[n["name"]] = proxy
                views.append({"name":n["name"],"kind":str(n.get("kind",""))[:32],"compatible":proxy is not None})
            for raw in raw_members:
                try:
                    m = origin(raw)
                    if m not in (peer,own) and m not in members:
                        members.append(m)
                except ValueError:
                    continue
            if action == "import":
                name = form.get("name","")
                if not proxies.get(name):
                    return fail()
                _import(peer,key,name,proxies[name])
            return _reply(self,200,{"ok":True,"nodes":views,"members":members,"version":body["version"]})
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            return fail()


def _source(peer):
    return "bridge:" + peer


def _import(peer,key,name,proxy):
    cg = _panel()
    if not _NAME.fullmatch(name):
        raise ValueError("name")
    with _LOCK:
        if not hmac.compare_digest(_links().get(peer,""),key):
            raise ValueError("peer changed")
        with cg.LOCK:
            cur = cg.load_client_routing().get("cluster_nodes") or []
            ident = _source(peer)
            cur = [x for x in cur if (x.get("instance"),x.get("node_key")) != (ident,name)]
            if proxy:
                if sum(x.get("instance","").startswith("bridge:") for x in cur) >= 128:
                    raise ValueError("limit")
                host = urlsplit(peer).hostname
                cur.append({"id":ident+"#"+name,"instance":ident,"node_key":name,"node_name":name,
                            "member_name":host,"name":host+"-"+name,"client":proxy,"kind":proxy["type"],"kind_label":proxy["type"]})
            cg.save_client_routing(cluster_nodes=cur)
            cg.sync_client_files(live=True)
