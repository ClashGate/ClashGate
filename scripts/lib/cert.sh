# shellcheck shell=bash
# ClashGate certificate modes: automatic ACME (port / Cloudflare DNS API) and manual certificates

# ------------------------------------------------------------ cert mode
preflight_cert() {
  [[ -n ${PANEL_PORT:-} ]] || PANEL_PORT=$(rand_port)
  [[ -n ${CONTROLLER_PORT:-} ]] || CONTROLLER_PORT=$(rand_port)
  [[ $PANEL_PORT =~ ^[0-9]+$ ]] && ((10#$PANEL_PORT >= 1 && 10#$PANEL_PORT <= 65535)) || die "管理面板端口无效：$PANEL_PORT"
  [[ $CONTROLLER_PORT =~ ^[0-9]+$ ]] && ((10#$CONTROLLER_PORT >= 1 && 10#$CONTROLLER_PORT <= 65535)) || die "Mihomo 控制端口无效：$CONTROLLER_PORT"
  [[ $PANEL_PORT != "$CONTROLLER_PORT" ]] || die "管理面板端口不能与 Mihomo 控制端口（$CONTROLLER_PORT）相同"
  local busy
  busy=$(ss -Hltnp "sport = :$PANEL_PORT or sport = :$CONTROLLER_PORT" 2>/dev/null || true)
  [[ -z $busy ]] || die "端口 $PANEL_PORT / $CONTROLLER_PORT 已被占用，请先停止占用程序：" "$busy"
  [[ $CERT_MODE != manual ]] || return 0
  if [[ ${CERT_MODE:-port} == port && ($PANEL_PORT == 80 || $CONTROLLER_PORT == 80) ]]; then
    die "端口模式需要保留 TCP 80 给证书续期，请更换面板或控制端口"
  fi
  if [[ -z $DOMAIN && ${USE_IP_CERT:-0} == 1 ]]; then
    DOMAIN=$SERVER_IP
    DOMAIN_SET=1
  fi
  [[ -n $DOMAIN ]] || die "证书模式需要域名或公网 IP"
  DOMAIN=${DOMAIN#"${DOMAIN%%[![:space:]]*}"}
  DOMAIN=${DOMAIN%"${DOMAIN##*[![:space:]]}"}
  if [[ $DOMAIN == \[*\] ]]; then
    local _inner=${DOMAIN#[}; _inner=${_inner%]}
    [[ $_inner == *:* ]] && DOMAIN=$_inner
  fi
  DOMAIN=${DOMAIN,,}
  if is_ip "$DOMAIN" && command -v python3 >/dev/null 2>&1; then
    DOMAIN=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_address(sys.argv[1]))' "$DOMAIN" 2>/dev/null || printf '%s' "$DOMAIN")
  fi
  if [[ ${CERT_MODE:-port} == dns ]]; then
    if is_ip "$DOMAIN"; then die "IP 证书不支持「DNS API 模式」，请改用「IP 证书模式」或「手动证书模式」"; fi
    [[ $DOMAIN =~ $WILDCARD_DOMAIN_RE ]] || die "域名格式不正确：$DOMAIN"
    [[ $TLS == internal || -n ${CF_TOKEN:-} ]] || die "DNS API 模式需要提供 Cloudflare API Token"
  else
    [[ $DOMAIN != \*.* ]] || die "通配符域名（$DOMAIN）仅支持「DNS API 模式」或「手动证书模式」"
    if is_ip "$DOMAIN"; then
      if [[ $TLS != internal && -z ${CS_ACME_SERVER:-} ]] && ! is_public_ip "$DOMAIN"; then
        die "IP 证书需要公网 IP（不支持内网 / 保留地址）：$DOMAIN"
      fi
    else
      [[ $DOMAIN =~ $DOMAIN_RE ]] || die "域名格式不正确：$DOMAIN"
    fi
    busy=$(ss -Hltnp 'sport = :80' 2>/dev/null || true)
    [[ -z $busy ]] || die "80 端口已被其他程序占用（端口模式申请证书需要临时占用 80 端口），请先停止占用程序或改用「DNS API 模式」/「手动证书模式」：" "$busy"
  fi
}

check_dns() {
  # Internal self-signed, DNS API, and manual modes do not need local A/AAAA pre-checks
  [[ $TLS == internal || ${CERT_MODE:-port} == dns || ${CERT_MODE:-port} == manual ]] && return 0
  if is_ip "$DOMAIN"; then
    local mine=""
    if [[ $DOMAIN == *:* ]]; then
      mine=$(ip -6 addr show scope global 2>/dev/null | awk '/inet6/{sub(/\/.*/, "", $2); print tolower($2)}' || true)
    else
      mine=$(ip -4 addr show scope global 2>/dev/null | awk '/inet /{sub(/\/.*/, "", $2); print $2}' || true)
    fi
    if [[ -n ${CS_ACME_SERVER:-} || ${DOMAIN,,} == "${SERVER_IP,,}" ]] || grep -qxF "${DOMAIN,,}" <<<"$mine"; then
      info "IP 地址确认：$DOMAIN"
      return 0
    fi
    warn "IP $DOMAIN 不是本机公网地址（本机探测：$SERVER_IP）"
    die "安装已停止：IP 证书只能为本机公网 IP 申请（本机：$SERVER_IP）"
  fi
  local ips v6 mine6 a bad6=""
  ips=$(getent ahostsv4 "$DOMAIN" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ' || true)
  # AAAA: Let's Encrypt prefers IPv6 validation, so stale AAAA records cause issuance to fail
  v6=$(getent ahostsv6 "$DOMAIN" 2>/dev/null | awk '$1 !~ /^::ffff:/ {print $1}' | sort -u || true)
  mine6=$(ip -6 addr show scope global 2>/dev/null | awk '/inet6/{sub(/\/.*/, "", $2); print $2}' || true)
  for a in $v6; do grep -qxF "$a" <<<"$mine6" || bad6+="$a "; done
  local msg=""
  if [[ $SERVER_IP == *:* ]]; then   # IPv6-only host: Let's Encrypt validates via AAAA record
    if grep -qixF "$SERVER_IP" <<<"$v6"; then
      info "域名解析正常：$DOMAIN -> $SERVER_IP"; return 0
    fi
    msg="域名 $DOMAIN 没有指向本机 $SERVER_IP 的 AAAA 记录。请添加 AAAA 记录指向本机（Cloudflare 请设为灰云 DNS only）"
  elif [[ -z $ips ]]; then
    msg="域名 $DOMAIN 无法解析。请添加 A 记录指向 $SERVER_IP（Cloudflare 请设为灰云 DNS only）"
  elif [[ " $ips " != *" $SERVER_IP "* ]]; then
    msg="域名 $DOMAIN 解析到 ${ips% }，而不是本机 $SERVER_IP。若是 Cloudflare 橙云请改为灰云，否则端口模式无法申请证书"
  elif [[ -n $bad6 ]]; then
    msg="域名 $DOMAIN 有 AAAA 记录 ${bad6% }，但它不是本机的 IPv6 地址。Let's Encrypt 会优先用 IPv6 验证，请删除该 AAAA 记录（或改为本机 IPv6）"
  else
    info "域名解析正常：$DOMAIN -> $SERVER_IP"; return 0
  fi
  warn "$msg"
  # 1.48: no temporary certificate any more, so a wrong record stops here, before anything is installed
  if [[ $SERVER_IP == *:* ]]; then
    die "安装已停止：域名解析不正确。请把域名 AAAA 记录指向 $SERVER_IP，解析生效后重新运行安装命令"
  fi
  die "安装已停止：域名解析不正确。请把域名 A 记录指向 $SERVER_IP，解析生效后重新运行安装命令"
}

auto_discover_manual_cert() {
  local dir=$CONF_DIR/certs f
  [[ -d $dir ]] || return 0
  if [[ ! -s $dir/fullchain.pem ]]; then
    for f in "$dir"/fullchain.* "$dir"/cert.pem "$dir"/*.crt "$dir"/*.cer "$dir"/*.pem; do
      [[ -s $f && $f != "$dir/privkey.pem" && $f != *.key ]] || continue
      if grep -q 'BEGIN CERTIFICATE' "$f" 2>/dev/null; then
        cp -f "$f" "$dir/fullchain.pem"; break
      fi
    done
  fi
  if [[ ! -s $dir/privkey.pem ]]; then
    for f in "$dir"/privkey.* "$dir"/key.pem "$dir"/*.key "$dir"/*.pem; do
      [[ -s $f && $f != "$dir/fullchain.pem" ]] || continue
      if grep -qE 'BEGIN (EC |RSA |ENCRYPTED )?PRIVATE KEY' "$f" 2>/dev/null; then
        cp -f "$f" "$dir/privkey.pem"; break
      fi
    done
  fi
}

check_manual_cert_files() {
  local dir=$CONF_DIR/certs crt=$CONF_DIR/certs/fullchain.pem key=$CONF_DIR/certs/privkey.pem
  auto_discover_manual_cert
  if [[ ! -s $crt || ! -s $key ]]; then
    printf '未找到有效的证书文件，请将证书放入 %s：\n  - 证书链：%s\n  - 私钥：  %s\n' "$dir" "$crt" "$key" >&2
    return 1
  fi
  cert_pair_ok "$crt" "$key" "$DOMAIN" || return 1
  chown root:mihomo "$crt" "$key" 2>/dev/null || true
  chmod 640 "$crt" "$key"
  if id mihomo >/dev/null 2>&1; then
    su -s /bin/sh mihomo -c 'test -r "$1"' _ "$key" || { printf 'mihomo 用户无法读取证书私钥：%s\n' "$key" >&2; return 1; }
  fi
  return 0
}

cert_pair_ok() { # cert_pair_ok <cert> <key> <domain>: check expiry, SAN match, and private key match; print reason to stderr on failure
  local crt=$1 key=$2 dom=${3#\*.} a b
  if ! openssl x509 -noout -checkend 0 -in "$crt" >/dev/null 2>&1; then
    printf '证书无效或已过期：%s\n' "$crt" >&2
    return 1
  fi
  if [[ -n $dom ]]; then
    if is_ip "$dom"; then
      if ! openssl x509 -noout -checkip "$dom" -in "$crt" 2>/dev/null | grep -q 'does match'; then
        printf '证书不包含 IP %s（请检查证书与所填 IP 是否一致）：%s\n' "$dom" "$crt" >&2
        return 1
      fi
    elif ! openssl x509 -noout -checkhost "$dom" -in "$crt" 2>/dev/null | grep -q 'does match'; then
      printf '证书不包含域名 %s（请检查证书与所填域名是否一致）：%s\n' "$dom" "$crt" >&2
      return 1
    fi
  fi
  a=$(openssl x509 -noout -pubkey -in "$crt" 2>/dev/null | openssl pkey -pubin -pubout -outform DER 2>/dev/null | openssl dgst -sha256 -r | cut -d' ' -f1) || a=
  b=$(openssl pkey -in "$key" -passin pass: -pubout -outform DER </dev/null 2>/dev/null | openssl dgst -sha256 -r | cut -d' ' -f1) || b=
  if [[ -z $a || $a != "$b" ]]; then
    printf '证书与私钥不匹配：%s 与 %s\n' "$crt" "$key" >&2
    return 1
  fi
  return 0
}

select_manual_cert() {
  local dest=$1 current=$2 host=$3 choice ans py rc
  local cert=${MANUAL_CERT:-} key=${MANUAL_KEY:-}
  py=$(py_bin) || die "需要 Python 3"
  install -d -m 700 "$dest" || return 1
  while :; do
    if has_tty && [[ -z $cert && -z $key ]]; then
      printf '1. 使用服务器已有证书\n2. 上传证书文件\n' >/dev/tty
      choice=$(ask '请选择 [1/2]（q 取消）：' 1)
      case $choice in
        1) cert=$(ask '证书链绝对路径：' ''); key=$(ask '私钥绝对路径：' '')
           if [[ -z $cert || -z $key ]]; then cert=""; key=""; continue; fi ;;
        2) printf '请将 fullchain.pem 和 privkey.pem 放入 %s/\n' "$dest" >/dev/tty
           ans=$(ask '放好后按回车键开始检测（输入 q 取消）：' '')
           [[ $ans == [qQ]* ]] && return 1 ;;
        q|Q) return 1 ;;
        *) continue ;;
      esac
    fi
    local args=("$LIB_DIR/panel/cg_manual.py" --root "$CS_ROOT" --dest "$dest" --current "$current" --server "$SERVER_IP" --host "$host" --cert "$cert" --key "$key")
    if has_tty; then
      rc=0
      NEW_DOMAIN=$("$py" "${args[@]}" --interactive </dev/tty) || rc=$?
      if ((rc == 2)); then return 1; fi
      if ((rc)); then cert=""; key=""; host=""; continue; fi
    else
      NEW_DOMAIN=$("$py" "${args[@]}") || die "手动证书校验失败"
    fi
    return 0
  done
}

setup_manual_cert() {
  log "校验手动证书"
  select_manual_cert "$CONF_DIR/certs" "" "$DOMAIN" || die "已取消安装"
  DOMAIN=$NEW_DOMAIN
  rm -f "$CONF_DIR/certs/sync-error"
  chown root:mihomo "$CONF_DIR/certs" "$CONF_DIR/certs/"{fullchain,privkey}.pem && chmod 750 "$CONF_DIR/certs" && chmod 640 "$CONF_DIR/certs/"{fullchain,privkey}.pem || die "无法设置证书权限"
  save_env || die "无法保存证书配置"
  info "证书校验通过：$DOMAIN"
}

install_acme() { # Install pinned acme.sh into /etc/clashgate/acme.sh without touching root's crontab or profile
  log "安装证书申请工具 acme.sh"
  [[ $TLS == internal ]] && { info "开发模式（自签证书），跳过"; return 0; }
  if [[ -x $ACME_HOME/acme.sh ]] && "$ACME_HOME/acme.sh" --home "$ACME_HOME" --version 2>/dev/null | grep -q "v$ACMESH_VERSION"; then
    info "已存在 acme.sh v$ACMESH_VERSION"; return 0
  fi
  acme_fetch_install "$ACME_HOME" "$ACMESH_VERSION" "${EMAIL:-}" \
    || die "acme.sh v$ACMESH_VERSION 下载或安装失败（请确认服务器可以访问 GitHub）"
  info "已安装 acme.sh v$ACMESH_VERSION -> $ACME_HOME（续期由 clashgate-cert.timer 负责）"
}

issue_cert() {
  log "申请证书（$DOMAIN，$(cert_mode_label)，$(tls_label)）"
  install -d -m 700 "$ACME_HOME"
  install -m 644 "$LIB_DIR/scripts/init/clashgate-cert.service" "$LIB_DIR/scripts/init/clashgate-cert.timer" \
    /etc/systemd/system/
  systemctl daemon-reload
  local out rc=0
  out=$("$LIB_DIR/scripts/certctl.sh" issue 2>&1) || rc=$?
  ( umask 077; builtin printf '%s\n' "$out" > "$CS_ETC/cert-install.log" )
  if ((rc != 0)); then
    # Keep the actual diagnostic even when it does not contain "error" (e.g. key-length rejection).
    builtin printf '%s\n' "$out" | tail -n 12 >&2
    # 1.48: no temporary self-signed certificate: stop. Nodes are not generated yet (do_install issues the
    # certificate first), so running the install command again after the fix is a clean install.
    die "证书申请失败，安装已停止。请根据上方错误修复后重新运行安装命令（完整日志：$CS_ETC/cert-install.log）"
  fi
  rm -f "$CONF_DIR/certs/source.json" "$CONF_DIR/certs/sync-error"
  info "证书已就绪：$CONF_DIR/certs/（$(cert_issuer)，到期 $(cert_enddate)；Mihomo 与面板共用）"
  su -s /bin/sh mihomo -c 'test -r "$1"' _ "$CONF_DIR/certs/privkey.pem" || die "mihomo 用户无法读取证书私钥"
  systemctl enable --now clashgate-cert.timer >/dev/null 2>&1
}

cert_is_temp() { openssl x509 -noout -subject -in "$CONF_DIR/certs/fullchain.pem" 2>/dev/null | grep -q 'clashgate temporary'; }

cert_enddate() { openssl x509 -noout -enddate -in "$CONF_DIR/certs/fullchain.pem" 2>/dev/null | cut -d= -f2; }

cert_issuer() { # Issuer CN (e.g. R11 / E7 / Fake LE Intermediate X1)
  openssl x509 -noout -issuer -in "$CONF_DIR/certs/fullchain.pem" 2>/dev/null | sed -n 's/.*CN *= *\([^,/]*\).*/\1/p'
}

cert_days_left() { # Whole days remaining; empty if no certificate
  local end
  end=$(cert_enddate); [[ -n $end ]] || return 0
  echo $((($(date -d "$end" +%s) - $(date +%s)) / 86400))
}

cert_last_run() { # Last automatic renewal result from cert-failed or systemd
  local res ts epoch
  if [[ -f $CS_ROOT/cert-failed ]]; then
    epoch=$(sed -n '1p' "$CS_ROOT/cert-failed" 2>/dev/null || true)
    if [[ $epoch =~ ^[0-9]+$ ]]; then
      ts=$(date -d "@$epoch" '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo "$epoch")
    else
      ts="n/a"
    fi
    printf '\033[1;31m失败\033[0m（%s，clashgate log 查看原因）' "$ts"
    return 0
  fi
  res=$(systemctl show clashgate-cert.service -p Result --value 2>/dev/null || true)
  ts=$(systemctl show clashgate-cert.service -p ExecMainExitTimestamp --value 2>/dev/null || true)
  [[ -n $ts && $ts != n/a ]] || { echo "尚未运行"; return 0; }
  if [[ $res == success ]]; then printf '成功（%s）' "$ts"; else printf '\033[1;31m失败\033[0m（%s，clashgate log 查看原因）' "$ts"; fi
}
