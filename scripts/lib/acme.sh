# shellcheck shell=bash
# Shared certificate/IP helpers and pinned acme.sh installer (sourced by both clashgate.sh and certctl.sh).
#   acme_fetch_install <home> <version> [email]   returns 0 on success, 1 on failure (silent, no exit)
acme_fetch_install() {
  local home=$1 ver=$2 email=${3:-} tmp opts=()
  tmp=$(mktemp -d) || return 1
  if ! curl -fsSL --connect-timeout 15 --max-time 180 --retry 3 "https://github.com/acmesh-official/acme.sh/archive/refs/tags/$ver.tar.gz" \
      | tar -xz -C "$tmp" --strip-components=1; then
    rm -rf "$tmp"; return 1
  fi
  [[ -n $email ]] && opts+=(--accountemail "$email")
  install -d -m 700 "$home" || { rm -rf "$tmp"; return 1; }
  ( cd "$tmp" && ./acme.sh --install --home "$home" --no-cron --no-profile "${opts[@]}" >/dev/null 2>&1 ) \
    || { rm -rf "$tmp"; return 1; }
  rm -rf "$tmp"
  chmod 700 "$home" || return 1
  [[ -x $home/acme.sh ]]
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

# True (0) only when <crt> and <key> yield identical non-empty SubjectPublicKeyInfo PEM blocks.
# Never pipes a potentially failing command directly into dgst (an empty stream still hashes to e3b0c442...).
cert_key_match() {
  local crt=$1 key=$2 raw_pub crt_spki key_spki
  [[ -s $crt && -s $key ]] || return 1
  raw_pub=$(openssl x509 -noout -pubkey -in "$crt" 2>/dev/null) || return 1
  [[ -n $raw_pub ]] || return 1
  crt_spki=$(openssl pkey -pubin -pubout <<<"$raw_pub" 2>/dev/null) || return 1
  key_spki=$(openssl pkey -in "$key" -passin pass: -pubout </dev/null 2>/dev/null) || return 1
  [[ $crt_spki == *"BEGIN PUBLIC KEY"* && $crt_spki == "$key_spki" ]]
}
