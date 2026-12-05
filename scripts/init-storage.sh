#!/usr/bin/env bash
SERVICE=storage
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
umask 022
r="$OWUI_ROOT" s="$OWUI_STATE_DIR"
mkdir -p "$r"/{models/huggingface,models/gguf,models/embeddings,models/.locks,openwebui/data,postgres,terminal/workspace,config,logs,backups}
mkdir -p "$s"/{secrets,postgres/data}
vector_separate && mkdir -p "$s/postgres-vector/data"

# Database files and secrets must be on a filesystem that really enforces this.
chmod 755 "$s" "$s/postgres"
chown root:root "$s/secrets" && chmod 700 "$s/secrets"
chown postgres:postgres "$s/postgres/data" && chmod 700 "$s/postgres/data"
if vector_separate; then chmod 755 "$s/postgres-vector"; chown postgres:postgres "$s/postgres-vector/data"; chmod 700 "$s/postgres-vector/data"; fi

if local_state; then
  mkdir -p "$DB_BACKUPS"
  # Best effort: a volume like Runpod's refuses these, an ordinary one accepts them.
  chown owui:owui "$r/openwebui" "$r/openwebui/data" 2>/dev/null || true
  chmod 755 "$r" "$r/models" "$r/models/embeddings" 2>/dev/null || true
  # A new pod starts with an empty local disk: bring back the keys saved beside the database backups.
  if [[ -z "$(ls -A "$s/secrets")" && -s "$DB_BACKUPS/secrets.tar" ]]; then
    tar -C "$s/secrets" --no-same-owner --no-same-permissions -xf "$DB_BACKUPS/secrets.tar"
    chmod -R go-rwx "$s/secrets"
    log "restored keys from $DB_BACKUPS"
  fi
else
  chmod 755 "$r" "$r/models" "$r/models/embeddings"
  chmod 700 "$r/backups"
  chown owui:owui "$r/openwebui" "$r/openwebui/data" && chmod 750 "$r/openwebui/data"
fi
setpriv --reuid=owui --regid=owui --clear-groups bash -c 'f="$1/.write-test"; : > "$f" && rm -f "$f"' _ "$r/openwebui/data" \
  || die "Open WebUI cannot write to $r/openwebui/data on this volume ($(stat -c 'owner %u:%g mode %a' "$r/openwebui/data"))"
mkdir -p /run/owui "$PGSOCK" && chown postgres:postgres "$PGSOCK" && chmod 2775 "$PGSOCK"
rm -f /run/owui/ready /run/owui/db-restored
log "directories ready; databases and keys in $s"
