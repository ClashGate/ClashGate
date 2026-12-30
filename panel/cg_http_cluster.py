"""Cluster HTTP routes mixin for Panel."""
import base64
import concurrent.futures
import gzip
import json
import os
import sys
import threading
import time
from cg_cluster_nodes import mixed_client, validate_snapshot
from cg_cluster import accept_address, address_proof, cluster_anytls_new_inbound, cluster_anytls_node, commit_anytls_port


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


class ClusterRoutesMixin:
    # -- cluster: API called by other panels (no session; password, one-time ticket or link key)
    def _cjson(self, code: int, obj: dict):
        return self.send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _cluster_rate_limited(self, per_ip_only: bool = False) -> bool:
        ip, now = self.login_bucket(), time.time()
        with _SESSION_LOCK:
            for k in [k for k, v in self.fails.items() if not v or now - v[-1] >= LOGIN_WINDOW]:
                self.fails.pop(k, None)
            recent = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW]
            if per_ip_only:
                return len(recent) >= LOGIN_MAX_FAILS_PER_IP
            total = sum(len([t for t in v if now - t < LOGIN_WINDOW]) for v in self.fails.values())
        return len(recent) >= LOGIN_MAX_FAILS_PER_IP or (total >= LOGIN_MAX_FAILS_TOTAL and not self._is_trusted(ip, now))

    def _cluster_note_fail(self):
        ip, now = self.login_bucket(), time.time()
        with _SESSION_LOCK:
            self.fails[ip] = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW] + [now]

    def do_cluster_hello(self):
        return self._cjson(200, {"clashgate": True, "cluster": CLUSTER_PROTOCOL, "version": VERSION,
                                 "name": local_node_name(), "instance": cluster_instance_id(),
                                 "product": "clashgate", "anytls_cluster": 1})

    def _cluster_link_auth(self, form):
        """(link, None) for a valid instance + key, else (None, error response sent)."""
        # Peer-authenticated RPCs use a 32-byte link secret; only rate-limit per IP so
        # distributed login brute-force from unrelated IPs cannot lock out cluster peers.
        if self._cluster_rate_limited(per_ip_only=True):
            return None, self._cjson(429, {"ok": False, "code": "rate_limited", "msg": "尝试次数过多，请 10 分钟后再试。"})
        inst, key = str(form.get("instance") or ""), str(form.get("key") or "")
        link = _link_by(load_cluster(), instance=inst) if _INST_RE.fullmatch(inst) else None
        if not link or not key or not hmac.compare_digest(key.encode(), str(link.get("key") or "").encode()):
            self._cluster_note_fail()
            return None, self._cjson(403, {"ok": False, "code": "bad_token", "msg": "集群连接凭据无效"})
        ip, now = self.login_bucket(), time.time()
        with _SESSION_LOCK:
            self.fails.pop(ip, None)
        self._trust(ip, now)
        return link, None

    def do_cluster_join(self, form):
        """Another panel pairs with this one: password (user added us) or a ticket (a member vouched)."""
        if self._cluster_rate_limited():
            return self._cjson(429, {"ok": False, "code": "rate_limited", "msg": "尝试次数过多，请 10 分钟后再试。"})
        inst = str(form.get("instance") or "")
        if not _INST_RE.fullmatch(inst):
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": "集群请求参数无效"})
        ticket = str(form.get("ticket") or "")
        if ticket:
            th = hashlib.sha256(ticket.encode()).hexdigest()
            with _CLUSTER_TICKETS_LOCK:
                allowed = _CLUSTER_TICKETS.pop(th, None)
            if not allowed or allowed[0] != inst or allowed[1] < time.time() or not cluster_has_instance(allowed[2]):
                self._cluster_note_fail()
                return self._cjson(403, {"ok": False, "code": "bad_ticket", "msg": "集群邀请已失效，请点「检查」重试"})
        else:
            if self.cfg_path and os.path.isfile(self.cfg_path):
                try:
                    with open(self.cfg_path) as f:
                        d = json.load(f)
                    if isinstance(d, dict) and d.get("password_hash"):
                        with _SESSION_LOCK:
                            self.cfg["password_hash"] = d["password_hash"]
                except Exception:
                    pass
            with _SESSION_LOCK:
                pw_hash = self.cfg.get("password_hash", "")
            if not verify_password(str(form.get("password") or ""), pw_hash):
                self._cluster_note_fail()
                return self._cjson(401, {"ok": False, "code": "bad_password", "msg": "面板密码错误"})
            with _SESSION_LOCK:
                self.fails.pop(self.login_bucket(), None)
            self._trust(self.login_bucket(), time.time())
        if inst == cluster_instance_id():
            return self._cjson(400, {"ok": False, "code": "self", "msg": "不能添加本机"})
        try:
            peer_name = validate_peer_name(form.get("name"))
            url = normalize_panel_url(str(form.get("url") or ""))
            mixed = form.get("transport") == "anytls"
            if form.get("transport") not in (None, "", "anytls"):
                raise ValueError("transport")
            node = cluster_anytls_node(form, "node_password") if mixed else _parse_node(form)
            key = str(form.get("key") or "")
            assert re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key)
        except (ValueError, ClusterError, AssertionError):
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": "集群请求参数无效"})
        # The other panel must be reachable at the address it announced, with a valid certificate,
        # and really be the panel that called (same instance id): only then do we write an outbound to it.
        try:
            back = cluster_hello(url)
            if back.get("instance") != inst or (back.get("product") == "singgate") != mixed:
                raise ClusterError("这个地址上的面板不是发起请求的面板")
        except ClusterError as e:
            return self._cjson(400, {"ok": False, "code": "unreachable_back",
                                     "msg": f"对方面板无法通过 {url} 连回发起方：{e}"})
        try:
            inb = cluster_anytls_new_inbound() if mixed else _cluster_new_inbound()
        except Exception as e:
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        link = {"id": secrets.token_hex(6), "instance": inst, "name": peer_name, "url": url, "key": key,
                "version": str(form.get("version") or "")[:16], "created": int(time.time()), "seen": int(time.time()),
                "ok": True, "error": "", "missing": [],
                **({"product": "singgate"} if mixed else {}),
                "in": {"password": inb["password"]} if mixed else {"uuid": inb["uuid"]},
                "out": {"server": urlparse(url).hostname, **node}}

        def add(st):
            old = _link_by(st, instance=inst)   # the same panel joining again replaces its old link
            if mixed or (old and old.get("product") == "singgate"):
                if old:
                    raise ClusterError("该面板已加入集群")
                commit_anytls_port(st, inb["port"])
            if cluster_name_taken(peer_name, keep={old.get("name")} if old else set()):
                raise ClusterError(f"名称「{peer_name}」在对方面板上已被出站或分流组使用，请换一个本机名称")
            st["links"] = [l for l in st["links"] if l.get("instance") != inst] + [link]
            st["pending"] = [p for p in st["pending"] if p.get("instance") != inst]
            link["created"] = max(link["created"], int(st["removed"].pop(inst, 0)) + 1)
            return cluster_members_view(st, skip=inst)
        # defer=1 (1.40): the calling panel is still exchanging with others; it sends /api/cluster/apply
        # when every panel has its links, so this core reloads once instead of in the middle.
        _CLUSTER_BATCH.defer = 1 if form.get("defer") == "1" else 0
        try:
            members = _cluster_commit(add)
        except ClusterError as e:
            return self._cjson(409, {"ok": False, "code": "name_clash", "msg": str(e)})
        except Exception as e:
            sys.stderr.write(f"cluster join failed: {e}\n")
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        finally:
            _CLUSTER_BATCH.defer = 0
            _CLUSTER_PORT_HOLD.discard(inb["port"])
        sys.stderr.write(f"cluster: panel '{peer_name}' linked, inbound port {inb['port']}\n")
        return self._cjson(200, {"ok": True, "version": VERSION, "name": local_node_name(),
                                 "node": (inb if mixed else {"port": inb["port"], "uuid": inb["uuid"],
                                          "flow": CLUSTER_FLOW, "encryption": inb["_enc"]}),
                                 "members": members})

    def do_cluster_leave(self, form):
        """The calling panel drops its link with us: drop ours (both directions)."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        inst = str(form.get("instance") or "")
        try:
            # Expulsion and pairing rollback revoke only this link. The caller
            # remains a valid member of the other panels' cluster.
            _drop_links({inst}, tombstone=form.get("all") != "1" and form.get("rollback") != "1")
        except Exception as e:
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        if form.get("all") == "1":
            # We were removed from the cluster: leave the remaining members too.
            threading.Thread(target=cluster_leave_all, name="cluster-leave-all", daemon=True).start()
        return self._cjson(200, {"ok": True})

    def do_cluster_address_proof(self, form):
        if self._cluster_rate_limited(per_ip_only=True):
            return self._cjson(429, {"ok": False, "code": "rate_limited", "msg": "尝试次数过多，请 10 分钟后再试。"})
        try:
            return self._cjson(200, address_proof(form))
        except ClusterError:
            self._cluster_note_fail()
            return self._cjson(403, {"ok": False, "code": "address_unverified"})

    def do_cluster_status(self, form):
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        origin = str(form.get("url") or "")
        try:
            accept_address(link, origin)
        except Exception:
            return self._cjson(409, {"ok": False, "code": "address_unverified"})
        try:
            name = validate_peer_name(form.get("name"))
        except ValueError:
            name = None
        fields = {"seen": int(time.time()), "version": str(form.get("version") or link.get("version") or "")[:16]}
        _update_link(link["instance"], **fields, **({"name": name} if name else {}))
        st = load_cluster()
        return self._cjson(200, {"ok": True, "version": VERSION, "name": local_node_name(),
                                 "instance": cluster_instance_id(), "accepted_url": origin,
                                 "removed": st["removed"] if link.get("product") != "singgate" else {},
                                 "members": cluster_members_view(st, skip=link["instance"])})

    def _local_inbounds_summary(self) -> list:
        """Lightweight inbound list + cached traffic + live client config (for authenticated cluster peers)."""
        env = read_env()
        st = mihomo_status()
        listening = set(st.get("listening") or ())
        nodes, inbs = read_nodes(), load_inbounds()
        pending_items = list(load_pending_reload().get("items") or [])
        pending_node_names = {
            it.get("name") for it in pending_items
            if it.get("op") in ("add", "reset-password") and it.get("name")
        }
        node_traffic = get_cached_traffic_by_node()
        empty_nt = {"up_bytes": 0, "down_bytes": 0, "total_bytes": 0, "display": "0 B", "detail": "↑ 0 B · ↓ 0 B"}
        out = []
        for n in nodes:
            is_pending = n["name"] in pending_node_names
            nt = node_traffic.get(n["name"]) or empty_nt
            proxy = {} if is_pending else {k: v for k, v in reality_client(n, env).items() if k != "skip-cert-verify"}
            out.append({
                "key": f"node:{n['name']}",
                "name": n["name"],
                "kind": "vless-reality",
                "kind_label": KIND_ZH["vless-reality"],
                "port": n["port"],
                "listening": n["port"] in listening and not is_pending,
                "pending_reload": is_pending,
                "pending_delete": False,
                "traffic_up_bytes": int(nt["up_bytes"]),
                "traffic_down_bytes": int(nt["down_bytes"]),
                "traffic_total_bytes": int(nt["total_bytes"]),
                "traffic_display": nt["display"],
                "traffic_detail": nt["detail"],
                "client": proxy,
                "single_config": ("- " + json.dumps(proxy, ensure_ascii=False)) if proxy else "",
            })
        for i in inbs:
            is_pending = i["name"] in pending_node_names
            nt = node_traffic.get(i["name"]) or empty_nt
            raw_cli = i.get("client") if isinstance(i.get("client"), dict) else {}
            proxy = {} if (is_pending or not raw_cli) else {k: v for k, v in raw_cli.items() if k != "skip-cert-verify"}
            out.append({
                "key": f"inb:{i['id']}",
                "name": i["name"],
                "kind": i["kind"],
                "kind_label": ("Sudoku v2" if i["kind"] == "sudoku" and i.get("client", {}).get("server-key")
                               else KIND_ZH.get(i["kind"], i["kind"])),
                "port": i["port"],
                "listening": i["port"] in listening and not is_pending,
                "pending_reload": is_pending,
                "pending_delete": False,
                "traffic_up_bytes": int(nt["up_bytes"]),
                "traffic_down_bytes": int(nt["down_bytes"]),
                "traffic_total_bytes": int(nt["total_bytes"]),
                "traffic_display": nt["display"],
                "traffic_detail": nt["detail"],
                "client": proxy,
                "single_config": ("- " + json.dumps(proxy, ensure_ascii=False)) if proxy else "",
            })
        for d in self._pending_delete_items(listening, pending_items, nodes, inbs):
            nt = node_traffic.get(d["name"]) or empty_nt
            out.append({
                "key": d["key"],
                "name": d["name"],
                "kind": d["kind"],
                "kind_label": d["kind_label"],
                "port": d["port"],
                "listening": bool(d["listening"]),
                "pending_reload": True,
                "pending_delete": True,
                "traffic_up_bytes": int(nt["up_bytes"]),
                "traffic_down_bytes": int(nt["down_bytes"]),
                "traffic_total_bytes": int(nt["total_bytes"]),
                "traffic_display": nt["display"],
                "traffic_detail": nt["detail"],
                "client": {},
                "single_config": "",
            })
        return out

    def do_cluster_inbounds(self, form):
        """Peer-authenticated list of this server's inbound nodes (metadata, traffic, and live client config)."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        try:
            nodes = self._local_inbounds_summary()
            if link.get("product") == "singgate":
                for n in nodes:
                    client = mixed_client(n)
                    n["client"] = client or {}
                    n["incompatible"] = not bool(client)
                    n["single_config"] = ("- " + json.dumps(client, ensure_ascii=False)) if client else ""
            return self._cjson(200, {"ok": True, "name": local_node_name(), "version": VERSION, "nodes": nodes})
        except Exception as e:
            return self._cjson(500, {"ok": False, "code": "error", "msg": str(e)[:200]})

    @staticmethod
    def _is_legacy_cluster_error(e: ClusterRemoteError) -> bool:
        if e.code:
            return False
        if getattr(e, "status", 0) in (401, 404):
            return True
        return "登录会话已过期" in e.remote_msg or "HTTP 404" in str(e) or "HTTP 401" in str(e)

    def fetch_cluster_member_nodes(self, with_sync_meta: bool = False):
        """Query all linked cluster members in parallel for inbound node lists and live client configs."""
        links = list(load_cluster().get("links") or [])
        active_instances = {l.get("instance", "") for l in links if l.get("instance")}
        if not links:
            try:
                pruned = _sync_cluster_client_nodes_from_members([], active_instances=set(), snapshot={})["pruned"]
            except Exception as e:
                pruned = 0
                sys.stderr.write(f"cluster client nodes prune warning: {e}\n")
            return ([], {"pruned": pruned, "updated": 0}) if with_sync_meta else []
        min_ver = parse_version_tuple("1.60")
        # Ensure our own instance id is cached before spawning worker threads.
        cluster_instance_id()

        def _one(link):
            ver = str(link.get("version") or "").strip()
            base = {
                "instance": link.get("instance", ""),
                "id": link.get("id", ""),
                "name": link.get("name", ""),
                "product": link.get("product", ""),
                "url": link.get("url", ""),
                "version": ver,
            }
            try:
                resp = cluster_call(link, "/api/cluster/inbounds", {}, timeout=8)
                resp_ver = str(resp.get("version") or base["version"]).strip()
                resp_name = str(resp.get("node_name") or resp.get("name") or base["name"]).strip()
                # Refresh cached version/name/seen in cluster.json when the peer upgraded or renamed.
                upd = {}
                if resp_ver and resp_ver != ver:
                    upd["version"] = resp_ver[:16]
                if resp_name and resp_name != base["name"]:
                    try:
                        upd["name"] = validate_peer_name(resp_name)
                    except ValueError:
                        pass
                if not link.get("ok"):
                    upd["ok"] = True
                    upd["error"] = ""
                now = int(time.time())
                if upd or now - int(link.get("seen") or 0) >= 60:
                    upd["seen"] = now
                    try:
                        _update_link(link["instance"], **upd)
                    except Exception:
                        pass
                has_authoritative_nodes = isinstance(resp.get("nodes"), list)
                raw_nodes = resp.get("nodes") if has_authoritative_nodes else []
                if link.get("product") == "singgate":
                    validate_snapshot(resp.get("nodes"))
                norm_nodes = []
                for it in raw_nodes:
                    if not isinstance(it, dict):
                        continue
                    node = dict(it)
                    raw_cli = node.pop("client", None)
                    is_live = not (node.get("pending_reload") or node.get("pending_delete"))
                    if link.get("product") == "singgate":
                        raw_cli = mixed_client(it)
                        node["incompatible"] = not bool(raw_cli)
                    if is_live and isinstance(raw_cli, dict) and raw_cli.get("type") and raw_cli.get("server"):
                        cname = _cluster_client_proxy_name(resp_name, node.get("name"))
                        clean_cli = {k: v for k, v in raw_cli.items() if k != "skip-cert-verify"}
                        clean_cli["name"] = cname
                        node["client_name"] = cname
                        node["single_config"] = "- " + json.dumps(clean_cli, ensure_ascii=False)
                        node["has_client_config"] = True
                        node["_client"] = clean_cli
                    else:
                        node["client_name"] = _cluster_client_proxy_name(resp_name, node.get("name"))
                        node["single_config"] = ""
                        node["has_client_config"] = False
                    norm_nodes.append(node)
                return {
                    **base,
                    "ok": True,
                    "_nodes_authoritative": has_authoritative_nodes,
                    "reason": "",
                    "version": resp_ver,
                    "name": resp_name,
                    "nodes": norm_nodes,
                    "error": "",
                }
            except ClusterRemoteError as e:
                if e.code == "bad_token":
                    return {**base, "ok": False, "reason": "error", "_dropped": True, "nodes": [], "error": str(e)}
                if self._is_legacy_cluster_error(e):
                    ver_tag = f"（v{ver}）" if (ver and parse_version_tuple(ver) < min_ver) else ""
                    return {
                        **base,
                        "ok": False,
                        "reason": "old_version",
                        "nodes": [],
                        "error": f"对方版本过低{ver_tag}，请升级至 v1.60 及以上版本后重试",
                    }
                return {**base, "ok": False, "reason": "error", "nodes": [], "error": str(e)}
            except ClusterError as e:
                return {**base, "ok": False, "reason": "error", "nodes": [], "error": str(e)}
            except Exception as e:
                return {**base, "ok": False, "reason": "error", "nodes": [], "error": str(e)[:200]}

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(links))) as pool:
            members = list(pool.map(_one, links))
        dropped_instances = {m["instance"] for m in members if m.get("_dropped") and m.get("instance")}
        sync_meta = {"pruned": 0, "updated": 0}
        try:
            sync_meta = _sync_cluster_client_nodes_from_members(
                members, active_instances=active_instances, dropped_instances=dropped_instances,
                snapshot={l["instance"]: (l["url"], l["key"]) for l in links}
            )
        except Exception as e:
            sys.stderr.write(f"cluster client nodes sync warning: {e}\n")
        for m in members:
            m.pop("_nodes_authoritative", None)
            m.pop("_dropped", None)
            for it in m.get("nodes") or []:
                it.pop("_client", None)
        return (members, sync_meta) if with_sync_meta else members

    def do_cluster_client_node_add(self, s, form):
        """Fetch live client config from a cluster member and add it to this server's client subscription."""
        inst = str(form.get("instance") or "").strip()
        nkey = str(form.get("node_key") or "").strip()
        if not inst or not nkey:
            return self.respond_mutation(s, "缺少集群成员或节点参数", False)
        link = _link_by(load_cluster(), instance=inst)
        if not link:
            return self.respond_mutation(s, "集群成员不存在", False)
        try:
            resp = cluster_call(link, "/api/cluster/inbounds", {}, timeout=8)
        except ClusterRemoteError as e:
            if self._is_legacy_cluster_error(e):
                return self.respond_mutation(s, "对方版本过低，请先将其升级至 v1.61 及以上后再添加节点到客户端配置", False)
            return self.respond_mutation(s, f"获取对方节点配置失败：{e}", False)
        except ClusterError as e:
            return self.respond_mutation(s, f"获取对方节点配置失败：{e}", False)
        member_name = str(resp.get("name") or link.get("name") or "").strip()
        raw_nodes = resp.get("nodes") if isinstance(resp.get("nodes"), list) else []
        target = next((it for it in raw_nodes if isinstance(it, dict) and str(it.get("key") or "") == nkey), None)
        if not target:
            return self.respond_mutation(s, "对方面板上未找到该节点，请刷新后重试", False)
        if target.get("pending_reload") or target.get("pending_delete"):
            return self.respond_mutation(s, "该节点尚未在对方生效，请先在对方面板点「应用配置」后再添加", False)
        raw_cli = target.get("client")
        if link.get("product") == "singgate":
            raw_cli = mixed_client(target)
        if not isinstance(raw_cli, dict) or not raw_cli.get("type") or not raw_cli.get("server"):
            return self.respond_mutation(s, "对方版本过低，请先将其升级至 v1.61 及以上后再添加节点到客户端配置", False)
        node_name = str(target.get("name") or raw_cli.get("name") or "").strip()
        proxy_name = _cluster_client_proxy_name(member_name, node_name)
        clean_cli = {k: v for k, v in raw_cli.items() if k != "skip-cert-verify"}
        clean_cli["name"] = proxy_name
        cid = f"{inst}:{nkey}"
        entry = {
            "id": cid,
            "instance": inst,
            "member_name": member_name,
            "node_key": nkey,
            "node_name": node_name,
            "name": proxy_name,
            "kind": str(target.get("kind") or clean_cli.get("type") or ""),
            "kind_label": str(target.get("kind_label") or KIND_ZH.get(str(target.get("kind") or ""), "")),
            "port": int(target.get("port") or clean_cli.get("port") or 0),
            "client": clean_cli,
            "added_at": int(time.time()),
        }
        with LOCK:
            current = _link_by(load_cluster(), instance=inst)
            stale = not current or current.get("key") != link.get("key") or current.get("url") != link.get("url")
            if not stale:
                cr = load_client_routing()
                cur = [x for x in (cr.get("cluster_nodes") or []) if x.get("id") != cid]
                cur.append(entry)
                save_client_routing(cluster_nodes=cur)
                sync_client_files(live=True)
        if stale:
            return self.respond_mutation(s, "集群状态已改变，请重试", False)
        return self.respond_mutation(s, f"已将「{proxy_name}」添加到本机客户端配置，客户端更新订阅即可生效", True)

    def do_cluster_client_node_remove(self, s, form):
        """Remove a previously added cluster member node from this server's client subscription."""
        cid = str(form.get("id") or "").strip()
        if not cid:
            inst = str(form.get("instance") or "").strip()
            nkey = str(form.get("node_key") or "").strip()
            if inst and nkey:
                cid = f"{inst}:{nkey}"
        if not cid:
            return self.respond_mutation(s, "缺少集群节点标识", False)
        removed_name = ""
        with LOCK:
            cr = load_client_routing()
            cur = cr.get("cluster_nodes") or []
            keep = []
            for x in cur:
                if x.get("id") == cid:
                    removed_name = str(x.get("name") or x.get("node_name") or "")
                else:
                    keep.append(x)
            if len(keep) != len(cur):
                save_client_routing(cluster_nodes=keep)
                sync_client_files(live=True)
        if removed_name:
            return self.respond_mutation(s, f"已从本机客户端配置移出「{removed_name}」", True)
        return self.respond_mutation(s, "已从本机客户端配置移出", True)

    def do_cluster_nodes_ui(self, s):
        members, sync_meta = self.fetch_cluster_member_nodes(with_sync_meta=True)
        payload = {
            "ok": True,
            "members": members,
            "cluster_client_nodes": _format_cluster_client_items(),
            "client_nodes_changed": bool(sync_meta.get("pruned") or sync_meta.get("updated")),
        }
        return self.send(200, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def do_cluster_upgrade(self, form):
        """Peer-authenticated remote upgrade trigger (detached, same as /action/upgrade-self)."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        cmd_bin = CLASHGATE_BIN if os.path.isfile(CLASHGATE_BIN) else "/usr/local/bin/clashgate"
        if not os.path.isfile(cmd_bin):
            return self._cjson(500, {"ok": False, "code": "error", "msg": "未找到 clashgate 管理脚本"})
        already_running = False
        job_err = None
        with LOCK:
            cur = load_upgrade_status()
            if cur.get("state") == "running" and time.time() - float(cur.get("started_at") or 0) < 600:
                already_running = True
            else:
                job_err = start_upgrade_job(cmd_bin)
        if already_running:
            return self._cjson(200, {"ok": True, "running": True, "msg": "升级正在进行中，请稍候"})
        if job_err:
            return self._cjson(500, {"ok": False, "code": "error", "msg": f"升级失败：{job_err}"})
        return self._cjson(200, {"ok": True, "running": True, "msg": "已开始升级，完成后面板会自动重启（约 1 分钟）"})

    def do_cluster_upgrade_member(self, s, form):
        st = load_cluster()
        x = _link_by(st, lid=str(form.get("id") or ""))
        if not x:
            return self.respond_mutation(s, "集群成员不存在", False)
        name = x.get("name", "")
        if x.get("product") == "singgate":
            return self._cjson(422, {"ok": False, "code": "incompatible"})
        ver = str(x.get("version") or "").strip()
        try:
            resp = cluster_call(x, "/api/cluster/upgrade", {}, timeout=20)
        except ClusterRemoteError as e:
            if self._is_legacy_cluster_error(e):
                ver_tag = f"（v{ver}）" if (ver and parse_version_tuple(ver) < parse_version_tuple("1.60")) else ""
                return self.respond_mutation(
                    s, f"「{name}」版本过低{ver_tag}，请先在对方服务器上执行 clashgate update 升至 v1.60 及以上", False
                )
            return self.respond_mutation(s, f"触发「{name}」更新失败：{e}", False)
        except ClusterError as e:
            return self.respond_mutation(s, f"触发「{name}」更新失败：{e}", False)
        return self.respond_mutation(s, f"「{name}」：{resp.get('msg') or '已开始升级'}", True)

    def do_cluster_sso(self, form):
        """Peer-authenticated single-use SSO token issuer for quick-opening this panel."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        try:
            token = cluster_issue_sso_token(link["instance"])
        except ClusterError as e:
            return self._cjson(429, {"ok": False, "code": "rate_limited", "msg": str(e)})
        return self._cjson(200, {"ok": True, "token": token, "ttl": CLUSTER_SSO_TTL})

    def do_cluster_open_member(self, s, form):
        """Request a single-use SSO login URL for a connected cluster member's panel."""
        st = load_cluster()
        x = _link_by(st, lid=str(form.get("id") or ""))
        if not x:
            return self.send(400, json.dumps({"ok": False, "msg": "集群成员不存在"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        name = x.get("name", "")
        try:
            resp = cluster_call(x, "/api/cluster/sso", {}, timeout=15)
        except ClusterRemoteError as e:
            if self._is_legacy_cluster_error(e):
                msg = f"「{name}」版本过低，请先更新对方面板后再快捷打开"
            elif e.code == "bad_token":
                msg = f"「{name}」已退出集群，请直接访问其地址并输入密码登录"
            else:
                msg = f"打开「{name}」面板失败：{e}"
            return self.send(400, json.dumps({"ok": False, "msg": msg}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        except ClusterError as e:
            return self.send(400, json.dumps({"ok": False, "msg": f"打开「{name}」面板失败：{e}"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        token = str(resp.get("token") or "").strip()
        if not token:
            return self.send(400, json.dumps({"ok": False, "msg": f"打开「{name}」面板失败：对方面板返回无效凭证"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        open_url = x["url"].rstrip("/") + "/cluster-login?token=" + quote(token, safe="")
        return self.send(200, json.dumps({"ok": True, "url": open_url}, ensure_ascii=False),
                         "application/json; charset=utf-8")

    def do_cluster_apply_config(self, form):
        """Peer-authenticated config overwrite: requires verifying this panel's own admin password."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        if link.get("product") == "singgate":
            return self._cjson(422, {"ok": False, "code": "incompatible", "msg": "不支持跨面板同步配置"})
        ip = self.login_bucket()
        now = time.time()
        rate_limited = False
        with _SESSION_LOCK:
            recent = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW]
            if recent:
                self.fails[ip] = recent
            else:
                self.fails.pop(ip, None)
            if len(recent) >= LOGIN_MAX_FAILS_PER_IP:
                rate_limited = True
            else:
                disk_cfg = dict(self.cfg)
        if rate_limited:
            return self._cjson(429, {"ok": False, "code": "rate_limited", "msg": "尝试次数过多，请 10 分钟后再试"})
        cfg_file = self.cfg_path or (CS_ROOT + "/panel.json" if os.path.isfile(CS_ROOT + "/panel.json") else "")
        if cfg_file and os.path.isfile(cfg_file):
            try:
                with open(cfg_file) as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    disk_cfg.update(loaded)
                    with _SESSION_LOCK:
                        self.cfg.update(loaded)
            except Exception:
                pass
        pw = form.get("password", "")
        if not pw or not verify_password(pw, disk_cfg.get("password_hash", "")):
            with _SESSION_LOCK:
                self.fails[ip] = [t for t in self.fails.get(ip, []) if now - t < LOGIN_WINDOW] + [now]
            return self._cjson(403, {"ok": False, "code": "bad_password", "msg": "面板密码校验失败"})
        with _SESSION_LOCK:
            self.fails.pop(ip, None)
        try:
            bundle = _decode_sync_bundle(form)
        except ValueError as e:
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": str(e)})
        try:
            res = apply_cluster_sync_bundle(bundle, panel_cfg=self.cfg, cfg_path=self.cfg_path)
        except ValueError as e:
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)})
        return self._cjson(200, res)

    def _call_member_sync_config(self, link: dict, password: str, bundle_gz: str) -> dict:
        name = link.get("name", "")
        base = {"id": link.get("id", ""), "name": name, "url": link.get("url", "")}
        try:
            resp = cluster_call(
                link,
                "/api/cluster/sync-config",
                {"password": password, "bundle_gz": bundle_gz},
                timeout=60,
            )
            return {
                **base,
                "status": "ok",
                "msg": "",
                "port_changes": resp.get("port_changes") or [],
                "warnings": resp.get("warnings") or [],
            }
        except ClusterRemoteError as e:
            if e.code == "bad_password":
                return {**base, "status": "bad_password", "msg": "面板密码校验失败", "port_changes": [], "warnings": []}
            if e.code == "rate_limited":
                return {**base, "status": "rate_limited", "msg": "对方尝试次数过多，请稍后再试", "port_changes": [], "warnings": []}
            if self._is_legacy_cluster_error(e):
                return {**base, "status": "legacy", "msg": "对方版本过低，请先更新对方面板后再同步配置", "port_changes": [], "warnings": []}
            return {**base, "status": "error", "msg": str(e), "port_changes": [], "warnings": []}
        except ClusterError as e:
            return {**base, "status": "error", "msg": str(e), "port_changes": [], "warnings": []}

    def do_cluster_sync_config(self, s, form):
        """Push this panel's configuration to one or more verified cluster members."""
        raw_targets = str(form.get("targets") or "").strip()
        try:
            parsed = json.loads(raw_targets) if raw_targets else []
        except Exception:
            return self.send(400, json.dumps({"ok": False, "msg": "请求参数无效"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        if not isinstance(parsed, list) or not parsed:
            return self.send(400, json.dumps({"ok": False, "msg": "请至少选择一个集群成员"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        st = load_cluster()
        jobs = []
        skipped = False
        seen_ids = set()
        for item in parsed:
            if not isinstance(item, dict):
                continue
            lid = str(item.get("id") or "").strip()
            pw = str(item.get("password") or "")
            if not lid or lid in seen_ids:
                continue
            link = _link_by(st, lid=lid)
            if not link:
                continue
            if link.get("product") == "singgate":
                skipped = True
                continue
            if not pw:
                return self.send(400, json.dumps({"ok": False, "msg": f"请输入「{link.get('name', '')}」的面板密码"}, ensure_ascii=False),
                                 "application/json; charset=utf-8")
            seen_ids.add(lid)
            jobs.append((link, pw))
        if not jobs and skipped:
            return self._cjson(200, {"ok": True, "results": []})
        if not jobs:
            return self.send(400, json.dumps({"ok": False, "msg": "所选集群成员不存在"}, ensure_ascii=False),
                             "application/json; charset=utf-8")

        bundle = build_cluster_sync_bundle()
        bundle_gz = base64.b64encode(gzip.compress(json.dumps(bundle, ensure_ascii=False).encode("utf-8"), 6)).decode("ascii")
        cluster_instance_id()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(6, len(jobs))) as pool:
            results = list(pool.map(lambda j: self._call_member_sync_config(j[0], j[1], bundle_gz), jobs))

        if any(r.get("status") == "ok" for r in results):
            try:
                self.fetch_cluster_member_nodes(with_sync_meta=False)
            except Exception:
                pass

        req_lang = self.lang()
        if req_lang in ("en", "ru", "fa"):
            for r in results:
                if r.get("msg"):
                    r["msg"] = _tr_msg(r["msg"], req_lang)
                if r.get("warnings"):
                    r["warnings"] = [_tr_msg(w, req_lang) for w in r["warnings"]]
                for pc in (r.get("port_changes") or []):
                    if isinstance(pc, dict) and pc.get("reason"):
                        pc["reason"] = _tr_msg(pc["reason"], req_lang)

        return self.send(200, json.dumps({"ok": True, "results": results}, ensure_ascii=False),
                         "application/json; charset=utf-8")

    def do_cluster_expect(self, form):
        """A member vouches for another panel: accept one pairing from it with this ticket."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        joiner, th = str(form.get("from_instance") or ""), str(form.get("ticket_hash") or "")
        if not _INST_RE.fullmatch(joiner) or not re.fullmatch(r"[0-9a-f]{64}", th):
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": "集群请求参数无效"})
        removed_at = load_cluster()["removed"].get(joiner)
        if removed_at:
            try:
                since = float(form.get("since") or 0)
            except ValueError:
                since = 0
            if since <= removed_at:
                return self._cjson(409, {"ok": False, "code": "left", "msg": "这个面板已被移出集群，需要用密码重新添加"})
            with LOCK:   # it was added back to the cluster after we removed it
                st = load_cluster()
                st["removed"].pop(joiner, None)
                save_cluster(st)
        now = time.time()
        with _CLUSTER_TICKETS_LOCK:
            for k in [k for k, v in _CLUSTER_TICKETS.items() if v[1] < now]:
                _CLUSTER_TICKETS.pop(k, None)
            if len(_CLUSTER_TICKETS) >= 64:
                return self._cjson(429, {"ok": False, "code": "rate_limited", "msg": "尝试次数过多，请 10 分钟后再试。"})
            _CLUSTER_TICKETS[th] = (joiner, now + CLUSTER_TICKET_TTL, link["instance"])
        return self._cjson(200, {"ok": True})

    def do_cluster_introduce(self, form):
        """The calling member wants a link with `target`, which we know: get it a ticket from target."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        target = _link_by(load_cluster(), instance=str(form.get("target") or ""))
        if not target:
            return self._cjson(404, {"ok": False, "code": "bad_request", "msg": "集群成员不存在"})
        try:
            ticket = cluster_issue_ticket(target, link)
        except ClusterError as e:
            return self._cjson(502, {"ok": False, "code": "unreachable", "msg": str(e)})
        return self._cjson(200, {"ok": True, "ticket": ticket, "url": target["url"], "name": target.get("name", ""),
                                 "instance": target["instance"]})

    def do_cluster_connect(self, form):
        """A member asks us to link with another member (it already got us a ticket there)."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        target = str(form.get("target_instance") or "")
        if _link_by(load_cluster(), instance=target):
            return self._cjson(200, {"ok": True, "already": True})
        _CLUSTER_BATCH.defer = 1 if form.get("defer") == "1" else 0   # both sides stage; the caller applies
        try:
            url = normalize_panel_url(str(form.get("target_url") or ""))
            cluster_pair(url, {"ticket": str(form.get("ticket") or "")}, expect_instance=target)
        except ClusterError as e:
            return self._cjson(502, {"ok": False, "code": "unreachable", "msg": str(e)})
        finally:
            _CLUSTER_BATCH.defer = 0
        return self._cjson(200, {"ok": True})

    def do_cluster_node(self, form):
        """1.42: a member moved our link to its shared cluster inbound: point our outbound at it."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        if link.get("product") == "singgate":
            return self._cjson(422, {"ok": False, "code": "incompatible"})
        try:
            node = _parse_node(form)
        except ClusterError:
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": "集群请求参数无效"})

        def upd(st):
            x = _link_by(st, instance=link["instance"])
            if x:
                x["out"] = {**(x.get("out") or {}), **node}
        _CLUSTER_BATCH.defer = 1 if form.get("defer") == "1" else 0   # the caller applies when done
        try:
            _cluster_commit(upd)
        except Exception as e:
            sys.stderr.write(f"cluster node update failed: {e}\n")
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        finally:
            _CLUSTER_BATCH.defer = 0
        return self._cjson(200, {"ok": True})

    def do_cluster_apply(self, form):
        """A member finished exchanging links with every panel: make our staged cluster changes live."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        try:
            cluster_apply_staged()
        except Exception as e:
            sys.stderr.write(f"cluster apply failed: {e}\n")
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        return self._cjson(200, {"ok": True})

    def do_cluster_forget(self, form):
        """A member removed `target` from the cluster: drop our link with it and tell it (best effort)."""
        link, err = self._cluster_link_auth(form)
        if not link:
            return err
        target = str(form.get("target") or "")
        if not _INST_RE.fullmatch(target) or target == cluster_instance_id():
            return self._cjson(400, {"ok": False, "code": "bad_request", "msg": "集群请求参数无效"})
        gone = _link_by(load_cluster(), instance=target)
        try:
            _drop_links({target}, tombstone=True)
        except Exception as e:
            return self._cjson(500, {"ok": False, "code": "apply_failed", "msg": str(e)[:300]})
        if gone:
            try:
                cluster_call(gone, "/api/cluster/leave", {"all": "1"}, timeout=20)
            except ClusterError:
                pass
        return self._cjson(200, {"ok": True})

    # -- cluster: this panel's own page (session + CSRF)
    @staticmethod
    def _run_cluster_job(job) -> tuple:
        try:
            res = job()
            if len(res) == 3:
                return res
            return res[0], res[1], ""
        except ClusterCancelled:
            return "检查已中断，正在退出集群", False, ""
        except (ClusterError, ValueError) as e:
            return str(e), False, ""
        except Exception as e:   # never drop the connection on an unexpected error
            sys.stderr.write(f"cluster job failed: {e!r}\n")
            return f"集群操作失败：{e}", False, ""

    _PREEMPTABLE = ("sync", "retry")   # check / retry give way to leave cluster (1.44)

    def _cluster_job(self, s, job, form=None, kind=""):
        """Run a cluster operation. With async=1 (the page) it runs in a background thread and the page
        polls /api/cluster-task-status for the current step: adding a panel waits for both cores to
        reload and can take a minute, longer than a request should hang.
        1.44: leave cluster does not wait for a running check / retry: it tells that one to stop (_CLUSTER_CANCEL,
        honoured at its next step) and leaves at once; the check releases the lock when it stops."""
        locked = _CLUSTER_OP_LOCK.acquire(blocking=False)
        if not locked and _WATCH["on"]:
            # 1.49: the background check gives way: it stops before its next member (at most one
            # status call, 15 s), then this job runs as usual
            _CLUSTER_CANCEL.set()
            locked = _CLUSTER_OP_LOCK.acquire(timeout=40)
            _CLUSTER_CANCEL.clear()
        if not locked:
            with _CLUSTER_TASK_LOCK:
                busy_kind = _CLUSTER_TASK["kind"] if _CLUSTER_TASK["running"] else ""
            if kind != "leave" or busy_kind not in self._PREEMPTABLE:
                return self.respond_mutation(s, "另一个集群操作正在进行，请稍候再试", False)
            _CLUSTER_CANCEL.set()
            sys.stderr.write(f"cluster: {busy_kind} interrupted by leave\n")
        else:
            _CLUSTER_CANCEL.clear()
        cancellable = kind in self._PREEMPTABLE

        def run():
            _CLUSTER_BATCH.cancellable = cancellable
            try:
                return self._run_cluster_job(job)
            finally:
                _CLUSTER_BATCH.cancellable = False
                if cancellable:
                    _CLUSTER_CANCEL.clear()
                if locked:
                    _CLUSTER_OP_LOCK.release()

        if not ((form or {}).get("async") == "1" and self.is_ajax()):
            msg, ok, detail = run()
            return self.respond_mutation(s, msg, ok, detail)
        with _CLUSTER_TASK_LOCK:
            _CLUSTER_TASK.update(id=_CLUSTER_TASK["id"] + 1, running=True, kind=kind, quiet=kind == "sync" and form.get("quiet") == "1",
                                 owner=s.get("csrf"), ok=None, msg="", detail="", stage="",
                                 started_at=time.time(), finished_at=0.0)
            task_id = _CLUSTER_TASK["id"]

        def worker():
            msg, ok, detail = "集群操作失败", False, ""
            try:
                msg, ok, detail = run()
            finally:
                with _CLUSTER_TASK_LOCK:
                    if _CLUSTER_TASK["id"] == task_id:   # an interrupted check does not overwrite the leave
                        _CLUSTER_TASK.update(running=False, ok=ok, msg=msg, detail=detail, stage="", finished_at=time.time())

        threading.Thread(target=worker, name=f"cluster-{kind or 'task'}", daemon=True).start()
        return self.send(200, json.dumps({"ok": True, "running": True, "id": task_id}), "application/json; charset=utf-8")

    def cluster_task_status(self, s):
        with _CLUSTER_TASK_LOCK:
            t = dict(_CLUSTER_TASK)
        # A deploy result can contain the generated panel password.
        if t["kind"] == "deploy" and (t.get("owner") != s.get("csrf") or
                                     (not t["running"] and time.time() - t["finished_at"] > 600)):
            return self.send(200, json.dumps({"running": False, "done": False, "id": t["id"]}), "application/json; charset=utf-8")
        if t["running"]:
            payload = {"ok": True, "running": True, "quiet": t.get("quiet", False), "id": t["id"], "kind": t["kind"], "stage": self.tr(t["stage"]) if t["stage"] else "",
                       "elapsed": int(time.time() - t["started_at"])}
        else:
            payload = {"ok": t["ok"] is not False, "running": False, "done": t["ok"] is not None, "id": t["id"], "kind": t["kind"],
                       "msg": t["msg"], "detail": t.get("detail") or "", "state": self.build_client_state(s)}
        return self.send(200, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def do_cluster_deploy(self, s, form):
        """Deploy ClashGate onto a fresh VPS over SSH and join it into the cluster."""
        opts = {
            "host": form.get("host", ""),
            "ssh_port": form.get("ssh_port", "22"),
            "ssh_user": form.get("ssh_user", "root"),
            "auth_type": form.get("auth_type", "password"),
            "ssh_password": form.get("ssh_password", ""),
            "ssh_key": form.get("ssh_key", ""),
            "cert_mode": form.get("cert_mode", "ip"),
            "domain": form.get("domain", ""),
            "cf_token": form.get("cf_token", ""),
            "use_local_cf_token": form.get("use_local_cf_token") == "1",
            "auto_dns": form.get("auto_dns", "1") != "0",
            "copy_config": form.get("copy_config", "1") != "0",
            "node_name": form.get("node_name", ""),
        }
        req_lang = self.lang()
        cli_lang = req_lang if req_lang in ("zh", "en", "ru") else "zh"

        def job():
            return cluster_deploy_remote(opts, lang=cli_lang)
        return self._cluster_job(s, job, form, "deploy")

    def do_cluster_add(self, s, form):
        def job():
            base = normalize_panel_url(form.get("url", ""))
            pw = str(form.get("password") or "")
            if not pw:
                raise ClusterError("请填写对方面板密码")
            with cluster_batch() as b:   # exchange with every panel first, then each applies once
                link, _ = cluster_pair(base, {"password": pw})
                rep = cluster_sync()
            if link["name"] in b.failed:
                return f"「{link['name']}」没能让新配置生效，已撤销这次互联，请稍后重试", False
            msg = f"已和「{link['name']}」双向互联，双方都已把对方写入服务端出站并立即生效"
            extra = "；".join(x for x in (cluster_report_text(rep), cluster_batch_text(b)) if x)
            return (f"{msg}；{extra}" if extra else msg), True
        return self._cluster_job(s, job, form, "add")

    def do_cluster_sync(self, s, form=None):
        def job():
            # Reconcile even if the last member left while this panel was offline.
            refresh_cluster_fragments()
            _prune_cluster_client_nodes(keep_instances={l["instance"] for l in load_cluster()["links"]})
            if not load_cluster()["links"]:
                with LOCK:   # no members: nothing can be waiting either (load_cluster already drops them)
                    save_cluster(load_cluster())
                return "集群里还没有其他面板", True
            with cluster_batch() as b:
                rep = cluster_sync()
            text = "；".join(x for x in (cluster_report_text(rep), cluster_batch_text(b)) if x)
            return text or "集群成员都在线，互联完整", True
        return self._cluster_job(s, job, form, "sync")

    def do_cluster_retry(self, s, form):
        """Retry on a member that failed: ask it again now; when it answers, sync fills in what is missing."""
        def job():
            st = load_cluster()
            x = _link_by(st, lid=str(form.get("id") or ""))
            if not x:
                return "集群成员不存在", False
            name = x.get("name", "")
            cluster_stage(f"正在检查「{name}」")
            try:
                cluster_call(x, "/api/cluster/status", {"name": local_node_name(), "url": local_cluster_url(), "version": VERSION},
                             timeout=20)
            except ClusterRemoteError as e:
                if e.code != "bad_token":
                    _update_link(x["instance"], ok=False, error=str(e))
                    return f"「{name}」仍然连接失败：{e}", False
            except ClusterError as e:
                _update_link(x["instance"], ok=False, error=str(e))
                return f"「{name}」仍然连接失败：{e}", False
            # it answered (or says it removed us): a full check updates everything with one reload per panel
            with cluster_batch() as b:
                rep = cluster_sync()
            if not _link_by(load_cluster(), instance=x["instance"]):
                return f"「{name}」已把本机移出集群，本机这边也已删除", True
            extra = "；".join(t for t in (cluster_report_text({**rep, "offline": [n for n in rep["offline"] if n != name]}),
                                           cluster_batch_text(b)) if t)
            msg = f"已重新连上「{name}」"
            return (f"{msg}；{extra}" if extra else msg), True
        return self._cluster_job(s, job, form, "retry")

    def do_cluster_remove(self, s, form):
        def job():
            st = load_cluster()
            x = _link_by(st, lid=str(form.get("id") or ""))
            if not x:
                return "集群成员不存在", False
            others = [l for l in st["links"] if l["instance"] != x["instance"]]
            cluster_stage("本机正在删除互联")
            _drop_links({x["instance"]}, tombstone=True)
            missed = []
            for y in others:
                cluster_stage(f"正在通知「{y.get('name', '')}」")
                try:
                    cluster_call(y, "/api/cluster/forget", {"target": x["instance"]}, timeout=40)
                except ClusterError:
                    missed.append(y.get("name", ""))
            cluster_stage(f"正在通知「{x.get('name', '')}」")
            try:
                cluster_call(x, "/api/cluster/leave", {"all": "1"}, timeout=30)
            except ClusterError:
                missed.append(x.get("name", ""))
            name = x.get("name", "")
            if missed:
                return f"已把「{name}」移出集群；「{'、'.join(missed)}」暂时连接失败，恢复后在任意成员上点「检查」会自动清理", True
            return f"已把「{name}」移出集群，所有成员上和它的互联都已删除", True
        return self._cluster_job(s, job, form, "remove")

    def do_cluster_dismiss(self, s, form):
        """Hide a pending-link entry. Nothing changes on any panel; the next check tries that panel again."""
        pid = str(form.get("id") or "")
        with LOCK:
            st = load_cluster()
            hit = [p for p in st["pending"] if cluster_pending_id(p) == pid]
            if hit:
                st["pending"] = [p for p in st["pending"] if cluster_pending_id(p) != pid]
                save_cluster(st)
        if not hit:
            return self.respond_mutation(s, "这条等待互联的记录已经不在了", True)
        return self.respond_mutation(s, f"已忽略「{hit[0].get('name', '')}」；下次点「检查」时会再试着和它互联", True)

    def do_cluster_leave_ui(self, s, form=None):
        def job():
            # This panel's config first; the members are told in the background (1.41)
            n, _ = cluster_leave_all(background=True)
            if not n:
                return "本机不在集群里", True
            return "本机已退出集群，正在后台通知其他成员", True
        return self._cluster_job(s, job, form, "leave")
