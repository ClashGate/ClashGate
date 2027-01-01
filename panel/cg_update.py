"""Traffic stats, core updates, and panel self-upgrade. Moved out of panel.py unchanged."""
import datetime
import gzip
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse, quote


def bind():
    """Copy panel constants and helpers after panel.py has finished loading."""
    mod = sys.modules.get("panel") or sys.modules.get("__main__")
    g = globals()
    for key, val in mod.__dict__.items():
        if key.startswith("__") or key in g:
            continue
        g[key] = val


# ---------------------------------------------------------------- Traffic stats & Update helpers
TRAFFIC_LOCK = threading.Lock()
_CONN_SEEN = {}


def _format_bytes(b: int) -> str:
    b = max(0, int(b))
    if b >= 1024 ** 3:
        return f"{b / (1024 ** 3):.2f} GB"
    if b >= 1024 ** 2:
        return f"{b / (1024 ** 2):.1f} MB"
    if b >= 1024:
        return f"{b / 1024:.0f} KB"
    return f"{b} B"


def format_traffic_gb(total_bytes: int) -> str:
    gb = max(0, int(total_bytes)) / (1024 ** 3)
    return f"{gb:.2f} GB"


def format_traffic_detail(up_bytes: int, down_bytes: int) -> str:
    return f"↑ {_format_bytes(up_bytes)} · ↓ {_format_bytes(down_bytes)}"


def _controller_uses_tls(env: dict = None) -> bool:
    for p in (CUSTOM_CONF if is_custom_config_mode() else CONF, FRAG_CONTROLLER):
        try:
            with open(p) as f:
                txt = f.read()
            if re.search(r"^\s*external-controller-tls\s*:", txt, re.M):
                return True
            if re.search(r"^\s*external-controller\s*:", txt, re.M):
                return False
        except Exception:
            pass
    return True


def _fetch_mihomo_connections(env: dict = None) -> tuple:
    """Query Mihomo controller /connections for (uploadTotal, downloadTotal, connections)."""
    from cg_cluster import _controller
    data = _controller("GET", "/connections", env=env, timeout=1.5)
    if isinstance(data, dict) and ("uploadTotal" in data or "downloadTotal" in data):
        up = max(0, int(data.get("uploadTotal") or 0))
        down = max(0, int(data.get("downloadTotal") or 0))
        conns = data.get("connections")
        return up, down, conns if isinstance(conns, list) else []
    return None, None, []


def fetch_mihomo_connections_totals(env: dict = None) -> tuple:
    """Query Mihomo controller /connections for (uploadTotal, downloadTotal) in bytes."""
    up, down, _ = _fetch_mihomo_connections(env)
    return up, down


def _read_traffic_disk() -> tuple:
    saved = {"base_up": 0, "base_down": 0, "last_up": 0, "last_down": 0, "updated_at": 0}
    by_node = {}
    conn_seen = {}
    try:
        with open(TRAFFIC_JSON) as f:
            d = json.load(f)
            if isinstance(d, dict):
                for k in saved:
                    if k in d:
                        saved[k] = max(0, int(d[k] or 0))
                raw_nodes = d.get("by_node")
                if isinstance(raw_nodes, dict):
                    for name, slot in raw_nodes.items():
                        if isinstance(name, str) and name and not name.startswith(CLUSTER_LISTENER_PREFIX) and isinstance(slot, dict):
                            by_node[name] = {
                                "up": max(0, int(slot.get("up") or 0)),
                                "down": max(0, int(slot.get("down") or 0)),
                            }
                raw_seen = d.get("conn_seen")
                if isinstance(raw_seen, dict):
                    for cid, pair in raw_seen.items():
                        if isinstance(cid, str) and cid and isinstance(pair, list) and len(pair) == 2:
                            conn_seen[cid] = (max(0, int(pair[0] or 0)), max(0, int(pair[1] or 0)))
    except Exception:
        pass
    return saved, by_node, conn_seen


def _format_node_traffic_view(by_node: dict) -> dict:
    node_view = {}
    for name, slot in by_node.items():
        nu, nd = slot["up"], slot["down"]
        nt = nu + nd
        node_view[name] = {
            "up_bytes": nu,
            "down_bytes": nd,
            "total_bytes": nt,
            "display": _format_bytes(nt),
            "detail": format_traffic_detail(nu, nd),
        }
    return node_view


def get_cached_traffic_by_node() -> dict:
    """Read persisted per-node traffic without polling Mihomo (fast path for cluster peer RPCs)."""
    _, by_node, _ = _read_traffic_disk()
    return _format_node_traffic_view(by_node)


def get_traffic_stats(env: dict = None) -> dict:
    """Compute cumulative proxied traffic (total and per-inbound) across Mihomo restarts."""
    if env is None:
        env = read_env()
    # Controller is disabled in no-cert mode; avoid 6s loopback timeout polls on every request.
    if (env.get("MODE") or "").strip() == "no-cert" and not is_custom_config_mode():
        cur_up, cur_down, conns = None, None, []
    else:
        # Poll Mihomo controller outside TRAFFIC_LOCK so network latency never stalls other readers.
        cur_up, cur_down, conns = _fetch_mihomo_connections(env)

    with TRAFFIC_LOCK:
        saved, by_node, disk_seen = _read_traffic_disk()
        if not _CONN_SEEN and disk_seen:
            _CONN_SEEN.update(disk_seen)

        if cur_up is not None and cur_down is not None:
            # If Mihomo restarted, current session counters reset below last recorded session counters
            if cur_up < saved["last_up"] or cur_down < saved["last_down"]:
                saved["base_up"] += saved["last_up"]
                saved["base_down"] += saved["last_down"]
                _CONN_SEEN.clear()

            # Simple per-inbound delta tracking by active connection ID.
            next_seen = {}
            node_dirty = False
            for c in conns:
                if not isinstance(c, dict):
                    continue
                cid = str(c.get("id") or "")
                if not cid:
                    continue
                meta = c.get("metadata") if isinstance(c.get("metadata"), dict) else {}
                name = str(meta.get("inboundName") or "").strip()
                if name.startswith(CLUSTER_LISTENER_PREFIX):
                    continue
                c_up = max(0, int(c.get("upload") or 0))
                c_down = max(0, int(c.get("download") or 0))
                prev_up, prev_down = _CONN_SEEN.get(cid, (0, 0))
                d_up = c_up - prev_up if c_up >= prev_up else c_up
                d_down = c_down - prev_down if c_down >= prev_down else c_down
                next_seen[cid] = (c_up, c_down)
                if name and (d_up > 0 or d_down > 0):
                    slot = by_node.setdefault(name, {"up": 0, "down": 0})
                    slot["up"] += d_up
                    slot["down"] += d_down
                    node_dirty = True
            _CONN_SEEN.clear()
            _CONN_SEEN.update(next_seen)

            if (node_dirty or cur_up != saved["last_up"] or cur_down != saved["last_down"]
                    or int(time.time()) - saved["updated_at"] >= 10):
                saved["last_up"] = cur_up
                saved["last_down"] = cur_down
                saved["updated_at"] = int(time.time())
                disk = dict(saved)
                if by_node:
                    disk["by_node"] = by_node
                if next_seen:
                    disk["conn_seen"] = {cid: [u, d] for cid, (u, d) in next_seen.items()}
                try:
                    atomic_write(TRAFFIC_JSON, json.dumps(disk, indent=2, ensure_ascii=False) + "\n", 0o600)
                except Exception:
                    pass
        total_up = saved["base_up"] + saved["last_up"]
        total_down = saved["base_down"] + saved["last_down"]
        total_bytes = total_up + total_down
        return {
            "up_bytes": total_up,
            "down_bytes": total_down,
            "total_bytes": total_bytes,
            "total_gb": round(total_bytes / (1024 ** 3), 2),
            "display": format_traffic_gb(total_bytes),
            "detail": format_traffic_detail(total_up, total_down),
            "by_node": _format_node_traffic_view(by_node),
        }


def start_traffic_poller(interval: int = 15):
    def _loop():
        while True:
            try:
                get_traffic_stats()
            except Exception:
                pass
            time.sleep(interval)
    t = threading.Thread(target=_loop, name="traffic-poller", daemon=True)
    t.start()


def parse_version_tuple(v: str) -> tuple:
    s = (v or "").strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", s)]
    while len(nums) > 1 and nums[-1] == 0:  # 1.15.0 == 1.15, so "1.15.0" is never offered over 1.15
        nums.pop()
    return tuple(nums) if nums else (0,)


def get_local_mihomo_version() -> str:
    try:
        _, out = run([resolve_mihomo_bin(), "-v"], timeout=5)
        first = (out.splitlines()[0] if out else "").strip()
        m = re.search(r"\b(v?\d+\.\d+(?:\.\d+)*(?:-[0-9A-Za-z._-]+)?)\b", first)
        if m:
            v = m.group(1)
            return v if v.startswith("v") else f"v{v}"
    except Exception:
        pass
    return ""


def mihomo_supports_snell_v6(bin_path: str = "") -> bool:
    """Snell v6 needs Mihomo >= SNELL_V6_MIN_CORE; unreadable version counts as unsupported."""
    if bin_path:
        try:
            _, out = run([bin_path, "-v"], timeout=5)
        except Exception:
            out = ""
        m = re.search(r"\bv?(\d+\.\d+(?:\.\d+)*)\b", (out.splitlines() or [""])[0])
        ver = m.group(1) if m else ""
    else:
        ver = get_local_mihomo_version().lstrip("vV")
    return bool(ver) and parse_version_tuple(ver) >= parse_version_tuple(SNELL_V6_MIN_CORE)


_SNELL_V5_DEFAULT_NAME = re.compile(r"SnellV5(-\d+)?")


def _snell_needs_v6(inb: dict) -> bool:
    lst = inb.get("listener") if isinstance(inb, dict) else None
    if inb.get("kind") != "snell" or not isinstance(lst, dict) or str(lst.get("type")) != "snell":
        return False
    try:
        return int(lst.get("version") or 4) != SNELL_VERSION
    except (TypeError, ValueError):
        return False


def _name_used_in_routing(name: str) -> bool:
    """True if a routing rule may reference this inbound name (e.g. IN-NAME); then keep it."""
    paths = [FRAG_RULES, ROUTING_JSON]
    try:
        paths += [os.path.join(ROUTING_DIR, f) for f in os.listdir(ROUTING_DIR)]
    except OSError:
        pass
    pat = re.compile(r"(?<![A-Za-z0-9._-])" + re.escape(name) + r"(?![A-Za-z0-9._-])")
    for p in paths:
        try:
            with open(p, errors="replace") as f:
                if pat.search(f.read()):
                    return True
        except OSError:
            continue
    return False


def migrate_snell_to_v6() -> int:
    """Upgrade panel-managed Snell (v4/v5) inbounds to Snell v6 and apply it live.

    v6 servers do not accept v5 clients, so the listener and the subscription client
    change together. Skipped (retried later) when: custom server config is active
    (user-owned YAML), the core is older than v1.19.34, or unsaved drafts exist
    (applying now would also push the user's drafts). Returns the number migrated.
    """
    if is_custom_config_mode():
        return 0
    inbs = load_inbounds()
    targets = [i for i in inbs if _snell_needs_v6(i)]
    if not targets:
        return 0
    if not mihomo_supports_snell_v6():
        sys.stderr.write(f"snell v6 migration deferred: Mihomo core older than v{SNELL_V6_MIN_CORE}\n")
        return 0
    st = load_pending_reload()
    if st.get("items") or st.get("sub_token") or st.get("mihomo_secret"):
        sys.stderr.write("snell v6 migration deferred: unsaved drafts pending reload\n")
        return 0
    env = read_env()
    names = {i.get("name") for i in inbs} | {n["name"] for n in read_nodes()}
    for inb in targets:
        lst = dict(inb["listener"])
        lst["version"] = SNELL_VERSION
        lst.pop("obfs-opts", None)       # v6 rejects http/tls simple-obfs
        lst.pop("mode", None)            # default traffic-shaping mode
        psk = str(lst.get("psk") or "")
        if not SNELL_V6_PSK_LEN[0] <= len(psk.encode()) <= SNELL_V6_PSK_LEN[1]:
            lst["psk"] = new_snell_psk()
        old = str(inb.get("name") or "")
        if _SNELL_V5_DEFAULT_NAME.fullmatch(old) and not _name_used_in_routing(old):
            new = old.replace("SnellV5", "SnellV6", 1)
            if new not in names:
                names.discard(old)
                names.add(new)
                inb["name"] = lst["name"] = new
        inb["listener"] = lst
        server = str((inb.get("client") or {}).get("server") or env.get("SERVER_IP", ""))
        inb["client"] = snell_client_from_listener(lst, inb["name"], server)
    backup = _snapshot_files((INBOUNDS, FRAG_EXTRA, CONF))
    try:
        cleaned = _dedup_inbounds(inbs)
        atomic_write(INBOUNDS, _json_text(cleaned), 0o600)
        atomic_write(FRAG_EXTRA, render_extra(cleaned), 0o640)
        atomic_write(CONF, assemble_config(), 0o640)
        rc, out = validate_config()
        if rc != 0:
            raise RuntimeError("mihomo -t: " + out[-400:])
        rc, out = reload_core()   # same binary, changed listeners: a hot reload is enough
        if rc != 0:
            raise RuntimeError("reload: " + out[-400:])
    except Exception as e:
        _restore_files(backup)
        run([SYSTEMCTL, "restart", "mihomo"])
        sys.stderr.write(f"snell v6 migration failed, rolled back: {e}\n")
        return 0
    sync_client_files()
    wait_mihomo_ports()
    sys.stderr.write(f"snell v6 migration: upgraded {len(targets)} inbound(s)\n")
    return len(targets)


def run_snell_migration():
    """Locked wrapper; never raises (called from startup, reload, discard and core update)."""
    try:
        with LOCK:
            return migrate_snell_to_v6()
    except Exception as e:
        sys.stderr.write(f"snell v6 migration error: {e}\n")
        return 0


def get_mihomo_version_num(st: dict = None) -> str:
    """Return local Mihomo version without leading 'v' (e.g. '1.19.33'), or '' if unreadable."""
    try:
        first = (st.get("version", "") if isinstance(st, dict) else "").strip()
        if first:
            m = re.search(r"\b(v?\d+\.\d+(?:\.\d+)*(?:-[0-9A-Za-z._-]+)?)\b", first)
            if m:
                return m.group(1).lstrip("vV")
        v = get_local_mihomo_version()
        return v.lstrip("vV") if v else ""
    except Exception:
        return ""


def detect_cpu_arch() -> str:
    mach = os.uname().machine.lower()
    if mach in ("x86_64", "amd64"):
        return "amd64"
    if mach in ("aarch64", "arm64"):
        return "arm64"
    if mach.startswith("armv7"):
        return "armv7"
    raise RuntimeError(f"不支持的 CPU 架构：{mach}")


def amd64_level() -> int:
    """x86-64 microarchitecture level (1/2/3) from /proc/cpuinfo. Mihomo's plain amd64 build needs v3."""
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            line = next((l for l in f if l.startswith("flags")), "")
    except OSError:
        return 1
    flags = set(line.partition(":")[2].split())
    if not {"cx16", "lahf_lm", "popcnt", "pni", "sse4_1", "sse4_2", "ssse3"} <= flags:
        return 1
    if not {"avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "abm", "movbe", "xsave"} <= flags:
        return 2
    return 3


def mihomo_asset_candidates(arch: str, tag: str, level: int = None) -> list:
    """Release asset names to try for this machine, best first (same order as core.sh)."""
    if arch != "amd64":
        return [f"mihomo-linux-{arch}-{tag}.gz"]
    level = amd64_level() if level is None else level
    builds = {3: ["amd64-v3", "amd64", "amd64-v2", "amd64-v1", "amd64-compatible"],
              2: ["amd64-v2", "amd64-v1", "amd64-compatible"]}.get(level, ["amd64-v1", "amd64-compatible"])
    return [f"mihomo-linux-{b}-{tag}.gz" for b in builds]


def _http_get_text(url: str, timeout: int = 20, headers: dict = None) -> str:
    hdrs = {"User-Agent": f"clashgate/{VERSION}"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"GitHub 接口请求失败（HTTP {e.code}）") from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise RuntimeError(f"无法连接 GitHub，请检查服务器网络（{reason}）") from None


def _normalize_update_channel(raw: str) -> str:
    ch = (raw or "").strip().lower()
    if ch in ("stable", "production", "正式"):
        return "stable"
    if ch in ("test", "beat", "测试"):
        return "test"
    return ""


def resolve_update_channel(env: dict = None, settings: dict = None) -> str:
    """Return stable|test. Default stable; legacy ClashGateBeat installs map to test."""
    if settings is None:
        settings = load_panel_settings()
    ch = _normalize_update_channel(settings.get("update_channel") or "")
    if ch:
        return ch
    if env is None:
        env = read_env()
    env_ch = _normalize_update_channel(env.get("UPDATE_CHANNEL") or os.environ.get("UPDATE_CHANNEL") or "")
    if env_ch:
        return env_ch
    name = (os.environ.get("REPO_NAME") or env.get("REPO_NAME") or "").strip()
    if name.endswith("Beat"):
        return "test"
    # Installed from the test branch without an explicit channel: the CLI already updates from
    # REPO_BRANCH=test, so the panel must report (and check) the same channel.
    if (env.get("REPO_BRANCH") or "").strip() == "test":
        return "test"
    return "stable"


def resolve_update_target(env: dict = None, settings: dict = None) -> dict:
    """Resolve repo/branch for the active update channel."""
    if env is None:
        env = read_env()
    channel = resolve_update_channel(env, settings)
    meta = dict(UPDATE_CHANNEL_MAP[channel])
    # Until the user explicitly picks a channel, keep downloading from the installed Beat repo.
    settings = settings if settings is not None else load_panel_settings()
    explicit = _normalize_update_channel(settings.get("update_channel") or "")
    env_ch = _normalize_update_channel(env.get("UPDATE_CHANNEL") or "")
    name = (os.environ.get("REPO_NAME") or env.get("REPO_NAME") or "").strip()
    if not explicit and not env_ch and name.endswith("Beat"):
        owner = os.environ.get("REPO_OWNER") or env.get("REPO_OWNER") or "ClashGate"
        return {
            "channel": "test",
            "owner": owner,
            "name": name,
            "branch": (env.get("REPO_BRANCH") or "main").strip() or "main",
            "label": "测试",
            "slug": f"{owner}/{name}",
            "legacy_beat": True,
        }
    slug = f"{meta['owner']}/{meta['name']}"
    return {
        "channel": channel,
        "owner": meta["owner"],
        "name": meta["name"],
        "branch": meta["branch"],
        "label": meta["label"],
        "slug": slug,
        "legacy_beat": False,
    }


def apply_update_channel_env(channel: str):
    """Persist channel choice into panel_settings + clashgate.env (retires Beat when set)."""
    ch = _normalize_update_channel(channel)
    if ch not in UPDATE_CHANNEL_MAP:
        raise ValueError("invalid update channel")
    meta = UPDATE_CHANNEL_MAP[ch]
    save_panel_settings({"update_channel": ch})
    write_env_var("UPDATE_CHANNEL", ch)
    write_env_var("REPO_OWNER", meta["owner"])
    write_env_var("REPO_NAME", meta["name"])
    write_env_var("REPO_SLUG", f"{meta['owner']}/{meta['name']}")
    write_env_var("REPO_BRANCH", meta["branch"])
    return resolve_update_target()


def fetch_channel_commit_sha(slug: str, branch: str) -> str:
    url = f"https://api.github.com/repos/{slug}/commits/{branch}"
    txt = _http_get_text(url, timeout=20, headers={"Accept": "application/vnd.github+json"})
    data = json.loads(txt)
    sha = str(data.get("sha") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("未能从 GitHub 解析通道提交")
    return sha


def fetch_channel_tip() -> dict:
    """Fetch CS_VERSION + tip SHA for the active update channel."""
    target = resolve_update_target()
    slug = target["slug"]
    branch = target["branch"]
    url = os.environ.get(
        "CLASHGATE_RAW_COMMON",
        f"https://raw.githubusercontent.com/{slug}/{branch}/scripts/lib/common.sh",
    )
    txt = ""
    if "CLASHGATE_RAW_COMMON" not in os.environ:
        # raw.githubusercontent.com/<branch>/ is CDN-cached ~5 min; read at the tip commit instead.
        try:
            commit = fetch_channel_commit_sha(slug, branch)
            if commit:
                txt = _http_get_text(f"https://raw.githubusercontent.com/{slug}/{commit}/scripts/lib/common.sh", timeout=20)
        except Exception:
            txt = ""
    if not txt:
        txt = _http_get_text(url, timeout=20)
    m = re.search(r"^CS_VERSION=([0-9A-Za-z._-]+)", txt, re.M)
    if not m:
        raise RuntimeError("未能从 GitHub 解析最新版本号")
    version = m.group(1).strip()
    sha = ""
    msha = re.search(r"^CS_SOURCE_SHA=([0-9A-Za-z._-]{4,80})", txt, re.M)
    if msha:
        # Marker + version so every version bump is visible on the test channel.
        sha = f"{msha.group(1).strip()}+{version}"
    if not sha:
        try:
            sha = fetch_channel_commit_sha(slug, branch)
        except Exception:
            sha = ""
    return {
        "version": version,
        "sha": sha,
        "slug": slug,
        "branch": branch,
        "channel": target["channel"],
        "label": target["label"],
    }


def _upgrade_log_tail(n: int = 4) -> str:
    try:
        with open(UPGRADE_LOG, errors="replace") as f:
            lines = [re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", l).strip() for l in f.read().splitlines()]
        return " | ".join(l for l in lines if l)[-300:] if lines else ""
    except Exception:
        return ""


def load_upgrade_status() -> dict:
    try:
        with open(UPGRADE_STATUS_JSON) as f:
            d = json.load(f)
        d = d if isinstance(d, dict) else {}
    except Exception:
        d = {}
    if d.get("state") == "running":
        try:
            with open(UPGRADE_STATUS_JSON + ".stage", encoding="ascii") as f:
                started, stage = f.read(64).split()
            if started == str(d.get("started_at")) and stage in {
                    "core", "geo", "download", "install", "restart", "verify"}:
                d["stage"] = stage
        except (OSError, ValueError):
            pass
    if d.get("state") == "done" and not d.get("tail"):
        d["tail"] = _upgrade_log_tail()
    return d


def start_upgrade_job(cmd_bin: str) -> str:
    """Launch the self-update outside the panel's cgroup. Returns error text or ''."""
    started = int(time.time())
    atomic_write(UPGRADE_STATUS_JSON, json.dumps({"state": "running", "started_at": started, "from": VERSION}) + "\n", 0o600)
    st, lg = shlex.quote(UPGRADE_STATUS_JSON), shlex.quote(UPGRADE_LOG)
    # Status JSON carries only numbers; the log tail is read (ANSI-stripped) in Python.
    # (Embedding raw log text broke the JSON — ANSI escapes / '%' — so the UI never saw "done".)
    script = (
        f"sleep 1; bash {shlex.quote(cmd_bin)} update > {lg} 2>&1; rc=$?; "
        f"printf '{{\"state\":\"done\",\"rc\":%d,\"started_at\":{started},\"finished_at\":%d}}\\n' "
        f"$rc $(date +%s) > {st}.tmp && mv -f {st}.tmp {st}"
    )
    script = f"export CG_UPGRADE_STARTED={started}; " + script
    # Pass the channel's tarball explicitly so older local scripts (whose default
    # REPO_TARBALL wrongly counted as a pin) still download the selected branch.
    try:
        tgt = resolve_update_target()
        pin = (f"REPO_BRANCH={shlex.quote(tgt['branch'])} "
               f"REPO_TARBALL={shlex.quote('https://github.com/' + tgt['slug'] + '/archive/refs/heads/' + tgt['branch'] + '.tar.gz')} ")
        script = script.replace(f"bash {shlex.quote(cmd_bin)} update", f"{pin}bash {shlex.quote(cmd_bin)} update", 1)
    except Exception:
        pass
    unit = f"clashgate-upgrade-{started}"
    try:
        if shutil.which("systemd-run"):
            rc, out = run(["systemd-run", "--unit", unit, "--collect", "--quiet",
                           "-p", "KillMode=process", "/bin/bash", "-c", script], timeout=15)
            if rc == 0:
                return ""
        subprocess.Popen(["setsid", "/bin/bash", "-c", script], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return ""
    except Exception as e:
        atomic_write(UPGRADE_STATUS_JSON, json.dumps({"state": "done", "rc": 127, "started_at": started, "tail": str(e)}) + "\n", 0o600)
        return str(e)


def _latest_tag_from_redirect() -> str:
    """The tag of github.com/MetaCubeX/mihomo/releases/latest (its redirect), when the API is not usable."""
    req = urllib.request.Request("https://github.com/MetaCubeX/mihomo/releases/latest", method="HEAD",
                                 headers={"User-Agent": f"clashgate/{VERSION}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        url = resp.geturl()
    tag = url.rsplit("/tag/", 1)[-1] if "/tag/" in url else ""
    return tag if re.fullmatch(r"v\d+(?:\.\d+)+", tag) else ""


def fetch_latest_mihomo_release() -> dict:
    """Latest stable release. 1.43: the API is tried twice (a TLS reset such as "unexpected eof while
    reading" is often a one-off), then the tag from the releases/latest redirect, with download URLs
    built from the file names (no "assets" list: callers try the names in turn)."""
    err = None
    for attempt in range(2):
        try:
            txt = _http_get_text(MIHOMO_REPO_API, timeout=20, headers={"Accept": "application/vnd.github+json"})
            data = json.loads(txt)
            if isinstance(data, dict) and str(data.get("tag_name") or "").strip():
                return data
            err = RuntimeError("未能从 GitHub 获取 Mihomo 最新版本标签")
        except ValueError:
            err = RuntimeError("解析 GitHub 返回的版本数据失败")
        except RuntimeError as e:
            err = e
        time.sleep(1.5 * (attempt + 1))
    try:
        tag = _latest_tag_from_redirect()
    except Exception:
        tag = ""
    if tag:
        return {"tag_name": tag, "assets": [], "_from_redirect": True}
    raise err or RuntimeError("未能从 GitHub 获取 Mihomo 最新版本标签")


def _blank_update_slot(current: str = "") -> dict:
    return {"checked_at": 0, "current": current, "latest": "", "has_update": False}


_UPDATE_CHECK_LOCK = threading.RLock()


def load_update_check() -> dict:
    data = {
        "core": _blank_update_slot(),
        "panel": _blank_update_slot(VERSION),
        "auto_applied_at": 0,
    }
    with _UPDATE_CHECK_LOCK:
        try:
            with open(UPDATE_CHECK_JSON) as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for key in ("core", "panel"):
                    slot = raw.get(key)
                    if isinstance(slot, dict):
                        data[key].update({
                            "checked_at": int(slot.get("checked_at") or 0),
                            "current": str(slot.get("current") or data[key]["current"]),
                            "latest": str(slot.get("latest") or ""),
                            "has_update": bool(slot.get("has_update")),
                        })
                try:
                    data["auto_applied_at"] = int(raw.get("auto_applied_at") or 0)
                except (TypeError, ValueError):
                    data["auto_applied_at"] = 0
        except Exception:
            pass
    return data


def save_update_check(data: dict):
    with _UPDATE_CHECK_LOCK:
        atomic_write(UPDATE_CHECK_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n", 0o600)


def public_update_check(core_current: str = "") -> dict:
    """Cached check results for the UI. has_update is re-checked against what is
    installed now, so a result recorded before an upgrade (CLI or panel) never
    keeps showing an update that is already applied."""
    data = load_update_check()
    installed = {"core": (core_current or "").lstrip("vV"), "panel": VERSION}
    out = {}
    for key in ("core", "panel"):
        slot = data[key]
        latest = str(slot.get("latest") or "").lstrip("vV")
        current = installed[key] or str(slot.get("current") or "").lstrip("vV")
        # Only a strictly newer release than the installed build counts; a missing side means no badge.
        has = bool(slot.get("has_update") and latest and current
                   and parse_version_tuple(latest) > parse_version_tuple(current))
        out[key] = {
            "checked_at": int(slot.get("checked_at") or 0),
            "current": current,
            "latest": latest,
            "has_update": has,
        }
    return out


def refresh_update_check_for_version():
    """Run at startup: a cached panel check recorded by another build (i.e. before an
    upgrade or downgrade) is re-evaluated against this VERSION and stamped with it, so the
    stored file never keeps claiming an update that is already installed."""
    data = load_update_check()
    slot = data["panel"]
    if str(slot.get("current") or "").lstrip("vV") == VERSION:
        return False
    latest = str(slot.get("latest") or "").lstrip("vV")
    slot["current"] = VERSION
    slot["has_update"] = bool(latest and parse_version_tuple(latest) > parse_version_tuple(VERSION))
    try:
        save_update_check(data)
    except Exception as e:
        sys.stderr.write(f"update check cache refresh failed: {e}\n")
    return True


def _update_due(slot: dict) -> bool:
    try:
        ts = float(slot.get("checked_at") or 0)
    except (TypeError, ValueError):
        ts = 0
    return time.time() - ts >= UPDATE_CHECK_INTERVAL


def record_core_check(current: str, latest: str, has_update: bool):
    with _UPDATE_CHECK_LOCK:
        data = load_update_check()
        data["core"] = {
            "checked_at": int(time.time()),
            "current": (current or "").lstrip("vV"),
            "latest": (latest or "").lstrip("vV"),
            "has_update": bool(has_update),
        }
        save_update_check(data)


def record_panel_check(latest: str, has_update: bool, tip_sha: str = ""):
    with _UPDATE_CHECK_LOCK:
        data = load_update_check()
        data["panel"] = {
            "checked_at": int(time.time()),
            "current": VERSION,
            "latest": (latest or "").lstrip("vV"),
            "has_update": bool(has_update),
            "latest_sha": (tip_sha or ""),
        }
        save_update_check(data)


def check_core_update() -> bool:
    """Compare the local core with the latest stable Mihomo release; record and return has_update."""
    current = get_local_mihomo_version().lstrip("vV")
    latest = str(fetch_latest_mihomo_release().get("tag_name") or "").lstrip("vV")
    has = bool(current and latest and parse_version_tuple(latest) > parse_version_tuple(current))
    record_core_check(current, latest, has)
    return has


def check_panel_update() -> dict:
    """Read the channel tip's CS_VERSION; only a strictly newer version counts (a stale
    raw cache must never offer an older/equal build). Records and returns the tip + has_update."""
    tip = fetch_channel_tip()
    latest = tip["version"].lstrip("vV")
    has = parse_version_tuple(latest) > parse_version_tuple(VERSION)
    record_panel_check(latest, has, tip_sha=tip.get("sha") or "")
    return {**tip, "version": latest, "has_update": has}


def _check_due_updates():
    data = load_update_check()
    if _update_due(data["core"]):
        try:
            check_core_update()
        except Exception as e:
            sys.stderr.write(f"mihomo version check failed: {e}\n")
    if _update_due(data["panel"]):
        try:
            check_panel_update()
        except Exception as e:
            sys.stderr.write(f"clashgate version check failed: {e}\n")


def _apply_auto_update():
    """When enabled, upgrade the panel once a week. `clashgate update` also upgrades Mihomo."""
    if not load_panel_settings().get("auto_update"):
        return
    data = load_update_check()
    try:
        last = float(data.get("auto_applied_at") or 0)
    except (TypeError, ValueError):
        last = 0
    if time.time() - last < UPDATE_CHECK_INTERVAL:
        return
    try:
        core_has = check_core_update()
    except Exception as e:
        sys.stderr.write(f"auto update core check failed: {e}\n")
        core_has = bool(load_update_check()["core"].get("has_update"))
    try:
        panel_has = check_panel_update()["has_update"]
    except Exception as e:
        sys.stderr.write(f"auto update panel check failed: {e}\n")
        panel_has = bool(load_update_check()["panel"].get("has_update"))
    data = load_update_check()
    if not core_has and not panel_has:
        data["auto_applied_at"] = int(time.time())
        save_update_check(data)
        return
    cmd_bin = CLASHGATE_BIN if os.path.isfile(CLASHGATE_BIN) else "/usr/local/bin/clashgate"
    if not os.path.isfile(cmd_bin):
        sys.stderr.write("auto update skipped: clashgate command not installed\n")
        data["auto_applied_at"] = int(time.time())
        save_update_check(data)
        return
    # Mark first: the update restarts this service, so nothing after it would run.
    with LOCK:
        cur = load_upgrade_status()
        if cur.get("state") == "running" and time.time() - float(cur.get("started_at") or 0) < 600:
            return
        data["auto_applied_at"] = int(time.time())
        save_update_check(data)
        err = start_upgrade_job(cmd_bin)
    if err:
        sys.stderr.write(f"auto update failed to start: {err}\n")
        return
    sys.stderr.write("auto update started (detached): panel and mihomo core\n")


def start_weekly_update_check():
    """Check versions weekly. If auto-update is on, apply a panel+core upgrade once a week."""
    def _loop():
        while True:
            try:
                _check_due_updates()
                _apply_auto_update()
            except Exception as e:
                sys.stderr.write(f"weekly update check failed: {e}\n")
            time.sleep(3600)
    threading.Thread(target=_loop, name="update-check", daemon=True).start()


# ---------------------------------------------------------------- Anonymous telemetry (TelemetryDeck v3)
_TELEMETRY_APP_ID = "C98312A9-732E-46C9-802B-45C746BBC324"
_TELEMETRY_ENDPOINT = "https://nom.telemetrydeck.com/v3/com.clsahgate/"
_TELEMETRY_INTERVAL = 86400   # at most one anonymous heartbeat per 24 hours
_TELEMETRY_LOCK = threading.Lock()


def _telemetry_disabled() -> bool:
    """True when telemetry is opted out via env vars, preview mode, or panel settings."""
    if os.environ.get("CLASHGATE_PREVIEW") == "1":
        return True
    for var in ("CLASHGATE_NO_TELEMETRY", "DO_NOT_TRACK"):
        if os.environ.get(var, "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return not load_panel_settings().get("telemetry_enabled", True)


def _telemetry_state_path() -> str:
    return os.path.join(CS_ROOT, "telemetry.json")


def _load_telemetry_state() -> dict:
    """Load local random salt + last_sent timestamp (excluded from backups so installs never share salts)."""
    path = _telemetry_state_path()
    salt = ""
    last_sent = 0
    try:
        with open(path) as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            s = str(raw.get("salt") or "").strip()
            if re.fullmatch(r"[0-9a-f]{32}", s):
                salt = s
            last_sent = max(0, int(raw.get("last_sent") or 0))
    except Exception:
        pass
    if not salt:
        salt = secrets.token_hex(16)
        try:
            atomic_write(path, json.dumps({"salt": salt, "last_sent": last_sent}) + "\n", 0o600)
        except Exception:
            pass
    return {"salt": salt, "last_sent": last_sent}


def _detect_linux_distro() -> str:
    """Return generic lowercase distro ID (e.g. debian, ubuntu, alpine) with no version or hostname."""
    try:
        with open("/etc/os-release", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("ID="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'").lower()
                    if re.fullmatch(r"[a-z0-9._-]{1,24}", val):
                        return val
    except OSError:
        pass
    return "linux"


def _telemetry_client_user(salt: str, now_utc: datetime.datetime = None) -> str:
    """Monthly-rotating SHA-256 anonymous user hash: supports DAU/WAU/MAU without cross-month tracking."""
    dt = now_utc or datetime.datetime.now(datetime.timezone.utc)
    return hashlib.sha256(f"{salt}:{dt.strftime('%Y-%m')}".encode("utf-8")).hexdigest()


def _build_telemetry_signal(salt: str, now_utc: datetime.datetime = None) -> dict:
    """Build minimal non-sensitive TelemetryDeck v3 heartbeat payload (no IP, domain, nodes, or traffic)."""
    dt = now_utc or datetime.datetime.now(datetime.timezone.utc)
    env = read_env()
    lang = str(env.get("CLASHGATE_LANG") or "zh").strip().lower()
    if lang not in ("zh", "en", "ru", "fa"):
        lang = "zh"
    try:
        channel = str(resolve_update_target().get("channel") or "stable")
    except Exception:
        channel = "stable"
    try:
        arch = detect_cpu_arch()
    except Exception:
        arch = "unknown"
    is_test = os.environ.get("CLASHGATE_TELEMETRY_TEST", "").strip().lower() in ("1", "true", "yes")
    return {
        "appID": _TELEMETRY_APP_ID,
        "clientUser": _telemetry_client_user(salt, dt),
        "type": "ClashGate.heartbeat",
        "receivedAt": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "isTestMode": is_test,
        "appVersion": VERSION,
        "TelemetryDeck.AppInfo.version": VERSION,
        "TelemetryDeck.Device.architecture": arch,
        "TelemetryDeck.Device.operatingSystem": _detect_linux_distro(),
        "TelemetryDeck.Device.platform": "linux",
        "ClashGate.channel": channel,
        "ClashGate.lang": lang,
    }


def _send_telemetry_heartbeat(force: bool = False) -> bool:
    """Send at most one silent anonymous heartbeat per 24 h. Failures are ignored silently."""
    if _telemetry_disabled():
        return False
    with _TELEMETRY_LOCK:
        st = _load_telemetry_state()
        now = int(time.time())
        if not force and st["last_sent"] and now - st["last_sent"] < _TELEMETRY_INTERVAL:
            return False
        sig = _build_telemetry_signal(st["salt"])
        body = json.dumps([sig], ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            _TELEMETRY_ENDPOINT,
            data=body,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": f"ClashGate/{VERSION}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if 200 <= getattr(resp, "status", 200) < 300:
                    try:
                        atomic_write(
                            _telemetry_state_path(),
                            json.dumps({"salt": st["salt"], "last_sent": now}) + "\n",
                            0o600,
                        )
                    except Exception:
                        pass
                    return True
        except Exception:
            pass
    return False


def _start_telemetry_reporter(initial_delay: float = 180.0):
    """Background daemon: sends an anonymous daily heartbeat when telemetry is enabled."""
    def _loop():
        time.sleep(initial_delay)
        while True:
            try:
                _send_telemetry_heartbeat()
            except Exception:
                pass
            time.sleep(3600)
    threading.Thread(target=_loop, name="telemetry", daemon=True).start()


_CORE_UPDATE_TASK_LOCK = threading.Lock()
_CORE_UPDATE_TASK = {
    "running": False,
    "ok": None,
    "msg": "",
    "started_at": 0.0,
    "finished_at": 0.0,
}


def update_mihomo_core_direct(swap_lock=None) -> tuple:
    """Check GitHub for latest Mihomo release and upgrade binary + restart service if needed.
    Returns (changed: bool, current_ver: str, latest_tag: str, msg: str)."""
    local_ver = get_local_mihomo_version()
    rel = fetch_latest_mihomo_release()
    latest_tag = str(rel.get("tag_name") or "").strip()
    if local_ver and local_ver.strip().lstrip("vV") == latest_tag.lstrip("vV"):
        record_core_check(local_ver, latest_tag, False)
        return False, local_ver, latest_tag, f"已是最新版本 {latest_tag}，无需更新"
    arch = detect_cpu_arch()
    by_name = {str(a.get("name") or ""): str(a.get("browser_download_url") or "")
               for a in (rel.get("assets") or []) if isinstance(a, dict)}
    if rel.get("_from_redirect"):   # no file list: the release download URLs follow the file names
        by_name = {n: f"https://github.com/MetaCubeX/mihomo/releases/download/{latest_tag}/{n}"
                   for n in mihomo_asset_candidates(arch, latest_tag)}
    candidates = [(n, by_name[n]) for n in mihomo_asset_candidates(arch, latest_tag) if by_name.get(n)]
    if not candidates:
        raise RuntimeError(f"GitHub 版本 {latest_tag} 中没有适合 {arch} 的 Mihomo 内核文件")

    bin_path = resolve_mihomo_bin()
    os.makedirs(os.path.dirname(bin_path) or CS_ROOT, mode=0o775, exist_ok=True)
    tmp_gz = bin_path + ".download.gz"
    tmp_bin = bin_path + ".new"
    old_bin = bin_path + ".old"
    try:
        v_out, last_err, ran = "", None, False
        for asset_name, download_url in candidates:
            # 1.43: a failed download (or a 404 for a name the release does not have) moves on to the
            # next build instead of ending the update; the last error is reported if none works.
            req = urllib.request.Request(download_url, headers={"User-Agent": f"clashgate/{VERSION}"})
            try:
                with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_gz, "wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
            except urllib.error.HTTPError as e:
                last_err = RuntimeError(f"下载内核文件失败（HTTP {e.code}）")
                continue
            except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
                reason = getattr(e, "reason", e)
                last_err = RuntimeError(f"下载内核文件超时或网络中断，请稍后重试（{reason}）")
                continue
            try:
                with gzip.open(tmp_gz, "rb") as gz_f, open(tmp_bin, "wb") as bin_f:
                    shutil.copyfileobj(gz_f, bin_f)
            except Exception as e:
                last_err = RuntimeError(f"解压内核文件失败：{e}")
                continue
            os.chmod(tmp_bin, 0o755)
            rc, v_out = run([tmp_bin, "-v"], timeout=10)
            ran = True
            if rc == 0:
                break
            # e.g. "can only be run on AMD64 processors with v3 microarchitecture support": try the next build
            sys.stderr.write(f"core update: {asset_name} does not run here: {v_out[:200]}\n")
        else:
            if ran:
                raise RuntimeError(f"下载的 Mihomo 内核无法运行：{v_out}")
            raise last_err or RuntimeError(f"GitHub 版本 {latest_tag} 中没有适合 {arch} 的 Mihomo 内核文件")
        # Validate and swap under LOCK if the background worker deferred locking until after download.
        def _apply_swap():
            rc, out = validate_config(bin_path=tmp_bin)
            if rc != 0:
                raise RuntimeError("配置校验失败（mihomo -t），已保留原内核：" + out[-300:])
            if os.path.isfile(bin_path):
                shutil.copy2(bin_path, old_bin)
            os.replace(tmp_bin, bin_path)
            if bin_path != "/usr/local/bin/mihomo" and not ROOT:
                try:
                    if os.path.islink("/usr/local/bin/mihomo") or not os.path.exists("/usr/local/bin/mihomo"):
                        if os.path.lexists("/usr/local/bin/mihomo"):
                            os.remove("/usr/local/bin/mihomo")
                        os.symlink(bin_path, "/usr/local/bin/mihomo")
                except OSError:
                    pass
            rc, out = run([SYSTEMCTL, "restart", "mihomo"])
            if rc != 0:
                if os.path.isfile(old_bin):
                    os.replace(old_bin, bin_path)
                    run([SYSTEMCTL, "restart", "mihomo"])
                raise RuntimeError("重启 Mihomo 失败，已恢复原内核：" + out[-300:])
            if os.path.exists(old_bin):
                os.remove(old_bin)
            wait_mihomo_ports()
            try:
                migrate_snell_to_v6()   # caller holds LOCK; picks up Snell inbounds deferred for an old core
            except Exception as e:
                sys.stderr.write(f"snell v6 migration error: {e}\n")

        if swap_lock is not None:
            with swap_lock:
                _apply_swap()
        else:
            _apply_swap()
    finally:
        for p in (tmp_gz, tmp_bin):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    changed = True
    if local_ver:
        msg = f"Mihomo 内核已从 {local_ver} 更新至 {latest_tag} 并重启生效。"
    else:
        msg = f"Mihomo 内核已更新至 {latest_tag} 并重启生效。"
    record_core_check(latest_tag, latest_tag, False)
    return changed, local_ver, latest_tag, msg


def run_sync_core_update() -> str:
    """Serialize synchronous core update (e.g. MCP) with async UI core updates without holding LOCK across downloads."""
    with _CORE_UPDATE_TASK_LOCK:
        if _CORE_UPDATE_TASK["running"]:
            raise RuntimeError("Mihomo 内核更新正在进行中，请稍候")
        _CORE_UPDATE_TASK["running"] = True
        _CORE_UPDATE_TASK["ok"] = None
        _CORE_UPDATE_TASK["msg"] = "正在检查并更新 Mihomo 内核，请稍候…"
        _CORE_UPDATE_TASK["started_at"] = time.time()
        _CORE_UPDATE_TASK["finished_at"] = 0.0
    ok = False
    msg = ""
    try:
        _, _, _, msg = update_mihomo_core_direct(swap_lock=LOCK)
        ok = True
        return msg
    except Exception as e:
        msg = f"更新内核失败：{e}"
        raise
    finally:
        with _CORE_UPDATE_TASK_LOCK:
            _CORE_UPDATE_TASK["running"] = False
            _CORE_UPDATE_TASK["ok"] = ok
            _CORE_UPDATE_TASK["msg"] = msg
            _CORE_UPDATE_TASK["finished_at"] = time.time()


def start_background_core_update() -> dict:
    """Start or attach to an asynchronous Mihomo core update task so HTTP responses don't time out or get severed by restart."""
    with _CORE_UPDATE_TASK_LOCK:
        if _CORE_UPDATE_TASK["running"]:
            return dict(_CORE_UPDATE_TASK)
        _CORE_UPDATE_TASK["running"] = True
        _CORE_UPDATE_TASK["ok"] = None
        _CORE_UPDATE_TASK["msg"] = "正在后台检查并更新 Mihomo 内核，请稍候…"
        _CORE_UPDATE_TASK["started_at"] = time.time()
        _CORE_UPDATE_TASK["finished_at"] = 0.0

    def _worker():
        ok = False
        msg = ""
        try:
            _, _, _, msg = update_mihomo_core_direct(swap_lock=LOCK)
            ok = True
        except Exception as e:
            msg = f"更新内核失败：{e}"
            ok = False
        finally:
            with _CORE_UPDATE_TASK_LOCK:
                _CORE_UPDATE_TASK["running"] = False
                _CORE_UPDATE_TASK["ok"] = ok
                _CORE_UPDATE_TASK["msg"] = msg
                _CORE_UPDATE_TASK["finished_at"] = time.time()

    t = threading.Thread(target=_worker, name="core-updater", daemon=True)
    t.start()
    with _CORE_UPDATE_TASK_LOCK:
        return dict(_CORE_UPDATE_TASK)

