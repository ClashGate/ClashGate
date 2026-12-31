"""Inbound protocol builders, custom-config parser, and credential rotation."""
import base64
import random
import re
import secrets
import subprocess
import sys
import uuid as uuidlib
from urllib.parse import urlsplit


def bind():
    """Copy path constants and helpers from the panel module."""
    mod = sys.modules.get("panel") or sys.modules.get("__main__")
    if mod is None:
        return
    g = globals()
    for key, val in mod.__dict__.items():
        if key.startswith("__") or key in g:
            continue
        g[key] = val


bind()


def _http_host_header(host: str) -> str:
    h = str(host or "").strip()
    if ":" in h and not (h.startswith("[") and h.endswith("]")):
        return f"[{h}]"
    return h


def x25519_pub_from_priv(priv_b64: str) -> str:
    """Derive base64url X25519 public key from a 32-byte base64url/base64 X25519 private key via openssl."""
    s = (priv_b64 or "").strip()
    if not s:
        return ""
    try:
        pad = "=" * ((4 - len(s) % 4) % 4)
        raw_priv = base64.urlsafe_b64decode(s + pad) if ("-" in s or "_" in s) else base64.b64decode(s + pad)
        if len(raw_priv) != 32:
            return s
        der_priv = bytes.fromhex("302e020100300506032b656e04220420") + raw_priv
        p = subprocess.run(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
                           input=der_priv, capture_output=True, timeout=5)
        if p.returncode == 0 and len(p.stdout) >= 32:
            return base64.urlsafe_b64encode(p.stdout[-32:]).decode().rstrip("=")
    except Exception:
        pass
    return s


def derive_vless_encryption(dec_str: str) -> str:
    """Convert server VLESS `decryption` string into client `encryption` string."""
    s = (dec_str or "").strip()
    if not s or s == "none":
        return ""
    parts = s.split(".")
    out = []
    for seg in parts:
        if re.fullmatch(r"\d+s", seg):
            out.append("0rtt")
        elif len(seg) in (43, 44) and re.fullmatch(r"[A-Za-z0-9_+=-]+", seg):
            out.append(x25519_pub_from_priv(seg))
        elif len(seg) == 86 and re.fullmatch(r"[A-Za-z0-9_-]+", seg):
            # 1.45: an ML-KEM-768 seed (64 bytes); the client needs its public key, not the seed
            try:
                out.append(mlkem768_client_from_seed(seg))
            except RuntimeError:
                out.append(seg)
        else:
            out.append(seg)
    return ".".join(out)


def extract_top_level_yaml_section(raw_yaml: str, section_key: str):
    """Extract and parse a top-level YAML section (e.g. listeners, proxies, proxy-providers)."""
    lines = []
    in_sec = False
    for raw_line in raw_yaml.splitlines():
        cleaned = strip_yaml_comment(raw_line.expandtabs(2))
        if not cleaned.strip():
            continue
        stripped = cleaned.lstrip(" ")
        indent = len(cleaned) - len(stripped)
        if not in_sec:
            if indent == 0:
                k, sep, v = split_kv(stripped)
                if sep and k == section_key:
                    in_sec = True
                    lines.append((0, stripped))
        else:
            if indent == 0 and not (stripped == "-" or stripped.startswith("- ")):
                break
            lines.append((indent, stripped))
    if not lines:
        return None
    try:
        parsed, _ = parse_yaml_lines(lines, 0, 0)
        if isinstance(parsed, dict):
            return parsed.get(section_key)
    except Exception as e:
        sys.stderr.write(f"extract_top_level_yaml_section({section_key}) warning: {e}\n")
    return None


def _first_user_creds(users_val) -> tuple:
    """Extract (username, password, uuid, flow, alterId) from a listener's `users` field (list or dict)."""
    if isinstance(users_val, list) and users_val:
        u0 = users_val[0]
        if isinstance(u0, dict):
            return (
                str(u0.get("username", "user")),
                str(u0.get("password", "")),
                str(u0.get("uuid", "")),
                str(u0.get("flow", "")),
                int(u0.get("alterId", 0) or 0),
            )
    elif isinstance(users_val, dict) and users_val:
        k, v = next(iter(users_val.items()))
        return str(k), str(v), str(k), "", 0
    return "user", "", "", "", 0


SNELL_VERSION = 6
SNELL_V6_MIN_CORE = "1.19.34"            # MetaCubeX/mihomo#3410 (Snell v6 inbound + outbound)
SNELL_V6_PSK_LEN = (12, 255)             # transport/snell/v6.go V6MinPSKLength / V6MaxPSKLength (bytes)


def new_snell_psk() -> str:
    """Random PSK: base64 of 16 random bytes = 24 ASCII bytes (within Snell v6's 12..255)."""
    return base64.b64encode(secrets.token_bytes(16)).decode()


def snell_client_from_listener(lst: dict, name: str, server: str) -> dict:
    """Client proxy matching a Snell listener (version / mode / obfs-opts mirrored as configured).

    Mihomo inbound defaults: version 4 when omitted, udp true (listener/inbound/snell.go).
    """
    ver = int(lst.get("version") or 4)
    client = {"name": name, "type": "snell", "server": server, "port": int(lst.get("port") or 0),
              "psk": str(lst.get("psk", "")), "version": ver, "udp": lst.get("udp", True) is not False}
    if ver == 6 and lst.get("mode"):
        client["mode"] = str(lst["mode"])
    obfs = lst.get("obfs-opts")
    if ver != 6 and isinstance(obfs, dict) and obfs.get("mode"):
        client["obfs-opts"] = dict(obfs)
    return client


def _sudoku_v2_keys(listener, client):
    # Unlike v1, the server keeps a private key and a credential for each user.
    def generate(command, field):
        rc, out = run([resolve_mihomo_bin(), "generate", command])
        private = re.search(r"(?m)^PrivateKey: (\S+)", out)
        public = re.search(rf"(?m)^{field}: (\S+)", out)
        if rc or not private or not public:
            raise ValueError("Sudoku v2 密钥生成失败，请升级内核至 v1.19.36 或更高版本")
        return private.group(1), public.group(1)

    server_private, server_public = generate("sudoku-v2-keypair", "PublicKey")
    user_private, credential = generate("sudoku-v2-user", "Credential")
    listener.update({"key": server_private, "users": [{"key": credential}]})
    client.update({"server-key": server_public, "key": user_private})


def listener_to_inbound(lst: dict, env: dict, existing_by_name: dict = None) -> dict:
    """Convert a Mihomo server listener dict into an inbound record with a complete client proxy dict."""
    if not isinstance(lst, dict):
        raise ValueError("Invalid listener entry")
    name = str(lst.get("name") or "").strip()
    ltype = str(lst.get("type") or "").strip().lower()
    port = int(lst.get("port") or 0)
    if not name or not ltype or not (1 <= port <= 65535):
        raise ValueError(f"Invalid listener name/type/port: {lst}")

    prev = (existing_by_name or {}).get(name)
    iid = prev["id"] if (prev and prev.get("id")) else secrets.token_hex(6)
    created = prev["created"] if (prev and prev.get("created")) else int(time.time())

    ip = env.get("SERVER_IP", "")
    domain = env.get("DOMAIN", "").removeprefix("*.") or ip
    label = name
    has_cert = bool(lst.get("certificate"))
    srv = domain if has_cert else ip
    user, pw, uid, flow, alter_id = _first_user_creds(lst.get("users"))

    if (prev and prev.get("kind") in ("vless-enc", "vless-xhttp") and prev.get("listener") == lst
            and isinstance(prev.get("client"), dict)):
        # 1.45: a node the panel made, unchanged. Its client holds what the listener cannot give back
        # (the ML-KEM client key, the CDN host), so keep it; only the server IP may have changed.
        kept = json.loads(json.dumps(prev))
        if kept["kind"] == "vless-enc":
            kept["client"]["server"] = ip
        return kept

    if ltype == "vless" and isinstance(lst.get("reality-config"), dict):
        kind = "vless-reality"
        rcfg = lst["reality-config"]
        snames = rcfg.get("server-names")
        sni = (snames[0] if isinstance(snames, list) and snames else str(rcfg.get("dest", "")).split(":")[0]).strip() or pick_reality_sni()
        sids = rcfg.get("short-id")
        sid = str(sids[0] if isinstance(sids, list) and sids else (sids or "")).strip()
        priv = str(rcfg.get("private-key") or "").strip()
        pub = ""
        if prev and isinstance(prev.get("client"), dict):
            prev_ropts = prev["client"].get("reality-opts") or {}
            if prev.get("listener", {}).get("reality-config", {}).get("private-key") == priv:
                pub = prev_ropts.get("public-key", "")
        if not pub:
            pub = x25519_pub_from_priv(priv)
        client = {
            "name": label, "type": "vless", "server": ip, "port": port,
            "uuid": uid, "tls": True, "flow": flow or "xtls-rprx-vision",
            "client-fingerprint": "safari",
        }
        if lst.get("decryption") and str(lst.get("decryption")) != "none":
            enc = ""
            if prev and isinstance(prev.get("client"), dict) and prev.get("listener", {}).get("decryption") == lst.get("decryption"):
                enc = prev["client"].get("encryption", "")
            if not enc:
                enc = derive_vless_encryption(str(lst["decryption"]))
            if enc:
                client["encryption"] = enc
        client.update({
            "reality-opts": {"public-key": pub, "short-id": sid},
            "network": "tcp", "udp": True, "servername": sni,
        })
    elif ltype == "vless":
        kind = "vless"
        client = {
            "name": label, "type": "vless", "server": srv, "port": port,
            "uuid": uid, "tls": has_cert, "udp": True,
        }
        if has_cert:
            client["servername"] = domain
            client["client-fingerprint"] = "chrome"
        if isinstance(lst.get("xhttp-config"), dict):
            xcfg = lst["xhttp-config"]
            xopts = {"path": str(xcfg.get("path", "/")), "mode": str(xcfg.get("mode", "auto"))}
            if xcfg.get("x-padding-bytes"):
                xopts["x-padding-bytes"] = str(xcfg["x-padding-bytes"])
            xhost = str(xcfg.get("host") or "").strip()
            if xhost:   # behind a CDN: the client dials the CDN host
                xopts["host"] = xhost
                client["server"] = xhost
                if has_cert:
                    client["servername"] = xhost
            client["network"] = "xhttp"
            client["xhttp-opts"] = xopts
        elif lst.get("ws-path"):
            wpath = str(lst["ws-path"])
            client["network"] = "ws"
            client["ws-opts"] = {"path": wpath, "headers": {"Host": _http_host_header(srv)}}
        elif lst.get("grpc-service-name"):
            client["network"] = "grpc"
            client["grpc-opts"] = {"grpc-service-name": str(lst["grpc-service-name"])}
        else:
            client["network"] = "tcp"
            if flow:
                client["flow"] = flow
        if lst.get("decryption") and str(lst.get("decryption")) != "none":
            enc = ""
            if prev and isinstance(prev.get("client"), dict) and prev.get("listener", {}).get("decryption") == lst.get("decryption"):
                enc = prev["client"].get("encryption", "")
            if not enc:
                enc = derive_vless_encryption(str(lst["decryption"]))
            if enc:
                client["encryption"] = enc
    elif ltype in ("shadowsocks", "ss"):
        kind = "shadowsocks"
        client = {
            "name": label, "type": "ss", "server": ip, "port": port,
            "cipher": str(lst.get("cipher", "aes-256-gcm")),
            "password": str(lst.get("password", pw)), "udp": True,
        }
    elif ltype == "hysteria2":
        kind = "hysteria2"
        alpn = lst.get("alpn") if isinstance(lst.get("alpn"), list) else ["h3"]
        client = {
            "name": label, "type": "hysteria2", "server": domain, "port": port, "fast-open": True,
            "password": str(lst.get("password") or pw), "sni": domain, "alpn": alpn,
            "udp": True,
        }
        if lst.get("obfs"):
            client["obfs"] = str(lst["obfs"])
            if lst.get("obfs-password"):
                client["obfs-password"] = str(lst["obfs-password"])
    elif ltype == "hysteria2-realm":
        kind = "hysteria2-realm"
        alpn = lst.get("alpn") if isinstance(lst.get("alpn"), list) else ["h2", "http/1.1"]
        client = {
            "name": label, "type": "hysteria2", "server": domain, "port": port, "fast-open": True,
            "password": str(lst.get("token") or pw), "sni": domain, "alpn": alpn,
            "udp": True,
        }
    elif ltype == "anytls":
        kind = "anytls"
        prev_fp = ""
        if prev and isinstance(prev.get("client"), dict):
            prev_fp = str(prev["client"].get("client-fingerprint") or "")
        fp = prev_fp if prev_fp in ANYTLS_FP_POOL else random.choice(ANYTLS_FP_POOL)
        client = {
            "name": label, "type": "anytls", "server": domain, "port": port,
            "password": str(lst.get("password") or pw), "sni": domain,
            "client-fingerprint": fp, "udp": True,
        }
    elif ltype == "vmess":
        kind = "vmess"
        client = {
            "name": label, "type": "vmess", "server": srv, "port": port,
            "uuid": uid, "alterId": alter_id, "cipher": "auto", "tls": has_cert, "udp": True,
        }
        if has_cert:
            client["servername"] = domain
            client["client-fingerprint"] = "chrome"
        if lst.get("ws-path"):
            wpath = str(lst["ws-path"])
            client["network"] = "ws"
            client["ws-opts"] = {"path": wpath, "headers": {"Host": _http_host_header(srv)}}
        elif lst.get("grpc-service-name"):
            client["network"] = "grpc"
            client["grpc-opts"] = {"grpc-service-name": str(lst["grpc-service-name"])}
    elif ltype in ("trusttunnel", "naive"):
        kind = ltype
        client = {
            "name": label, "type": kind, "server": domain,
            "port": port, "username": user, "password": pw, "sni": domain,
            "udp": True,
        }
        if kind == "naive":
            network = lst.get("network") or ["tcp"]
            client.update({"protocol": "quic" if "tcp" not in network else "https" if has_cert else "http",
                           "udp-over-tcp": True})
    elif ltype == "snell":
        kind = "snell"
        client = snell_client_from_listener(lst, label, ip)
    elif ltype == "tuic":
        kind = "tuic"
        cc = str(lst.get("congestion-controller") or "bbr")
        alpn = lst.get("alpn") if isinstance(lst.get("alpn"), list) else ["h3"]
        client = {
            "name": label, "type": "tuic", "server": domain, "port": port,
            "uuid": uid, "password": pw, "sni": domain, "alpn": alpn,
            "congestion-controller": cc, "udp-relay-mode": "native", "udp": True,
        }
    elif ltype in ("shadowquic", "shadowqiuc"):
        kind = "shadowquic"
        jls_up = lst.get("jls-upstream") if isinstance(lst.get("jls-upstream"), dict) else {}
        jls_addr = str(jls_up.get("addr") or f"{pick_reality_sni()}:443")
        jls_host = jls_addr.rsplit(":", 1)[0]
        cc = str(lst.get("congestion-controller") or "bbr")
        client = {
            "name": label, "type": "shadowquic", "server": ip, "port": port,
            "username": user, "password": pw, "sni": jls_host, "alpn": ["h3"],
            "congestion-controller": cc, "udp": True,
        }
        if lst.get("zero-rtt") is True:
            client["zero-rtt"] = True
    elif ltype == "mieru":
        kind = "mieru"
        tr = str(lst.get("transport") or "TCP").upper()
        client = {
            "name": label, "type": "mieru", "server": ip, "port": port,
            "transport": tr, "username": user, "password": pw, "udp": True,
        }
    elif ltype in ("sudoku", "soduku") and lst.get("users"):
        kind = "sudoku"
        # A listener alone cannot supply the user's private key. Never export the server key.
        old = (prev or {}).get("listener") or {}
        saved = (prev or {}).get("client") or {}
        if (not saved.get("server-key") or not saved.get("key") or not lst.get("key")
                or old.get("key") != lst["key"] or old.get("users") != lst["users"]):
            raise ValueError("Sudoku v2 requires matching client credentials")
        client = {**saved, "name": label, "server": ip, "port": port,
                  "table-type": lst.get("table-type") or "prefer_ascii"}
        for key in ("udp-mode", "padding-rate"):
            if key in lst:
                client[key] = lst[key]
            else:
                client.pop(key, None)
        mask = lst.get("httpmask")
        if isinstance(mask, dict) and not mask.get("disable") and lst.get("udp-mode") != "force":
            # The host and connection pool belong to the client, not the listener.
            client.setdefault("httpmask", {"disable": False})
        else:
            client.pop("httpmask", None)
    elif ltype in ("sudoku", "soduku"):
        kind = "sudoku"
        priv_k = str(lst.get("key", ""))
        saved = (prev or {}).get("client") or {}
        if saved.get("server-key") and (prev.get("listener") or {}).get("key") == priv_k:
            raise ValueError("Sudoku v2 requires user credentials")
        if saved.get("key") and not saved.get("server-key"):
            priv_k = saved["key"]
        client = {
            "name": label, "type": "sudoku", "server": ip, "port": port,
            "key": priv_k, "aead-method": str(lst.get("aead-method", "chacha20-poly1305")),
            "padding-min": int(lst.get("padding-min", 2)), "padding-max": int(lst.get("padding-max", 7)),
            "table-type": str(lst.get("table-type", "prefer_ascii")),
            "enable-pure-downlink": bool(lst.get("enable-pure-downlink", True)), "udp": True,
        }
    elif ltype == "trojan":
        kind = "trojan"
        client = {
            "name": label, "type": "trojan", "server": srv, "port": port,
            "password": str(lst.get("password") or pw), "sni": domain, "udp": True,
        }
        if lst.get("ws-path"):
            wpath = str(lst["ws-path"])
            client["network"] = "ws"
            client["ws-opts"] = {"path": wpath, "headers": {"Host": _http_host_header(srv)}}
        elif lst.get("grpc-service-name"):
            client["network"] = "grpc"
            client["grpc-opts"] = {"grpc-service-name": str(lst["grpc-service-name"])}
    elif ltype == "http":
        kind = "http"
        client = {
            "name": label, "type": "http", "server": srv, "port": port,
            "username": user, "password": pw, "tls": has_cert, "udp": True,
        }
        if has_cert:
            client["sni"] = domain
    elif ltype in ("socks", "socks5", "mixed"):
        kind = "mixed" if ltype == "mixed" else "socks"
        client = {
            "name": label, "type": "socks5", "server": srv, "port": port,
            "username": user, "password": pw, "tls": has_cert, "udp": True,
        }
    else:
        raise ValueError(f"Unsupported listener type: {ltype}")

    return {
        "id": iid, "kind": kind, "port": port, "name": name,
        "created": created, "listener": lst, "client": client,
    }


def parse_custom_config_state(raw_yaml: str, env: dict = None, source_inbounds=None) -> tuple:
    """Parse listeners, proxies, and proxy-providers from a full server YAML config."""
    if env is None:
        env = read_env()
    existing_by_name = {}
    for n in read_nodes():
        rc_inb = {
            "id": secrets.token_hex(6), "kind": "vless-reality", "port": n["port"],
            "name": n["name"], "created": int(time.time()),
            "listener": {"reality-config": {"private-key": n["priv"]}, "decryption": n.get("dec", "")},
            "client": reality_client(n, env),
        }
        existing_by_name[n["name"]] = rc_inb
    for i in load_inbounds():
        existing_by_name[i["name"]] = i
    for i in source_inbounds or []:
        if isinstance(i, dict) and i.get("kind") == "sudoku" and i.get("name"):
            existing_by_name[i["name"]] = i

    raw_listeners = extract_top_level_yaml_section(raw_yaml, "listeners")
    new_inbounds = []
    cluster_names = cluster_proxy_names()
    if isinstance(raw_listeners, list):
        for item in raw_listeners:
            if isinstance(item, dict) and str(item.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX):
                continue   # cluster link: managed by cluster.json, never a user node
            if isinstance(item, dict):
                try:
                    new_inbounds.append(listener_to_inbound(item, env, existing_by_name))
                except Exception as e:
                    sys.stderr.write(f"listener_to_inbound warning: {e}\n")

    raw_proxies = extract_top_level_yaml_section(raw_yaml, "proxies")
    new_proxies = []
    if isinstance(raw_proxies, list):
        for p in raw_proxies:
            if isinstance(p, dict) and p.get("name") and p.get("type"):
                if str(p["name"]) in cluster_names or is_cluster_outbound(p["name"]):
                    continue   # cluster member outbound (1.49: or a leftover one): managed by cluster.json
                node = dict(p)
                if "udp" not in node or node["udp"] is None:
                    node["udp"] = True
                new_proxies.append(node)

    raw_providers = extract_top_level_yaml_section(raw_yaml, "proxy-providers")
    new_providers = raw_providers if isinstance(raw_providers, dict) else {}
    return new_inbounds, new_proxies, new_providers


# ---------------------------------------------------------------- inbound model
SS_CIPHERS = ("aes-256-gcm", "aes-128-gcm", "chacha20-ietf-poly1305", "xchacha20-ietf-poly1305",
              "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "2022-blake3-chacha20-poly1305")
SUDOKU_AEADS = ("chacha20-poly1305", "aes-128-gcm")
SUDOKU_TABLES = ("prefer_ascii", "prefer_entropy")


def _adv_reader(form: dict, advanced: bool):
    """1.44, custom server: the options the safe defaults lock (passwords, cipher, UUID ...) may be typed
    in the add-node form (adv_* fields). Blank or not in custom mode: the default, as before."""
    def adv(key: str, check=None, err: str = "") -> str:
        v = str(form.get("adv_" + key) or "").strip() if advanced else ""
        if v and check is not None and not check(v):
            raise ValueError(err or f"参数 {key} 无效")
        return v
    return adv


def _sudoku_address(value, fallback=False):
    """HTTPMask takes an authority. Fallback takes host:port or an HTTP(S) URL."""
    if len(value) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return False
    is_url = "://" in value
    try:
        addr = urlsplit(value if is_url else "//" + value)
        if not addr.hostname or addr.username is not None or addr.netloc.endswith(":") or addr.port == 0:
            return False
        if is_url:
            return fallback and addr.scheme in ("http", "https") and not addr.fragment
        if addr.netloc != value or (fallback and addr.port is None):
            return False
        return bool(re.fullmatch(r"[a-zA-Z0-9._-]+", addr.hostname) or ":" in addr.hostname)
    except ValueError:
        return False


def _sudoku_v2_options(listener, client, form, adv):
    mask = str(form.get("sudoku_httpmask") or "0") == "1"
    force = listener["udp-mode"] == "force"
    if force and mask:
        raise ValueError("仅 QUIC 模式不支持 HTTPMask")
    conns = adv("conns", lambda v: bool(re.fullmatch(r"[0-9]{1,2}", v)) and 1 <= int(v) <= 64,
                "连接池大小应为 1 到 64 的整数")
    rate = adv("padding_rate", lambda v: bool(re.fullmatch(r"(?:0|1|0?\.[0-9]+|1\.0+)", v)),
               "填充率应在 0 到 1 之间")
    client["conns"] = int(conns) if conns else random.randint(2, 4)
    listener["padding-rate"] = client["padding-rate"] = float(rate) if rate else random.randint(1, 5) / 100
    if mask:
        host = adv("httpmask_host", _sudoku_address, "HTTPMask Host 无效，请填写域名或域名:端口")
        listener["httpmask"] = {"disable": False}
        client["httpmask"] = {"disable": False, "host": host or pick_reality_sni()}
    if not force:
        fallback = adv("fallback", lambda v: _sudoku_address(v, fallback=True),
                       "回落地址应为主机:端口或 HTTP(S) 网址")
        if fallback:
            listener["fallback"] = fallback


def _ok_secret(v: str) -> bool:
    return 1 <= len(v) <= 128 and not re.search(r"\s", v)


def _ok_user(v: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._-]{1,32}", v))


def _ok_uuid(v: str) -> bool:
    try:
        uuidlib.UUID(v)
        return True
    except ValueError:
        return False


def _ss2022_key_len(cipher: str) -> int:
    return 16 if cipher == "2022-blake3-aes-128-gcm" else 32


def build_inbound(kind: str, form: dict, env: dict, advanced: bool = False) -> dict:
    adv = _adv_reader(form, advanced)
    if kind == "shadowqiuc":
        kind = "shadowquic"
    elif kind == "soduku":
        kind = "sudoku"
    if kind not in TYPES:
        raise ValueError("未知的入站类型")
    if kind in CUSTOM_ONLY_TYPES and not advanced:
        raise ValueError("VLESS XHTTP 只在自定义服务端模式下可用（「设置」→「自定义服务端」）")
    need_cert = kind in CERT_TYPES
    # 1.45: HTTP / SOCKS5 use TLS by default when there is a certificate (else the password is sent in clear)
    tls_on = (form.get(f"{kind}_tls") or ("1" if certs_present() else "0")) == "1"
    if kind in ("http", "socks") and tls_on:
        need_cert = True
    if need_cert and not certs_present():
        raise ValueError(f"{kind} 启用 TLS 需要域名证书，未找到 {CERT}（请先在「HTTPS 证书」页申请证书）")

    # Use the same transport for port selection, listeners and subscriptions.
    transport_opts = {}
    if kind == "naive":
        protocol = (form.get("naive_protocol") or "https").strip().lower()
        if protocol not in ("https", "quic"):
            raise ValueError("传输模式无效")
        transport_opts["network"] = ["udp" if protocol == "quic" else "tcp"]
    elif kind == "sudoku":
        version = adv("version", lambda v: v in ("1", "2"), "Sudoku 版本无效") or "2"
        if version == "2":
            mode = (form.get("sudoku_udp_mode") or "on").strip().lower()
            if mode not in ("on", "off", "force"):
                raise ValueError("传输模式无效")
            transport_opts["udp-mode"] = mode

    port_s = form.get("port", "").strip()
    if port_s:
        if not port_s.isdigit() or not 1 <= int(port_s) <= 65535:
            raise ValueError("端口无效（1-65535）")
        port = int(port_s)
        if port in used_ports(env):
            raise ValueError(f"端口 {port} 已被占用")
        # Another program on this host: the apply would fail later with a bind error. Ports the
        # running core still serves (e.g. a node deleted in this draft) are free once applied.
        live_n, live_i = live_nodes_and_inbounds()
        live_ports = {int(n["port"]) for n in live_n} | {int(i["port"]) for i in live_i}
        if port not in live_ports:
            protos = tuple(spec.rsplit("/", 1)[1] for spec in sorted(ufw_specs_for_node(kind, port, transport_opts)))
            if not port_is_available(port, protos):
                raise ValueError(f"端口 {port} 已被占用")
    else:
        port = pick_port(env, kind, transport_opts)
    existing_names = {n["name"] for n in read_nodes()} | {i["name"] for i in load_inbounds()}
    name = form.get("name", "").strip()
    if not name:
        name = f"{DEFAULT_NODE_NAMES.get(kind, kind)}-{port}"
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,48}", name):
        raise ValueError("名称仅限 1-48 位字母、数字及 . _ -")
    if name in existing_names:
        raise ValueError(f"入站名称「{name}」已存在")
    ip = env.get("SERVER_IP", "")
    domain = env.get("DOMAIN", "").removeprefix("*.") or ip
    base = {"name": name, "port": port, "listen": "0.0.0.0"}
    label = name

    if kind == "vless-reality":
        sni = resolve_sni(form)
        priv = adv("reality_key", lambda v: bool(re.fullmatch(r"[A-Za-z0-9_-]{43}=?", v)),
                   "Reality 私钥格式无效（应为 43 位 base64url）")
        if priv:
            try:
                pub = x25519_pub_from_priv(priv)
            except Exception:
                raise ValueError("Reality 私钥无效") from None
        else:
            priv, pub = reality_keypair()
        uid = adv("uuid", _ok_uuid, "UUID 格式无效") or str(uuidlib.uuid4())
        sid = adv("short_id", lambda v: bool(re.fullmatch(r"(?:[0-9a-fA-F]{2}){1,8}", v)),
                  "Short ID 应为 2-16 位十六进制（偶数位）").lower() or secrets.token_hex(4)
        use_enc = adv("vless_enc") != "off"
        dec, enc = vless_x25519_keypair() if use_enc else ("", "")
        listener = {**base, "type": "vless", "udp": True,
                    "users": [{"username": "user", "uuid": uid, "flow": "xtls-rprx-vision"}],
                    **({"decryption": dec} if use_enc else {}),
                    "reality-config": {"dest": f"{sni}:443", "private-key": priv,
                                       "short-id": [sid], "server-names": [sni]}}
        client = {"name": label, "type": "vless", "server": ip, "port": port,
                  "uuid": uid, "tls": True, "flow": "xtls-rprx-vision", "client-fingerprint": "safari",
                  **({"encryption": enc} if use_enc else {}),
                  "reality-opts": {"public-key": pub, "short-id": sid},
                  "network": "tcp", "udp": True, "servername": sni}

    elif kind == "vless-enc":
        # 1.45: VLESS Encryption on plain TCP, the minimal config: one user with XTLS Vision and the
        # post-quantum decryption key. UDP rides inside the TCP stream (XUDP, the client default).
        uid = adv("uuid", _ok_uuid, "UUID 格式无效") or str(uuidlib.uuid4())
        dec, enc = vless_mlkem768_keypair()
        listener = {**base, "type": "vless",
                    "users": [{"username": "user", "uuid": uid, "flow": "xtls-rprx-vision"}],
                    "decryption": dec}
        client = {"name": label, "type": "vless", "server": ip, "port": port, "uuid": uid,
                  "flow": "xtls-rprx-vision", "encryption": enc, "udp": True}

    elif kind == "vless-xhttp":
        # 1.45 (custom server only): VLESS over XHTTP with the certificate, VLESS Encryption on top. The
        # options are plain fields; blank host = this server's domain. Fronting it with a CDN is up to the user.
        host = adv("host", lambda v: bool(_SNI_HOST.fullmatch(v.lower().rstrip("."))),
                   "Host 无效，请填写域名").lower().rstrip(".") or domain
        path = adv("path", lambda v: bool(re.fullmatch(r"/[A-Za-z0-9._~/-]{0,63}", v)),
                   "路径无效：以 / 开头，只能有字母、数字及 . _ ~ / -") or "/" + secrets.token_hex(8)
        mode = adv("mode", lambda v: v in XHTTP_MODES, "不支持的 XHTTP 模式") or "auto"
        uid = adv("uuid", _ok_uuid, "UUID 格式无效") or str(uuidlib.uuid4())
        use_enc = adv("vless_enc") != "off"
        dec, enc = vless_mlkem768_keypair() if use_enc else ("", "")
        listener = {**base, "type": "vless", "users": [{"username": "user", "uuid": uid}],
                    **({"decryption": dec} if use_enc else {}),
                    "xhttp-config": {"path": path, "host": host, "mode": mode},
                    "certificate": CERT, "private-key": KEY}
        client = {"name": label, "type": "vless", "server": host, "port": port, "uuid": uid,
                  "udp": True, "tls": True, "network": "xhttp", "servername": host,
                  "client-fingerprint": "chrome", **({"encryption": enc} if use_enc else {}),
                  "xhttp-opts": {"path": path, "host": host, "mode": mode}}

    elif kind == "shadowsocks":
        cipher = adv("cipher", lambda v: v in SS_CIPHERS, "不支持的加密方式") or "aes-256-gcm"
        if cipher.startswith("2022-"):
            # 2022 ciphers need a base64 key of the cipher's key length
            def ok_key(v, n=_ss2022_key_len(cipher)):
                try:
                    return len(base64.b64decode(v, validate=True)) == n
                except Exception:
                    return False
            pw = adv("password", ok_key, f"{cipher} 的密码必须是 {_ss2022_key_len(cipher)} 字节密钥的 base64") \
                or base64.b64encode(secrets.token_bytes(_ss2022_key_len(cipher))).decode()
        else:
            pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(16)
        listener = {"name": name, "type": "shadowsocks", "udp": True, "port": port,
                    "listen": "0.0.0.0", "password": pw, "cipher": cipher}
        client = {"name": label, "type": "ss", "server": ip, "port": port,
                  "cipher": cipher, "password": pw, "udp": True}

    elif kind == "hysteria2":
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        # 1.45: no obfuscation by default. Without it Hysteria2 is standard HTTP/3 with the real certificate
        # (Hysteria's and Mihomo's default); Salamander turns it into random UDP and drops that cover.
        use_obfs = adv("obfs", lambda v: v in ("salamander", "off"), "不支持的混淆方式") == "salamander"
        obfs_pw = (adv("obfs_password", _ok_secret, "混淆密码无效（1-128 位，不能有空格）")
                   or secrets.token_urlsafe(16)) if use_obfs else ""
        obfs = {"obfs": "salamander", "obfs-password": obfs_pw} if use_obfs else {}
        listener = {**base, "type": "hysteria2", "users": {"user": pw},
                    "certificate": CERT, "private-key": KEY, "alpn": ["h3"],
                    "ignore-client-bandwidth": False, **obfs}
        client = {"name": label, "type": "hysteria2", "server": domain, "port": port, "fast-open": True,
                  "password": pw, "sni": domain, "alpn": ["h3"], **obfs, "udp": True}

    elif kind == "snell":
        if not mihomo_supports_snell_v6():
            raise ValueError(f"Snell V6 需要 Mihomo 内核 v{SNELL_V6_MIN_CORE} 或更高版本，请先到「设置」页点「更新内核」")
        # Snell v6 (Mihomo v1.19.34+): PSK-derived traffic shaping replaces simple-obfs,
        # so no obfs-opts; mode omitted = "default" on both sides.
        psk = adv("psk", lambda v: bool(re.fullmatch(r"[A-Za-z0-9._~+/=-]{12,128}", v)),
                  "PSK 无效（12-128 位字母、数字或 base64 字符）") or new_snell_psk()
        listener = {**base, "type": "snell", "psk": psk, "version": SNELL_VERSION, "udp": True}
        client = {"name": label, "type": "snell", "server": ip, "port": port,
                  "psk": psk, "version": SNELL_VERSION, "udp": True}

    elif kind == "naive":
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or "user"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        listener = {**base, "type": "naive", "users": [{"username": user, "password": pw}],
                    "certificate": CERT, "private-key": KEY, **transport_opts}
        client = {"name": label, "type": "naive", "server": domain, "port": port,
                  "username": user, "password": pw, "sni": domain, "protocol": protocol,
                  "udp": True, "udp-over-tcp": True}

    elif kind == "trusttunnel":
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or form.get("tt_user", "").strip() or "user"
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", user):
            raise ValueError("TrustTunnel 用户名无效（1-32 位字母、数字及 . _ -）")
        cc = (form.get("tt_cc") or "bbr").strip()
        if cc not in ("bbr", "cubic"):
            cc = "bbr"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        listener = {**base, "type": "trusttunnel", "users": [{"username": user, "password": pw}],
                    "certificate": CERT, "private-key": KEY, "network": ["tcp", "udp"],
                    "congestion-controller": cc}
        client = {"name": label, "type": "trusttunnel", "server": domain,
                  "port": port, "username": user, "password": pw, "sni": domain,
                  "udp": True}

    elif kind == "http":
        raw_user = (form.get("http_user") or "").strip()
        if raw_user and not _ok_user(raw_user):
            raise ValueError("用户名无效（1-32 位字母、数字及 . _ -）")
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or raw_user or "user"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(14)
        use_tls = tls_on
        listener = {**base, "type": "http", "users": [{"username": user, "password": pw}]}
        if use_tls:
            listener["certificate"] = CERT
            listener["private-key"] = KEY
        client = {"name": label, "type": "http",
                  "server": domain if use_tls else ip, "port": port,
                  "username": user, "password": pw, "tls": use_tls, "udp": True}
        if use_tls:
            client["sni"] = domain

    elif kind == "socks":
        raw_user = (form.get("socks_user") or "").strip()
        if raw_user and not _ok_user(raw_user):
            raise ValueError("用户名无效（1-32 位字母、数字及 . _ -）")
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or raw_user or "user"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(14)
        use_tls = tls_on
        listener = {**base, "type": "socks", "udp": True, "users": [{"username": user, "password": pw}]}
        if use_tls:
            listener["certificate"] = CERT
            listener["private-key"] = KEY
        client = {"name": label, "type": "socks5",
                  "server": domain if use_tls else ip, "port": port,
                  "username": user, "password": pw, "tls": use_tls, "udp": True}

    elif kind == "anytls":
        raw_user = (form.get("anytls_user") or "").strip()
        if raw_user and not _ok_user(raw_user):
            raise ValueError("用户名无效（1-32 位字母、数字及 . _ -）")
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or raw_user or "user"
        fp = random.choice(ANYTLS_FP_POOL)
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        listener = {**base, "type": "anytls", "users": {user: pw},
                    "certificate": CERT, "private-key": KEY,
                    "padding-scheme": random_anytls_padding()}
        client = {"name": label, "type": "anytls", "server": domain, "port": port,
                  "password": pw, "sni": domain, "client-fingerprint": fp,
                  "udp": True}

    elif kind == "mieru":
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or (form.get("mieru_user") or "user").strip() or "user"
        transport = (form.get("mieru_transport") or "TCP").strip().upper()
        if transport not in ("TCP", "UDP"):
            transport = "TCP"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(16)
        listener = {**base, "type": "mieru", "transport": transport, "users": {user: pw}}
        client = {"name": label, "type": "mieru", "server": ip, "port": port,
                  "transport": transport, "username": user, "password": pw, "udp": True}

    elif kind == "sudoku":
        aead = adv("aead", lambda v: v in SUDOKU_AEADS, "不支持的 AEAD 加密") or "chacha20-poly1305"
        table = adv("table", lambda v: v in SUDOKU_TABLES, "不支持的表格类型")
        if not table:
            table = random.choice(SUDOKU_TABLES) if version == "2" else "prefer_ascii"
        listener = {**base, "type": "sudoku", "table-type": table, **transport_opts}
        client = {"name": label, "type": "sudoku", "server": ip, "port": port,
                  "table-type": table, "udp": True, **transport_opts}
        if version == "2":
            _sudoku_v2_options(listener, client, form, adv)
            _sudoku_v2_keys(listener, client)
        else:
            priv_k, pub_k = sudoku_keypair()
            legacy = {"aead-method": aead, "padding-min": 2, "padding-max": 7, "enable-pure-downlink": True}
            listener.update(legacy, key=pub_k)
            client.update(legacy, key=priv_k)

    elif kind == "tuic":
        uid = adv("uuid", _ok_uuid, "UUID 格式无效") or str(uuidlib.uuid4())
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        cc = (form.get("tuic_cc") or "bbr").strip()
        if cc not in ("bbr", "cubic", "new_reno"):
            cc = "bbr"
        udp_mode = "native"
        listener = {**base, "type": "tuic", "users": {uid: pw},
                    "certificate": CERT, "private-key": KEY,
                    "congestion-controller": cc, "alpn": ["h3"]}
        client = {"name": label, "type": "tuic", "server": domain, "port": port,
                  "uuid": uid, "password": pw, "sni": domain, "alpn": ["h3"],
                  "congestion-controller": cc, "udp-relay-mode": udp_mode, "udp": True}

    else:  # shadowquic
        user = adv("username", _ok_user, "用户名无效（1-32 位字母、数字及 . _ -）") or (form.get("sq_user") or "user").strip() or "user"
        jls_host = resolve_sni(form)
        jls_addr = f"{jls_host}:443"
        cc = "bbr"
        pw = adv("password", _ok_secret, "密码无效（1-128 位，不能有空格）") or secrets.token_urlsafe(18)
        # 1.45: no 0-RTT (replayable early data); the other options are Mihomo's defaults
        listener = {**base, "type": "shadowquic",
                    "users": [{"username": user, "password": pw}],
                    "jls-upstream": {"addr": jls_addr},
                    "congestion-controller": cc, "zero-rtt": False}
        client = {"name": label, "type": "shadowquic", "server": ip, "port": port,
                  "username": user, "password": pw, "sni": jls_host, "alpn": ["h3"],
                  "congestion-controller": cc, "udp": True}

    return {"id": secrets.token_hex(6), "kind": kind, "port": port, "name": name,
            "created": int(time.time()), "listener": listener, "client": client}


def can_reset_inbound_password(inb: dict) -> bool:
    """Return True if the inbound has rotatable credentials; False for passwordless TLS listeners."""
    kind = str(inb.get("kind", "")).lower()
    lst = inb.get("listener") if isinstance(inb.get("listener"), dict) else {}
    cli = inb.get("client") if isinstance(inb.get("client"), dict) else {}
    if kind in ("vless-reality", "vless", "vless-enc", "vless-xhttp"):
        return True
    has_tls = bool(lst.get("certificate") or cli.get("tls"))
    has_pw = bool(
        cli.get("password") or cli.get("psk") or cli.get("key") or cli.get("uuid")
        or lst.get("password") or lst.get("psk") or lst.get("key") or lst.get("token")
        or lst.get("users")
    )
    if has_tls and not has_pw:
        return False
    return has_pw


def rotate_inbound_credentials(inb: dict) -> dict:
    """Rotate credentials in-place for an inbound dict (both server listener and client proxy)."""
    updated = json.loads(json.dumps(inb))
    kind = str(updated.get("kind", "")).lower()
    lst = updated.setdefault("listener", {})
    cli = updated.setdefault("client", {})

    if kind == "vless-reality" or (kind == "vless" and isinstance(lst.get("reality-config"), dict)):
        uid = str(uuidlib.uuid4())
        priv, pub = reality_keypair()
        sid = secrets.token_hex(4)
        u_name = "user"
        if isinstance(lst.get("users"), list) and lst["users"] and isinstance(lst["users"][0], dict):
            u_name = str(lst["users"][0].get("username") or "user")
        lst["users"] = [{"username": u_name, "uuid": uid, "flow": "xtls-rprx-vision"}]
        if lst.get("decryption"):
            dec, enc = vless_x25519_keypair()
            lst["decryption"] = dec
            cli["encryption"] = enc
        rcfg = lst.setdefault("reality-config", {})
        rcfg["private-key"] = priv
        rcfg["short-id"] = [sid]
        cli["uuid"] = uid
        ropts = cli.setdefault("reality-opts", {})
        ropts["public-key"] = pub
        ropts["short-id"] = sid
    elif kind in ("vless-enc", "vless-xhttp"):
        uid = str(uuidlib.uuid4())
        if isinstance(lst.get("users"), list) and lst["users"] and isinstance(lst["users"][0], dict):
            lst["users"][0]["uuid"] = uid
        else:
            lst["users"] = [{"username": "user", "uuid": uid,
                             **({"flow": "xtls-rprx-vision"} if kind == "vless-enc" else {})}]
        if kind == "vless-enc" or lst.get("decryption"):
            dec, enc = vless_mlkem768_keypair()
            lst["decryption"] = dec
            cli["encryption"] = enc
        cli["uuid"] = uid
    elif kind == "vless":
        uid = str(uuidlib.uuid4())
        if isinstance(lst.get("users"), list) and lst["users"] and isinstance(lst["users"][0], dict):
            lst["users"][0]["uuid"] = uid
        else:
            lst["users"] = [{"username": "user", "uuid": uid}]
        if lst.get("decryption"):
            dec, enc = vless_x25519_keypair()
            lst["decryption"] = dec
            cli["encryption"] = enc
        cli["uuid"] = uid
    elif kind == "shadowsocks":
        cipher = str(lst.get("cipher") or "")
        if cipher.startswith("2022-"):
            pw = base64.b64encode(secrets.token_bytes(_ss2022_key_len(cipher))).decode()
        else:
            pw = secrets.token_urlsafe(16)
        lst["password"] = pw
        cli["password"] = pw
    elif kind == "hysteria2":
        pw = secrets.token_urlsafe(18)
        if isinstance(lst.get("users"), dict) and lst["users"]:
            u_key = next(iter(lst["users"].keys()))
            lst["users"] = {u_key: pw}
        else:
            lst["users"] = {"user": pw}
        cli["password"] = pw
        if lst.get("obfs"):   # 1.45: keep the node's choice; only a node with obfuscation gets a new obfs password
            obfs_pw = secrets.token_urlsafe(16)
            lst["obfs-password"] = obfs_pw
            cli["obfs"] = lst["obfs"]
            cli["obfs-password"] = obfs_pw
    elif kind == "hysteria2-realm":
        tok = secrets.token_hex(16)
        lst["token"] = tok
        cli["password"] = tok
    elif kind == "snell":
        psk = new_snell_psk()
        lst["psk"] = psk
        cli["psk"] = psk
    elif kind == "anytls":
        pw = secrets.token_urlsafe(18)
        u_key = "user"
        if isinstance(lst.get("users"), dict) and lst["users"]:
            u_key = next(iter(lst["users"].keys()))
        lst["users"] = {u_key: pw}
        lst["padding-scheme"] = random_anytls_padding()
        cli["password"] = pw
    elif kind == "tuic":
        uid = str(uuidlib.uuid4())
        pw = secrets.token_urlsafe(18)
        lst["users"] = {uid: pw}
        cli["uuid"] = uid
        cli["password"] = pw
    elif kind == "sudoku" and lst.get("users"):
        _sudoku_v2_keys(lst, cli)
    elif kind == "sudoku":
        priv_k, pub_k = sudoku_keypair()
        lst["key"] = pub_k
        cli["key"] = priv_k
    elif kind == "vmess":
        uid = str(uuidlib.uuid4())
        if isinstance(lst.get("users"), list) and lst["users"] and isinstance(lst["users"][0], dict):
            lst["users"][0]["uuid"] = uid
        else:
            lst["users"] = [{"username": "user", "uuid": uid, "alterId": 0}]
        cli["uuid"] = uid
    elif kind == "mieru":
        pw = secrets.token_urlsafe(16)
        u_key = str(cli.get("username") or "user")
        if isinstance(lst.get("users"), dict) and lst["users"]:
            u_key = next(iter(lst["users"].keys()))
        lst["users"] = {u_key: pw}
        cli["password"] = pw
    else:  # naive, trusttunnel, shadowquic, http, socks, mixed
        pw = secrets.token_urlsafe(18)
        u_name = str(cli.get("username") or "user")
        if isinstance(lst.get("users"), dict) and lst["users"]:
            u_key = next(iter(lst["users"].keys()))
            lst["users"] = {u_key: pw}
        else:
            if isinstance(lst.get("users"), list) and lst["users"] and isinstance(lst["users"][0], dict):
                u_name = str(lst["users"][0].get("username") or u_name)
            lst["users"] = [{"username": u_name, "password": pw}]
        cli["password"] = pw
    return updated


def render_nodes_tsv(nodes: list) -> str:
    out = []
    for n in nodes:
        dec = n.get("dec", "")
        enc = n.get("enc", "")
        if dec or enc:
            out.append(f"{n['name']}\t{n['port']}\t{n['uuid']}\t{n['priv']}\t{n['pub']}\t{n['sid']}\t{n['sni']}\t{dec}\t{enc}\n")
        else:
            out.append(f"{n['name']}\t{n['port']}\t{n['uuid']}\t{n['priv']}\t{n['pub']}\t{n['sid']}\t{n['sni']}\n")
    return "".join(out)


def render_reality(nodes: list) -> str:
    out = []
    for n in nodes:
        dec_line = f"    decryption: {n['dec']}\n" if n.get("dec") else ""
        out.append(
            f"  - name: {n['name']}\n"
            f"    type: vless\n"
            f"    udp: true\n"
            f"    port: {n['port']}\n"
            f"    listen: 0.0.0.0\n"
            f"    users:\n"
            f"      - username: user\n"
            f"        uuid: {n['uuid']}\n"
            f"        flow: xtls-rprx-vision\n"
            f"{dec_line}"
            f"    reality-config:\n"
            f"      dest: {n['sni']}:443\n"
            f"      private-key: {n['priv']}\n"
            f"      short-id:\n"
            f"        - \"{n['sid']}\"\n"   # quoted: an all-digit id like 01234567 must stay a string
            f"      server-names:\n"
            f"        - {n['sni']}\n"
        )
    return "".join(out)


def render_extra(inbounds: list) -> str:
    """Panel inbounds as multi-line YAML (1.41; one JSON object per line before)."""
    return dump_yaml_proxies([i["listener"] for i in inbounds])


def reality_client(n: dict, env: dict) -> dict:
    """Client proxy for an install-time Reality node (same fields as core.sh proxy_line)."""
    d = {
        "name": n["name"], "type": "vless",
        "server": env.get("SERVER_IP", ""), "port": n["port"], "uuid": n["uuid"], "tls": True,
        "flow": "xtls-rprx-vision", "client-fingerprint": "safari",
    }
    if n.get("enc"):
        d["encryption"] = n["enc"]
    d.update({
        "reality-opts": {"public-key": n["pub"], "short-id": n["sid"]}, "network": "tcp",
        "udp": True, "servername": n["sni"],
    })
    return d


def _rewrite_inbounds_host(path: str, old_host: str, new_host: str) -> int:
    """Update TLS inbound client/xhttp host/sni/servername/ws-Host values that matched old_host."""
    old_norm = (old_host or "").strip().lower().strip("[]").removeprefix("*.")
    new_norm = (new_host or "").strip().lower().strip("[]").removeprefix("*.")
    if not old_norm or not new_norm or old_norm == new_norm:
        return 0
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f)
    except (OSError, ValueError):
        return 0
    if not isinstance(items, list):
        return 0
    tls_types = {
        "hysteria2", "hysteria2-realm", "anytls", "tuic", "trusttunnel", "naive",
        "trojan", "vless-xhttp", "vmess", "vless", "http", "socks", "mixed",
    }
    changed = 0
    listener_changed = False
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in tls_types:
            continue
        cli = item.get("client")
        if not isinstance(cli, dict):
            continue
        is_cert_tls = (
            item.get("kind") in {"hysteria2", "hysteria2-realm", "anytls", "tuic", "trusttunnel", "naive", "trojan", "vless-xhttp"}
            or (bool(cli.get("tls")) and "reality-opts" not in cli)
        )
        if not is_cert_tls:
            continue
        hit = False
        for key in ("server", "sni", "servername"):
            val = cli.get(key)
            if isinstance(val, str) and val.strip().lower().strip("[]") == old_norm:
                cli[key] = new_norm
                hit = True
        xopts = cli.get("xhttp-opts")
        if isinstance(xopts, dict):
            xval = xopts.get("host")
            if isinstance(xval, str) and xval.strip().lower().strip("[]") == old_norm:
                xopts["host"] = new_norm
                hit = True
        lst = item.get("listener")
        if isinstance(lst, dict):
            xcfg = lst.get("xhttp-config")
            if isinstance(xcfg, dict):
                lval = xcfg.get("host")
                if isinstance(lval, str) and lval.strip().lower().strip("[]") == old_norm:
                    xcfg["host"] = new_norm
                    listener_changed = True
                    hit = True
        ws_opts = cli.get("ws-opts")
        if isinstance(ws_opts, dict):
            headers = ws_opts.get("headers")
            if isinstance(headers, dict):
                hval = headers.get("Host")
                if isinstance(hval, str) and hval.strip().lower().strip("[]") == old_norm:
                    headers["Host"] = f"[{new_norm}]" if ":" in new_norm else new_norm
                    hit = True
        if hit:
            changed += 1
    if changed:
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        if listener_changed:
            frag_path = os.path.join(os.path.dirname(path), "listeners.extra.yaml")
            if os.path.isfile(frag_path):
                try:
                    atomic_write(frag_path, render_extra(items), 0o640)
                except Exception:
                    pass
    return changed

