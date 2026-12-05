#!/usr/bin/env bash
# Only when databases are on local disk: copy them to the volume regularly and once more on shutdown.
SERVICE=db-backup
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
local_state || exit 0
[[ -f /run/owui/db-restored ]] || die "databases were not initialised; refusing to overwrite backups"
interval=${OWUI_BACKUP_INTERVAL:-600}
[[ "$interval" =~ ^[0-9]+$ ]] && (( interval >= 30 )) || die "OWUI_BACKUP_INTERVAL must be at least 30 seconds"

dump() { # database port
  local out="$DB_BACKUPS/$1.dump"
  if setpriv --reuid=postgres --regid=postgres --clear-groups "$PGBIN/pg_dump" -h "$PGSOCK" -p "$2" -Fc "$1" > "$out.tmp" && [[ -s "$out.tmp" ]]; then
    [[ -f "$out" ]] && cp -f "$out" "$out.prev"
    mv -f "$out.tmp" "$out"
  else
    rm -f "$out.tmp"
    log "WARNING: backup of $1 failed; the previous backup is kept"
    return 1
  fi
}
backup_all() {
  local ok=0
  if local_app_db; then dump openwebui 5432 || ok=1; fi
  if local_vector_db; then dump openwebui_vectors "$(vector_port)" || ok=1; fi
  tar -C "$SECRETS" -cf "$DB_BACKUPS/secrets.tar.tmp" . && mv -f "$DB_BACKUPS/secrets.tar.tmp" "$DB_BACKUPS/secrets.tar" || ok=1
  (( ok )) || log "databases and keys backed up to $DB_BACKUPS"
}
stop() { log "final backup before shutdown"; backup_all; exit 0; }
trap stop TERM INT
wait_for=$(( interval < 120 ? interval : 120 ))
while true; do
  sleep "$wait_for" & wait $!
  backup_all
  wait_for=$interval
done
