"""Export and restore ClashGate configuration archives (.tar.gz)."""
import datetime
import io
import os
import re
import sys
import tarfile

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
    "cluster.json",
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
    "listeners.cluster.yaml",
    "proxies.extra.yaml",
    "proxies.cluster.yaml",
    "providers.extra.yaml",
    "routing.rule-providers.yaml",
    "routing.proxy-groups.yaml",
    "routing.rules.yaml",
    "certs/fullchain.pem",
    "certs/privkey.pem",
)

_BACKUP_ROUTING_RE = re.compile(r"^routing/[A-Za-z0-9._-]{1,120}\.ya?ml$")
_BACKUP_CORE_REQUIRED = ("clashgate.env", "nodes.tsv", "custom_config.yaml")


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


def export_backup_tar() -> tuple:
    """Return (tar_gz_bytes, filename) containing allowlisted config and state files."""
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"clashgate-backup-{ts}.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, full in _list_existing_backup_files():
            with open(full, "rb") as f:
                data = f.read()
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
    try:
        with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
            members = tf.getmembers()
            if len(members) > BACKUP_MAX_MEMBERS:
                raise ValueError("备份文件条目过多")
            for m in members:
                if m.isdir():
                    continue
                if not m.isfile():
                    raise ValueError(f"备份包含不安全的文件类型：{m.name}")
                rel = m.name
                if rel.startswith("./"):
                    rel = rel[2:]
                if not _is_allowed_relpath(rel):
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
                extracted[rel] = data
    except tarfile.TarError as e:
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
    existing_rels = {rel for rel, _ in _list_existing_backup_files()}
    target_rels = existing_rels | set(extracted.keys())
    with LOCK:
        snap = _snapshot_backup_bytes(target_rels)
        # Clear stale routing YAMLs not present in the backup when the backup carries routing files.
        has_routing_backup = any(r.startswith("routing/") for r in extracted)
        try:
            if has_routing_backup:
                for rel in sorted(existing_rels):
                    if rel.startswith("routing/") and rel not in extracted:
                        full = os.path.join(CS_ROOT, *rel.split("/"))
                        try:
                            os.unlink(full)
                        except FileNotFoundError:
                            pass
            for rel, data in extracted.items():
                full = os.path.join(CS_ROOT, *rel.split("/"))
                _write_bytes_atomic(full, data, _mode_for_relpath(rel))
            atomic_write(CONF, assemble_config(), 0o640)
            rc, err = validate_config(CONF)
            if rc != 0:
                _restore_backup_bytes(snap)
                try:
                    atomic_write(CONF, assemble_config(), 0o640)
                except Exception:
                    pass
                raise ValueError(f"恢复后的配置未通过校验：{err}")
            clear_pending_reload()
            sync_client_files()
            rc, err = reload_core(restart=True)
            if rc != 0:
                _restore_backup_bytes(snap)
                try:
                    atomic_write(CONF, assemble_config(), 0o640)
                    sync_client_files()
                    reload_core(restart=True)
                except Exception:
                    pass
                raise ValueError(f"配置已回滚，重启核心失败：{err}")
        except ValueError:
            raise
        except Exception as e:
            _restore_backup_bytes(snap)
            try:
                atomic_write(CONF, assemble_config(), 0o640)
            except Exception:
                pass
            raise ValueError(f"恢复备份失败，已回滚：{e}") from None
    return {"restored": len(extracted), "panel_json_restored": "panel.json" in extracted}
