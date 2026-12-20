#!/usr/bin/env bash
# ClashGate uninstall entry point (equivalent to `clashgate uninstall`)
set -Eeuo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
exec bash "$HERE/scripts/cmd/clashgate.sh" uninstall "$@"
