#!/usr/bin/env python3
"""Download the LLM, embedding and reranker snapshots at exact revisions.

Completeness is recorded in a marker; a matching marker means no network call at all.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(os.environ.get('OWUI_ROOT', '/workspace'))
HOME = Path(os.environ.get('OWUI_HOME', '/opt/owui'))
LLM_CACHE = ROOT / 'models/huggingface/hub'
EMB_CACHE = ROOT / 'models/embeddings'
GIB = 1024 ** 3

EMBEDDING = {
    'id': 'BAAI/bge-m3',
    'revision': '5617a9f61b028005a4858fdac845db406aefb181',
    'allow_patterns': ['1_Pooling/config.json', 'config.json', 'config_sentence_transformers.json', 'modules.json',
                       'pytorch_model.bin', 'sentence_bert_config.json', 'sentencepiece.bpe.model',
                       'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json'],
}
RERANKER = {
    'id': 'BAAI/bge-reranker-v2-m3',
    'revision': '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e',
    'allow_patterns': ['config.json', 'model.safetensors', 'sentencepiece.bpe.model', 'special_tokens_map.json',
                       'tokenizer.json', 'tokenizer_config.json'],
}


def log(message):
    print(f'[download] {message}', flush=True)


def repo_dir(cache, repo):
    return cache / f'models--{repo.replace("/", "--")}'


def snapshot_dir(cache, spec):
    return repo_dir(cache, spec['id']) / 'snapshots' / spec['revision']


def complete(cache, spec):
    marker = repo_dir(cache, spec['id']) / f'.complete-{spec["revision"]}.json'
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError):
        return False
    if data.get('patterns') != sorted(spec['allow_patterns']):
        return False
    snap = snapshot_dir(cache, spec)
    return all((snap / name).is_file() and (snap / name).stat().st_size == size for name, size in data['files'].items())


def write_ref(cache, spec):
    ref = repo_dir(cache, spec['id']) / 'refs/main'
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(spec['revision'])


def fetch(cache, spec, token, attempts=5):
    cache.mkdir(parents=True, exist_ok=True)
    locks = ROOT / 'models/.locks'
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / (spec['id'].replace('/', '--') + '.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if complete(cache, spec):
            log(f'{spec["id"]}@{spec["revision"][:12]}: cached and complete, no download')
            write_ref(cache, spec)
            return
        from fnmatch import fnmatch
        from huggingface_hub import HfApi, snapshot_download

        for attempt in range(1, attempts + 1):
            try:
                info = HfApi(token=token).model_info(spec['id'], revision=spec['revision'], files_metadata=True)
                files = {s.rfilename: s.size for s in info.siblings
                         if any(fnmatch(s.rfilename, p) for p in spec['allow_patterns'])}
                if not files:
                    raise RuntimeError('no files match allow_patterns')
                snap = snapshot_dir(cache, spec)
                missing = sum(size for name, size in files.items()
                              if not ((snap / name).is_file() and (snap / name).stat().st_size == size))
                free = shutil.disk_usage(cache).free
                needed = int(missing * 1.1) + 5 * GIB
                if free < needed:
                    raise SystemExit(f'[download] ERROR: {spec["id"]} needs {needed / GIB:.1f} GiB free, '
                                     f'only {free / GIB:.1f} GiB available on {cache}')
                log(f'{spec["id"]}@{spec["revision"][:12]}: downloading {missing / GIB:.1f} GiB (attempt {attempt})')
                snapshot_download(spec['id'], revision=spec['revision'], allow_patterns=spec['allow_patterns'],
                                  cache_dir=str(cache), token=token)
                bad = [n for n, s in files.items() if not (snap / n).is_file() or (snap / n).stat().st_size != s]
                if bad:
                    raise RuntimeError(f'incomplete files: {", ".join(bad)}')
                (repo_dir(cache, spec['id']) / f'.complete-{spec["revision"]}.json').write_text(
                    json.dumps({'patterns': sorted(spec['allow_patterns']), 'files': files}))
                write_ref(cache, spec)
                log(f'{spec["id"]}: complete')
                return
            except SystemExit:
                raise
            except Exception as e:  # network and hub errors are retried, a bounded number of times
                if attempt == attempts:
                    raise
                log(f'{spec["id"]}: {type(e).__name__}; retrying in {15 * attempt}s')
                time.sleep(15 * attempt)


def main():
    sys.dont_write_bytecode = True
    token = os.environ.get('HF_TOKEN') or None
    if token and token.lstrip().startswith('{{'):
        token = None
    jobs = [(EMB_CACHE, EMBEDDING), (EMB_CACHE, RERANKER)]
    llm = None
    if os.environ.get('OWUI_INFERENCE', 'enabled') != 'disabled':
        manifest = os.environ.get('OWUI_MANIFEST', str(HOME / 'model.yaml'))
        llm = json.loads(subprocess.check_output([str(HOME / 'bin/owui-manifest'), 'download-plan', manifest]))
        jobs.append((LLM_CACHE, llm))
    with ThreadPoolExecutor(len(jobs)) as pool:
        for future in [pool.submit(fetch, cache, spec, token) for cache, spec in jobs]:
            future.result()
    # The embedding cache is read by the unprivileged WebUI user.
    subprocess.run(['chmod', '-R', 'a+rX', str(EMB_CACHE)], check=False)  # some volumes refuse chmod
    if llm:
        Path('/run/owui/model-path').write_text(str(snapshot_dir(LLM_CACHE, llm)))
    log('all model files present')


if __name__ == '__main__':
    sys.exit(main())
