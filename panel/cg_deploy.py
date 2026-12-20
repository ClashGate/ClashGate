"""Remote VPS SSH deployment and automatic cluster onboarding for ClashGate.

Stdlib only: invokes the system OpenSSH `ssh` client (using SSH_ASKPASS for
password auth and a 0600 temp file for private-key auth), optionally updates
Cloudflare DNS A/AAAA records via the Cloudflare v4 API, runs ClashGate's
non-interactive installer on the target host, optionally copies portable
local configuration, and pairs the new server into the cluster.
"""
import base64
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


_HOST_RE = re.compile(r"^[A-Za-z0-9._:\[\]-]{1,255}$")
_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,63}$")
_DOMAIN_RE = re.compile(r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_WILDCARD_DOMAIN_RE = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def bind():
    """Bind symbols shared from panel.py."""
    p = sys.modules["panel"]
    g = globals()
    for key, val in p.__dict__.items():
        if key.startswith("__") or key == "bind":
            continue
        if key in g and getattr(g[key], "__module__", None) == __name__:
            continue
        g[key] = val


def _is_ip_str(host: str) -> bool:
    s = (host or "").strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _strip_brackets(host: str) -> str:
    s = (host or "").strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    return s


def _sanitize_output(text: str, secrets_to_mask=()) -> str:
    out = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")
    for sec in secrets_to_mask:
        if sec and len(sec) >= 4:
            out = out.replace(sec, "***")
    return out.strip()


def _cf_api_request(method: str, path: str, token: str, payload: dict = None, timeout: float = 15.0) -> tuple:
    url = "https://api.cloudflare.com/client/v4" + path
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8", "replace") or "{}")
            return r.status, body
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace") or "{}")
        except Exception:
            body = {}
        return e.code, body
    except (OSError, ValueError) as e:
        return 0, {"errors": [{"message": str(e)}]}


def cf_ensure_dns_record(token: str, domain: str, target_ip: str, timeout: float = 15.0) -> tuple:
    """Create or update a DNS-only (proxied=False) A/AAAA record in Cloudflare.

    Returns (ok: bool, action: str, message: str).
    """
    token = (token or "").strip()
    ip_clean = _strip_brackets(target_ip)
    try:
        ip_obj = ipaddress.ip_address(ip_clean)
    except ValueError:
        return False, "error", f"目标 IP 地址无效：{target_ip}"
    rtype = "AAAA" if ip_obj.version == 6 else "A"
    hostname = (domain or "").strip().lower()
    if hostname.startswith("*."):
        hostname = hostname[2:]
    hostname = hostname.strip(".")
    if not hostname or "." not in hostname:
        return False, "error", f"域名格式无效：{domain}"

    zone_id = ""
    probe = hostname
    while "." in probe:
        qs = urllib.parse.urlencode({"name": probe, "per_page": 1})
        code, body = _cf_api_request("GET", f"/zones?{qs}", token, timeout=timeout)
        if code in (400, 401, 403):
            return False, "auth", "Cloudflare API Token 无效或缺少 DNS 编辑权限，请手动配置 DNS 解析或更换 Token"
        if code == 0:
            return False, "network", "无法连接 Cloudflare API，请手动配置 DNS 解析后重试"
        res = body.get("result") if isinstance(body, dict) else None
        if isinstance(res, list) and res:
            zone_id = str(res[0].get("id") or "")
            break
        probe = probe.split(".", 1)[1]

    if not zone_id:
        return False, "no_zone", f"当前 Cloudflare 账号下找不到域名「{hostname}」对应的区域，请手动添加 {rtype} 记录（灰云仅 DNS）"

    qs = urllib.parse.urlencode({"type": rtype, "name": hostname, "per_page": 5})
    code, body = _cf_api_request("GET", f"/zones/{zone_id}/dns_records?{qs}", token, timeout=timeout)
    if code in (401, 403):
        return False, "auth", "Cloudflare API Token 缺少 DNS 读写权限，请手动添加解析记录（灰云仅 DNS）"
    if code != 200 or not isinstance(body, dict):
        return False, "error", "查询 Cloudflare DNS 记录失败，请手动添加解析记录（灰云仅 DNS）"

    existing = body.get("result") or []
    rec_payload = {
        "type": rtype,
        "name": hostname,
        "content": str(ip_obj),
        "ttl": 1,
        "proxied": False,
    }
    if existing and isinstance(existing[0], dict) and existing[0].get("id"):
        rec = existing[0]
        if str(rec.get("content") or "") == str(ip_obj) and rec.get("proxied") is False:
            return True, "unchanged", f"{hostname} {rtype} -> {ip_obj}"
        rec_id = str(rec["id"])
        code, body = _cf_api_request("PUT", f"/zones/{zone_id}/dns_records/{rec_id}", token, rec_payload, timeout=timeout)
        if code in (200, 201) and isinstance(body, dict) and body.get("success"):
            return True, "updated", f"{hostname} {rtype} -> {ip_obj}"
    else:
        code, body = _cf_api_request("POST", f"/zones/{zone_id}/dns_records", token, rec_payload, timeout=timeout)
        if code in (200, 201) and isinstance(body, dict) and body.get("success"):
            return True, "created", f"{hostname} {rtype} -> {ip_obj}"

    if code in (401, 403):
        return False, "auth", "Cloudflare API Token 缺少 Zone.DNS 编辑权限，请手动添加解析记录（灰云仅 DNS）"
    errs = (body.get("errors") or []) if isinstance(body, dict) else []
    reason = str(errs[0].get("message") or "") if errs and isinstance(errs[0], dict) else f"HTTP {code}"
    return False, "error", f"写入 Cloudflare DNS 记录失败：{reason}，请手动添加 {rtype} 记录（灰云仅 DNS）"


def ssh_run(
    host: str,
    port: int,
    user: str,
    auth_type: str,
    secret: str,
    script: str,
    timeout: int = 300,
) -> tuple:
    """Execute a bash script on a remote Linux server via OpenSSH without external dependencies.

    Uses SSH_ASKPASS + start_new_session for password authentication, or a 0600 temporary key file
    for private-key authentication. Never places secrets on the command line.
    """
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        raise ClusterError("本机未安装 ssh 客户端（openssh-client），无法远程部署")
    host_clean = _strip_brackets(host)
    if not host_clean or host_clean.startswith("-") or not _HOST_RE.fullmatch(host_clean):
        raise ClusterError("目标服务器地址格式不正确")
    if not (1 <= int(port) <= 65535):
        raise ClusterError("SSH 端口范围须为 1-65535")
    if not _USER_RE.fullmatch(user or ""):
        raise ClusterError("SSH 用户名格式不正确")
    if auth_type not in ("password", "key"):
        raise ClusterError("无效的 SSH 认证方式")
    if not (secret or "").strip():
        raise ClusterError("请填写 SSH 密码或私钥")

    td = tempfile.mkdtemp(prefix="cg-ssh-")
    os.chmod(td, 0o700)
    try:
        cmd = [
            ssh_bin,
            "-p", str(int(port)),
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=3",
        ]
        env = dict(os.environ)
        env["LC_ALL"] = "C"

        if auth_type == "key":
            key_path = os.path.join(td, "id_key")
            key_text = secret.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"
            with open(key_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(key_text)
            os.chmod(key_path, 0o600)
            cmd += [
                "-i", key_path,
                "-o", "IdentitiesOnly=yes",
                "-o", "BatchMode=yes",
                "-o", "PasswordAuthentication=no",
            ]
        else:
            pw_path = os.path.join(td, "pw")
            ask_path = os.path.join(td, "askpass.sh")
            with open(pw_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(secret)
            os.chmod(pw_path, 0o600)
            with open(ask_path, "w", encoding="utf-8", newline="\n") as f:
                f.write('#!/bin/sh\nexec cat "$CG_SSH_PW_FILE"\n')
            os.chmod(ask_path, 0o700)
            env["CG_SSH_PW_FILE"] = pw_path
            env["SSH_ASKPASS"] = ask_path
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env["DISPLAY"] = "cg:0"
            cmd += [
                "-o", "BatchMode=no",
                "-o", "PubkeyAuthentication=no",
                "-o", "PreferredAuthentications=password,keyboard-interactive",
                "-o", "NumberOfPasswordPrompts=1",
            ]

        remote_cmd = "bash -s" if user == "root" else "sudo -n bash -s"
        cmd += [f"{user}@{host_clean}", remote_cmd]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
        try:
            out_bytes, _ = proc.communicate(script.encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            out_bytes, _ = proc.communicate()
            return 124, _sanitize_output(out_bytes.decode("utf-8", "replace"), (secret,))
        text = _sanitize_output(out_bytes.decode("utf-8", "replace"), (secret,))
        return proc.returncode, text
    finally:
        shutil.rmtree(td, ignore_errors=True)


def _friendly_ssh_error(rc: int, out: str, auth_type: str, user: str) -> str:
    low = (out or "").lower()
    if rc == 124:
        return "SSH 连接或执行超时，请检查服务器网络与防火墙"
    if "permission denied" in low or "authentication failed" in low:
        return "SSH 认证失败，请检查用户名和私钥是否正确（加密私钥需先移除口令）" if auth_type == "key" else "SSH 认证失败，请检查用户名和密码是否正确"
    if "sudo:" in low and ("password is required" in low or "not allowed" in low or "a terminal is required" in low):
        return f"用户 {user} 没有免密 sudo 权限，请改用 root 登录"
    if "connection refused" in low:
        return "SSH 连接被拒绝，请检查 IP 和 SSH 端口是否正确"
    if "could not resolve hostname" in low or "name or service not known" in low:
        return "无法解析目标服务器地址，请检查填写是否正确"
    if "no route to host" in low or "network is unreachable" in low or "connection timed out" in low:
        return "无法连接到目标服务器，请检查 IP、SSH 端口和防火墙"
    if "already_installed" in out:
        return "目标服务器已安装 ClashGate，请切换到「添加已有面板」直接输入地址与密码加入集群"
    tail = "\n".join((out or "").splitlines()[-6:]).strip()
    return f"远程执行失败：{tail}" if tail else f"远程执行失败（退出码 {rc}）"


def build_deploy_config_bundle(target_node_name: str = "") -> dict:
    """Snapshot portable configuration from this panel to copy onto a newly deployed server."""
    settings = load_panel_settings()
    copy_settings = {
        "auto_update": bool(settings.get("auto_update")),
        "update_channel": str(settings.get("update_channel") or ""),
        "custom_server_enabled": bool(settings.get("custom_server_enabled")),
        "telemetry_enabled": bool(settings.get("telemetry_enabled", True)),
    }
    if target_node_name:
        copy_settings["node_name"] = target_node_name

    # Local panel password hash (copied after pairing so the user keeps one password).
    pw_hash = ""
    try:
        with open(CS_ROOT + "/panel.json") as f:
            pd = json.load(f)
        if isinstance(pd, dict):
            pw_hash = str(pd.get("password_hash") or "")
    except Exception:
        pass

    proxies = [p for p in load_server_proxies() if not is_cluster_outbound(p.get("name"))]
    providers = load_proxy_providers()

    routing_meta = None
    routing_files = {}
    try:
        if os.path.isfile(ROUTING_JSON):
            with open(ROUTING_JSON) as f:
                routing_meta = json.load(f)
        if os.path.isdir(ROUTING_DIR):
            for fn in sorted(os.listdir(ROUTING_DIR)):
                if fn.endswith((".yaml", ".yml")) and not fn.endswith(".rules.yaml"):
                    with open(os.path.join(ROUTING_DIR, fn)) as f:
                        routing_files[fn] = f.read()
    except Exception:
        routing_meta = None
        routing_files = {}

    client_routing = {}
    try:
        cr = load_client_routing()
        if isinstance(cr, dict):
            client_routing = {k: v for k, v in cr.items() if k != "cluster_nodes"}
    except Exception:
        client_routing = {}

    extra_kinds = []
    for inb in load_inbounds():
        k = str(inb.get("kind") or "")
        if k in TYPES and k != "vless-reality":
            if k in CUSTOM_ONLY_TYPES and not copy_settings["custom_server_enabled"]:
                continue
            extra_kinds.append(k)

    return {
        "password_hash": pw_hash,
        "panel_settings": copy_settings,
        "proxies": proxies,
        "providers": providers,
        "routing_meta": routing_meta,
        "routing_files": routing_files,
        "client_routing": client_routing,
        "extra_kinds": extra_kinds,
    }


def _recommended_deploy_cert_mode(env: dict = None) -> str:
    env = env if env is not None else read_env()
    mode = (env.get("CERT_MODE") or "port").strip().lower()
    dom = (env.get("DOMAIN") or "").strip()
    if mode == "dns":
        return "dns"
    if mode == "manual":
        return "ip"
    if _is_ip_str(dom):
        return "ip"
    return "port"


def _remote_preflight_script() -> str:
    return r"""set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "CG_ERR:NOT_ROOT"
  exit 11
fi
if [ -f /etc/clashgate/nodes.tsv ]; then
  echo "CG_ERR:ALREADY_INSTALLED"
  exit 12
fi
if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq >/dev/null 2>&1 || true
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl tar ca-certificates >/dev/null 2>&1
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q curl tar ca-certificates >/dev/null 2>&1
  elif command -v yum >/dev/null 2>&1; then
    yum install -y -q curl tar ca-certificates >/dev/null 2>&1
  fi
fi
PUB_IP=""
for u in https://api.ipify.org https://ifconfig.me https://ipv4.icanhazip.com; do
  ip=$(curl -fsS -4 --max-time 5 "$u" 2>/dev/null | tr -d '[:space:]' || true)
  if echo "$ip" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then PUB_IP="$ip"; break; fi
done
if [ -z "$PUB_IP" ]; then
  for u in https://api64.ipify.org https://ipv6.icanhazip.com https://ifconfig.co; do
    ip=$(curl -fsS -6 --max-time 5 "$u" 2>/dev/null | tr -d '[:space:]' || true)
    if echo "$ip" | grep -Eq '^[0-9A-Fa-f:]*:[0-9A-Fa-f:]+$'; then PUB_IP="$ip"; break; fi
  done
fi
echo "CG_PREFLIGHT_OK"
echo "CG_PUB_IP=$PUB_IP"
"""


def _remote_install_script(
    owner: str,
    repo_name: str,
    branch: str,
    cert_mode: str,
    domain: str,
    cf_token: str,
    tmp_pw: str,
    lang: str,
) -> str:
    raw_url = f"https://raw.githubusercontent.com/{owner}/{repo_name}/{branch}/install.sh"
    args = []
    if cert_mode == "ip":
        args = ["--cert-mode", "ip"]
    elif cert_mode == "dns":
        args = ["--cert-mode", "dns", "-d", domain, "--cf-token", cf_token]
    else:
        args = ["--cert-mode", "port", "-d", domain]
    args_sh = " ".join(shlex.quote(a) for a in args)
    return f"""set -Eeuo pipefail
export REPO_OWNER={shlex.quote(owner)}
export REPO_NAME={shlex.quote(repo_name)}
export REPO_BRANCH={shlex.quote(branch)}
export CLASHGATE_LANG={shlex.quote(lang or 'zh')}
export CS_LANG_PICKED=1
INST_TMP=$(mktemp /tmp/cg-install.XXXXXX.sh)
trap 'rm -f "$INST_TMP"' EXIT
curl -fsSL --connect-timeout 15 --max-time 120 --retry 3 {shlex.quote(raw_url)} -o "$INST_TMP"
bash "$INST_TMP" {args_sh}
PY=$(command -v python3 || true)
TMP_PW={shlex.quote(tmp_pw)}
"$PY" - "$TMP_PW" <<'PYEOF'
import json, os, subprocess, sys
pw = sys.argv[1]
h = subprocess.check_output([sys.executable, "/etc/clashgate/panel/panel.py", "hash-password"], input=(pw + "\n").encode(), timeout=30).decode().strip()
cfg_path = "/etc/clashgate/panel.json"
with open(cfg_path) as f:
    d = json.load(f)
d["password_hash"] = h
tmp = cfg_path + ".tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
os.chmod(tmp, 0o600)
os.replace(tmp, cfg_path)
PYEOF
rm -f /etc/clashgate/sessions.json
systemctl restart clashgate
. /etc/clashgate/clashgate.env
H="$DOMAIN"
[[ $H == *:* ]] && UH="[$H]" || UH="$H"
LO=127.0.0.1
[[ ${{SERVER_IP:-}} == *:* || $H == *:* ]] && LO='[::1]'
for i in $(seq 1 20); do
  if curl -sk --max-time 3 --resolve "$H:$PANEL_PORT:$LO" "https://$UH:$PANEL_PORT/healthz" 2>/dev/null | grep -q '^ok$'; then
    break
  fi
  sleep 1
done
echo "CG_INSTALL_OK"
echo "CG_DOMAIN=$DOMAIN"
echo "CG_PANEL_PORT=$PANEL_PORT"
echo "CG_SERVER_IP=${{SERVER_IP:-}}"
"""


def _remote_apply_bundle_script(bundle: dict) -> str:
    b64 = base64.b64encode(json.dumps(bundle, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return f"""set -euo pipefail
python3 - <<'PYEOF'
import base64, json, os, sys
sys.path.insert(0, "/etc/clashgate/panel")
import panel as P

bundle = json.loads(base64.b64decode({b64!r}).decode("utf-8"))
ps = bundle.get("panel_settings") or {{}}
if ps:
    upd = {{}}
    for k in ("auto_update", "custom_server_enabled", "telemetry_enabled"):
        if k in ps:
            upd[k] = bool(ps[k])
    if ps.get("update_channel") in ("stable", "test"):
        upd["update_channel"] = ps["update_channel"]
    if ps.get("node_name"):
        try:
            upd["node_name"] = P.validate_node_name(ps["node_name"])
        except ValueError:
            pass
    if upd:
        P.save_panel_settings(upd)

if bundle.get("copy_full", True):
    env = P.read_env()
    old_specs = P.collect_ufw_specs(P.read_nodes(), P.load_inbounds())
    snap_paths = [
        P.CONF, P.INBOUNDS, P.PROXIES_JSON, P.PROVIDERS_JSON,
        P.FRAG_EXTRA, P.FRAG_PROXIES, P.FRAG_PROVIDERS,
        P.ROUTING_JSON, P.FRAG_RULE_PROVIDERS, P.FRAG_PROXY_GROUPS, P.FRAG_RULES,
        P.CLIENT_ROUTING_JSON,
    ]
    backup = P._snapshot_files(snap_paths)
    try:
        proxies = bundle.get("proxies") or []
        if proxies:
            P.atomic_write(P.PROXIES_JSON, json.dumps(proxies, indent=2, ensure_ascii=False), 0o600)
            P.atomic_write(P.FRAG_PROXIES, P.dump_yaml_proxies(proxies), 0o640)
        providers = bundle.get("providers") or {{}}
        if providers:
            P.atomic_write(P.PROVIDERS_JSON, json.dumps(providers, indent=2, ensure_ascii=False), 0o600)
            P.atomic_write(P.FRAG_PROVIDERS, P.dump_yaml_providers(providers), 0o640)
        rmeta = bundle.get("routing_meta")
        rfiles = bundle.get("routing_files") or {{}}
        if isinstance(rmeta, dict) and rfiles:
            os.makedirs(P.ROUTING_DIR, exist_ok=True)
            for fn, content in rfiles.items():
                if "/" not in fn and "\\\\" not in fn and fn.endswith((".yaml", ".yml")):
                    P.atomic_write(os.path.join(P.ROUTING_DIR, fn), str(content), 0o640)
            P.atomic_write(P.ROUTING_JSON, json.dumps(rmeta, indent=2, ensure_ascii=False) + "\\n", 0o640)
            P.get_routing().regenerate_frags()
        cr = bundle.get("client_routing")
        if isinstance(cr, dict) and cr:
            P.save_client_routing(cr)
        extra_kinds = bundle.get("extra_kinds") or []
        if extra_kinds:
            cur_inbs = P.load_inbounds()
            adv = bool(P.load_panel_settings().get("custom_server_enabled"))
            for kind in extra_kinds:
                try:
                    item = P.build_inbound(kind, {{}}, env, advanced=adv)
                    cur_inbs.append(item)
                    P.atomic_write(P.INBOUNDS, json.dumps(cur_inbs, indent=2, ensure_ascii=False), 0o600)
                except Exception as e:
                    sys.stderr.write(f"skip inbound {{kind}}: {{e}}\\n")
            P.atomic_write(P.FRAG_EXTRA, P.render_extra(cur_inbs), 0o640)
        P.atomic_write(P.CONF, P.assemble_config(), 0o640)
        rc, out = P.validate_config()
        if rc != 0:
            raise RuntimeError(out[-400:])
        P.sync_client_files()
        P.sync_ufw(old_specs, P.collect_ufw_specs(P.read_nodes(), P.load_inbounds()))
        P.reload_core(restart=True)
        print("CG_SYNC_OK")
    except Exception as e:
        P._restore_files(backup)
        P.atomic_write(P.CONF, P.assemble_config(), 0o640)
        P.reload_core(restart=True)
        print("CG_SYNC_WARN:" + str(e)[:200])
else:
    print("CG_SYNC_OK")
PYEOF
systemctl restart clashgate
"""


def _remote_sync_password_script(password_hash: str) -> str:
    return f"""set -euo pipefail
python3 - {shlex.quote(password_hash)} <<'PYEOF'
import json, os, sys
h = sys.argv[1]
cfg_path = "/etc/clashgate/panel.json"
with open(cfg_path) as f:
    d = json.load(f)
d["password_hash"] = h
tmp = cfg_path + ".tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2)
    f.write("\\n")
os.chmod(tmp, 0o600)
os.replace(tmp, cfg_path)
PYEOF
rm -f /etc/clashgate/sessions.json
systemctl restart clashgate
echo "CG_PW_SYNC_OK"
"""


def _parse_kv(output: str, key: str) -> str:
    prefix = key + "="
    for line in reversed((output or "").splitlines()):
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def cluster_deploy_remote(opts: dict, lang: str = "zh") -> tuple:
    """Deploy ClashGate onto a fresh VPS over SSH and join it into this cluster.

    Returns (msg: str, ok: bool, detail: str). Must be invoked under _CLUSTER_OP_LOCK.
    """
    host = _strip_brackets(opts.get("host", ""))
    try:
        ssh_port = int(opts.get("ssh_port") or 22)
    except (TypeError, ValueError):
        raise ClusterError("SSH 端口格式不正确")
    ssh_user = str(opts.get("ssh_user") or "root").strip()
    auth_type = str(opts.get("auth_type") or "password").strip().lower()
    ssh_secret = str(opts.get("ssh_password") or "") if auth_type == "password" else str(opts.get("ssh_key") or "")
    cert_mode = str(opts.get("cert_mode") or "ip").strip().lower()
    domain = str(opts.get("domain") or "").strip().lower()
    cf_token = str(opts.get("cf_token") or "").strip()
    auto_dns = bool(opts.get("auto_dns", True))
    copy_config = bool(opts.get("copy_config", True))
    node_name_raw = str(opts.get("node_name") or "").strip()
    target_node_name = validate_node_name(node_name_raw) if node_name_raw else ""

    if not host or host.startswith("-") or not _HOST_RE.fullmatch(host):
        raise ClusterError("请填写有效的目标服务器 IP 或主机名")
    if not (1 <= ssh_port <= 65535):
        raise ClusterError("SSH 端口范围须为 1-65535")
    if not _USER_RE.fullmatch(ssh_user):
        raise ClusterError("SSH 用户名格式不正确")
    if auth_type not in ("password", "key"):
        raise ClusterError("请选择密码或 SSH 私钥认证")
    if not ssh_secret.strip():
        raise ClusterError("请填写 SSH 密码" if auth_type == "password" else "请粘贴 SSH 私钥")
    if cert_mode not in ("ip", "dns", "port"):
        raise ClusterError("无效的证书模式")

    env = read_env()
    if cert_mode == "dns":
        if not domain or not _WILDCARD_DOMAIN_RE.fullmatch(domain):
            raise ClusterError("请填写有效的域名（如 jp.example.com 或 *.example.com）")
        if not cf_token and opts.get("use_local_cf_token"):
            cf_token = (env.get("CF_TOKEN") or "").strip()
        if not cf_token:
            raise ClusterError("Cloudflare DNS 模式需要填写 Cloudflare API Token")
        if re.search(r'[\s"\'`$\\]', cf_token):
            raise ClusterError("API Token 不能包含空格或引号")
    elif cert_mode == "port":
        if not domain or not _DOMAIN_RE.fullmatch(domain):
            raise ClusterError("端口模式请填写具体域名（如 jp.example.com，不支持通配符）")

    # 1. SSH preflight & detect public IP
    cluster_stage("正在 SSH 连接目标服务器并检查环境")
    rc, out = ssh_run(host, ssh_port, ssh_user, auth_type, ssh_secret, _remote_preflight_script(), timeout=90)
    if rc != 0 or "CG_PREFLIGHT_OK" not in out:
        if "CG_ERR:ALREADY_INSTALLED" in out:
            raise ClusterError("目标服务器已安装 ClashGate，请切换到「添加已有面板」加入集群")
        if "CG_ERR:NOT_ROOT" in out:
            raise ClusterError(f"用户 {ssh_user} 没有 root 权限，请改用 root 登录")
        raise ClusterError(_friendly_ssh_error(rc, out, auth_type, ssh_user))

    target_pub_ip = _parse_kv(out, "CG_PUB_IP") or (host if _is_ip_str(host) else "")
    notes = []

    # 2. Optional Cloudflare auto-DNS (A / AAAA, grey cloud)
    if cert_mode == "dns" and auto_dns:
        if not target_pub_ip:
            raise ClusterError("未能探测到目标服务器公网 IP，请先手动配置 DNS 解析并取消勾选自动写入 DNS")
        cluster_stage("正在写入 Cloudflare DNS 记录")
        ok_dns, act_dns, msg_dns = cf_ensure_dns_record(cf_token, domain, target_pub_ip)
        if not ok_dns:
            raise ClusterError(msg_dns)
        if act_dns in ("created", "updated"):
            notes.append(f"已自动配置 Cloudflare DNS（{msg_dns}）")

    # 3. Non-interactive ClashGate installation on the remote VPS
    cluster_stage("正在目标服务器安装 ClashGate（约 1~2 分钟）")
    target = resolve_update_target()
    tmp_pw = secrets.token_urlsafe(18)
    inst_script = _remote_install_script(
        target["owner"], target["name"], target["branch"],
        cert_mode, domain, cf_token, tmp_pw, lang,
    )
    rc, out = ssh_run(host, ssh_port, ssh_user, auth_type, ssh_secret, inst_script, timeout=420)
    if rc != 0 or "CG_INSTALL_OK" not in out:
        clean_tail = _sanitize_output(out, (ssh_secret, cf_token, tmp_pw))
        lines = [l for l in clean_tail.splitlines() if l.strip()]
        err_hint = lines[-1] if lines else f"退出码 {rc}"
        return f"目标服务器安装 ClashGate 失败：{err_hint}", False, "\n".join(lines[-30:])

    remote_domain = _parse_kv(out, "CG_DOMAIN") or (domain.removeprefix("*.") if domain else target_pub_ip)
    remote_port = _parse_kv(out, "CG_PANEL_PORT")
    if not remote_domain or not remote_port.isdigit():
        return "安装完成但未能读取新面板地址，请登录目标服务器执行 clashgate info 查看", False, _sanitize_output(out[-1200:], (ssh_secret, cf_token, tmp_pw))
    remote_url = f"https://[{remote_domain}]:{remote_port}" if ":" in remote_domain else f"https://{remote_domain}:{remote_port}"

    # 4. Copy portable config & optional custom node name to remote server
    bundle = build_deploy_config_bundle(target_node_name) if (copy_config or target_node_name) else {}
    pw_hash_to_sync = bundle.get("password_hash", "") if copy_config else ""
    if copy_config or target_node_name:
        cluster_stage("正在同步本机配置到目标服务器")
        sync_payload = dict(bundle)
        sync_payload.pop("password_hash", None)
        sync_payload["copy_full"] = bool(copy_config)
        rc_s, out_s = ssh_run(host, ssh_port, ssh_user, auth_type, ssh_secret, _remote_apply_bundle_script(sync_payload), timeout=120)
        if rc_s != 0 or "CG_SYNC_WARN:" in out_s:
            notes.append("部分本机配置未能同步，已保留新服务器默认配置")
        elif copy_config:
            notes.append("已复制本机出站、分流与设置")

    # 5. Pair the newly installed panel into this cluster (retry briefly for DNS propagation)
    cluster_stage("正在将新服务器加入集群")
    link = None
    rep = None
    batch = None
    last_err = None
    for attempt in range(4):
        try:
            with cluster_batch() as b:
                link, rep_m = cluster_pair(remote_url, {"password": tmp_pw})
                del rep_m
                rep = cluster_sync()
                batch = b
            last_err = None
            break
        except ClusterError as e:
            last_err = e
            if attempt < 3:
                time.sleep(5)
    if last_err is not None or not link:
        pw_note = f"（面板地址：{remote_url}，初始密码：{tmp_pw}）"
        if copy_config and pw_hash_to_sync:
            rc_p, _ = ssh_run(host, ssh_port, ssh_user, auth_type, ssh_secret, _remote_sync_password_script(pw_hash_to_sync), timeout=60)
            if rc_p == 0:
                pw_note = f"（面板地址：{remote_url}，已同步为本机密码）"
        return f"ClashGate 已安装在目标服务器，但自动加入集群失败：{last_err}{pw_note}", False, ""

    # 6. Sync local panel password hash onto the new server when copy_config is enabled
    if copy_config and pw_hash_to_sync:
        cluster_stage("正在同步面板登录密码")
        rc_p, _ = ssh_run(host, ssh_port, ssh_user, auth_type, ssh_secret, _remote_sync_password_script(pw_hash_to_sync), timeout=60)
        if rc_p == 0:
            notes.append("登录密码已与本机保持一致")
        else:
            notes.append(f"密码同步未完成，新面板临时密码为 {tmp_pw}")
    else:
        notes.append(f"新面板初始密码：{tmp_pw}")

    msg = f"已在目标服务器部署并加入集群「{link['name']}」（{remote_url}）"
    extra_parts = [x for x in [cluster_report_text(rep) if rep else "", cluster_batch_text(batch) if batch else ""] if x]
    extra_parts.extend(notes)
    if extra_parts:
        msg = f"{msg}；{'；'.join(extra_parts)}"
    return msg, True, ""
