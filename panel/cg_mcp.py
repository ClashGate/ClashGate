"""Built-in Streamable HTTP MCP server (JSON-RPC 2.0 over POST /mcp, stdlib only)."""
import base64
import hmac
import json
import secrets
import sys
import time
from urllib.parse import quote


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

MCP_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MCP_MAX_BODY_BYTES = 16 * 1024 * 1024

MCP_TOOLS = [
    {
        "name": "get_status",
        "description": "Get overall ClashGate status (core, version, uptime, pending count, cert summary, traffic totals).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_traffic",
        "description": "Get cumulative total traffic and per-inbound traffic breakdown.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_pending_changes",
        "description": "List draft changes waiting to be applied via apply_config.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_nodes",
        "description": "List all inbound nodes with status and per-node traffic. Set include_config=true to include client proxy configs.",
        "inputSchema": {
            "type": "object",
            "properties": {"include_config": {"type": "boolean", "description": "Include client single/YAML config for active nodes."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_node_config",
        "description": "Get client proxy configuration (JSON/YAML) for one node by name, or all active nodes if name is omitted.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Optional node name."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "get_subscription",
        "description": "Get the current subscription URL and rendered Mihomo client YAML.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "add_node",
        "description": "Add a new inbound node to the draft config. Call apply_config afterwards to activate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "description": "Protocol kind (e.g. vless-reality, hysteria2, shadowsocks, anytls, tuic, snell, naive, trusttunnel, shadowquic, mieru, sudoku, http, socks, vless-enc, vless-xhttp)."},
                "name": {"type": "string"},
                "port": {"type": ["integer", "string"]},
                "sni": {"type": "string"},
                "tuic_cc": {"type": "string"},
                "tt_cc": {"type": "string"},
                "mieru_transport": {"type": "string"},
                "naive_protocol": {"type": "string", "enum": ["https", "quic"]},
                "sudoku_udp_mode": {"type": "string", "enum": ["on", "off", "force"]},
                "sudoku_httpmask": {"type": "string", "enum": ["0", "1"]},
                "http_tls": {"type": "string"},
                "socks_tls": {"type": "string"},
                "adv": {"type": "object", "description": "Optional adv_* fields (only used when custom_server_enabled is true)."},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_node",
        "description": "Delete an inbound node (Reality node or panel inbound) by name or key. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Node name or key (node:<name> / inb:<id>)."}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reset_node_password",
        "description": "Rotate credentials for an inbound node by name or key. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Node name or key."}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "apply_config",
        "description": "Validate and apply all pending draft changes to Mihomo and client subscription files.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "discard_pending",
        "description": "Discard all pending draft changes and restore live config state.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_outbounds",
        "description": "List server outbound proxies and external proxy providers.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "add_outbounds",
        "description": "Add server outbound proxies from single-line JSON/Flow or multi-line YAML. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"proxies_raw": {"type": "string"}},
            "required": ["proxies_raw"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_outbound",
        "description": "Delete a server outbound proxy by name. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "add_provider",
        "description": "Import an external proxy provider subscription URL. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}, "name": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_provider",
        "description": "Delete an external proxy provider by name. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_routing_groups",
        "description": "List server-side routing groups, rules, and rule providers.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "add_routing_group",
        "description": "Add a server-side routing group (default template mode only). Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "rules_raw": {"type": "string"},
                "yaml_raw": {"type": "string"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_routing_group",
        "description": "Delete a server-side routing group by id. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_routing_rules",
        "description": "Replace rules for a routing group by id. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "rules_raw": {"type": "string"}},
            "required": ["id", "rules_raw"],
            "additionalProperties": False,
        },
    },
    {
        "name": "import_routing_group",
        "description": "Import a server-side routing group from an external classical rule-set URL. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "url": {"type": "string"}},
            "required": ["name", "url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "rename_routing_group",
        "description": "Rename a server-side routing group by id. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
            "required": ["id", "name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reorder_routing_groups",
        "description": "Reorder server-side routing groups (pass full ordered list of group ids). Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"order": {"type": "array", "items": {"type": "string"}}},
            "required": ["order"],
            "additionalProperties": False,
        },
    },
    {
        "name": "add_routing_rule_provider",
        "description": "Add a rule provider URL to an existing server-side routing group. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "provider": {"type": "string"},
                "url": {"type": "string"},
            },
            "required": ["id", "provider", "url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_routing_rule_provider",
        "description": "Remove a rule provider from a server-side routing group. Call apply_config afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "provider": {"type": "string"}},
            "required": ["id", "provider"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_client_routing",
        "description": "Read client-side subscription routing overrides (extra_rules prepended before ACL4SSR defaults, custom_yaml template, and active proxy_groups).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "set_client_rules",
        "description": "Manage client-side subscription rules (prepended before ACL4SSR defaults for highest priority) and sync client files immediately.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["replace", "prepend", "append", "remove"], "description": "Default: replace."},
                "rules": {"type": "array", "items": {"type": "string"}, "description": "Rule lines like 'DOMAIN-SUFFIX,openai.com,🚀 节点选择'."},
            },
            "required": ["rules"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_client_template",
        "description": "Set or clear a full custom client subscription YAML template (use @@PROXIES@@, @@PROXY_NAMES@@, @@VERSION@@ placeholders). Pass empty string to revert to built-in ACL4SSR.",
        "inputSchema": {
            "type": "object",
            "properties": {"yaml": {"type": "string"}},
            "required": ["yaml"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_server_config",
        "description": "Read the current server config YAML (config.yaml or custom_config.yaml).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "set_custom_config",
        "description": "Apply a custom Mihomo server config YAML (requires custom_server_enabled=true).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "yaml": {"type": "string"},
                "auto_fix_certs": {"type": "boolean"},
            },
            "required": ["yaml"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reset_template_config",
        "description": "Reset server back to default template config and turn off custom server mode.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_cert_status",
        "description": "Get HTTPS certificate status, domain/IP, issuer, expiry, days remaining, and last failure reason.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "renew_cert",
        "description": "Run certificate issuance/renewal (auto-cert modes only; may take up to ~3 minutes).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "switch_cert_mode",
        "description": "Switch certificate mode between port, dns (Cloudflare), and manual (reissues immediately for port/dns).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cert_mode": {"type": "string", "enum": ["port", "dns", "manual"]},
                "cf_token": {"type": "string"},
            },
            "required": ["cert_mode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_cf_token",
        "description": "Update the Cloudflare API Token used for DNS mode without forcing an immediate certificate reissue.",
        "inputSchema": {
            "type": "object",
            "properties": {"cf_token": {"type": "string"}},
            "required": ["cf_token"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_cluster_status",
        "description": "Get cluster node name, self URL, members, and pending entries.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_cluster_nodes",
        "description": "Query all connected cluster members for their inbound node lists, traffic stats, and copyable client configs.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "add_cluster_node_to_client",
        "description": "Import a live inbound node from a connected cluster member into this server's client subscription immediately.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "instance": {"type": "string", "description": "32-hex instance ID of the cluster member from list_cluster_nodes."},
                "node_key": {"type": "string", "description": "Node key (e.g. 'node:VlessReality' or 'inb:...') from list_cluster_nodes."},
            },
            "required": ["instance", "node_key"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remove_cluster_node_from_client",
        "description": "Remove an imported cluster member node from this server's client subscription.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Imported node id ('<instance>:<node_key>')."},
                "instance": {"type": "string"},
                "node_key": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "add_cluster_member",
        "description": "Pair this server with another ClashGate panel URL and admin password.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}, "password": {"type": "string"}},
            "required": ["url", "password"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remove_cluster_member",
        "description": "Remove a member from the cluster by member id.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "sync_cluster",
        "description": "Check and synchronize cluster mesh links across all members.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "reset_subscription_token",
        "description": "Generate a new subscription URL token in the draft. Call apply_config afterwards.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "reset_api_secret",
        "description": "Generate a new Zashboard controller API secret in the draft. Call apply_config afterwards.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "export_backup",
        "description": "Export configuration backup archive (.tar.gz, excluding HTTPS certificates) encoded as base64.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "restore_backup",
        "description": "Validate and restore a base64-encoded .tar.gz backup archive (rolls back on validation/reload failure).",
        "inputSchema": {
            "type": "object",
            "properties": {"data_base64": {"type": "string"}},
            "required": ["data_base64"],
            "additionalProperties": False,
        },
    },
    {
        "name": "convert_proxies",
        "description": "Convert proxy configs (single-line JSON/Flow or multi-line YAML) into both readable YAML and single-line JSON.",
        "inputSchema": {
            "type": "object",
            "properties": {"raw": {"type": "string"}},
            "required": ["raw"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_update",
        "description": "Check latest ClashGate panel and Mihomo core versions.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "update_core",
        "description": "Update the Mihomo proxy core to the latest stable release.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "upgrade_panel",
        "description": "Start detached self-upgrade of ClashGate panel (panel restarts briefly).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_settings",
        "description": "Read panel settings (auto_update, update_channel, custom_server_enabled, node_name, mcp_enabled, telemetry_enabled).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "update_settings",
        "description": "Update panel settings (auto_update, update_channel, custom_server_enabled, node_name, telemetry_enabled). MCP toggle/token are managed in the web panel.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "auto_update": {"type": "boolean"},
                "update_channel": {"type": "string", "enum": ["stable", "test"]},
                "custom_server_enabled": {"type": "boolean"},
                "node_name": {"type": "string"},
                "telemetry_enabled": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    },
]


def _call_panel_mutation(panel_obj, method_name: str, *args, **kwargs) -> dict:
    """Invoke a Panel mutation method on an isolated copy that captures respond_mutation / send."""
    box = {"ok": False, "msg": "", "detail": ""}
    proxy = object.__new__(type(panel_obj))
    proxy.cfg = panel_obj.cfg
    proxy.cfg_path = panel_obj.cfg_path
    proxy.fails = panel_obj.fails
    proxy.headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest", "Cookie": ""}

    def _cap_mut(s, msg, ok, detail=""):
        box.update(ok=bool(ok), msg=str(msg), detail=str(detail or ""))

    def _cap_send(code, body, ctype="", headers=None, cache_key=None):
        if isinstance(body, (bytes, bytearray)):
            body = body.decode("utf-8", errors="replace")
        try:
            d = json.loads(body)
            if isinstance(d, dict):
                box.update(ok=bool(d.get("ok", 200 <= code < 300)), msg=str(d.get("msg") or ""),
                           detail=str(d.get("detail") or ""), data=d)
                return
        except Exception:
            pass
        box.update(ok=200 <= code < 300, msg=str(body)[:500])

    proxy.respond_mutation = _cap_mut
    proxy.send = _cap_send
    proxy.is_ajax = lambda: True
    proxy.lang = lambda: "zh"
    proxy.tr = lambda m: m
    getattr(proxy, method_name)({"csrf": ""}, *args, **kwargs)
    return box


def _find_inbound_target(ref: str):
    """Resolve a node name or key ('node:<name>' / 'inb:<id>') to ('node', name) or ('inb', id)."""
    q = str(ref or "").strip()
    if not q:
        raise ValueError("缺少节点名称或标识")
    if q.startswith("node:"):
        return "node", q[5:]
    if q.startswith("inb:"):
        return "inb", q[4:]
    for i in load_inbounds():
        if i.get("name") == q or i.get("id") == q:
            return "inb", i["id"]
    for n in read_nodes():
        if n.get("name") == q:
            return "node", n["name"]
    raise ValueError(f"未找到节点：{q}")


def _mcp_tool_call(panel_obj, name: str, args: dict) -> tuple:
    """Execute one MCP tool; return (result_dict, is_error)."""
    if not isinstance(args, dict):
        return {"ok": False, "msg": "arguments 必须是对象"}, True

    # String "false" is truthy in Python. Do not disclose credentials or enable
    # a setting when an MCP client serializes a boolean as a string.
    schema = next((tool["inputSchema"] for tool in MCP_TOOLS if tool["name"] == name), {})
    for key, prop in schema.get("properties", {}).items():
        if prop.get("type") == "boolean" and key in args and type(args[key]) is not bool:
            return {"ok": False, "msg": f"{key} must be a boolean"}, True

    try:
        if name == "get_status":
            st = panel_obj.build_client_state({"csrf": ""})
            return {
                "version": st["version"],
                "mihomo_version": st["mihomo_version"],
                "mode": st["mode"],
                "cert_mode": st["cert_mode"],
                "domain": st["domain"],
                "custom_config_mode": st["custom_config_mode"],
                "custom_server_enabled": st["custom_server_enabled"],
                "pending_reload_count": st["pending_reload_count"],
                "controller_port": st["controller_port"],
                "controller_listening": st["controller_listening"],
                "status": st["status"],
            }, False

        if name == "get_traffic":
            return get_traffic_stats(read_env()), False

        if name == "get_pending_changes":
            p = load_pending_reload()
            return {"count": len(p["items"]), "items": p["items"]}, False

        if name == "list_nodes":
            include_cfg = bool(args.get("include_config"))
            st = panel_obj.build_client_state({"csrf": ""})
            items = []
            for it in st["inbounds"]:
                row = {
                    "key": it["key"],
                    "name": it["name"],
                    "kind": it["kind"],
                    "kind_label": it["kind_label"],
                    "port": it["port"],
                    "listening": it["listening"],
                    "pending_reload": it["pending_reload"],
                    "pending_delete": bool(it.get("pending_delete")),
                    "traffic_up_bytes": it.get("traffic_up_bytes", 0),
                    "traffic_down_bytes": it.get("traffic_down_bytes", 0),
                    "traffic_total_bytes": it.get("traffic_total_bytes", 0),
                    "traffic_display": it.get("traffic_display", "0 B"),
                }
                if include_cfg:
                    row["single_config"] = it.get("single_config", "")
                    row["readable_config"] = it.get("readable_config", "")
                items.append(row)
            return {"count": len(items), "nodes": items}, False

        if name == "get_node_config":
            st = panel_obj.build_client_state({"csrf": ""})
            target = str(args.get("name") or "").strip()
            if not target:
                return {"all_proxies_yaml": st["all_proxies_yaml"], "count": len(st["inbounds"])}, False
            for it in st["inbounds"]:
                if target in (it["name"], it["key"]):
                    return {
                        "name": it["name"],
                        "key": it["key"],
                        "pending_reload": it["pending_reload"],
                        "single_config": it.get("single_config", ""),
                        "readable_config": it.get("readable_config", ""),
                    }, False
            return {"ok": False, "msg": f"未找到节点：{target}"}, True

        if name == "get_subscription":
            env = read_env()
            return {
                "sub_url": panel_obj.sub_url(),
                "yaml": render_subscription(env),
            }, False

        if name == "add_node":
            form = {}
            for k in ("kind", "name", "port", "sni", "tuic_cc", "tt_cc", "mieru_transport",
                      "naive_protocol", "sudoku_udp_mode", "sudoku_httpmask", "http_tls", "socks_tls"):
                if k in args and args[k] is not None:
                    form[k] = str(args[k])
            adv = args.get("adv")
            if isinstance(adv, dict):
                for ak, av in adv.items():
                    if av is not None:
                        form[f"adv_{ak}"] = str(av)
            res = _call_panel_mutation(panel_obj, "do_add", form)
            return res, not res["ok"]

        if name == "delete_node":
            kind, ident = _find_inbound_target(args.get("name"))
            res = _call_panel_mutation(panel_obj, "do_delete_node" if kind == "node" else "do_delete", ident)
            return res, not res["ok"]

        if name == "reset_node_password":
            kind, ident = _find_inbound_target(args.get("name"))
            method = "do_reset_node_password" if kind == "node" else "do_reset_inbound_password"
            res = _call_panel_mutation(panel_obj, method, ident)
            return res, not res["ok"]

        if name == "apply_config":
            res = _call_panel_mutation(panel_obj, "do_action", "reload")
            return res, not res["ok"]

        if name == "discard_pending":
            res = _call_panel_mutation(panel_obj, "do_discard_pending")
            return res, not res["ok"]

        if name == "list_outbounds":
            return {"proxies": load_server_proxies(), "providers": load_proxy_providers()}, False

        if name == "add_outbounds":
            res = _call_panel_mutation(panel_obj, "do_add_proxies", {"proxies_raw": str(args.get("proxies_raw") or "")})
            return res, not res["ok"]

        if name == "delete_outbound":
            res = _call_panel_mutation(panel_obj, "do_delete_proxy", str(args.get("name") or "").strip())
            return res, not res["ok"]

        if name == "add_provider":
            res = _call_panel_mutation(panel_obj, "do_add_provider", {
                "sub_url": str(args.get("url") or "").strip(),
                "provider_name": str(args.get("name") or "").strip(),
            })
            return res, not res["ok"]

        if name == "delete_provider":
            res = _call_panel_mutation(panel_obj, "do_delete_provider", str(args.get("name") or "").strip())
            return res, not res["ok"]

        if name == "list_routing_groups":
            custom = is_custom_config_mode()
            cur_cfg = ""
            try:
                with open(CUSTOM_CONF if custom else CONF) as f:
                    cur_cfg = f.read()
            except FileNotFoundError:
                cur_cfg = assemble_config()
            return get_routing().public_state(cur_cfg, custom_mode=True) if custom else get_routing().public_state(), False

        if name == "add_routing_group":
            res = _call_panel_mutation(panel_obj, "do_routing_add", {
                "name": str(args.get("name") or "").strip(),
                "rules_raw": str(args.get("rules_raw") or ""),
                "yaml_raw": str(args.get("yaml_raw") or ""),
            })
            return res, not res["ok"]

        if name == "delete_routing_group":
            res = _call_panel_mutation(panel_obj, "do_routing_delete", {"id": str(args.get("id") or "").strip()})
            return res, not res["ok"]

        if name == "set_routing_rules":
            res = _call_panel_mutation(panel_obj, "do_routing_rules", {
                "id": str(args.get("id") or "").strip(),
                "rules_raw": str(args.get("rules_raw") or ""),
            })
            return res, not res["ok"]

        if name == "import_routing_group":
            res = _call_panel_mutation(panel_obj, "do_routing_import", {
                "name": str(args.get("name") or "").strip(),
                "url": str(args.get("url") or "").strip(),
            })
            return res, not res["ok"]

        if name == "rename_routing_group":
            res = _call_panel_mutation(panel_obj, "do_routing_rename", {
                "id": str(args.get("id") or "").strip(),
                "name": str(args.get("name") or "").strip(),
            })
            return res, not res["ok"]

        if name == "reorder_routing_groups":
            order = args.get("order")
            if not isinstance(order, list):
                return {"ok": False, "msg": "order 必须是数组"}, True
            res = _call_panel_mutation(panel_obj, "do_routing_reorder", {"order": json.dumps(order)})
            return res, not res["ok"]

        if name == "add_routing_rule_provider":
            res = _call_panel_mutation(panel_obj, "do_routing_provider", {
                "id": str(args.get("id") or "").strip(),
                "provider": str(args.get("provider") or "").strip(),
                "url": str(args.get("url") or "").strip(),
            }, add=True)
            return res, not res["ok"]

        if name == "delete_routing_rule_provider":
            res = _call_panel_mutation(panel_obj, "do_routing_provider", {
                "id": str(args.get("id") or "").strip(),
                "provider": str(args.get("provider") or "").strip(),
            }, add=False)
            return res, not res["ok"]

        if name == "get_client_routing":
            cr = load_client_routing()
            return {
                "extra_rules": cr["extra_rules"],
                "has_custom_yaml": bool(cr["custom_yaml"].strip()),
                "custom_yaml": cr["custom_yaml"],
                "cluster_nodes": [
                    {k: v for k, v in cn.items() if k != "client"}
                    for cn in (cr.get("cluster_nodes") or [])
                ],
                "proxy_groups": list_client_proxy_groups(),
            }, False

        if name == "set_client_rules":
            rules_in = args.get("rules")
            if not isinstance(rules_in, list):
                return {"ok": False, "msg": "rules 必须是字符串数组"}, True
            mode = str(args.get("mode") or "replace").strip().lower()
            norm = [str(r or "").strip().removeprefix("- ").strip() for r in rules_in]
            norm = [r for r in norm if r]
            with LOCK:
                cur = load_client_routing()["extra_rules"]
                if mode == "replace":
                    merged = norm
                elif mode == "prepend":
                    merged = norm + [r for r in cur if r not in norm]
                elif mode == "append":
                    merged = cur + [r for r in norm if r not in cur]
                elif mode == "remove":
                    drop = set(norm)
                    merged = [r for r in cur if r not in drop]
                else:
                    return {"ok": False, "msg": f"不支持的模式：{mode}"}, True
                saved = save_client_routing(extra_rules=merged)
                sync_client_files(live=True)
            return {"ok": True, "count": len(saved["extra_rules"]), "extra_rules": saved["extra_rules"]}, False

        if name == "set_client_template":
            cy = str(args.get("yaml") or "")
            with LOCK:
                save_client_routing(custom_yaml=cy)
                sync_client_files(live=True)
            return {"ok": True, "has_custom_yaml": bool(cy.strip())}, False

        if name == "get_server_config":
            try:
                with open(CONF) as f:
                    body = f.read()
            except FileNotFoundError:
                body = assemble_config()
            return {"custom_config_mode": is_custom_config_mode(), "yaml": body}, False

        if name == "set_custom_config":
            res = _call_panel_mutation(panel_obj, "do_save_custom_config", {
                "custom_config_raw": str(args.get("yaml") or ""),
                "auto_fix_certs": "1" if args.get("auto_fix_certs") else "0",
            })
            return res, not res["ok"]

        if name == "reset_template_config":
            res = _call_panel_mutation(panel_obj, "do_reset_template_config")
            return res, not res["ok"]

        if name == "get_cert_status":
            env = read_env()
            st = mihomo_status()
            cert = parse_cert(st["cert"].get("info", ""))
            return {
                "mode": env.get("MODE") or "no-cert",
                "cert_mode": env.get("CERT_MODE") or "port",
                "domain": env.get("DOMAIN", ""),
                "certs_present": certs_present(),
                "issuer": cert.get("issuer", ""),
                "expires": cert.get("expires", ""),
                "days": cert.get("days"),
                "hours": cert.get("hours"),
                "failure": cert_failure_state(env) or None,
            }, False

        if name == "renew_cert":
            res = _call_panel_mutation(panel_obj, "do_cert_action", {})
            return res, not res["ok"]

        if name == "switch_cert_mode":
            form = {"cert_mode": str(args.get("cert_mode") or "").strip()}
            if "cf_token" in args and args["cf_token"] is not None:
                form["cf_token"] = str(args["cf_token"])
            res = _call_panel_mutation(panel_obj, "do_cert_mode", form)
            return res, not res["ok"]

        if name == "update_cf_token":
            res = _call_panel_mutation(panel_obj, "do_cert_token", {"cf_token": str(args.get("cf_token") or "")})
            return res, not res["ok"]

        if name == "get_cluster_status":
            return public_cluster_state(False, "zh"), False

        if name == "list_cluster_nodes":
            members = panel_obj.fetch_cluster_member_nodes()
            return {"count": len(members), "members": members}, False

        if name == "add_cluster_node_to_client":
            res = _call_panel_mutation(panel_obj, "do_cluster_client_node_add", {
                "instance": str(args.get("instance") or "").strip(),
                "node_key": str(args.get("node_key") or "").strip(),
            })
            return res, not res["ok"]

        if name == "remove_cluster_node_from_client":
            res = _call_panel_mutation(panel_obj, "do_cluster_client_node_remove", {
                "id": str(args.get("id") or "").strip(),
                "instance": str(args.get("instance") or "").strip(),
                "node_key": str(args.get("node_key") or "").strip(),
            })
            return res, not res["ok"]

        if name == "add_cluster_member":
            res = _call_panel_mutation(panel_obj, "do_cluster_add", {
                "url": str(args.get("url") or "").strip(),
                "password": str(args.get("password") or ""),
            })
            return res, not res["ok"]

        if name == "remove_cluster_member":
            res = _call_panel_mutation(panel_obj, "do_cluster_remove", {"id": str(args.get("id") or "").strip()})
            return res, not res["ok"]

        if name == "sync_cluster":
            res = _call_panel_mutation(panel_obj, "do_cluster_sync", {})
            return res, not res["ok"]

        if name == "reset_subscription_token":
            res = _call_panel_mutation(panel_obj, "do_reset_sub")
            return res, not res["ok"]

        if name == "reset_api_secret":
            res = _call_panel_mutation(panel_obj, "do_reset_secret")
            return res, not res["ok"]

        if name == "export_backup":
            data, fname = export_backup_tar()
            return {
                "filename": fname,
                "size_bytes": len(data),
                "data_base64": base64.b64encode(data).decode("ascii"),
            }, False

        if name == "restore_backup":
            res = _call_panel_mutation(panel_obj, "do_backup_restore", {"data": str(args.get("data_base64") or "")})
            return res, not res["ok"]

        if name == "convert_proxies":
            items = parse_mihomo_proxies(str(args.get("raw") or ""))
            readable = "proxies:\n" + dump_yaml_proxies(items)
            single = "proxies:\n" + "\n".join("  - " + json.dumps(p, ensure_ascii=False) for p in items)
            return {"count": len(items), "readable": readable.rstrip("\n"), "single": single}, False

        if name == "check_update":
            res = _call_panel_mutation(panel_obj, "do_check_update")
            return res, not res["ok"]

        if name == "update_core":
            res = _call_panel_mutation(panel_obj, "do_update_core", {})
            return res, not res["ok"]

        if name == "upgrade_panel":
            res = _call_panel_mutation(panel_obj, "do_upgrade_self")
            return res, not res["ok"]

        if name == "get_settings":
            cur = load_panel_settings()
            cur.pop("mcp_token", None)
            return cur, False

        if name == "update_settings":
            form = {}
            for k in ("auto_update", "custom_server_enabled", "telemetry_enabled"):
                if k in args:
                    form[k] = "1" if args[k] else "0"
            if "update_channel" in args and args["update_channel"] is not None:
                form["update_channel"] = str(args["update_channel"])
            if "node_name" in args and args["node_name"] is not None:
                form["node_name"] = str(args["node_name"])
            if not form:
                return {"ok": False, "msg": "未提供可更新的设置项"}, True
            res = _call_panel_mutation(panel_obj, "do_settings", form)
            return res, not res["ok"]

        return {"ok": False, "msg": f"未知工具：{name}"}, True
    except Exception as e:
        return {"ok": False, "msg": str(e)}, True


def mcp_handle_rpc(msg, panel_obj):
    """Handle one JSON-RPC 2.0 request object; return response dict or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid Request"}}
    method = msg["method"]
    req_id = msg.get("id")
    has_id = "id" in msg
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    if not has_id:
        # Notifications (e.g. notifications/initialized) receive no JSON-RPC response.
        return None

    if method == "initialize":
        asked = str(params.get("protocolVersion") or "")
        proto = asked if asked in MCP_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSIONS[0]
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "clashgate", "version": VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments")
        if targs is None:
            targs = {}
        payload, is_err = _mcp_tool_call(panel_obj, tname, targs)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                "isError": is_err,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


class McpRoutesMixin:
    def _mcp_auth_ok(self) -> tuple:
        """Verify MCP enabled flag and Bearer token with rate-limiting. Returns (status_code, msg)."""
        settings = load_panel_settings()
        expected = settings.get("mcp_token") or ""
        if not settings.get("mcp_enabled") or not expected:
            return 404, "not found"
        ip, now = self.login_bucket(), time.time()
        with _SESSION_LOCK:
            for k in [k for k, v in self.fails.items() if not v or now - v[-1] >= LOGIN_WINDOW]:
                self.fails.pop(k, None)
            recent = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW]
            total = sum(len(v) for v in self.fails.values())
        if len(recent) >= LOGIN_MAX_FAILS_PER_IP or (total >= LOGIN_MAX_FAILS_TOTAL and not self._is_trusted(ip, now)):
            return 429, "too many attempts"
        auth = (self.headers.get("Authorization") or "").strip()
        provided = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if provided and hmac.compare_digest(provided, expected):
            with _SESSION_LOCK:
                self.fails.pop(ip, None)
            self._trust(ip, now)
            return 200, ""
        with _SESSION_LOCK:
            self.fails[ip] = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW] + [now]
        return 401, "unauthorized"

    def do_mcp(self):
        code, err = self._mcp_auth_ok()
        if code == 404:
            return self.send(404, "not found", "text/plain")
        if code == 429:
            return self.send(429, json.dumps({"error": "too many failed token attempts"}), "application/json; charset=utf-8")
        if code != 200:
            return self.send(401, json.dumps({"error": "unauthorized"}), "application/json; charset=utf-8",
                             {"WWW-Authenticate": "Bearer"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MCP_MAX_BODY_BYTES:
            return self.send(413, json.dumps({"jsonrpc": "2.0", "id": None,
                                              "error": {"code": -32600, "message": "Request too large"}}),
                             "application/json; charset=utf-8")
        chunks = []
        rem = length
        while rem > 0:
            chunk = self.rfile.read(min(rem, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            rem -= len(chunk)
        raw = b"".join(chunks)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return self.send(400, json.dumps({"jsonrpc": "2.0", "id": None,
                                              "error": {"code": -32700, "message": "Parse error"}}),
                             "application/json; charset=utf-8")
        if isinstance(payload, list):
            if not payload:
                return self.send(400, json.dumps({"jsonrpc": "2.0", "id": None,
                                                  "error": {"code": -32600, "message": "Invalid Request"}}),
                                 "application/json; charset=utf-8")
            replies = [r for r in (mcp_handle_rpc(item, self) for item in payload) if r is not None]
            if not replies:
                return self.send(202, b"", "application/json; charset=utf-8")
            return self.send(200, json.dumps(replies, ensure_ascii=False), "application/json; charset=utf-8")
        reply = mcp_handle_rpc(payload, self)
        if reply is None:
            return self.send(202, b"", "application/json; charset=utf-8")
        return self.send(200, json.dumps(reply, ensure_ascii=False), "application/json; charset=utf-8")

    def do_mcp_reset_token(self, s):
        with LOCK:
            save_panel_settings({"mcp_token": secrets.token_urlsafe(32)})
        return self.respond_mutation(s, "MCP Token 已重置，请更新 AI 客户端配置。", True)
