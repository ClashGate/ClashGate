# shellcheck shell=bash
# ClashGate shared helpers: constants, logging, prompts, env persistence, downloads, and file install

# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/i18n.sh"   # CLASHGATE_LANG=zh|en|ru

# Compared as integer tuples by installed panels (1.93 > 1.92 > 1.91 > 1.90 > 1.89 > 1.88 > 1.87 > 1.86 > 1.85 > 1.84 > 1.83 > 1.82 > 1.81 > 1.80 > 1.79 > 1.78 > 1.77 > 1.76 > 1.75 > 1.74 > 1.73 > 1.72 > 1.71 > 1.70 > 1.69 > 1.68 > 1.67 > 1.66 > 1.65 > 1.64 > 1.63 > 1.62 > 1.61 > 1.60 > 1.59 > 1.58 > 1.57 > 1.56 > 1.55 > 1.54 > 1.53 > 1.52 > 1.51 > 1.50 > 1.49 > 1.48 > 1.47 > 1.46 > 1.45 > 1.44 > 1.43 > 1.42 > 1.41 > 1.40 > 1.39 > 1.38 > 1.37 > 1.36 > 1.35 > 1.34 > 1.33 > 1.32 > 1.31 > 1.30 > 1.29 > 1.28 > 1.27 > 1.26 > 1.25 > 1.24 > 1.23 > 1.22 > 1.21 > 1.20 > 1.19 > 1.18 > 1.17 > 1.16 > 1.15 > 1.14 > 1.13 > 1.12 > 1.11 > 1.10 > 1.09): never use 1.1 / 1.2, the next is 1.93.
CS_VERSION=1.93
CS_SOURCE_SHA=20261231-v1.93
REPO_OWNER=${REPO_OWNER:-ClashGate}
REPO_NAME=${REPO_NAME:-ClashGate}
REPO_SLUG=${REPO_SLUG:-$REPO_OWNER/$REPO_NAME}
# Update channel: stable -> ClashGate/ClashGate@main ; test -> ClashGate/ClashGate@test
UPDATE_CHANNEL=${UPDATE_CHANNEL:-}
# Only a REPO_TARBALL given by the caller counts as a pin (the default below must not).
if [[ -n ${REPO_TARBALL:-} ]]; then REPO_TARBALL_PINNED=1; fi
REPO_BRANCH=${REPO_BRANCH:-test}
REPO_TARBALL=${REPO_TARBALL:-https://github.com/$REPO_SLUG/archive/refs/heads/$REPO_BRANCH.tar.gz}
INSTALL_RAW_URL=https://raw.githubusercontent.com/$REPO_SLUG/$REPO_BRANCH/install.sh
CS_ROOT=/etc/clashgate
# Top-level paths copied/replaced atomically by install_files (and the reinstall bootstrap).
CS_TREE_PARTS=(install.sh uninstall.sh panel resources scripts)
SELF_BIN=/usr/local/bin/clashgate
BIN=$CS_ROOT/mihomo
CONF_DIR=$CS_ROOT
CONF=$CONF_DIR/config.yaml
STATE=$CONF_DIR/nodes.tsv                    # name port uuid private pub shortid sni dec enc
FRAG_CONTROLLER=$CONF_DIR/controller.yaml    # external-controller-tls + zashboard (cert modes)
FRAG_REALITY=$CONF_DIR/listeners.reality.yaml
FRAG_EXTRA=$CONF_DIR/listeners.extra.yaml    # owned by the panel
FRAG_PROXIES=$CONF_DIR/proxies.extra.yaml    # outbound proxies owned by the panel
FRAG_PROVIDERS=$CONF_DIR/providers.extra.yaml # outbound proxy-providers owned by the panel
FRAG_CLUSTER_PROXIES=$CONF_DIR/proxies.cluster.yaml      # cluster member outbounds (panel, 1.14)
FRAG_CLUSTER_LISTENERS=$CONF_DIR/listeners.cluster.yaml # cluster peer inbounds (panel, 1.14)
FRAG_RULE_PROVIDERS=$CONF_DIR/routing.rule-providers.yaml
FRAG_PROXY_GROUPS=$CONF_DIR/routing.proxy-groups.yaml
FRAG_RULES=$CONF_DIR/routing.rules.yaml
ROUTING_JSON=$CS_ROOT/routing.json
ROUTING_DIR=$CS_ROOT/routing
CUSTOM_CONF=$CONF_DIR/custom_config.yaml     # user-supplied full server config (custom mode)
CLIENT_DIR=$CS_ROOT/client
UNIT=/etc/systemd/system/mihomo.service
LIB_DIR=$CS_ROOT
CS_ETC=$CS_ROOT
ENV_FILE=$CS_ETC/clashgate.env
PANEL_CFG=$CS_ETC/panel.json
PANEL_SESSIONS=$CS_ETC/sessions.json      # signed-in panel sessions (dropped when the password changes)
ACME_HOME=$CS_ETC/acme.sh                    # acme.sh home directory (--home) for account and certs
ACMESH_VERSION=3.1.8                         # Pinned version to avoid upstream flag changes
REPO_API=https://api.github.com/repos/MetaCubeX/mihomo/releases/latest
REALITY_SNI_POOL=(
  www.microsoft.com
  www.apple.com
  addons.mozilla.org
  www.amd.com
  www.nvidia.com
  www.samsung.com
  www.cisco.com
  www.oracle.com
  www.lovelive-anime.jp
)
DOMAIN_RE='^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,63}|xn--[a-z0-9-]{2,59})$'
WILDCARD_DOMAIN_RE='^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,63}|xn--[a-z0-9-]{2,59})$'

PKG_MGR=""
MODE=no-cert MODE_SET=0 NODES=1 VPS_NAME="" SERVER_IP=""   # NODES: default 1 Reality node; add more in panel
CERT_MODE=port CERT_MODE_SET=0 CF_TOKEN="" USE_IP_CERT=0     # CERT_MODE: port (domain or IP) | dns | manual
if [[ ${REPO_NAME:-ClashGate} == ClashGateBeat ]]; then
  TLS=${TLS:-staging}
else
  TLS=${TLS:-production}
fi
DOMAIN="" EMAIL="" PANEL_PORT=""                           # Default Let's Encrypt production; random high panel port
CONTROLLER_PORT="" MIHOMO_SECRET=""                        # Random high port & secret for external-controller-tls + Zashboard
PANEL_PASS="" PANEL_HASH="" SUB_TOKEN="" WARNINGS=()
STEP=0; TOTAL=8

log()  { _tr_msg "$*"; printf '\033[1;34m[%d/%d]\033[0m %s\n' "$((++STEP))" "$TOTAL" "$REPLY"; }

info() { _tr_msg "$*"; printf '    %s\n' "$REPLY"; }

warn() { _tr_msg "$*"; printf '\033[1;33m%s\033[0m%s\n' "$(L 警告： 'Warning: ')" "$REPLY" >&2; WARNINGS+=("$REPLY"); }

die()  { local m=$1 extra=""; shift; ((!$#)) || extra=$'\n'"$*"; _tr_msg "$m"; printf '\033[1;31m%s\033[0m%s%s\n' "$(L 错误： 'Error: ')" "$REPLY" "$extra" >&2; exit 1; }

need_root() { [[ $EUID -eq 0 ]] || die "请以 root 身份运行（可先执行 sudo -i 再运行安装命令）"; }

# ------------------------------------------------------------ one-click helpers
has_tty() { [[ -t 1 ]] && { : </dev/tty; } 2>/dev/null; }

ask() { # ask "<prompt>" <default> -> reads from /dev/tty (stdin is the script under curl|bash)
  local ans=""
  printf '%s' "$1" >/dev/tty
  read -r ans </dev/tty || true
  printf '%s' "${ans:-$2}"
}

pick_lang() { # Interactive language selector (shown in all 3 languages); prints zh|en|ru; $1 is default
  local n c
  case ${1:-zh} in en) n=2 ;; ru) n=3 ;; *) n=1 ;; esac
  builtin printf '\n\033[1mLanguage / 语言 / Язык\033[0m\n  1) 中文\n  2) English\n  3) Русский\n' >/dev/tty
  while :; do
    builtin printf '[1/2/3] (Enter = %s): ' "$n" >/dev/tty
    c=""; read -r c </dev/tty || true
    case ${c:-$n} in
      1) builtin echo zh; return 0 ;;
      2) builtin echo en; return 0 ;;
      3) builtin echo ru; return 0 ;;
    esac
  done
}

lang_name() { case $1 in en) builtin printf 'English' ;; ru) builtin printf 'Русский' ;; *) builtin printf '中文' ;; esac; }

# Admin panel requires Python 3.9+ (str.removeprefix, built-in generics, etc.). Prints binary path or exits 1.
py_bin() {
  local c p
  for c in python3 python3.13 python3.12 python3.11 python3.10 python3.9; do
    p=$(command -v "$c" 2>/dev/null) || continue
    "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null && { printf '%s' "$p"; return 0; }
  done
  return 1
}

# Certificate modes (with panel) require Python 3.9+: on dnf/yum distros (e.g. Rocky/Alma/CentOS 8),
# try installing python3.11 or python39 alongside system python3 without replacing the system default.
ensure_python() {
  py_bin >/dev/null && return 0
  local cur pkg
  cur=$(python3 -V 2>&1 || echo "未安装")
  if [[ $PKG_MGR == dnf || $PKG_MGR == yum ]]; then
    info "系统自带的 Python 版本过低（$cur），正在安装新版 Python"
    for pkg in python3.11 python39; do
      "$PKG_MGR" install -y -q "$pkg" >/dev/null 2>&1 && py_bin >/dev/null && { info "已安装 $(py_bin)"; return 0; }
    done
  fi
  die "管理面板需要 Python 3.9 或更高版本（当前：$cur）。请换用较新的系统（Debian 11+ / Ubuntu 20.04+ / Rocky 或 Alma 8+ / Fedora），或手动安装 Python 3.9+ 后重试"
}

# Install panel systemd unit using the Python 3.9+ interpreter detected by py_bin
install_panel_unit() {
  local py
  py=$(py_bin) || py=/usr/bin/python3
  sed "s#^ExecStart=/usr/bin/python3 #ExecStart=$py #" "$LIB_DIR/scripts/init/clashgate.service" > /etc/systemd/system/clashgate.service.new
  chmod 644 /etc/systemd/system/clashgate.service.new
  mv -f /etc/systemd/system/clashgate.service.new /etc/systemd/system/clashgate.service
}

detect_pkg_mgr() {
  if command -v apt-get >/dev/null 2>&1; then
    PKG_MGR=apt
  elif command -v dnf >/dev/null 2>&1; then
    PKG_MGR=dnf
  elif command -v yum >/dev/null 2>&1; then
    PKG_MGR=yum
  else
    PKG_MGR=""
  fi
}

check_os() {
  [[ "$(uname -s)" == Linux ]] || die "仅支持 Linux 系统（当前：$(uname -s)）"
  [[ -r /etc/os-release ]] || die "无法识别操作系统（缺少 /etc/os-release）"
  # shellcheck disable=SC1091
  . /etc/os-release
  local os_name="${PRETTY_NAME:-${ID:-未知}}"
  command -v systemctl >/dev/null 2>&1 || die "不支持当前系统（$os_name）：需要 systemd 作为服务管理器"
  detect_pkg_mgr
  [[ -n $PKG_MGR ]] || die "不支持当前系统（$os_name）：需要支持 apt / dnf / yum 的主流服务端发行版（Ubuntu / Debian / Rocky / AlmaLinux / Fedora / CentOS 等）"
}

rand_sni() {
  echo "${REALITY_SNI_POOL[$((RANDOM % ${#REALITY_SNI_POOL[@]}))]}"
}

arch() {
  case "$(uname -m)" in
    x86_64|amd64) echo amd64 ;;
    aarch64|arm64) echo arm64 ;;
    armv7l) echo armv7 ;;
    *) die "不支持的 CPU 架构：$(uname -m)" ;;
  esac
}

apply_update_channel() { # map UPDATE_CHANNEL → repo + branch (does not override explicit REPO_TARBALL pin)
  case ${UPDATE_CHANNEL:-} in
    stable|production|正式)
      UPDATE_CHANNEL=stable
      REPO_OWNER=ClashGate
      REPO_NAME=ClashGate
      REPO_BRANCH=main
      ;;
    test|beat|测试)
      UPDATE_CHANNEL="test"
      REPO_OWNER=ClashGate
      REPO_NAME=ClashGate
      REPO_BRANCH="test"
      ;;
  esac
  REPO_SLUG=${REPO_OWNER}/${REPO_NAME}
  if [[ -z ${REPO_TARBALL_PINNED:-} ]]; then
    REPO_TARBALL=https://github.com/$REPO_SLUG/archive/refs/heads/$REPO_BRANCH.tar.gz
  fi
  INSTALL_RAW_URL=https://raw.githubusercontent.com/$REPO_SLUG/$REPO_BRANCH/install.sh
}

load_env() { # persisted install settings; CLI flags given this run win
  [[ -r $ENV_FILE ]] || return 0
  local k v
  while IFS='=' read -r k v; do
    v=${v%\"}; v=${v#\"}
    case "$k" in
      VPS_NAME)   [[ -n $VPS_NAME ]]  || VPS_NAME=$v ;;
      SERVER_IP)  [[ -n $SERVER_IP ]] || SERVER_IP=$v ;;
      REPO_OWNER|REPO_NAME|REPO_SLUG|REPO_BRANCH|UPDATE_CHANNEL) printf -v "$k" '%s' "$v" ;;
      MODE)            [[ ${MODE_SET:-0} == 1 ]]            || MODE=$v ;;
      CERT_MODE)       [[ ${CERT_MODE_SET:-0} == 1 ]]       || CERT_MODE=$v ;;
      CF_TOKEN)        [[ ${CF_TOKEN_SET:-0} == 1 ]]        || CF_TOKEN=$v ;;
      DOMAIN)          [[ ${DOMAIN_SET:-0} == 1 ]]          || DOMAIN=$v ;;
      TLS)             [[ ${TLS_SET:-0} == 1 ]]             || TLS=$v ;;
      PANEL_PORT)      [[ ${PANEL_PORT_SET:-0} == 1 ]]      || PANEL_PORT=$v ;;
      CONTROLLER_PORT) [[ ${CONTROLLER_PORT_SET:-0} == 1 ]] || CONTROLLER_PORT=$v ;;
      EMAIL|MIHOMO_SECRET) printf -v "$k" '%s' "$v" ;;
      CS_ACME_SERVER|CS_ACME_INSECURE|CS_DNS_HOOK|CS_DNSSLEEP) [[ -n ${!k:-} ]] || printf -v "$k" '%s' "$v" ;;
    esac
  done < "$ENV_FILE"
  # Legacy Beat installs without UPDATE_CHANNEL keep ClashGateBeat until the panel sets a channel.
  if [[ -z ${UPDATE_CHANNEL:-} && ${REPO_NAME:-} == ClashGateBeat ]]; then
    REPO_BRANCH=${REPO_BRANCH:-main}
    REPO_SLUG=${REPO_SLUG:-$REPO_OWNER/$REPO_NAME}
    if [[ -z ${REPO_TARBALL_PINNED:-} ]]; then
      REPO_TARBALL=https://github.com/$REPO_SLUG/archive/refs/heads/$REPO_BRANCH.tar.gz
    fi
    INSTALL_RAW_URL=https://raw.githubusercontent.com/$REPO_SLUG/$REPO_BRANCH/install.sh
    return 0
  fi
  apply_update_channel
}

save_env() {
  install -d -m 775 "$CS_ROOT"
  local tmp
  tmp=$(mktemp "$ENV_FILE.XXXXXX")
  (
    umask 077
    cat > "$tmp" <<EOF
MODE="$MODE"
CERT_MODE="$CERT_MODE"
VPS_NAME="$VPS_NAME"
SERVER_IP="$SERVER_IP"
DOMAIN="$DOMAIN"
TLS="$TLS"
EMAIL="$EMAIL"
PANEL_PORT="$PANEL_PORT"
CONTROLLER_PORT="$CONTROLLER_PORT"
MIHOMO_SECRET="$MIHOMO_SECRET"
CF_TOKEN="$CF_TOKEN"
UPDATE_CHANNEL="${UPDATE_CHANNEL:-}"
REPO_OWNER="${REPO_OWNER:-ClashGate}"
REPO_NAME="${REPO_NAME:-ClashGate}"
REPO_SLUG="${REPO_SLUG:-$REPO_OWNER/$REPO_NAME}"
REPO_BRANCH="${REPO_BRANCH:-main}"
EOF
    # Dev-only (undocumented): point ACME requests at a local Pebble/test server (also used by timer)
    if [[ -n ${CS_ACME_SERVER:-} ]]; then printf 'CS_ACME_SERVER="%s"\n' "$CS_ACME_SERVER" >> "$tmp"; fi
    if [[ -n ${CS_ACME_INSECURE:-} ]]; then printf 'CS_ACME_INSECURE="%s"\n' "$CS_ACME_INSECURE" >> "$tmp"; fi
    if [[ -n ${CS_DNS_HOOK:-} ]]; then printf 'CS_DNS_HOOK="%s"\n' "$CS_DNS_HOOK" >> "$tmp"; fi
    if [[ -n ${CS_DNSSLEEP:-} ]]; then printf 'CS_DNSSLEEP="%s"\n' "$CS_DNSSLEEP" >> "$tmp"; fi
    # CLI language (chosen during install or via `clashgate lang`); also panel default before browser pick
    if [[ -n ${CS_LANG_SAVED:-} ]]; then printf 'CLASHGATE_LANG="%s"\n' "$CS_LANG_SAVED" >> "$tmp"; fi
  )
  chmod 600 "$tmp"
  mv -f "$tmp" "$ENV_FILE"
}

save_cli_lang() { # $1 = zh|en|ru -> CLASHGATE_LANG in $ENV_FILE (other settings untouched)
  CS_LANG_SAVED=$1
  [[ -f $ENV_FILE ]] || return 0
  local tmp
  tmp=$(mktemp "$ENV_FILE.XXXXXX")
  grep -v '^CLASHGATE_LANG=' "$ENV_FILE" > "$tmp" || true
  printf 'CLASHGATE_LANG="%s"\n' "$1" >> "$tmp"
  chmod 600 "$tmp"; mv -f "$tmp" "$ENV_FILE"
}

svc_state() {
  local st
  st=$(systemctl is-active "$1" 2>/dev/null || true)
  case $st in
    active)   printf '\033[1;32m%s\033[0m' "$(L 运行中 running)" ;;
    inactive) printf '\033[1;31m%s\033[0m' "$(L 已停止 stopped)" ;;
    failed)   printf '\033[1;31m%s\033[0m' "$(L 失败 failed)" ;;
    *)        printf '%s' "${st:-$(L 未知 unknown)}" ;;
  esac
}

require_installed() { [[ -f $STATE ]] || die "尚未安装，请先运行一键安装命令"; }

require_panel() { [[ $MODE == auto-cert && -f $PANEL_CFG ]] || die "该功能仅在自动证书或手动证书模式下提供（当前：无证书模式）"; }

tls_label() {
  if [[ ${CERT_MODE:-port} == manual ]]; then
    local iss
    iss=$(cert_issuer 2>/dev/null || true)
    printf '用户自备证书%s' "${iss:+（$iss）}"
    return 0
  fi
  if [[ ${REPO_NAME:-ClashGate} == ClashGateBeat && $TLS == staging ]]; then
    printf 'Let'"'"'s Encrypt 测试证书（staging）'
    return 0
  fi
  case $TLS in
    internal) printf '自签证书（仅开发调试）' ;;
    *)        printf 'Let'"'"'s Encrypt 证书' ;;
  esac
}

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

is_ip() {
  is_ipv4 "${1:-}" || is_ipv6 "${1:-}"
}

is_public_ip() {
  local ip=${1:-}
  is_ip "$ip" || return 1
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import ipaddress,sys; a=ipaddress.ip_address(sys.argv[1]); sys.exit(0 if a.is_global else 1)' "$ip" 2>/dev/null
    return $?
  fi
  local low=${ip,,} a b
  if is_ipv4 "$low"; then
    IFS=. read -r a b _ _ <<<"$low"
    ((a == 0 || a == 10 || a == 127 || a >= 224)) && return 1
    ((a == 100 && b >= 64 && b <= 127)) && return 1
    ((a == 169 && b == 254)) && return 1
    ((a == 172 && b >= 16 && b <= 31)) && return 1
    ((a == 192 && b == 168)) && return 1
    return 0
  fi
  [[ $low == :: || $low == ::1 || $low == fc* || $low == fd* || $low == fe[89ab]* || $low == ff* || $low == 2001:db8:* || $low == ::ffff:* ]] && return 1
  return 0
}

url_host() {
  local h=${1:-}
  if [[ $h == *:* && $h != \[*\] ]]; then printf '[%s]' "$h"; else printf '%s' "$h"; fi
}

cert_mode_label() {
  case ${CERT_MODE:-port} in
    dns)    printf 'DNS API 模式' ;;
    manual) printf '手动证书模式' ;;
    *)      if is_ip "${DOMAIN:-}"; then printf 'IP 证书（端口模式）'; else printf '端口模式'; fi ;;
  esac
}

mode_label() {
  if [[ $MODE == auto-cert ]]; then
    if [[ ${CERT_MODE:-port} == manual ]]; then printf '手动证书模式'
    else printf '自动证书模式（%s）' "$(cert_mode_label)"; fi
  else
    printf '无证书模式'
  fi
}

record_update_source() { # persist channel tip id after a successful self-update
  local sha="" ver="$CS_VERSION" branch=${REPO_BRANCH:-main} slug=${REPO_SLUG:-ClashGate/ClashGate} channel=${UPDATE_CHANNEL:-}
  if [[ -f $LIB_DIR/scripts/lib/common.sh ]]; then
    local disk_ver
    disk_ver=$(sed -n 's/^CS_VERSION=//p' "$LIB_DIR/scripts/lib/common.sh" | head -n1)
    [[ -n $disk_ver ]] && ver=$disk_ver
    sha=$(sed -n 's/^CS_SOURCE_SHA=//p' "$LIB_DIR/scripts/lib/common.sh" | head -n1)
    [[ -n $sha ]] && sha="$sha+$ver"
  fi
  if [[ -z $sha ]]; then
    sha=$(curl -fsSL --connect-timeout 15 --max-time 30 --retry 2 -H 'Accept: application/vnd.github+json' \
      "https://api.github.com/repos/$slug/commits/$branch" 2>/dev/null \
      | jq -r '.sha // empty' 2>/dev/null || true)
  fi
  [[ -n $sha ]] || return 0
  local tmp; tmp=$(mktemp "$CS_ROOT/update_source.json.XXXXXX")
  (
    umask 077
    jq -n --arg channel "$channel" --arg repo "$slug" --arg branch "$branch" \
      --arg sha "$sha" --arg version "$ver" --argjson updated_at "$(date +%s)" \
      '{channel:$channel,repo:$repo,branch:$branch,sha:$sha,version:$version,updated_at:$updated_at}' > "$tmp"
  )
  chmod 600 "$tmp" 2>/dev/null || true
  mv -f "$tmp" "$CS_ROOT/update_source.json"
}

fetch_repo() { # Download current channel branch tarball from GitHub into $1 (direct connection, no proxy)
  local branch=${REPO_BRANCH:-main}
  printf '正在从 GitHub (%s @ %s) 下载安装文件……\n' "$REPO_SLUG" "$branch"
  curl -fsSL --connect-timeout 15 --max-time 300 --retry 3 "$REPO_TARBALL" | tar -xz -C "$1" --strip-components=1 \
    || { rm -rf "$1"; die "下载失败：$REPO_TARBALL（请确认服务器可以访问 GitHub）"; }
  [[ -f $1/install.sh && -f $1/scripts/cmd/clashgate.sh ]] || { rm -rf "$1"; die "下载的文件不完整"; }
}

install_files() { # Install source tree $CS_HOME into /etc/clashgate (preserving existing configs, certs, and core binary)
  install -d -m 775 "$CS_ROOT"
  install -d -m 700 "$CLIENT_DIR"
  local stage=$CS_ROOT/.stage.$$ d
  rm -rf "$stage"; install -d -m 755 "$stage"
  for d in "${CS_TREE_PARTS[@]}"; do
    cp -r "$CS_HOME/$d" "$stage/" || { rm -rf "$stage"; return 1; }
  done
  rm -rf "$stage/panel/__pycache__" "$stage/panel/web/node_modules"
  chmod 755 "$stage/install.sh" "$stage/uninstall.sh" "$stage/scripts/cmd/clashgate.sh" "$stage/scripts/certctl.sh" "$stage/panel/panel.py"
  for d in "${CS_TREE_PARTS[@]}"; do
    rm -rf "$CS_ROOT/$d.old"
    if [[ -e $CS_ROOT/$d ]]; then mv "$CS_ROOT/$d" "$CS_ROOT/$d.old" || { rm -rf "$stage"; return 1; }; fi
    if ! mv "$stage/$d" "$CS_ROOT/$d"; then
      if [[ -e $CS_ROOT/$d.old && ! -e $CS_ROOT/$d ]]; then mv "$CS_ROOT/$d.old" "$CS_ROOT/$d" || true; fi
      rm -rf "$stage"
      return 1
    fi
    rm -rf "$CS_ROOT/$d.old"
  done
  rm -rf "$stage"
  ln -sfn "$CS_ROOT/scripts/cmd/clashgate.sh" "$SELF_BIN"
}
