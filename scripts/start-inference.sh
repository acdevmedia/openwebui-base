#!/usr/bin/env bash
SERVICE=vllm
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
if ! inference_enabled; then
  log "inference disabled; vLLM not started"
  s6-svc -O . 2>/dev/null || true
  exit 0
fi
engine=$("$OWUI_HOME/bin/owui-manifest" get "$MANIFEST" inference.engine)
[[ "$engine" == vllm ]] || die "engine '$engine' is not built into this image (llamacpp adapter not included)"
mapfile -t args < <("$OWUI_HOME/bin/owui-manifest" vllm-args --check --model-path "$(cat /run/owui/model-path)" "$MANIFEST" | jq -r '.[]')
(( ${#args[@]} )) || die "could not render vLLM arguments"
log "$("$OWUI_HOME/bin/owui-manifest" summary "$MANIFEST")"
log "weights: $(du -shL "$(cat /run/owui/model-path)" | cut -f1)"
log "vllm serve ${args[*]}"
export VLLM_API_KEY; VLLM_API_KEY=$(read_secret vllm-api-key)
# vLLM prints its KV cache size and maximum concurrency itself; the log filter repeats those lines.
exec > >(python3 -u "$OWUI_HOME/scripts/log-filter.py") 2>&1
clean_env HOME=/root VLLM_API_KEY VLLM_NO_USAGE_STATS=1 VLLM_DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 \
  HF_HUB_DISABLE_TELEMETRY=1 PYTHONUNBUFFERED=1 LD_LIBRARY_PATH NVIDIA_VISIBLE_DEVICES CUDA_VISIBLE_DEVICES \
  OMP_NUM_THREADS -- vllm serve "${args[@]}"
