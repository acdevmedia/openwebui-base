#!/usr/bin/env bash
# Idempotent initdb, configuration, roles, databases and the vector extension.
SERVICE=postgres-init
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"

as_pg() { setpriv --reuid=postgres --regid=postgres --init-groups env -i PATH="$PGBIN:$PATH" LANG=C.UTF-8 "$@"; }

stop_temp() { as_pg pg_ctl -D "$running_data" -m fast -w stop >/dev/null; }

init_instance() { # instance port db:role...
  local instance=$1 port=$2; shift 2
  local data fresh=false; data=$(pg_datadir "$instance")
  if [[ ! -s "$data/PG_VERSION" ]]; then
    fresh=true
    log "initialising $instance cluster in $data"
    as_pg initdb -D "$data" -E UTF8 --locale=C.UTF-8 --data-checksums --auth-local=peer --auth-host=scram-sha-256 >/dev/null
  fi
  [[ "$(cat "$data/PG_VERSION")" == 18 ]] || die "$data was created by PostgreSQL $(cat "$data/PG_VERSION"); dump and restore it, do not reuse it"

  local listen='*'
  [[ "${PG_REMOTE_ACCESS:-true}" == true ]] || listen=127.0.0.1
  mkdir -p "$data/owui.conf.d" && chown postgres:postgres "$data/owui.conf.d"
  cat > "$data/owui.conf.d/10-owui.conf" <<CONF
listen_addresses = '$listen'
port = $port
unix_socket_directories = '$PGSOCK'
ssl = on
ssl_cert_file = '/etc/owui-tls/server.crt'
ssl_key_file = '/etc/owui-tls/server.key'
ssl_min_protocol_version = 'TLSv1.2'
password_encryption = 'scram-sha-256'
log_connections = on
max_connections = 100
CONF
  grep -q "^include_dir = 'owui.conf.d'" "$data/postgresql.conf" || echo "include_dir = 'owui.conf.d'" >> "$data/postgresql.conf"
  python3 "$OWUI_HOME/scripts/pg-hba.py" "$@" > /run/owui/pg_hba.conf || die "refusing to start with this network configuration"
  install -m 600 -o postgres -g postgres /run/owui/pg_hba.conf "$data/pg_hba.conf"

  as_pg pg_ctl -D "$data" -w -t 120 -o "-c listen_addresses=''" start >/dev/null
  running_data=$data
  trap stop_temp EXIT
  local pair db role pwfile
  for pair in "$@"; do
    db=${pair%%:*}; role=${pair#*:}
    if [[ "$role" == owui_app ]]; then pwfile=pg-app-password; else pwfile=pg-vector-password; fi
    # The password goes over stdin, never on a command line; statement logging is off for this session.
    {
      printf '\\set pw %s\n' "'$(read_secret "$pwfile" | sed "s/\\\\/\\\\\\\\/g; s/'/''/g")'"
      cat <<SQL
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SELECT 'CREATE ROLE $role' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$role') \gexec
ALTER ROLE $role WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 50 PASSWORD :'pw';
SELECT 'CREATE DATABASE $db OWNER $role' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$db') \gexec
REVOKE ALL ON DATABASE $db FROM PUBLIC;
\connect $db
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO $role;
SQL
      if [[ "$db" == openwebui_vectors ]]; then
        cat <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
ALTER EXTENSION vector UPDATE;
SELECT 'pgvector ' || extversion FROM pg_extension WHERE extname = 'vector';
SQL
      fi
    } | as_pg psql -X -q -t -v ON_ERROR_STOP=1 -h "$PGSOCK" -p "$port" -d postgres | sed '/^[[:space:]]*$/d; s/^ */[postgres-init] /'
    log "database $db ready for role $role"
    if local_state && $fresh && [[ -s "$DB_BACKUPS/$db.dump" ]]; then
      # An empty database must never be started (and later backed up) in place of a failed restore.
      if ! as_pg pg_restore -h "$PGSOCK" -p "$port" --clean --if-exists --exit-on-error -d "$db" < "$DB_BACKUPS/$db.dump"; then
        as_pg pg_ctl -D "$data" -m fast -w stop >/dev/null; trap - EXIT
        rm -rf "$data"
        die "could not restore $db from $DB_BACKUPS/$db.dump (the previous backup is $db.dump.prev); startup stopped"
      fi
      log "restored $db from the backup of $(date -u -r "$DB_BACKUPS/$db.dump" +%FT%TZ)"
    fi
  done
  as_pg pg_ctl -D "$data" -m fast -w stop >/dev/null
  trap - EXIT
}

main_pairs=(); vector_pairs=()
local_app_db && main_pairs+=(openwebui:owui_app)
if local_vector_db; then
  if vector_separate; then vector_pairs+=(openwebui_vectors:owui_vector); else main_pairs+=(openwebui_vectors:owui_vector); fi
fi
if (( ${#main_pairs[@]} )); then init_instance main 5432 "${main_pairs[@]}"; else log "no bundled database on 5432 (external URLs)"; fi
if (( ${#vector_pairs[@]} )); then init_instance vector 5433 "${vector_pairs[@]}"; fi
touch /run/owui/db-restored
