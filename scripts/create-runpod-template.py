#!/usr/bin/env python3
"""Create or update this repo's Runpod Pod template.

    python3 scripts/create-runpod-template.py --dry-run   # print the payload, call nothing
    python3 scripts/create-runpod-template.py             # create or update the template

Sources: config/runpod-template.json (settings) and docs/runpod-readme.md (the
short README Runpod shows; keep it under 6,000 characters or the Runpod editor
refuses to save the template). RUNPOD_API_KEY comes from the environment or the
ignored .env.

Everything goes through Runpod's GraphQL API: rest.runpod.io no longer resolves,
and only GraphQL sets the HTTP port labels (ComfyUI, Copyparty) shown on Connect.
The existing template is found by templateId (config, generation or
.runpod/template-source.json), then by name, so renaming is safe.

The image must be a model-version tag that is anonymously pullable from GHCR.
Digests, sha- tags and latest are refused: they would freeze or blur the template.

This file is shared by every *-SETUP repo; edit it in runpod-templates/ and copy it.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRAPHQL = 'https://api.runpod.io/graphql'
README = ROOT / 'docs/runpod-readme.md'
README_LIMIT = 6000
LABELS = {'8080': 'Open WebUI', '5432': 'PostgreSQL', '22': 'SSH'}
UA = {'User-Agent': 'Mozilla/5.0'}  # Runpod's Cloudflare front end rejects default Python agents


def check_image(image):
    """The template image must be a model tag (no digest, no sha- or latest tag)."""
    m = re.fullmatch(r'ghcr\.io/([^@:]+):([A-Za-z0-9_.-]+)', image)
    if not m or m.group(2).startswith('sha-') or '-sha-' in m.group(2) or m.group(2) == 'latest':
        raise SystemExit(f'Template image must be a model-version tag, not a digest, sha- or latest tag: {image}')
    return m.group(1), m.group(2)


def tag_published(repo, tag):
    token = json.load(urllib.request.urlopen(urllib.request.Request(
        f'https://ghcr.io/token?scope=repository:{repo}:pull', headers=UA), timeout=30))['token']
    accept = ('application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, '
              'application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json')
    try:
        urllib.request.urlopen(urllib.request.Request(f'https://ghcr.io/v2/{repo}/manifests/{tag}', method='HEAD',
                               headers={**UA, 'Authorization': 'Bearer ' + token, 'Accept': accept}), timeout=30)
        return True
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            return False
        raise


def api_key():
    key = os.environ.get('RUNPOD_API_KEY')
    env = ROOT / '.env'
    if not key and env.is_file():
        for line in env.read_text().splitlines():
            if line.strip().startswith('RUNPOD_API_KEY='):
                key = line.split('=', 1)[1].strip().strip('"\'')
    if not key:
        raise SystemExit('RUNPOD_API_KEY is required (environment or .env)')
    return key


def graphql(key, query, variables=None):
    req = urllib.request.Request(GRAPHQL, data=json.dumps({'query': query, 'variables': variables or {}}).encode(),
                                 headers={**UA, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        result = json.load(r)
    if result.get('errors'):
        raise SystemExit('Runpod: ' + '; '.join(e.get('message', '?')[-300:] for e in result['errors']))
    return result['data']


def load(generation=None):
    """Return (config, saveTemplate input, known template id)."""
    config = json.loads((ROOT / 'config/runpod-template.json').read_text())
    known = config.get('templateId')
    source = ROOT / '.runpod/template-source.json'
    if generation:
        g = json.loads((ROOT / 'config/runpod-generations.json').read_text())[generation]
        repo = config['imageName'].rsplit(':', 1)[0]
        config = {**config, 'name': g['name'], 'env': {**config['env'], **g['env']},
                  'imageName': g.get('imageName', f'{repo}:{generation}')}
        known = g.get('templateId')
    elif not known and source.is_file():
        known = json.loads(source.read_text()).get('templateId')
    readme = README.read_text()
    if len(readme) > README_LIMIT:
        raise SystemExit(f'{README.relative_to(ROOT)} is {len(readme)} characters; keep it under {README_LIMIT}')
    labels = {p.split('/')[0]: l for p, l in config.get('portLabels', {}).items()}
    ports = config['ports']
    value = {
        'name': config['name'],
        'imageName': config['imageName'],
        'containerDiskInGb': config['containerDiskInGb'],
        'volumeInGb': config.get('volumeInGb') or 0,
        'volumeMountPath': config.get('volumeMountPath') or '/workspace',
        'isPublic': config.get('isPublic', True),
        'isServerless': False,
        'dockerArgs': '',
        'ports': ','.join(ports),
        'portsConfig': [{'port': p.split('/')[0], 'name': labels.get(p.split('/')[0]) or LABELS[p.split('/')[0]]} for p in ports],
        'env': [{'key': k, 'value': str(v)} for k, v in config['env'].items()],
        'readme': readme,
        'category': config.get('category', 'NVIDIA'),
        'startJupyter': False,
        'startSsh': False,
    }
    return config, value, known


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--dry-run', action='store_true', help='print the payload and call nothing')
    p.add_argument('--apply', action='store_true', help='accepted for compatibility; applying is the default')
    p.add_argument('--generation', help='a key of config/runpod-generations.json (FLUX: 1 or 3)')
    args = p.parse_args()
    config, value, known = load(args.generation)
    repo, tag = check_image(value['imageName'])
    if args.dry_run:
        print(json.dumps(value, indent=2))
        return
    if value['isPublic'] and not tag_published(repo, tag):
        raise SystemExit(f'{value["imageName"]} is not anonymously pullable from GHCR; publish it before a public template')
    key = api_key()
    templates = graphql(key, '{ myself { podTemplates { id name } } }')['myself']['podTemplates']
    matches = [t for t in templates if known and t['id'] == known] or [t for t in templates if t['name'] == value['name']]
    if len(matches) > 1:
        raise SystemExit(f'Several templates are named {value["name"]!r}; set templateId in the config')
    if matches:
        value['id'] = matches[0]['id']
    saved = graphql(key, 'mutation($input: SaveTemplateInput!) { saveTemplate(input: $input) '
                         '{ id name imageName isPublic portsConfig { port name } } }', {'input': value})['saveTemplate']
    print(('Updated' if matches else 'Created'), json.dumps(saved))
    if not matches:
        print('Record this id as "templateId" in config/runpod-template.json.', file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as e:
        raise SystemExit(f'HTTP {e.code}: {e.read(500).decode("utf-8", "replace")}')
