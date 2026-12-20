# shellcheck shell=bash
# Install pinned acme.sh into --home without touching root's crontab or shell profile.
# Shared by lib/cert.sh (during install) and certctl.sh (when switching from manual to auto certs).
#   acme_fetch_install <home> <version> [email]   returns 0 on success, 1 on failure (silent, no exit)
acme_fetch_install() {
  local home=$1 ver=$2 email=${3:-} tmp opts=()
  tmp=$(mktemp -d)
  if ! curl -fsSL --connect-timeout 15 --max-time 180 --retry 3 "https://github.com/acmesh-official/acme.sh/archive/refs/tags/$ver.tar.gz" \
      | tar -xz -C "$tmp" --strip-components=1; then
    rm -rf "$tmp"; return 1
  fi
  [[ -n $email ]] && opts+=(--accountemail "$email")
  install -d -m 700 "$home"
  ( cd "$tmp" && ./acme.sh --install --home "$home" --no-cron --no-profile "${opts[@]}" >/dev/null 2>&1 ) \
    || { rm -rf "$tmp"; return 1; }
  rm -rf "$tmp"
  chmod 700 "$home"
  [[ -x $home/acme.sh ]]
}
