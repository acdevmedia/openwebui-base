#!/usr/bin/env bash
SERVICE=storage
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
umask 022
r="$OWUI_ROOT"
mkdir -p "$r"/{models/huggingface,models/gguf,models/embeddings,models/.locks,openwebui/data,postgres/data,terminal/workspace,config,secrets,logs,backups}
vector_separate && mkdir -p "$r/postgres-vector/data"
chmod 755 "$r" "$r/models" "$r/models/embeddings"
chown root:root "$r/secrets" && chmod 700 "$r/secrets"
chmod 700 "$r/backups"
chown postgres:postgres "$r/postgres/data" && chmod 700 "$r/postgres/data"
if vector_separate; then chown postgres:postgres "$r/postgres-vector/data" && chmod 700 "$r/postgres-vector/data"; fi
chown owui:owui "$r/openwebui" "$r/openwebui/data" && chmod 750 "$r/openwebui/data"
mkdir -p /run/owui "$PGSOCK" && chown postgres:postgres "$PGSOCK" && chmod 2775 "$PGSOCK"
rm -f /run/owui/ready /run/owui/inference-ready
log "directories ready under $r"
