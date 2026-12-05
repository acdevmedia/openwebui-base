#!/usr/bin/env python3
"""Stop two pods from running PostgreSQL on the same volume.

  pg-lease.py acquire | run
A lease is stale 120 s after its last heartbeat. A graceful stop releases it.
"""
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

LEASE = Path(os.environ.get('OWUI_ROOT', '/workspace')) / 'postgres/.lease'
STALE = 120
INTERVAL = 30


def holder():
    return os.environ.get('RUNPOD_POD_ID') or os.environ.get('OWUI_INSTANCE_ID') or socket.gethostname()


def read():
    try:
        return json.loads(LEASE.read_text())
    except (OSError, ValueError):
        return None


def conflict(lease, me, now):
    return bool(lease) and lease.get('holder') != me and now - lease.get('heartbeat', 0) < STALE


def write():
    tmp = LEASE.with_suffix('.tmp')
    tmp.write_text(json.dumps({'holder': holder(), 'heartbeat': time.time()}))
    tmp.replace(LEASE)


def acquire():
    lease = read()
    if conflict(lease, holder(), time.time()):
        if os.environ.get('PG_FORCE_TAKEOVER') != 'true':
            print(f'[pg-lease] ERROR: the volume is in use by {lease["holder"]!r}. Stop that pod first. '
                  'If it is certainly gone, wait 2 minutes or set PG_FORCE_TAKEOVER=true.', file=sys.stderr)
            return 1
        print('[pg-lease] WARNING: forced takeover of the database lease', file=sys.stderr)
    LEASE.parent.mkdir(parents=True, exist_ok=True)
    write()
    return 0


def run():
    def stop(*_):
        lease = read()
        if lease and lease.get('holder') == holder():
            LEASE.unlink(missing_ok=True)
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while True:
        if conflict(read(), holder(), time.time()):
            print('[pg-lease] ERROR: another pod took the database lease; shutting down', file=sys.stderr)
            os.system('/run/s6/basedir/bin/halt')
            return 1
        write()
        time.sleep(INTERVAL)


if __name__ == '__main__':
    sys.exit(acquire() if sys.argv[1] == 'acquire' else run())
