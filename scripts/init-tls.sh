#!/usr/bin/env bash
# Self-signed CA + server certificate for direct PostgreSQL TLS (verify-ca / verify-full).
SERVICE=tls
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
umask 077
d="$SECRETS/tls"; mkdir -p "$d"

if [[ -n "${PG_TLS_CERT_FILE:-}" && -n "${PG_TLS_KEY_FILE:-}" ]]; then
  cp "$PG_TLS_CERT_FILE" "$d/server.crt"; cp "$PG_TLS_KEY_FILE" "$d/server.key"
  log "using operator-provided certificate"
else
  san="DNS:localhost,IP:127.0.0.1"
  [[ -n "${RUNPOD_PUBLIC_IP:-}" ]] && san+=",IP:$RUNPOD_PUBLIC_IP"
  IFS=',' read -ra extra <<< "${PG_TLS_EXTRA_SANS:-}"
  for e in "${extra[@]}"; do
    e="${e// /}"; [[ -z "$e" ]] && continue
    [[ "$e" =~ ^[A-Za-z0-9.:-]+$ ]] || die "invalid entry in PG_TLS_EXTRA_SANS: $e"
    if [[ "$e" =~ ^[0-9.]+$ || "$e" == *:* ]]; then san+=",IP:$e"; else san+=",DNS:$e"; fi
  done
  if [[ ! -s "$d/ca.crt" ]]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=owui-ca" \
      -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
      -keyout "$d/ca.key" -out "$d/ca.crt" 2>/dev/null
  fi
  if [[ ! -s "$d/server.crt" || "$(cat "$d/san" 2>/dev/null)" != "$san" ]]; then
    openssl req -newkey rsa:3072 -nodes -subj "/CN=owui-postgres" -keyout "$d/server.key" -out "$d/server.csr" 2>/dev/null
    openssl x509 -req -in "$d/server.csr" -CA "$d/ca.crt" -CAkey "$d/ca.key" -CAcreateserial -days 825 \
      -extfile <(printf 'subjectAltName=%s\nextendedKeyUsage=serverAuth\n' "$san") -out "$d/server.crt" 2>/dev/null
    rm -f "$d/server.csr"
    printf '%s' "$san" > "$d/san"
    log "issued server certificate for $san"
  fi
  # The CA certificate is public material: clients need it for sslmode=verify-ca.
  install -m 644 "$d/ca.crt" "$OWUI_ROOT/config/postgres-ca.crt"
  log "CA SHA-256 fingerprint: $(openssl x509 -in "$d/ca.crt" -noout -fingerprint -sha256 | cut -d= -f2)"
  while read -r line; do log "$line"; done < "$d/ca.crt"
fi
# Readable by the database server only (copied outside the root-only secrets directory).
install -d -m 750 -o root -g postgres /etc/owui-tls
install -m 640 -o root -g postgres "$d/server.crt" "$d/server.key" /etc/owui-tls/
