# Shared shell helpers. Sourced, not executed.
# shellcheck disable=SC2034  # variables are used by the scripts that source this file
set -Eeuo pipefail

OWUI_HOME="${OWUI_HOME:-/opt/owui}"
OWUI_ROOT="${OWUI_ROOT:-/workspace}"
# Set by the supervisor; the file covers shells opened with SSH.
OWUI_STATE_DIR="${OWUI_STATE_DIR:-$(cat /run/owui/state-dir 2>/dev/null || echo "$OWUI_ROOT")}"
export OWUI_STATE_DIR
SECRETS="$OWUI_STATE_DIR/secrets"
DB_BACKUPS="$OWUI_ROOT/db-backups"
local_state() { [[ "$OWUI_STATE_DIR" != "$OWUI_ROOT" ]]; }
MANIFEST="${OWUI_MANIFEST:-$OWUI_HOME/model.yaml}"
PGBIN=/usr/lib/postgresql/18/bin
PGSOCK=/run/postgresql

log() { printf '[%s] %s\n' "${SERVICE:-owui}" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

# A RunPod secret that was never created arrives as the literal "{{ RUNPOD_SECRET_x }}".
is_unresolved() { [[ "${1:-}" =~ ^\{\{[[:space:]]*RUNPOD_SECRET_ ]]; }
env_value() {
  local v="${!1:-}"
  if is_unresolved "$v"; then
    log "WARNING: $1 refers to a RunPod secret that does not exist; treating it as unset" >&2
    v=""
  fi
  printf '%s' "$v"
}

read_secret() { cat "$SECRETS/$1"; }
inference_enabled() { [[ "${OWUI_INFERENCE:-enabled}" != disabled ]]; }

# Is each database bundled (no external URL given)?
local_app_db() { [[ -z "$(env_value OWUI_DATABASE_URL 2>/dev/null)" ]]; }
local_vector_db() { [[ -z "$(env_value OWUI_PGVECTOR_DB_URL 2>/dev/null)" ]]; }
vector_separate() { [[ "${PG_VECTOR_SEPARATE:-false}" == true ]]; }
vector_port() { if vector_separate; then echo 5433; else echo 5432; fi; }
pg_datadir() { if [[ "$1" == vector ]]; then echo "$OWUI_STATE_DIR/postgres-vector/data"; else echo "$OWUI_STATE_DIR/postgres/data"; fi; }

# Run a command with only the named variables (and PATH) in its environment.
# Usage: clean_env VAR1 VAR2=value ... -- command args
clean_env() {
  local keep=("PATH=$PATH" "LANG=C.UTF-8")
  while [[ $# -gt 0 && "$1" != -- ]]; do
    if [[ "$1" == *=* ]]; then keep+=("$1"); elif [[ -n "${!1+x}" ]]; then keep+=("$1=${!1}"); fi
    shift
  done
  shift
  exec env -i "${keep[@]}" "$@"
}

wait_http() { # url timeout_seconds
  local end=$((SECONDS + $2))
  until curl -fsS -o /dev/null --max-time 5 "$1"; do
    (( SECONDS < end )) || return 1
    sleep 2
  done
}
