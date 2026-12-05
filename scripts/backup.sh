#!/usr/bin/env bash
# pg_dump -Fc of each bundled database into /workspace/backups/<UTC time>/
SERVICE=backup
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
umask 077
out="$OWUI_ROOT/backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
dump() { setpriv --reuid=postgres --regid=postgres --init-groups "$PGBIN/pg_dump" -h "$PGSOCK" -p "$2" -Fc "$1" > "$out/$1.dump"; log "wrote $out/$1.dump"; }
local_app_db && dump openwebui 5432
local_vector_db && dump openwebui_vectors "$(vector_port)"
log "done: $out"
