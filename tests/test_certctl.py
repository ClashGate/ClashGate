"""Offline certificate regressions: real certctl control flow, fake ACME client, no CA requests."""
import os
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEPLOY_SETUP = r'''
cat > "$work/bin/install" <<'SH'
#!/usr/bin/env bash
if [[ ${FAIL_KEY_COPY:-0} == 1 && ${!#} == */.deploy.*/privkey.pem ]]; then exit 1; fi
args=()
while (($#)); do
  case "$1" in
    -o|-g) shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done
exec /usr/bin/install "${args[@]}"
SH
printf '#!/usr/bin/env bash\nexit 0\n' > "$work/bin/systemctl"
chmod +x "$work/bin/install" "$work/bin/systemctl"
export PATH="$work/bin:$PATH" CLASHGATE_LANG=en CS_NO_RESTART_MIHOMO=1

mkdir -p "$cs/acme.sh/live"
new_pair() {
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 \
  -subj "/CN=example.test" -addext "subjectAltName=DNS:example.test" \
  -keyout "$cs/acme.sh/live/privkey.pem" -out "$cs/acme.sh/live/fullchain.pem" >/dev/null 2>&1
}
new_pair
'''

SETUP = r'''
set -euo pipefail
repo=$PWD
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export CLASHGATE_ROOT=$work
cs=$work/etc/clashgate
mkdir -p "$cs/scripts/lib" "$cs/acme.sh" "$work/bin"
cp "$repo/scripts/lib/"{acme.sh,i18n.sh,i18n.en.tsv,i18n.ru.tsv} "$cs/scripts/lib/"
for f in "$cs/scripts/lib/"*; do sed -i 's/\r$//' "$f"; done
sed "s|^LOCK_FILE=.*|LOCK_FILE=$work/cert.lock|" "$repo/scripts/certctl.sh" > "$cs/scripts/certctl.sh"
printf 'DOMAIN="%s"\nSERVER_IP="%s"\nTLS="production"\nCERT_MODE="%s"\nCF_TOKEN="test-token-private"\nCS_DNS_HOOK="dns_test"\n' "${TEST_DOMAIN:-example.test}" "${TEST_SERVER_IP:-}" "$TEST_MODE" > "$cs/clashgate.env"
export CLASHGATE_LANG=en ACME_ARGS=$work/acme.args
cat > "$cs/acme.sh/acme.sh" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$ACME_ARGS"
if [[ " $* " == *' --cron '* ]]; then exit "${FAKE_CRON_RC:-0}"; fi
if [[ " $* " == *' --issue '* && -n ${FAKE_ISSUE_RC:-} ]]; then exit "$FAKE_ISSUE_RC"; fi
echo '--keylength ec-256 is no longer recommended, please use ec-384 instead.'
echo "Add '--force' if you really want to use ec-256."
echo 'token=test-token-private'
exit 17
SH
printf '#!/usr/bin/env bash\nexit 0\n' > "$work/bin/ss"
# This test is about ACME arguments, not cross-process locking; Git Bash has no flock.
cp "$work/bin/ss" "$work/bin/flock"
chmod +x "$cs/scripts/certctl.sh" "$cs/acme.sh/acme.sh" "$work/bin/ss" "$work/bin/flock"
export PATH="$work/bin:$PATH"
if [[ $TEST_ACTION == renew || $TEST_ACTION == changed ]]; then
  mkdir -p "$cs/acme.sh/example.test_ecc"
  api=https://acme-v02.api.letsencrypt.org/directory
  [[ $TEST_ACTION != changed ]] || api=https://other-ca.test/directory
  printf "Le_API='%s'\nLe_Webroot='no'\nLe_CertCreateTime='123'\nLe_Keylength='ec-256'\n" "$api" > "$cs/acme.sh/example.test_ecc/example.test.conf"
  touch "$cs/acme.sh/example.test_ecc/fullchain.cer"
fi
'''
RUN = r'''
action=$TEST_ACTION
if [[ $action == attempts ]]; then
  for attempt in 1 2 3 4; do
    rm -f "$ACME_ARGS"
    bash "$cs/scripts/certctl.sh" auto > "$work/out" 2>&1 || true
    if [[ -f $ACME_ARGS ]]; then echo "REQUEST $attempt"; fi
    sed -i '1s/.*/1/' "$cs/cert-failed"
  done
  action=renew
fi
[[ $action != changed ]] || action=issue
rc=0
bash "$cs/scripts/certctl.sh" "$action" > "$work/out" 2>&1 || rc=$?
cat "$work/out"
echo "RESULT=$rc"
echo 'ARGS:'
[[ -f $ACME_ARGS ]] && cat "$ACME_ARGS"
if [[ -f $cs/cert-failed ]]; then
  echo 'FAILURE:'
  cat "$cs/cert-failed"
fi
'''


HARNESS = SETUP + RUN


class CertctlTest(unittest.TestCase):
    def deploy_setup(self):
        return "TEST_MODE=port TEST_ACTION=renew\n" + SETUP + DEPLOY_SETUP

    def run_ctl(self, mode="port", action="issue", domain="example.test", server_ip=""):
        result = subprocess.run(
            ["bash", "-s"], input=(SETUP + DEPLOY_SETUP + RUN if action == "renew" else HARNESS), cwd=REPO,
            env=dict(os.environ, TEST_MODE=mode, TEST_ACTION=action, TEST_DOMAIN=domain, TEST_SERVER_IP=server_ip),
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def run_upgrade(self, scenario):
        script = self.deploy_setup() + r'''
ctl=$cs/scripts/certctl.sh
bash "$ctl" deploy
cat > "$work/bin/systemctl" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$CLASHGATE_ROOT/queued"
SH
version() { echo "CS_VERSION=$1" > "$cs/scripts/lib/common.sh"; }
pause() {
  for i in 1 2 3; do
    if FAKE_CRON_RC=17 bash "$ctl" auto; then exit 31; fi
    sed -i '1s/.*/1/' "$cs/cert-failed"
  done
  grep -q '^auto=.* 3$' "$cs/cert-failed"
  rm -f "$ACME_ARGS"
}
''' + scenario
        r = subprocess.run(["bash", "-s"], input=script, cwd=REPO,
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_upgrade_resumes_paused_cert_only_once(self):
        self.run_upgrade(r'''
pause
echo 'previous failure' >> "$cs/cert-failed"
version 1.92
bash "$ctl" post-update
grep -q '^auto=.* 0$' "$cs/cert-failed"
grep -q 'previous failure' "$cs/cert-failed"
[[ $(sed -n '3p' "$cs/cert-failed") == 3 && ! -f $ACME_ARGS ]]
[[ $(cat "$work/queued") == '--no-block start clashgate-cert.service' ]]
pause
bash "$ctl" post-update
version 1.91
bash "$ctl" post-update
bash "$ctl" auto
[[ $(wc -l < "$work/queued") == 1 && ! -f $ACME_ARGS ]]
grep -q '^auto=.* 3$' "$cs/cert-failed"
# The timer can recover a skipped startup hook after a newer update.
version 1.93
bash "$ctl" auto
grep -qx -- --cron "$ACME_ARGS"
[[ ! -f $cs/cert-failed ]]
''')

    def test_upgrade_checks_active_pair_and_skips_non_acme_modes(self):
        self.run_upgrade(r'''
version 1.92
bash "$ctl" post-update
[[ ! -f $work/queued && ! -f $ACME_ARGS ]]
rm "$cs/certs/privkey.pem"
version 1.93
for setting in CERT_MODE=manual TLS=internal MODE=no-cert; do
  cp "$cs/clashgate.env" "$work/env"
  echo "$setting" >> "$cs/clashgate.env"
  bash "$ctl" post-update
  bash "$ctl" auto
  mv "$work/env" "$cs/clashgate.env"
done
[[ ! -f $work/queued && ! -f $ACME_ARGS ]]
bash "$ctl" post-update
[[ $(cat "$work/queued") == '--no-block start clashgate-cert.service' ]]
bash "$ctl" auto
cmp "$cs/certs/privkey.pem" "$cs/acme.sh/live/privkey.pem"
''')

    def test_three_automatic_failures_allow_manual_retry(self):
        out = self.run_ctl(action="attempts")
        self.assertIn("REQUEST 3", out)
        self.assertNotIn("REQUEST 4", out)
        self.assertIn("--issue", out.split("ARGS:")[1])
        self.assertRegex(out, r"auto=[0-9a-f]{64} 3")

    def test_new_requests_use_ec384_without_forcing(self):
        for mode, flag in (("port", "--standalone"), ("dns", "--dns")):
            with self.subTest(mode=mode):
                out = self.run_ctl(mode)
                args = out.split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
                self.assertIn("--issue", args)
                self.assertIn(flag, args)
                self.assertEqual(args[args.index("-k") + 1], "ec-384")
                self.assertNotIn("--force", args)
                self.assertIn("RESULT=1", out)
                self.assertEqual([line for line in out.splitlines() if line.startswith("token=")],
                                 ["token=***", "token=***"])
                self.assertIn("no longer recommended", out)
                self.assertIn("see the acme.sh error above", out)

    def test_existing_ec256_uses_cron_without_early_reissue(self):
        out = self.run_ctl(action="renew")
        args = out.split("ARGS:\n")[1].splitlines()
        self.assertIn("--cron", args)
        self.assertNotIn("--issue", args)
        self.assertNotIn("--force", args)
        self.assertNotIn("-k", args)
        self.assertIn("RESULT=0", out)
        self.assertNotIn("FAILURE:", out)

    def test_explicit_reissue_and_ca_change_still_force(self):
        for action in ("reissue", "changed"):
            with self.subTest(action=action):
                args = self.run_ctl(action=action).split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
                self.assertIn("--force", args)
                self.assertEqual(args[args.index("-k") + 1], "ec-384")

    def test_ip_certificate_uses_shortlived_profile_and_rejects_dns(self):
        out = self.run_ctl(mode="port", action="issue", domain="203.0.113.10")
        args = out.split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
        self.assertIn("--issue", args)
        self.assertIn("--standalone", args)
        self.assertIn("--listen-v4", args)
        self.assertNotIn("--listen-v6", args)
        self.assertEqual(args[args.index("--certificate-profile") + 1], "shortlived")
        self.assertEqual(args[args.index("-d") + 1], "203.0.113.10")
        self.assertNotIn("--force", args)
        out_v6 = self.run_ctl(mode="port", action="issue", domain="[2001:DB8::1]")
        args_v6 = out_v6.split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
        self.assertIn("--listen-v6", args_v6)
        self.assertNotIn("--listen-v4", args_v6)
        self.assertEqual(args_v6[args_v6.index("-d") + 1], "2001:db8::1")
        out_dns = self.run_ctl(mode="dns", action="issue", domain="203.0.113.10")
        self.assertIn("RESULT=1", out_dns)
        self.assertIn("DNS API", out_dns)

    def test_ipv6_only_domain_uses_listen_v6(self):
        out = self.run_ctl(mode="port", action="issue", domain="v6.example.test", server_ip="2001:db8::10")
        args = out.split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
        self.assertIn("--standalone", args)
        self.assertIn("--listen-v6", args)
        self.assertNotIn("--certificate-profile", args)

    def test_dns_token_changes_scope_and_wildcard_alt_mismatch_forces_reissue(self):
        script = HARNESS.replace(
            'printf \'DOMAIN="%s"\\nSERVER_IP="%s"\\nTLS="production"\\nCERT_MODE="%s"\\nCF_TOKEN="test-token-private"\\nCS_DNS_HOOK="dns_test"\\n\' "${TEST_DOMAIN:-example.test}" "${TEST_SERVER_IP:-}" "$TEST_MODE" > "$cs/clashgate.env"',
            'printf \'DOMAIN="%s"\\nSERVER_IP="%s"\\nTLS="production"\\nCERT_MODE="%s"\\nCF_TOKEN="%s"\\nCS_DNS_HOOK="dns_test"\\n\' "${TEST_DOMAIN:-example.test}" "${TEST_SERVER_IP:-}" "$TEST_MODE" "${TEST_CF_TOKEN:-test-token-private}" > "$cs/clashgate.env"',
        )
        r1 = subprocess.run(
            ["bash", "-s"], input=script, cwd=REPO,
            env=dict(os.environ, TEST_MODE="dns", TEST_ACTION="issue", TEST_DOMAIN="example.test", TEST_CF_TOKEN="tok-a"),
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        r2 = subprocess.run(
            ["bash", "-s"], input=script, cwd=REPO,
            env=dict(os.environ, TEST_MODE="dns", TEST_ACTION="issue", TEST_DOMAIN="example.test", TEST_CF_TOKEN="tok-b"),
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        s1 = [ln for ln in r1.stdout.splitlines() if ln.startswith("auto=")]
        s2 = [ln for ln in r2.stdout.splitlines() if ln.startswith("auto=")]
        self.assertTrue(s1 and s2 and s1[0].split()[0] != s2[0].split()[0])

        alt_script = HARNESS.replace(
            'printf "Le_API=\'%s\'\\nLe_Webroot=\'no\'\\nLe_CertCreateTime=\'123\'\\nLe_Keylength=\'ec-256\'\\n" "$api" > "$cs/acme.sh/example.test_ecc/example.test.conf"',
            'printf "Le_API=\'%s\'\\nLe_Webroot=\'dns_test\'\\nLe_CertCreateTime=\'123\'\\nLe_Keylength=\'ec-384\'\\nLe_Alt=\'no\'\\n" "$api" > "$cs/acme.sh/example.test_ecc/example.test.conf"',
        )
        r_alt = subprocess.run(
            ["bash", "-s"], input=alt_script, cwd=REPO,
            env=dict(os.environ, TEST_MODE="dns", TEST_ACTION="renew", TEST_DOMAIN="*.example.test", TEST_SERVER_IP=""),
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(r_alt.returncode, 0, r_alt.stdout + r_alt.stderr)
        args = r_alt.stdout.split("ARGS:\n")[1].split("FAILURE:\n")[0].splitlines()
        self.assertIn("--issue", args)
        self.assertIn("--force", args)

    def test_failed_reissue_preserves_stale_acme_dir(self):
        script = HARNESS.replace(
            'touch "$cs/acme.sh/example.test_ecc/fullchain.cer"',
            'touch "$cs/acme.sh/example.test_ecc/fullchain.cer"',
        ).replace(
            'action=$TEST_ACTION',
            'mkdir -p "$cs/acme.sh/old.example_ecc"\naction=$TEST_ACTION',
        ).replace(
            'echo "RESULT=$rc"',
            'echo "RESULT=$rc"\n[[ -d $cs/acme.sh/old.example_ecc ]] && echo "STALE_KEPT=1" || echo "STALE_KEPT=0"',
        )
        r = subprocess.run(
            ["bash", "-s"], input=script, cwd=REPO,
            env=dict(os.environ, TEST_MODE="port", TEST_ACTION="reissue", TEST_DOMAIN="example.test", TEST_SERVER_IP=""),
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RESULT=1", r.stdout)
        self.assertIn("STALE_KEPT=1", r.stdout)

    def test_deploy_valid_pair_matches_and_rejects_mismatch(self):
        script = self.deploy_setup() + r'''
bash "$cs/scripts/certctl.sh" deploy
echo "DEPLOY_OK=$?"

openssl ecparam -name prime256v1 -genkey -noout -out "$cs/acme.sh/live/privkey.pem" >/dev/null 2>&1
rc=0
bash "$cs/scripts/certctl.sh" deploy || rc=$?
echo "MISMATCH_RC=$rc"
printf 'broken' > "$cs/acme.sh/live/privkey.pem"
rc=0
bash "$cs/scripts/certctl.sh" deploy || rc=$?
echo "BROKEN_RC=$rc"

'''
        r = subprocess.run(
            ["bash", "-s"], input=script, cwd=REPO,
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DEPLOY_OK=0", r.stdout)
        self.assertIn("MISMATCH_RC=1", r.stdout)
        self.assertIn("BROKEN_RC=1", r.stdout)


    def test_restart_failure_is_reported(self):
        script = self.deploy_setup() + r'''
printf 'certificate: certs/fullchain.pem\n' > "$cs/config.yaml"
printf '#!/usr/bin/env bash\n[[ $1 != restart ]]\n' > "$work/bin/systemctl"
if CS_NO_RESTART_MIHOMO=0 bash "$cs/scripts/certctl.sh" deploy; then exit 15; fi
'''
        result = subprocess.run(["bash", "-s"], input=script, cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Failed to restart Mihomo", result.stderr)

    def test_failed_deploy_preserves_old_pair(self):
        script = self.deploy_setup() + r'''
bash "$cs/scripts/certctl.sh" deploy
cp -a "$cs/certs" "$work/original"
new_pair
cat > "$work/bin/mv" <<'SH'
#!/usr/bin/env bash
if [[ ${FAIL_RENAME:-0} == 1 && ${!#} == */certs/fullchain.pem ]]; then exit 1; fi
exec /usr/bin/mv "$@"
SH
chmod +x "$work/bin/mv"
for fault in FAIL_KEY_COPY FAIL_RENAME; do
  if env "$fault=1" bash "$cs/scripts/certctl.sh" deploy; then exit 11; fi
  diff -r "$work/original" "$cs/certs"
done
bash "$cs/scripts/certctl.sh" deploy
diff -r "$cs/acme.sh/live" "$cs/certs"
'''
        result = subprocess.run(["bash", "-s"], input=script, cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_acme_success_cannot_mask_failed_install_or_deploy(self):
        script = self.deploy_setup() + r'''
bash "$cs/scripts/certctl.sh" deploy
cp -a "$cs/certs" "$work/original"
mkdir -p "$cs/acme.sh/old.example_ecc"
touch "$cs/acme.sh/old.example_ecc/old.example.conf"
# Issue skipped, but --install-cert failed. The old, valid live pair must not mask the error.
if FAKE_ISSUE_RC=2 bash "$cs/scripts/certctl.sh" issue; then exit 12; fi
[[ -s $cs/cert-failed ]]
printf 'broken' > "$cs/acme.sh/live/privkey.pem"
for action in issue renew; do
  if FAKE_ISSUE_RC=0 bash "$cs/scripts/certctl.sh" "$action"; then exit 13; fi
  [[ -s $cs/cert-failed && -d $cs/acme.sh/old.example_ecc ]]
  diff -r "$work/original" "$cs/certs"
done
new_pair
if FAKE_CRON_RC=17 bash "$cs/scripts/certctl.sh" renew; then exit 14; fi
diff -r "$work/original" "$cs/certs"
bash "$cs/scripts/certctl.sh" renew
[[ ! -e $cs/cert-failed && ! -d $cs/acme.sh/old.example_ecc ]]
'''
        result = subprocess.run(["bash", "-s"], input=script, cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_closed_loop_acme_reloadcmd_and_shared_cert_sh_matrix(self):
        """Fake acme.sh generates real OpenSSL certs into --fullchain-file/--key-file and executes --reloadcmd."""
        script = self.deploy_setup() + r'''
rm -rf "$cs/certs" "$cs/acme.sh/live"
cat > "$cs/acme.sh/acme.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
dom="" full="" key="" reload=""
while (($#)); do
  case "$1" in
    -d) dom=$2; shift 2 ;;
    --fullchain-file) full=$2; shift 2 ;;
    --key-file) key=$2; shift 2 ;;
    --reloadcmd) reload=$2; shift 2 ;;
    *) shift ;;
  esac
done
[[ -n $dom && -n $full && -n $key && -n $reload ]] || exit 91
mkdir -p "$(dirname "$full")" "$(dirname "$key")"
san="DNS:$dom"
[[ $dom =~ ^[0-9.]+$ || $dom == *:* ]] && san="IP:$dom"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -nodes -days 30 \
  -subj "/CN=$dom" -addext "subjectAltName=$san" \
  -keyout "$key" -out "$full" >/dev/null 2>&1
echo "RELOAD_RAN=1" >> "$CLASHGATE_ROOT/reload.log"
eval "$reload"
SH
chmod +x "$cs/acme.sh/acme.sh"

bash "$cs/scripts/certctl.sh" issue
grep -qx "RELOAD_RAN=1" "$work/reload.log"
cmp -s "$cs/acme.sh/live/fullchain.pem" "$cs/certs/fullchain.pem"
cmp -s "$cs/acme.sh/live/privkey.pem" "$cs/certs/privkey.pem"

# Shared cert_key_match matrix: certctl.sh valid_pair and scripts/lib/cert.sh cert_pair_ok must agree
# on valid, mismatched, empty, corrupted, and encrypted private keys without hanging on stdin.
cp "$repo/scripts/lib/"{common.sh,cert.sh} "$cs/scripts/lib/"
sed -i 's/\r$//' "$cs/scripts/lib/common.sh" "$cs/scripts/lib/cert.sh"
. "$cs/scripts/lib/common.sh"
. "$cs/scripts/lib/cert.sh"

cert_pair_ok "$cs/certs/fullchain.pem" "$cs/certs/privkey.pem" "example.test"

openssl ecparam -name prime256v1 -genkey -noout -out "$work/other.key" >/dev/null 2>&1
openssl pkey -in "$work/other.key" -aes256 -passout pass:secret123 -out "$work/enc.key" >/dev/null 2>&1
: > "$work/empty.key"
printf 'not-a-key\n' > "$work/bad.key"

for badk in "$work/other.key" "$work/enc.key" "$work/empty.key" "$work/bad.key"; do
  if cert_pair_ok "$cs/certs/fullchain.pem" "$badk" "example.test" 2>/dev/null; then
    echo "UNEXPECTED_CERT_SH_OK=$badk"; exit 92
  fi
  cp "$badk" "$cs/acme.sh/live/privkey.pem"
  if bash "$cs/scripts/certctl.sh" deploy >/dev/null 2>&1; then
    echo "UNEXPECTED_CERTCTL_OK=$badk"; exit 93
  fi
done
echo "CLOSED_LOOP_OK=1"
'''
        r = subprocess.run(["bash", "-s"], input=script, cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("CLOSED_LOOP_OK=1", r.stdout)


if __name__ == "__main__":
    unittest.main()
