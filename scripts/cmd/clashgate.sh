#!/usr/bin/env bash
# clashgate management CLI (symlinked to /usr/local/bin/clashgate after installation)
# No argument: installed -> interactive menu (zh/en/ru); not installed -> install. Run `clashgate help` for all subcommands.
set -Eeuo pipefail

ORIG_ARGS=("$@")
CS_HOME=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)
for _lib in common acme core cert panel; do
  # shellcheck source=/dev/null
  . "$CS_HOME/scripts/lib/$_lib.sh"
done
trap 'die "执行中断：脚本第 $LINENO 行的命令没有成功（$BASH_COMMAND）。多数是网络或软件源暂时不可用，可以稍后重新运行；仍然失败时请带上以上输出到 GitHub Issues 反馈"' ERR
if [[ -n ${CS_BOOTSTRAP_TMP:-} ]]; then trap 'rm -rf "$CS_BOOTSTRAP_TMP"' EXIT; fi

usage() {
  if [[ $CS_LANG == en ]]; then
    cat <<EOF
ClashGate (clashgate) - proxy server management command (v$CS_VERSION)

Usage: clashgate [subcommand]
  (no argument)     open the interactive menu
  status            show status (services, ports, certificate)
  info              show node config (proxies snippet, client config dir, subscription link)
  sub               show the subscription link (certificate modes)
  reset-sub         change the subscription link; the old link stops working immediately
  reset-password    reset the panel password (random)
  cert [domain]     change certificate, preserving nodes and subscription tokens
  restart           restart the core
  update            update core, scripts and panel
  log               show recent logs
  lang [zh|en|ru]   switch and save the CLI language (no argument: choose from a list)
  uninstall         uninstall
  install           reinstall (choose the mode when prompted)
  help              show this help

Language: clashgate lang zh|en|ru saves it; CLASHGATE_LANG=zh|en|ru overrides it for one run
One-click install: curl -fsSL $INSTALL_RAW_URL | bash
EOF
    return 0
  fi
  if [[ $CS_LANG == ru ]]; then
    cat <<EOF
ClashGate (clashgate) - команда управления прокси-сервером (v$CS_VERSION)

Использование: clashgate [подкоманда]
  (без аргументов)  открыть интерактивное меню
  status            показать состояние (службы, порты, сертификат)
  info              показать конфигурацию узлов (фрагмент proxies, каталог клиента, ссылка подписки)
  sub               показать ссылку подписки (режимы с сертификатом)
  reset-sub         сменить ссылку подписки; старая ссылка сразу перестаёт работать
  reset-password    сбросить пароль панели (случайный)
  cert [домен]      сменить сертификат, сохранив узлы и токен подписки
  restart           перезапустить ядро
  update            обновить ядро, скрипты и панель
  log               показать последние журналы
  lang [zh|en|ru]   сменить и сохранить язык командной строки (без аргумента: выбор из списка)
  uninstall         удалить
  install           переустановить (режим выбирается в диалоге)
  help              показать эту справку

Язык: clashgate lang zh|en|ru сохраняет выбор; CLASHGATE_LANG=zh|en|ru действует только на один запуск
Установка одной командой: curl -fsSL $INSTALL_RAW_URL | bash
EOF
    return 0
  fi
  cat <<EOF
ClashGate (clashgate) —— 代理服务端管理命令 (v$CS_VERSION)

用法：clashgate [子命令]
  （不带参数）       打开交互菜单
  status            查看运行状态（服务、端口、证书）
  info              查看节点配置（proxies 片段、客户端配置目录、订阅链接）
  sub               查看订阅链接（证书模式）
  reset-sub         更换订阅链接，旧链接立即失效
  reset-password    重置面板密码（随机生成）
  cert [域名]       更换域名并申请新证书，保留节点和订阅令牌
  restart           重启内核
  update            更新内核、脚本与面板
  log               查看最近日志
  lang [zh|en|ru]   切换并保存命令行语言（不带参数时从列表选择）
  uninstall         卸载
  install           重新安装（按提示选择模式）
  help              显示本帮助

语言：clashgate lang zh|en|ru 切换并保存；CLASHGATE_LANG=zh|en|ru 只对本次运行生效
一键安装：curl -fsSL $INSTALL_RAW_URL | bash
EOF
}

normalize_domain_input() {
  local d=${1:-}
  d=${d#"${d%%[![:space:]]*}"}
  d=${d%"${d##*[![:space:]]}"}
  if [[ $d == \[*\] ]]; then
    local inner=${d#[}; inner=${inner%]}
    [[ $inner == *:* ]] && d=$inner
  fi
  d=${d,,}
  if is_ip "$d" && command -v python3 >/dev/null 2>&1; then
    d=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_address(sys.argv[1]))' "$d" 2>/dev/null || builtin printf '%s' "$d")
  fi
  builtin printf '%s' "$d"
}

interactive_setup() {
  has_tty || return 0
  local menu=0 c
  if ((!MODE_SET)); then
    menu=1
    printf '\n\033[1mClashGate v%s 一键安装\033[0m\n\n' "$CS_VERSION"
    printf '请选择安装模式：\n'
    printf '  1) 无证书模式（默认）：仅 VLESS Reality 节点，安装后输出客户端配置\n'
    printf '  2) 自动证书模式：自动申请 Let'\''s Encrypt 证书（端口模式 / DNS API），提供 HTTPS 管理面板和订阅链接\n'
    printf '  3) 手动证书模式：使用已有证书或上传文件，校验通过后提供 HTTPS 管理面板和订阅链接\n'
    while :; do
      c=$(ask '请输入 [1/2/3]（回车默认 1）：' 1)
      case $c in
        1) MODE=no-cert; break ;;
        2) MODE=auto-cert; break ;;
        3) MODE=auto-cert; CERT_MODE=manual; CERT_MODE_SET=1; break ;;
        *) printf '请输入 1、2 或 3\n' ;;
      esac
    done
  fi
  [[ $MODE == auto-cert ]] || return 0
  if ((!CERT_MODE_SET)) && ((menu)); then
    printf '\n请选择证书方式：\n'
    printf '  1) 端口模式（默认）：申请/续期时临时占用 80 端口（需将域名解析到本机并放行 TCP 80）\n'
    printf '  2) DNS API 模式：使用 Cloudflare API Token 验证（无需占用 80/443 端口，支持 *.泛域名）\n'
    printf '  3) IP 证书模式：免域名、免 Cloudflare，直接用本机公网 IP 申请短期证书（需放行 TCP 80）\n'
    while :; do
      c=$(ask '请输入 [1/2/3]（回车默认 1）：' 1)
      case $c in
        1) CERT_MODE=port; break ;;
        2) CERT_MODE=dns; break ;;
        3) CERT_MODE=port; USE_IP_CERT=1; break ;;
        *) printf '请输入 1、2 或 3\n' ;;
      esac
    done
  fi
  if ((USE_IP_CERT)) && [[ $CERT_MODE == port ]]; then
    : # Public IP will be filled into DOMAIN automatically after detect_ip
  elif [[ $CERT_MODE == manual ]]; then
    : # Read SANs once the upload directory exists.
  elif [[ $CERT_MODE == dns ]]; then
    while :; do
      [[ -n $DOMAIN ]] && DOMAIN=$(normalize_domain_input "$DOMAIN")
      if [[ -n $DOMAIN && $DOMAIN =~ $WILDCARD_DOMAIN_RE ]]; then break; fi
      [[ -n $DOMAIN ]] && printf '域名格式不正确：%s\n' "$DOMAIN"
      DOMAIN=$(ask '请输入域名（如 example.com 或 *.example.com）：' '')
    done
    while [[ -z $CF_TOKEN || $CF_TOKEN =~ [[:space:]\"\'] ]]; do
      [[ -n $CF_TOKEN ]] && printf 'API Token 不能包含空格或引号\n'
      CF_TOKEN=$(ask '请输入 Cloudflare API Token（需具备该域名的 DNS 编辑权限）：' '')
    done
  else
    while :; do
      [[ -n $DOMAIN ]] && DOMAIN=$(normalize_domain_input "$DOMAIN")
      if [[ -n $DOMAIN ]] && (is_ip "$DOMAIN" || [[ $DOMAIN =~ $DOMAIN_RE ]]); then break; fi
      if [[ $DOMAIN == \*.* ]]; then
        printf '通配符域名仅支持「DNS API 模式」或「手动证书模式」，请输入具体域名\n'
      elif [[ -n $DOMAIN ]]; then
        printf '域名格式不正确：%s\n' "$DOMAIN"
      fi
      DOMAIN=$(ask '请输入域名（需已将 A 记录解析到本机）：' '')
    done
  fi
  ((menu)) || return 0   # Skip further prompts when invoked with hidden dev flag -d
  [[ -n $PANEL_PORT ]] || PANEL_PORT=$(rand_port)
  [[ -n $CONTROLLER_PORT ]] || CONTROLLER_PORT=$(rand_port)
  printf '已分配管理面板随机空闲高端口：%s\n' "$PANEL_PORT"
  printf '已分配 Zashboard 控制接口随机空闲高端口：%s\n' "$CONTROLLER_PORT"
  # Skip certificate notification email prompt by default
  return 0
}

check_existing() {
  [[ -f $STATE ]] || return 0
  if has_tty; then
    [[ $(ask '检测到已安装 ClashGate，是否卸载后重新安装？节点和密钥都会重新生成（已加入集群时会先退出集群） [y/N]：' n) == [yY]* ]] \
      || { printf '已取消。查看现有节点：clashgate info\n'; exit 0; }
  else
    die "已安装（存在 $STATE）。查看节点：clashgate info；如需重装请在终端中运行 clashgate install"
  fi
  printf '正在卸载旧的安装……\n'
  ( CS_IN_REINSTALL=1 do_uninstall ) >/dev/null
}

# ------------------------------------------------------------ verify / output
verify() {
  log "检查运行状态"
  sleep 2
  systemctl is-active --quiet mihomo || { journalctl -u mihomo -n 20 --no-pager >&2; die "mihomo 服务未能启动"; }
  local name port rest ss_out
  ss_out=$(ss -ltn 2>/dev/null || true)
  while IFS=$'\t' read -r name port rest; do
    grep -q ":$port " <<<"$ss_out" || die "节点 $name 未在端口 $port 监听"
  done < "$STATE"
  [[ $MODE == auto-cert ]] || return 0
  grep -q ":$CONTROLLER_PORT " <<<"$ss_out" || die "Mihomo 控制接口未在端口 $CONTROLLER_PORT 监听"
  local i h uh p lo=127.0.0.1 sub_body
  h=$(panel_host); uh=$(url_host "$h"); p=$(panel_port)
  [[ ${SERVER_IP:-} == *:* || $h == *:* ]] && lo='[::1]'
  for ((i = 0; i < 10; i++)); do panel_https_ok /healthz >/dev/null && break; sleep 1; done
  ((i < 10)) || { journalctl -u clashgate -n 20 --no-pager >&2; die "面板未在 $p 端口响应 HTTPS"; }
  [[ -n ${SUB_TOKEN:-} ]] || SUB_TOKEN=$(panel_cfg_get sub_token)
  sub_body=$(panel_https_ok "/sub/$SUB_TOKEN/mihomo.yaml" || true)
  grep -q 'proxies:' <<<"$sub_body" || die "订阅接口没有返回 mihomo 配置"
  [[ $(curl -sk -o /dev/null -w '%{http_code}' --connect-to "$uh:$p:$lo:$p" \
    "$(panel_url)/sub/wrongtoken0000000000000000/mihomo.yaml") == 404 ]] || die "订阅接口未拒绝错误的 token"
}

print_summary() {
  local ports=()
  if [[ $MODE == auto-cert ]]; then
    [[ ${CERT_MODE:-port} == port ]] && ports+=(80)
    [[ $PANEL_PORT == 80 && ${CERT_MODE:-port} == port ]] || ports+=("$PANEL_PORT")
    ports+=("$CONTROLLER_PORT")
  fi
  mapfile -t -O "${#ports[@]}" ports < <(cut -f2 "$STATE")
  printf '\n\033[1;32m✔ 安装完成（ClashGate v%s）\033[0m\n' "$CS_VERSION"
  printf '请在云服务商防火墙放行 TCP 端口：%s\n' "${ports[*]}"
  if [[ $MODE == auto-cert ]]; then
    printf '订阅链接：\033[1;36m%s\033[0m\n' "$(sub_url)"
    printf '面板：%s\n用户名：admin\n' "$(panel_url)"
    [[ -n $PANEL_PASS ]] && printf '密码：%s（仅显示一次）\n' "$PANEL_PASS"
    if [[ ${CERT_MODE:-port} != manual && $TLS != production ]]; then
      printf '注意：当前为%s，客户端可能拒绝下载订阅\n' "$(tls_label)"
    fi
  else
    printf '节点配置（粘贴到客户端的 proxies）：\n'
    cat "$CLIENT_DIR/proxies.yaml"
  fi
  printf '运行 \033[1mclashgate\033[0m 打开菜单\n'
  if ((${#WARNINGS[@]})); then
    printf '\n\033[1;33m需要注意：\033[0m\n'; printf '  - %s\n' "${WARNINGS[@]}"
  fi
}

# ------------------------------------------------------------ actions
do_install() {
  # Installer language: on an interactive TTY with no CLASHGATE_LANG / saved language (skipped if install.sh already picked one), prompt and re-exec in the chosen language
  if [[ -z ${CLASHGATE_LANG:-} && -z ${CS_LANG_PICKED:-} && -z ${CS_LANG_SAVED:-} ]] && has_tty; then
    CLASHGATE_LANG=$(pick_lang "$CS_LANG") CS_LANG_PICKED=1 exec bash "$CS_HOME/scripts/cmd/clashgate.sh" "${ORIG_ARGS[@]}"
  fi
  CS_LANG_SAVED=$CS_LANG   # Persist the installer language as the default CLI (and panel) language
  check_os
  if [[ $CS_HOME -ef $LIB_DIR ]]; then # Running from the installed copy (`clashgate install`): stage into /tmp first so reinstall doesn't delete itself
    local tmp
    tmp=$(mktemp -d /tmp/clashgate.XXXXXX)
    for d in "${CS_TREE_PARTS[@]}"; do cp -r "$LIB_DIR/$d" "$tmp/"; done
    CS_BOOTSTRAP_TMP=$tmp CS_DEFAULT_ACTION=install exec bash "$tmp/scripts/cmd/clashgate.sh" "${ORIG_ARGS[@]}"
  fi
  interactive_setup
  check_existing
  if [[ $MODE == auto-cert ]]; then
    TOTAL=$([[ ${CERT_MODE:-port} == manual ]] && echo 10 || echo 11)
  fi
  install_deps
  if [[ $MODE == auto-cert ]]; then ensure_python; fi
  detect_ip
  if [[ $MODE == auto-cert ]] && ((USE_IP_CERT)) && [[ -z $DOMAIN ]]; then
    DOMAIN=$SERVER_IP
    DOMAIN_SET=1
  fi
  [[ $MODE == auto-cert ]] && preflight_cert
  if [[ $MODE == auto-cert ]]; then check_dns; fi   # Check early: abort before installing anything if DNS does not resolve here (1.48)
  [[ $MODE == auto-cert && -z $MIHOMO_SECRET ]] && MIHOMO_SECRET=$(openssl rand -base64 32 | tr -dc 'A-Za-z0-9' | head -c 20)
  save_env || die "无法保存证书配置"
  install_core; ensure_user || die "安装 ClashGate 文件失败"; log "安装 ClashGate 文件"; install_files || die "安装 ClashGate 文件失败"
  # 1.48: the certificate comes before the nodes. There is no temporary certificate: when it cannot be
  # issued the install stops here, before $STATE exists, so running the install command again is clean.
  if [[ $MODE == auto-cert ]]; then
    if [[ ${CERT_MODE:-port} == manual ]]; then
      setup_manual_cert
    else
      [[ ${CERT_MODE:-port} == port ]] && open_port_80; install_acme; issue_cert
    fi
  fi
  gen_nodes
  ensure_geodata || die "地理数据下载失败：$GEO_FAILED（请确认服务器可以访问 jsDelivr 或 GitHub）"
  render_server; render_client; setup_service
  if [[ $MODE == auto-cert ]]; then
    setup_panel
  fi
  open_firewall
  verify
  print_summary
}

# clashgate update: updates both Mihomo core and ClashGate itself (scripts, panel, templates, units); also called by panel upgrades and auto-update
# Optional panel telemetry. CLI updates never touch the panel job's progress.
upgrade_stage() {
  [[ ${CG_UPGRADE_STARTED:-} =~ ^[0-9]+$ ]] || return 0
  local tmp
  tmp=$(mktemp "$CS_ROOT/.upgrade-stage.XXXXXX") || return 0
  if ! printf '%s %s\n' "$CG_UPGRADE_STARTED" "$1" >"$tmp" ||
     ! mv -f "$tmp" "$CS_ROOT/upgrade_status.json.stage"; then
    rm -f "$tmp" || true
  fi
}

do_update() {
  require_installed; load_env
  if command -v flock >/dev/null 2>&1 && [[ -d /run ]]; then
    exec 8>/run/clashgate-update.lock
    flock -n 8 || die "另一个更新任务正在运行，请稍后再试"
  fi
  CS_FILES_UPDATED=0
  STEP=0; TOTAL=4
  install_deps
  if [[ $MODE == auto-cert ]]; then ensure_python; fi
  upgrade_stage core
  update_core
  upgrade_stage geo
  ensure_geodata || warn "地理数据下载失败：$GEO_FAILED（请确认服务器可以访问 jsDelivr 或 GitHub）"
  update_self
  upgrade_stage restart
  log "重启服务"
  if ! validate_conf; then
    # Restart panel if files were replaced so the old Python process never serves mismatched new dist/ assets.
    ((CS_FILES_UPDATED)) && [[ $MODE == auto-cert ]] && systemctl restart clashgate 2>/dev/null || true
    die "配置未通过校验（mihomo -t），未重启"
  fi
  # A new core binary needs a restart; otherwise a hot reload keeps the open connections.
  if ((CORE_UPDATED)) || ! systemctl is-active --quiet mihomo; then
    systemctl restart mihomo || die "mihomo 服务未能启动"
  else
    systemctl reload mihomo || systemctl restart mihomo || die "mihomo 服务未能启动"
  fi
  if [[ $MODE == auto-cert ]]; then
    systemctl restart clashgate || die "管理面板服务启动失败"
  fi
  upgrade_stage verify
  sleep 1
  info "Mihomo：$(svc_state mihomo)"
  [[ -z $CORE_NOTE ]] || warn "$CORE_NOTE"
  return 0
}

# Unapplied panel drafts: the fragments on disk already hold them, and only the panel's
# Apply Config may make them live (it also clears the pending list and syncs the subscription).
has_panel_drafts() {
  [[ -s $CS_ROOT/pending_reload.json ]] || return 1
  python3 - "$CS_ROOT/pending_reload.json" <<'PY' 2>/dev/null
import json, sys
d = json.load(open(sys.argv[1]))
sys.exit(0 if isinstance(d, dict) and (d.get("items") or d.get("sub_token") or d.get("mihomo_secret")) else 1)
PY
}

update_self() {
  log "更新 ClashGate 脚本与面板"
  local tmp
  tmp=$(mktemp -d /tmp/clashgate.XXXXXX)
  upgrade_stage download
  fetch_repo "$tmp"
  upgrade_stage install
  CS_HOME=$tmp install_files || { rm -rf "$tmp"; die "安装 ClashGate 文件失败"; }   # Replace code subdirectories under /etc/clashgate while keeping configs and certificates
  CS_FILES_UPDATED=1
  chmod 1775 "$CONF_DIR" 2>/dev/null || true   # sticky: mihomo may not replace root-owned files
  rm -rf "$tmp"
  install -m 644 "$LIB_DIR/scripts/init/mihomo.service" "$UNIT"
  if [[ $MODE == auto-cert ]]; then
    install_panel_unit
    if [[ ${CERT_MODE:-port} != manual || -f /etc/systemd/system/clashgate-cert.timer ]]; then
      install -m 644 "$LIB_DIR/scripts/init/clashgate-cert.service" \
        "$LIB_DIR/scripts/init/clashgate-cert.timer" /etc/systemd/system/
    fi
    if [[ $TLS != internal && -x $ACME_HOME/acme.sh ]]; then
      local acme_ver
      acme_ver=$(sed -n 's/^ACMESH_VERSION=\([0-9.]*\).*/\1/p' "$LIB_DIR/scripts/lib/common.sh" 2>/dev/null | head -n1)
      acme_ver=${acme_ver:-$ACMESH_VERSION}
      if ! "$ACME_HOME/acme.sh" --home "$ACME_HOME" --version 2>/dev/null | grep -q "v$acme_ver"; then
        if acme_fetch_install "$ACME_HOME" "$acme_ver" "${EMAIL:-}"; then
          info "已安装 acme.sh v$acme_ver -> $ACME_HOME（续期由 clashgate-cert.timer 负责）"
        else
          warn "acme.sh v$acme_ver 下载或安装失败（请确认服务器可以访问 GitHub）"
        fi
      fi
    fi
  fi
  systemctl daemon-reload
  if [[ $MODE == auto-cert && ${CERT_MODE:-port} != manual ]]; then
    systemctl enable clashgate-cert.timer >/dev/null 2>&1 || true
    systemctl restart clashgate-cert.timer || true   # Apply updated timer schedule immediately
  fi
  # Reassemble config using the new template; roll back if validation fails.
  # With unapplied panel drafts keep the live config.yaml and client files as they are:
  # the next Apply Config assembles them with the new template.
  render_controller
  save_env
  if ! has_panel_drafts; then
    [[ -f $CONF ]] && cp -a "$CONF" "$CONF.bak"
    assemble_config
    if validate_conf; then rm -f "$CONF.bak"; else [[ -f $CONF.bak ]] && mv -f "$CONF.bak" "$CONF"; warn "新模板生成的配置未通过校验，已保留原配置"; fi
    ( render_client ) >/dev/null 2>&1 || true   # subshell: keep the step counter of `update` intact
    rm -f "$CS_ROOT/template_refresh"
  else
    : > "$CS_ROOT/template_refresh"   # the panel assembles it once the drafts are applied or discarded
  fi
  record_update_source || true
  local ch_label=正式
  [[ ${UPDATE_CHANNEL:-} == test || ( -z ${UPDATE_CHANNEL:-} && ${REPO_BRANCH:-main} == test ) ]] && ch_label=测试
  info "ClashGate 已更新到 GitHub ${REPO_BRANCH:-main} 最新版（通道：${ch_label}）"
}

do_status() {
  require_installed; load_env
  printf '\033[1m运行状态（ClashGate v%s）\033[0m\n' "$CS_VERSION"
  printf '  安装模式：%s\n' "$(mode_label)"
  printf '  统一目录：%s\n' "$CS_ROOT"
  printf '  Mihomo：%s  %s\n' "$(svc_state mihomo)" "$("$BIN" -v 2>/dev/null | head -n1 | awk '{print $3}')"
  if [[ $MODE == auto-cert ]]; then
    if [[ ${CERT_MODE:-port} == manual ]]; then
      printf '  面板：%s（%s，端口 %s）\n' "$(svc_state clashgate)" "$(panel_url)" "$(panel_port)"
    else
      printf '  面板：%s（%s，端口 %s）    证书自动续期：%s\n' "$(svc_state clashgate)" "$(panel_url)" "$(panel_port)" "$(svc_state clashgate-cert.timer)"
    fi
    printf '  Zashboard：%s（端口 %s，API 密钥：%s）\n' "$(zashboard_url)" "$(controller_port)" "${MIHOMO_SECRET:-—}"
    if is_ip "$DOMAIN"; then
      printf '  IP：%s（证书：%s）\n' "$DOMAIN" "$(tls_label)"
    else
      printf '  域名：%s（证书：%s）\n' "$DOMAIN" "$(tls_label)"
    fi
    if cert_is_temp; then
      printf '  证书：\033[1;31m尚未签发\033[0m（旧版本留下的临时自签证书，客户端无法更新订阅；请在面板「HTTPS 证书」页立即申请）\n'
    elif [[ -f $CONF_DIR/certs/fullchain.pem ]]; then
      local days warn_days=14; days=$(cert_days_left)
      is_ip "$DOMAIN" && warn_days=1
      printf '  证书到期：%s（%s，剩余 %s 天）\n' "$(cert_enddate)" "$(cert_issuer)" "$days"
      if [[ -n $days ]] && ((days < warn_days)); then
        printf '  \033[1;33m证书即将到期\033[0m：请在面板「HTTPS 证书」页续期或更新证书\n'
      fi
    else
      printf '  证书：\033[1;31m缺失\033[0m（请在面板「HTTPS 证书」页处理）\n'
    fi
    if [[ ${CERT_MODE:-port} != manual ]]; then
      printf '  上次自动续期：%s\n' "$(cert_last_run)"
    fi
  fi
  printf '  节点端口：\n'
  local name port rest ss_out
  ss_out=$(core_sockets)
  while IFS=$'\t' read -r name port rest; do
    [[ -n $name ]] || continue
    if grep -q ":$port " <<<"$ss_out"; then printf '    %-18s %-6s \033[1;32m监听中\033[0m\n' "$name" "$port"
    else printf '    %-18s %-6s \033[1;31m未监听\033[0m\n' "$name" "$port"; fi
  done < <(cat "$STATE" 2>/dev/null; jq -r '.[] | "\(.name)\t\(.port)"' "$CS_ETC/inbounds.json" 2>/dev/null)
}

# Listening sockets of the running core only (same rule as the panel): a port another program
# holds does not count, and nothing counts while the core is stopped.
core_sockets() {
  local pid out
  systemctl is-active --quiet mihomo || return 0
  out=$(ss -Hltunp 2>/dev/null || true)
  pid=$(systemctl show -p MainPID --value mihomo 2>/dev/null || true)
  if [[ $pid =~ ^[1-9][0-9]*$ ]] && grep -q 'users:(' <<<"$out"; then
    out=$(grep -F "pid=$pid," <<<"$out" || true)
  fi
  builtin printf '%s\n' "$out" | sed 's/users:(.*//'
}

do_info() {
  [[ -f $STATE ]] || die "尚未安装"
  load_env
  detect_ip
  builtin echo "proxies:"
  while IFS=$'\t' read -r name port uuid priv pub sid sni dec enc; do
    [[ -n $name ]] || continue
    builtin echo "    - $(proxy_line "$name" "$port" "$uuid" "$pub" "$sid" "$sni" "${enc:-}")"
  done < "$STATE"
  if [[ -f $CS_ETC/inbounds.json ]]; then
    jq -rc '.[] | (.name // .client.name) as $n | .client | del(.["skip-cert-verify"]) | (if .type == "hysteria2" then del(.tfo) | .["fast-open"] = true else . end) | .name = $n' "$CS_ETC/inbounds.json" 2>/dev/null | while IFS= read -r c; do
      [[ -n $c ]] && builtin echo "    - $c"
    done
  fi
  printf '客户端配置目录：%s\n' "$CLIENT_DIR"
  if [[ $MODE == auto-cert ]]; then
    SUB_TOKEN=$(panel_cfg_get sub_token)
    printf '管理面板：%s（端口 %s，用户名 admin）\n' "$(panel_url)" "$(panel_port)"
    printf 'Zashboard：%s（端口 %s，API 密钥：%s）\n' "$(zashboard_url)" "$(controller_port)" "${MIHOMO_SECRET:-—}"
    [[ -n $SUB_TOKEN ]] && printf '订阅链接：%s\n' "$(sub_url)"
  fi
  return 0
}

do_sub() {
  require_installed; load_env; require_panel
  SUB_TOKEN=$(panel_cfg_get sub_token)
  [[ -n $SUB_TOKEN ]] || die "未找到订阅 token，可执行 clashgate reset-sub 生成"
  printf 'mihomo 订阅链接（链接即凭证，请勿外泄）：\n  %s\n' "$(sub_url)"
}

# A link change still waiting for the panel's Apply Config would later replace the link set here.
drop_panel_sub_draft() {
  [[ -s $CS_ROOT/pending_reload.json ]] || return 0
  python3 - "$CS_ROOT/pending_reload.json" "$CS_ROOT/pending_baseline.json" <<'PY' 2>/dev/null || true
import json, os, sys
path, baseline = sys.argv[1], sys.argv[2]
d = json.load(open(path))
if not isinstance(d, dict) or not d.get("sub_token"):
    sys.exit(0)
d["sub_token"] = ""
d["items"] = [it for it in (d.get("items") or []) if not (isinstance(it, dict) and it.get("op") == "reset-sub")]
if not (d["items"] or d.get("mihomo_secret")):
    for p in (path, baseline):
        if os.path.exists(p):
            os.remove(p)
    sys.exit(0)
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2, ensure_ascii=False)
    f.write("\n")
os.chmod(tmp, 0o600)
os.replace(tmp, path)
PY
}

do_reset_sub() {
  load_env
  [[ $MODE == auto-cert && -f $PANEL_CFG ]] || die "订阅链接仅在自动证书或手动证书模式下提供"
  PANEL_HASH=$(panel_cfg_get password_hash)
  SUB_TOKEN=$(new_sub_token)
  write_panel_cfg || die "写入管理面板配置失败"
  drop_panel_sub_draft
  systemctl restart clashgate || die "管理面板服务启动失败"
  printf '新的订阅链接（旧链接已失效）：\n  %s\n' "$(sub_url)"
}

do_reset_password() {
  load_env
  [[ $MODE == auto-cert && -f $PANEL_CFG ]] || die "未安装管理面板（仅证书模式提供）"
  set_panel_password
  rm -f "$PANEL_SESSIONS"   # sign out every browser that used the old password
  systemctl restart clashgate || die "管理面板服务启动失败"
  printf '管理面板：%s\n用户名：admin\n新密码：%s\n' "$(panel_url)" "$PANEL_PASS"
}

# clashgate cert [domain]: switch to another domain/IP and issue a new certificate. Nothing changes until the new
# certificate is ready; afterwards, like a reinstall, it leaves any cluster, removes all inbound nodes, generates a
# fresh default VLESS Reality node, and rotates both the subscription token and Zashboard API secret.
# Panel password, panel port, server outbounds, and server routing are preserved.
CERT_BAK=""
CERT_FILES=()

cert_backup() { # Snapshot files, certificates, and acme.sh state before changes (certctl removes old domain records on reissue)
  # Subcommands run with errexit off (`do_x || exit`), so every step checks its own result.
  local f
  CERT_BAK=$(mktemp -d /tmp/clashgate-cert.XXXXXX) || return 1
  trap 'rm -rf "$CERT_BAK"' EXIT
  install -d -m 700 "$CERT_BAK/files" || return 1
  for f in "${CERT_FILES[@]}"; do
    if [[ -e $f ]]; then cp -a "$f" "$CERT_BAK/files/" || return 1; fi
  done
  if [[ -d $CONF_DIR/certs ]]; then cp -a "$CONF_DIR/certs" "$CERT_BAK/certs" || return 1; fi
  if [[ -d $ACME_HOME ]]; then cp -a "$ACME_HOME" "$CERT_BAK/acme" || return 1; fi
  return 0
}

cert_restore() {
  local f b
  for f in "${CERT_FILES[@]}"; do
    b=$CERT_BAK/files/$(basename "$f")
    if [[ -e $b ]]; then cp -a "$b" "$f"; else rm -f "$f"; fi
  done
  if [[ -d $CERT_BAK/certs ]]; then rm -rf "$CONF_DIR/certs"; cp -a "$CERT_BAK/certs" "$CONF_DIR/certs"; fi
  if [[ -d $CERT_BAK/acme ]]; then rm -rf "$ACME_HOME"; cp -a "$CERT_BAK/acme" "$ACME_HOME"; fi
  return 0
}

cert_domain_ok() { # Validate new domain or IP (port mode disallows wildcards; DNS mode disallows IPs)
  if [[ ${CERT_MODE:-port} == dns ]]; then
    if is_ip "$1"; then
      printf 'IP 证书不支持「DNS API 模式」，请改用「IP 证书模式」或「手动证书模式」\n'
      return 1
    fi
    if [[ $1 =~ $WILDCARD_DOMAIN_RE ]]; then return 0; fi
  elif [[ ${CERT_MODE:-port} == manual ]]; then
    if is_ip "$1" || [[ $1 =~ $WILDCARD_DOMAIN_RE ]]; then return 0; fi
  elif [[ $1 == \*.* ]]; then
    printf '通配符域名仅支持「DNS API 模式」或「手动证书模式」，请输入具体域名\n'
    return 1
  elif is_ip "$1"; then
    if [[ $TLS == internal || -n ${CS_ACME_SERVER:-} ]] || is_public_ip "$1"; then return 0; fi
    printf 'IP 证书需要公网 IP（不支持内网 / 保留地址）：%s\n' "$1"
    return 1
  elif [[ $1 =~ $DOMAIN_RE ]]; then
    return 0
  fi
  if [[ -n $1 ]]; then printf '域名格式不正确：%s\n' "$1"; fi
  return 1
}

cert_pick_mode() { # Certificate mode prompt: pressing Enter keeps the current mode
  local c def
  case ${CERT_MODE:-port} in
    dns) def=2 ;;
    manual) def=3 ;;
    *) if is_ip "${DOMAIN:-}"; then def=4; else def=1; fi ;;
  esac
  printf '\n请选择证书方式：\n'
  printf '  1) 端口模式\n'
  printf '  2) DNS API 模式（Cloudflare）\n'
  printf '  3) 手动证书\n'
  printf '  4) IP 证书（免域名、免 Cloudflare，需放行 TCP 80）\n'
  while :; do
    c=$(ask "请输入 [1/2/3/4]（回车沿用当前：$(cert_mode_label)）：" "$def")
    case $c in
      1) CERT_MODE=port; USE_IP_CERT=0; return 0 ;;
      2) CERT_MODE=dns; USE_IP_CERT=0; return 0 ;;
      3) CERT_MODE=manual; USE_IP_CERT=0; return 0 ;;
      4) CERT_MODE=port; USE_IP_CERT=1; return 0 ;;
      *) printf '请输入 1、2、3 或 4\n' ;;
    esac
  done
}

cert_ask_domain() {
  local d
  while :; do
    case ${CERT_MODE:-port} in
      dns)    d=$(ask '请输入域名（如 example.com 或 *.example.com）：' '') ;;
      manual) d=$(ask '请输入证书对应的域名或 IP（如 example.com）：' '') ;;
      *)      d=$(ask '请输入域名（需已将 A 记录解析到本机）：' '') ;;
    esac
    d=$(normalize_domain_input "$d")
    if cert_domain_ok "$d"; then break; fi
  done
  NEW_DOMAIN=$d
}

cert_ask_token() { # DNS API mode: pressing Enter keeps the saved token if present
  local tok
  while :; do
    if [[ -n ${CF_TOKEN:-} ]]; then
      tok=$(ask 'Cloudflare API Token（回车沿用当前的 Token）：' '')
      [[ -n $tok ]] || return 0
    else
      tok=$(ask '请输入 Cloudflare API Token（需具备该域名的 DNS 编辑权限）：' '')
      [[ -n $tok ]] || continue
    fi
    if [[ ! $tok =~ [[:space:]\"\'] ]]; then CF_TOKEN=$tok; return 0; fi
    printf 'API Token 不能包含空格或引号\n'
  done
}

cert_dns_points_here() { # Port mode: Let's Encrypt must reach this host via the new domain; skip issuance if DNS doesn't match (saves rate limits)
  local ips
  [[ -n ${SERVER_IP:-} ]] || detect_ip
  [[ -n ${SERVER_IP:-} ]] || die "无法探测公网 IP，请检查服务器网络"
  if [[ $SERVER_IP == *:* ]]; then
    ips=$(getent ahostsv6 "$1" 2>/dev/null | awk '$1 !~ /^::ffff:/ {print $1}' | sort -u | tr '\n' ' ' || true)
  else
    ips=$(getent ahostsv4 "$1" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ' || true)
  fi
  ips=${ips% }
  if [[ " ${ips,,} " == *" ${SERVER_IP,,} "* ]]; then return 0; fi
  die "域名 $1 没有解析到本机 $SERVER_IP（当前解析：${ips:-—}）。请先修改 DNS 记录（Cloudflare 请设为灰云 DNS only），生效后再运行"
}

do_cert() {
  require_installed; load_env; require_panel
  local old=$DOMAIN old_mode nd=$CONF_DIR/certs.new out rc=0 busy ports=()
  # Read persisted mode from clashgate.env before any CLI override so timer enable/disable transitions stay accurate.
  old_mode=$(sed -n 's/^CERT_MODE="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' "$ENV_FILE" 2>/dev/null | tail -n1)
  old_mode=${old_mode:-port}
  NEW_DOMAIN=${ACTION_ARG:-}
  if has_panel_drafts; then die "面板里有尚未应用的修改，请先在面板点「应用配置」或「丢弃草稿」后再更换域名"; fi
  if has_tty && [[ -z ${MANUAL_CERT:-} && ${CERT_MODE_SET:-0} != 1 ]]; then
    cert_pick_mode
  elif [[ $CERT_MODE != manual && -z $NEW_DOMAIN ]] && ((!USE_IP_CERT)); then
    die "请指定新域名：clashgate cert 新域名"
  fi
  if [[ $CERT_MODE == manual ]]; then
    if [[ -n ${CS_PANEL_STAGE:-} ]]; then
      nd=$CS_PANEL_STAGE
      [[ -n $NEW_DOMAIN && -s $nd/fullchain.pem && -s $nd/privkey.pem ]] || die "缺少证书文件"
    else
      if ! select_manual_cert "$nd" "${old#\*.}" "$NEW_DOMAIN"; then
        rm -rf "$nd"
        return 0
      fi
    fi
  fi
  if [[ -z $NEW_DOMAIN ]] && ((USE_IP_CERT)); then
    detect_ip
    NEW_DOMAIN=$SERVER_IP
  fi
  if [[ -z $NEW_DOMAIN ]]; then cert_ask_domain; fi
  NEW_DOMAIN=$(normalize_domain_input "$NEW_DOMAIN")
  if ! cert_domain_ok "$NEW_DOMAIN" >&2; then
    [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
    exit 1
  fi
  if [[ $CERT_MODE != manual && $NEW_DOMAIN == "$old" && ${CERT_MODE:-port} == "$old_mode" ]]; then
    die "新域名与当前域名相同：$old"
  fi
  case ${CERT_MODE:-port} in
    port)
      if is_ip "$NEW_DOMAIN"; then
        if [[ $TLS != internal && -z ${CS_ACME_SERVER:-} ]]; then
          detect_ip
          local mine=""
          if [[ $NEW_DOMAIN == *:* ]]; then
            mine=$(ip -6 addr show scope global 2>/dev/null | awk '/inet6/{sub(/\/.*/, "", $2); print tolower($2)}' || true)
          else
            mine=$(ip -4 addr show scope global 2>/dev/null | awk '/inet /{sub(/\/.*/, "", $2); print $2}' || true)
          fi
          if [[ $NEW_DOMAIN != "${SERVER_IP,,}" ]] && ! grep -qxF "$NEW_DOMAIN" <<<"$mine"; then
            die "IP $NEW_DOMAIN 不是本机公网地址（本机：$SERVER_IP）"
          fi
        fi
      elif [[ $TLS != internal ]]; then
        cert_dns_points_here "$NEW_DOMAIN"
      fi
      busy=$(ss -Hltnp 'sport = :80' 2>/dev/null || true)
      [[ -z $busy ]] || die "80 端口已被其他程序占用（端口模式申请证书需要临时占用 80 端口），请先停止占用程序或改用「DNS API 模式」/「手动证书模式」：" "$busy" ;;
    dns)
      if has_tty; then cert_ask_token; fi
      [[ -n ${CF_TOKEN:-} ]] || die "DNS API 模式需要提供 Cloudflare API Token" ;;
    manual) ;;
  esac
  exec 7>/run/clashgate-cert.lock
  if ! flock -n 7; then
    [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
    die "另一个证书任务正在运行，请稍后再试"
  fi
  local target_url
  target_url="https://$(url_host "${NEW_DOMAIN#\*.}"):$(panel_port)"
  if has_tty && [[ $(ask "确定更换为 $target_url？节点和订阅令牌将保留，请更新客户端订阅地址 [y/N]：" n) != [yY]* ]]; then
    [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
    echo "已取消"; return 0
  fi

  STEP=0; TOTAL=5
  CERT_FILES=("$ENV_FILE" "$PANEL_CFG" "$STATE" "$CS_ETC/inbounds.json" "$FRAG_REALITY" "$FRAG_EXTRA" "$FRAG_CONTROLLER" "$CUSTOM_CONF" "$CONF" "$CS_ROOT/cert-failed")
  cert_backup || { [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true; die "无法备份当前配置，没有做任何修改"; }
  trap 'cert_restore; rm -rf "$CERT_BAK"; [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true; exit 130' INT TERM
  # 1. New certificate: restore everything on failure
  if [[ ${CERT_MODE:-port} == manual ]]; then
    log "启用 $NEW_DOMAIN 的新证书"
    install -d -m 750 "$CONF_DIR/certs"
    if ! (cd "$CONF_DIR/certs" &&
          install -m 640 -o root -g mihomo "$nd/fullchain.pem" fullchain.pem.new &&
          install -m 640 -o root -g mihomo "$nd/privkey.pem" privkey.pem.new &&
          mv -f privkey.pem.new privkey.pem && mv -f fullchain.pem.new fullchain.pem &&
          rm -f source.json && { [[ ! -f $nd/source.json ]] || install -m 600 "$nd/source.json" source.json; }); then
      cert_restore
      [[ -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
      die "无法写入新证书，已恢复原来的证书"
    fi
    chown root:mihomo "$CONF_DIR/certs" "$CONF_DIR/certs/fullchain.pem" "$CONF_DIR/certs/privkey.pem" 2>/dev/null || true
    chmod 640 "$CONF_DIR/certs/fullchain.pem" "$CONF_DIR/certs/privkey.pem"
    DOMAIN=$NEW_DOMAIN; save_env || { cert_restore; [[ -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true; die "无法保存证书配置"; }
  else
    log "申请 $NEW_DOMAIN 的证书（$(DOMAIN=$NEW_DOMAIN cert_mode_label)）"
    [[ ${CERT_MODE:-port} == port ]] && open_port_80
    out=$(CS_CERT_LOCKED=1 CS_NO_RESTART_MIHOMO=1 CS_DOMAIN_OVERRIDE="$NEW_DOMAIN" CS_CERT_MODE_OVERRIDE="${CERT_MODE:-port}" CS_CF_TOKEN_OVERRIDE="${CF_TOKEN:-}" \
      "$LIB_DIR/scripts/certctl.sh" reissue 2>&1) || rc=$?
    [[ -n ${CF_TOKEN:-} ]] && out=${out//"${CF_TOKEN}"/***}
    ( umask 077; builtin printf '%s\n' "$out" > "$CS_ETC/cert-change.log" )
    if ((rc != 0)); then
      builtin printf '%s\n' "$out" | tail -n 12 >&2 || true
      cert_restore
      die "证书申请失败，未做任何改动（完整输出：$CS_ETC/cert-change.log）"
    fi
    DOMAIN=$NEW_DOMAIN; save_env || { cert_restore; die "无法保存证书配置"; }
  fi
  # Keep the live listeners, routes, controller secret and panel credentials.
  if [[ ${NEW_DOMAIN#\*.} != "${old#\*.}" && -f $CS_ETC/inbounds.json ]]; then
    PYTHONPATH="$LIB_DIR/panel" "$(py_bin || echo python3)" -c 'import cg_inbounds, sys; cg_inbounds._rewrite_inbounds_host(sys.argv[1], sys.argv[2], sys.argv[3])' \
      "$CS_ETC/inbounds.json" "${old#\*.}" "${NEW_DOMAIN#\*.}" || true
  fi
  log "写入服务端配置"
  if ! ( render_controller && assemble_config && validate_conf ); then
    cert_restore
    systemctl restart mihomo || true
    [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
    die "新配置未通过校验（mihomo -t），已恢复原来的域名、证书和节点"
  fi
  if ! systemctl restart mihomo || ! systemctl is-active --quiet mihomo; then
    cert_restore
    systemctl restart mihomo || true
    [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]] && rm -rf "$nd" || true
    die "Mihomo 加载新证书失败，已恢复原配置"
  fi
  trap - INT TERM
  rm -f "$CONF_DIR/certs/sync-error"
  if [[ $CERT_MODE != manual ]]; then rm -f "$CONF_DIR/certs/source.json"; else rm -f "$CS_ROOT/cert-failed"; fi
  # Certificate mode changed: manual certs are not auto-renewed; other modes use clashgate-cert.timer daily
  if [[ ${CERT_MODE:-port} == manual && $old_mode != manual ]]; then
    systemctl disable --now clashgate-cert.timer >/dev/null 2>&1 || true
  elif [[ ${CERT_MODE:-port} != manual && $old_mode == manual ]]; then
    install -m 644 "$LIB_DIR/scripts/init/clashgate-cert.service" "$LIB_DIR/scripts/init/clashgate-cert.timer" /etc/systemd/system/ 2>/dev/null || true
    systemctl daemon-reload || true
    systemctl enable --now clashgate-cert.timer >/dev/null 2>&1 || true
  fi
  # The restarted HTTPS panel announces its verified origin to existing peers.
  render_client
  open_firewall
  log "重启服务"
  if [[ $CERT_MODE == manual && -z ${CS_PANEL_STAGE:-} ]]; then rm -rf "$nd"; fi
  rm -f "$CS_ROOT/template_refresh"
  if [[ ${CS_PANEL_CERT:-} != 1 ]]; then
    systemctl restart clashgate || die "管理面板服务启动失败"
    verify
  fi

  if [[ ${CERT_MODE:-port} == port ]]; then ports+=(80); fi
  if [[ ! ( $PANEL_PORT == 80 && ${CERT_MODE:-port} == port ) ]]; then ports+=("$PANEL_PORT"); fi
  ports+=("$CONTROLLER_PORT")
  mapfile -t -O "${#ports[@]}" ports < <(cut -f2 "$STATE")
  printf '\n\033[1;32m✔ 域名已更换为 %s\033[0m\n' "$NEW_DOMAIN"
  printf '请在云服务商防火墙放行 TCP 端口：%s\n' "${ports[*]}"
  printf '面板：%s\n' "$(panel_url)"
  if ((${#WARNINGS[@]})); then
    printf '\n\033[1;33m需要注意：\033[0m\n'; printf '  - %s\n' "${WARNINGS[@]}"
  fi
  return 0
}

do_restart() {
  require_installed
  validate_conf || die "当前配置未通过校验（mihomo -t），未重启"
  systemctl restart mihomo || die "mihomo 服务未能启动"
  sleep 1
  printf 'Mihomo：%s\n' "$(svc_state mihomo)"
}

do_log() {
  require_installed; load_env
  journalctl -u mihomo -n 50 --no-pager
  [[ $MODE == auto-cert ]] && { echo; journalctl -u clashgate -u clashgate-cert -n 30 --no-pager; }
  return 0
}

# clashgate lang [zh|en|ru]: switch and persist CLI language (writes CLASHGATE_LANG in clashgate.env)
do_lang() {
  require_installed
  local v=""
  if [[ -n ${LANG_ARG:-} ]]; then
    v=$(_cs_lang_norm "$LANG_ARG")
    [[ -n $v ]] || die "未知语言：$LANG_ARG（可选 zh|en|ru）"
  elif has_tty; then
    v=$(pick_lang "${CS_LANG_SAVED:-$CS_LANG}")
  else
    printf '当前命令行语言：%s。切换：clashgate lang zh|en|ru\n' "$(lang_name "$CS_LANG")"
    return 0
  fi
  save_cli_lang "$v"
  case $v in
    en) builtin printf 'CLI language set to English (saved; CLASHGATE_LANG=zh|en|ru still overrides it for one run)\n' ;;
    ru) builtin printf 'Язык командной строки: русский (сохранено; CLASHGATE_LANG=zh|en|ru по-прежнему действует на один запуск)\n' ;;
    *)  builtin printf '命令行语言已切换为中文（已保存；CLASHGATE_LANG=zh|en|ru 仍可临时覆盖本次运行）\n' ;;
  esac
  if [[ -n ${CLASHGATE_LANG:-} && $(_cs_lang_norm "$CLASHGATE_LANG") != "$v" ]]; then
    warn "当前终端设置了 CLASHGATE_LANG=$CLASHGATE_LANG，本终端里仍以它为准；unset CLASHGATE_LANG 后使用新语言"
  fi
}

do_menu() {
  require_installed; load_env
  has_tty || { usage; return 0; }
  local items=() labels=() i c item rc
  items+=(status info);          labels+=("查看运行状态" "查看节点配置")
  if [[ $MODE == auto-cert ]]; then
    items+=(sub reset-sub reset-password cert)
    labels+=("查看订阅链接" "更换订阅链接" "重置面板密码（随机）" "更换证书")
  fi
  items+=(restart log update lang uninstall); labels+=("重启内核" "查看日志" "更新内核 + 脚本与面板" "语言 / Language" "卸载")
  while :; do
    printf '\n\033[1mClashGate v%s 管理菜单\033[0m（%s' "$CS_VERSION" "$([[ $MODE == auto-cert ]] && echo "$(mode_label) · $DOMAIN" || echo '无证书模式')"
    printf '）  Mihomo：%s\n' "$(svc_state mihomo)"
    for i in "${!items[@]}"; do printf '  %d) %s\n' "$((i + 1))" "${labels[$i]}"; done
    printf '  0) 退出\n'
    c=$(ask '请选择：' 0)
    [[ $c == 0 ]] && return 0
    if [[ $c =~ ^[0-9]+$ ]] && ((c >= 1 && c <= ${#items[@]})); then
      item=${items[$((c - 1))]}; rc=0
      printf '\n'
      if [[ $item == lang ]]; then   # Reopen menu in the newly selected language
        ( do_lang ) && exec env -u CLASHGATE_LANG bash "$CS_HOME/scripts/cmd/clashgate.sh" menu
        continue
      fi
      if [[ $item == reset-sub ]] && [[ $(ask '旧订阅链接会立即失效，确定更换？[y/N]：' n) != [yY]* ]]; then
        echo "已取消"; continue
      fi
      if [[ $item == reset-password ]] && [[ $(ask '确定重置面板密码？[y/N]：' n) != [yY]* ]]; then
        echo "已取消"; continue
      fi
      ( STEP=0; "do_${item//-/_}" ) || rc=$?
      [[ $item == uninstall && ! -f $STATE ]] && return 0
      ask '按回车返回菜单……' '' >/dev/null
      # Reopen menu after update (with the new script) or cert change (with the new domain)
      if [[ $item == update || $item == cert ]] && ((rc == 0)); then exec bash "$CS_HOME/scripts/cmd/clashgate.sh" menu; fi
    else
      printf '无效选项：%s\n' "$c"
    fi
  done
}

cluster_link_count() { jq -r '(.links // []) | length' "$CS_ROOT/cluster.json" 2>/dev/null || echo 0; }

# Leave any cluster before uninstall/reinstall so peers drop links pointing to this host; failures only warn and never block uninstall.
leave_cluster() {
  local n out missed py
  n=$(cluster_link_count); [[ $n =~ ^[0-9]+$ ]] && ((n > 0)) || return 0
  py=$(py_bin) || { warn "没能退出集群（找不到 Python 3.9+），请到其他成员的面板里手动删除这台服务器"; return 0; }
  info "正在退出集群（通知 $n 个成员）"
  if ! out=$(PYTHONPATH="$LIB_DIR/panel${PYTHONPATH:+:$PYTHONPATH}" timeout 180 "$py" "$LIB_DIR/panel/panel.py" cluster-leave 2>/dev/null); then
    warn "没能退出集群，请到其他成员的面板里手动删除这台服务器"
    return 0
  fi
  missed=${out#*$'\t'}
  if [[ -n $missed ]]; then warn "以下集群成员没收到退出通知，请到它们的面板里手动删除这台服务器：${missed//,/、}"; fi
  return 0
}

do_uninstall() {
  load_env
  local in_cluster=0
  [[ $(cluster_link_count) =~ ^[1-9] ]] && in_cluster=1
  if [[ ${CS_IN_REINSTALL:-0} != 1 ]] && has_tty; then
    if ((in_cluster)); then
      [[ $(ask '确定卸载 ClashGate？会先退出集群，然后删除所有节点、证书和配置 [y/N]：' n) == [yY]* ]] || { echo "已取消"; return 0; }
    else
      [[ $(ask '确定卸载 ClashGate？所有节点、证书和配置都会被删除 [y/N]：' n) == [yY]* ]] || { echo "已取消"; return 0; }
    fi
  fi
  ((in_cluster)) && leave_cluster
  systemctl disable --now clashgate clashgate-cert.timer clashgate-cert.service 2>/dev/null || true
  rm -f /etc/systemd/system/clashgate.service /etc/systemd/system/clashgate-cert.{service,timer}
  systemctl disable --now mihomo 2>/dev/null || true
  rm -f "$UNIT" "$BIN" /usr/local/bin/mihomo "$SELF_BIN" /run/clashgate-cert.lock
  systemctl daemon-reload
  local cert_bak="" acme_bak=""
  if [[ ${CS_IN_REINSTALL:-0} == 1 && -d $CONF_DIR/certs ]] && ! cert_is_temp; then
    cert_bak=$(mktemp -d)
    cp -a "$CONF_DIR/certs/." "$cert_bak/" 2>/dev/null || true
  fi
  if [[ ${CS_IN_REINSTALL:-0} == 1 && -d $ACME_HOME ]]; then
    # Preserve acme.sh account and issued certs across reinstall so the same domain is reused without hitting Let's Encrypt rate limits (5/week per domain)
    acme_bak=$(mktemp -d)
    cp -a "$ACME_HOME/." "$acme_bak/" 2>/dev/null || true
  fi
  rm -rf "$CS_ROOT"
  if [[ -n $cert_bak || -n $acme_bak ]]; then
    install -d -m 1775 "$CS_ROOT"
    if [[ -n $cert_bak ]]; then
      install -d -m 750 "$CONF_DIR/certs"
      cp -a "$cert_bak/." "$CONF_DIR/certs/" 2>/dev/null || true
      rm -rf "$cert_bak"
    fi
    if [[ -n $acme_bak ]]; then
      install -d -m 700 "$ACME_HOME"
      cp -a "$acme_bak/." "$ACME_HOME/" 2>/dev/null || true
      rm -rf "$acme_bak"
    fi
  fi
  if [[ ${CS_IN_REINSTALL:-0} != 1 ]] && id mihomo >/dev/null 2>&1; then userdel -f mihomo 2>/dev/null || true; fi
  echo "已卸载：Mihomo、管理面板、证书（含 acme.sh）、配置和客户端文件。"
}

ACTION=""
while (($#)); do
  case "$1" in
    install|update|uninstall|info|status|sub|restart|log|menu|reset-password|reset-sub|lang|cert) ACTION=$1 ;;
    help) usage; exit 0 ;;
    # Hidden dev/test flags below (intentionally undocumented)
    -d|--domain) DOMAIN=${2:?缺少域名}; DOMAIN_SET=1; MODE=auto-cert; MODE_SET=1; shift ;;
    --cert-mode)
      case ${2:-} in
        port|dns|manual) CERT_MODE=$2; CERT_MODE_SET=1; MODE=auto-cert; MODE_SET=1 ;;
        ip) CERT_MODE=port; CERT_MODE_SET=1; USE_IP_CERT=1; MODE=auto-cert; MODE_SET=1 ;;
        *) die "未知证书方式：${2:-}（可选 port|dns|ip|manual）" ;;
      esac
      shift ;;
    --cert-file) MANUAL_CERT=${2:?缺少证书路径}; shift ;;
    --key-file) MANUAL_KEY=${2:?缺少私钥路径}; shift ;;
    --manual-cert) CERT_MODE=manual; CERT_MODE_SET=1; MODE=auto-cert; MODE_SET=1 ;;
    --cf-token) CF_TOKEN=${2:?缺少 Cloudflare API Token}; CF_TOKEN_SET=1; CERT_MODE=dns; CERT_MODE_SET=1; MODE=auto-cert; MODE_SET=1; shift ;;
    --panel-port) PANEL_PORT=${2:?缺少面板端口}; PANEL_PORT_SET=1; shift ;;
    --controller-port) CONTROLLER_PORT=${2:?缺少控制端口}; CONTROLLER_PORT_SET=1; shift ;;
    --staging|--tls-staging) TLS=staging; TLS_SET=1 ;;
    --production|--tls-production) TLS=production; TLS_SET=1 ;;
    --tls-internal) TLS=internal; TLS_SET=1 ;;
    -h|--help) usage; exit 0 ;;
    *)
      # one positional argument: the language for `lang`, the new domain for `cert`
      [[ ( $ACTION == lang || $ACTION == cert ) && -z ${ACTION_ARG:-} ]] || die "未知参数：$1（查看帮助：-h）"
      ACTION_ARG=$1; LANG_ARG=$1 ;;
  esac
  shift
done

if [[ -n ${MANUAL_CERT:-} || -n ${MANUAL_KEY:-} ]]; then
  [[ -n ${MANUAL_CERT:-} && -n ${MANUAL_KEY:-} ]] || die "请同时指定证书链和私钥路径"
  [[ ${CERT_MODE_SET:-0} == 0 || $CERT_MODE == manual ]] || die "证书文件仅适用于手动模式"
  CERT_MODE=manual; CERT_MODE_SET=1; MODE=auto-cert; MODE_SET=1
fi
if [[ ${CS_PANEL_CERT:-} == 1 && -n ${CS_PANEL_TOKEN:-} ]]; then
  CF_TOKEN=$CS_PANEL_TOKEN; CF_TOKEN_SET=1; unset CS_PANEL_TOKEN
fi
# No subcommand: invoked from install.sh -> install; already installed -> interactive menu; otherwise -> install
if [[ -z $ACTION ]]; then
  if [[ -n ${CS_DEFAULT_ACTION:-} ]]; then ACTION=$CS_DEFAULT_ACTION
  elif [[ -f $STATE ]]; then ACTION=menu
  else ACTION=install; fi
fi
need_root
"do_${ACTION//-/_}" || exit $?   # Subcommands already report their own error; avoid triggering the ERR trap's generic line-failure message
