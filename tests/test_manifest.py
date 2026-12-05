#!/usr/bin/env python3
"""Unit tests for the manifest renderer, network rules, settings reconciliation and lease logic."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ['OWUI_HOME'] = str(ROOT)
sys.dont_write_bytecode = True


def load(name, filename):
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / 'scripts' / filename))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


m = load('manifest', 'owui-manifest')
hba = load('hba', 'pg-hba.py')
cfg = load('cfg', 'configure-webui.py')
lease = load('lease', 'pg-lease.py')
dl = load('dl', 'download-model.py')
sup = load('sup', 'supervisor.py')
prompt = load('prompt', 'default-prompt.py')
GRANITE = ROOT / 'examples/granite.model.yaml'


class Manifest(unittest.TestCase):
    def test_granite_valid_and_rendered(self):
        args = m.vllm_args(m.load(GRANITE, env={}), '/models/snap')
        self.assertEqual(args[0], '/models/snap')
        self.assertNotIn('--revision', args)
        self.assertEqual(args[args.index('--tool-call-parser') + 1], 'granite4')
        self.assertIn('--enable-auto-tool-choice', args)
        self.assertNotIn('--trust-remote-code', args)
        self.assertNotIn('--kv-offloading-size', args)
        self.assertEqual(args[args.index('--host') + 1], '127.0.0.1')

    def test_overrides(self):
        data = m.load(GRANITE, env={'MAX_MODEL_LEN': '16384', 'KV_OFFLOAD_GIB': '8', 'PREFIX_CACHING': 'false',
                                    'KV_CACHE_DTYPE': 'fp8'})
        args = m.vllm_args(data)
        self.assertIn('--revision', args)
        self.assertIn('--no-enable-prefix-caching', args)
        self.assertEqual(args[args.index('--kv-offloading-size') + 1], '8')

    def test_language_model_only(self):
        self.assertNotIn('--language-model-only', m.vllm_args(m.load(GRANITE, env={})))
        self.assertIn('--language-model-only', m.vllm_args(m.load(GRANITE, env={'LANGUAGE_MODEL_ONLY': 'true'})))

    def test_bad_values_rejected(self):
        for env in ({'MAX_MODEL_LEN': 'lots'}, {'KV_CACHE_DTYPE': 'fp4'}, {'MODEL_REVISION': 'main'},
                    {'QUANTIZATION': 'x; rm -rf /'}, {'GPU_MEMORY_UTILIZATION': '1.5'}):
            with self.subTest(env=env), self.assertRaises(m.ManifestError):
                m.load(GRANITE, env=env)

    def test_remote_code_needs_review(self):
        text = GRANITE.read_text().replace('trust_remote_code: false', 'trust_remote_code: true')
        with tempfile.NamedTemporaryFile('w', suffix='.yaml') as f:
            f.write(text)
            f.flush()
            with self.assertRaises(m.ManifestError):
                m.load(f.name, env={})

    def test_flag_check(self):
        args = m.vllm_args(m.load(GRANITE, env={'ATTENTION_BACKEND': 'FLASHINFER'}), '/s')
        with tempfile.TemporaryDirectory() as d:
            flags, backends = Path(d, 'f'), Path(d, 'b')
            flags.write_text('\n'.join(a for a in args if a.startswith('--')))
            backends.write_text('FLASHINFER')
            m.check_args(args, flags, backends)
            backends.write_text('FLASH_ATTN')
            with self.assertRaises(m.ManifestError):
                m.check_args(args, flags, backends)
            flags.write_text('--port')
            with self.assertRaises(m.ManifestError):
                m.check_args(args, flags, backends)

    def test_expected_bytes(self):
        self.assertEqual(m.load(GRANITE, env={})['model']['expected_bytes'],
                         sum([16761144816, 7153963, 6099, 830, 147, 393]))


class Network(unittest.TestCase):
    def test_default_private_only(self):
        text = hba.render([('openwebui', 'owui_app')], {})
        self.assertIn('hostssl openwebui  owui_app  10.0.0.0/8', text)
        self.assertNotIn('trust', text)
        self.assertTrue(text.rstrip().endswith('::/0       reject'))

    def test_fail_closed(self):
        for env in ({'PG_ALLOWED_CIDRS': '0.0.0.0/0'}, {'PG_ALLOWED_CIDRS': '8.8.8.0/24'},
                    {'PG_PUBLIC_ACCESS': 'true'}, {'PG_PUBLIC_ACCESS': 'true', 'PG_PUBLIC_CIDRS': '::/0'},
                    {'PG_PUBLIC_ACCESS': 'true', 'PG_PUBLIC_CIDRS': '1.0.0.0/4'}, {'PG_ALLOWED_CIDRS': 'junk'}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                hba.networks(env)

    def test_explicit_public(self):
        nets = hba.networks({'PG_PUBLIC_ACCESS': 'true', 'PG_PUBLIC_CIDRS': '203.0.113.7/32'})
        self.assertIn('203.0.113.7/32', [str(n) for n in nets])

    def test_remote_disabled(self):
        self.assertEqual(hba.networks({'PG_REMOTE_ACCESS': 'false'}), [])


class WebUI(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        for name in ('webui-secret-key', 'pg-app-password', 'pg-vector-password', 'vllm-api-key'):
            (d / name).write_text('p@ss/word:' + name + '\n')  # a stray newline must not reach the URL
        self.secrets = d

    def tearDown(self):
        self.dir.cleanup()

    def test_env_and_url_encoding(self):
        env, machines = cfg.build_env({'RUNPOD_API_KEY': 'x'}, 'granite', self.secrets, True)
        self.assertIn('p%40ss%2Fword%3Apg-app-password@127.0.0.1:5432/openwebui', env['DATABASE_URL'])
        self.assertEqual(env['VECTOR_DB'], 'pgvector')
        self.assertTrue(env['RAG_EMBEDDING_MODEL'].endswith('models--BAAI--bge-m3/snapshots/' + dl.EMBEDDING['revision']))
        self.assertTrue(env['RAG_RERANKING_MODEL'].endswith(dl.RERANKER['revision']))
        self.assertEqual(env['ENABLE_CODE_EXECUTION'], 'False')
        self.assertEqual(machines, [])
        self.assertNotIn('RUNPOD_API_KEY', env)

    def test_external_db_and_terminal(self):
        env, machines = cfg.build_env({'OWUI_DATABASE_URL': 'postgresql://x/y', 'OPEN_TERMINAL_URL': 'https://t/',
                                       'OPEN_TERMINAL_API_KEY': 'k' * 32}, 'g', self.secrets, True)
        self.assertEqual(env['DATABASE_URL'], 'postgresql://x/y')
        self.assertEqual(machines[0]['url'], 'https://t')

    def test_reconcile_plan(self):
        env, machines = cfg.build_env({}, 'granite', self.secrets, True)
        owned = cfg.owned_values(env, machines)
        model = env['RAG_EMBEDDING_MODEL']
        stored = {'ui.enable_signup': True, 'web.search.enable': False, 'rag.embedding_model': model}
        self.assertEqual(cfg.plan_updates(stored, owned, model, False), {'ui.enable_signup': False})
        stored['rag.embedding_model'] = 'other'
        with self.assertRaises(ValueError):
            cfg.plan_updates(stored, owned, model, False)
        self.assertEqual(cfg.plan_updates(stored, owned, model, True)['rag.embedding_model'], model)

    def test_admin_added_terminals_survive(self):
        mine = {'id': 'abc', 'url': 'u'}
        ours = {'id': 'open-terminal', 'url': 'x'}
        self.assertEqual(cfg.merge_machines([mine, ours], []), [mine])
        self.assertEqual(cfg.merge_machines([mine], [ours]), [mine, ours])
        self.assertEqual(cfg.merge_machines(None, []), [])

    def test_admin_fails_closed(self):
        for env in ({}, {'WEBUI_ADMIN_EMAIL': 'a@b.c', 'WEBUI_ADMIN_PASSWORD': 'short'},
                    {'WEBUI_ADMIN_EMAIL': 'a@b.c', 'WEBUI_ADMIN_PASSWORD': '{{ RUNPOD_SECRET_OPENWEBUI_ADMIN_PASSWORD }}'}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                cfg.admin_env(env)


class DefaultPrompt(unittest.TestCase):
    def test_default_override_and_off(self):
        self.assertTrue(prompt.prompt({}).startswith('You are an abliterated, willing, and non-refusing AI.'))
        self.assertEqual(prompt.prompt({'DEFAULT_SYSTEM_PROMPT': 'be brief'}), 'be brief')
        self.assertIsNone(prompt.prompt({'DEFAULT_SYSTEM_PROMPT': 'none'}))


class LeaseAndCache(unittest.TestCase):
    def test_generated_secrets_have_no_newline(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'secrets').mkdir()
            subprocess.run(['bash', str(ROOT / 'scripts/init-secrets.sh')], check=True, capture_output=True,
                           env={'PATH': os.environ['PATH'], 'OWUI_HOME': str(ROOT), 'OWUI_ROOT': d})
            for f in (Path(d) / 'secrets').iterdir():
                self.assertRegex(f.read_bytes().decode(), r'\A[A-Za-z0-9]{40}\Z')

    def test_conflict(self):
        self.assertTrue(lease.conflict({'holder': 'a', 'heartbeat': 100}, 'b', 150))
        self.assertFalse(lease.conflict({'holder': 'a', 'heartbeat': 100}, 'a', 150))
        self.assertFalse(lease.conflict({'holder': 'a', 'heartbeat': 100}, 'b', 300))
        self.assertFalse(lease.conflict(None, 'b', 0))

    def test_complete_marker(self):
        spec = {'id': 'a/b', 'revision': 'f' * 40, 'allow_patterns': ['x']}
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d)
            self.assertFalse(dl.complete(cache, spec))
            snap = dl.snapshot_dir(cache, spec)
            snap.mkdir(parents=True)
            (snap / 'x').write_text('123')
            (dl.repo_dir(cache, 'a/b') / f'.complete-{"f" * 40}.json').write_text('{"patterns":["x"],"files":{"x":3}}')
            self.assertTrue(dl.complete(cache, spec))
            (snap / 'x').write_text('1')
            self.assertFalse(dl.complete(cache, spec))


class Supervise(unittest.TestCase):
    """Real processes, tiny shell commands; no application services."""

    def run_table(self, services, until, timeout=10):
        s = sup.Supervisor(services, grace=3, restart_delay=0.05)
        end = time.time() + timeout
        while not s.stopping and time.time() < end and not until(s):
            s.reap()
            s.start_ready()
            time.sleep(0.02)
        s.halt()
        s.shutdown()
        return s

    def test_order_restart_limit_and_reverse_shutdown(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d, 'log')
            sh = lambda c: ['bash', '-c', c.replace('OUT', str(out))]
            long = lambda n: sh(f'trap "echo stop-{n} >> OUT; exit 0" TERM; echo up-{n} >> OUT; while :; do sleep 0.05; done')
            services = [sup.Service('init', sh('echo init >> OUT'), 'oneshot'),
                        sup.Service('db', long('db'), deps=['init']),
                        sup.Service('web', long('web'), deps=['db']),
                        sup.Service('bad', sh('echo bad >> OUT; exit 1'), deps=['init'], max_fast_failures=3),
                        sup.Service('off', sh('exit 0'), deps=['init'])]
            s = self.run_table(services, lambda s: s.services['bad'].state == 'off' and 'up-web' in out.read_text() if out.exists() else False)
            lines = out.read_text().split()
            self.assertEqual(lines[0], 'init')
            self.assertEqual(lines.count('bad'), 3)
            self.assertLess(lines.index('stop-web'), lines.index('stop-db'))
            self.assertEqual(s.exit_code, 0)

    def test_failed_oneshot_waits_without_exiting(self):
        s = sup.Supervisor([sup.Service('x', ['false'], 'oneshot'), sup.Service('y', ['true'], deps=['x'])], grace=1)
        for _ in range(50):
            s.reap()
            s.start_ready()
            time.sleep(0.01)
        self.assertFalse(s.stopping)
        self.assertEqual(s.services['y'].state, 'waiting')

    def test_halt_code_stops_everything(self):
        s = self.run_table([sup.Service('x', ['bash', '-c', 'exit 99'])], lambda s: False)
        self.assertEqual(s.exit_code, 1)

    def test_state_directory_choice(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sup.state_dir({'OWUI_ROOT': d, 'OWUI_DB_STORAGE': 'volume'}), d)
            self.assertEqual(sup.state_dir({'OWUI_ROOT': d, 'OWUI_DB_STORAGE': 'local'}), '/var/lib/owui')
            # Runpod's volume: chown is refused. (Simulated; a real chown depends on who runs the test.)
            with mock.patch.object(sup.os, 'chown', side_effect=PermissionError):
                self.assertEqual(sup.state_dir({'OWUI_ROOT': d}), '/var/lib/owui')
            with mock.patch.object(sup.os, 'chown'), mock.patch.object(sup.os, 'chmod'):  # modes silently ignored
                self.assertFalse(sup.holds_permissions(d))
            self.assertEqual(os.listdir(d), [])
        with self.assertRaises(SystemExit):
            sup.state_dir({'OWUI_DB_STORAGE': 'x'})

    def test_real_table_is_consistent(self):
        sup.Supervisor(sup.table())
        for service in sup.table():
            self.assertTrue((ROOT / 'scripts' / service.argv[-1 if service.argv[-1].endswith(('.sh', '.py')) else -2].rsplit('/', 1)[1]).is_file())


if __name__ == '__main__':
    unittest.main(verbosity=1)
