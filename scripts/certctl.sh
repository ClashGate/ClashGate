#!/usr/bin/env bash
# clashgate 证书管理（自动证书模式，acme.sh）
#   certctl.sh issue    申请证书并部署到 /etc/clashgate/certs（安装时调用）
#   certctl.sh renew    续期（acme.sh --cron）；首次申请未成功时重新申请（面板调用）
#   certctl.sh auto     同 renew，由每天一次的 systemd timer 调用；连续失败时逐渐放慢重试（最慢 3 天一次）
#   certctl.sh deploy   acme.sh 签发 / 续期后的 reloadcmd：复制证书给 Mihomo 与面板，有变化时按需重启 Mihomo
#
# 申请方式（CERT_MODE）：
#   port  端口模式（默认）：申请/续期时临时使用 80 端口
#   dns   DNS API 模式：使用 Cloudflare API Token（CF_Token），无需占用 80/443 端口，支持 *.泛域名
#   manual 手动证书：用户自己把证书放进 /etc/clashgate/certs/；这里只校验，不申请、不续期
# 证书来源（TLS）：
#   production  Let's Encrypt 正式证书（默认）
#   staging     Let's Encrypt 测试证书
#   internal    本机自签证书（开发用，不走 ACME）
# 部署结果：/etc/clashgate/certs/{fullchain,privkey}.pem（root:mihomo 0640），Mihomo 入站与面板共用。
# 不生成任何临时自签证书（1.48 起）：申请失败就是失败，安装会停止，已安装的服务器保留原来的证书。
# 1.48 之前的版本在申请失败时会写入临时自签证书（CN 为 TEMP_CN）；遇到它时这里按「尚未签发」处理并重新申请。
# 退出码：0 = 证书已就绪，1 = 失败。
# 申请 / 续期失败时把原因写进 /etc/clashgate/cert-failed（面板「HTTPS 证书」页显示），成功后删除；
# 格式：失败时间（epoch）、证书方式、连续失败次数，之后是提示和 acme.sh 输出。
set -Eeuo pipefail

CS_ROOT=${CLASHGATE_ROOT:-}/etc/clashgate
ENV_FILE=$CS_ROOT/clashgate.env
ACME_HOME=$CS_ROOT/acme.sh             # acme.sh 程序、账户与证书（--home）
LIVE=$ACME_HOME/live                   # acme.sh 安装证书的位置（--fullchain-file / --key-file）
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

# 输出语言与 clashgate 命令行一致（CLASHGATE_LANG > 已保存的语言 > LANG）；面板调用时固定为中文，便于解析失败原因
CS_LANG_FILE=${CS_LANG_FILE:-$ENV_FILE}
# shellcheck source=lib/i18n.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib/i18n.sh"
say() { _tr_msg "$*"; builtin echo "certctl: $REPLY"; }
err() {
  [[ -n $RUN_LOG ]] && builtin echo "certctl: $*" >>"$RUN_LOG"   # untranslated, so the panel can parse it
  _tr_msg "$*"; builtin echo "certctl: $REPLY" >&2
}

[[ -r $ENV_FILE ]] || { err "缺少配置文件 $ENV_FILE"; exit 1; }
while IFS='=' read -r _k _v; do
  _v=${_v%\"}; _v=${_v#\"}
  case "$_k" in
    DOMAIN|SERVER_IP|TLS|CERT_MODE|CF_TOKEN|EMAIL|REPO_NAME|CLASHGATE_LANG|CS_ACME_SERVER|CS_ACME_INSECURE|CS_DNS_HOOK|CS_DNSSLEEP)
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
ACTION=${1:-renew}
FORCE_ISSUE=0
if [[ $ACTION == reissue ]]; then
  ACTION=issue
  FORCE_ISSUE=1
  # Optional overrides from the panel / CLI so clashgate.env stays untouched until reissue succeeds
  # (avoids racing clashgate-cert.timer during a domain/mode/token switch).
  if [[ -n ${CS_DOMAIN_OVERRIDE:-} ]]; then
    DOMAIN=$CS_DOMAIN_OVERRIDE
  fi
  case ${CS_CERT_MODE_OVERRIDE:-} in
    port|dns) CERT_MODE=$CS_CERT_MODE_OVERRIDE ;;
  esac
  if [[ -n ${CS_CF_TOKEN_OVERRIDE+x} && $CERT_MODE == dns ]]; then
    CF_TOKEN=$CS_CF_TOKEN_OVERRIDE
  fi
fi
AUTO=0
if [[ $ACTION == auto ]]; then   # the daily timer: renew, with back-off after failures (below)
  ACTION=renew
  AUTO=1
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

# 只有 Mihomo 配置里引用了证书才需要重启；面板按文件变化自动换证书，不需要重启。
restart_mihomo() {
  systemctl is-active --quiet mihomo || return 0
  grep -qE "($DEST/|certs/)" "$MIHOMO_CONF" 2>/dev/null || return 0
  systemctl restart mihomo && say "已重启 Mihomo 以加载新证书" || err "重启 Mihomo 失败"
}

pubkey_sum() { openssl pkey "$@" -passin pass: -pubout -outform DER </dev/null 2>/dev/null | openssl dgst -sha256 -r | cut -d' ' -f1; }

valid_pair() { # valid_pair <crt> <key>：证书未过期、包含本域名或 IP、与私钥匹配
  local crt=$1 key=$2 a b
  [[ -s $crt && -s $key ]] || { err "证书文件为空：$crt"; return 1; }
  openssl x509 -noout -checkend 0 -in "$crt" >/dev/null 2>&1 || { err "证书已过期或无法解析：$crt"; return 1; }
  if ((IS_IP)); then
    openssl x509 -noout -checkip "$BASE_DOMAIN" -in "$crt" 2>/dev/null | grep -q 'does match' \
      || { err "证书不包含 IP $BASE_DOMAIN：$crt"; return 1; }
  else
    openssl x509 -noout -checkhost "$BASE_DOMAIN" -in "$crt" 2>/dev/null | grep -q 'does match' \
      || { err "证书不包含域名 $BASE_DOMAIN：$crt"; return 1; }
  fi
  a=$(openssl x509 -noout -pubkey -in "$crt" 2>/dev/null | pubkey_sum -pubin)
  b=$(pubkey_sum -in "$key")
  [[ -n $a && $a == "$b" ]] || { err "证书与私钥不匹配：$crt"; return 1; }
}

deploy() { # deploy <crt> <key> -> 有变化返回 0，未变化返回 2，无效返回 1（无效时保留原证书）
  local crt=$1 key=$2
  valid_pair "$crt" "$key" || return 1
  install -d -m 750 -o root -g mihomo "$DEST"
  if [[ -f $DEST/fullchain.pem && -f $DEST/privkey.pem ]] && cmp -s "$crt" "$DEST/fullchain.pem" && cmp -s "$key" "$DEST/privkey.pem"; then
    chown root:mihomo "$DEST/fullchain.pem" "$DEST/privkey.pem" 2>/dev/null || true
    chmod 640 "$DEST/fullchain.pem" "$DEST/privkey.pem" 2>/dev/null || true
    return 2
  fi
  install -m 640 -o root -g mihomo "$crt" "$DEST/fullchain.pem.new"
  install -m 640 -o root -g mihomo "$key" "$DEST/privkey.pem.new"
  mv -f "$DEST/privkey.pem.new" "$DEST/privkey.pem"
  mv -f "$DEST/fullchain.pem.new" "$DEST/fullchain.pem"
  local end; end=$(openssl x509 -noout -enddate -in "$DEST/fullchain.pem" | cut -d= -f2)
  say "证书已更新 -> $DEST（到期：$end）"
  return 0
}

deploy_live() { # acme.sh 输出 -> /etc/clashgate/certs；重复调用无副作用
  [[ -f $LIVE/fullchain.pem && -f $LIVE/privkey.pem ]] || { err "$LIVE 中没有证书"; return 1; }
  local drc=0
  deploy "$LIVE/fullchain.pem" "$LIVE/privkey.pem" || drc=$?
  if ((drc == 0)); then restart_mihomo; return 0; fi
  ((drc == 2)) && return 0
  return 1
}

selfsign() { # selfsign <dir> <CN> <days>：仅供 TLS=internal（开发调试用的本机 CA），正式安装不会用到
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

case $ACTION in
  deploy)   # 由 acme.sh 在持有锁的 issue / renew 过程中调用，这里不能再加锁
    rc=0; deploy_live || rc=$?; exit "$rc" ;;
  issue|renew|reissue) ;;
  *) err "用法：certctl.sh issue|renew|reissue|auto|deploy"; exit 1 ;;
esac

# 安装、定时续期和面板可能同时运行：串行化
exec 9>"$LOCK_FILE"
flock -w 600 9 || { err "另一个证书任务仍在运行"; exit 1; }

if [[ $CERT_MODE == manual ]]; then
  valid_pair "$DEST/fullchain.pem" "$DEST/privkey.pem" || exit 1
  chown root:mihomo "$DEST/fullchain.pem" "$DEST/privkey.pem" 2>/dev/null || true
  chmod 640 "$DEST/fullchain.pem" "$DEST/privkey.pem"
  end=$(openssl x509 -noout -enddate -in "$DEST/fullchain.pem" | cut -d= -f2)
  say "手动证书校验正常：$DEST（到期：$end）"
  exit 0
fi

if [[ $TLS == internal ]]; then   # 开发用：本机自签，不走 ACME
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

# 1.47: the timer slows down after failed requests: domain certs wait min(n, 3) days from the last
# attempt (2 h early for jitter); short-lived (~160 h) IP certs retry every 6 h so they never expire
# during backoff. The panel and the installer always run.
if ((AUTO)) && [[ -f $FAILED_FILE ]]; then
  last_at='' fails=''
  { read -r last_at; read -r _; read -r fails; } <"$FAILED_FILE" 2>/dev/null || true
  if [[ $last_at =~ ^[0-9]+$ && $fails =~ ^[0-9]+$ ]] && ((fails > 0)); then
    if ((IS_IP)); then
      if (($(date +%s) - last_at < 5 * 3600)); then
        exit 0
      fi
    else
      wait_days=$((fails < 3 ? fails : 3))
      if (($(date +%s) - last_at < wait_days * 86400 - 7200)); then
        exit 0
      fi
    fi
  fi
fi

# 1.47: from here on a failure is a failed certificate request: keep its reason for the panel
RUN_LOG=$(mktemp)
record_result() {
  local rc=$1
  if ((rc == 0)); then
    rm -f "$FAILED_FILE"
  else
    local fails=''
    [[ -f $FAILED_FILE ]] && fails=$(sed -n '3p' "$FAILED_FILE" 2>/dev/null)
    [[ $fails =~ ^[0-9]+$ ]] || fails=0
    {
      date +%s
      builtin echo "$CERT_MODE"
      builtin echo $((fails + 1))   # failures in a row (the daily timer backs off on it)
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
# 手动证书模式安装的机器没有 acme.sh：从面板切换到自动证书时按固定版本补装（同 lib/cert.sh install_acme）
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
acme() { # acme.sh 签发成功时会把整张证书 PEM 打到输出里：去掉，日志更易读（同时留一份给失败原因）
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
if [[ -n "${CS_ACME_SERVER:-}" ]]; then server=$CS_ACME_SERVER api=$CS_ACME_SERVER; fi   # 开发用：本地 pebble 等
extra=()
[[ -n "${CS_ACME_INSECURE:-}" ]] && extra+=(--insecure)

# DNS API 模式：申请前确认 Token 能在 Cloudflare 里找到域名所在的区域（acme.sh 的 dns_cf 也是这样找的，
# 找不到时它只报 invalid domain）。连不上 Cloudflare API 时不拦，交给 acme.sh。
cf_zone_check() {
  local d=$BASE_DOMAIN resp code body
  [[ -z ${CS_DNS_HOOK:-} && -z ${CS_ACME_SERVER:-} ]] || return 0   # 开发 / 测试用的 DNS 钩子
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

# 换过域名或 IP 重装后，acme.sh 里可能还留着旧记录：删掉，免得 --cron 定时为它申请失败
for d in "$ACME_HOME"/*/; do
  [[ -d $d ]] || continue
  n=$(basename "$d"); n=${n%_ecc}
  case $n in ca|deploy|dnsapi|notify|live|internal) continue ;; esac
  [[ $n == "$BASE_DOMAIN" ]] && continue
  [[ -f $d/$n.conf ]] || continue
  rm -rf "$d" "${d%/}.ari" && say "已移除旧域名的证书记录：$n"
done

dns_hook=${CS_DNS_HOOK:-dns_cf}
if [[ $CERT_MODE == dns ]]; then want_webroot=$dns_hook; else want_webroot=no; fi
want_profile=""
((IS_IP)) && want_profile=shortlived

conf=$ACME_HOME/${BASE_DOMAIN}_ecc/$BASE_DOMAIN.conf
saved() { [[ -f $conf ]] || return 0; sed -n "s/^$1='\(.*\)'\$/\1/p" "$conf" | tail -n1; }
saved_api=$(saved Le_API)
saved_webroot=$(saved Le_Webroot)
saved_profile=$(saved Le_Certificate_Profile)
issued=0
[[ -n $(saved Le_CertCreateTime) && -f $ACME_HOME/${BASE_DOMAIN}_ecc/fullchain.cer ]] && issued=1

# 已签发过且来自同一 CA / 同一申请方式 / 同一 profile：交给 acme.sh 判断是否到期（支持 ARI；IP 短期证书约 4 天自动续期）
if [[ $ACTION == renew ]] && ((issued)) && [[ $saved_api == "$api" && $saved_webroot == "$want_webroot" && $saved_profile == "$want_profile" ]] && ! is_temp; then
  rc=0
  acme --cron "${extra[@]}" || rc=$?
  deploy_live || true   # 自愈：/etc/clashgate/certs 被误删 / 改动时重新部署（无变化时什么也不做）
  if ((rc != 0)); then
    err "续期失败；当前证书仍可用到 $(openssl x509 -noout -enddate -in "$DEST/fullchain.pem" 2>/dev/null | cut -d= -f2)"
  fi
  exit "$rc"
fi

mode_args=()
if [[ $CERT_MODE == dns ]]; then
  [[ -n ${CF_TOKEN:-} ]] || { err "DNS API 模式缺少 Cloudflare API Token"; exit 1; }
  mode_args=(--dns "$dns_hook")
  [[ -n ${CS_DNSSLEEP:-} ]] && mode_args+=(--dnssleep "$CS_DNSSLEEP")
  mode_zh="DNS API 模式"
else
  # 端口模式：standalone 需要临时占用 80 端口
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
  2) acme --install-cert -d "$BASE_DOMAIN" --ecc "${inst[@]}" >/dev/null || true ;;   # 证书仍有效，跳过签发
  *)
    err "证书申请失败，请查看上方 acme.sh 的具体错误"
    exit 1 ;;
esac
deploy_live || true
if is_temp || ! valid_pair "$DEST/fullchain.pem" "$DEST/privkey.pem"; then
  err "证书已签发但未能部署到 $DEST"; exit 1
fi
exit 0
