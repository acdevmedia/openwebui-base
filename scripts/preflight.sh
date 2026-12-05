#!/usr/bin/env bash
SERVICE=preflight
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"

"$OWUI_HOME/bin/owui-manifest" validate "$MANIFEST" >/dev/null || die "invalid model manifest or override"
log "$("$OWUI_HOME/bin/owui-manifest" summary "$MANIFEST")"

mkdir -p "$OWUI_ROOT" && touch "$OWUI_ROOT/.write-test" && rm "$OWUI_ROOT/.write-test" || die "$OWUI_ROOT is not writable"
if ! mountpoint -q "$OWUI_ROOT"; then
  if [[ -n "${RUNPOD_POD_ID:-}" && "${OWUI_ALLOW_EPHEMERAL:-false}" != true ]]; then
    die "$OWUI_ROOT is not a mounted volume: attach a volume, or set OWUI_ALLOW_EPHEMERAL=true to lose all data with the pod"
  fi
  log "WARNING: $OWUI_ROOT is not a separate mount; data lives only as long as this container"
fi

need=$("$OWUI_HOME/bin/owui-manifest" get "$MANIFEST" hardware.minimum_disk_gib)
free=$(df -BG --output=avail "$OWUI_ROOT" | tail -1 | tr -dc '0-9')
log "disk: ${free} GiB free on $OWUI_ROOT (profile minimum ${need} GiB including cached weights)"
log "ram: $(awk '/MemTotal/ {printf "%.0f GiB total", $2/1048576} /MemAvailable/ {printf ", %.0f GiB available", $2/1048576}' /proc/meminfo)"

if inference_enabled; then
  command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1 || die "no NVIDIA GPU visible (OWUI_INFERENCE=disabled runs CPU services only)"
  nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader | while read -r line; do log "gpu: $line"; done
  cuda=$(nvidia-smi | sed -n 's/.*CUDA Version: *\([0-9]*\)\..*/\1/p' | head -1)
  want=$("$OWUI_HOME/bin/owui-manifest" get "$MANIFEST" hardware.min_cuda_driver)
  [[ -z "$cuda" || "$cuda" -ge "${want%%.*}" ]] || die "host driver supports CUDA $cuda; this image needs $want or newer"
else
  log "WARNING: inference disabled by OWUI_INFERENCE"
fi
