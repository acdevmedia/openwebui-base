#!/usr/bin/env bash
SERVICE=openwebui
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
# A configuration problem keeps WebUI down but leaves the databases and other services reachable.
stay_down() { log "ERROR: $*"; s6-svc -O . 2>/dev/null || true; exit 1; }

wait_pg() { # port
  local end=$((SECONDS + 300))
  until "$PGBIN/pg_isready" -q -h "$PGSOCK" -p "$1"; do (( SECONDS < end )) || return 1; sleep 2; done
}
if local_app_db || { local_vector_db && ! vector_separate; }; then wait_pg 5432 || die "PostgreSQL is not ready"; fi
if local_vector_db && vector_separate; then wait_pg 5433 || die "vector PostgreSQL is not ready"; fi
wait_http http://127.0.0.1:9998/tika 300 || die "Tika is not ready"
wait_http http://127.0.0.1:8888/healthz 300 || die "SearXNG is not ready"
if inference_enabled; then
  python3 "$OWUI_HOME/scripts/wait-inference.py" "$("$OWUI_HOME/bin/owui-manifest" get "$MANIFEST" model.served_name)" \
    || stay_down "inference never became ready; see the [vllm] log lines"
fi
# configure-webui sees only deployment settings: no RUNPOD_API_KEY, HF_TOKEN or SSH key.
keep=(PATH=/usr/bin:/bin LANG=C.UTF-8 PYTHONUNBUFFERED=1)
while read -r name; do
  [[ "$name" =~ ^(OWUI_|WEBUI_|OPEN_TERMINAL_|PG_) || "$name" == CORS_ALLOW_ORIGIN ]] && keep+=("$name=${!name}")
done < <(compgen -e)
env -i "${keep[@]}" /opt/venvs/openwebui/bin/python "$OWUI_HOME/scripts/configure-webui.py" \
  || stay_down "Open WebUI was not started; fix the setting above and restart the pod"
exec python3 "$OWUI_HOME/scripts/start-webui.py"
