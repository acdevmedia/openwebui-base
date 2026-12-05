#!/usr/bin/env bash
SERVICE=ready
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
wait_http http://127.0.0.1:8080/health 4500 2>/dev/null || die "Open WebUI did not become healthy"
wait_http http://127.0.0.1:9998/tika 120 || die "Tika is not answering"
wait_http http://127.0.0.1:8888/healthz 120 || die "SearXNG is not answering"
if inference_enabled; then
  /opt/venvs/openwebui/bin/python "$OWUI_HOME/scripts/default-prompt.py" || log "WARNING: could not set the default system prompt"
fi
touch /run/owui/ready
"$OWUI_HOME/scripts/connection-info.sh" || true
if inference_enabled; then
  log "READY: Open WebUI, inference, databases, Tika and SearXNG are up"
else
  log "READY (degraded: inference disabled)"
fi
