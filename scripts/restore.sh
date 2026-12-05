#!/usr/bin/env bash
# restore.sh DUMPFILE DATABASE --yes     (stop Open WebUI first: /opt/owui/scripts/supervisor.py stop openwebui)
SERVICE=restore
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
[[ $# -eq 3 && "$3" == --yes ]] || die "usage: restore.sh DUMPFILE DATABASE --yes (replaces objects in DATABASE)"
dumpfile=$1 db=$2
[[ -f "$dumpfile" ]] || die "no such file: $dumpfile"
[[ "$db" =~ ^[a-z_][a-z0-9_]*$ ]] || die "invalid database name"
if [[ "$db" == openwebui_vectors* ]]; then port=$(vector_port); else port=${PGPORT:-5432}; fi
setpriv --reuid=postgres --regid=postgres --init-groups "$PGBIN/pg_restore" -h "$PGSOCK" -p "$port" \
  --clean --if-exists --exit-on-error -d "$db" < "$dumpfile"
log "restored $dumpfile into $db"
