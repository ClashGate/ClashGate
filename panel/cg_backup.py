"""Export and restore ClashGate configuration archives (.tar.gz)."""
import datetime
import gzip
import io
import json
import os
import re
import sys
import tarfile
import zlib

BACKUP_MAX_GZ_BYTES = 10 * 1024 * 1024
BACKUP_MAX_RAW_BYTES = 30 * 1024 * 1024
BACKUP_MAX_MEMBERS = 200

BACKUP_FIXED_FILES = (
    "clashgate.env",
    "panel.json",
    "panel_settings.json",
    "masque.json",
    "nodes.tsv",
    "inbounds.json",
    "proxies.json",
    "providers.json",
    "routing.json",
    "client_routing.json",
    "config.yaml",
    "custom_config.yaml",
    "custom_config.yaml.saved",
    "default_env.tplbak",
    "nodes.tsv.tplbak",
    "inbounds.json.tplbak",
    "proxies.json.tplbak",
    "providers.json.tplbak",
    "controller.yaml",
    "listeners.reality.yaml",
    "listeners.extra.yaml",
    "proxies.extra.yaml",
    "providers.extra.yaml",
    "routing.rule-providers.yaml",
    "routing.proxy-groups.yaml",
    "routing.rules.yaml",
)

# Legacy archives created before certificates were excluded from backups may still
# contain these paths; skip them on restore so existing server certs stay untouched.
_BACKUP_SKIP_LEGACY_FILES = frozenset((
    "certs/fullchain.pem",
    "certs/privkey.pem",
))

# 1.65: the cluster belongs to the machine, not to its configuration. This panel's cluster identity, links and
# link keys (cluster.json and the two fragments made from it) are never exported, and archives from before
# 1.65 that still have them are restored without them: restoring server A's backup on server B must not give
# B A's identity and links while A still runs. _for_this_machine keeps the rest of the cluster side.
_BACKUP_MACHINE_FILES = frozenset((
    "cluster.json",
    "listeners.cluster.yaml",
    "proxies.cluster.yaml",
))

_BACKUP_ROUTING_RE = re.compile(r"^routing/[A-Za-z0-9._-]{1,120}\.ya?ml$")
_BACKUP_CORE_REQUIRED = ("clashgate.env", "nodes.tsv", "custom_config.yaml")
# Mode / state files that must be cleared when absent from a restored archive so old state cannot mix with new.
_BACKUP_CLEAR_IF_ABSENT = frozenset((
    "custom_config.yaml",
    "custom_config.yaml.saved",
    "default_env.tplbak",
    "nodes.tsv.tplbak",
    "inbounds.json.tplbak",
    "proxies.json.tplbak",
    "providers.json.tplbak",
    "inbounds.json",
    "proxies.json",
    "providers.json",
    "routing.json",
    "client_routing.json",
    "masque.json",
    "controller.yaml",
    "listeners.reality.yaml",
    "listeners.extra.yaml",
    "proxies.extra.yaml",
    "providers.extra.yaml",
    "routing.rule-providers.yaml",
    "routing.proxy-groups.yaml",
    "routing.rules.yaml",
))


class _BoundedDecompStream:
    """Wrap a decompressed stream with a hard byte ceiling to block gzip-bomb DoS."""
    def __init__(self, stream, limit: int):
        self._stream = stream
        self._limit = limit
        self._seen = 0

    def read(self, size: int = -1) -> bytes:
        rem = self._limit - self._seen
        if rem < 0:
            raise ValueError("备份解压后超过 30MB 限制")
        want = rem + 1 if size is None or size < 0 else min(size, rem + 1)
        chunk = self._stream.read(want)
        self._seen += len(chunk)
        if self._seen > self._limit:
            raise ValueError("备份解压后超过 30MB 限制")
        return chunk


class _RestoreFailed(Exception):
    def __init__(self, msg: str, need_reload: bool = False):
        super().__init__(msg)
        self.need_reload = need_reload


def bind():
    """Copy panel constants and helpers when panel.py imports this module."""
    mod = sys.modules.get("panel") or sys.modules.get("__main__")
    if mod is None:
        return
    g = globals()
    for key, val in mod.__dict__.items():
        if key.startswith("__") or key in g:
            continue
        g[key] = val


bind()


def _is_allowed_relpath(rel: str) -> bool:
    if not rel or rel.startswith("/") or "\\" in rel:
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return rel in BACKUP_FIXED_FILES or bool(_BACKUP_ROUTING_RE.fullmatch(rel))


def _mode_for_relpath(rel: str) -> int:
    if rel.endswith((".json", ".env", ".tplbak")) or rel == "clashgate.env":
        return 0o600
    return 0o640


def _chown_mihomo(path: str, mode: int):
    if mode != 0o640 or not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    try:
        import grp
        gid = grp.getgrnam("mihomo").gr_gid
        os.chown(path, 0, gid)
    except (ImportError, KeyError, OSError):
        pass


def _write_bytes_atomic(path: str, data: bytes, mode: int):
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.baktmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        _chown_mihomo(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _list_existing_backup_files() -> list:
    rels = []
    for rel in BACKUP_FIXED_FILES:
        full = os.path.join(CS_ROOT, *rel.split("/"))
        if os.path.isfile(full):
            rels.append((rel, full))
    routing_dir = os.path.join(CS_ROOT, "routing")
    if os.path.isdir(routing_dir):
        for name in sorted(os.listdir(routing_dir)):
            rel = f"routing/{name}"
            full = os.path.join(routing_dir, name)
            if _is_allowed_relpath(rel) and os.path.isfile(full):
                rels.append((rel, full))
    return rels


def _export_bytes(rel: str, data: bytes) -> bytes:
    """1.65: no cluster entries in an archive (see _BACKUP_MACHINE_FILES): the cluster inbound and member
    outbounds (with their keys) are stripped from the configs, the imported member nodes from the client
    routing. Left as it is when a file cannot be parsed."""
    try:
        if rel in ("config.yaml", "custom_config.yaml", "custom_config.yaml.saved"):
            return strip_cluster_entries(data.decode("utf-8"), cluster_proxy_names()).encode("utf-8")
        if rel == "client_routing.json":
            d = json.loads(data.decode("utf-8"))
            if isinstance(d, dict) and d.get("cluster_nodes"):
                d["cluster_nodes"] = []
                return (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except Exception:
        pass
    return data


def _for_this_machine(extracted: dict) -> dict:
    """1.65: what is restored keeps this machine's cluster side: its node name (the other members know this
    panel by it), the cluster member nodes added to its client subscription, and in a custom config the
    cluster entries from this machine's cluster.json (an archive's own ones are dropped, also from groups).
    Routing files lose references to members this machine does not have."""
    out = dict(extracted)

    def text(rel):
        return out[rel].decode("utf-8")
    if "panel_settings.json" in out:
        try:
            d = json.loads(text("panel_settings.json"))
        except ValueError:
            d = None
        if isinstance(d, dict):
            name = load_panel_settings().get("node_name") or ""
            if name:
                d["node_name"] = name
            else:
                d.pop("node_name", None)
            out["panel_settings.json"] = (json.dumps(d, indent=2) + "\n").encode("utf-8")
    mine = load_client_routing().get("cluster_nodes") or []
    if "client_routing.json" in out or mine:
        d = {}
        if "client_routing.json" in out:
            try:
                d = json.loads(text("client_routing.json"))
            except ValueError:
                d = {}
            if not isinstance(d, dict):
                d = {}
        d["cluster_nodes"] = mine
        out["client_routing.json"] = (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if out.get("custom_config.yaml", b"").strip():
        out["custom_config.yaml"] = custom_conf_with_cluster(text("custom_config.yaml")).encode("utf-8")
    if out.get("custom_config.yaml.saved", b"").strip():
        out["custom_config.yaml.saved"] = strip_cluster_entries(
            text("custom_config.yaml.saved"), cluster_proxy_names()).encode("utf-8")
    valid = cluster_proxy_names()
    for rel in list(out):
        if rel.startswith("routing/") and not rel.endswith(".rules.yaml"):
            try:
                fixed, changed = _sanitize_routing_yaml_for_target(text(rel), valid)
            except Exception:   # not a group file: left as it is, the config check decides
                continue
            if changed:
                out[rel] = fixed.encode("utf-8")
    return out


def export_backup_tar() -> tuple:
    """Return (tar_gz_bytes, filename) containing allowlisted config and state files."""
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"clashgate-backup-{ts}.tar.gz"
    buf = io.BytesIO()
    with LOCK:
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for rel, full in _list_existing_backup_files():
                with open(full, "rb") as f:
                    data = _export_bytes(rel, f.read())
                info = tarfile.TarInfo(name=rel)
                info.size = len(data)
                info.mode = _mode_for_relpath(rel)
                info.mtime = int(os.path.getmtime(full))
                tf.addfile(info, io.BytesIO(data))
    return buf.getvalue(), filename


def _extract_allowed_members(raw_bytes: bytes) -> dict:
    if not raw_bytes:
        raise ValueError("备份文件为空")
    if len(raw_bytes) > BACKUP_MAX_GZ_BYTES:
        raise ValueError("备份文件过大（超过 10MB 限制）")
    extracted = {}
    total_raw = 0
    member_count = 0
    # Cap total decompressed tar stream (raw payload + tar headers/padding) to prevent gzip-bomb OOM.
    stream_limit = BACKUP_MAX_RAW_BYTES + BACKUP_MAX_MEMBERS * 4096 + 65536
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb") as gzf:
            bounded = _BoundedDecompStream(gzf, stream_limit)
            with tarfile.open(fileobj=bounded, mode="r|") as tf:
                while True:
                    m = tf.next()
                    if m is None:
                        break
                    member_count += 1
                    if member_count > BACKUP_MAX_MEMBERS:
                        raise ValueError("备份文件条目过多")
                    if m.isdir():
                        continue
                    if not m.isfile():
                        raise ValueError(f"备份包含不安全的文件类型：{m.name}")
                    rel = m.name
                    if rel.startswith("./"):
                        rel = rel[2:]
                    is_legacy_skip = rel in _BACKUP_SKIP_LEGACY_FILES or rel in _BACKUP_MACHINE_FILES
                    if not is_legacy_skip and not _is_allowed_relpath(rel):
                        raise ValueError(f"备份包含不允许的路径：{m.name}")
                    if m.size < 0 or total_raw + m.size > BACKUP_MAX_RAW_BYTES:
                        raise ValueError("备份解压后超过 30MB 限制")
                    fobj = tf.extractfile(m)
                    if fobj is None:
                        raise ValueError(f"无法读取备份条目：{m.name}")
                    data = fobj.read(BACKUP_MAX_RAW_BYTES - total_raw + 1)
                    total_raw += len(data)
                    if total_raw > BACKUP_MAX_RAW_BYTES:
                        raise ValueError("备份解压后超过 30MB 限制")
                    if is_legacy_skip:
                        continue
                    extracted[rel] = data
    except (tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError, OSError) as e:
        raise ValueError(f"备份文件格式无效：{e}") from None
    if not any(k in extracted for k in _BACKUP_CORE_REQUIRED):
        raise ValueError("备份缺少核心配置文件（clashgate.env / nodes.tsv / custom_config.yaml）")
    return extracted


def _snapshot_backup_bytes(rels: set) -> dict:
    snap = {}
    for rel in rels:
        full = os.path.join(CS_ROOT, *rel.split("/"))
        try:
            with open(full, "rb") as f:
                snap[rel] = f.read()
        except FileNotFoundError:
            snap[rel] = None
    return snap


def _restore_backup_bytes(snap: dict):
    for rel, data in snap.items():
        full = os.path.join(CS_ROOT, *rel.split("/"))
        if data is None:
            try:
                os.unlink(full)
            except FileNotFoundError:
                pass
        else:
            _write_bytes_atomic(full, data, _mode_for_relpath(rel))


def restore_backup_tar(raw_bytes: bytes) -> dict:
    """Validate and atomically restore a .tar.gz backup, rolling back if validation or reload fails."""
    extracted = _extract_allowed_members(raw_bytes)
    restored_n = len(extracted)
    with LOCK:
        try:
            extracted = _for_this_machine(extracted)
        except Exception as e:   # nothing is written yet
            raise ValueError(f"恢复备份失败，已回滚：{e}") from None
        existing_rels = {rel for rel, _ in _list_existing_backup_files()}
        target_rels = existing_rels | set(extracted.keys())
        snap = _snapshot_backup_bytes(target_rels)
        try:
            old_specs = collect_ufw_specs(read_nodes(), load_inbounds()) | cluster_ufw_specs()
        except Exception:
            old_specs = set()
        has_routing_backup = any(r.startswith("routing/") for r in extracted) or "routing.json" in extracted
        try:
            # Remove stale state/mode files absent from the backup so custom/cluster/routing state cannot leak.
            for rel in sorted(existing_rels):
                if rel in extracted:
                    continue
                drop_routing = has_routing_backup and rel.startswith("routing/")
                drop_nodes = rel == "nodes.tsv" and "custom_config.yaml" in extracted
                if rel in _BACKUP_CLEAR_IF_ABSENT or drop_routing or drop_nodes:
                    full = os.path.join(CS_ROOT, *rel.split("/"))
                    try:
                        os.unlink(full)
                    except FileNotFoundError:
                        pass
            for rel, data in extracted.items():
                full = os.path.join(CS_ROOT, *rel.split("/"))
                _write_bytes_atomic(full, data, _mode_for_relpath(rel))
            if not is_custom_config_mode():
                get_routing().ensure_seeded()
                get_routing().regenerate_frags()
            atomic_write(CONF, assemble_config(), 0o640)
            rc, err = validate_config(CONF)
            if rc != 0:
                raise _RestoreFailed(f"恢复后的配置未通过校验：{err}")
            clear_pending_reload()
            sync_client_files()
            rc, err = reload_core(restart=True)
            if rc != 0:
                raise _RestoreFailed(f"配置已回滚，重启核心失败：{err}", need_reload=True)
            try:
                new_specs = collect_ufw_specs(read_nodes(), load_inbounds()) | cluster_ufw_specs()
                sync_ufw(old_specs, new_specs)
            except Exception as e:
                sys.stderr.write(f"backup restore ufw warning: {e}\n")
            _panel = sys.modules.get("panel") or sys.modules.get("__main__")
            if _panel is not None:
                _panel._PENDING_UFW_BASELINE = None
            _RECENT_ADD_REQS.clear()
            _reset_status_cache()
            _reset_cluster_cache()
        except Exception as e:
            _restore_backup_bytes(snap)
            _reset_cluster_cache()
            _reset_status_cache()
            if isinstance(e, _RestoreFailed) and e.need_reload:
                try:
                    sync_client_files()
                    reload_core(restart=True)
                except Exception:
                    pass
            if isinstance(e, _RestoreFailed):
                raise ValueError(str(e)) from None
            raise ValueError(f"恢复备份失败，已回滚：{e}") from None
    return {"restored": restored_n, "panel_json_restored": "panel.json" in extracted}
