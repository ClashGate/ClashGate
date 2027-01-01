"""Node, inbound, session, and config generation. Moved out of panel.py unchanged."""
import sys
import base64
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
try:
    import grp
except ImportError:  # pragma: no cover (non-POSIX)
    grp = None

from routing_mgr import RoutingManager, parse_yaml_document_factory


def bind():
    """Copy path constants from the panel module. Imported after those exist."""
    mod = sys.modules.get("panel") or sys.modules.get("__main__")
    if mod is None:
        return
    g = globals()
    for key, val in mod.__dict__.items():
        if key.startswith("__") or key in g:
            continue
        g[key] = val


bind()


def pick_reality_sni() -> str:
    return random.choice(REALITY_SNI_POOL)


_SNI_HOST = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
)


def resolve_sni(form: dict) -> str:
    """Use the SNI typed on the add-node form, or a random built-in domain if blank."""
    raw = (form.get("sni") or "").strip().lower().rstrip(".")
    if not raw:
        return pick_reality_sni()
    if "://" in raw or "/" in raw:
        raise ValueError("SNI 无效，请填写域名，或留空从内置域名池随机抽取")
    if ":" in raw:
        host, _, port = raw.rpartition(":")
        if port.isdigit():
            raw = host
    if not _SNI_HOST.fullmatch(raw):
        raise ValueError("SNI 无效，请填写域名，或留空从内置域名池随机抽取")
    return raw

def check_reality_dest(host: str, timeout: float = 6.0):
    """Reality forwards unknown visitors to host:443 and borrows its TLS 1.3 handshake: the site must
    be reachable from this server and speak TLS 1.3, or the node is added but never connects.
    Raises ValueError with a beginner-readable reason."""
    import ssl
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    try:
        with socket.create_connection((host, 443), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host):
                pass
    except (OSError, ssl.SSLError, ValueError) as e:
        reason = str(getattr(e, "reason", None) or e or type(e).__name__)
        # args[1]: the raw reason, shown folded under "Details".
        raise ValueError(f"无法从服务器用 TLS 1.3 连接 {host}:443，请换一个网站，或留空从内置域名池随机抽取", reason) from None


TYPES = (
    "vless-reality", "vless-enc", "vless-xhttp", "shadowsocks", "hysteria2", "snell",
    "anytls", "tuic", "naive", "trusttunnel", "shadowquic", "mieru", "sudoku", "http", "socks",
)
DEFAULT_NODE_NAMES = {
    "vless-reality": "VlessReality",
    "vless-enc": "VlessEnc",
    "vless-xhttp": "VlessXhttp",
    "shadowsocks": "Shadowsocks",
    "hysteria2": "Hysteria2",
    "snell": "SnellV6",
    "anytls": "AnyTLS",
    "tuic": "TUIC",
    "trusttunnel": "TrustTunnel",
    "shadowquic": "ShadowQUIC",
    "mieru": "Mieru",
    "naive": "NaiveProxy",
    "sudoku": "Sudoku",
    "http": "HTTP",
    "socks": "SOCKS5",
}
PROTOCOL_DESCRIPTIONS = {
    "vless-reality": "免证书的新一代协议",
    "vless-enc": "用来替代 SS 的新一代裸奔协议",
    "vless-xhttp": "XHTTP 传输的 VLESS，内置量子加密，支持 CDN",
    "shadowsocks": "经典轻量级加密协议，默认锁定 aes-256-gcm",
    "hysteria2": "新一代 UDP 协议",
    "snell": "轻量高效的私有协议，内置基于 PSK 的流量整形",
    "anytls": "内置随机填充与随机指纹的新一代 TLS 协议",
    "tuic": "基于 QUIC 的低延迟 UDP 协议",
    "trusttunnel": "基于标准 HTTP/2 与 HTTP/3 的高隐蔽 TLS 隧道协议",
    "shadowquic": "免证书的新一代 QUIC 协议，内置随机 JLS 伪装",
    "mieru": "抗深度包检测（DPI）的混淆传输代理协议",
    "naive": "HTTPS 代理，支持 UDP over TCP，需证书",
    "sudoku": "数独流量变换抗审查协议",
    "http": "通用 HTTP / HTTPS 代理协议",
    "socks": "通用 SOCKS5 代理协议，支持 UDP 转发",
}
ANYTLS_FP_POOL = ("chrome", "safari", "firefox", "ios")
CERT_TYPES = ("naive", "hysteria2", "trusttunnel", "anytls", "tuic", "vless-xhttp")
# 1.45: VLESS XHTTP is an advanced node; only the custom server mode offers it.
CUSTOM_ONLY_TYPES = ("vless-xhttp",)
XHTTP_MODES = ("auto", "stream-one", "stream-up", "packet-up")


def random_anytls_padding() -> str:
    """Generate a randomized AnyTLS padding scheme internally."""
    stop = random.randint(6, 9)
    p0 = random.randint(30, 60)
    p1_lo = random.randint(100, 160)
    p1_hi = random.randint(320, 450)
    p2_a = f"{random.randint(300, 400)}-{random.randint(500, 600)}"
    p2_b = f"{random.randint(500, 600)}-{random.randint(950, 1150)}"
    p2_c = f"{random.randint(550, 650)}-{random.randint(1100, 1300)}"
    p2_d = f"{random.randint(450, 550)}-{random.randint(900, 1100)}"
    p3_fixed = random.randint(10, 18)
    p3_range = f"{random.randint(400, 500)}-{random.randint(850, 1050)}"
    lines = [
        f"stop={stop}",
        f"0={p0}-{p0}",
        f"1={p1_lo}-{p1_hi}",
        f"2={p2_a},c,{p2_b},c,{p2_c},c,{p2_d}",
        f"3={p3_fixed}-{p3_fixed},{p3_range}",
    ]
    for idx in range(4, stop):
        lo = random.randint(400, 550)
        hi = random.randint(950, 1250)
        lines.append(f"{idx}={lo}-{hi}")
    return "\n".join(lines)

LOCK = threading.Lock()


# ---------------------------------------------------------------- legacy migration & helpers
def resolve_mihomo_bin() -> str:
    env_bin = os.environ.get("MIHOMO_BIN")
    if env_bin:
        return env_bin
    if os.path.isfile(CS_ROOT + "/mihomo") and os.access(CS_ROOT + "/mihomo", os.X_OK):
        return CS_ROOT + "/mihomo"
    return "/usr/local/bin/mihomo"


def resolve_template_path(rel_path: str) -> str:
    p1 = CS_ROOT + "/" + rel_path
    if os.path.isfile(p1):
        return p1
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p2 = os.path.join(here, rel_path)
    return p2 if os.path.isfile(p2) else p1


def resolve_certctl_path() -> str:
    if os.path.isfile(CERTCTL):
        return CERTCTL
    return resolve_template_path("scripts/certctl.sh")


_ROUTING = None


def _seed_dir() -> str:
    p1 = CS_ROOT + "/resources/routing"
    if os.path.isdir(p1):
        return p1
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p2 = os.path.join(here, "resources", "routing")
    return p2 if os.path.isdir(p2) else p1


def _beginner_routing_state(st: dict) -> dict:
    """Hide system groups (Node Select / Final) and raw YAML from the beginner routing UI."""
    st = dict(st or {})
    st["groups"] = [
        {k: v for k, v in g.items() if k != "yaml"}
        for g in (st.get("groups") or [])
        if (g.get("role") or "policy") not in ("select", "final")
    ]
    return st


def _localize_fields(obj, keys, lang: str):
    """Translate Chinese status/error strings in a state dict for en/ru/fa clients."""
    if not isinstance(obj, dict) or lang not in ("en", "ru", "fa"):
        return obj
    out = dict(obj)
    for k in keys:
        if isinstance(out.get(k), str) and out[k]:
            out[k] = _tr_msg(out[k], lang)
    return out


def _localize_routing_state(st: dict, lang: str) -> dict:
    st = _localize_fields(st, ("error",), lang)
    if isinstance(st, dict) and lang in ("en", "ru", "fa"):
        st["groups"] = [_localize_fields(g, ("error",), lang) for g in (st.get("groups") or [])]
    return st


def get_routing() -> RoutingManager:
    global _ROUTING
    if _ROUTING is None:
        parse_doc = parse_yaml_document_factory(parse_yaml_lines, strip_yaml_comment)
        _ROUTING = RoutingManager(
            routing_json=ROUTING_JSON,
            routing_dir=ROUTING_DIR,
            frag_rule_providers=FRAG_RULE_PROVIDERS,
            frag_proxy_groups=FRAG_PROXY_GROUPS,
            frag_rules=FRAG_RULES,
            seed_dir=_seed_dir(),
            parse_yaml_document=parse_doc,
            dump_yaml_map=dump_yaml_map,
            yaml_scalar=yaml_scalar,
            atomic_write=atomic_write,
            extract_top_level_yaml_section=extract_top_level_yaml_section,
            replace_top_level_yaml_section=replace_top_level_yaml_section,
        )
    return _ROUTING


def ensure_unified_root():
    """Ensure /etc/clashgate and client directory exist."""
    os.makedirs(CS_ROOT, mode=0o775, exist_ok=True)
    os.makedirs(CLIENT_DIR, mode=0o700, exist_ok=True)
    # Mihomo (group mihomo) writes its caches here; the sticky bit stops it from renaming or
    # deleting root-owned files (binary, scripts, env, panel config) in this directory.
    try:
        st = os.stat(CS_ROOT)
        if st.st_mode & 0o020 and not st.st_mode & 0o1000:
            os.chmod(CS_ROOT, (st.st_mode & 0o7777) | 0o1000)
    except OSError:
        pass


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PBKDF2_ITER)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITER, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        assert algo == "pbkdf2_sha256"
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


def read_env() -> dict:
    env = {}
    try:
        with open(ENV_FILE) as f:
            for line in f:
                m = re.match(r"^([A-Z_]+)=(.*)$", line.strip())
                if m:
                    val = m.group(2).strip()
                    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                        val = val[1:-1]
                    env[m.group(1)] = val
    except FileNotFoundError:
        pass
    return env


def run(cmd, timeout=30, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:
        return 127, str(e)


# Mihomo v1.19.36 may defer HY2 TCP success until the target writes back.
# Fast Open lets compatible clients send the first payload without waiting for it.
def _normalize_hy2_client(client):
    if client.get("type") == "hysteria2":
        client.pop("tfo", None)
        client["fast-open"] = True


def _clean_inbounds(items) -> list:
    out = []
    seen_names = set()
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("client"), dict):
            item["client"].pop("skip-cert-verify", None)
            _normalize_hy2_client(item["client"])
            if item.get("name"):
                nm = str(item["name"])
                item["client"]["name"] = nm
                if nm in seen_names:
                    continue
                seen_names.add(nm)
            out.append(item)
    return out


def load_inbounds() -> list:
    try:
        with open(INBOUNDS) as f:
            return _clean_inbounds(json.load(f))
    except FileNotFoundError:
        return []


def load_server_proxies() -> list:
    try:
        with open(PROXIES_JSON) as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
    except FileNotFoundError:
        pass
    try:
        with open(FRAG_PROXIES) as f:
            raw = f.read().strip()
            if raw:
                return parse_mihomo_proxies("proxies:\n" + raw)
    except Exception:
        pass
    return []


def load_proxy_providers() -> dict:
    try:
        with open(PROVIDERS_JSON) as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except FileNotFoundError:
        pass
    return {}


def is_custom_config_mode() -> bool:
    try:
        return os.path.isfile(CUSTOM_CONF) and os.path.getsize(CUSTOM_CONF) > 0
    except OSError:
        return False


def _parse_nodes_tsv(text: str) -> list:
    rows = []
    for line in (text or "").splitlines():
        p = line.split("\t")
        if len(p) >= 7:
            rows.append({
                "name": p[0], "port": int(p[1]), "uuid": p[2],
                "priv": p[3], "pub": p[4], "sid": p[5], "sni": p[6],
                "dec": p[7] if len(p) >= 8 else "",
                "enc": p[8] if len(p) >= 9 else "",
            })
    return rows


def read_nodes() -> list:
    try:
        with open(NODES_TSV) as f:
            return _parse_nodes_tsv(f.read())
    except FileNotFoundError:
        return []


def live_nodes_and_inbounds() -> tuple:
    """(nodes, inbounds) as Mihomo is running them. With unsaved drafts the files on disk
    already hold the draft, so read the pre-draft baseline snapshot instead; the
    subscription must not hand out nodes / credentials the server is not serving yet."""
    try:
        if load_pending_reload()["items"] and os.path.isfile(PENDING_BASELINE_JSON):
            with open(PENDING_BASELINE_JSON) as f:
                files = json.load(f).get("files") or {}
            if NODES_TSV in files and INBOUNDS in files:
                inb_txt = files.get(INBOUNDS)
                return (_parse_nodes_tsv(files.get(NODES_TSV) or ""),
                        _clean_inbounds(json.loads(inb_txt) if inb_txt else []))
    except Exception as e:
        sys.stderr.write(f"live state from draft baseline failed, using current files: {e}\n")
    return read_nodes(), load_inbounds()


_CTRL_PORT_PATS = (
    r'^\s*external-controller-tls\s*:\s*["\']?(?:\[[^\]]+\]|[^"\':\s]+):(\d+)',
    r'^\s*external-controller\s*:\s*["\']?(?:\[[^\]]+\]|[^"\':\s]+):(\d+)',
)


def parse_controller_port_text(txt: str):
    """Extract controller port (IPv4/IPv6/hostname) from YAML text, or None."""
    for pat in _CTRL_PORT_PATS:
        m = re.search(pat, txt or "", re.M)
        if m:
            p = int(m.group(1))
            if 1 <= p <= 65535:
                return p
    return None


def get_controller_port(env: dict = None) -> int:
    if is_custom_config_mode():
        try:
            with open(CUSTOM_CONF) as f:
                p = parse_controller_port_text(f.read())
            if p is not None:
                return p
        except Exception:
            pass
    if env is None:
        env = read_env()
    try:
        p = int(env.get("CONTROLLER_PORT") or 0)
        if 1 <= p <= 65535:
            return p
    except ValueError:
        pass
    try:
        with open(CONF) as f:
            p = parse_controller_port_text(f.read())
        if p is not None:
            return p
    except Exception:
        pass
    return 7896


def extract_yaml_secret(raw_yaml: str):
    """Extract top-level `secret:` scalar from raw YAML without truncating on `#` or `%` inside quotes."""
    for raw_line in raw_yaml.splitlines():
        expanded = raw_line.expandtabs(2)
        stripped = expanded.lstrip(" ")
        indent = len(expanded) - len(stripped)
        if indent != 0 or not stripped or stripped.startswith("#"):
            continue
        cleaned = strip_yaml_comment(stripped)
        k, sep, v = split_kv(cleaned)
        if sep and k == "secret":
            val = parse_scalar(v, "secret")
            return "" if val is None else str(val)
    return None


def get_mihomo_secret(env: dict = None) -> str:
    if is_custom_config_mode():
        try:
            with open(CUSTOM_CONF) as f:
                sec = extract_yaml_secret(f.read())
            if sec is not None:
                return sec
        except Exception:
            pass
    if env is None:
        env = read_env()
    return env.get("MIHOMO_SECRET", "")


def used_ports(env) -> set:
    ports = {80, 443, int(env.get("PANEL_PORT", "0") or 0), get_controller_port(env)}
    ports |= {n["port"] for n in read_nodes()}
    ports |= {i["port"] for i in load_inbounds()}
    ports |= cluster_reserved_ports() | set(_CLUSTER_PORT_HOLD)
    return ports


def port_is_available(port: int, protos=("tcp",)) -> bool:
    """True if a new listener can bind the port on the server's address family (no SO_REUSEADDR).

    used_ports() only knows this panel's reserved ports. On a host that also has other
    processes (or TIME_WAIT leftovers), bind() is the check that matches listen errors.
    """
    fam = socket.AF_INET6 if ipv6_bind() else socket.AF_INET
    addr = "::" if fam == socket.AF_INET6 else "0.0.0.0"
    for proto in protos:
        stype = socket.SOCK_DGRAM if proto == "udp" else socket.SOCK_STREAM
        try:
            s = socket.socket(fam, stype)
        except OSError:
            return False
        try:
            s.bind((addr, int(port)))
        except OSError:
            return False
        finally:
            s.close()
    return True


def _protos_for_kind(kind: str, listener=None):
    if listener and kind == "sudoku":
        mode = listener.get("udp-mode")
        if mode == "off":
            return ("tcp",)
        if mode == "force":
            return ("udp",)
    if listener and kind == "naive":
        network = listener.get("network") or ["tcp"]
        return tuple(proto for proto in ("tcp", "udp") if proto in network)
    if kind in ("hysteria2", "tuic", "shadowquic"):
        return ("udp",)
    if kind in ("shadowsocks", "snell", "naive", "sudoku", "trusttunnel", "mieru", "socks"):
        return ("tcp", "udp")
    return ("tcp",)


def pick_port(env, kind: str = "", listener=None) -> int:
    used = used_ports(env)
    protos = _protos_for_kind(kind, listener) if kind else ("tcp",)
    for _ in range(1000):
        p = random.randint(20000, 39999)
        if p not in used and port_is_available(p, protos):
            return p
    raise RuntimeError("没有可用的随机端口")


def reality_keypair():
    rc, out = run([resolve_mihomo_bin(), "generate", "reality-keypair"])
    priv = re.search(r"PrivateKey:\s*(\S+)", out)
    pub = re.search(r"PublicKey:\s*(\S+)", out)
    if rc != 0 or not priv or not pub:
        raise RuntimeError("Reality 密钥对生成失败：" + out)
    return priv.group(1), pub.group(1)


def sudoku_keypair():
    rc, out = run([resolve_mihomo_bin(), "generate", "sudoku-keypair"])
    priv = re.search(r"PrivateKey:\s*(\S+)", out)
    pub = re.search(r"PublicKey:\s*(\S+)", out)
    if rc == 0 and priv and pub:
        return priv.group(1), pub.group(1)
    u = str(uuidlib.uuid4())
    return u, u


def vless_x25519_keypair():
    rc, out = run([resolve_mihomo_bin(), "generate", "vless-x25519"])
    dec = re.search(r'\[Server\]\s*decryption:\s*"([^"]+)"', out)
    enc = re.search(r'\[Client\]\s*encryption:\s*"([^"]+)"', out)
    if rc != 0 or not dec or not enc:
        raise RuntimeError("VLESS 加密密钥生成失败：" + out)
    return dec.group(1), enc.group(1)


def vless_mlkem768_keypair():
    """1.45: (server decryption, client encryption) with an ML-KEM-768 key (`mihomo generate
    vless-mlkem768`): mlkem768x25519plus.native.600s.<seed> / mlkem768x25519plus.native.0rtt.<client key>."""
    rc, out = run([resolve_mihomo_bin(), "generate", "vless-mlkem768"])
    dec = re.search(r'\[Server\]\s*decryption:\s*"([^"]+)"', out)
    enc = re.search(r'\[Client\]\s*encryption:\s*"([^"]+)"', out)
    if rc != 0 or not dec or not enc or not dec.group(1).startswith("mlkem768x25519plus."):
        raise RuntimeError("当前内核不支持 VLESS 后量子加密（vless-mlkem768），请先到「设置」页点「更新内核」")
    return dec.group(1), enc.group(1)


def mlkem768_client_from_seed(seed: str) -> str:
    """The client key of an ML-KEM-768 seed (`mihomo generate vless-mlkem768 <seed>`, line `Client:`)."""
    rc, out = run([resolve_mihomo_bin(), "generate", "vless-mlkem768", seed])
    m = re.search(r"^Client:\s*(\S+)", out or "", re.M)
    if rc != 0 or not m:
        raise RuntimeError("ML-KEM-768 seed invalid")
    return m.group(1)



def certs_present() -> bool:
    for c, k in ((CERT, KEY), (ROOT + CERT, ROOT + KEY)):
        if os.path.isfile(c) and os.path.isfile(k):
            return True
    return False


def panel_base_url(env: dict, cfg: dict) -> str:
    host = env.get("DOMAIN", "").removeprefix("*.").strip().lower()
    if not host:
        return ""
    url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    port = int(cfg.get("port") or env.get("PANEL_PORT") or 8443)
    return f"https://{url_host}" if port == 443 else f"https://{url_host}:{port}"


def zashboard_url(env: dict) -> str:
    """Return Zashboard HTTPS URL with fully URL-encoded API Secret appended for one-click direct login."""
    host = env.get("DOMAIN", "").removeprefix("*.") or env.get("SERVER_IP", "")
    if not host:
        return ""
    url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    cport = get_controller_port(env)
    secret = get_mihomo_secret(env)
    if not secret:
        return f"https://{url_host}:{cport}/ui/"
    qs = f"hostname={quote(host, safe='')}&port={cport}&secret={quote(secret, safe='')}&https=true"
    return f"https://{url_host}:{cport}/ui/#/setup?{qs}"


def write_env_var(key: str, val: str):
    val = str(val)
    # One KEY="value" per line: a newline or quote would let a value inject another setting.
    if re.search(r'[\r\n"\\]', val):
        raise ValueError(f"{key} 含有不支持的字符")
    lines = []
    found = False
    try:
        with open(ENV_FILE) as f:
            for line in f:
                if line.startswith(f"{key}="):
                    lines.append(f'{key}="{val}"\n')
                    found = True
                else:
                    lines.append(line)
    except FileNotFoundError:
        pass
    if not found:
        lines.append(f'{key}="{val}"\n')
    atomic_write(ENV_FILE, "".join(lines), 0o600)


def render_controller_fragment(env: dict) -> str:
    if env.get("MODE") != "auto-cert":
        return "# controller disabled in no-cert mode\n"
    cport = get_controller_port(env)
    secret = env.get("MIHOMO_SECRET", "")
    return (
        f'external-controller-tls: "0.0.0.0:{cport}"\n'
        f"tls:\n  certificate: {CERT}\n  private-key: {KEY}\n"
        f"external-controller-cors:\n  allow-origins:\n    - '*'\n  allow-private-network: true\n"
        f'secret: "{secret}"\n'
        f"external-ui: ui\n"
        f'external-ui-url: "https://github.com/Zephyruso/zashboard/releases/latest/download/dist-cdn-fonts.zip"\n'
    )




# IPv6-only servers (SERVER_IP is an IPv6 address): listen on "::" (both stacks) and resolve through
# the system resolver with AAAA answers. The IPv4 public DNS in the template is unreachable there,
# and the provider's resolver usually does DNS64, which also reaches IPv4-only sites through NAT64.
# Keep in sync with scripts/lib/core.sh assemble_config.
DNS_IPV6_ONLY = (
    "dns:\n"
    "  enable: true\n"
    "  # IPv6-only server: use the system DNS resolver with AAAA (works with provider DNS64/NAT64 for IPv4-only targets)\n"
    "  ipv6: true\n"
    "  enhanced-mode: redir-host\n"
    "  respect-rules: false\n"
    "  cache-algorithm: arc\n"
    "  nameserver:\n"
    "    - system\n"
    "\n"
)


def ipv6_only(env: dict = None) -> bool:
    env = read_env() if env is None else env
    ip = os.environ.get("CS_SERVER_IP") or env.get("SERVER_IP") or ""
    return ":" in ip


def ipv6_bind(env: dict = None) -> bool:
    """True when listeners/controller/panel should bind '::' (IPv6-only host OR IPv6 IP cert)."""
    env = read_env() if env is None else env
    ip = os.environ.get("CS_SERVER_IP") or env.get("SERVER_IP") or ""
    dom = env.get("DOMAIN") or ""
    return ":" in ip or ":" in dom


def ipv6_listen(text: str) -> str:
    """0.0.0.0 listeners / controller -> "::" (Linux binds both IPv6 and IPv4 there)."""
    text = text.replace("listen: 0.0.0.0", 'listen: "::"').replace('"listen": "0.0.0.0"', '"listen": "::"')
    return text.replace('external-controller-tls: "0.0.0.0:', 'external-controller-tls: "[::]:')


def assemble_config() -> str:
    """Same logic as core.sh assemble_config: custom_config.yaml if active, else template."""
    if is_custom_config_mode():
        with open(CUSTOM_CONF) as f:
            return f.read()
    ctrl = ""
    try:
        with open(FRAG_CONTROLLER) as f:
            ctrl = f.read()
    except FileNotFoundError:
        env = read_env()
        if env.get("MODE") == "auto-cert" and env.get("MIHOMO_SECRET"):
            ctrl = render_controller_fragment(env)

    providers_frag = ""
    try:
        with open(FRAG_PROVIDERS) as f:
            providers_frag = f.read()
    except FileNotFoundError:
        pass
    providers_lines = [l for l in providers_frag.splitlines() if l.strip()]
    providers_block = ("proxy-providers:\n" + "\n".join(providers_lines) + "\n") if providers_lines else ""

    proxies_frag = ""
    try:
        with open(FRAG_PROXIES) as f:
            proxies_frag = f.read()
    except FileNotFoundError:
        pass
    proxies_frag += "\n" + _read_frag(FRAG_CLUSTER_PROXIES)
    proxies_lines = [l for l in proxies_frag.splitlines() if l.strip()]
    proxies_block = ("proxies:\n" + "\n".join(proxies_lines) + "\n") if proxies_lines else "proxies: []\n"

    block = ""
    for frag in (FRAG_REALITY, FRAG_EXTRA, FRAG_CLUSTER_LISTENERS):
        try:
            with open(frag) as f:
                block += f.read()
        except FileNotFoundError:
            pass
    try:
        get_routing().ensure_seeded()
    except Exception as e:
        sys.stderr.write(f"routing seed warning: {e}\n")
    rp_block, pg_block, ru_block = get_routing().read_frags()

    v6 = ipv6_only()
    if ipv6_bind():
        ctrl, block = ipv6_listen(ctrl), ipv6_listen(block)
    out = []
    skip_dns = False
    tpl_path = resolve_template_path("resources/server.yaml.tpl")
    with open(tpl_path) as f:
        for line in f:
            s = line.rstrip("\n")
            if skip_dns:
                if not s or s[0].isspace():
                    continue
                skip_dns = False
            if v6 and s == "dns:":
                out.append(DNS_IPV6_ONLY)
                skip_dns = True
            elif s == "@@CONTROLLER@@":
                out.append(ctrl)
            elif s == "@@PROXY_PROVIDERS@@":
                if providers_block:
                    out.append(providers_block)
            elif s == "@@PROXIES@@":
                out.append(proxies_block)
            elif s == "@@RULE_PROVIDERS@@":
                if rp_block.strip():
                    out.append(rp_block if rp_block.endswith("\n") else rp_block + "\n")
            elif s == "@@PROXY_GROUPS@@":
                out.append(pg_block if pg_block.endswith("\n") else pg_block + "\n")
            elif s == "@@RULES@@":
                out.append(ru_block if ru_block.endswith("\n") else ru_block + "\n")
            elif s == "@@LISTENERS@@":
                out.append("listeners:\n" + block if block.strip() else "listeners: []\n")
            else:
                out.append(line)
    return "".join(out)


def _json_text(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _snapshot_files(paths) -> dict:
    """Read the current contents of paths (None = file absent) for a later _restore_files."""
    backup = {}
    for p in paths:
        try:
            with open(p) as f:
                backup[p] = f.read()
        except FileNotFoundError:
            backup[p] = None
    return backup


def _restore_files(backup: dict):
    """Undo writes made after _snapshot_files: rewrite or remove each file (.json -> 0600)."""
    for p, data in backup.items():
        if data is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            atomic_write(p, data, 0o600 if p.endswith(".json") else 0o640)


def atomic_write(path: str, data: str, mode=0o640):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(data)
        os.chmod(tmp, mode)
        try:
            st = os.stat(path)
            uid, gid = st.st_uid, st.st_gid
            # Repair legacy root:root ownership on group-readable files (e.g. config.yaml)
            # so the `mihomo` service user can always read updated configs.
            if gid == 0 and (mode & 0o040) and grp is not None:
                try:
                    gid = grp.getgrnam("mihomo").gr_gid
                except KeyError:
                    pass
            os.chown(tmp, uid, gid)
        except FileNotFoundError:
            if (mode & 0o040) and grp is not None and hasattr(os, "chown"):
                try:
                    os.chown(tmp, 0, grp.getgrnam("mihomo").gr_gid)
                except (KeyError, PermissionError, OSError):
                    pass
        except (PermissionError, AttributeError, OSError):
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_sessions_file() -> dict:
    now = time.time()
    try:
        with open(SESSIONS_JSON) as f:
            raw = json.load(f)
    except Exception:
        return {}
    out = {}
    if not isinstance(raw, dict):
        return out
    for tok, item in raw.items():
        if not isinstance(tok, str) or not isinstance(item, dict):
            continue
        csrf = item.get("csrf")
        try:
            exp = float(item.get("exp") or 0)
        except (TypeError, ValueError):
            continue
        if isinstance(csrf, str) and csrf and exp > now:
            entry = {"csrf": csrf, "exp": exp}
            if item.get("bridge_peer"):
                continue
            peer = item.get("cluster_peer")
            if isinstance(peer, str) and peer:
                entry["cluster_peer"] = peer
            out[tok] = entry
    return out


def _save_sessions_file(sessions: dict):
    now = time.time()
    clean = {}
    for tok, item in sessions.items():
        if not isinstance(item, dict):
            continue
        csrf = item.get("csrf")
        try:
            exp = float(item.get("exp") or 0)
        except (TypeError, ValueError):
            continue
        if isinstance(csrf, str) and csrf and exp > now:
            entry = {"csrf": csrf, "exp": exp}
            if item.get("bridge_peer"):
                continue
            peer = item.get("cluster_peer")
            if isinstance(peer, str) and peer:
                entry["cluster_peer"] = peer
            clean[tok] = entry
    try:
        atomic_write(SESSIONS_JSON, json.dumps(clean, ensure_ascii=False) + "\n", 0o600)
    except Exception as e:
        sys.stderr.write(f"session save failed: {e}\n")


def remember_session(tok: str, sess: dict):
    with _SESSION_LOCK:
        Panel.sessions[tok] = sess
        _save_sessions_file(Panel.sessions)


def revoke_other_sessions(keep_tok: str):
    """After a password change only the session that made it stays signed in."""
    with _SESSION_LOCK:
        for tok in [t for t in Panel.sessions if t != keep_tok]:
            Panel.sessions.pop(tok, None)
        _save_sessions_file(Panel.sessions)


def forget_session(tok: str):
    if not tok:
        return
    with _SESSION_LOCK:
        Panel.sessions.pop(tok, None)
        _save_sessions_file(Panel.sessions)


def revoke_cluster_sessions(instances: set = None):
    """Revoke passwordless sessions created via cluster SSO when a peer leaves or is removed."""
    with _SESSION_LOCK:
        drop = [
            tok for tok, item in Panel.sessions.items()
            if isinstance(item, dict) and item.get("cluster_peer")
            and (instances is None or item["cluster_peer"] in instances)
        ]
        if not drop:
            return
        for tok in drop:
            Panel.sessions.pop(tok, None)
        _save_sessions_file(Panel.sessions)


# ---------------------------------------------------------------- local node name
# Other panels in a cluster use this as the Mihomo proxy name of the link to this server. Any visible
# character is allowed: proxies are always written as JSON flow mappings (quoted, escaped), and cluster
# outbounds are never referenced from rule strings. Only invisible/unsafe characters are refused.
# Mirrored in App.vue (CG_NODE_NAME ... end node-name); tests compare both.
NODE_NAME_MAX = 15
# Names announced by other panels: older 1.14/1.15 builds allowed up to 20 characters.
NODE_NAME_PEER_MAX = 20
# Control characters, line/paragraph separators, zero-width and bidi-override characters.
_NODE_NAME_BAD = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
RESERVED_PROXY_NAMES = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE", "GLOBAL"}


def validate_node_name(raw, max_len: int = NODE_NAME_MAX) -> str:
    """Return the cleaned local node name or raise ValueError with a beginner-readable reason."""
    name = str(raw or "").strip()
    if not name:
        raise ValueError("本机名称不能为空")
    if len(name) > max_len:
        raise ValueError(f"本机名称最多 {max_len} 个字符")
    if _NODE_NAME_BAD.search(name):
        raise ValueError("本机名称不能包含换行、控制字符或不可见字符")
    if name.upper() in RESERVED_PROXY_NAMES:
        raise ValueError(f"「{name}」是内核保留名称，请换一个")
    return name


def validate_peer_name(raw) -> str:
    """A name another panel announced for itself (same rules, older builds' length limit)."""
    return validate_node_name(raw, NODE_NAME_PEER_MAX)


def default_node_name() -> str:
    """Suggested local node name until the user sets one: the short host name, else ClashGate."""
    try:
        host = socket.gethostname().split(".")[0]
    except OSError:
        host = ""
    host = re.sub(r"[^A-Za-z0-9_-]+", "", host)[:NODE_NAME_MAX]
    try:
        return validate_node_name(host)
    except ValueError:
        return "ClashGate"


def local_node_name() -> str:
    return load_panel_settings().get("node_name") or default_node_name()


def load_panel_settings() -> dict:
    out = {
        "custom_server_enabled": False,
        "auto_update": False,
        "update_channel": "",
        "node_name": "",
        "mcp_enabled": False,
        "mcp_token": "",
        "telemetry_enabled": True,
    }
    try:
        with open(PANEL_SETTINGS) as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            out["custom_server_enabled"] = bool(raw.get("custom_server_enabled"))
            out["auto_update"] = bool(raw.get("auto_update"))
            out["mcp_enabled"] = bool(raw.get("mcp_enabled"))
            if "telemetry_enabled" in raw:
                out["telemetry_enabled"] = bool(raw.get("telemetry_enabled"))
            tok = str(raw.get("mcp_token") or "").strip()
            if tok:
                out["mcp_token"] = tok
            ch = str(raw.get("update_channel") or "").strip().lower()
            if ch in ("stable", "test"):
                out["update_channel"] = ch
            try:
                # Names saved under the old 20-character limit are shortened, not dropped.
                out["node_name"] = validate_node_name(str(raw.get("node_name") or "").strip()[:NODE_NAME_MAX])
            except ValueError:
                pass
    except Exception:
        pass
    return out


def save_panel_settings(updates: dict):
    cur = load_panel_settings()
    for key in ("custom_server_enabled", "auto_update", "mcp_enabled", "telemetry_enabled"):
        if key in updates:
            cur[key] = bool(updates[key])
    if "mcp_token" in updates:
        cur["mcp_token"] = str(updates.get("mcp_token") or "").strip()
    if "update_channel" in updates:
        ch = str(updates.get("update_channel") or "").strip().lower()
        if ch in ("stable", "test"):
            cur["update_channel"] = ch
    if "node_name" in updates:
        cur["node_name"] = validate_node_name(updates["node_name"])
    atomic_write(
        PANEL_SETTINGS,
        json.dumps(cur, indent=2) + "\n",
        0o600,
    )



def cert_failure_message(out: str, mode: str, domain: str = "") -> str:
    """One plain sentence for a failed certificate (re)issue; the raw certctl output goes to "Details"."""
    from cg_cert import is_ip_addr
    text = out or ""
    low = text.lower()
    is_ip = is_ip_addr(domain)
    if ("80 端口被占用" in text or "порт 80 занят" in low or "address already in use" in low or "bind: permission denied" in low
            or "couldn't bind" in low or "port 80" in low and ("occup" in low or "busy" in low or "in use" in low or "already used" in low)):
        if is_ip:
            return "重新生成证书失败：80 端口被占用。IP 证书需要临时使用 80 端口，请释放该端口后再试。"
        return "重新生成证书失败：80 端口被占用。端口模式需要临时使用 80 端口，请释放该端口，或改用 Cloudflare DNS。"
    if "socat" in low:
        if is_ip:
            return "重新生成证书失败：IP 证书需要 socat，请先在服务器上安装 socat。"
        return "重新生成证书失败：端口模式需要 socat，请先在服务器上安装 socat，或改用 Cloudflare DNS。"
    if mode == "dns" and ("cloudflare 账号里找不到" in low or "invalid domain" in low):
        return "重新生成证书失败：这个 Cloudflare 账号里找不到该域名。请确认域名托管在这个账号下，或改用端口模式。"
    token_bad = mode == "dns" and (
        "api token" in low or "invalid api" in low or "authentication error" in low
        or "unauthorized" in low or "error code" in low and "token" in low
        or "dns 编辑权限" in text or "API Token" in text
    )
    if token_bad:
        return "重新生成证书失败：Cloudflare API Token 无效，或没有该域名的 DNS 编辑权限。"
    if mode == "dns":
        return "重新生成证书失败：请检查 Cloudflare API Token 是否有该域名的 DNS 编辑权限，稍后再试。"
    if is_ip:
        return "重新生成证书失败：请确认公网 IP 为本机地址、云防火墙已放行 TCP 80（IP 证书不支持 Cloudflare DNS），稍后再试。"
    return "重新生成证书失败：请确认域名已解析到本机（Cloudflare 需设为灰云）、云防火墙已放行 TCP 80，稍后再试。"


def cert_failure_reason(out: str, mode: str, domain: str = "") -> str:
    """cert_failure_message without its failure prefix: the reason alone (1.47)."""
    return cert_failure_message(out, mode, domain).split("：", 1)[1]


def cert_failure_state(env: dict = None) -> dict:
    """1.47: the last failed certificate request, for the HTTPS page: {"at": epoch, "fails": n,
    "reason": ...}, or {}. certctl.sh writes CERT_FAILED (epoch, mode, failures in a row, then its
    messages and acme.sh output) when issue / renew fails, from the daily timer too, and removes it after
    a successful run. Manual certificates: none."""
    if env is None:
        env = read_env()
    if (env.get("CERT_MODE") or "port").strip() == "manual":
        return {}
    try:
        with open(CERT_FAILED, encoding="utf-8", errors="replace") as f:
            head = f.read().split("\n", 3)
        at = int(head[0].strip())
    except (OSError, ValueError):
        return {}
    mode = head[1].strip() if len(head) > 1 else ""
    if mode not in ("dns", "port"):
        mode = (env.get("CERT_MODE") or "port").strip()
    fails = head[2].strip() if len(head) > 2 else ""
    log = head[3] if len(head) > 3 else ""
    if not fails.isdigit():   # no count line: its text is part of the output
        log, fails = "\n".join(head[2:]), "1"
    meta = re.match(r"^auto=[0-9a-f]{64} ([0-3])\n", log)
    if meta:
        log = log[meta.end():]
    return {"at": at, "fails": int(fails), "auto_fails": int(meta[1]) if meta else 0,
            "reason": cert_failure_reason(log, mode, env.get("DOMAIN", ""))}

CF_TOKEN_BAD = "Cloudflare API Token 无效或已过期，请重新创建（需要该域名的 Zone.DNS 编辑权限）"
CF_ZONE_MISSING = "这个 Cloudflare 账号里找不到该域名：请确认域名已添加到该账号、Token 能访问它"


def cf_token_check(token: str, domain: str, timeout: float = 15.0) -> str:
    """1.47: "" when the Cloudflare API Token can see the zone of `domain` (the lookup certctl.sh's
    cf_zone_check and acme.sh's dns_cf do: the name, then each parent), else the reason. Cloudflare
    unreachable, or a development DNS hook / ACME server: "" (do not block, like certctl)."""
    if os.environ.get("CS_DNS_HOOK") or os.environ.get("CS_ACME_SERVER"):
        return ""
    d = (domain or "").strip().lower().removeprefix("*.").strip(".")
    while "." in d:
        url = "https://api.cloudflare.com/client/v4/zones?" + urllib.parse.urlencode({"name": d, "per_page": 1})
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = json.loads(r.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as e:
            return CF_TOKEN_BAD if e.code in (400, 401, 403) else ""
        except (OSError, ValueError):
            return ""
        if isinstance(body, dict) and body.get("result"):
            return ""
        d = d.split(".", 1)[1]
    return CF_ZONE_MISSING


def raw_detail(out: str, limit: int = 1200) -> str:
    """Raw command output for the collapsed "Details" block: ANSI codes stripped, tail kept."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out or "").strip()
    return text[-limit:]


# Plain one-sentence reasons for common raw errors (the raw text is shown under "Details").
FRIENDLY_REASONS = (
    (re.compile(r"timed out|timeout|time-out", re.I),
     "连接超时：对方没有及时响应。请检查地址、端口和云防火墙后再试。"),
    (re.compile(r"connection refused|errno 111|econnrefused", re.I),
     "连接被拒绝：目标端口上没有程序在监听，或被防火墙拦住了。"),
    (re.compile(r"address already in use|errno 98|eaddrinuse", re.I),
     "端口已被其他程序占用：换一个端口，或先停掉占用它的程序。"),
    (re.compile(r"\[ssl|sslerror|ssl:|certificate verify failed|certificate_verify_failed|wrong version number|tlsv1 alert|handshake", re.I),
     "HTTPS 加密连接失败：请确认地址填写正确，对方使用的是有效的 HTTPS 证书。"),
    (re.compile(r"name or service not known|getaddrinfo|nodename nor servname|temporary failure in name resolution|no address associated", re.I),
     "找不到这个域名：请检查地址是否填写正确、域名解析是否已生效。"),
    (re.compile(r"network is unreachable|no route to host|errno 101|errno 113", re.I),
     "网络不通：服务器无法连到对方，请检查地址和网络。"),
)
FRIENDLY_PREFIXES = (
    (("配置校验未通过", "配置校验失败"), "新配置没有通过内核校验，已保留原来的配置。请检查最近的改动。"),
    (("证书申请 / 续期失败：",), "证书申请 / 续期失败：请确认域名已解析到本机、端口模式下云防火墙已放行 TCP 80，DNS 模式下 Token 有效。"),
    (("应用配置失败：", "重启失败：", "重载 Mihomo 失败："), "内核没能加载新配置，已恢复原来的配置。"),
    (("集群操作失败：",), "集群操作出错了，请稍后再试。"),
)


def _looks_raw(rest: str) -> bool:
    """True when the text after a known prefix is program output (or nothing) rather than plain Chinese."""
    rest = rest.strip()
    if not rest or "\n" in rest:
        return True
    cjk = len(re.findall(r"[\u4e00-\u9fff]", rest))
    letters = len(re.findall(r"[A-Za-z]", rest))
    return cjk * 3 < letters


def friendly_error(msg: str):
    """Split a failure message into (plain sentence, raw detail).

    Messages that already read as plain words are returned unchanged with an empty detail; only
    messages carrying raw program output (English error text, `mihomo -t` output, certctl tails)
    are replaced by one plain sentence, with the original kept as the detail."""
    text = str(msg or "")
    for prefixes, plain in FRIENDLY_PREFIXES:
        if text.startswith(prefixes):
            rest = text[max(len(p) for p in prefixes if text.startswith(p)):]
            if not _looks_raw(rest):
                return text, ""
            for rx, reason in FRIENDLY_REASONS:
                if rx.search(text):
                    return reason, text
            return plain, text
    for rx, reason in FRIENDLY_REASONS:
        m = rx.search(text)
        if not m:
            continue
        # Keep a plain source-language lead-in prefix and replace only the raw error tail.
        head = text[:m.start()]
        cut = max(head.rfind("："), head.rfind("（"))
        lead = head[:cut] if cut >= 0 else ""
        if lead and not _looks_raw(lead):
            return (lead + "：" + reason if head[cut] == "：" else lead), text
        return reason, text
    return text, ""


CERT_LOCK_FILE = ROOT + "/run/clashgate-cert.lock"   # shared with scripts/certctl.sh (flock)


def cert_task_lock(wait: float = 30.0):
    """Take certctl's flock so a manual switch never races the renew timer.
    Returns an fd to close, None if the lock file cannot be opened (local test tree),
    or False if another certificate job holds it for longer than `wait` seconds."""
    try:
        import fcntl
        fd = os.open(CERT_LOCK_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
    except (ImportError, OSError):
        return None
    deadline = time.time() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.time() >= deadline:
                os.close(fd)
                return False
            time.sleep(0.5)


def _restart_mihomo_for_cert_status() -> str:
    """Return 'restarted', 'not_needed', or 'failed'."""
    rc, active = run([SYSTEMCTL, "is-active", "mihomo"])
    if rc != 0 or (active or "").strip().splitlines()[-1:] != ["active"]:
        return "not_needed"
    try:
        with open(CONF) as f:
            if not re.search(r"(/etc/clashgate/certs/|certs/)", f.read()):
                return "not_needed"
    except OSError:
        return "not_needed"
    rc, _ = run([SYSTEMCTL, "restart", "mihomo"], timeout=60)
    return "restarted" if rc == 0 else "failed"


def restart_mihomo_for_cert():
    """Like certctl restart_mihomo: restart only a running core whose config uses the certs."""
    return _restart_mihomo_for_cert_status() == "restarted"


def enable_cert_renew_timer():
    """After leaving manual mode: install/refresh and start the renew timer."""
    unit_dir = ROOT + "/etc/systemd/system"
    for name in ("clashgate-cert.service", "clashgate-cert.timer"):
        src = resolve_template_path("scripts/init/" + name)
        dst = os.path.join(unit_dir, name)
        if os.path.isfile(src):
            try:
                os.makedirs(unit_dir, exist_ok=True)
                shutil.copyfile(src, dst)
                os.chmod(dst, 0o644)
            except OSError:
                pass
    run([SYSTEMCTL, "daemon-reload"], timeout=30)
    run([SYSTEMCTL, "enable", "--now", "clashgate-cert.timer"], timeout=30)


# Geo data for GEOIP / GEOSITE / IP-ASN rules, under the names Mihomo looks for in its home dir.
# The installer and the panel fetch them with the system resolver, so `mihomo -t` never downloads.
GEO_FILES = (("geoip.metadb", "country.mmdb"), ("GeoSite.dat", "geosite.dat"), ("ASN.mmdb", "GeoLite2-ASN.mmdb"))
GEO_BASES = ("https://testingcf.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release",
             "https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest")
_GEO_LOCK = threading.Lock()


def _geo_present(root: str, name: str) -> bool:
    names = {name.lower()} | ({"country.mmdb"} if name == "geoip.metadb" else set())
    try:
        return any(e.lower() in names and os.path.getsize(os.path.join(root, e)) > 0 for e in os.listdir(root))
    except OSError:
        return False


def ensure_geodata(root: str = "") -> list:
    """Download missing geo data files into the core's home dir; return the names still missing."""
    root = root or CS_ROOT
    missing = []
    with _GEO_LOCK:
        for name, remote in GEO_FILES:
            if _geo_present(root, name):
                continue
            dst = os.path.join(root, name)
            for base in GEO_BASES:
                try:
                    with urllib.request.urlopen(f"{base}/{remote}", timeout=60) as resp, open(dst + ".tmp", "wb") as fp:
                        shutil.copyfileobj(resp, fp)
                    if os.path.getsize(dst + ".tmp") > 1024:
                        os.chmod(dst + ".tmp", 0o644)
                        os.replace(dst + ".tmp", dst)
                        try:
                            shutil.chown(dst, "mihomo", "mihomo")
                        except (LookupError, OSError):
                            pass
                        break
                except Exception:
                    pass
            else:
                missing.append(name)
            try:
                os.unlink(dst + ".tmp")
            except OSError:
                pass
    return missing


def _section_items(raw: str, sec: str):
    v = extract_top_level_yaml_section(raw, sec)
    return v if isinstance(v, list) else []


def reformat_flow_entries() -> bool:
    """1.41: before, panel inbounds and cluster entries were written as one JSON object per line. On
    the first start after the update, rewrite listeners.extra.yaml and the live config.yaml as
    multi-line YAML. Only the format changes (both are parsed and compared, and the new config must
    pass `mihomo -t`), so the core is not reloaded. Skipped with unapplied drafts (the next Apply Config
    writes the new format) and in custom mode (the user's own file). True when config.yaml changed."""
    with LOCK:
        try:
            with open(FRAG_EXTRA) as f:
                old = f.read()
            new = expand_flow_items(old)
            if new != old and _section_items("x:\n" + new, "x") == _section_items("x:\n" + old, "x"):
                atomic_write(FRAG_EXTRA, new, 0o640)
        except FileNotFoundError:
            pass
        if is_custom_config_mode() or not os.path.isfile(CONF):
            return False
        pend = load_pending_reload()
        if pend["items"] or pend["sub_token"] or pend["mihomo_secret"]:
            return False
        with open(CONF) as f:
            old = f.read()
        new = expand_flow_items(old, ("listeners", "proxies"))
        if new == old:
            return False
        if any(_section_items(new, s) != _section_items(old, s) for s in ("listeners", "proxies")):
            sys.stderr.write("config reformat skipped: entries differ after parsing\n")
            return False
        with tempfile.TemporaryDirectory() as d:
            test = os.path.join(d, "config.yaml")
            with open(test, "w") as f:
                f.write(new)
            rc, out = validate_config(test)
        if rc != 0:
            sys.stderr.write(f"config reformat skipped: mihomo -t failed: {out[-300:]}\n")
            return False
        atomic_write(CONF, new, 0o640)
        return True


def validate_config(path=CONF, bin_path: str = "", ensure_geo: bool = True):
    if ensure_geo and os.path.isdir(CS_ROOT):
        ensure_geodata()
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "ui"), exist_ok=True)
        cert_src = CS_ROOT + "/certs"
        if os.path.isdir(cert_src):
            try:
                os.symlink(cert_src, os.path.join(d, "certs"))
            except OSError:
                pass
        if os.path.isdir(CS_ROOT):
            for entry in os.listdir(CS_ROOT):
                if entry in ("ui", "certs", "config.yaml", "custom_config.yaml", "panel.json", "clashgate.env"):
                    continue
                src_p = os.path.join(CS_ROOT, entry)
                dst_p = os.path.join(d, entry)
                if (entry in ("ruleset", "routing", "zerotier", "tailscale")
                        or entry.endswith((".mmdb", ".metadb", ".dat", ".yaml", ".yml", ".mrs"))):
                    if not os.path.exists(dst_p):
                        try:
                            os.symlink(src_p, dst_p)
                        except OSError:
                            pass
        safe = f"{CS_ROOT}:/etc/clashgate"
        test_path = path
        if ROOT and os.path.isfile(path):
            with open(path) as fp:
                txt = fp.read()
            if "/etc/clashgate/certs/" in txt and not os.path.isdir("/etc/clashgate/certs"):
                test_path = os.path.join(d, "test_config.yaml")
                with open(test_path, "w") as fp:
                    fp.write(txt.replace("/etc/clashgate/certs/", CS_ROOT + "/certs/"))
        env = dict(os.environ, SAFE_PATHS=safe)
        rc, out = run([bin_path or resolve_mihomo_bin(), "-t", "-d", d, "-f", test_path], env=env, timeout=90)
        if rc == 0 and os.path.isdir(CS_ROOT):
            for entry in os.listdir(d):
                if entry in ("ui", "certs", "test_config.yaml"):
                    continue
                src_p = os.path.join(d, entry)
                dst_p = os.path.join(CS_ROOT, entry)
                if os.path.islink(src_p) or os.path.exists(dst_p):
                    continue
                try:
                    shutil.move(src_p, dst_p)
                except Exception:
                    pass
        return rc, out


def ufw_specs_for_node(kind: str, port: int, listener=None) -> set:
    p = int(port)
    if kind in ("naive", "sudoku"):
        return {f"{p}/{proto}" for proto in _protos_for_kind(kind, listener)}
    if kind in ("vless-reality", "vless-enc", "vless-xhttp", "http"):
        return {f"{p}/tcp"}
    if kind in ("hysteria2", "tuic", "shadowquic"):
        return {f"{p}/udp"}
    return {f"{p}/tcp", f"{p}/udp"}


def collect_ufw_specs(nodes: list, inbounds: list) -> set:
    specs = set()
    for n in nodes:
        specs |= ufw_specs_for_node("vless-reality", n["port"])
    for i in inbounds:
        specs |= ufw_specs_for_node(i["kind"], i["port"], i.get("listener"))
    return specs


def sync_ufw(old_specs: set, new_specs: set):
    """When ufw or firewalld is active, allow newly added node ports (including UDP).

    Ports are never closed here: a removed node's port may also be one the user opened
    for something else, so firewall rules are left as they are (same as uninstall)."""
    added = sorted(set(new_specs) - set(old_specs))
    if not added:
        return
    rc, out = run([UFW_BIN, "status"])
    if rc == 0 and "Status: active" in out:
        for spec in added:
            run([UFW_BIN, "allow", spec])
        return
    rc, _ = run([FIREWALL_CMD_BIN, "--state"])
    if rc == 0:
        for spec in added:
            run([FIREWALL_CMD_BIN, "--permanent", f"--add-port={spec}"])
        run([FIREWALL_CMD_BIN, "--reload"])


def sync_client_files(live: bool = False):
    """Keep /etc/clashgate/client/{mihomo-client,proxies}.yaml in sync with current (or live) nodes and inbounds."""
    try:
        env = read_env()
        nodes, inbs = live_nodes_and_inbounds() if live else (read_nodes(), load_inbounds())
        local_proxies = [reality_client(n, env) for n in nodes] + [i["client"] for i in inbs]
        proxies = _merge_client_proxies(local_proxies, load_client_routing().get("cluster_nodes"))
        os.makedirs(CLIENT_DIR, mode=0o700, exist_ok=True)
        atomic_write(CLIENT_DIR + "/mihomo-client.yaml", render_subscription(env, live=live), 0o600)
        p_body = "".join("  - " + json.dumps(p, ensure_ascii=False) + "\n" for p in proxies) if proxies else "  []\n"
        atomic_write(CLIENT_DIR + "/proxies.yaml", "proxies:\n" + p_body, 0o600)
    except Exception as e:
        sys.stderr.write(f"sync_client_files warning: {e}\n")


def replace_top_level_yaml_section(raw_yaml: str, section_key: str, new_block: str) -> str:
    """Replace or append a top-level YAML section in raw_yaml."""
    lines = raw_yaml.splitlines()
    out = []
    in_sec = False
    replaced = False
    for line in lines:
        cleaned = strip_yaml_comment(line.expandtabs(2))
        stripped = cleaned.lstrip(" ")
        indent = len(cleaned) - len(stripped)
        if not in_sec:
            if stripped and indent == 0:
                k, sep, _ = split_kv(stripped)
                if sep and k == section_key:
                    in_sec = True
                    replaced = True
                    if new_block.strip():
                        out.append(new_block.rstrip("\n"))
                    continue
            out.append(line)
        else:
            if stripped and indent == 0 and not (stripped == "-" or stripped.startswith("- ")):
                in_sec = False
                out.append(line)
    if not replaced and new_block.strip():
        if out and out[-1].strip():
            out.append("")
        out.append(new_block.rstrip("\n"))
    return "\n".join(out) + "\n"


def _sync_custom_conf_listeners(nodes: list, inbounds: list):
    """When in custom config mode, keep CUSTOM_CONF's `listeners:` block in sync with panel edits."""
    if not is_custom_config_mode():
        return
    try:
        with open(CUSTOM_CONF) as f:
            raw = f.read()
        st = load_cluster()
        l_body = (render_reality(nodes) + dump_yaml_proxies([i["listener"] for i in inbounds])
                  + dump_yaml_proxies(cluster_listeners(st)))
        if ipv6_bind():
            l_body = ipv6_listen(l_body)
        new_block = ("listeners:\n" + l_body) if l_body.strip() else "listeners: []\n"
        updated = replace_top_level_yaml_section(raw, "listeners", new_block)
        atomic_write(CUSTOM_CONF, updated, 0o640)
    except Exception as e:
        sys.stderr.write(f"_sync_custom_conf_listeners warning: {e}\n")


def _sync_custom_conf_proxies(proxies: list):
    if not is_custom_config_mode():
        return
    try:
        with open(CUSTOM_CONF) as f:
            raw = f.read()
        st = load_cluster()
        p_body = dump_yaml_proxies(list(proxies) + [cluster_proxy_from_link(l) for l in st["links"] if l.get("product") != "singgate"])
        new_block = ("proxies:\n" + p_body) if p_body.strip() else "proxies: []\n"
        updated = replace_top_level_yaml_section(raw, "proxies", new_block)
        atomic_write(CUSTOM_CONF, updated, 0o640)
    except Exception as e:
        sys.stderr.write(f"_sync_custom_conf_proxies warning: {e}\n")


def _sync_custom_conf_providers(providers: dict):
    if not is_custom_config_mode():
        return
    try:
        with open(CUSTOM_CONF) as f:
            raw = f.read()
        pv_body = dump_yaml_providers(providers)
        new_block = ("proxy-providers:\n" + pv_body) if pv_body.strip() else ""
        updated = replace_top_level_yaml_section(raw, "proxy-providers", new_block)
        atomic_write(CUSTOM_CONF, updated, 0o640)
    except Exception as e:
        sys.stderr.write(f"_sync_custom_conf_providers warning: {e}\n")


def core_expected_ports() -> set:
    """Ports the running core must listen on: install nodes, panel inbounds, cluster inbounds."""
    ports = {int(n["port"]) for n in read_nodes()} | {int(i["port"]) for i in load_inbounds()}
    try:
        ports |= cluster_ports()
    except Exception:
        pass
    return {p for p in ports if p}


def _wait_core_ports(want: set, timeout: float = 10.0) -> bool:
    """Wait until every port in `want` is listening by the running core. Where systemd cannot tell
    (status unknown: no systemd, test trees) there is nothing to check."""
    deadline = time.monotonic() + timeout
    while True:
        st = mihomo_status()
        if st["active"] == "unknown":
            return True
        if st["active"] in ("active", "reloading") and want.issubset(set(st["listening"])):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def reload_core(expect_ports=None, wait=None, timeout: float = 10.0, restart: bool = False) -> tuple:
    """Load config.yaml into the running core without a restart (1.43). SIGHUP makes Mihomo apply the
    file in place: listeners whose settings did not change keep running with their connections, the
    controller is rebuilt, new connections only wait while the switch runs (about a second).
    `systemctl reload` returns as soon as the signal is sent, so the expected ports are awaited before
    anything is judged; a restart (it drops every connection) happens only when the reload is refused
    (core not running) or the ports still are not listening after `timeout` seconds.
    Pass `restart=True` for full custom-config switches/updates where SIGHUP can silently keep old
    runtime state (unchanged ports, same-port listener renames, TLS certs, cached proxy selections)."""
    want = {int(p) for p in (expect_ports if expect_ports is not None else core_expected_ports()) if p}
    waiter = wait or (lambda w: _wait_core_ports(w, timeout))
    if not restart:
        rc, out = run([SYSTEMCTL, "reload", "mihomo"])
        if rc == 0 and (not want or waiter(want)):
            return 0, out
        if rc == 0:
            sys.stderr.write(f"core reload: ports {sorted(want)} not listening after {timeout:.0f}s, restarting\n")
    rc, out = run([SYSTEMCTL, "restart", "mihomo"])
    if rc == 0 and want and not waiter(want):
        return 1, (out or "") + "重载后端口未能开始监听"
    return rc, out


def wait_mihomo_ports(timeout=2.0):
    """Poll ss for up to ~2s so all expected ports are listening before responding."""
    expected = {int(n["port"]) for n in read_nodes()} | {int(i["port"]) for i in load_inbounds()}
    env = read_env()
    if env.get("MODE") == "auto-cert":
        expected.add(get_controller_port(env))
    if not expected:
        return
    deadline = time.monotonic() + timeout
    while True:
        st = mihomo_status()
        if st["active"] == "active" and expected.issubset(set(st["listening"])):
            return
        if time.monotonic() >= deadline:
            return
        time.sleep(0.15)



def _dedup_inbounds(items: list) -> list:
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        nm = str(item.get("name") or "")
        if nm and nm in seen:
            continue
        if nm:
            seen.add(nm)
        if isinstance(item.get("client"), dict) and nm:
            item["client"]["name"] = nm
            item["client"].pop("skip-cert-verify", None)
        out.append(item)
    return out


def save_inbounds(new: list):
    """Persist inbounds.json and server/client config fragments to disk without reloading Mihomo."""
    _ensure_pending_baseline()
    cur_nodes = read_nodes()
    _panel = sys.modules.get("panel") or sys.modules["__main__"]
    if _panel._PENDING_UFW_BASELINE is None:
        _panel._PENDING_UFW_BASELINE = collect_ufw_specs(cur_nodes, load_inbounds())
    cleaned = _dedup_inbounds(new)
    atomic_write(INBOUNDS, json.dumps(cleaned, indent=2, ensure_ascii=False), 0o600)
    atomic_write(FRAG_EXTRA, render_extra(cleaned), 0o640)
    _sync_custom_conf_listeners(cur_nodes, cleaned)
    # 0.96: draft only. Live CONF / client sync / reload happen solely in do_action(reload|restart).


def save_nodes(new_nodes: list):
    """Persist install-time VLESS Reality nodes (nodes.tsv) and config fragments to disk without reloading Mihomo."""
    _ensure_pending_baseline()
    cur_inbs = load_inbounds()
    _panel = sys.modules.get("panel") or sys.modules["__main__"]
    if _panel._PENDING_UFW_BASELINE is None:
        _panel._PENDING_UFW_BASELINE = collect_ufw_specs(read_nodes(), cur_inbs)
    atomic_write(NODES_TSV, render_nodes_tsv(new_nodes), 0o640)
    atomic_write(FRAG_REALITY, render_reality(new_nodes), 0o640)
    _sync_custom_conf_listeners(new_nodes, cur_inbs)
    # 0.96: draft only. Live CONF / client sync / reload happen solely in do_action(reload|restart).


def save_server_proxies(new_proxies: list):
    """Persist server outbound proxies to disk ONLY (proxies.json + proxies.extra.yaml) without writing live CONF or reloading Mihomo."""
    _ensure_pending_baseline()
    files = (PROXIES_JSON, FRAG_PROXIES, CUSTOM_CONF) if is_custom_config_mode() else (PROXIES_JSON, FRAG_PROXIES)
    backup = _snapshot_files(files)
    try:
        atomic_write(PROXIES_JSON, json.dumps(new_proxies, indent=2, ensure_ascii=False), 0o600)
        atomic_write(FRAG_PROXIES, dump_yaml_proxies(new_proxies), 0o640)
        _sync_custom_conf_proxies(new_proxies)
    except Exception:
        _restore_files(backup)
        raise


def save_proxy_providers(new_providers: dict):
    """Persist server proxy-providers to disk ONLY (providers.json + providers.extra.yaml) without writing live CONF or reloading Mihomo."""
    _ensure_pending_baseline()
    files = (PROVIDERS_JSON, FRAG_PROVIDERS, CUSTOM_CONF) if is_custom_config_mode() else (PROVIDERS_JSON, FRAG_PROVIDERS)
    backup = _snapshot_files(files)
    try:
        atomic_write(PROVIDERS_JSON, json.dumps(new_providers, indent=2, ensure_ascii=False), 0o600)
        atomic_write(FRAG_PROVIDERS, dump_yaml_providers(new_providers), 0o640)
        _sync_custom_conf_providers(new_providers)
    except Exception:
        _restore_files(backup)
        raise



def apply_custom_config(raw_yaml: str):
    """Validate and apply user-supplied full server config, syncing listeners, outbounds, and client subscription."""
    s = (raw_yaml or "").strip()
    if not s:
        raise ValueError("请输入完整的 Mihomo 服务端配置内容")
    s = sanitize_doh_url_line(s) + "\n"
    # Cluster links stay as they are: their listeners / outbounds come from cluster.json, whatever the
    # pasted text has for them (missing, edited or stale). 1.49: also with no members, when the text
    # still has cluster entries (a config from when this panel was in a cluster): they are dropped.
    if load_cluster()["links"] or has_cluster_entries(s):
        s = custom_conf_with_cluster(s)
    # 1.50: the cluster inbound is not shown in the editor, so say clearly when a node of the user's
    # takes its port (otherwise the reload fails with a bind error)
    held = cluster_reserved_ports() | set(_CLUSTER_PORT_HOLD)
    lst = extract_top_level_yaml_section(s, "listeners")
    for x in (lst if isinstance(lst, list) else []):
        if not isinstance(x, dict) or str(x.get("name") or "").startswith(CLUSTER_LISTENER_PREFIX):
            continue
        try:
            port = int(x.get("port"))
        except (TypeError, ValueError):
            continue
        if port in held:
            raise ValueError(f"节点「{x.get('name') or ''}」的端口 {port} 已被集群互联使用，请换一个端口")
    # mihomo -t does not open TLS files, so a wrong path would "pass" and fail only at runtime.
    missing = missing_cert_files(s)
    if missing:
        raise ValueError("证书文件不存在或无法读取：" + ", ".join(missing))
    old_specs = collect_ufw_specs(read_nodes(), load_inbounds())
    was_custom = is_custom_config_mode()
    default_env = {k: read_env().get(k, "") for k in DEFAULT_ENV_KEYS}
    files = (CUSTOM_CONF, CONF, ENV_FILE, NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON)
    backup = _snapshot_files(files)
    try:
        atomic_write(CUSTOM_CONF, s, 0o640)
        atomic_write(CONF, s, 0o640)
        rc, out = validate_config()
        if rc != 0:
            raise RuntimeError("配置校验失败（mihomo -t）：" + out[-800:])
        sync_env_from_custom_config(s)
        env = read_env()
        new_inbounds, new_proxies, new_providers = parse_custom_config_state(s, env)
        atomic_write(NODES_TSV, "", 0o640)
        atomic_write(INBOUNDS, json.dumps(new_inbounds, indent=2, ensure_ascii=False), 0o600)
        atomic_write(PROXIES_JSON, json.dumps(new_proxies, indent=2, ensure_ascii=False), 0o600)
        atomic_write(PROVIDERS_JSON, json.dumps(new_providers, indent=2, ensure_ascii=False), 0o600)
        rc, out = reload_core({int(i["port"]) for i in new_inbounds} | cluster_ports(), restart=True)
        if rc != 0:
            raise RuntimeError("重载失败：" + out[-800:])
        if not was_custom:
            # 1.47: two separate states. The default mode's nodes / inbounds / outbounds / providers and
            # controller settings are kept aside, untouched while custom mode runs, and come back as they
            # were when it is turned off (disable_custom_config). Routing is default-mode only already.
            for p in (NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON):
                if backup[p] is not None:
                    atomic_write(p + ".tplbak", backup[p], 0o600)
                elif os.path.exists(p + ".tplbak"):
                    os.remove(p + ".tplbak")
            atomic_write(DEFAULT_ENV_BAK, json.dumps(default_env) + "\n", 0o600)
    except Exception:
        _restore_files(backup)
        run([SYSTEMCTL, "restart", "mihomo"])
        raise
    sync_client_files()
    sync_ufw(old_specs, collect_ufw_specs([], new_inbounds))
    wait_mihomo_ports()


def new_default_reality_node(env: dict) -> dict:
    """A fresh install-style VlessReality node on a random free-looking port."""
    reserved = {80, 443, int(env.get("PANEL_PORT", "0") or 0), get_controller_port(env)}
    reserved |= cluster_reserved_ports()
    port = 28443
    for _ in range(1000):
        cand = random.randint(20000, 39999)
        if cand not in reserved and port_is_available(cand):
            port = cand
            break
    priv, pub = reality_keypair()
    dec, enc = vless_x25519_keypair()
    return {
        "name": "VlessReality",
        "port": port,
        "uuid": str(uuidlib.uuid4()),
        "priv": priv,
        "pub": pub,
        "sid": secrets.token_hex(4),
        "sni": pick_reality_sni(),
        "dec": dec,
        "enc": enc,
    }


def _write_template_state(nodes: list, inbs: list, proxies: list, providers: dict, env: dict):
    """Write the panel state + template fragments and assemble CONF from them (no restart)."""
    atomic_write(NODES_TSV, render_nodes_tsv(nodes), 0o640)
    atomic_write(INBOUNDS, json.dumps(inbs, indent=2, ensure_ascii=False), 0o600)
    atomic_write(PROXIES_JSON, json.dumps(proxies, indent=2, ensure_ascii=False), 0o600)
    atomic_write(PROVIDERS_JSON, json.dumps(providers, indent=2, ensure_ascii=False), 0o600)
    atomic_write(FRAG_REALITY, render_reality(nodes), 0o640)
    atomic_write(FRAG_EXTRA, render_extra(inbs), 0o640)
    atomic_write(FRAG_PROXIES, dump_yaml_proxies(proxies), 0o640)
    atomic_write(FRAG_PROVIDERS, dump_yaml_providers(providers), 0o640)
    atomic_write(FRAG_CONTROLLER, render_controller_fragment(env), 0o640)
    get_routing().ensure_seeded()
    atomic_write(CONF, assemble_config(), 0o640)


def _saved_default_env() -> dict:
    """1.49: the default mode's controller settings kept aside while custom mode runs (DEFAULT_ENV_BAK)."""
    try:
        with open(DEFAULT_ENV_BAK) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: str(raw[k]) for k in DEFAULT_ENV_KEYS if isinstance(raw, dict) and raw.get(k)}


def _saved_default_state():
    """The default mode's state kept aside when custom mode was turned on (*.tplbak and DEFAULT_ENV_BAK),
    or None when there is none (custom mode entered before 1.47 kept no controller settings, older
    versions nothing at all). Returns (nodes, inbounds, outbounds, providers, env values)."""
    state_files = (NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON)
    if not any(os.path.exists(p + ".tplbak") for p in state_files):
        return None

    def bak(p, empty):
        try:
            with open(p + ".tplbak") as f:
                return f.read() or empty
        except FileNotFoundError:
            return empty
    try:
        nodes = _parse_nodes_tsv(bak(NODES_TSV, ""))
        inbs = _clean_inbounds(json.loads(bak(INBOUNDS, "[]")))
        proxies = json.loads(bak(PROXIES_JSON, "[]"))
        providers = json.loads(bak(PROVIDERS_JSON, "{}"))
    except (ValueError, TypeError):
        return None
    if not isinstance(proxies, list) or not isinstance(providers, dict):
        return None
    return nodes, inbs, proxies, providers, _saved_default_env()


def disable_custom_config() -> str:
    """Leave custom mode (Settings -> Custom server off). 1.47: the two modes are separate. The custom config is
    kept as CUSTOM_SAVED (offered again when custom server is turned on); the default mode comes back as it
    was before custom mode (nodes, inbounds, outbounds, providers, controller port / secret, kept aside by
    apply_custom_config; routing is default-mode only). Nothing made in custom mode is carried over.
      "restored" - the default mode as it was;
      "reset"    - no saved default state, or it does not pass `mihomo -t` any more (e.g. after a core
                   update): one new default VlessReality node, no outbounds, routing kept;
      "reset-all"- that fails too: restore default server template (reset_to_template_config, routing reset as well).
    Returns which one was used, or "" when custom mode was not in use. Any other failure rolls back."""
    if not is_custom_config_mode():
        return ""
    old_specs = collect_ufw_specs(read_nodes(), load_inbounds())
    state_files = (NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON)
    files = (CUSTOM_CONF, CUSTOM_SAVED, CONF, ENV_FILE) + state_files + (
        FRAG_REALITY, FRAG_EXTRA, FRAG_PROXIES, FRAG_PROVIDERS, FRAG_CONTROLLER)
    backup = _snapshot_files(files)
    saved = _saved_default_state()
    used, last_err = "", ""
    try:
        # 1.49: set aside without the cluster entries (they belong to cluster.json and are put back,
        # current, when the file is loaded again), so a member that leaves in the meantime does not return
        atomic_write(CUSTOM_SAVED, strip_cluster_entries(backup[CUSTOM_CONF]), 0o640)
        os.remove(CUSTOM_CONF)
        if saved:
            for k, v in saved[4].items():   # the custom config's controller settings stay with it
                write_env_var(k, v)
        env = read_env()
        candidates = ([("restored",) + tuple(saved[:4])] if saved else []) + [
            ("reset", [new_default_reality_node(env)], [], [], {})]
        for name, nodes, inbs, proxies, providers in candidates:
            _write_template_state(nodes, inbs, proxies, providers, env)
            rc, out = validate_config()
            if rc == 0:
                used = name
                break
            last_err = out[-800:]
            sys.stderr.write(f"disable_custom_config: {name} state failed mihomo -t, trying next\n")
        if used:
            rc, out = reload_core(restart=True)
            if rc != 0:
                raise RuntimeError("重载失败：" + out[-800:])
    except Exception:
        _restore_files(backup)
        run([SYSTEMCTL, "restart", "mihomo"])
        raise
    if not used:
        sys.stderr.write(f"disable_custom_config: default state refused ({last_err[-200:]}), full reset\n")
        try:
            reset_to_template_config()   # CUSTOM_CONF is gone already: the saved copy stays as it is
        except Exception:
            _restore_files(backup)       # back to custom mode as it was
            run([SYSTEMCTL, "restart", "mihomo"])
            raise
        used = "reset-all"
    for p in state_files:   # the default state is live again: drop the copies
        try:
            os.remove(p + ".tplbak")
        except FileNotFoundError:
            pass
    try:
        os.remove(DEFAULT_ENV_BAK)
    except FileNotFoundError:
        pass
    if used != "reset-all":   # reset_to_template_config did these itself
        sync_client_files()
        sync_ufw(old_specs, collect_ufw_specs(read_nodes(), load_inbounds()))
        wait_mihomo_ports()
    return used


def reset_to_template_config():
    """Restore server config to clean default template and generate a default VlessReality node."""
    env = read_env()
    old_specs = collect_ufw_specs(read_nodes(), load_inbounds())
    files = [CUSTOM_CONF, CUSTOM_SAVED, CONF, ENV_FILE, NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON,
             FRAG_REALITY, FRAG_EXTRA, FRAG_PROXIES, FRAG_PROVIDERS, FRAG_CONTROLLER,
             ROUTING_JSON, FRAG_RULE_PROVIDERS, FRAG_PROXY_GROUPS, FRAG_RULES]
    if os.path.isdir(ROUTING_DIR):
        for fn in os.listdir(ROUTING_DIR):
            if fn.endswith((".yaml", ".yml")):
                files.append(os.path.join(ROUTING_DIR, fn))
    backup = _snapshot_files(files)
    try:
        if os.path.exists(CUSTOM_CONF):
            # 1.49: the custom config's controller port / secret stay with it (modes never mix)
            for k, v in _saved_default_env().items():
                write_env_var(k, v)
            env = read_env()
        default_node = new_default_reality_node(env)
        if os.path.exists(CUSTOM_CONF):
            # 1.41: keep the user's file like disabling custom server does; turning custom mode on again offers it
            # (1.49: without the cluster entries, see disable_custom_config)
            atomic_write(CUSTOM_SAVED, strip_cluster_entries(backup[CUSTOM_CONF]), 0o640)
            os.remove(CUSTOM_CONF)
        atomic_write(NODES_TSV, render_nodes_tsv([default_node]), 0o640)
        atomic_write(INBOUNDS, "[]\n", 0o600)
        atomic_write(PROXIES_JSON, "[]\n", 0o600)
        atomic_write(PROVIDERS_JSON, "{}\n", 0o600)
        atomic_write(FRAG_REALITY, render_reality([default_node]), 0o640)
        atomic_write(FRAG_EXTRA, "", 0o640)
        atomic_write(FRAG_PROXIES, "", 0o640)
        atomic_write(FRAG_PROVIDERS, "", 0o640)
        atomic_write(FRAG_CONTROLLER, render_controller_fragment(env), 0o640)
        get_routing().ensure_seeded(force=True)
        atomic_write(CONF, assemble_config(), 0o640)
        rc, out = validate_config()
        if rc != 0:
            raise RuntimeError("配置校验失败（mihomo -t）：" + out[-800:])
        rc, out = reload_core(restart=True)
        if rc != 0:
            raise RuntimeError("重载失败：" + out[-800:])
        for p in (NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON):
            bak_p = p + ".tplbak"
            if os.path.exists(bak_p):
                os.remove(bak_p)
        if os.path.exists(DEFAULT_ENV_BAK):
            os.remove(DEFAULT_ENV_BAK)
    except Exception:
        _restore_files(backup)
        run([SYSTEMCTL, "restart", "mihomo"])
        raise
    sync_client_files()
    sync_ufw(old_specs, collect_ufw_specs(read_nodes(), load_inbounds()))
    wait_mihomo_ports()


def sanitize_doh_url_line(line: str) -> str:
    """Strip invalid `#group-name&ecs=...` fragments from DoH URLs in DNS nameserver blocks."""
    return re.sub(r'(https?://[^\s"\'#]+/dns-query)#[^\s"\']*', r'\1', line)


def _cluster_client_proxy_name(member_name: str, node_name: str) -> str:
    """Build a collision-resistant client proxy name for a cluster member's inbound node."""
    mn = str(member_name or "").strip()
    nn = str(node_name or "").strip()
    if mn and nn:
        if nn.lower() == mn.lower() or nn.lower().startswith(mn.lower() + "-"):
            return nn
        return f"{mn}-{nn}"
    return nn or mn or "ClusterNode"


def _sanitize_cluster_client_nodes(items) -> list:
    out = []
    seen_ids = set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        inst = str(it.get("instance") or "").strip()
        nkey = str(it.get("node_key") or "").strip()
        cid = str(it.get("id") or (f"{inst}:{nkey}" if inst and nkey else "")).strip()
        cli = it.get("client")
        if not cid or cid in seen_ids or not isinstance(cli, dict) or not cli.get("type") or not cli.get("server"):
            continue
        mname = str(it.get("member_name") or "").strip()
        nname = str(it.get("node_name") or cli.get("name") or "").strip()
        cname = str(it.get("name") or _cluster_client_proxy_name(mname, nname)).strip()
        clean_cli = {k: v for k, v in cli.items() if k != "skip-cert-verify"}
        _normalize_hy2_client(clean_cli)
        clean_cli["name"] = cname
        try:
            port = int(it.get("port") or clean_cli.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        kind = str(it.get("kind") or clean_cli.get("type") or "").strip()
        seen_ids.add(cid)
        out.append({
            "id": cid,
            "instance": inst,
            "member_name": mname,
            "node_key": nkey,
            "node_name": nname,
            "name": cname,
            "kind": kind,
            "kind_label": str(it.get("kind_label") or KIND_ZH.get(kind, kind)),
            "port": port,
            "client": clean_cli,
            "added_at": int(it.get("added_at") or 0),
        })
    return out


def _merge_client_proxies(local_proxies: list, cluster_nodes=None) -> list:
    """Combine local client proxies with added cluster member proxies, ensuring unique names and no skip-cert-verify."""
    out = []
    used = set()
    for p in local_proxies or []:
        if not isinstance(p, dict):
            continue
        clean = {k: v for k, v in p.items() if k != "skip-cert-verify"}
        nm = str(clean.get("name") or "")
        if nm:
            used.add(nm)
        out.append(clean)
    for cn in _sanitize_cluster_client_nodes(cluster_nodes):
        clean = dict(cn["client"])
        base = str(cn.get("name") or clean.get("name") or "ClusterNode").strip()
        cand = base
        if cand in used and cn.get("port"):
            cand = f"{base}-{cn['port']}"
        idx = 2
        while cand in used:
            cand = f"{base}-{idx}"
            idx += 1
        clean["name"] = cand
        used.add(cand)
        out.append(clean)
    return out


def _format_cluster_client_items(cluster_nodes=None) -> list:
    """Serialize imported cluster client nodes for the panel UI (never includes skip-cert-verify)."""
    items = load_client_routing().get("cluster_nodes") or [] if cluster_nodes is None else _sanitize_cluster_client_nodes(cluster_nodes)
    return [
        {
            "id": cn["id"],
            "instance": cn["instance"],
            "member_name": cn["member_name"],
            "node_key": cn["node_key"],
            "node_name": cn["node_name"],
            "name": cn["name"],
            "kind": cn["kind"],
            "kind_label": cn["kind_label"],
            "port": cn["port"],
            "single_config": "- " + json.dumps({k: v for k, v in cn["client"].items() if k != "skip-cert-verify"}, ensure_ascii=False),
        }
        for cn in items
    ]


def _prune_cluster_client_nodes(instances=None, keep_instances=None) -> int:
    """Drop imported cluster client nodes whose member left or was removed from the cluster."""
    drop_set = set(instances) if instances is not None else None
    keep_set = set(keep_instances) if keep_instances is not None else None
    if drop_set is not None and not drop_set and keep_set is None:
        return 0
    removed = 0
    with LOCK:
        cr = load_client_routing()
        saved = cr.get("cluster_nodes") or []
        if not saved:
            return 0
        next_nodes = []
        for entry in saved:
            inst = entry.get("instance") or ""
            if (drop_set is not None and inst in drop_set) or (keep_set is not None and inst not in keep_set):
                removed += 1
            else:
                next_nodes.append(entry)
        if removed:
            save_client_routing(cluster_nodes=next_nodes)
            sync_client_files(live=True)
    return removed


def _sync_cluster_client_nodes_from_members(fetched_members: list, active_instances=None, dropped_instances=None, snapshot=None) -> dict:
    """Reconcile imported cluster client nodes with authoritative peer responses.

    - Members not in `active_instances` or in `dropped_instances` (left / removed from cluster) are pruned.
    - Online members with an authoritative `nodes` list: entries whose node was deleted (and applied) on
      the remote peer are pruned; live entries refresh credentials/name if changed.
    - Offline / unreachable / error members are intentionally left untouched so transient outages do not
      wipe the user's client subscription.
    """
    authoritative_keys = {}
    pending_delete_names = {}
    live_map = {}
    for m in fetched_members or []:
        if not m.get("ok") or not m.get("_nodes_authoritative"):
            continue
        inst = str(m.get("instance") or "")
        if not inst:
            continue
        mname = str(m.get("name") or "")
        keys = set()
        pd_names = set()
        for it in m.get("nodes") or []:
            if not isinstance(it, dict):
                continue
            k = str(it.get("key") or "")
            if it.get("pending_delete"):
                nm = str(it.get("name") or "")
                if nm:
                    pd_names.add(nm)
                continue
            if k:
                keys.add(k)
            cli = it.get("_client")
            if isinstance(cli, dict) and cli.get("type") and cli.get("server") and not it.get("pending_reload"):
                live_map[(inst, k)] = (mname, it, cli)
        authoritative_keys[inst] = keys
        pending_delete_names[inst] = pd_names

    active_set = set(active_instances) if active_instances is not None else None
    drop_set = set(dropped_instances) if dropped_instances is not None else set()
    pruned = 0
    updated_count = 0
    with LOCK:
        if snapshot is not None:
            # Network responses can arrive after a move, leave or re-pair.
            current = {l["instance"]: (l["url"], l["key"]) for l in load_cluster()["links"]}
            if current != snapshot:
                return {"pruned": 0, "updated": 0}
        cr = load_client_routing()
        saved = cr.get("cluster_nodes") or []
        if not saved:
            return {"pruned": 0, "updated": 0}
        next_nodes = []
        for entry in saved:
            inst = entry.get("instance") or ""
            nkey = entry.get("node_key") or ""
            # 1. Peer left or was removed from the cluster -> delete immediately.
            if inst in drop_set or (active_set is not None and inst not in active_set):
                pruned += 1
                continue
            # 2. Peer is online and returned an authoritative node list.
            if inst in authoritative_keys:
                exists = (nkey in authoritative_keys[inst]) or (
                    bool(entry.get("node_name")) and entry["node_name"] in pending_delete_names.get(inst, ())
                )
                if not exists:
                    pruned += 1
                    continue
                hit = live_map.get((inst, nkey))
                if not hit:
                    next_nodes.append(entry)
                    continue
                mname, it, cli = hit
                cname = _cluster_client_proxy_name(mname or entry["member_name"], it.get("name") or entry["node_name"])
                clean_cli = {k: v for k, v in cli.items() if k != "skip-cert-verify"}
                _normalize_hy2_client(clean_cli)
                clean_cli["name"] = cname
                updated = {
                    **entry,
                    "member_name": mname or entry["member_name"],
                    "node_name": str(it.get("name") or entry["node_name"]),
                    "name": cname,
                    "kind": str(it.get("kind") or entry["kind"]),
                    "kind_label": str(it.get("kind_label") or entry["kind_label"]),
                    "port": int(it.get("port") or entry["port"] or 0),
                    "client": clean_cli,
                }
                if updated != entry:
                    updated_count += 1
                next_nodes.append(updated)
                continue
            # 3. Peer is offline / unreachable -> preserve as-is.
            next_nodes.append(entry)
        if pruned or updated_count:
            save_client_routing(cluster_nodes=next_nodes)
            sync_client_files(live=True)
    return {"pruned": pruned, "updated": updated_count}


def load_client_routing() -> dict:
    out = {"extra_rules": [], "custom_yaml": "", "cluster_nodes": []}
    try:
        with open(CLIENT_ROUTING_JSON) as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            rules = raw.get("extra_rules")
            if isinstance(rules, list):
                out["extra_rules"] = [str(r).strip() for r in rules if str(r).strip()]
            cy = raw.get("custom_yaml")
            if isinstance(cy, str):
                out["custom_yaml"] = cy
            out["cluster_nodes"] = _sanitize_cluster_client_nodes(raw.get("cluster_nodes"))
    except Exception:
        pass
    return out


def save_client_routing(extra_rules=None, custom_yaml=None, cluster_nodes=None) -> dict:
    cur = load_client_routing()
    if extra_rules is not None:
        cleaned = []
        for r in extra_rules:
            line = str(r or "").strip()
            if line.startswith("- "):
                line = line[2:].strip()
            if not line:
                continue
            if "\n" in line or "\r" in line:
                raise ValueError("单条客户端分流规则不能包含换行")
            cleaned.append(line)
        cur["extra_rules"] = cleaned
    if custom_yaml is not None:
        cur["custom_yaml"] = str(custom_yaml)
    if cluster_nodes is not None:
        cur["cluster_nodes"] = _sanitize_cluster_client_nodes(cluster_nodes)
    atomic_write(CLIENT_ROUTING_JSON, json.dumps(cur, indent=2, ensure_ascii=False) + "\n", 0o600)
    return cur


def list_client_proxy_groups() -> list:
    """Return proxy-group names defined in the active client template."""
    cr = load_client_routing()
    text = cr["custom_yaml"] if cr["custom_yaml"].strip() else ""
    if not text:
        try:
            with open(resolve_template_path("resources/client.yaml.tpl")) as f:
                text = f.read()
        except OSError:
            return []
    groups = []
    in_pg = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            in_pg = line.startswith("proxy-groups:")
            continue
        if in_pg:
            m = re.match(r"^\s*-\s+name:\s*(.+?)\s*$", line)
            if m:
                groups.append(m.group(1).strip().strip("'\""))
    return groups


_YAML_RULE_UNSAFE = re.compile(r"(?:^[\s\-?:,\[\]{}#&*!|>'\"%@`]|:\s|:$|\s#|\s$)")


def _format_client_rule(rule: str) -> str:
    return json.dumps(rule, ensure_ascii=False) if _YAML_RULE_UNSAFE.search(rule) else rule


def render_subscription(env: dict, live: bool = True) -> str:
    """Full mihomo client config: install Reality nodes + panel/custom inbounds + added cluster nodes.

    live=True (subscription link) uses the running state, not unsaved drafts."""
    nodes, inbs = live_nodes_and_inbounds() if live else (read_nodes(), load_inbounds())
    cr = load_client_routing()
    local_proxies = [reality_client(n, env) for n in nodes] + [i["client"] for i in inbs]
    proxies = _merge_client_proxies(local_proxies, cr.get("cluster_nodes"))
    p_lines = "\n".join("  - " + json.dumps(p, ensure_ascii=False) for p in proxies) if proxies else "  []"
    n_lines = "\n".join("      - " + json.dumps(p["name"], ensure_ascii=False) for p in proxies) if proxies else '      - "DIRECT"'
    extra_rules = cr.get("extra_rules") or []
    custom_yaml = cr.get("custom_yaml") or ""
    if custom_yaml.strip():
        src_lines = custom_yaml.splitlines(keepends=True)
    else:
        tpl_path = resolve_template_path("resources/client.yaml.tpl")
        with open(tpl_path) as f:
            src_lines = f.readlines()
    out = []
    rules_injected = False
    for line in src_lines:
        key = line.rstrip("\r\n")
        if key == "@@PROXIES@@":
            out.append(p_lines + "\n")
        elif key == "@@PROXY_NAMES@@":
            out.append(n_lines + "\n")
        elif extra_rules and not rules_injected and (
            re.fullmatch(r"rules:\s*(?:#.*)?", key)
            or re.fullmatch(r"rules:\s*\[\s*\]\s*(?:#.*)?", key)
        ):
            out.append("rules:\n")
            for r in extra_rules:
                out.append(f"  - {_format_client_rule(r)}\n")
            rules_injected = True
        else:
            out.append(sanitize_doh_url_line(line.replace("@@VERSION@@", VERSION)))
    if extra_rules and not rules_injected:
        out.append("\nrules:\n")
        for r in extra_rules:
            out.append(f"  - {_format_client_rule(r)}\n")
    return "".join(out)


_STATUS_CACHE = {}
_STATUS_CACHE_LOCK = threading.Lock()


def _reset_status_cache():
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE.clear()


def _cached_by_file(kind: str, path: str, compute):
    """compute() once per (kind, path, mtime, size): the state poll runs every 15 s per open page,
    and `mihomo -v` / `openssl x509` only change when the binary / certificate file does."""
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return compute()
    with _STATUS_CACHE_LOCK:
        hit = _STATUS_CACHE.get(kind)
    if hit and hit[0] == key:
        return hit[1]
    val = compute()
    if val:
        with _STATUS_CACHE_LOCK:
            _STATUS_CACHE[kind] = (key, val)
    return val


def mihomo_status() -> dict:
    rc, active = run([SYSTEMCTL, "is-active", "mihomo"])
    active = (active or "").strip().splitlines()[-1] if active else ""
    if rc == 127 or active not in STATE_ZH:
        active = "unknown"
    _, show = run([SYSTEMCTL, "show", "mihomo", "-p", "ActiveEnterTimestamp,ActiveEnterTimestampMonotonic,MainPID,NRestarts"])
    props = dict(l.split("=", 1) for l in show.splitlines() if "=" in l)
    uptime = None   # seconds since the core (re)started, for the uptime metric on the home page
    mono = (props.get("ActiveEnterTimestampMonotonic") or "").strip()
    if active == "active" and mono.isdigit() and int(mono) > 0:
        try:
            with open("/proc/uptime") as f:
                uptime = max(0, int(float(f.read().split()[0]) - int(mono) / 1e6))
        except (OSError, ValueError, IndexError):
            uptime = None
    bin_path = resolve_mihomo_bin()
    ver = _cached_by_file("version", bin_path, lambda: run([bin_path, "-v"])[1])
    # Only sockets of the running core count: a port held by another program (or by another
    # core on the same host) must not show a node as running.
    _, ss = run(["ss", "-Hltunp"])
    lines = (ss or "").splitlines()
    pid = (props.get("MainPID") or "").strip()
    if active in ("inactive", "failed"):
        lines = []
    elif pid.isdigit() and pid != "0" and any("users:(" in l for l in lines):
        lines = [l for l in lines if f"pid={pid}," in l]
    listening = {int(m) for m in re.findall(r":(\d+)\s", " ".join(l.split("users:(")[0] for l in lines) + " ")}
    cert = {}
    if certs_present():
        crt_file = (ROOT + CERT) if os.path.isfile(ROOT + CERT) else CERT
        c = _cached_by_file("cert", crt_file,
                            lambda: run(["openssl", "x509", "-noout", "-enddate", "-issuer", "-in", crt_file])[1])
        cert = {"info": c}
    return {"active": active, "since": props.get("ActiveEnterTimestamp", ""), "uptime": uptime,
            "pid": props.get("MainPID", ""), "restarts": props.get("NRestarts", ""),
            "version": ver.splitlines()[0] if ver else "", "listening": sorted(listening),
            "cert": cert}


_HOST_STATIC_CACHE = {"ts": 0.0, "data": None}
_HOST_STATIC_LOCK = threading.Lock()


def _detect_host_ips(env: dict) -> tuple:
    """Return (ipv4, ipv6) public/global addresses from local interfaces with env fallback."""
    import ipaddress as _ipaddr
    v4_list, v6_list = [], []
    for fam, flag, out_list in ((4, "-4", v4_list), (6, "-6", v6_list)):
        rc, out = run(["ip", flag, "-o", "addr", "show", "scope", "global"])
        if rc == 0 and out:
            for line in out.splitlines():
                if "temporary" in line or "deprecated" in line:
                    continue
                m = re.search(r"\binet6?\s+([^/\s]+)", line)
                if not m:
                    continue
                try:
                    obj = _ipaddr.ip_address(m.group(1))
                except ValueError:
                    continue
                if obj.version != fam or obj.is_loopback or obj.is_link_local:
                    continue
                out_list.append(obj)

    def _pick(lst):
        for o in lst:
            if o.is_global and not o.is_private:
                return str(o)
        return str(lst[0]) if lst else ""

    ipv4 = _pick(v4_list)
    ipv6 = _pick(v6_list)
    srv_ip = (env.get("SERVER_IP") or "").strip()
    if srv_ip:
        try:
            obj = _ipaddr.ip_address(srv_ip.strip("[]"))
            if obj.version == 4 and not ipv4:
                ipv4 = str(obj)
            elif obj.version == 6 and not ipv6:
                ipv6 = str(obj)
        except ValueError:
            pass
    return ipv4, ipv6


def _read_os_pretty_name() -> str:
    try:
        with open("/etc/os-release", encoding="utf-8", errors="replace") as f:
            vals = {}
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip().strip('"').strip("'")
        return vals.get("PRETTY_NAME") or vals.get("NAME") or ""
    except OSError:
        return ""


def _read_cpu_info() -> tuple:
    cores = os.cpu_count() or 1
    model = ""
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.lower().startswith(("model name", "hardware", "processor")):
                    k, _, v = line.partition(":")
                    k = k.strip().lower()
                    v = v.strip()
                    if k == "model name" and v:
                        model = v
                        break
                    if k == "hardware" and v and not model:
                        model = v
    except OSError:
        pass
    if model:
        model = re.sub(r"\s+", " ", model).replace("(R)", "").replace("(TM)", "").strip()
        if len(model) > 48:
            model = model[:48].rstrip()
    return cores, model


def _read_mem_info() -> tuple:
    total_kb = avail_kb = free_kb = buffers_kb = cached_kb = 0
    try:
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 2 or not parts[1].isdigit():
                    continue
                k, val = parts[0].rstrip(":"), int(parts[1])
                if k == "MemTotal":
                    total_kb = val
                elif k == "MemAvailable":
                    avail_kb = val
                elif k == "MemFree":
                    free_kb = val
                elif k == "Buffers":
                    buffers_kb = val
                elif k == "Cached":
                    cached_kb = val
    except OSError:
        return 0, 0, 0
    if total_kb <= 0:
        return 0, 0, 0
    if avail_kb <= 0:
        avail_kb = free_kb + buffers_kb + cached_kb
    used_kb = max(0, total_kb - min(avail_kb, total_kb))
    pct = int(round(used_kb * 100 / total_kb))
    return used_kb * 1024, total_kb * 1024, min(100, max(0, pct))


def _read_disk_info() -> tuple:
    try:
        st = os.statvfs("/")
        total = int(st.f_blocks * st.f_frsize)
        avail = int(st.f_bavail * st.f_frsize)
        free = int(st.f_bfree * st.f_frsize)
        if total <= 0:
            return 0, 0, 0
        used = max(0, total - free)
        denom = used + avail
        pct = int(round(used * 100 / denom)) if denom > 0 else int(round(used * 100 / total))
        return used, total, min(100, max(0, pct))
    except (OSError, AttributeError):
        return 0, 0, 0


def _read_load_and_uptime() -> tuple:
    load = ""
    uptime_s = None
    try:
        with open("/proc/loadavg", encoding="utf-8", errors="replace") as f:
            parts = f.read().split()
            if len(parts) >= 3:
                load = f"{parts[0]} / {parts[1]} / {parts[2]}"
    except OSError:
        pass
    try:
        with open("/proc/uptime", encoding="utf-8", errors="replace") as f:
            uptime_s = max(0, int(float(f.read().split()[0])))
    except (OSError, ValueError, IndexError):
        pass
    return load, uptime_s


def _cpu_usage(now):
    """Caller holds _HOST_STATIC_LOCK. Never sleep in a request for a second sample."""
    prev = _HOST_STATIC_CACHE.get("cpu")
    if prev and now - prev[0] < 1:
        return prev[3]
    try:
        with open("/proc/stat", encoding="ascii") as f:
            ticks = [int(v) for v in f.readline().split()[1:9]]
        total, idle = sum(ticks), ticks[3] + ticks[4]
    except (OSError, ValueError, IndexError):
        return None
    pct = None
    if prev and total > prev[1] and idle >= prev[2]:
        pct = max(0, min(100, round(100 * (1 - (idle - prev[2]) / (total - prev[1])))))
    _HOST_STATIC_CACHE["cpu"] = (now, total, idle, pct)
    return pct


def get_host_info(env: dict = None) -> dict:
    """Host IP and system metrics for the homepage server info card (local-only, zero external calls)."""
    import platform as _platform
    from cg_cert import is_ip_addr
    env = env if env is not None else read_env()
    now = time.monotonic()
    with _HOST_STATIC_LOCK:
        cached = _HOST_STATIC_CACHE["data"]
        if not cached or now - _HOST_STATIC_CACHE["ts"] > 60.0:
            ipv4, ipv6 = _detect_host_ips(env)
            cores, cpu_model = _read_cpu_info()
            os_name = _read_os_pretty_name() or f"{_platform.system()} {_platform.release()}".strip()
            cached = {
                "hostname": socket.gethostname() or "",
                "os_name": os_name,
                "kernel": _platform.release() or "",
                "arch": _platform.machine() or "",
                "cpu_cores": cores,
                "cpu_model": cpu_model,
                "ipv4": ipv4,
                "ipv6": ipv6,
            }
            _HOST_STATIC_CACHE["ts"] = now
            _HOST_STATIC_CACHE["data"] = cached
        base = dict(cached)
        base["cpu_pct"] = _cpu_usage(now)

    mem_used, mem_total, mem_pct = _read_mem_info()
    disk_used, disk_total, disk_pct = _read_disk_info()
    load_avg, sys_uptime_s = _read_load_and_uptime()

    server_ip = (env.get("SERVER_IP") or "").strip()
    if server_ip:
        if ":" in server_ip and not base["ipv6"]:
            base["ipv6"] = server_ip.strip("[]")
        elif ":" not in server_ip and not base["ipv4"]:
            base["ipv4"] = server_ip
    domain = (env.get("DOMAIN") or "").strip()
    ip_stack = "dual" if (base["ipv4"] and base["ipv6"]) else ("ipv6" if base["ipv6"] else ("ipv4" if base["ipv4"] else ""))
    return {
        **base,
        "server_ip": server_ip or base["ipv4"] or base["ipv6"],
        "domain": domain,
        "is_ip_cert": bool(domain and is_ip_addr(domain)),
        "ip_stack": ip_stack,
        "mem_used": mem_used,
        "mem_total": mem_total,
        "mem_pct": mem_pct,
        "disk_used": disk_used,
        "disk_total": disk_total,
        "disk_pct": disk_pct,
        "load_avg": load_avg,
        "sys_uptime_s": sys_uptime_s,
    }

