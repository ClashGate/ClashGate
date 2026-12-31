# shellcheck shell=bash
# ClashGate admin panel and subscription URL helpers

panel_host() { printf '%s' "${DOMAIN#\*.}"; }

panel_port() {
  local p=${PANEL_PORT:-}
  [[ -n $p ]] || p=$(panel_cfg_get port)
  [[ -n $p ]] || p=$(rand_port)
  PANEL_PORT=$p
  printf '%s' "$p"
}

controller_port() {
  local p=${CONTROLLER_PORT:-}
  [[ -n $p ]] || p=$(rand_port)
  CONTROLLER_PORT=$p
  printf '%s' "$p"
}

panel_url() {
  local h p
  h=$(url_host "$(panel_host)"); p=$(panel_port)
  if [[ $p == 443 ]]; then printf 'https://%s' "$h"; else printf 'https://%s:%s' "$h" "$p"; fi
}

urlencode() {
  local s=${1:-} i c hex out=""
  local LC_ALL=C
  for ((i = 0; i < ${#s}; i++)); do
    c=${s:i:1}
    case "$c" in
      [a-zA-Z0-9.~_-]) out+="$c" ;;
      *) builtin printf -v hex '%%%02X' "'$c"; out+="$hex" ;;
    esac
  done
  builtin printf '%s' "$out"
}

zashboard_url() {
  local h uh p
  h=$(panel_host); uh=$(url_host "$h"); p=$(controller_port)
  if [[ -n ${MIHOMO_SECRET:-} ]]; then
    printf 'https://%s:%s/ui/#/setup?hostname=%s&port=%s&secret=%s&https=true' \
      "$uh" "$p" "$(urlencode "$h")" "$p" "$(urlencode "$MIHOMO_SECRET")"
  else
    printf 'https://%s:%s/ui/' "$uh" "$p"
  fi
}

setup_panel() {
  log "配置管理面板"
  install -d -m 775 "$CS_ETC" || die "写入管理面板配置失败"
  [[ -f $CS_ETC/inbounds.json ]]  || { echo '[]' > "$CS_ETC/inbounds.json"  && chmod 600 "$CS_ETC/inbounds.json"; }  || die "写入管理面板配置失败"
  [[ -f $CS_ETC/proxies.json ]]   || { echo '[]' > "$CS_ETC/proxies.json"   && chmod 600 "$CS_ETC/proxies.json"; }   || die "写入管理面板配置失败"
  [[ -f $CS_ETC/providers.json ]] || { echo '{}' > "$CS_ETC/providers.json" && chmod 600 "$CS_ETC/providers.json"; } || die "写入管理面板配置失败"
  set_panel_password
  install_panel_unit || die "写入管理面板配置失败"
  systemctl daemon-reload || die "管理面板服务启动失败"
  systemctl enable clashgate >/dev/null 2>&1 || die "管理面板服务启动失败"
  systemctl restart clashgate || die "管理面板服务启动失败"
}

panel_https_ok() { # Local loopback HTTPS health probe (skips cert verify; checks TLS listener only)
  local h uh p lo=127.0.0.1
  h=$(panel_host); uh=$(url_host "$h"); p=$(panel_port)
  [[ ${SERVER_IP:-} == *:* || $h == *:* ]] && lo='[::1]'
  curl -fsSk --max-time 10 --connect-to "$uh:$p:$lo:$p" "https://$uh:$p$1" 2>/dev/null
}

panel_cfg_get() { jq -r --arg k "$1" '.[$k] // empty' "$PANEL_CFG" 2>/dev/null || true; }

new_sub_token() { openssl rand -hex 24; }

sub_url() { printf '%s/sub/%s/mihomo.yaml' "$(panel_url)" "$SUB_TOKEN"; }

write_panel_cfg() { # PANEL_HASH + SUB_TOKEN -> panel.json (0600, root only)
  local p; p=$(panel_port)
  [[ -n ${PANEL_HASH:-} && -n ${SUB_TOKEN:-} && $p =~ ^[0-9]+$ ]] || return 1
  # The panel serves HTTPS directly (sharing /etc/clashgate/certs with Mihomo) on 0.0.0.0:$PANEL_PORT; no reverse proxy.
  jq -n --arg h "$PANEL_HASH" --arg t "$SUB_TOKEN" --argjson p "$p" \
    --arg c "$CONF_DIR/certs/fullchain.pem" --arg k "$CONF_DIR/certs/privkey.pem" \
    '{username:"admin", password_hash:$h, listen:"0.0.0.0", port:$p, tls_cert:$c, tls_key:$k, sub_token:$t}' > "$PANEL_CFG.new" \
    || { rm -f "$PANEL_CFG.new"; return 1; }
  chmod 600 "$PANEL_CFG.new" || { rm -f "$PANEL_CFG.new"; return 1; }
  mv -f "$PANEL_CFG.new" "$PANEL_CFG"
}

set_panel_password() { # new random password; keeps an existing subscription token
  PANEL_PASS=$(openssl rand -base64 32 | tr -dc 'A-Za-z0-9' | head -c 20)
  [[ -n $PANEL_PASS ]] || die "写入管理面板配置失败"
  PANEL_HASH=$(printf '%s\n' "$PANEL_PASS" | "$(py_bin || echo python3)" "$LIB_DIR/panel/panel.py" hash-password) || PANEL_HASH=""
  [[ -n $PANEL_HASH ]] || die "写入管理面板配置失败"
  [[ -n $SUB_TOKEN ]] || SUB_TOKEN=$(panel_cfg_get sub_token)
  [[ -n $SUB_TOKEN ]] || SUB_TOKEN=$(new_sub_token)
  write_panel_cfg || die "写入管理面板配置失败"
}
