#!/usr/bin/env bash
SERVICE=tika
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
heap=${TIKA_HEAP:-1g}
[[ "$heap" =~ ^[0-9]+[mg]$ ]] || die "TIKA_HEAP must look like 1g or 512m"
cd /tmp
exec setpriv --reuid=tika --regid=tika --init-groups env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp OMP_THREAD_LIMIT=2 \
  java "-Xmx$heap" -jar /opt/tika/tika-server.jar --host 127.0.0.1 --port 9998
