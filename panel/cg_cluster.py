"""Cluster protocol between panels. Moved out of panel.py unchanged."""
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid as uuidlib
from urllib.parse import urlparse


from cg_cluster_nodes import mixed_client, validate_snapshot


def bind():
    """Pull path constants and helpers from the loaded panel module.

    Called once panel.py has finished defining them. Running `python3 panel.py`
    aliases that module as `panel`, so this sees the same objects.
    """
    mod = sys.modules.get("panel") or sys.modules.get("__main__")
    g = globals()
    for key, val in mod.__dict__.items():
        if key.startswith("__") or key in g:
            continue
        g[key] = val


# ---------------------------------------------------------------- cluster (1.14)
# Panels that know each other form one cluster. Every pair of panels in the cluster has one *link*.
# Since 1.42 each panel runs ONE cluster inbound (`cg-cluster-in`, one port, VLESS with post-quantum
# VLESS Encryption mlkem768x25519plus) for all members; every member is one user (its own UUID) in it.
# Each side has an outbound to the other side's cluster inbound, named after the other side's local node name
# plus CLUSTER_OUTBOUND_SUFFIX (1.49).
# Adding a member adds a user, removing one deletes that user: the port and the keys never change.
# Links made before 1.42 had a dedicated inbound each (link["in"] has a port); they keep it until
# cluster_migrate_links moves them over (the member must be 1.42 too). Links live in cluster.json and their own fragments, never in inbounds.json /
# proxies.json, so they stay out of the node list, the outbound list and the client subscription.
# Changes are applied to the running core right away (the other side has nobody to click "reload").
#
# Pairing: the user adds one panel with its password; after that the panel that did the work brings
# the cluster to a full mesh with the links it already has (a member that knows both sides vouches
# with a one-time ticket, so no further passwords are needed). Requests between panels are HTTPS with
# normal certificate verification, and each side checks that the other's announced panel URL really
# reaches it (hello + instance id) before it writes an outbound for it.
CLUSTER_ANYTLS = 1
CLUSTER_ANYTLS_LISTENER = "cg-cluster-anytls"
CLUSTER_PROTOCOL = 2          # 2: two-way links and full mesh (1 was the one-way pre-release)
CLUSTER_MIN_VERSION = "1.15"
CLUSTER_LISTENER_PREFIX = "cg-cluster-"
CLUSTER_SHARED_LISTENER = CLUSTER_LISTENER_PREFIX + "in"   # the one inbound for every member (1.42)
# 1.49: every member outbound is named "<member name>|Cluster", so cluster entries are known by name alone:
# a name with this suffix belongs to the cluster (never to the user), and one that is not a current
# member is a leftover the panel removes. The member list keeps showing the plain name.
CLUSTER_OUTBOUND_SUFFIX = "|Cluster"


def cluster_outbound_name(name: str) -> str:
    return f"{name}{CLUSTER_OUTBOUND_SUFFIX}"


def is_cluster_outbound(name) -> bool:
    return str(name or "").endswith(CLUSTER_OUTBOUND_SUFFIX)


CLUSTER_FLOW = "xtls-rprx-vision"
CLUSTER_TICKET_TTL = 300
CLUSTER_TOMBSTONE_TTL = 30 * 86400
CLUSTER_SSO_TTL = 60
_CLUSTER_OP_LOCK = threading.Lock()   # one user-started cluster job at a time (never held with LOCK while waiting on a remote)
_CLUSTER_TICKETS = {}                 # sha256(ticket) -> (instance allowed to join, expiry, sponsor); in memory only
_CLUSTER_TICKETS_LOCK = threading.Lock()
_CLUSTER_SSO_TOKENS = {}              # sha256(token) -> (peer_instance, expiry); single-use in memory only
_CLUSTER_SSO_LOCK = threading.Lock()
_CLUSTER_MEMBERS_CACHE = {"path": "", "sig": None, "instances": frozenset()}
_CLUSTER_MEMBERS_CACHE_LOCK = threading.Lock()
_CLUSTER_PORT_HOLD = set()            # kept for callers; the shared inbound's port is saved at once (1.42)
_INSTANCE_CACHE = {"path": "", "id": ""}
_INSTANCE_CACHE_LOCK = threading.Lock()
_INST_RE = re.compile(r"[0-9a-f]{32}")
_ENC_RE = re.compile(r"mlkem768x25519plus\.[A-Za-z0-9._=-]+")


def load_cluster(*, strict=False) -> dict:
    # names_v 2 (1.49): member outbounds carry CLUSTER_OUTBOUND_SUFFIX. A cluster.json written before
    # has none (1) until refresh_cluster_fragments renames them once.
    out = {"instance": "", "links": [], "pending": [], "removed": {}, "inbound": None, "names_v": 2}
    try:
        with open(CLUSTER_JSON) as f:
            raw = json.load(f)
        if strict and (not isinstance(raw, dict) or not isinstance(raw.get("links"), list)):
            raise ClusterError("集群配置无法读取，已停止清理")
        if isinstance(raw, dict):
            out["instance"] = str(raw.get("instance") or "")
            out["links"] = [l for l in (raw.get("links") or []) if isinstance(l, dict) and l.get("id")
                            and isinstance(l.get("in"), dict) and isinstance(l.get("out"), dict)]
            if strict and len(out["links"]) != len(raw["links"]):
                raise ClusterError("集群配置无法读取，已停止清理")
            out["pending"] = [p for p in (raw.get("pending") or []) if isinstance(p, dict)]
            # nothing to rename when there are no links
            out["names_v"] = 2 if raw.get("names_v") == 2 or not out["links"] else 1
            _prune_pending(out)
            inb = raw.get("inbound")
            if (isinstance(inb, dict) and isinstance(inb.get("port"), int) and 1 <= inb["port"] <= 65535
                    and _ENC_RE.fullmatch(str(inb.get("decryption") or "")) and _ENC_RE.fullmatch(str(inb.get("encryption") or ""))):
                out["inbound"] = {k: inb[k] for k in ("port", "decryption", "encryption")}
            port = raw.get("anytls_port")
            if isinstance(port, int) and 1 <= port <= 65535:
                out["anytls_port"] = port
            now = time.time()
            out["removed"] = {k: v for k, v in (raw.get("removed") or {}).items()
                              if _INST_RE.fullmatch(str(k)) and isinstance(v, (int, float)) and now - v < CLUSTER_TOMBSTONE_TTL}
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as e:
        if strict:
            raise ClusterError("集群配置无法读取，已停止清理") from e
        sys.stderr.write(f"cluster.json unreadable: {e}\n")
    return out


def _prune_pending(st: dict):
    """A pending-link entry is a panel our members know but we could not link with yet. It goes away with
    the members that told us about it (`via`): once they are all removed it is no cluster of ours."""
    links = {l.get("instance") for l in st["links"]}
    keep = []
    for p in st["pending"]:
        via = p.get("via")
        if not links or p.get("instance") in links:
            continue
        if isinstance(via, list) and not links.intersection(via):
            continue
        keep.append(p)
    st["pending"] = keep


def cluster_pending_id(p: dict) -> str:
    """Id of a pending-link entry for the page (not the panel's instance id itself)."""
    return hashlib.sha256(("pending:" + str(p.get("instance") or "")).encode()).hexdigest()[:12]


def _reset_cluster_cache():
    with _INSTANCE_CACHE_LOCK:
        _INSTANCE_CACHE["path"] = ""
        _INSTANCE_CACHE["id"] = ""
    with _CLUSTER_MEMBERS_CACHE_LOCK:
        _CLUSTER_MEMBERS_CACHE["path"] = ""
        _CLUSTER_MEMBERS_CACHE["sig"] = None
        _CLUSTER_MEMBERS_CACHE["instances"] = frozenset()


def cluster_has_instance(instance: str) -> bool:
    """Fast mtime-cached check whether `instance` is currently a linked cluster member on disk."""
    inst = str(instance or "")
    if not _INST_RE.fullmatch(inst):
        return False
    try:
        st = os.stat(CLUSTER_JSON)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        with _CLUSTER_MEMBERS_CACHE_LOCK:
            _CLUSTER_MEMBERS_CACHE.update(path=CLUSTER_JSON, sig=None, instances=frozenset())
        return False
    with _CLUSTER_MEMBERS_CACHE_LOCK:
        if _CLUSTER_MEMBERS_CACHE["path"] == CLUSTER_JSON and _CLUSTER_MEMBERS_CACHE["sig"] == sig:
            return inst in _CLUSTER_MEMBERS_CACHE["instances"]
    try:
        with open(CLUSTER_JSON) as f:
            raw = json.load(f)
        links = raw.get("links") if isinstance(raw, dict) else []
        insts = frozenset(
            str(l.get("instance")) for l in (links or [])
            if isinstance(l, dict) and l.get("instance")
        )
    except Exception:
        insts = frozenset()
    with _CLUSTER_MEMBERS_CACHE_LOCK:
        _CLUSTER_MEMBERS_CACHE.update(path=CLUSTER_JSON, sig=sig, instances=insts)
    return inst in insts


def cluster_issue_sso_token(peer_instance: str) -> str:
    """Issue a short-lived single-use login token for an authenticated cluster peer."""
    if not _INST_RE.fullmatch(str(peer_instance or "")):
        raise ClusterError("集群请求参数无效")
    now = time.time()
    tok = secrets.token_urlsafe(32)
    th = hashlib.sha256(tok.encode()).hexdigest()
    with _CLUSTER_SSO_LOCK:
        for k in [k for k, v in _CLUSTER_SSO_TOKENS.items() if v[1] <= now]:
            _CLUSTER_SSO_TOKENS.pop(k, None)
        if len(_CLUSTER_SSO_TOKENS) >= 64:
            raise ClusterError("尝试次数过多，请稍后再试")
        _CLUSTER_SSO_TOKENS[th] = (peer_instance, now + CLUSTER_SSO_TTL)
    return tok


def cluster_consume_sso_token(token: str) -> str:
    """Consume a single-use SSO token and return the peer instance id, or '' if invalid/left cluster."""
    tok = str(token or "").strip()
    if not tok or len(tok) > 128:
        return ""
    th = hashlib.sha256(tok.encode()).hexdigest()
    now = time.time()
    with _CLUSTER_SSO_LOCK:
        for k in [k for k, v in _CLUSTER_SSO_TOKENS.items() if v[1] <= now]:
            _CLUSTER_SSO_TOKENS.pop(k, None)
        entry = _CLUSTER_SSO_TOKENS.pop(th, None)
    if not entry:
        return ""
    peer, exp = entry
    if exp <= now or not cluster_has_instance(peer):
        return ""
    return peer


def cluster_revoke_sso_tokens(instances: set = None):
    """Discard pending unused SSO tokens for removed/departed cluster peers."""
    with _CLUSTER_SSO_LOCK:
        for k in [
            k for k, v in _CLUSTER_SSO_TOKENS.items()
            if instances is None or v[0] in instances
        ]:
            _CLUSTER_SSO_TOKENS.pop(k, None)


def cluster_instance_id() -> str:
    """Random id of this panel, so a panel can recognise itself and a re-join replaces the old link."""
    with _INSTANCE_CACHE_LOCK:
        if _INSTANCE_CACHE["path"] == CLUSTER_JSON and _INST_RE.fullmatch(_INSTANCE_CACHE["id"]):
            return _INSTANCE_CACHE["id"]
    with LOCK:
        st = load_cluster()
        if not _INST_RE.fullmatch(st["instance"]):
            st["instance"] = secrets.token_hex(16)
            save_cluster(st)
        inst = st["instance"]
    with _INSTANCE_CACHE_LOCK:
        _INSTANCE_CACHE["path"] = CLUSTER_JSON
        _INSTANCE_CACHE["id"] = inst
    return inst


def cluster_proxy_from_link(l: dict) -> dict:
    """Outbound to the other panel (Mihomo docs: config/proxies/vless, `encryption`)."""
    out = l.get("out") or {}
    if l.get("product") == "singgate":
        return {"name": cluster_outbound_name(l["name"]), "type": "anytls",
                "server": out["server"], "port": int(out["port"]), "password": out["password"],
                "sni": out["server"], "udp": True, "skip-cert-verify": False}
    return {
        "name": cluster_outbound_name(str(l.get("name") or "")),
        "type": "vless",
        "server": str(out.get("server") or ""),
        "port": int(out.get("port") or 0),
        "uuid": str(out.get("uuid") or ""),
        "flow": CLUSTER_FLOW,
        "packet-encoding": "xudp",
        "encryption": str(out.get("encryption") or ""),
        "network": "tcp",
        "udp": True,
    }


def _link_legacy(l: dict) -> bool:
    """A link made before 1.42: it has its own inbound (port + keys) instead of a user in the shared one."""
    return l.get("product") != "singgate" and "port" in (l.get("in") or {})


def cluster_listeners(st: dict) -> list:
    """The cluster inbounds of this panel: the shared one with a user per member (1.42), plus the
    dedicated inbound of every link not moved yet."""
    out = []
    users = [{"username": str(l["id"]), "uuid": str(l["in"]["uuid"]), "flow": CLUSTER_FLOW}
             for l in st.get("links") or [] if l.get("product") != "singgate" and not _link_legacy(l) and (l.get("in") or {}).get("uuid")]
    inb = st.get("inbound")
    if users and inb:
        out.append({"name": CLUSTER_SHARED_LISTENER, "type": "vless", "port": int(inb["port"]), "listen": "0.0.0.0",
                    "users": users, "decryption": str(inb["decryption"]),
                    "proxy": "DIRECT"})   # exits only, see cluster_listener_from_link
    # 1.75: SingGate peers no longer build cross-product AnyTLS mesh relays; each product keeps its own native mesh.
    out += [cluster_listener_from_link(l) for l in st.get("links") or [] if _link_legacy(l)]
    return out


def cluster_listener_from_link(l: dict) -> dict:
    """Dedicated inbound of a link made before 1.42 (Mihomo docs: config/inbound/listeners/vless, `decryption`)."""
    inb = l.get("in") or {}
    return {
        "name": CLUSTER_LISTENER_PREFIX + str(l["id"]),
        "type": "vless",
        "port": int(inb["port"]),
        "listen": "0.0.0.0",
        "users": [{"username": "cluster", "uuid": str(inb["uuid"]), "flow": CLUSTER_FLOW}],
        "decryption": str(inb["decryption"]),
        # A member is an exit, never a relay: traffic from another panel leaves here directly instead of
        # following this server's rules, so a selection (Zashboard) that points back can never loop.
        # (Mihomo's own loopback detector only catches a core dialing itself, not A -> B -> A.)
        "proxy": "DIRECT",
    }


def render_cluster_proxies(st: dict) -> str:
    """Member outbounds as multi-line YAML (1.41; one JSON object per line before)."""
    return dump_yaml_proxies([cluster_proxy_from_link(l) for l in st.get("links") or []
                              if l.get("product") != "singgate"])


def render_cluster_listeners(st: dict) -> str:
    return dump_yaml_proxies(cluster_listeners(st))


def _frag_items(text: str) -> list:
    """The entries of a list fragment (`  - ...` lines, either format) as parsed dicts."""
    v = extract_top_level_yaml_section("x:\n" + (text or ""), "x")
    return v if isinstance(v, list) else []


def _conf_cluster_entries(raw: str) -> tuple:
    """(cluster listeners, member outbounds) as written in a full config, in file order. 1.49: every
    "|Cluster" outbound counts, so one of a former member makes the config differ from cluster.json."""
    names = cluster_proxy_names()
    lst = extract_top_level_yaml_section(raw, "listeners")
    prox = extract_top_level_yaml_section(raw, "proxies")
    return ([x for x in (lst if isinstance(lst, list) else [])
             if isinstance(x, dict) and str(x.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX)],
            [p for p in (prox if isinstance(prox, list) else [])
             if isinstance(p, dict) and (str(p.get("name") or "") in names or is_cluster_outbound(p.get("name")))])


def save_cluster(st: dict):
    """cluster.json (0600: holds link keys) plus both fragments; does not touch the running core."""
    data = {"instance": st.get("instance") or "", "links": st.get("links") or [],
            "pending": st.get("pending") or [], "removed": st.get("removed") or {}}
    if st.get("inbound"):
        data["inbound"] = st["inbound"]
    if st.get("anytls_port"):
        data["anytls_port"] = st["anytls_port"]
    data["names_v"] = 2 if st.get("names_v", 2) == 2 else 1
    atomic_write(CLUSTER_JSON, json.dumps(data, indent=2, ensure_ascii=False) + "\n", 0o600)
    atomic_write(FRAG_CLUSTER_PROXIES, render_cluster_proxies(data), 0o640)
    atomic_write(FRAG_CLUSTER_LISTENERS, render_cluster_listeners(data), 0o640)
    with _INSTANCE_CACHE_LOCK:
        if _INST_RE.fullmatch(data["instance"]):
            _INSTANCE_CACHE["path"] = CLUSTER_JSON
            _INSTANCE_CACHE["id"] = data["instance"]
        else:
            _INSTANCE_CACHE["path"] = ""
            _INSTANCE_CACHE["id"] = ""
    with _CLUSTER_MEMBERS_CACHE_LOCK:
        _CLUSTER_MEMBERS_CACHE["path"] = ""
        _CLUSTER_MEMBERS_CACHE["sig"] = None
        _CLUSTER_MEMBERS_CACHE["instances"] = frozenset()


def _read_frag(path: str, files: dict = None) -> str:
    if files is not None and path in files:
        return files[path] or ""
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def cluster_proxy_names(st: dict = None) -> set:
    """The member outbound names ("<name>|Cluster") of the current links."""
    return {cluster_outbound_name(str(l.get("name") or "")) for l in (st or load_cluster())["links"]
            if l.get("product") != "singgate"}


def cluster_ports(st: dict = None) -> set:
    """Ports the core listens on for the cluster (shared inbound while it has members + old dedicated ones)."""
    st = st or load_cluster()
    return {int(x["port"]) for x in cluster_listeners(st)}


def cluster_reserved_ports() -> set:
    """cluster_ports plus the shared inbound's port while it has no member: it stays this panel's."""
    st = load_cluster()
    return (cluster_ports(st) | ({int(st["inbound"]["port"])} if st.get("inbound") else set())
            | ({st["anytls_port"]} if st.get("anytls_port") else set()))


def cluster_ufw_specs(st: dict = None) -> set:
    return {f"{p}/tcp" for p in cluster_ports(st)}


def vless_mlkem768_pair() -> tuple:
    """(server decryption, client encryption) from `mihomo generate vless-mlkem768`."""
    return vless_mlkem768_keypair()


def used_proxy_names() -> set:
    """Names a new outbound must not take: server outbounds, cluster members, proxy groups, built-ins.
    1.49: names with CLUSTER_OUTBOUND_SUFFIX found outside cluster.json are cluster leftovers, not taken."""
    names = {str(p.get("name") or "") for p in load_server_proxies()}
    try:
        _, pg_block, _ = get_routing().read_frags()
        for m in re.finditer(r"^\s*-\s*name:\s*(.+?)\s*$", pg_block, re.M):
            v = m.group(1)
            try:
                v = json.loads(v) if v.startswith('"') else v.strip("'")
            except ValueError:
                pass
            names.add(str(v))
    except Exception as e:
        sys.stderr.write(f"routing names unavailable: {e}\n")
    if is_custom_config_mode():   # the user's own proxy groups and outbounds
        try:
            with open(CUSTOM_CONF) as f:
                raw = f.read()
            for sec in ("proxy-groups", "proxies"):
                items = extract_top_level_yaml_section(raw, sec)
                for g in items if isinstance(items, list) else []:
                    if isinstance(g, dict) and g.get("name"):
                        names.add(str(g["name"]))
        except Exception as e:
            sys.stderr.write(f"custom config names unavailable: {e}\n")
    names = {n for n in names if n and not is_cluster_outbound(n)}
    return names | cluster_proxy_names() | RESERVED_PROXY_NAMES


def cluster_name_taken(name: str, keep=()) -> bool:
    """1.49: a member called `name` would clash here: its outbound name ("<name>|Cluster") is already
    another member's (keep: names that may be reused, e.g. the member's own current name). A leftover
    "|Cluster" outbound of a former member never clashes: it is replaced."""
    return cluster_outbound_name(name) in (used_proxy_names() - {cluster_outbound_name(k) for k in keep if k})

def _live_conf_with_cluster() -> str:
    """The running config with only the cluster entries changed.

    No unsaved drafts: the fragments are the live state, so just assemble. With drafts: take the live
    config.yaml and rebuild only its listeners / proxies sections from the pre-draft baseline plus the
    current cluster fragments, so the user's unpublished edits stay unpublished."""
    pend = load_pending_reload()
    has_pending = bool(pend["items"] or pend["sub_token"] or pend["mihomo_secret"])
    if not has_pending or not os.path.isfile(PENDING_BASELINE_JSON) or not os.path.isfile(CONF):
        return assemble_config()
    with open(PENDING_BASELINE_JSON) as f:
        files = json.load(f).get("files") or {}
    with open(CONF) as f:
        live = f.read()
    lst = "".join(_read_frag(p, files) for p in (FRAG_REALITY, FRAG_EXTRA)) + _read_frag(FRAG_CLUSTER_LISTENERS)
    if ipv6_bind():
        lst = ipv6_listen(lst)
    prox = "\n".join(l for l in (_read_frag(FRAG_PROXIES, files) + "\n" + _read_frag(FRAG_CLUSTER_PROXIES)).splitlines()
                     if l.strip())
    live = replace_top_level_yaml_section(live, "listeners", ("listeners:\n" + lst) if lst.strip() else "listeners: []\n")
    live = replace_top_level_yaml_section(live, "proxies", ("proxies:\n" + prox + "\n") if prox.strip() else "proxies: []\n")
    return live


def _cluster_ports_ready(want: set) -> bool:
    return not want or want.issubset(set(mihomo_status()["listening"]))


def _wait_cluster_ports(want: set, timeout: float = 8.0) -> bool:
    """Wait until every cluster inbound is actually listening, or timeout."""
    if not want:
        return True
    deadline = time.monotonic() + timeout
    while True:
        if _cluster_ports_ready(want):
            return True
        if time.monotonic() >= deadline:
            return _cluster_ports_ready(want)
        time.sleep(0.15)


def has_cluster_entries(raw: str) -> bool:
    """True when a full config has a cluster inbound (CLUSTER_LISTENER_PREFIX) or a member outbound
    (CLUSTER_OUTBOUND_SUFFIX)."""
    lst = extract_top_level_yaml_section(raw or "", "listeners")
    prox = extract_top_level_yaml_section(raw or "", "proxies")
    return (any(isinstance(x, dict) and str(x.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX)
                for x in (lst if isinstance(lst, list) else []))
            or any(isinstance(p, dict) and is_cluster_outbound(p.get("name"))
                   for p in (prox if isinstance(prox, list) else [])))

def strip_cluster_entries(raw: str, names: set = None) -> str:
    """1.49: a full config without any cluster entry: the cluster inbounds (CLUSTER_LISTENER_PREFIX) and
    the member outbounds (CLUSTER_OUTBOUND_SUFFIX, plus `names` given). For a custom config that is set
    aside (CUSTOM_SAVED): the cluster entries live in cluster.json and are put back, current, when the
    file is used again (custom_conf_with_cluster), so a member that left in the meantime never comes back."""
    names = set(names or ())
    lst = extract_top_level_yaml_section(raw or "", "listeners")
    prox = extract_top_level_yaml_section(raw or "", "proxies")
    lst = lst if isinstance(lst, list) else []
    prox = prox if isinstance(prox, list) else []
    keep_l = [x for x in lst if not (isinstance(x, dict) and str(x.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX))]
    keep_p = [p for p in prox if not (isinstance(p, dict) and (is_cluster_outbound(p.get("name"))
                                                              or str(p.get("name") or "") in names))]
    if len(keep_l) == len(lst) and len(keep_p) == len(prox):
        return raw   # nothing to drop: keep the user's text as written
    l_body, p_body = dump_yaml_proxies(keep_l), dump_yaml_proxies(keep_p)
    raw = replace_top_level_yaml_section(raw, "listeners", ("listeners:\n" + l_body) if l_body.strip() else "listeners: []\n")
    return replace_top_level_yaml_section(raw, "proxies", ("proxies:\n" + p_body) if p_body.strip() else "proxies: []\n")


def _rule_fields(rule) -> list:
    return [f.strip() for f in str(rule).split(",")]


def rename_cluster_refs(raw: str, renames: dict) -> str:
    """1.49: a member outbound got a new name (old -> new: the "|Cluster" rename of 1.49, or the member
    changed its name): the user's proxy-groups and rules that name it follow. Same outbound, same
    meaning. Unchanged text when nothing names an old one."""
    renames = {o: n for o, n in (renames or {}).items() if o and n and o != n}
    if not renames:
        return raw
    groups = extract_top_level_yaml_section(raw or "", "proxy-groups")
    rules = extract_top_level_yaml_section(raw or "", "rules")
    g_changed = r_changed = False
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, dict) and isinstance(g.get("proxies"), list):
            new = [renames.get(str(x), x) for x in g["proxies"]]
            if new != g["proxies"]:
                g["proxies"], g_changed = new, True
    new_rules = []
    for r in rules if isinstance(rules, list) else []:
        f = _rule_fields(r)
        if any(x in renames for x in f):
            r, r_changed = ",".join(renames.get(x, x) for x in f), True
        new_rules.append(r)
    if g_changed:
        raw = replace_top_level_yaml_section(raw, "proxy-groups", "proxy-groups:\n" + dump_yaml_proxies(groups))
    if r_changed:
        raw = replace_top_level_yaml_section(
            raw, "rules", "rules:\n" + "".join("  - " + yaml_scalar(str(r), "rule") + "\n" for r in new_rules))
    return raw


def drop_group_refs(raw: str, gone: set) -> str:
    """1.49: the user's proxy-groups no longer list member outbounds that are gone: every name in `gone`
    and every "|Cluster" name not in cluster.json is taken out of each group's `proxies`. A group that
    would be left empty is not touched (nothing is invented for it): `mihomo -t` then refuses it and the
    message names it (cluster_ref_problems) for the user to fix. Unchanged text when nothing changes."""
    current = cluster_proxy_names()
    groups = extract_top_level_yaml_section(raw or "", "proxy-groups")
    if not isinstance(groups, list):
        return raw

    def gone_name(x) -> bool:
        x = str(x)
        return x not in current and (x in gone or is_cluster_outbound(x))
    changed = False
    for g in groups:
        if not isinstance(g, dict) or not isinstance(g.get("proxies"), list):
            continue
        keep = [x for x in g["proxies"] if not gone_name(x)]
        if len(keep) == len(g["proxies"]):
            continue
        has_source = g.get("include-all") or g.get("include-all-proxies") or g.get("use")
        if keep:
            g["proxies"] = keep
        elif has_source:
            del g["proxies"]   # the group still gets its proxies from those
        else:
            continue           # left as it is: the user decides (cluster_ref_problems)
        changed = True
    if not changed:
        return raw
    return replace_top_level_yaml_section(raw, "proxy-groups", "proxy-groups:\n" + dump_yaml_proxies(groups))


def cluster_ref_problems(raw: str) -> list:
    """1.49: what in a custom config still names a member outbound that is not in cluster.json: the names
    of the groups the panel did not empty, then the rules, for the message when `mihomo -t` refuses it."""
    current = cluster_proxy_names()
    out = []
    groups = extract_top_level_yaml_section(raw or "", "proxy-groups")
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, dict) and isinstance(g.get("proxies"), list):
            if any(is_cluster_outbound(x) and str(x) not in current for x in g["proxies"]):
                out.append(str(g.get("name", "")))
    rules = extract_top_level_yaml_section(raw or "", "rules")
    for r in rules if isinstance(rules, list) else []:
        if any(is_cluster_outbound(x) and x not in current for x in _rule_fields(r)):
            out.append(str(r))
    return out


def custom_conf_with_cluster(raw: str, old_names: set = None, renames: dict = None) -> str:
    """A user's full server config (custom mode) with the cluster entries replaced by cluster.json:
    cluster listeners (CLUSTER_LISTENER_PREFIX) and member outbounds (CLUSTER_OUTBOUND_SUFFIX, and the
    names in old_names / renames) are dropped, the current ones appended. 1.49: renamed members are
    renamed in the user's groups and rules (rename_cluster_refs); members that left are taken out of the
    groups' proxies (drop_group_refs). Everything else stays as written; the user's proxy-groups choose
    whether to use the members (e.g. include-all)."""
    st = load_cluster()
    old = set(old_names if old_names is not None else cluster_proxy_names(st))
    raw = rename_cluster_refs(raw, renames)
    raw = drop_group_refs(raw, old)
    drop = old | set(renames or ()) | cluster_proxy_names(st)
    lst = extract_top_level_yaml_section(raw, "listeners")
    prox = extract_top_level_yaml_section(raw, "proxies")
    lst = [x for x in (lst if isinstance(lst, list) else [])
           if not (isinstance(x, dict) and str(x.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX))]
    prox = [p for p in (prox if isinstance(prox, list) else [])
            if not (isinstance(p, dict) and (str(p.get("name") or "") in drop or is_cluster_outbound(p.get("name"))))]
    cl_lst = cluster_listeners(st)
    if ipv6_bind():
        cl_lst = [dict(x, listen="::") if x.get("listen") == "0.0.0.0" else x for x in cl_lst]
    l_body = dump_yaml_proxies(lst + cl_lst)
    p_body = dump_yaml_proxies(prox + [cluster_proxy_from_link(l) for l in st["links"] if l.get("product") != "singgate"])
    raw = replace_top_level_yaml_section(raw, "listeners", ("listeners:\n" + l_body) if l_body.strip() else "listeners: []\n")
    return replace_top_level_yaml_section(raw, "proxies", ("proxies:\n" + p_body) if p_body.strip() else "proxies: []\n")

def _controller_requests(method, path, body=None, env=None):
    """Build the same authenticated loopback requests for JSON and streaming reads."""
    if env is None:
        env = read_env()
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    secret = get_mihomo_secret(env)
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    data = json.dumps(body).encode() if body is not None else None
    port = get_controller_port(env)
    hosts = ("[::1]", "127.0.0.1") if ipv6_only() else ("127.0.0.1", "[::1]")
    schemes = ("https", "http") if _controller_uses_tls(env) else ("http", "https")
    for host in hosts:
        for scheme in schemes:
            req = urllib.request.Request(f"{scheme}://{host}:{port}{path}", data=data,
                                         headers=headers, method=method)
            yield req, ssl._create_unverified_context() if scheme == "https" else None


def _controller(method: str, path: str, body: dict = None, env: dict = None, timeout: float = 3.0):
    """The running core's API on this server (same access as the panel's traffic counter). None on error."""
    for req, ctx in _controller_requests(method, path, body, env):
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
        except Exception:
            continue
    return None


def _group_selections(renames: dict) -> dict:
    """1.49: {group: selected proxy} for the groups whose selection is one of the renamed outbounds."""
    data = _controller("GET", "/proxies") or {}
    out = {}
    for name, p in (data.get("proxies") or {}).items():
        if isinstance(p, dict) and p.get("now") in renames and str(p.get("type") or "").lower() == "selector":
            out[name] = p["now"]
    return out


def _select_in_group(group: str, proxy: str):
    """Select `proxy` in the selector `group` (kept across restarts by profile.store-selected)."""
    from urllib.parse import quote as _q
    if _controller("PUT", "/proxies/" + _q(group, safe=""), {"name": proxy}) is None:
        sys.stderr.write(f"cluster: could not select '{proxy}' in '{group}' again\n")


def apply_cluster_live(old_specs: set, old_names: set = None, renames: dict = None):
    """Write the cluster change into config.yaml, validate, reload the core, update the firewall.
    In custom mode the user's file gets only the cluster entries replaced (custom_conf_with_cluster).
    renames (1.49): member outbounds that get a new name; groups that had one selected (Zashboard) keep
    it under the new name. Caller holds LOCK and has already saved cluster.json; raises (config
    restored) on failure."""
    custom = is_custom_config_mode()
    try:
        with open(CONF) as f:
            backup = f.read()
    except FileNotFoundError:
        backup = None
    custom_backup = None
    if custom:
        with open(CUSTOM_CONF) as f:
            custom_backup = f.read()
        new_conf = custom_conf_with_cluster(custom_backup, old_names, renames)
        atomic_write(CUSTOM_CONF, new_conf, 0o640)
    else:
        new_conf = _live_conf_with_cluster()

    def restore():
        if backup is not None:
            atomic_write(CONF, backup, 0o640)
        if custom_backup is not None:
            atomic_write(CUSTOM_CONF, custom_backup, 0o640)

    atomic_write(CONF, new_conf, 0o640)
    rc, out = validate_config()
    if rc != 0:
        restore()
        refs = cluster_ref_problems(new_conf) if custom else []
        if refs:   # 1.49: say what in the user's config still names a member that is gone
            raise ClusterError("自定义服务端配置里的代理组或规则还在使用已不在集群里的成员（{}），请在「自定义服务端」页改掉后再试".format(" / ".join(refs[:5]) + (" …" if len(refs) > 5 else "")))
        raise RuntimeError("配置校验失败（mihomo -t）：" + out[-300:])
    st = load_cluster()
    selected = _group_selections(renames) if renames else {}
    # Hot reload; the cluster ports are awaited (reload returns before they are bound), and only if
    # they never come up the core is restarted once (reload_core).
    rc, out = reload_core(cluster_ports(st), wait=_wait_cluster_ports)
    if rc != 0:
        restore()
        run([SYSTEMCTL, "restart", "mihomo"])
        raise RuntimeError("重载 Mihomo 失败：" + out[-300:])
    for group, now in selected.items():
        _select_in_group(group, renames[now])
    # Keep "discard drafts" working: the baseline must describe the config that is live now.
    if os.path.isfile(PENDING_BASELINE_JSON):
        try:
            with open(PENDING_BASELINE_JSON) as f:
                snap = json.load(f)
            snap["conf_sha256"] = _conf_digest()
            if custom and isinstance(snap.get("files"), dict) and CUSTOM_CONF in snap["files"]:
                snap["files"][CUSTOM_CONF] = new_conf
            atomic_write(PENDING_BASELINE_JSON, json.dumps(snap, ensure_ascii=False) + "\n", 0o600)
        except Exception as e:
            sys.stderr.write(f"pending baseline digest update failed: {e}\n")
    sync_ufw(old_specs, cluster_ufw_specs(st))


# -- outgoing requests to other panels (always HTTPS with normal certificate verification)
class ClusterError(Exception):
    """Error shown to the user as-is (Chinese source text, translated by i18n_en)."""


class ClusterTimeout(ClusterError):
    """The other panel did not answer in time (may be a passing network hiccup: safe calls retry once)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def normalize_panel_url(raw: str) -> str:
    """'host:port' / 'https://host:port/whatever' -> 'https://host:port'. Plain HTTP is refused."""
    s = (raw or "").strip()
    if not s:
        raise ClusterError("请填写对方面板地址")
    if re.match(r"^http://", s, re.I):
        raise ClusterError("面板地址必须以 https:// 开头")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", s, re.I):
        s = "https://" + s
    u = urlparse(s)
    if u.scheme.lower() != "https" or not u.hostname or u.username or u.password:
        raise ClusterError("面板地址格式不对，例如 https://example.com:8443")
    try:
        port = u.port
    except ValueError:
        raise ClusterError("面板地址格式不对，例如 https://example.com:8443")
    host = u.hostname.lower()
    if not (_SNI_HOST.fullmatch(host) or re.fullmatch(r"[0-9.]+", host) or ":" in host):
        raise ClusterError("面板地址格式不对，例如 https://example.com:8443")
    hp = f"[{host}]" if ":" in host else host
    return f"https://{hp}" + (f":{port}" if port and port != 443 else "")


def _cluster_ssl_context() -> ssl.SSLContext:
    # CLASHGATE_CLUSTER_CAFILE: extra trusted CA for local tests only; verification is never disabled.
    cafile = os.environ.get("CLASHGATE_CLUSTER_CAFILE") or None
    return ssl.create_default_context(cafile=cafile)


def cluster_http(base: str, path: str, data: dict = None, timeout: int = 15) -> tuple:
    """(status, json_or_None, server_header). Network / TLS problems raise ClusterError."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(base + path, data=body, method="POST" if data is not None else "GET",
                                 headers={"Accept": "application/json",
                                          "User-Agent": f"ClashGate/{VERSION} cluster",
                                          **({"Content-Type": "application/x-www-form-urlencoded"} if body else {})})
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_cluster_ssl_context()), _NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            status, server, raw = resp.status, resp.headers.get("Server", ""), resp.read(1 << 20)
    except urllib.error.HTTPError as e:
        status, server = e.code, e.headers.get("Server", "") if e.headers else ""
        try:
            raw = e.read(1 << 20)
        except Exception:
            raw = b""
        finally:
            try:
                e.close()
            except Exception:
                pass
    except urllib.error.URLError as e:
        r = e.reason
        if isinstance(r, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(r):
            raise ClusterError("对方面板的 HTTPS 证书验证失败，请用对方证书上的域名访问（{}）".format(
                getattr(r, "verify_message", "") or str(r)[:120]))
        if isinstance(r, ssl.SSLError):
            raise ClusterError("和对方面板建立 HTTPS 连接失败（{}）".format(str(r)[:120]))
        if isinstance(r, (socket.timeout, TimeoutError)):
            raise ClusterTimeout("连接对方面板超时，请检查地址、端口和对方防火墙")
        if isinstance(r, socket.gaierror):
            raise ClusterError("无法解析对方面板的域名，请检查地址")
        raise ClusterError("连接不上对方面板，请检查地址、端口和对方防火墙（{}）".format(str(r)[:120]))
    except (socket.timeout, TimeoutError):
        raise ClusterTimeout("连接对方面板超时，请检查地址、端口和对方防火墙")
    except (ssl.SSLError, OSError) as e:
        raise ClusterError("连接不上对方面板，请检查地址、端口和对方防火墙（{}）".format(str(e)[:120]))
    try:
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            obj = None
    except (ValueError, UnicodeDecodeError):
        obj = None
    return status, obj, server


def cluster_hello(base: str) -> dict:
    status, obj, server = cluster_http(base, "/api/cluster/hello")
    if (status == 200 and obj and obj.get("product") == "singgate"
            and obj.get("anytls_cluster") == CLUSTER_ANYTLS and _INST_RE.fullmatch(str(obj.get("instance") or ""))):
        return obj
    if status == 200 and obj and obj.get("clashgate"):
        if int(obj.get("cluster") or 0) >= CLUSTER_PROTOCOL and _INST_RE.fullmatch(str(obj.get("instance") or "")):
            return obj
        raise ClusterError("对方面板的集群功能是旧的测试版，请先把对方面板更新到最新版本")
    m = re.match(r"clashgate/([0-9.]+)", server or "", re.I)
    if m:
        raise ClusterError(f"对方 ClashGate 版本是 {m.group(1)}，太旧了，请先把对方面板升级到 {CLUSTER_MIN_VERSION} 或更高")
    raise ClusterError("这个地址不是 ClashGate 面板，请检查地址和端口")


class ClusterRemoteError(ClusterError):
    def __init__(self, msg: str, code: str = "", remote_msg: str = "", status: int = 0):
        super().__init__(msg)
        self.code = code
        self.remote_msg = remote_msg   # the other panel's own text, without our prefix
        self.status = int(status or 0)


def _remote_error(status: int, obj, fallback: str) -> ClusterError:
    code = str((obj or {}).get("code") or "")
    msg = str((obj or {}).get("msg") or "")[:300]
    if code == "already":
        return ClusterRemoteError("该面板已加入集群", code, msg, status)
    if code == "bad_password":
        return ClusterRemoteError("对方面板密码错误", code, msg, status)
    if code == "rate_limited" or status == 429:
        return ClusterRemoteError("对方面板尝试次数过多，请 10 分钟后再试", "rate_limited", msg, status)
    if code == "custom_mode":
        return ClusterRemoteError("对方启用了自定义服务端配置，不能自动加入集群", code, msg, status)
    if code == "bad_token":
        return ClusterRemoteError("对方面板已不认这条集群连接（可能已在对方那边删除）", code, msg, status)
    if code == "bad_ticket":
        return ClusterRemoteError("集群邀请已失效，请点「检查」重试", code, msg, status)
    if code in ("name_clash", "unreachable_back", "self", "bad_request", "left"):
        return ClusterRemoteError(msg or fallback, code, msg, status)
    return ClusterRemoteError(f"{fallback}：{msg}" if msg else f"{fallback}（HTTP {status}）", code, msg, status)


def local_cluster_url() -> str:
    """The HTTPS address other panels use to reach this panel: the domain, else the server IP."""
    env = read_env()
    cfg = getattr(Panel, "cfg", None) or {}
    url = panel_base_url(env, cfg)
    if not url and env.get("SERVER_IP"):
        port = int(cfg.get("port") or env.get("PANEL_PORT") or 8443)
        ip = env["SERVER_IP"]
        host = f"[{ip}]" if ":" in ip else ip
        url = f"https://{host}" if port == 443 else f"https://{host}:{port}"
    return url


def _link_by(st: dict, instance: str = "", lid: str = ""):
    for l in st["links"]:
        if (instance and l.get("instance") == instance) or (lid and l.get("id") == lid):
            return l
    return None


def cluster_members_view(st: dict, skip: str = "") -> list:
    """What this panel tells other members about the cluster (no secrets)."""
    return [{"instance": l["instance"], "name": l.get("name", ""), "url": l.get("url", ""), "since": l.get("created", 0)}
            for l in st["links"] if l.get("instance") != skip]


def _link_auth(l: dict) -> dict:
    return {"instance": cluster_instance_id(), "key": l.get("key", "")}


def _address_mac(key, sender, receiver, origin, nonce):
    payload = "\n".join(("cluster-address-v1", sender, receiver, origin, nonce))
    return hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()


def address_proof(form):
    sender = cluster_instance_id()
    receiver, nonce = form.get("instance", ""), form.get("nonce", "")
    link = _link_by(load_cluster(), instance=receiver)
    origin = normalize_panel_url(local_cluster_url())
    if not link or not link.get("key") or not re.fullmatch("[a-f0-9]{64}", nonce):
        raise ClusterError("地址验证失败")
    return {"ok": True, "url": origin, "instance": sender,
            "proof": _address_mac(link["key"], sender, receiver, origin, nonce)}


def accept_address(link, raw):
    """Confirm a new HTTPS origin without sending credentials to a suggested address."""
    if not raw or raw == link["url"]:
        return
    target = normalize_panel_url(raw)
    if target != raw or target == normalize_panel_url(local_cluster_url()):
        raise ClusterError("地址验证失败")
    nonce = secrets.token_hex(32)
    receiver, sender = cluster_instance_id(), link["instance"]
    status, proof, _ = cluster_http(target, "/api/cluster/address-proof",
                                     {"instance": receiver, "nonce": nonce}, timeout=6)
    expected = _address_mac(link["key"], sender, receiver, target, nonce)
    if (status != 200 or not isinstance(proof, dict) or proof.get("instance") != sender
            or proof.get("url") != target or not hmac.compare_digest(str(proof.get("proof")).encode(), expected.encode())):
        raise ClusterError("地址验证失败")
    before, after = urlparse(link["url"]).hostname, urlparse(target).hostname

    def move(st):
        current = _link_by(st, instance=sender)
        if (not current or current["url"] != link["url"] or current["key"] != link["key"]
                or any(x["url"] == target for x in st["links"]) or _STAGED["on"]):
            raise ClusterError("集群状态已改变，请重试")
        current.update(url=target, ok=True, error="", seen=int(time.time()))
        if isinstance(current.get("out"), dict):
            current["out"]["server"] = after
        nodes = load_client_routing().get("cluster_nodes") or []
        changed = False
        for node in nodes:
            if node.get("instance") != sender:
                continue
            cli = node["client"]
            for field in ("server", "servername", "sni"):
                if cli.get(field) == before:
                    cli[field] = after
                    changed = True
        if changed:
            save_client_routing(cluster_nodes=nodes)
        return changed

    if _cluster_commit(move, address_change=True, apply_live=(link.get("product") != "singgate")):
        sync_client_files(live=True)


def recover_addresses(views):
    # Other members provide hints only. Try up to 3 distinct candidate URLs per missing identity.
    known = {p["instance"]: p for p in load_cluster()["links"]}
    recovered, tried, attempts = set(), set(), {}
    for group in views.values():
        for candidate in group:
            if not isinstance(candidate, dict) or not isinstance(candidate.get("instance"), str) or not isinstance(candidate.get("url"), str):
                continue
            inst = candidate.get("instance")
            url = candidate.get("url")
            if inst in views or inst in recovered or inst not in known or not url or url == known[inst]["url"]:
                continue
            if (inst, url) in tried or attempts.get(inst, 0) >= 3:
                continue
            tried.add((inst, url))
            attempts[inst] = attempts.get(inst, 0) + 1
            try:
                accept_address(known[inst], url)
                recovered.add(inst)
            except Exception:
                continue
    return recovered


def announce_addresses():
    """Start after the HTTPS listener is ready. Offline peers retry via the regular watch."""
    def run():
        try:
            origin = normalize_panel_url(local_cluster_url())
            for link in load_cluster()["links"]:
                if link.get("announced_url") == origin:
                    continue
                try:
                    cluster_call(link, "/api/cluster/status", {"url": origin, "version": VERSION}, timeout=12)
                except ClusterError:
                    continue
        except Exception as exc:
            sys.stderr.write(f"cluster address announcement: {type(exc).__name__}\n")
    threading.Thread(target=run, name="cluster-address", daemon=True).start()


def cluster_call(l: dict, path: str, extra: dict = None, timeout: int = 30, fallback: str = "对方面板没有响应集群请求") -> dict:
    status, obj, _ = cluster_http(l["url"], path, {**_link_auth(l), **(extra or {})}, timeout=timeout)
    if status != 200 or not obj or not obj.get("ok"):
        raise _remote_error(status, obj, fallback)
    if (path == "/api/cluster/status" and extra and extra.get("url")
            and obj.get("accepted_url") == extra["url"] and obj.get("instance") == l["instance"]
            and l.get("announced_url") != extra["url"]):
        with LOCK:
            st = load_cluster()
            current = _link_by(st, instance=l["instance"])
            if current and current["key"] == l["key"] and current["url"] == l["url"]:
                current["announced_url"] = extra["url"]
                save_cluster(st)
    return obj


def cluster_anytls_new_inbound() -> dict:
    with LOCK:
        st = load_cluster()
        port = st.get("anytls_port")
        if not port:
            port = pick_port(read_env(), "anytls")
            _CLUSTER_PORT_HOLD.add(port)
        return {"port": port, "password": secrets.token_hex(32)}


def commit_anytls_port(st, port):
    # A failed password or cancelled exchange must not reserve a port on disk.
    if st.get("anytls_port", port) != port:
        raise ClusterError("另一个集群操作正在进行，请稍候再试")
    st["anytls_port"] = port


def cluster_anytls_node(form: dict, password_field: str = "password") -> dict:
    password = str(form.get(password_field) or "")
    try:
        port = int(form.get("port") or 0)
    except (ValueError, TypeError):
        raise ClusterError("集群请求参数无效") from None
    if not 1 <= port <= 65535 or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", password):
        raise ClusterError("集群请求参数无效")
    return {"port": port, "password": password}


def ensure_cluster_inbound() -> dict:
    """This panel's one cluster inbound (port + keys), created and saved the first time it is needed."""
    with LOCK:
        st = load_cluster()
        if not st.get("inbound"):
            dec, enc = vless_mlkem768_pair()
            st["inbound"] = {"port": pick_port(read_env()), "decryption": dec, "encryption": enc}
            save_cluster(st)   # no member uses it yet: the fragments do not change
        return dict(st["inbound"])


def _cluster_new_inbound() -> dict:
    """A new member's place in the shared inbound: its own UUID, the shared port and keys."""
    inb = ensure_cluster_inbound()
    return {"port": inb["port"], "uuid": str(uuidlib.uuid4()), "decryption": inb["decryption"], "_enc": inb["encryption"]}


# Two phases: exchange first, then make it live. An add / check used to reload a core after every single
# link (this panel once per member, each other panel as soon as it accepted a link), so later requests
# reached panels that were busy reloading. Now, inside cluster_batch():
#   1. links are only saved: this panel and every panel it links with (join / connect with defer=1)
#      keep their changes staged, nothing reloads;
#   2. at the end this panel asks each panel it touched to apply its staged changes (/api/cluster/apply,
#      one reload each), then applies its own (one reload).
# A panel that never gets the apply call (the initiator went away) applies its staged changes by itself
# after CLUSTER_STAGE_TTL; on start the panel also applies links that are saved but not in the config.
CLUSTER_STAGE_TTL = 180
_STAGED = {"on": False}          # this panel's saved-but-not-live cluster changes (guarded by LOCK)
_CLUSTER_BATCH = threading.local()   # .defer: commits in this thread are staged; .new / .touch: see cluster_batch


def _deferring() -> bool:
    return bool(getattr(_CLUSTER_BATCH, "defer", 0))


_batching = _deferring


def _staged_timeout():
    try:
        if cluster_apply_staged():
            sys.stderr.write("cluster: applied staged links (no apply call arrived)\n")
    except Exception as e:
        sys.stderr.write(f"cluster: applying staged links failed: {e}\n")


def _arm_stage_timer():
    t = _STAGED.get("timer")
    if t:
        t.cancel()
    t = threading.Timer(CLUSTER_STAGE_TTL, _staged_timeout)
    t.daemon = True
    t.start()
    _STAGED["timer"] = t


def cluster_apply_staged() -> bool:
    """Make the staged cluster changes live with one reload. False when nothing was staged.
    On failure everything staged is undone here (files restored, config untouched) and it raises."""
    with LOCK:
        if not _STAGED["on"]:
            return False
        s = dict(_STAGED)
        _STAGED.clear()
        _STAGED["on"] = False
        if s.get("timer"):
            s["timer"].cancel()
        try:
            apply_cluster_live(s["specs"], s["names"], s.get("renames") or None)
        except Exception:
            _restore_files(s["backup"])
            raise
        return True


def _cluster_commit(mutate, renames: dict = None, *, address_change=False, apply_live=True) -> dict:
    """Under LOCK: load, mutate(st) (may raise), save, apply live; restore everything on failure.
    While deferring (cluster_batch, or a join / connect with defer=1) the change is only saved and staged.
    renames (1.49): member outbounds that get a new name (old -> new), see apply_cluster_live."""
    _cancel_check()
    with LOCK:
        _cancel_check()
        files = (CLUSTER_JSON, FRAG_CLUSTER_PROXIES, FRAG_CLUSTER_LISTENERS)
        backup = _snapshot_files(files + ((CLIENT_ROUTING_JSON,) if address_change else ()))
        st = load_cluster()
        if _STAGED["on"]:   # what is live is still what it was before the first staged change
            old_specs, old_names = _STAGED["specs"], _STAGED["names"]
        else:
            old_specs = cluster_ufw_specs(st)
            old_names = cluster_proxy_names(st)
        renames = dict(renames or {})
        if st.get("names_v", 2) < 2:
            # 1.49: whichever change comes first moves a 1.48 cluster.json to the "|Cluster" names (not
            # only refresh_cluster_fragments: it may have failed at start), so the user's groups / rules
            # always follow; a rename in this same change is chained (old plain name -> newest name).
            for l in st["links"]:
                n = str(l.get("name") or "")
                if n:
                    renames.setdefault(n, renames.get(cluster_outbound_name(n), cluster_outbound_name(n)))
            st["names_v"] = 2
        if _STAGED["on"]:   # several staged renames: keep them all for the single apply
            prev = _STAGED.get("renames") or {}
            renames = {**{k: renames.get(v, v) for k, v in prev.items()}, **renames}
        try:
            res = mutate(st)
            save_cluster(st)
            if not apply_live:
                return res
            if address_change or not _deferring():
                apply_cluster_live(old_specs, old_names, renames or None)
        except Exception:
            _restore_files(backup)
            raise
        if not address_change and _deferring():
            if not _STAGED["on"]:
                _STAGED.update(on=True, backup=backup, specs=old_specs, names=old_names)
            _STAGED["renames"] = renames
            _arm_stage_timer()
        elif _STAGED["on"]:   # applied together with this change
            if _STAGED.get("timer"):
                _STAGED["timer"].cancel()
            _STAGED.clear()
            _STAGED["on"] = False
        return res


def _remote_apply(l: dict) -> tuple:
    """Ask a member to apply its staged cluster changes. ("ok"|"later"|"failed", message)."""
    try:
        status, obj, _ = cluster_http(l["url"], "/api/cluster/apply", _link_auth(l), timeout=120)
    except ClusterError as e:
        return "later", str(e)   # it applies by itself after CLUSTER_STAGE_TTL
    if status == 200 and obj and obj.get("ok"):
        return "ok", ""
    if status in (401, 404) and not (obj or {}).get("code"):
        return "ok", ""   # a panel older than 1.40 applied each link at once
    return "failed", str(_remote_error(status, obj, "对方面板没能让集群配置生效"))


class cluster_batch:
    """with cluster_batch() as b: exchange with every panel first, then each applies once.
    b.failed: panels that could not apply (links made with them this time are undone);
    b.later: panels that did not answer the apply call (they apply by themselves within minutes)."""

    def __enter__(self):
        self.failed, self.later = [], []
        self.outer = not _deferring()
        if self.outer:
            _CLUSTER_BATCH.defer = 1
            _CLUSTER_BATCH.new = {}       # instance -> (base, my instance, key) of links made now
            _CLUSTER_BATCH.touch = set()  # members that staged changes for this operation
        return self

    def __exit__(self, exc_type, exc, tb):
        if not self.outer:
            return False
        if exc_type is not None and issubclass(exc_type, ClusterCancelled):
            # Leave cluster took over: it drops every link and applies once; staged changes go with it
            _CLUSTER_BATCH.defer = 0
            _CLUSTER_BATCH.new, _CLUSTER_BATCH.touch = {}, set()
            return False
        new = dict(getattr(_CLUSTER_BATCH, "new", {}) or {})
        touch = set(getattr(_CLUSTER_BATCH, "touch", set()) or set())
        try:
            if touch:
                _set_stage("正在让各面板的新配置生效")
            for inst in sorted(touch):
                l = _link_by(load_cluster(), instance=inst)
                if not l:
                    continue
                res, msg = _remote_apply(l)
                if res == "later":
                    self.later.append(l.get("name", ""))
                elif res == "failed":
                    self.failed.append(l.get("name", ""))
                    sys.stderr.write(f"cluster: '{l.get('name')}' could not apply: {msg}\n")
                    if inst in new:   # it has undone its side already; undo ours (still staged)
                        try:
                            _drop_links({inst})
                        except Exception as e:
                            sys.stderr.write(f"cluster: undo link failed: {e}\n")
                        new.pop(inst, None)
        finally:
            _CLUSTER_BATCH.defer = 0
            _CLUSTER_BATCH.new, _CLUSTER_BATCH.touch = {}, set()
        try:
            if _STAGED["on"]:
                _set_stage("本机正在让集群配置生效")
            cluster_apply_staged()
        except Exception as e:
            for base, my_inst, key in new.values():   # do not leave half links on the other panels
                try:
                    cluster_http(base, "/api/cluster/leave", {"instance": my_inst, "key": key, "rollback": "1"}, timeout=60)
                except ClusterError:
                    pass
            if exc_type is None:
                raise ClusterError(f"集群配置没能生效，已撤销这次添加的互联：{e}")
        return False


def cluster_batch_text(b) -> str:
    parts = []
    if b.failed:
        parts.append("「{}」没能让新配置生效，已撤销这次和它的互联".format("、".join(b.failed)))
    if b.later:
        parts.append("「{}」暂时没有回应，它会在 3 分钟内自动让新配置生效".format("、".join(b.later)))
    return "；".join(parts)


def _drop_stray_member_outbounds() -> bool:
    """1.49: a "|Cluster" outbound never belongs in the server outbound list (proxies.json, where the
    template takes the user's outbounds from): the cluster writes its own. One found there is removed
    (and from the draft baseline), so it cannot keep coming back into the live config."""
    cur = load_server_proxies()
    keep = [p for p in cur if not is_cluster_outbound(p.get("name"))]
    if len(keep) == len(cur):
        return False
    with LOCK:
        atomic_write(PROXIES_JSON, json.dumps(keep, indent=2, ensure_ascii=False), 0o600)
        atomic_write(FRAG_PROXIES, dump_yaml_proxies(keep), 0o640)
        if os.path.isfile(PENDING_BASELINE_JSON):
            try:
                with open(PENDING_BASELINE_JSON) as f:
                    snap = json.load(f)
                files = snap.get("files") if isinstance(snap, dict) else None
                if isinstance(files, dict) and files.get(PROXIES_JSON):
                    base = [p for p in json.loads(files[PROXIES_JSON]) if not is_cluster_outbound(p.get("name"))]
                    files[PROXIES_JSON] = json.dumps(base, indent=2, ensure_ascii=False)
                    files[FRAG_PROXIES] = dump_yaml_proxies(base)
                    atomic_write(PENDING_BASELINE_JSON, json.dumps(snap, ensure_ascii=False) + "\n", 0o600)
            except (OSError, ValueError, TypeError, AttributeError) as e:
                sys.stderr.write(f"cluster: baseline not cleaned: {e}\n")
    sys.stderr.write("cluster: removed member outbounds from the server outbound list\n")
    return True


def refresh_cluster_fragments() -> bool:
    """After an update or a restart, bring the running config in line with cluster.json: the current
    listener shape (1.38: exit only) and links saved but never applied (1.40: staged when the panel
    restarted). Compares the entries, not the text: fragments that only differ in format (1.41:
    multi-line YAML instead of one JSON object per line) are rewritten without reloading the core.
    True when the core was reloaded."""
    st = load_cluster(strict=True)
    _drop_stray_member_outbounds()
    if not st["links"]:
        # 1.49: no members, yet the live config still has cluster entries (a member that left while this
        # panel was offline, a custom config loaded again from a copy saved in a cluster): drop them.
        try:
            with open(CUSTOM_CONF if is_custom_config_mode() else CONF) as f:
                stale = has_cluster_entries(f.read())
        except OSError:
            stale = False
        if stale:
            _cluster_commit(lambda s: None)
            return True
        return False
    if st.get("names_v", 2) < 2:
        # 1.49, once: the member outbounds get CLUSTER_OUTBOUND_SUFFIX. The user's groups / rules that
        # name one follow it (custom mode) and a member selected in Zashboard stays selected.
        _cluster_commit(lambda s: None)   # _cluster_commit renames them (and the references) itself
        return True
    want = (cluster_listeners(st), [cluster_proxy_from_link(l) for l in st["links"] if l.get("product") != "singgate"])
    stale = (_frag_items(_read_frag(FRAG_CLUSTER_LISTENERS)), _frag_items(_read_frag(FRAG_CLUSTER_PROXIES))) != want
    if not stale:
        if (_read_frag(FRAG_CLUSTER_LISTENERS), _read_frag(FRAG_CLUSTER_PROXIES)) != (
                render_cluster_listeners(st), render_cluster_proxies(st)):
            with LOCK:
                save_cluster(load_cluster())   # same entries in the new format: nothing to reload
        try:
            # Custom mode: the user's file holds the cluster entries; template mode: the live config,
            # where an IPv6-only server listens on "::" (assemble_config -> ipv6_listen).
            custom = is_custom_config_mode()
            live_want = want
            if ipv6_bind():
                live_want = ([dict(x, listen="::") if x.get("listen") == "0.0.0.0" else x for x in want[0]], want[1])
            with open(CUSTOM_CONF if custom else CONF) as f:
                stale = _conf_cluster_entries(f.read()) != live_want
        except OSError:
            stale = True
    if not stale:
        return False
    _cluster_commit(lambda s: None)
    return True

def _parse_node(obj: dict, prefix: str = "") -> dict:
    try:
        port = int(obj.get(prefix + "port"))
        assert 1 <= port <= 65535
        uid = str(uuidlib.UUID(str(obj.get(prefix + "uuid"))))
        enc = str(obj.get(prefix + "encryption") or "")
        assert _ENC_RE.fullmatch(enc)
    except (AssertionError, TypeError, ValueError):
        raise ClusterError("对方面板返回的节点参数无效")
    return {"port": port, "uuid": uid, "encryption": enc}


# The running cluster operation started from this panel's page (one at a time, _CLUSTER_OP_LOCK).
# `stage` is a short Chinese line the page shows while it waits (translated when sent).
_CLUSTER_TASK = {"id": 0, "running": False, "kind": "", "ok": None, "msg": "", "detail": "", "stage": "", "started_at": 0.0, "finished_at": 0.0}
_CLUSTER_TASK_LOCK = threading.Lock()


# 1.44: Leave cluster may cut a running check / retry short. The leave sets _CLUSTER_CANCEL; the check's thread
# (marked cancellable) stops at its next step or change (ClusterCancelled) without applying anything.
_CLUSTER_CANCEL = threading.Event()


class ClusterCancelled(Exception):
    """The running check gave way to leave cluster."""


def _cancel_check():
    if getattr(_CLUSTER_BATCH, "cancellable", False) and _CLUSTER_CANCEL.is_set():
        raise ClusterCancelled()


def cluster_stage(text: str):
    """Report what the running cluster operation is doing now (a no-op outside a page task).
    A cancelled check stops here (each step reports itself first)."""
    _cancel_check()
    _set_stage(text)


def _set_stage(text: str):
    with _CLUSTER_TASK_LOCK:
        if _CLUSTER_TASK["running"]:
            _CLUSTER_TASK["stage"] = text


def cluster_pair(base: str, auth: dict, expect_instance: str = "") -> tuple:
    """Create a two-way link with the panel at `base` (auth: password or one-time ticket).

    Returns (link, the other panel's member list). Raises ClusterError; nothing is left behind on failure."""
    cluster_stage(f"正在连接 {urlparse(base).hostname or base}")
    hello = cluster_hello(base)
    r_inst = str(hello["instance"])
    if expect_instance and r_inst != expect_instance:
        raise ClusterError("对方面板的身份和集群记录不一致，请检查地址")
    my_inst = cluster_instance_id()
    if r_inst == my_inst:
        raise ClusterError("不能添加本机")
    try:
        rname = validate_peer_name(hello.get("name"))
    except ValueError:
        raise ClusterError("对方面板的本机名称无效，请先在对方面板的集群页重新填写")
    if _link_by(load_cluster(), instance=r_inst):
        raise ClusterError(f"「{rname}」已经在集群里了")
    if cluster_name_taken(rname):
        raise ClusterError(f"对方的本机名称「{rname}」和本机已有的出站或分流组重名，请先在对方面板的集群页改个名字")
    self_url = local_cluster_url()
    if not self_url:
        raise ClusterError("本机没有可用的面板地址（域名或服务器 IP），其他面板无法连回本机")
    mixed = hello.get("product") == "singgate"
    inb = cluster_anytls_new_inbound() if mixed else _cluster_new_inbound()
    key = secrets.token_hex(32) if mixed else secrets.token_urlsafe(32)
    status = None
    try:
        cluster_stage(f"正在和「{rname}」交换节点" if _deferring() else f"「{rname}」正在创建集群节点并让配置生效")
        status, obj, _ = cluster_http(base, "/api/cluster/join", {
            **auth, "instance": my_inst, "name": local_node_name(), "url": self_url, "version": VERSION,
            "key": key, "port": inb["port"],
            **({"transport": "anytls", "node_password": inb["password"]} if mixed else
               {"uuid": inb["uuid"], "encryption": inb["_enc"]}),
            **({"defer": "1"} if _deferring() else {})}, timeout=120)
        if status != 200 or not obj or not obj.get("ok"):
            raise _remote_error(status, obj, "对方面板没能创建集群节点")
        raw_node = obj.get("node") if isinstance(obj.get("node"), dict) else {}
        node = cluster_anytls_node(raw_node) if mixed else _parse_node(raw_node)
        try:
            rname = validate_peer_name(obj.get("name") or rname)
        except ValueError:
            pass
        link = {"id": secrets.token_hex(6), "instance": r_inst, "name": rname, "url": base, "key": key,
                "version": str(obj.get("version") or hello.get("version") or ""), "created": int(time.time()),
                "seen": int(time.time()), "ok": True, "error": "", "missing": [],
                **({"product": "singgate"} if mixed else {}),
                "in": {"password": inb["password"]} if mixed else {"uuid": inb["uuid"]},
                "out": {"server": urlparse(base).hostname, **node}}

        def add(st):
            if mixed:
                commit_anytls_port(st, inb["port"])
            if _link_by(st, instance=r_inst):
                raise ClusterError(f"「{rname}」已经在集群里了")
            if cluster_name_taken(rname):
                raise ClusterError(f"对方的本机名称「{rname}」和本机已有的出站或分流组重名，请先在对方面板的集群页改个名字")
            st["links"].append(link)
            st["pending"] = [p for p in st["pending"] if p.get("instance") != r_inst]
            link["created"] = max(link["created"], int(st["removed"].pop(r_inst, 0)) + 1)
        if not _deferring():
            cluster_stage("本机正在让集群配置生效")
        _cluster_commit(add)
        if _deferring():
            if isinstance(getattr(_CLUSTER_BATCH, "new", None), dict):
                _CLUSTER_BATCH.new[r_inst] = (base, my_inst, key)
            if isinstance(getattr(_CLUSTER_BATCH, "touch", None), set):
                _CLUSTER_BATCH.touch.add(r_inst)
    except Exception as e:
        # A timeout or malformed successful response may follow a remote commit.
        # Only this attempt's key can undo that link. A rejected login needs no leave.
        if status == 200 or (mixed and status is None):
            try:
                cluster_http(base, "/api/cluster/leave", {"instance": my_inst, "key": key, "rollback": "1"}, timeout=30)
            except ClusterError:
                pass
        if isinstance(e, (ClusterError, ClusterCancelled)):
            raise
        raise ClusterError(f"添加失败：{e}")
    finally:
        _CLUSTER_PORT_HOLD.discard(inb["port"])
    members = [m for m in (obj.get("members") or []) if isinstance(m, dict) and _INST_RE.fullmatch(str(m.get("instance") or ""))]
    sys.stderr.write(f"cluster: linked with '{rname}' ({base})\n")
    return link, members


def cluster_issue_ticket(target: dict, joiner: dict) -> str:
    """Ask `target` (a linked panel) to accept one pairing from `joiner` (another link of ours); returns
    the ticket. `since` (when we linked with the joiner) lets target see that an old removal is over."""
    ticket = secrets.token_urlsafe(24)
    form = {"from_instance": joiner["instance"], "since": int(joiner.get("created") or 0),
            "ticket_hash": hashlib.sha256(ticket.encode()).hexdigest()}
    try:
        cluster_call(target, "/api/cluster/expect", form)
    except ClusterTimeout:   # the same ticket again is harmless: retry a passing timeout once
        cluster_call(target, "/api/cluster/expect", form)
    return ticket


def _drop_links(instances: set, tombstone: bool = False) -> list:
    """Remove the links to these panels here (both directions). Returns the removed links."""
    def drop(st):
        gone = [l for l in st["links"] if l.get("instance") in instances]
        st["links"] = [l for l in st["links"] if l.get("instance") not in instances]
        st["pending"] = [p for p in st["pending"] if p.get("instance") not in instances]
        _prune_pending(st)   # panels only the removed members knew about
        if tombstone:
            for i in instances:
                st["removed"][i] = int(time.time())
        return gone
    with _CLUSTER_TICKETS_LOCK:
        for k, entry in list(_CLUSTER_TICKETS.items()):
            if entry[0] in instances or entry[2] in instances:
                _CLUSTER_TICKETS.pop(k, None)
    if not any(l.get("instance") in instances for l in load_cluster()["links"]):
        if tombstone:
            with LOCK:
                st = load_cluster()
                for i in instances:
                    st["removed"][i] = int(time.time())
                save_cluster(st)
        cluster_revoke_sso_tokens(instances)
        try:
            revoke_cluster_sessions(instances)
        except Exception as e:
            sys.stderr.write(f"cluster session revoke warning: {e}\n")
        try:
            _prune_cluster_client_nodes(instances=instances)
        except Exception as e:
            sys.stderr.write(f"cluster client nodes prune warning: {e}\n")
        return []
    _drop_stray_member_outbounds()
    gone = _cluster_commit(drop)
    cluster_revoke_sso_tokens(instances)
    try:
        revoke_cluster_sessions(instances)
    except Exception as e:
        sys.stderr.write(f"cluster session revoke warning: {e}\n")
    try:
        _prune_cluster_client_nodes(instances=instances)
    except Exception as e:
        sys.stderr.write(f"cluster client nodes prune warning: {e}\n")
    return gone


def cluster_leave_all(notify: bool = True, background: bool = False) -> tuple:
    """This panel leaves the cluster: first drop every link here (one reload), then tell each member
    (best effort). background=True (the page, 1.41): the members are told from a thread and the call
    returns at once. A member that is not reached drops its link by itself at its next check (this panel
    answers bad_token), or its owner removes it. Returns (number of links, names that could not be told;
    always empty in the background)."""
    links = load_cluster(strict=True)["links"]
    if not links:
        refresh_cluster_fragments()
        return 0, []
    cluster_stage("本机正在删除互联")
    _drop_links({l["instance"] for l in links})

    def tell() -> list:
        from concurrent.futures import ThreadPoolExecutor

        def notify_peer(l):
            try:
                cluster_call(l, "/api/cluster/leave", timeout=30)
            except Exception as e:
                sys.stderr.write(f"cluster: could not tell '{l.get('name')}' that this panel left: {e}\n")
                return l.get("name", "")
            return None

        with ThreadPoolExecutor(max_workers=min(8, len(links))) as pool:
            return [name for name in pool.map(notify_peer, links) if name is not None]

    if not notify:
        return len(links), []
    if background:
        threading.Thread(target=tell, name="cluster-leave-notify", daemon=True).start()
        return len(links), []
    return len(links), tell()


def _update_link(instance: str, **fields):
    """Store status fields on a link; a changed name is applied to the running config."""
    with LOCK:
        st = load_cluster()
        l = _link_by(st, instance=instance)
        if not l:
            return
        new_name = fields.pop("name", None)
        l.update(fields)
        rename = bool(new_name) and new_name != l.get("name") and not cluster_name_taken(new_name, keep={l.get("name")})
        if not rename:
            save_cluster(st)
            return
    old_name = l.get("name") or ""

    def ren(st2):
        x = _link_by(st2, instance=instance)
        if x:
            x.update(fields)
            x["name"] = new_name
    try:
        # 1.49: the user's groups / rules and Zashboard selections follow the new outbound name
        _cluster_commit(ren, renames={cluster_outbound_name(old_name): cluster_outbound_name(new_name)})
    except Exception as e:
        sys.stderr.write(f"cluster rename failed: {e}\n")
        if fields:
            # Keep non-name metadata (version, seen, ok) even when outbound rename fails.
            with LOCK:
                st3 = load_cluster()
                x = _link_by(st3, instance=instance)
                if x:
                    x.update(fields)
                    save_cluster(st3)


def cluster_migrate_links(only: set = None) -> list:
    """1.42: move links made before 1.42 (a dedicated inbound each) to the shared cluster inbound: tell
    the member its new node (/api/cluster/node, staged inside cluster_batch), then drop the old inbound
    here. A member before 1.42 does not know that request (401/404): its link keeps its own inbound
    and is tried again later. only: instances to try (None: all). Returns the names moved."""
    moved = []
    for l in list(load_cluster()["links"]):
        if not _link_legacy(l) or (only is not None and l["instance"] not in only):
            continue
        inb = _cluster_new_inbound()
        try:
            status, obj, _ = cluster_http(l["url"], "/api/cluster/node", {
                **_link_auth(l), "port": inb["port"], "uuid": inb["uuid"], "encryption": inb["_enc"],
                **({"defer": "1"} if _deferring() else {})}, timeout=60)
        except ClusterError as e:
            sys.stderr.write(f"cluster: moving '{l.get('name')}' to the shared inbound failed: {e}\n")
            continue
        if status != 200 or not obj or not obj.get("ok"):
            continue   # a member before 1.42, or it refused: its link keeps its own inbound for now

        def switch(st, inst=l["instance"], uid=inb["uuid"]):
            x = _link_by(st, instance=inst)
            if x:
                x["in"] = {"uuid": uid}
        _cluster_commit(switch)
        if isinstance(getattr(_CLUSTER_BATCH, "touch", None), set):
            _CLUSTER_BATCH.touch.add(l["instance"])
        moved.append(l.get("name", ""))
    return moved


def start_cluster_migration(delay: float = 30, every: float = 900):
    """On panel start: while links made before 1.42 remain, move them (one batch, one reload per panel)
    whenever no other cluster job runs. Members that are still old are retried every 15 minutes."""
    if not any(_link_legacy(l) for l in load_cluster()["links"]):
        return None

    def loop():
        time.sleep(delay)
        while any(_link_legacy(l) for l in load_cluster()["links"]):
            if _CLUSTER_OP_LOCK.acquire(blocking=False):
                try:
                    with cluster_batch():
                        moved = cluster_migrate_links()
                    if moved:
                        sys.stderr.write("cluster: moved to the shared inbound: {}\n".format(", ".join(moved)))
                except Exception as e:
                    sys.stderr.write(f"cluster: migration failed: {e}\n")
                finally:
                    _CLUSTER_OP_LOCK.release()
            time.sleep(every)
    t = threading.Thread(target=loop, name="cluster-migrate", daemon=True)
    t.start()
    return t


def cluster_sync() -> dict:
    """Check every member and bring the cluster to a full mesh. Call with _CLUSTER_OP_LOCK held.

    1. ask each member for its member list (also tells it our current name and URL);
    2. link this panel with every panel it does not know yet (a member that knows it issues a ticket);
    3. link members with each other where a link is missing (we issue the ticket, they connect).
    Members that are offline are left as they are and reported; a later check retries."""
    rep = {"linked": [], "meshed": 0, "failed": [], "dropped": [], "offline": []}
    me = cluster_instance_id()
    views = {}
    st = load_cluster()
    removed = dict(st["removed"])
    departures = {}
    revoked = set()
    for l in list(st["links"]):
        cluster_stage(f"正在检查「{l.get('name', '')}」")
        try:
            obj = cluster_call(l, "/api/cluster/status", {"name": local_node_name(), "url": local_cluster_url(), "version": VERSION}, timeout=20)
        except ClusterRemoteError as e:
            if e.code == "bad_token":   # the other side removed us: forget the link here too
                _drop_links({l["instance"]})
                revoked.add(l["instance"])
                rep["dropped"].append(l.get("name", ""))
                continue
            _update_link(l["instance"], ok=False, error=str(e))
            rep["offline"].append(l.get("name", ""))
            continue
        except ClusterError as e:
            _update_link(l["instance"], ok=False, error=str(e))
            rep["offline"].append(l.get("name", ""))
            continue
        try:
            name = validate_peer_name(obj.get("name"))
        except ValueError:
            name = None
        if l.get("product") != "singgate" and isinstance(obj.get("removed"), dict):
            now = int(time.time())
            for inst, ts in obj["removed"].items():
                if isinstance(ts, int) and now - CLUSTER_TOMBSTONE_TTL < ts <= now + 60:
                    departures[inst] = max(departures.get(inst, 0), ts)
        views[l["instance"]] = [m for m in (obj.get("members") or [])
                                if isinstance(m, dict) and _INST_RE.fullmatch(str(m.get("instance") or ""))]
        _update_link(l["instance"], ok=True, error="", seen=int(time.time()),
                     version=str(obj.get("version") or ""), **({"name": name} if name else {}))

    recovered = recover_addresses(views)
    for member in load_cluster()["links"]:
        if member["instance"] in recovered and member["name"] in rep["offline"]:
            rep["offline"].remove(member["name"])
    # An offline peer may have missed leave. Require an explicit departure from
    # another native member. A live link or a newer pairing takes precedence.
    for peer in load_cluster()["links"]:
        inst = peer["instance"]
        if (inst not in views and inst not in recovered and peer.get("product") != "singgate" and inst in departures
                and peer.get("created", 0) <= departures[inst]):
            _drop_links({inst}, tombstone=True)
            removed.update(load_cluster()["removed"])
            name = peer.get("name", "")
            if name in rep["offline"]:
                rep["offline"].remove(name)
            rep["dropped"].append(name)

    # 1.42: members that answered and still use a dedicated inbound here move to the shared one
    try:
        cluster_migrate_links(only=set(views))
    except ClusterCancelled:
        raise
    except Exception as e:
        sys.stderr.write(f"cluster: migration during 检查 failed: {e}\n")

    def is_removed(m) -> bool:
        ts = removed.get(m["instance"])
        return bool(ts) and float(m.get("since") or 0) <= ts

    # A removed panel still listed by a member that was offline at the time: tell that member now.
    for holder, mem in views.items():
        for m in mem:
            if is_removed(m):
                l = _link_by(load_cluster(), instance=holder)
                if l:
                    try:
                        cluster_call(l, "/api/cluster/forget", {"target": m["instance"]})
                    except ClusterError:
                        pass
        views[holder] = [m for m in mem if not is_removed(m)]
    # A newer link to a removed panel means somebody added it back: the tombstone no longer applies.
    revived = {m["instance"] for mem in views.values() for m in mem if m["instance"] in removed}
    if revived:
        with LOCK:
            st = load_cluster()
            for i in revived:
                st["removed"].pop(i, None)
            save_cluster(st)

    # 2. link this panel with panels it does not know yet. Every member that knows one can vouch for us:
    #    when the first cannot reach it (offline, firewall), the next one is asked.
    unknown = {}
    for holder, mem in views.items():
        for m in mem:
            inst = m["instance"]
            if inst == me or inst in revoked or _link_by(load_cluster(), instance=inst):
                continue
            u = unknown.setdefault(inst, {"name": str(m.get("name") or ""), "url": str(m.get("url") or ""), "via": []})
            u["via"].append(holder)
    pending = {}
    for inst, u in unknown.items():
        if _link_by(load_cluster(), instance=inst):   # it linked with us meanwhile
            continue
        error, cut_off = "", []
        for holder in u["via"]:
            broker = _link_by(load_cluster(), instance=holder)
            if not broker:
                continue
            bname = broker.get("name", "")
            cluster_stage(f"正在通过「{bname}」和「{u['name']}」互联")
            try:
                obj = cluster_call(broker, "/api/cluster/introduce", {"target": inst}, timeout=60)
            except ClusterRemoteError as e:
                if e.code == "unreachable":   # the member we asked cannot reach it either
                    cut_off.append(bname)
                    error = "「{}」现在也连不上它：{}".format("、".join(cut_off), e.remote_msg or str(e))
                else:
                    error = str(e)
                continue
            except ClusterError as e:
                error = str(e)
                continue
            try:
                link, theirs = cluster_pair(normalize_panel_url(str(obj.get("url") or "")), {"ticket": str(obj.get("ticket") or "")},
                                            expect_instance=inst)
            except ClusterError as e:
                error = str(e)   # this panel cannot reach it: another member's ticket would not help
                break
            views[inst] = theirs
            rep["linked"].append(link["name"])
            error = ""
            break
        if error or not _link_by(load_cluster(), instance=inst):
            pending[inst] = {"instance": inst, "name": u["name"], "url": u["url"], "via": list(u["via"]),
                             "error": error or "集群成员不存在"}
            rep["failed"].append(u["name"])

    # 3. link members with each other
    links = [l for l in load_cluster()["links"] if l["instance"] in views]
    missing = {l["instance"]: [] for l in links}
    for i, p in enumerate(links):
        for q in links[i + 1:]:
            p_knows = {m["instance"] for m in views.get(p["instance"], [])}
            q_knows = {m["instance"] for m in views.get(q["instance"], [])}
            if q["instance"] in p_knows or p["instance"] in q_knows:
                continue
            cluster_stage(f"正在让「{p.get('name', '')}」和「{q.get('name', '')}」互联")
            try:
                ticket = cluster_issue_ticket(q, p)
                cluster_call(p, "/api/cluster/connect", {"target_url": q["url"], "target_instance": q["instance"],
                                                         "target_since": int(q.get("created") or 0),
                                                         "ticket": ticket, **({"defer": "1"} if _deferring() else {})},
                             timeout=180, fallback="成员之间互联失败")
                if isinstance(getattr(_CLUSTER_BATCH, "touch", None), set):   # both staged the new link
                    _CLUSTER_BATCH.touch.update({p["instance"], q["instance"]})
                views[p["instance"]].append({"instance": q["instance"]})
                rep["meshed"] += 1
            except ClusterError as e:
                missing[p["instance"]].append(q.get("name", ""))
                missing[q["instance"]].append(p.get("name", ""))
                rep["failed"].append(f"{p.get('name', '')} ↔ {q.get('name', '')}")
                sys.stderr.write(f"cluster: mesh {p.get('name')} <-> {q.get('name')} failed: {e}\n")
    with LOCK:
        st = load_cluster()
        for l in st["links"]:
            if l["instance"] in missing:
                l["missing"] = sorted(set(missing[l["instance"]]))
        st["pending"] = [v for k, v in pending.items() if not _link_by(st, instance=k)]
        save_cluster(st)
    return rep


def cluster_report_text(rep: dict) -> str:
    parts = []
    if rep["linked"]:
        parts.append("已自动和「{}」互联".format("、".join(rep["linked"])))
    if rep["meshed"]:
        parts.append(f"补上了 {rep['meshed']} 条成员之间的互联")
    if rep["dropped"]:
        parts.append("「{}」已把本机移出集群，本机这边也已删除".format("、".join(rep["dropped"])))
    if rep["offline"]:
        parts.append("「{}」暂时连接失败".format("、".join(rep["offline"])))
    if rep["failed"]:
        parts.append(f"有 {len(rep['failed'])} 条互联没有完成，原因见成员列表，恢复后点「检查」重试")
    return "；".join(parts)


CLUSTER_WATCH_EVERY = 3600        # 1.49: seconds between two background checks of the members
_WATCH = {"on": False}            # the background check holds _CLUSTER_OP_LOCK (a user job takes over)
CLUSTER_WATCH_SPREAD = 900        # plus up to this many seconds at random, so panels do not all ask at once


def cluster_watch_once() -> dict:
    """1.49: the background check (call with _CLUSTER_OP_LOCK held). Light, no new links:
      1. this panel: the live config's cluster entries match cluster.json (refresh_cluster_fragments):
         a "|Cluster" outbound of a member that is gone is removed, a renamed one follows;
      2. every member: ask it (also tells it our name); it no longer knows us (it left, or removed us,
         while one side was offline) -> drop the link here, so both sides end up without each other;
         it has a new name -> rename its outbound. An offline member is only marked, never dropped.
    A user's cluster job takes over: the round stops before the next member (_CLUSTER_CANCEL). One
    member's failure (e.g. the user's custom config refuses the change) is recorded on its link and
    does not stop the others. Returns {"dropped", "renamed", "offline", "failed"} (names)."""
    rep = {"dropped": [], "renamed": [], "offline": [], "failed": []}
    try:
        refresh_cluster_fragments()
    except Exception as e:
        sys.stderr.write(f"cluster watch: refresh failed: {e}\n")
    try:
        active_insts = {l.get("instance") for l in load_cluster(strict=True)["links"] if l.get("instance")}
        _prune_cluster_client_nodes(keep_instances=active_insts)
    except Exception as e:
        sys.stderr.write(f"cluster watch: client nodes prune failed: {e}\n")
    address_views = {}
    for l in list(load_cluster()["links"]):
        if _CLUSTER_CANCEL.is_set():
            break
        try:
            try:
                obj = cluster_call(l, "/api/cluster/status",
                                   {"name": local_node_name(), "url": local_cluster_url(), "version": VERSION}, timeout=15)
            except ClusterRemoteError as e:
                if e.code == "bad_token":   # the other side has no link with us any more
                    _drop_links({l["instance"]})
                    rep["dropped"].append(l.get("name", ""))
                    continue
                _update_link(l["instance"], ok=False, error=str(e))
                rep["offline"].append(l.get("name", ""))
                continue
            except ClusterError as e:
                _update_link(l["instance"], ok=False, error=str(e))
                rep["offline"].append(l.get("name", ""))
                continue
            address_views[l["instance"]] = [m for m in (obj.get("members") or []) if isinstance(m, dict)]
            try:
                name = validate_peer_name(obj.get("name"))
            except ValueError:
                name = None
            if name and name != l.get("name"):
                rep["renamed"].append(name)
            _update_link(l["instance"], ok=True, error="", seen=int(time.time()),
                         version=str(obj.get("version") or ""), **({"name": name} if name else {}))
            # If we imported any client nodes from this online member, reconcile deletions & credential updates.
            # Offline/error responses are ignored so transient outages never remove client nodes.
            if any(cn.get("instance") == l["instance"] for cn in (load_client_routing().get("cluster_nodes") or [])):
                try:
                    inb_resp = cluster_call(l, "/api/cluster/inbounds", {}, timeout=10)
                    if inb_resp.get("ok") and isinstance(inb_resp.get("nodes"), list):
                        resp_name = str(inb_resp.get("name") or name or l.get("name") or "").strip()
                        norm_nodes = []
                        raw_nodes = inb_resp["nodes"]
                        if l.get("product") == "singgate":
                            validate_snapshot(raw_nodes)
                        for it in raw_nodes:
                            if not isinstance(it, dict):
                                continue
                            nd = dict(it)
                            raw_cli = nd.pop("client", None)
                            if l.get("product") == "singgate":
                                raw_cli = mixed_client(it)
                            if (not nd.get("pending_reload") and not nd.get("pending_delete")
                                    and isinstance(raw_cli, dict) and raw_cli.get("type") and raw_cli.get("server")):
                                nd["_client"] = {k: v for k, v in raw_cli.items() if k != "skip-cert-verify"}
                            norm_nodes.append(nd)
                        _sync_cluster_client_nodes_from_members([{
                            "instance": l["instance"],
                            "name": resp_name,
                            "ok": True,
                            "_nodes_authoritative": True,
                            "nodes": norm_nodes,
                        }])
                except ClusterError:
                    pass
        except Exception as e:   # this member only (e.g. the custom config refuses dropping it)
            rep["failed"].append(l.get("name", ""))
            sys.stderr.write(f"cluster watch: '{l.get('name')}': {e}\n")
            try:
                _update_link(l["instance"], ok=False, error=str(e)[:300])
            except Exception:
                pass
    if rep["offline"]:
        recover_addresses(address_views)
    return rep


def start_cluster_watch(delay: float = 300, every: float = CLUSTER_WATCH_EVERY):
    """1.49: on panel start, run cluster_watch_once about once an hour (every + a random part of
    CLUSTER_WATCH_SPREAD, so the members of a big cluster spread out) whenever no other cluster job runs
    (a check / add / leave in progress is never disturbed: that round is skipped). Each round is one small
    HTTPS request per member; the core is reloaded only when something was dropped or renamed."""
    def loop():
        time.sleep(delay + secrets.randbelow(CLUSTER_WATCH_SPREAD + 1))
        while True:
            if _CLUSTER_OP_LOCK.acquire(blocking=False):
                _CLUSTER_CANCEL.clear()
                _WATCH["on"] = True
                try:
                    rep = cluster_watch_once()
                    if rep["dropped"] or rep["renamed"]:
                        sys.stderr.write("cluster watch: dropped {}; renamed {}\n".format(
                            ", ".join(rep["dropped"]) or "-", ", ".join(rep["renamed"]) or "-"))
                except Exception as e:
                    sys.stderr.write(f"cluster watch failed: {e}\n")
                finally:
                    _WATCH["on"] = False
                    _CLUSTER_OP_LOCK.release()
            time.sleep(every + secrets.randbelow(CLUSTER_WATCH_SPREAD + 1))
    t = threading.Thread(target=loop, name="cluster-watch", daemon=True)
    t.start()
    return t


def cluster_push_name_async():
    """After the local node name changes: tell every member now (they rename our outbound)."""
    def run_push():
        with _CLUSTER_OP_LOCK:
            for l in load_cluster()["links"]:
                try:
                    cluster_call(l, "/api/cluster/status", {"name": local_node_name(), "url": local_cluster_url()}, timeout=20)
                except ClusterError as e:
                    sys.stderr.write(f"cluster: name push to '{l.get('name')}' failed: {e}\n")
    threading.Thread(target=run_push, name="cluster-name-push", daemon=True).start()

