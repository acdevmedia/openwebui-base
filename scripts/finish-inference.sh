#!/usr/bin/env bash
# After 3 failures within 15 minutes of starting, stop restarting so the log stays readable.
[[ "${1:-0}" == 0 ]] && exit 0
now=$(date +%s); started=$(cat /run/owui/vllm-started 2>/dev/null || echo "$now")
if (( now - started < 900 )); then n=$(( $(cat /run/owui/vllm-fails 2>/dev/null || echo 0) + 1 )); else n=1; fi
echo "$n" > /run/owui/vllm-fails
if (( n >= 3 )); then echo "[vllm] ERROR: failed $n times; not restarting. Fix the cause above and restart the pod."; exit 125; fi
sleep 10
