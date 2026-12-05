#!/usr/bin/env bash
# Prints how to reach the pod. Never prints passwords.
SERVICE=connect
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
[[ -n "${RUNPOD_POD_ID:-}" ]] && log "Open WebUI: https://${RUNPOD_POD_ID}-8080.proxy.runpod.net"
host=${RUNPOD_PUBLIC_IP:-<public-ip>}
p5432=${RUNPOD_TCP_PORT_5432:-<mapped-port>}
ca="$OWUI_ROOT/config/postgres-ca.crt"
[[ -s "$ca" ]] && log "PostgreSQL CA: $ca  SHA-256 $(openssl x509 -in "$ca" -noout -fingerprint -sha256 | cut -d= -f2)"
log "app db:    psql \"host=$host port=$p5432 dbname=openwebui user=owui_app sslmode=verify-ca sslrootcert=postgres-ca.crt\""
if vector_separate; then p=${RUNPOD_TCP_PORT_5433:-<mapped-port-5433>}; else p=$p5432; fi
log "vector db: psql \"host=$host port=$p dbname=openwebui_vectors user=owui_vector sslmode=verify-ca sslrootcert=postgres-ca.crt\""
local_state && log "databases are on local disk; backups in $DB_BACKUPS"
log "passwords: $SECRETS/pg-app-password and pg-vector-password (or your RunPod secrets)"
