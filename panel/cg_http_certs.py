"""HTTPS certificate and backup/restore HTTP routes mixin for Panel."""
import base64
import json
import os
import sys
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
            return self.do_cert_token(s, form)   # 1.47: same mode, new token: no new certificate

        def job():
            env_run = certctl_env()
            env_run["CS_CERT_MODE_OVERRIDE"] = mode
            if mode == "dns":
                env_run["CS_CF_TOKEN_OVERRIDE"] = raw_token
            # Do not mutate clashgate.env until reissue succeeds, so clashgate-cert.timer
            # cannot observe an uncommitted mode/token mid-switch.
            rc, out = run([resolve_certctl_path(), "reissue"], timeout=180, env=env_run)
            for tok in (raw_token, prev_token):
                if tok:
                    out = out.replace(tok, "***")
            with LOCK:
                if rc != 0:
                    return False, cert_failure_message(out, mode, domain), raw_detail(out)
                write_env_var("CERT_MODE", mode)
                if mode == "dns":
                    write_env_var("CF_TOKEN", raw_token)
                if prev_mode == "manual":
                    enable_cert_renew_timer()
            return True, "已切换并重新生成证书。", ""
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
        with LOCK:
            env = read_env()
            prev_mode = (env.get("CERT_MODE") or "port").strip()
            lock_fd = cert_task_lock()
            if lock_fd is False:
                return self.respond_mutation(s, "另一个证书任务正在运行，请稍后再试", False)
            try:
                try:
                    info = check_manual_cert(cert_dir, env.get("DOMAIN", ""))
                    install_manual_cert(cert_dir, info["crt"], info["key"])
                except ManualCertError as e:
                    return self.respond_mutation(s, str(e), False)
                try:
                    os.remove(CERT_FAILED)   # 1.47: an ACME failure does not concern a manual certificate
                except FileNotFoundError:
                    pass
                if prev_mode != "manual":
                    write_env_var("CERT_MODE", "manual")
                    # Manual certificates are never renewed by acme.sh; stop the daily job.
                    run([SYSTEMCTL, "disable", "--now", "clashgate-cert.timer"], timeout=30)
            finally:
                if lock_fd is not None:
                    os.close(lock_fd)
            # The panel reloads its certificate when the files change; Mihomo needs a restart.
            restart_mihomo_for_cert()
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
