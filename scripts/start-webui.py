#!/usr/bin/env python3
"""Drop to the owui user and exec Open WebUI with exactly the generated environment."""
import json
import os

with open('/run/owui/webui.env') as f:
    env = json.load(f)
env.update({'PATH': '/opt/venvs/openwebui/bin:/usr/local/bin:/usr/bin:/bin', 'LANG': 'C.UTF-8',
            'PYTHONUNBUFFERED': '1'})
os.chdir(env['HOME'])
os.setgroups([])
os.setgid(1001)
os.setuid(1001)
os.execve('/opt/venvs/openwebui/bin/open-webui',
          ['open-webui', 'serve', '--host', '0.0.0.0', '--port', '8080'], env)
