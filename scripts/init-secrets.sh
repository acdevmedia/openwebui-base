#!/usr/bin/env bash
SERVICE=secrets
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
umask 077

# No trailing newline: shell and Python readers must see the identical value.
gen() { local v; v=$(openssl rand -base64 48 | tr -d '/+=\n'); printf '%s' "${v:0:40}"; }
put() { # file [override-env-name]
  local file="$SECRETS/$1" override=""
  [[ -n "${2:-}" ]] && override=$(env_value "$2")
  if [[ -n "$override" ]]; then
    [[ ${#override} -ge 12 ]] || die "$2 must be at least 12 characters"
    printf '%s' "$override" > "$file"
  elif [[ ! -s "$file" ]]; then
    gen > "$file"
    log "generated $1"
  fi
  chmod 600 "$file"
}
put pg-app-password OWUI_DB_APP_PASSWORD
put pg-vector-password OWUI_DB_VECTOR_PASSWORD
put webui-secret-key
put vllm-api-key
put searxng-secret
