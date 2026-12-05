#!/usr/bin/env bash
# live: the supervisor is up (long first-boot downloads must not cause restart loops).
# ready: every required service answers.
case "${1:-live}" in
  live) kill -0 "$(cat /run/owui/supervisor.pid 2>/dev/null)" 2>/dev/null ;;
  ready)
    [[ -f /run/owui/ready ]] \
      && curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:8080/health \
      && curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:9998/tika \
      && curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:8888/healthz ;;
  *) echo "usage: healthcheck.sh live|ready" >&2; exit 2 ;;
esac
