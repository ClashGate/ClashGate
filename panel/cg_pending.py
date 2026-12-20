"""Pending reload log, draft baseline tracking, and live reconciliation."""
import hashlib
import json
import os
import shutil
import sys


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


# ---------------------------------------------------------------- Pending Reload Log
def load_pending_reload() -> dict:
    default = {"items": [], "sub_token": "", "mihomo_secret": ""}
    try:
        with open(PENDING_RELOAD_JSON) as f:
            d = json.load(f)
            if isinstance(d, dict):
                items = d.get("items") if isinstance(d.get("items"), list) else []
                return {
                    "items": [it for it in items if isinstance(it, dict)],
                    "sub_token": str(d.get("sub_token") or ""),
                    "mihomo_secret": str(d.get("mihomo_secret") or ""),
                }
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return default


def save_pending_reload(state: dict):
    cleaned = {
        "items": [it for it in (state.get("items") or []) if isinstance(it, dict)],
        "sub_token": str(state.get("sub_token") or ""),
        "mihomo_secret": str(state.get("mihomo_secret") or ""),
    }
    atomic_write(PENDING_RELOAD_JSON, json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n", 0o600)


_TRACKED_DRAFT_FILES = (
    NODES_TSV, INBOUNDS, PROXIES_JSON, PROVIDERS_JSON,
    FRAG_REALITY, FRAG_EXTRA, FRAG_PROXIES, FRAG_PROVIDERS,
    FRAG_CONTROLLER, CUSTOM_CONF,
    ROUTING_JSON, FRAG_RULE_PROVIDERS, FRAG_PROXY_GROUPS, FRAG_RULES,
)


def _all_tracked_draft_files() -> tuple:
    """Fixed tracked files plus any per-group routing YAML currently on disk."""
    extra = []
    try:
        for name in os.listdir(ROUTING_DIR):
            if name.endswith((".yaml", ".yml")):
                extra.append(os.path.join(ROUTING_DIR, name))
    except FileNotFoundError:
        pass
    return _TRACKED_DRAFT_FILES + tuple(extra)


def _is_tracked_draft_path(p: str) -> bool:
    if p in _TRACKED_DRAFT_FILES:
        return True
    try:
        return os.path.commonpath([p, ROUTING_DIR]) == ROUTING_DIR and p.endswith((".yaml", ".yml"))
    except ValueError:
        return False


def _conf_digest() -> str:
    try:
        with open(CONF, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def _ensure_pending_baseline():
    """Capture a snapshot of live draft files right before the first pending mutation."""
    st = load_pending_reload()
    has_pending = bool(st.get("items") or st.get("sub_token") or st.get("mihomo_secret"))
    if has_pending and os.path.isfile(PENDING_BASELINE_JSON):
        return
    files = {}
    for p in _all_tracked_draft_files():
        try:
            with open(p) as f:
                files[p] = f.read()
        except FileNotFoundError:
            files[p] = None
    snap = {"conf_sha256": _conf_digest(), "files": files}
    atomic_write(PENDING_BASELINE_JSON, json.dumps(snap, ensure_ascii=False) + "\n", 0o600)


def clear_pending_reload():
    for p in (PENDING_RELOAD_JSON, PENDING_BASELINE_JSON):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def _reconstruct_draft_from_live_conf():
    """Fallback reconstruction of draft files directly from live CONF + ENV_FILE + client/proxies.yaml."""
    env = read_env()
    atomic_write(FRAG_CONTROLLER, render_controller_fragment(env), 0o640)
    if not os.path.isfile(CONF):
        return
    with open(CONF) as f:
        conf_raw = f.read()
    live_clients_by_name = {}
    try:
        with open(CLIENT_DIR + "/proxies.yaml") as f:
            for cp in parse_mihomo_proxies(f.read()):
                if isinstance(cp, dict) and cp.get("name"):
                    live_clients_by_name[str(cp["name"])] = cp
    except Exception:
        pass
    new_inbounds, new_proxies, new_providers = parse_custom_config_state(conf_raw, env)
    for inb in new_inbounds:
        nm = inb.get("name")
        if nm in live_clients_by_name:
            inb["client"] = live_clients_by_name[nm]
    if is_custom_config_mode():
        atomic_write(CUSTOM_CONF, conf_raw, 0o640)
        atomic_write(NODES_TSV, "", 0o640)
        atomic_write(INBOUNDS, json.dumps(new_inbounds, indent=2, ensure_ascii=False), 0o600)
        atomic_write(PROXIES_JSON, json.dumps(new_proxies, indent=2, ensure_ascii=False), 0o600)
        atomic_write(PROVIDERS_JSON, json.dumps(new_providers, indent=2, ensure_ascii=False), 0o600)
        return
    # Install-time Reality nodes, as render_reality writes them (name, type: vless, then udp before
    # port). Panel inbounds are multi-line too since 1.41 but dump_yaml_map puts port right after type.
    reality_yaml_names = set(re.findall(r"^  - name:\s*(\S+)\s*\n    type: vless\n    udp: true\n    port:", conf_raw, re.M))
    restored_nodes = []
    restored_inbs = []
    for inb in new_inbounds:
        nm = inb.get("name", "")
        lst = inb.get("listener") or {}
        cli = inb.get("client") or {}
        rcfg = lst.get("reality-config") if isinstance(lst.get("reality-config"), dict) else None
        if nm in reality_yaml_names and rcfg:
            ropts = cli.get("reality-opts") if isinstance(cli.get("reality-opts"), dict) else {}
            sids = rcfg.get("short-id")
            sid = str(sids[0] if isinstance(sids, list) and sids else (sids or ropts.get("short-id") or ""))
            snames = rcfg.get("server-names")
            sni = str(snames[0] if isinstance(snames, list) and snames else cli.get("servername") or "")
            priv = str(rcfg.get("private-key") or "")
            pub = str(ropts.get("public-key") or x25519_pub_from_priv(priv))
            dec = str(lst.get("decryption") or "")
            enc = str(cli.get("encryption") or derive_vless_encryption(dec))
            restored_nodes.append({
                "name": nm,
                "port": int(inb["port"]),
                "uuid": str(cli.get("uuid") or ""),
                "priv": priv,
                "pub": pub,
                "sid": sid,
                "sni": sni,
                "dec": dec,
                "enc": enc,
            })
        else:
            restored_inbs.append(inb)
    cleaned_inbs = _dedup_inbounds(restored_inbs)
    atomic_write(NODES_TSV, render_nodes_tsv(restored_nodes), 0o640)
    atomic_write(FRAG_REALITY, render_reality(restored_nodes), 0o640)
    atomic_write(INBOUNDS, json.dumps(cleaned_inbs, indent=2, ensure_ascii=False), 0o600)
    atomic_write(FRAG_EXTRA, render_extra(cleaned_inbs), 0o640)
    atomic_write(PROXIES_JSON, json.dumps(new_proxies, indent=2, ensure_ascii=False), 0o600)
    atomic_write(FRAG_PROXIES, dump_yaml_proxies(new_proxies), 0o640)
    atomic_write(PROVIDERS_JSON, json.dumps(new_providers, indent=2, ensure_ascii=False), 0o600)
    atomic_write(FRAG_PROVIDERS, dump_yaml_providers(new_providers), 0o640)


    try:
        get_routing().ensure_seeded(force=False)
        get_routing().regenerate_frags()
    except Exception as e:
        sys.stderr.write(f"routing reconstruct warning: {e}\n")


def discard_pending_reload():
    """Roll back all draft files to match current live CONF without reloading Mihomo or touching CONF."""
    restored = False
    if os.path.isfile(PENDING_BASELINE_JSON):
        try:
            with open(PENDING_BASELINE_JSON) as f:
                snap = json.load(f)
            if isinstance(snap, dict) and isinstance(snap.get("files"), dict):
                cur_digest = _conf_digest()
                if not cur_digest or snap.get("conf_sha256") == cur_digest:
                    for p, data in snap["files"].items():
                        if not _is_tracked_draft_path(p):
                            continue
                        if data is None:
                            if os.path.exists(p):
                                os.remove(p)
                        else:
                            atomic_write(p, data, 0o600 if p.endswith(".json") else 0o640)
                    restored = True
        except Exception:
            restored = False
    if not restored:
        _reconstruct_draft_from_live_conf()
    else:
        # Ensure controller fragment also matches live env
        env = read_env()
        if os.path.exists(FRAG_CONTROLLER) or env.get("MODE") == "auto-cert":
            atomic_write(FRAG_CONTROLLER, render_controller_fragment(env), 0o640)
        # Drop routing group YAML files created after the baseline snapshot
        try:
            with open(PENDING_BASELINE_JSON) as f:
                snap2 = json.load(f)
            kept = set()
            if isinstance(snap2, dict) and isinstance(snap2.get("files"), dict):
                for p, data in snap2["files"].items():
                    if data is not None and _is_tracked_draft_path(p):
                        kept.add(p)
            if os.path.isdir(ROUTING_DIR):
                for name in os.listdir(ROUTING_DIR):
                    if not name.endswith((".yaml", ".yml")):
                        continue
                    fp = os.path.join(ROUTING_DIR, name)
                    if fp not in kept and os.path.isfile(fp):
                        os.remove(fp)
        except Exception:
            pass
    (sys.modules.get("panel") or sys.modules["__main__"])._PENDING_UFW_BASELINE = None
    _RECENT_ADD_REQS.clear()
    clear_pending_reload()


def _yaml_lines(text: str) -> list:
    """Non-blank, right-stripped lines: core.sh's awk and assemble_config() differ only in blank lines."""
    return [l.rstrip() for l in (text or "").splitlines() if l.strip()]


def reconcile_pending_with_live() -> bool:
    """Drop draft entries that are already running. Before 1.35, `clashgate update` (panel Upgrade,
    auto-update) re-assembled config.yaml from the draft files and restarted the core, so the drafts
    went live while the panel still listed them as pending and kept serving the pre-draft subscription.

    Only acts when config.yaml was rewritten outside the panel (its digest no longer matches the
    baseline) and now equals what the drafts assemble to. A pending API secret / subscription token
    is not part of the fragments that path used, so it stays pending. Caller holds LOCK."""
    st = load_pending_reload()
    if not (st["items"] or st["sub_token"] or st["mihomo_secret"]):
        return False
    try:
        with open(PENDING_BASELINE_JSON) as f:
            snap = json.load(f)
        with open(CONF) as f:
            live = f.read()
    except (OSError, ValueError):
        return False
    base_digest = snap.get("conf_sha256") if isinstance(snap, dict) else ""
    if not base_digest or base_digest == _conf_digest():
        return False
    if _yaml_lines(assemble_config()) != _yaml_lines(live):
        return False
    old_specs = collect_ufw_specs(*live_nodes_and_inbounds())   # baseline view: what the firewall was set for
    keep = [it for it in st["items"] if it.get("op") in ("reset-secret", "reset-sub")]
    if keep or st["sub_token"] or st["mihomo_secret"]:
        st["items"] = keep
        save_pending_reload(st)
        try:
            os.remove(PENDING_BASELINE_JSON)
        except OSError:
            pass
        _ensure_pending_baseline()   # new baseline = the config that is live now
    else:
        clear_pending_reload()
    sync_client_files()
    sync_ufw(old_specs, collect_ufw_specs(read_nodes(), load_inbounds()))
    sys.stderr.write("pending drafts already live (config rebuilt outside the panel); pending list cleared\n")
    return True


def refresh_template_if_flagged() -> bool:
    """`clashgate update` kept the live config.yaml because drafts were pending. Once no draft is
    left (discarded, or cleared another way), assemble it with the new template now, so the update
    still lands. Applying drafts assembles it anyway and only drops the flag. Caller holds LOCK."""
    if not os.path.isfile(TEMPLATE_REFRESH_FLAG):
        return False
    st = load_pending_reload()
    if st["items"] or st["sub_token"] or st["mihomo_secret"]:
        return False
    try:
        os.remove(TEMPLATE_REFRESH_FLAG)
    except OSError:
        pass
    backup = None
    try:
        with open(CONF) as f:
            backup = f.read()
    except OSError:
        pass
    try:
        get_routing().ensure_seeded()
        get_routing().regenerate_frags()
        new_conf = assemble_config()
    except Exception as e:
        sys.stderr.write(f"template refresh skipped: {e}\n")
        return False
    if backup is not None and _yaml_lines(new_conf) == _yaml_lines(backup):
        return False
    atomic_write(CONF, new_conf, 0o640)
    rc, out = validate_config()
    if rc == 0:
        rc, out = reload_core()
    if rc != 0:
        if backup is not None:
            atomic_write(CONF, backup, 0o640)
        run([SYSTEMCTL, "restart", "mihomo"])
        sys.stderr.write(f"template refresh failed, kept the previous config: {(out or '')[-300:]}\n")
        return False
    sync_client_files()
    wait_mihomo_ports()
    return True


def record_pending_reload(op: str, name: str = "", port: int = None, kind: str = "", detail: str = "",
                          sub_token: str = None, mihomo_secret: str = None):
    st = load_pending_reload()
    items = list(st["items"])
    if sub_token is not None:
        st["sub_token"] = sub_token
    if mihomo_secret is not None:
        st["mihomo_secret"] = mihomo_secret

    if op in ("reset-secret", "reset-sub"):
        items = [it for it in items if it.get("op") != op]
        items.append({"op": op, "kind": kind or op, "name": name, "port": port, "detail": detail})
    elif op == "delete":
        had_add = any(it.get("op") == "add" and it.get("name") == name and (it.get("kind") == kind or not kind) for it in items)
        items = [it for it in items if not (it.get("name") == name and it.get("op") in ("add", "reset-password", "delete"))]
        if not had_add:
            items.append({"op": "delete", "kind": kind, "name": name, "port": port, "detail": detail})
    elif op == "reset-password":
        has_add_or_rst = any(it.get("name") == name and it.get("op") in ("add", "reset-password") for it in items)
        if not has_add_or_rst:
            items.append({"op": "reset-password", "kind": kind, "name": name, "port": port, "detail": detail})
        else:
            for it in items:
                if it.get("name") == name and it.get("op") == "reset-password":
                    it["detail"] = detail
    elif op == "add":
        items = [it for it in items if not (it.get("name") == name and it.get("op") in ("add", "delete"))]
        items.append({"op": "add", "kind": kind, "name": name, "port": port, "detail": detail})
    elif op in ("add-routing", "delete-routing", "rename-routing", "reorder-routing", "update-routing", "import-routing"):
        items = [it for it in items if not (it.get("op") == op and it.get("name") == name)]
        items.append({"op": op, "kind": "routing", "name": name, "port": port, "detail": detail})
    elif op in ("add-proxy", "delete-proxy", "add-provider", "delete-provider"):
        base_kind = "proxy" if "proxy" in op else "provider"
        if op.startswith("delete-"):
            had_add = any(it.get("op") == f"add-{base_kind}" and it.get("name") == name for it in items)
            items = [it for it in items if not (it.get("name") == name and it.get("op") in (f"add-{base_kind}", f"delete-{base_kind}"))]
            if not had_add:
                items.append({"op": op, "kind": base_kind, "name": name, "port": port, "detail": detail})
        else:
            items = [it for it in items if not (it.get("name") == name and it.get("op") in (f"add-{base_kind}", f"delete-{base_kind}"))]
            items.append({"op": op, "kind": base_kind, "name": name, "port": port, "detail": detail})
    else:
        items.append({"op": op, "kind": kind, "name": name, "port": port, "detail": detail})

    st["items"] = items
    save_pending_reload(st)
