#!/usr/bin/env python3
"""Build the WebUI environment and reconcile deployment-owned persisted settings.

Runs with the WebUI virtualenv (psycopg). Writes /run/owui/webui.env (JSON, mode 0600).
"""
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(os.environ.get('OWUI_ROOT', '/workspace'))
STATE = Path(os.environ.get('OWUI_STATE_DIR') or ROOT)
HOME = Path(os.environ.get('OWUI_HOME', '/opt/owui'))
OUT = Path(os.environ.get('OWUI_WEBUI_ENV_FILE', '/run/owui/webui.env'))
EMBEDDING_KEY = 'rag.embedding_model'


def value(env, name):
    v = env.get(name, '')
    if v.lstrip().startswith('{{'):
        print(f'[configure] WARNING: {name} refers to a missing RunPod secret; treating it as unset')
        return ''
    return v


def read_secret(secrets_dir, name):
    return (secrets_dir / name).read_text().rstrip('\n')


def db_url(env, override, role, secret, database, port, secrets_dir):
    external = value(env, override)
    if external:
        return external
    password = read_secret(secrets_dir, secret)
    return f'postgresql://{role}:{quote(password, safe="")}@127.0.0.1:{port}/{database}'


def rag_model_paths():
    """Snapshot directories of the pinned embedding and reranker models.

    WebUI gets paths rather than repo names: by name, huggingface_hub rejects our selective
    snapshots as incomplete in offline mode. A path is loaded as it is.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location('download_model', Path(__file__).with_name('download-model.py'))
    dl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dl)
    cache = ROOT / 'models/embeddings'
    return str(dl.snapshot_dir(cache, dl.EMBEDDING)), str(dl.snapshot_dir(cache, dl.RERANKER))


def build_env(env, served_name, secrets_dir, inference):
    port = 5433 if env.get('PG_VECTOR_SEPARATE') == 'true' else 5432
    machines = []
    url, key = value(env, 'OPEN_TERMINAL_URL'), value(env, 'OPEN_TERMINAL_API_KEY')
    if url and key:
        if len(key) < 24:
            raise ValueError('OPEN_TERMINAL_API_KEY must be at least 24 characters')
        machines = [{'id': 'open-terminal', 'url': url.rstrip('/'), 'key': key, 'name': 'Open Terminal',
                     'auth_type': 'bearer', 'config': {'access_grants': []}}]
    elif url or key:
        print('[configure] WARNING: set both OPEN_TERMINAL_URL and OPEN_TERMINAL_API_KEY; terminal not configured')
    embedding, reranker = rag_model_paths()
    result = {
        'HOME': str(ROOT / 'openwebui'),
        'DATA_DIR': str(ROOT / 'openwebui/data'),
        'WEBUI_AUTH': 'True', 'ENABLE_SIGNUP': 'False', 'DEFAULT_USER_ROLE': 'pending',
        'WEBUI_SECRET_KEY': read_secret(secrets_dir, 'webui-secret-key'),
        'DATABASE_URL': db_url(env, 'OWUI_DATABASE_URL', 'owui_app', 'pg-app-password', 'openwebui', 5432, secrets_dir),
        'VECTOR_DB': 'pgvector',
        'PGVECTOR_DB_URL': db_url(env, 'OWUI_PGVECTOR_DB_URL', 'owui_vector', 'pg-vector-password',
                                  'openwebui_vectors', port, secrets_dir),
        'PGVECTOR_CREATE_EXTENSION': 'false',
        'ENABLE_OPENAI_API': 'True' if inference else 'False',
        'OPENAI_API_BASE_URLS': 'http://127.0.0.1:8000/v1' if inference else '',
        'OPENAI_API_KEYS': read_secret(secrets_dir, 'vllm-api-key') if inference else '',
        'ENABLE_OLLAMA_API': 'False',
        'DEFAULT_MODELS': served_name,
        'CONTENT_EXTRACTION_ENGINE': 'tika', 'TIKA_SERVER_URL': 'http://127.0.0.1:9998', 'TIKA_SERVER_VERSION': '3',
        'RAG_EMBEDDING_ENGINE': '', 'RAG_EMBEDDING_MODEL': embedding,
        'RAG_RERANKING_ENGINE': '', 'RAG_RERANKING_MODEL': reranker,
        'RAG_EMBEDDING_MODEL_AUTO_UPDATE': 'False', 'RAG_RERANKING_MODEL_AUTO_UPDATE': 'False',
        'ENABLE_RAG_HYBRID_SEARCH': 'True',
        'SENTENCE_TRANSFORMERS_HOME': str(ROOT / 'models/embeddings'),
        'HF_HOME': str(ROOT / 'openwebui/data/hf'),
        'OFFLINE_MODE': 'true', 'USE_CUDA_DOCKER': 'false', 'CUDA_VISIBLE_DEVICES': '',
        'ENABLE_WEB_SEARCH': 'True', 'WEB_SEARCH_ENGINE': 'searxng',
        'SEARXNG_QUERY_URL': 'http://127.0.0.1:8888/search',
        'ENABLE_CODE_EXECUTION': 'False', 'ENABLE_CODE_INTERPRETER': 'False',
        'RAG_FILE_MAX_SIZE': env.get('OWUI_UPLOAD_MAX_MB') or '100',
        'RAG_FILE_MAX_COUNT': env.get('OWUI_UPLOAD_MAX_COUNT') or '10',
        'MACHINE_CONNECTIONS': json.dumps(machines),
        'ENABLE_VERSION_UPDATE_CHECK': 'False', 'ENABLE_PERSISTENT_CONFIG': 'True',
    }
    for passthrough in ('WEBUI_URL', 'CORS_ALLOW_ORIGIN'):
        if env.get(passthrough):
            result[passthrough] = env[passthrough]
    return result, machines


def owned_values(webui, machines):
    """Persisted keys the deployment controls. Everything else belongs to the admin."""
    inference = webui['ENABLE_OPENAI_API'] == 'True'
    owned = {
        'ollama.enable': False,
        'rag.content_extraction_engine': 'tika',
        'rag.tika_server_url': webui['TIKA_SERVER_URL'],
        'rag.tika_server_version': '3',
        'rag.embedding_engine': '',
        'rag.reranking_engine': '',
        'rag.reranking_model': webui['RAG_RERANKING_MODEL'],
        'web.search.engine': 'searxng',
        'web.search.searxng_query_url': webui['SEARXNG_QUERY_URL'],
        'ui.default_models': webui['DEFAULT_MODELS'],
        'ui.enable_signup': False,
    }
    if inference:
        owned.update({
            'openai.enable': True,
            'openai.api_base_urls': [webui['OPENAI_API_BASE_URLS']],
            'openai.api_keys': [webui['OPENAI_API_KEYS']],
        })
    return owned


def merge_machines(stored, ours):
    """The deployment owns only its own terminal entry; connections added in the admin screen stay."""
    return [c for c in stored or [] if c.get('id') != 'open-terminal'] + ours


def plan_updates(stored, owned, embedding, allow_embedding_change):
    """stored: {key: value} from the config table. Returns {key: new value}."""
    updates = {k: v for k, v in owned.items() if k in stored and stored[k] != v}
    if EMBEDDING_KEY in stored and stored[EMBEDDING_KEY] != embedding:
        if not allow_embedding_change:
            raise ValueError(
                f'stored embedding model differs from {embedding}. Existing vectors are incompatible. Restore the '
                'previous model, or set OWUI_ALLOW_EMBEDDING_CHANGE=true and reindex in Admin Settings > Documents.')
        updates[EMBEDDING_KEY] = embedding
    return updates


def reconcile(webui, machines, env):
    """Apply deployment-owned values to an existing database. Returns True if an admin exists."""
    import psycopg

    with psycopg.connect(webui['DATABASE_URL'], connect_timeout=15) as db, db.cursor() as cur:
        cur.execute("SELECT to_regclass('public.config'), to_regclass('public.user')")
        has_config, has_user = cur.fetchone()
        if has_config:
            cur.execute('SELECT key, value FROM config')
            stored = dict(cur.fetchall())
            owned = owned_values(webui, machines)
            owned['machines.connections'] = merge_machines(stored.get('machines.connections'), machines)
            updates = plan_updates(stored, owned, webui['RAG_EMBEDDING_MODEL'],
                                   env.get('OWUI_ALLOW_EMBEDDING_CHANGE') == 'true')
            for key, new in updates.items():
                cur.execute('UPDATE config SET value = %s::json, updated_at = extract(epoch from now())::bigint '
                            'WHERE key = %s', (json.dumps(new), key))
            if updates:
                print(f'[configure] reconciled settings: {", ".join(sorted(updates))}')
            if EMBEDDING_KEY in updates:
                print('[configure] WARNING: embedding model changed; run Reindex in Admin Settings > Documents')
        if not has_user:
            return False
        cur.execute('SELECT 1 FROM "user" WHERE role = \'admin\' LIMIT 1')
        return cur.fetchone() is not None


def admin_env(env):
    email, password = value(env, 'WEBUI_ADMIN_EMAIL'), value(env, 'WEBUI_ADMIN_PASSWORD')
    if '@' not in email or len(password) < 12:
        raise ValueError('no administrator exists yet. Set WEBUI_ADMIN_EMAIL and WEBUI_ADMIN_PASSWORD '
                         '(12+ characters; on RunPod create the secret OPENWEBUI_ADMIN_PASSWORD). '
                         'Open WebUI stays down until then.')
    return {'WEBUI_ADMIN_EMAIL': email, 'WEBUI_ADMIN_PASSWORD': password,
            'WEBUI_ADMIN_NAME': env.get('WEBUI_ADMIN_NAME') or 'Admin'}


def main():
    env = dict(os.environ)
    manifest = env.get('OWUI_MANIFEST', str(HOME / 'model.yaml'))
    import subprocess
    served = subprocess.check_output(['/usr/bin/python3', str(HOME / 'bin/owui-manifest'), 'get', manifest,
                                      'model.served_name'], text=True).strip()
    try:
        webui, machines = build_env(env, served, STATE / 'secrets', env.get('OWUI_INFERENCE', 'enabled') != 'disabled')
        if not reconcile(webui, machines, env):
            webui.update(admin_env(env))
    except ValueError as e:
        print(f'[configure] ERROR: {e}', file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(OUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(webui, f)
    print(f'[configure] WebUI configuration written; terminal: {"external" if machines else "not configured"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
