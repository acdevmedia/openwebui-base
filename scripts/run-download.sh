#!/usr/bin/env bash
# The only process that receives HF_TOKEN.
SERVICE=download
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
HF_TOKEN=$(env_value HF_TOKEN 2>/dev/null)
export HF_TOKEN OWUI_ROOT OWUI_HOME OWUI_MANIFEST="$MANIFEST"
clean_env HOME=/root OWUI_ROOT OWUI_HOME OWUI_MANIFEST OWUI_INFERENCE HF_TOKEN HF_HUB_DISABLE_TELEMETRY=1 \
  MODEL_ID MODEL_REVISION HF_ENDPOINT -- /usr/bin/python3 -u "$OWUI_HOME/scripts/download-model.py"
