"""HTTPS certificate and backup/restore HTTP routes mixin for Panel."""
import base64
import json
import os
import sys
import re
from pathlib import Path
import threading
import time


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


_CERT_TASK = {"running": False, "ok": None, "msg": "", "detail": "", "started_at": 0.0, "finished_at": 0.0}
_CERT_TASK_LOCK = threading.Lock()


class CertRoutesMixin:
    # Certificate jobs (renew / switch mode) can take up to 3 minutes (ACME, DNS propagation).
    # They run without the panel LOCK (certctl serializes itself with its flock), one at a time,
    # and with `async=1` in a background thread the browser polls (/api/cert-task-status).
    def _cert_job(self, s, form, job):
        if form.get("async") == "1" and self.is_ajax():
            with _CERT_TASK_LOCK:
                if _CERT_TASK["running"]:
                    return self.respond_mutation(s, "另一个证书任务正在运行，请稍后再试", False)
                task_id = time.time_ns()
                _CERT_TASK.update(id=str(task_id), running=True, ok=None, msg="", detail="", started_at=time.time(), finished_at=0.0)

            def worker():
                try:
                    ok, msg, detail = job()
                except Exception as e:
                    ok, msg, detail = False, f"证书任务失败：{e}", ""
                with _CERT_TASK_LOCK:
                    _CERT_TASK.update(running=False, ok=ok, msg=msg, detail=detail, finished_at=time.time())

            threading.Thread(target=worker, name="cert-task", daemon=True).start()
            return self.send(200, json.dumps({"ok": True, "running": True, "id": str(task_id)}), "application/json; charset=utf-8")
        with _CERT_TASK_LOCK:
            if _CERT_TASK["running"]:
                return self.respond_mutation(s, "另一个证书任务正在运行，请稍后再试", False)
            _CERT_TASK["running"] = True
        try:
            ok, msg, detail = job()
        finally:
            with _CERT_TASK_LOCK:
                _CERT_TASK["running"] = False
        return self.respond_mutation(s, msg, ok, detail=detail)

    def cert_task_status(self, s):
        with _CERT_TASK_LOCK:
            t = dict(_CERT_TASK)
        if t["running"]:
            payload = {"ok": True, "running": True, "elapsed": int(time.time() - t["started_at"])}
        else:
            state = self.build_client_state(s)
            payload = {"ok": t["ok"] is not False, "running": False, "done": t["ok"] is not None,
                       "msg": t["msg"], "detail": t["detail"], "state": state}
        payload["id"] = t.get("id")
        return self.send(200, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def do_cert_select(self, s, form):
        import cg_manual as manual
        import tempfile
        from cg_cluster import announce_addresses

        def error(msg):
            return self.send(200, json.dumps(dict(ok=False, msg=msg)), "application/json; charset=utf-8")

        mode = form.get('cert_mode')
        if mode not in ('manual', 'port', 'dns', 'ip'):
            return error('设置项无效')
        if load_pending_reload()["items"]:
            return error('面板里有尚未应用的修改，请先在面板点「应用配置」或「丢弃草稿」后再更换域名')
        env = read_env()
        current = env.get('DOMAIN', '').removeprefix('*.')
        server = env.get('SERVER_IP', '')
        host = form.get('host', '').strip().lower().strip('[]')
        token = (form.get('cf_token', '').strip() or env.get('CF_TOKEN', '').strip()) if mode == 'dns' else ''
        if mode == 'dns' and (not token or re.search(r'[\s"\'`$\\]', token)):
            return error('请检查 Cloudflare API Token')
        pair = None
        if mode == 'manual':
            src = {}
            if form.get('cert_dir', '').strip():
                try:
                    c_path, k_path = manual._resolve_dir(form.get('cert_dir', ''), CS_ROOT)
                except ValueError as exc:
                    return error(str(exc))
                src = dict(cert=c_path, key=k_path)
            elif form.get('source') == 'external':
                src = dict(cert=form.get('cert_file', ''), key=form.get('key_file', ''))
            try:
                pair = manual.Pair(CS_ROOT, src, form.get('chain', '').encode(), form.get('key', '').encode(), current, server)
            except ValueError as exc:
                return error(str(exc))
            if form.get('preview') == '1':
                return self.send(200, json.dumps(dict(ok=True, **pair.choices())), "application/json; charset=utf-8")
            if pair.fingerprint != form.get('fingerprint'):
                return error('证书已变化，请重新识别')
            if not pair.covers(host):
                return error('请输入证书覆盖的具体域名或本机 IP')
        elif mode == 'ip':
            host = manual.ip(server)
            if not host:
                return error('无法识别本机公网 IP')
        elif not manual.domain(host.removeprefix('*.') if mode == 'dns' else host):
            return error('请填写有效域名')

        lang = self.lang()

        def job():
            with tempfile.TemporaryDirectory(prefix='cg-cert-') as folder:
                child = dict(os.environ, CS_PANEL_CERT='1', CLASHGATE_LANG='zh')
                if token:
                    child['CS_PANEL_TOKEN'] = token
                if pair:
                    pair.stage(folder)
                    child['CS_PANEL_STAGE'] = folder
                with LOCK:
                    if read_env().get('DOMAIN') != env.get('DOMAIN'):
                        return False, '面板地址已变化，请刷新页面', ''
                rc, out = run(['bash', CLASHGATE_BIN, 'cert', host, '--cert-mode', mode], timeout=240, env=child)
                if rc:
                    for secret in (token, env.get('CF_TOKEN'), env.get('MIHOMO_SECRET')):
                        if secret:
                            out = out.replace(secret, '***')
                    clean = re.sub(r'\x1b\[[0-9;]*m', '', out)
                    if '80 端口已' in clean or '80 端口被占用' in clean:
                        return False, 'TCP 80 已被占用，请释放端口或使用域名和 DNS API。', ''
                    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
                    msg_line = next((ln for ln in lines if ln.startswith(('错误：', 'Error:'))), None)
                    if msg_line is None:
                        msg_line = next((ln for ln in reversed(lines) if not ln.startswith('LISTEN ') and 'users:((' not in ln), '请检查服务器配置')
                    msg_line = msg_line.removeprefix('错误：').removeprefix('Error:').strip()
                    prefix = _tr_msg('证书更换失败。', lang)
                    body = _tr_msg(msg_line, lang)[:300]
                    return False, prefix + body, ''
            if host != env.get('DOMAIN'):
                announce_addresses()
            return True, _tr_msg('证书已更新。', lang) + panel_base_url(read_env(), self.cfg), ''
        return self._cert_job(s, form, job)

    def do_cert_action(self, s, form=None):
        def job():
            env = read_env()
            mode = (env.get("CERT_MODE") or "port").strip()
            domain = env.get("DOMAIN", "")
            rc, out = run([resolve_certctl_path(), "renew"], timeout=180, env=certctl_env())
            tok = env.get("CF_TOKEN", "")
            if tok:
                out = out.replace(tok, "***")
            if rc == 0:
                return True, "证书检查 / 续期完成。", ""
            return False, cert_failure_message(out, mode, domain), raw_detail(out)
        return self._cert_job(s, form or {}, job)

    def do_cert_mode(self, s, form):
        from cg_cert import is_ip_addr
        mode = (form.get("cert_mode") or "dns").strip()
        if mode not in ("dns", "port", "manual"):
            return self.respond_mutation(s, "不支持的证书模式", False)
        if mode == "manual":
            return self.do_cert_manual(s)
        env = read_env()
        domain = env.get("DOMAIN", "")
        if mode == "dns" and is_ip_addr(domain):
            return self.respond_mutation(s, "IP 证书不支持 Cloudflare DNS 模式，请使用端口模式或手动证书", False)
        if mode == "port" and domain.startswith("*."):
            return self.respond_mutation(s, "端口模式请填写具体域名（如 jp.example.com，不支持通配符）", False)
        raw_token = (form.get("cf_token") if "cf_token" in form else form.get("token", "")).strip()
        if mode == "dns":
            if not raw_token:
                return self.respond_mutation(s, "请输入 Cloudflare API Token", False)
            if re.search(r'[\s"\'`$\\]', raw_token):
                return self.respond_mutation(s, "API Token 不能包含空格或引号", False)
        prev_mode = (env.get("CERT_MODE") or "port").strip()
        prev_token = env.get("CF_TOKEN", "")
        if mode == prev_mode and (mode != "dns" or raw_token == prev_token):
            return self.respond_mutation(s, "未切换证书模式，未重新生成证书。", False)
        if mode == "dns" and prev_mode == "dns":
            return self.do_cert_token(s, {**form, "cf_token": raw_token})   # 1.47: same mode, new token: no new certificate

        def job():
            lock_fd = cert_task_lock(30.0)
            if lock_fd is False:
                return False, "另一个证书任务正在运行，请稍后再试", ""
            try:
                if mode == "port":
                    sync_ufw(set(), {"80/tcp"})
                env_run = certctl_env()
                env_run["CS_CERT_MODE_OVERRIDE"] = mode
                if lock_fd is not None:
                    env_run["CS_CERT_LOCKED"] = "1"
                if mode == "dns":
                    env_run["CS_CF_TOKEN_OVERRIDE"] = raw_token
                # Do not mutate clashgate.env until reissue succeeds, so clashgate-cert.timer
                # cannot observe an uncommitted mode/token mid-switch.
                rc, out = run([resolve_certctl_path(), "reissue"], timeout=180, env=env_run)
                for tok in (raw_token, prev_token):
                    if tok:
                        out = out.replace(tok, "***")
                need_enable_timer = False
                with LOCK:
                    if rc != 0:
                        return False, cert_failure_message(out, mode, domain), raw_detail(out)
                    write_env_var("CERT_MODE", mode)
                    if mode == "dns":
                        write_env_var("CF_TOKEN", raw_token)
                    if prev_mode == "manual":
                        for name in ('source.json', 'sync-error'):
                            (Path(CS_ROOT)/'certs'/name).unlink(missing_ok=True)
                        need_enable_timer = True
                if need_enable_timer:
                    enable_cert_renew_timer()
                return True, "已切换并重新生成证书。", ""
            finally:
                if lock_fd is not None:
                    os.close(lock_fd)
        return self._cert_job(s, form, job)

    def do_cert_token(self, s, form):
        """1.47: replace the Cloudflare API Token of DNS mode without asking Let's Encrypt for a new
        certificate. The token is checked against Cloudflare first (it must see the domain's zone);
        the next renewal, or manual issue/renew, uses it."""
        tok = (form.get("cf_token") or "").strip()
        if not tok:
            return self.respond_mutation(s, "请输入 Cloudflare API Token", False)
        if re.search(r'[\s"\'`$\\]', tok):
            return self.respond_mutation(s, "API Token 不能包含空格或引号", False)
        env = read_env()
        from cg_cert import is_ip_addr
        if is_ip_addr(env.get("DOMAIN", "")):
            return self.respond_mutation(s, "IP 证书不支持 Cloudflare DNS 模式，请使用端口模式或手动证书", False)
        if (env.get("CERT_MODE") or "port").strip() != "dns":
            return self.respond_mutation(s, "当前不是 Cloudflare DNS 模式，请用「切换并重新生成证书」", False)
        if tok == env.get("CF_TOKEN", ""):
            return self.respond_mutation(s, "Cloudflare API Token 没有变化", False)
        why = cf_token_check(tok, env.get("DOMAIN", ""))   # a network round trip: outside LOCK
        if why:
            return self.respond_mutation(s, f"更新 Cloudflare API Token 失败：{why}", False)
        with LOCK:
            write_env_var("CF_TOKEN", tok)
        if cert_failure_state(env):
            return self.respond_mutation(s, "已更新 Cloudflare API Token，没有重新申请证书。上次申请证书失败了，可以点「立即申请 / 续期」用新 Token 重试。", True)
        return self.respond_mutation(s, "已更新 Cloudflare API Token，没有重新申请证书，之后的自动续期会使用新 Token。", True)

    def do_cert_manual(self, s):
        """Switch to (or re-check) the manual certificate placed in /etc/clashgate/certs/."""
        cert_dir = CS_ROOT + "/certs"
        with _CERT_TASK_LOCK:
            if _CERT_TASK["running"]:
                return self.respond_mutation(s, "另一个证书任务正在运行，请稍后再试", False)
            _CERT_TASK["running"] = True
        lock_fd = None
        err_msg = None
        info = None
        prev_mode = "port"
        try:
            lock_fd = cert_task_lock()
            if lock_fd is False:
                err_msg = "另一个证书任务正在运行，请稍后再试"
            else:
                env = read_env()
                prev_mode = (env.get("CERT_MODE") or "port").strip()
                try:
                    info = check_manual_cert(cert_dir, env.get("DOMAIN", ""))
                except ManualCertError as e:
                    err_msg = str(e)
                if err_msg is None:
                    with LOCK:
                        env = read_env()
                        prev_mode = (env.get("CERT_MODE") or "port").strip()
                        try:
                            install_manual_cert(cert_dir, info["crt"], info["key"])
                        except ManualCertError as e:
                            err_msg = str(e)
                        else:
                            try:
                                os.remove(CERT_FAILED)   # 1.47: an ACME failure does not concern a manual certificate
                            except FileNotFoundError:
                                pass
                            for name in ('source.json', 'sync-error'):
                                (Path(cert_dir) / name).unlink(missing_ok=True)
                            if prev_mode != "manual":
                                write_env_var("CERT_MODE", "manual")
                    if err_msg is None:
                        if prev_mode != "manual":
                            # Manual certificates are never renewed by acme.sh; stop the daily job.
                            run([SYSTEMCTL, "disable", "--now", "clashgate-cert.timer"], timeout=30)
                        # The panel reloads its certificate when the files change; Mihomo needs a restart.
                        restart_mihomo_for_cert()
        finally:
            if lock_fd is not None and lock_fd is not False:
                os.close(lock_fd)
            with _CERT_TASK_LOCK:
                _CERT_TASK["running"] = False
        if err_msg is not None:
            return self.respond_mutation(s, err_msg, False)
        days = info["days"] if info["days"] is not None else "—"
        if prev_mode == "manual":
            msg = "手动证书校验通过，已重新加载（颁发者：{}，到期：{}，剩余 {} 天）"
        else:
            msg = "已切换为手动证书（颁发者：{}，到期：{}，剩余 {} 天）"
        return self.respond_mutation(s, msg.format(info["issuer"], info["expires"], days), True)

    # -- backup & restore (.tar.gz)
    def do_backup_export(self, s):
        try:
            data, filename = export_backup_tar()
        except Exception as e:
            return self.send(500, json.dumps({"ok": False, "msg": f"导出备份失败：{e}"}, ensure_ascii=False),
                             "application/json; charset=utf-8")
        return self.send(200, data, "application/gzip", {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })

    def do_backup_restore(self, s, form):
        raw_b64 = (form.get("data") or "").strip()
        if not raw_b64:
            return self.respond_mutation(s, "请先选择备份文件", False)
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return self.respond_mutation(s, "备份文件内容无效（Base64 解码失败）", False)
        try:
            res = restore_backup_tar(raw_bytes)
        except ValueError as e:
            return self.respond_mutation(s, str(e), False)
        except Exception as e:
            return self.respond_mutation(s, f"恢复备份失败：{e}", False)
        if res.get("panel_json_restored") and self.cfg_path and os.path.isfile(self.cfg_path):
            try:
                with open(self.cfg_path) as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    with _SESSION_LOCK:
                        self.cfg.update(d)
            except Exception:
                pass
        return self.respond_mutation(s, f"已恢复 {res['restored']} 个配置项并重启核心", True)


def sync_manual_source():
    """Only refresh the current identity. Never let an unattended rotation change the URL."""
    import grp
    from pathlib import Path
    import cg_manual as manual
    from cg_config import _restart_mihomo_for_cert_status
    dest = Path(CS_ROOT) / 'certs'
    error = dest / 'sync-error'
    try:
        env = read_env()
        src = manual.source(CS_ROOT)
        if env.get('CERT_MODE') != 'manual' or not src:
            return
        host = env['DOMAIN'].removeprefix('*.')
        pair = manual.Pair(CS_ROOT, src, None, None, host, env.get('SERVER_IP', ''))
        if not pair.covers(host):
            raise ValueError('外部证书不再覆盖当前面板地址')
        files = (dest / 'fullchain.pem', dest / 'privkey.pem')
        new = (pair.chain, pair.key)
        old_snap = tuple(p.read_bytes() if p.exists() else None for p in files)
        if old_snap == new:
            error.unlink(missing_ok=True)
            return
        # Acquire cert_task_lock before LOCK (canonical lock order) and keep systemctl I/O outside LOCK.
        fd = cert_task_lock(0)
        if fd is False:
            return
        try:
            running = run([SYSTEMCTL, 'is-active', '--quiet', 'mihomo'])[0] == 0
            try:
                group = grp.getgrnam('mihomo').gr_gid if hasattr(os, 'geteuid') and os.geteuid() == 0 else None
            except KeyError:
                group = None
            wrote = False
            old = (None, None)
            with LOCK:
                cur_env = read_env()
                if (cur_env.get('CERT_MODE') != 'manual' or manual.source(CS_ROOT) != src
                        or cur_env.get('DOMAIN', '').removeprefix('*.') != host):
                    return
                old = tuple(p.read_bytes() if p.exists() else None for p in files)
                if old != new:
                    # Write privkey.pem before fullchain.pem to match certctl/manual conventions.
                    for p, data in reversed(list(zip(files, new))):
                        manual.atomic(p, data, group)
                    wrote = True
            if wrote and running and _restart_mihomo_for_cert_status() == "failed":
                with LOCK:
                    for p, data in reversed(list(zip(files, old))):
                        if data is None:
                            p.unlink(missing_ok=True)
                        else:
                            manual.atomic(p, data, group)
                _restart_mihomo_for_cert_status()
                raise ValueError('Mihomo 加载外部证书失败')
            error.unlink(missing_ok=True)
        finally:
            if fd is not None:
                os.close(fd)
    except Exception as exc:
        msg = str(exc) if isinstance(exc, ValueError) else '无法读取或应用外部证书'
        manual.atomic(error, msg.encode())


def start_manual_watch(initial_delay=False):
    def watch():
        if initial_delay:
            time.sleep(6 * 3600)
        while True:
            try:
                sync_manual_source()
            except Exception as exc:
                sys.stderr.write('manual certificate sync: ' + type(exc).__name__ + '\n')
            time.sleep(6 * 3600)
    threading.Thread(target=watch, name='manual-cert-sync', daemon=True).start()
