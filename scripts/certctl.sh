#!/usr/bin/env bash
# ClashGate certificate management (auto-cert mode via acme.sh)
#   certctl.sh issue    issue certificate and deploy to /etc/clashgate/certs (called on install)
#   certctl.sh renew    renew via acme.sh --cron; re-issues if initial issue never succeeded (panel)
#   certctl.sh auto     same as renew, invoked by systemd timer; backs off on consecutive failures
#   certctl.sh post-update  check local TLS once per installed version and resume paused renewals
#   certctl.sh deploy   acme.sh reloadcmd hook: copies certs for Mihomo and panel, restarts Mihomo if changed
#
# Modes (CERT_MODE):
#   port    port mode (default): temporarily binds TCP port 80 during issue/renew (domain or public IP)
#   dns     DNS API mode: uses Cloudflare API Token (CF_Token), no port 80 needed, supports *. wildcards
#   manual  manual certificate: user places cert files in /etc/clashgate/certs/; validates only
# Certificate source (TLS):
#   production  Let's Encrypt production CA (default)
#   staging     Let's Encrypt staging CA
#   internal    local self-signed cert (development only; bypasses ACME)
# Deployed files: /etc/clashgate/certs/{fullchain,privkey}.pem (root:mihomo 0640), shared by Mihomo and panel.
# No temporary self-signed fallback (since 1.48): issuance failure stops install or keeps existing cert.
# Pre-1.48 temporary certs (CN = TEMP_CN) are detected and treated as unissued so they get replaced.
# Exit code: 0 = cert ready, 1 = failed.
# On failure, writes diagnostics to /etc/clashgate/cert-failed (shown in panel HTTPS Certs page); removed on success.
# Format: failure epoch, cert mode, consecutive failure count, followed by messages and acme.sh output.
set -Eeuo pipefail

CS_ROOT=${CLASHGATE_ROOT:-}/etc/clashgate
ENV_FILE=$CS_ROOT/clashgate.env
ACME_HOME=$CS_ROOT/acme.sh             # acme.sh installation, account, and cert records (--home)
LIVE=$ACME_HOME/live                   # acme.sh installed cert output (--fullchain-file / --key-file)
SELF=$CS_ROOT/scripts/certctl.sh
DEST=$CS_ROOT/certs
MIHOMO_CONF=$CS_ROOT/config.yaml
LOCK_FILE=/run/clashgate-cert.lock
# 1.47: why the last request (timer / install / panel) failed, for the panel's HTTPS page: epoch, mode,
# then the Chinese messages and acme.sh output. Removed after a successful run.
FAILED_FILE=$CS_ROOT/cert-failed
RUN_LOG=
TEMP_CN="clashgate temporary certificate"   # only to recognise one left by a version before 1.48
CA_LE=https://acme-v02.api.letsencrypt.org/directory
CA_LE_TEST=https://acme-staging-v02.api.letsencrypt.org/directory

# Output language follows CLI settings (CLASHGATE_LANG > saved > LANG); panel pins zh for error parsing.
CS_LANG_FILE=${CS_LANG_FILE:-$ENV_FILE}
# shellcheck source=lib/i18n.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib/i18n.sh"
say() { _tr_msg "$*"; builtin echo "certctl: $REPLY"; }
err() {
  [[ -n $RUN_LOG ]] && builtin echo "certctl: $*" >>"$RUN_LOG"   # untranslated, so the panel can parse it
  _tr_msg "$*"; builtin echo "certctl: $REPLY" >&2
}

ACTION=${1:-renew}
IS_REISSUE=0
FORCE_ISSUE=0
AUTO=0
case $ACTION in
  reissue)
    ACTION=issue
    IS_REISSUE=1
    FORCE_ISSUE=1 ;;
  auto)
    ACTION=renew
    AUTO=1 ;;
  deploy|issue|renew|post-update) ;;
  *) err "用法：certctl.sh issue|renew|reissue|auto|deploy"; exit 1 ;;
esac

# Serialize concurrent runs BEFORE reading clashgate.env so waiting timer jobs never act on stale state.
if [[ $ACTION != deploy && ${CS_CERT_LOCKED:-0} != 1 ]]; then
  exec 9>"$LOCK_FILE"
  if [[ $ACTION == post-update ]]; then
    # Never block panel startup on ACME. The next timer tick can finish the migration.
    flock -w 2 9 || exit 0
  else
    flock -w 600 9 || { err "另一个证书任务仍在运行"; exit 1; }
  fi
fi

[[ -r $ENV_FILE ]] || { err "缺少配置文件 $ENV_FILE"; exit 1; }
while IFS='=' read -r _k _v; do
  _v=${_v%\"}; _v=${_v#\"}
  case "$_k" in
    MODE|DOMAIN|SERVER_IP|TLS|CERT_MODE|CF_TOKEN|EMAIL|REPO_NAME|CLASHGATE_LANG|CS_ACME_SERVER|CS_ACME_INSECURE|CS_DNS_HOOK|CS_DNSSLEEP)
      printf -v "$_k" '%s' "$_v" ;;
  esac
done < "$ENV_FILE"
unset _k _v
if [[ ${REPO_NAME:-ClashGate} == ClashGateBeat ]]; then
  TLS=${TLS:-staging}
else
  TLS=${TLS:-production}
fi
CERT_MODE=${CERT_MODE:-port}
if [[ $ACTION == post-update || $AUTO == 1 ]]; then
  [[ ${MODE:-auto-cert} == auto-cert && ( $CERT_MODE == port || $CERT_MODE == dns ) && $TLS != internal ]] || exit 0
fi
if ((IS_REISSUE)) || [[ $ACTION == deploy ]]; then
  # Optional overrides from the panel / CLI so clashgate.env stays untouched until reissue succeeds
  # (avoids racing clashgate-cert.timer during a domain/mode/token switch).
  if [[ -n ${CS_DOMAIN_OVERRIDE:-} ]]; then
    DOMAIN=$CS_DOMAIN_OVERRIDE
  fi
fi
if ((IS_REISSUE)); then
  case ${CS_CERT_MODE_OVERRIDE:-} in
    port|dns) CERT_MODE=$CS_CERT_MODE_OVERRIDE ;;
  esac
  if [[ -n ${CS_CF_TOKEN_OVERRIDE+x} && $CERT_MODE == dns ]]; then
    CF_TOKEN=$CS_CF_TOKEN_OVERRIDE
  fi
fi
[[ -n "${DOMAIN:-}" ]] || { err "未设置 DOMAIN"; exit 1; }
BASE_DOMAIN=${DOMAIN#\*.}
BASE_DOMAIN=${BASE_DOMAIN#"${BASE_DOMAIN%%[![:space:]]*}"}
BASE_DOMAIN=${BASE_DOMAIN%"${BASE_DOMAIN##*[![:space:]]}"}
if [[ $BASE_DOMAIN == \[*\] ]]; then
  _inner=${BASE_DOMAIN#[}; _inner=${_inner%]}
  if [[ $_inner == *:* ]]; then BASE_DOMAIN=$_inner; fi
  unset _inner
fi
is_ipv4() {
  local ip=${1:-} IFS=. o octs
  [[ $ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
  read -r -a octs <<<"$ip"
  for o in "${octs[@]}"; do
    [[ $o == 0 || $o != 0* ]] || return 1
    ((10#$o <= 255)) || return 1
  done
}
is_ipv6() {
  local ip=${1:-} rest g n=0 parts=() IFS=:
  [[ $ip == *:* && $ip =~ ^[0-9A-Fa-f:]+$ && $ip != *:::* ]] || return 1
  rest=${ip#*::}
  [[ $rest != *::* ]] || return 1
  [[ $ip != :* || $ip == ::* ]] || return 1
  [[ $ip != *: || $ip == *:: ]] || return 1
  read -r -a parts <<<"$ip"
  for g in "${parts[@]}"; do
    [[ -z $g ]] && continue
    [[ $g =~ ^[0-9A-Fa-f]{1,4}$ ]] || return 1
    n=$((n + 1))
  done
  if [[ $ip == *::* ]]; then ((n <= 7)); else ((n == 8)); fi
}
is_ip() { is_ipv4 "${1:-}" || is_ipv6 "${1:-}"; }
IS_IP=0
if is_ip "$BASE_DOMAIN"; then
  IS_IP=1
  if command -v python3 >/dev/null 2>&1; then
    _canon=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_address(sys.argv[1]))' "$BASE_DOMAIN" 2>/dev/null) && BASE_DOMAIN=$_canon
    unset _canon
  fi
  BASE_DOMAIN=${BASE_DOMAIN,,}
  DOMAIN=$BASE_DOMAIN
fi

trap 'err "第 $LINENO 行执行失败：$BASH_COMMAND"' ERR

# Restart Mihomo only when its config references certs; the panel reloads certs automatically on change.
restart_mihomo() {
  systemctl is-active --quiet mihomo || return 0
  grep -qE "($DEST/|certs/)" "$MIHOMO_CONF" 2>/dev/null || return 0
  systemctl restart mihomo || { err "重启 Mihomo 失败"; return 1; }
  say "已重启 Mihomo 以加载新证书"
}

pubkey_sum() { openssl pkey "$@" -passin pass: -pubout -outform DER 2>/dev/null | openssl dgst -sha256 -r | cut -d' ' -f1; }

valid_pair() { # valid_pair <crt> <key>: unexpired cert covering domain/IP and matching private key
  local crt=$1 key=$2 a b
  [[ -s $crt && -s $key ]] || { err "证书文件为空：$crt"; return 1; }
  openssl x509 -noout -checkend 0 -in "$crt" >/dev/null 2>&1 || { err "证书已过期或无法解析：$crt"; return 1; }
  if ((IS_IP)); then
    openssl x509 -noout -checkip "$BASE_DOMAIN" -in "$crt" 2>/dev/null | grep -q 'does match' \
      || { err "证书不包含 IP $BASE_DOMAIN：$crt"; return 1; }
  else
    openssl x509 -noout -checkhost "$BASE_DOMAIN" -in "$crt" 2>/dev/null | grep -q 'does match' \
      || { err "证书不包含域名 $BASE_DOMAIN：$crt"; return 1; }
    if [[ $DOMAIN == \*.* ]]; then
      openssl x509 -noout -checkhost "wildcard-check.$BASE_DOMAIN" -in "$crt" 2>/dev/null | grep -q 'does match' \
        || { err "证书不包含域名 $DOMAIN：$crt"; return 1; }
    fi
  fi
  a=$(openssl x509 -noout -pubkey -in "$crt" 2>/dev/null | pubkey_sum -pubin) || a=
  b=$(pubkey_sum -in "$key" </dev/null) || b=
  [[ -n $a && $a == "$b" ]] || { err "证书与私钥不匹配：$crt"; return 1; }
}

# Called under `||`, so errexit cannot be relied on here. Publish only validated
# staged bytes and retain the old key until the final certificate rename succeeds.
# Return 0 for changed, 2 for unchanged and 1 on failure.
deploy() (
  local crt=$1 key=$2 stage end
  install -d -m 750 -o root -g mihomo "$DEST" || return 1
  # The reload hook cannot take its parent's ACME lock. Serialize only the file swap.
  exec 8<"$DEST" || return 1
  flock -w 30 8 || return 1
  stage=$(mktemp -d "$DEST/.deploy.XXXXXXXX") || return 1
  trap 'rm -rf -- "$stage"' EXIT
  install -m 640 -o root -g mihomo "$crt" "$stage/fullchain.pem" || return 1
  install -m 640 -o root -g mihomo "$key" "$stage/privkey.pem" || return 1
  valid_pair "$stage/fullchain.pem" "$stage/privkey.pem" || return 1
  if cmp -s "$stage/fullchain.pem" "$DEST/fullchain.pem" && cmp -s "$stage/privkey.pem" "$DEST/privkey.pem"; then
    chown root:mihomo "$DEST/fullchain.pem" "$DEST/privkey.pem" 2>/dev/null || true
    chmod 640 "$DEST/fullchain.pem" "$DEST/privkey.pem" || return 1
    return 2
  fi
  end=$(openssl x509 -noout -enddate -in "$stage/fullchain.pem" | cut -d= -f2) || return 1
  if [[ -f $DEST/privkey.pem ]]; then
    ln "$DEST/privkey.pem" "$stage/previous.key" || return 1
  fi
  mv -fT "$stage/privkey.pem" "$DEST/privkey.pem" || return 1
  if ! mv -fT "$stage/fullchain.pem" "$DEST/fullchain.pem"; then
    if [[ -f $stage/previous.key ]]; then
      # Keep the recoverable copy if the filesystem also blocks rollback.
      if ! mv -fT "$stage/previous.key" "$DEST/privkey.pem"; then
        trap - EXIT
        err "私钥回滚失败，原私钥保存在 $stage/previous.key"
      fi
    else
      rm -f "$DEST/privkey.pem"
    fi
    return 1
  fi
  say "证书已更新 -> $DEST（到期：$end）"
  return 0
)

deploy_live() { # Copy acme.sh output -> /etc/clashgate/certs; idempotent
  [[ -f $LIVE/fullchain.pem && -f $LIVE/privkey.pem ]] || { err "$LIVE 中没有证书"; return 1; }
  local drc=0
  deploy "$LIVE/fullchain.pem" "$LIVE/privkey.pem" || drc=$?
  if ((drc == 0)); then
    if [[ ${CS_NO_RESTART_MIHOMO:-0} != 1 ]]; then restart_mihomo || return 1; fi
    return 0
  fi
  ((drc == 2)) && return 0
  return 1
}

selfsign() { # selfsign <dir> <CN> <days>: local CA for TLS=internal (dev/test only; never used in production)
  local d=$1 fname=${BASE_DOMAIN//:/_} san
  if ((IS_IP)); then
    san="IP:$BASE_DOMAIN"
  else
    san="DNS:$BASE_DOMAIN"
    [[ $DOMAIN != "$BASE_DOMAIN" ]] && san+=",DNS:$DOMAIN"
  fi
  install -d -m 700 "$d"
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days "$3" \
    -subj "/CN=$2" -addext "subjectAltName=$san" \
    -keyout "$d/$fname.key" -out "$d/$fname.crt" >/dev/null 2>&1
  chmod 600 "$d/$fname.key"
}

is_temp() { [[ -f $DEST/fullchain.pem ]] && openssl x509 -noout -subject -in "$DEST/fullchain.pem" 2>/dev/null | grep -q "$TEMP_CN"; }

if [[ $ACTION == deploy ]]; then
  rc=0; deploy_live || rc=$?; exit "$rc"
fi

if [[ $CERT_MODE == manual ]]; then
  valid_pair "$DEST/fullchain.pem" "$DEST/privkey.pem" || exit 1
  chown root:mihomo "$DEST/fullchain.pem" "$DEST/privkey.pem" 2>/dev/null || true
  chmod 640 "$DEST/fullchain.pem" "$DEST/privkey.pem"
  end=$(openssl x509 -noout -enddate -in "$DEST/fullchain.pem" | cut -d= -f2)
  say "手动证书校验正常：$DEST（到期：$end）"
  exit 0
fi

if [[ $TLS == internal ]]; then   # Dev-only: local self-signed cert without ACME
  d=$ACME_HOME/internal
  fname=${BASE_DOMAIN//:/_}
  if [[ ! -f $d/$fname.crt ]] || ! openssl x509 -checkend $((30 * 86400)) -noout -in "$d/$fname.crt" >/dev/null 2>&1; then
    selfsign "$d" "clashgate internal CA" 90
  fi
  drc=0
  deploy "$d/$fname.crt" "$d/$fname.key" || drc=$?
  if ((drc == 0)) && [[ $ACTION == renew ]]; then restart_mihomo; fi
  ((drc == 0 || drc == 2)) || exit 1
  exit 0
fi

# Count automatic failures only for this certificate, verification mode, and DNS token.
# A successful request clears the record. Manual retries remain available.
auto_fails=0
scope=$( {
  printf '%s\n' "$BASE_DOMAIN" "$CERT_MODE"
  if [[ $CERT_MODE == dns ]]; then printf '%s\n' "${CF_TOKEN:-}"; fi
  if [[ -f $DEST/fullchain.pem ]]; then cat "$DEST/fullchain.pem"; fi
} | sha256sum | cut -d' ' -f1)
if [[ -f $FAILED_FILE ]]; then
  last_at='' saved_scope='' tries=''
  { read -r last_at; read -r _; read -r _; read -r saved_scope tries; } <"$FAILED_FILE" 2>/dev/null || true
  if [[ $saved_scope == "auto=$scope" && $tries =~ ^[0-3]$ ]]; then
    auto_fails=$tries
  fi
fi

newer_version() {
  local current=$1 previous=$2
  [[ $current =~ ^[0-9]+\.[0-9]+$ ]] || return 1
  [[ $previous =~ ^[0-9]+\.[0-9]+$ ]] || return 0
  ((10#${current%.*} > 10#${previous%.*} ||
    (10#${current%.*} == 10#${previous%.*} && 10#${current#*.} > 10#${previous#*.})))
}

# A new panel also starts after a CLI/remote upgrade performed by an older updater.
# Claim each version under the certificate lock. Ordinary restarts must never allow
# more attempts after three failures on the current version.
if [[ $ACTION == post-update || $AUTO == 1 ]]; then
  marker=$CS_ROOT/.cert-checked-version
  version=$(sed -n 's/^CS_VERSION=\([0-9]*\.[0-9]*\)$/\1/p' "$CS_ROOT/scripts/lib/common.sh" 2>/dev/null) || version=
  checked=''
  if [[ -f $marker ]]; then read -r checked < "$marker" || checked=''; fi
  if newer_version "$version" "$checked"; then
    retry=0
    if ((auto_fails == 3)); then
      # Preserve the previous error, timestamp and total until a real renewal succeeds.
      tmp=$(mktemp "$FAILED_FILE.XXXXXXXX")
      sed '4s/ 3$/ 0/' "$FAILED_FILE" > "$tmp"
      mv -fT "$tmp" "$FAILED_FILE"
      auto_fails=0
      retry=1
    fi
    if [[ $ACTION == post-update ]]; then
      if ! valid_pair "$DEST/fullchain.pem" "$DEST/privkey.pem" || is_temp; then
        retry=1
      fi
    fi
    tmp=$(mktemp "$marker.XXXXXXXX")
    printf '%s\n' "$version" > "$tmp"
    mv -fT "$tmp" "$marker"
    if [[ $ACTION == post-update && $retry == 1 ]]; then
      # Queue normal automatic renewal, never a forced reissue. If queuing fails,
      # the existing timer still sees the restored retry budget.
      systemctl --no-block start clashgate-cert.service || exit 1
    fi
  fi
  [[ $ACTION != post-update ]] || exit 0
fi

if ((AUTO && auto_fails)); then
  if ((auto_fails >= 3)); then exit 0; fi
  wait_hours=5
  if ((!IS_IP)); then wait_hours=$((24 * auto_fails - 2)); fi
  if [[ $last_at =~ ^[0-9]+$ ]] && (($(date +%s) - last_at < wait_hours * 3600)); then exit 0; fi
fi

# 1.47: from here on a failure is a failed certificate request: keep its reason for the panel
RUN_LOG=$(mktemp)
record_result() {
  local rc=$1
  if ((rc == 0)); then
    rm -f "$FAILED_FILE"
  elif [[ -z ${CS_DOMAIN_OVERRIDE:-}${CS_CERT_MODE_OVERRIDE:-} ]]; then
    local fails=''
    [[ -f $FAILED_FILE ]] && fails=$(sed -n '3p' "$FAILED_FILE" 2>/dev/null)
    [[ $fails =~ ^[0-9]+$ ]] || fails=0
    {
      date +%s
      builtin echo "$CERT_MODE"
      builtin echo $((fails + 1))   # failures in a row (the timer backs off on it)
      builtin echo "auto=$scope $((auto_fails + AUTO))"
      while IFS= read -r line || [[ -n $line ]]; do   # the token never goes into the file (quoted pattern: literal match)
        [[ -n ${CF_TOKEN:-} ]] && line=${line//"$CF_TOKEN"/***}
        builtin echo "$line"
      done < <(tail -n 80 "$RUN_LOG")
    } >"$FAILED_FILE.new" 2>/dev/null && chmod 600 "$FAILED_FILE.new" && mv -f "$FAILED_FILE.new" "$FAILED_FILE"
  fi
  rm -f "$RUN_LOG"
}
trap 'record_result $?' EXIT

ACME=$ACME_HOME/acme.sh
# Installs started in manual-cert mode lack acme.sh; install pinned version when switching to auto-cert.
# shellcheck source=lib/acme.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib/acme.sh"
ensure_acme() {
  local ver
  ver=$(sed -n 's/^ACMESH_VERSION=\([0-9.]*\).*/\1/p' "$CS_ROOT/scripts/lib/common.sh" 2>/dev/null | head -n1)
  ver=${ver:-3.1.8}
  say "未找到 acme.sh，正在安装 v$ver"
  acme_fetch_install "$ACME_HOME" "$ver" "${EMAIL:-}"
}
[[ -x $ACME ]] || ensure_acme || { err "未找到 $ACME，自动安装失败（可执行 clashgate update 后重试）"; exit 1; }
if [[ $CERT_MODE == dns && -n ${CF_TOKEN:-} ]]; then
  export CF_Token=$CF_TOKEN
fi
acme() { # Strip raw PEM blocks from acme.sh output for readable logs while capturing diagnostics
  "$ACME" --home "$ACME_HOME" "$@" 2>&1 | sed -u '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/d' | while IFS= read -r line || [[ -n $line ]]; do
    [[ -n ${CF_TOKEN:-} ]] && line=${line//"$CF_TOKEN"/***}
    builtin printf '%s\n' "$line"
  done | tee -a "$RUN_LOG"
  return "${PIPESTATUS[0]}"
}

case $TLS in
  staging) server=letsencrypt_test api=$CA_LE_TEST ;;
  *)       server=letsencrypt      api=$CA_LE ;;
esac
if [[ -n "${CS_ACME_SERVER:-}" ]]; then server=$CS_ACME_SERVER api=$CS_ACME_SERVER; fi   # Dev-only: local Pebble/test ACME
extra=()
[[ -n "${CS_ACME_INSECURE:-}" ]] && extra+=(--insecure)

# DNS API mode: pre-check that the token sees the domain's zone in Cloudflare (acme.sh only reports
# "invalid domain" otherwise). Network errors are ignored so acme.sh can still run.
cf_zone_check() {
  local d=$BASE_DOMAIN resp code body
  [[ -z ${CS_DNS_HOOK:-} && -z ${CS_ACME_SERVER:-} ]] || return 0   # Dev/test DNS hook
  while [[ $d == *.* ]]; do
    resp=$(curl -sS --max-time 15 -w '\n%{http_code}' -H "Authorization: Bearer $CF_TOKEN" \
      "https://api.cloudflare.com/client/v4/zones?name=$d&per_page=1" 2>/dev/null) || return 0
    code=${resp##*$'\n'}; body=${resp%$'\n'*}
    case $code in
      200) ;;
      400|401|403) err "Cloudflare API Token 无效或已过期，请重新创建（需要该域名的 Zone.DNS 编辑权限）"; return 1 ;;
      *) return 0 ;;
    esac
    if grep -q '"result":\[{' <<<"${body//[[:space:]]/}"; then return 0; fi
    d=${d#*.}
  done
  err "这个 Cloudflare 账号里找不到 $BASE_DOMAIN 所在的域名：请确认域名已添加到该账号、Token 能访问它，或改用端口模式"
  return 1
}
if ((IS_IP)) && [[ $CERT_MODE == dns ]]; then
  err "IP 证书不支持 DNS API 模式，请改用端口模式或手动证书"
  exit 1
fi
if [[ $ACTION == issue && $CERT_MODE == dns && -n ${CF_TOKEN:-} ]]; then
  cf_zone_check || exit 1
fi

# Clean up stale domain/IP records in acme.sh ONLY after the new cert succeeds so failed switches keep the live record.
cleanup_stale_acme_dirs() {
  local d n
  for d in "$ACME_HOME"/*/; do
    [[ -d $d ]] || continue
    n=$(basename "$d"); n=${n%_ecc}
    case $n in ca|deploy|dnsapi|notify|live|internal) continue ;; esac
    [[ $n == "$BASE_DOMAIN" ]] && continue
    [[ -f $d/$n.conf ]] || continue
    rm -rf "$d" "${d%/}.ari" && say "已移除旧域名的证书记录：$n"
  done
}

dns_hook=${CS_DNS_HOOK:-dns_cf}
if [[ $CERT_MODE == dns ]]; then want_webroot=$dns_hook; else want_webroot=no; fi
want_profile=""
((IS_IP)) && want_profile=shortlived
want_alt=no
[[ $DOMAIN == \*.* ]] && want_alt=$DOMAIN

conf=$ACME_HOME/${BASE_DOMAIN}_ecc/$BASE_DOMAIN.conf
saved() { [[ -f $conf ]] || return 0; sed -n "s/^$1='\(.*\)'\$/\1/p" "$conf" | tail -n1; }
saved_api=$(saved Le_API)
saved_webroot=$(saved Le_Webroot)
saved_profile=$(saved Le_Certificate_Profile)
saved_alt=$(saved Le_Alt)
saved_alt=${saved_alt:-no}
issued=0
[[ -n $(saved Le_CertCreateTime) && -f $ACME_HOME/${BASE_DOMAIN}_ecc/fullchain.cer ]] && issued=1

# Already issued with matching CA / method / profile / SAN: let acme.sh --cron decide renewal (ARI supported)
if [[ $ACTION == renew ]] && ((issued)) && [[ $saved_api == "$api" && $saved_webroot == "$want_webroot" && $saved_profile == "$want_profile" && $saved_alt == "$want_alt" ]] && ! is_temp; then
  rc=0
  acme --cron "${extra[@]}" || rc=$?
  if ((rc != 0)); then
    err "续期失败；当前证书仍可用到 $(openssl x509 -noout -enddate -in "$DEST/fullchain.pem" 2>/dev/null | cut -d= -f2)"
    exit "$rc"
  fi
  # A successful cron invocation alone does not mean the active files are usable.
  if ! deploy_live; then
    err "证书未能部署到 $DEST"
    exit 1
  fi
  cleanup_stale_acme_dirs
  exit 0
fi

mode_args=()
if [[ $CERT_MODE == dns ]]; then
  [[ -n ${CF_TOKEN:-} ]] || { err "DNS API 模式缺少 Cloudflare API Token"; exit 1; }
  mode_args=(--dns "$dns_hook")
  [[ -n ${CS_DNSSLEEP:-} ]] && mode_args+=(--dnssleep "$CS_DNSSLEEP")
  mode_zh="DNS API 模式"
else
  # Port mode: standalone HTTP-01 challenge temporarily binds TCP port 80
  busy=$(ss -Hltnp 'sport = :80' 2>/dev/null || true)
  if [[ -n $busy ]]; then
    err "80 端口被占用，无法申请证书（端口模式需要临时使用 80 端口）："
    builtin echo "$busy" >&2
    exit 1
  fi
  mode_args=(--standalone)
  if ((IS_IP)); then
    if is_ipv6 "$BASE_DOMAIN"; then
      mode_args+=(--listen-v6)
    else
      mode_args+=(--listen-v4)
    fi
    mode_zh="IP 证书（端口模式）"
  else
    if is_ipv6 "${SERVER_IP:-}"; then
      mode_args+=(--listen-v6)
    fi
    mode_zh="端口模式"
  fi
fi

force=()
if ((FORCE_ISSUE)); then
  force=(--force); say "按面板请求重新签发证书"
elif [[ -n $saved_api && $saved_api != "$api" ]]; then
  force=(--force); say "已有证书来自其他 CA（$saved_api），重新签发"
elif [[ -n $saved_webroot && $saved_webroot != "$want_webroot" ]]; then
  force=(--force); say "证书申请方式已更改（$saved_webroot -> $want_webroot），重新签发"
elif ((issued)) && [[ $saved_profile != "$want_profile" ]]; then
  force=(--force); say "证书类型已更改（${saved_profile:-default} -> ${want_profile:-default}），重新签发"
elif ((issued)) && [[ $saved_alt != "$want_alt" ]]; then
  force=(--force); say "证书域名范围已更改（$saved_alt -> $want_alt），重新签发"
fi

dom_args=(-d "$BASE_DOMAIN")
[[ $DOMAIN == \*.* ]] && dom_args+=(-d "$DOMAIN")
profile_args=()
[[ -n $want_profile ]] && profile_args=(--certificate-profile "$want_profile")

say "向 $server 申请 $DOMAIN 的证书（$mode_zh）"
install -d -m 700 "$LIVE"
inst=(--fullchain-file "$LIVE/fullchain.pem" --key-file "$LIVE/privkey.pem" --reloadcmd "$SELF deploy")
rc=0
# acme.sh 3.1.8 rejects unforced ec-256 requests. Existing ECC records still use the same directory;
# --cron owns renewals and migrates old ec-256 keys when due, without forcing an early reissue.
# For IP certificates, --certificate-profile shortlived is required by Let's Encrypt; acme.sh 3.1.8
# uses ARI (with `replaces` rate-limit exemption) and falls back to renewing 24 h before expiry.
acme --issue "${dom_args[@]}" "${mode_args[@]}" "${profile_args[@]}" --server "$server" -k ec-384 "${inst[@]}" "${force[@]}" "${extra[@]}" || rc=$?
case $rc in
  0) ;;
  2) # The CA skipped issuance. A failed install must not reuse an older live pair.
    acme --install-cert -d "$BASE_DOMAIN" --ecc "${inst[@]}" >/dev/null || {
      err "证书未能部署到 $DEST"; exit 1
    } ;;
  *)
    err "证书申请失败，请查看上方 acme.sh 的具体错误"
    exit 1 ;;
esac
if ! deploy_live || is_temp || ! valid_pair "$DEST/fullchain.pem" "$DEST/privkey.pem"; then
  err "证书已签发但未能部署到 $DEST"; exit 1
fi
cleanup_stale_acme_dirs
exit 0
