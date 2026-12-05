#!/usr/bin/env bash
SERVICE=hub
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
if [[ -z "${PORT_HEALTH:-}" ]]; then
  s6-svc -O . 2>/dev/null || true
  exit 0
fi
for p in "${PORT:-8081}" "$PORT_HEALTH"; do
  [[ "$p" =~ ^[0-9]+$ && "$p" != 8000 && "$p" != 8080 ]] || die "PORT and PORT_HEALTH must be free ports (not 8000 or 8080)"
done
clean_env HOME=/tmp OWUI_ROOT PORT PORT_HEALTH -- /usr/bin/python3 -u "$OWUI_HOME/scripts/handler.py"
