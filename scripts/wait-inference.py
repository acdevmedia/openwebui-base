#!/usr/bin/env python3
"""Ready only after /v1/models lists the served name and a real streamed completion succeeds."""
import json
import os
import sys
import time
import urllib.request

BASE = 'http://127.0.0.1:8000/v1'


def request(path, key, body=None, timeout=60):
    headers = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    data = json.dumps(body).encode() if body else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=headers), timeout=timeout)


def stream_ok(lines):
    chunks, done = 0, False
    for raw in lines:
        line = raw.decode().strip()
        if line == 'data: [DONE]':
            done = True
        elif line.startswith('data: ') and json.loads(line[6:]).get('choices'):
            chunks += 1
    return chunks > 0 and done


def check(name, key):
    with request('/models', key, timeout=10) as r:
        if name not in [m['id'] for m in json.load(r)['data']]:
            return False
    body = {'model': name, 'stream': True, 'max_tokens': 8, 'messages': [{'role': 'user', 'content': 'Say hi.'}]}
    with request('/chat/completions', key, body, timeout=300) as r:
        return stream_ok(r)


def main():
    name = sys.argv[1]
    key = open(os.path.join(os.environ.get('OWUI_STATE_DIR') or os.environ.get('OWUI_ROOT', '/workspace'), 'secrets/vllm-api-key')).read().rstrip('\n')
    deadline = time.time() + int(os.environ.get('OWUI_INFERENCE_TIMEOUT', '3600'))
    while time.time() < deadline:
        try:
            if check(name, key):
                print(f'[vllm] ready: {name} lists on /v1/models and streams chat completions', flush=True)
                return 0
        except Exception:
            pass
        time.sleep(10)
    print('[vllm] ERROR: inference did not become ready in time', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
