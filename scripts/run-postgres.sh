#!/usr/bin/env bash
SERVICE=postgres
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
instance=${1:-main}
data=$(pg_datadir "$instance")
exec 2>&1
wanted() {
  if [[ "$instance" == vector ]]; then vector_separate && local_vector_db
  else local_app_db || { local_vector_db && ! vector_separate; }; fi
}
if ! wanted; then
  s6-svc -O . 2>/dev/null || true
  exit 0
fi
exec setpriv --reuid=postgres --regid=postgres --init-groups env -i PATH="$PGBIN:/usr/bin:/bin" LANG=C.UTF-8 "$PGBIN/postgres" -D "$data"
