"""Strict common node conversion for mixed cluster inventory only."""
import ipaddress
import re

_NAME = re.compile(r"[A-Za-z0-9._-]{1,48}")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_HOST = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]{0,251}[a-zA-Z0-9])?")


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
        if any(n.get(k) for k in ("sni", "uuid", "cc", "username", "protocol")):
            return None
        return {**out, "type": "ss", "cipher": "aes-256-gcm"}
    if kind == "naive":
        username = n.get("username")
        proto = n.get("protocol") or "https"
        if (not isinstance(username, str) or not 1 <= len(username.encode()) <= 64
                or any(x in username for x in ":\r\n\x00")
                or not _host(n.get("sni")) or proto not in ("https", "quic")
                or n.get("uuid") or n.get("cc")):
            return None
        return {**out, "type": "naive", "username": username, "sni": n["sni"],
                "protocol": proto, "udp-over-tcp": True}
    if kind not in ("hysteria2", "tuic", "anytls") or not _host(n.get("sni")) or n.get("username") or n.get("protocol"):
        return None
    out["sni"] = n["sni"]
    if kind == "hysteria2":
        out["fast-open"] = True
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
    if not isinstance(cli, dict):
        return bare
    types = {"shadowsocks":"ss","hysteria2":"hysteria2","anytls":"anytls","tuic":"tuic","naive":"naive"}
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
    obj = {**bare, **{k:cli[k] for k in ("server","port","username","password","sni","uuid","protocol") if k in cli}}
    if kind == "naive":
        if not obj.get("sni") and obj.get("server"):
            obj["sni"] = obj["server"]
        if not obj.get("protocol"):
            obj["protocol"] = "https"
    if kind == "tuic":
        obj["cc"] = cli.get("congestion-controller") or "bbr"
    return obj if mh_proxy(obj) else bare


def mixed_client(row):
    if row.get("incompatible"):
        return None
    return mh_proxy(neutral(row))


def validate_snapshot(nodes):
    """A malformed or ambiguous snapshot cannot confirm a deletion."""
    if not isinstance(nodes, list) or len(nodes) > 256:
        raise ValueError("invalid node list")
    seen = set()
    for row in nodes:
        if not isinstance(row, dict) or not row.get("name") or not row.get("kind") or not row.get("key") or row["key"] in seen:
            raise ValueError("invalid node")
        seen.add(row["key"])
    return nodes
