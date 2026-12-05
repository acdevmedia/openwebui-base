#!/usr/bin/env python3
"""Small process supervisor that does not need to be PID 1 (Runpod runs its own init there).

Kinds:
  oneshot  must succeed before dependents start; failure leaves them unstarted
  service  restarted when it fails; exit 0 = intentionally off, 125 = give up, 99 = stop everything
  task     runs once; its failure is logged and nothing else happens
Shutdown stops dependents before their dependencies.

  supervisor.py                       run
  supervisor.py stop|start SERVICE    ask the running supervisor
"""
import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HOME = os.environ.get('OWUI_HOME', '/opt/owui')
RUN = Path(os.environ.get('OWUI_RUN', '/run/owui'))
GIVE_UP, HALT = 125, 99
FAST = 900  # a failure sooner than this after starting counts towards the limit


class Service:
    def __init__(self, name, argv, kind='service', deps=(), stop_signal=signal.SIGTERM, max_fast_failures=None):
        self.name, self.argv, self.kind, self.deps = name, argv, kind, tuple(deps)
        self.stop_signal, self.max_fast_failures = stop_signal, max_fast_failures
        self.pid = None
        self.state = 'waiting'  # waiting, running, done, off
        self.started = 0.0
        self.not_before = 0.0
        self.fast_failures = 0

    def satisfied(self):
        """Can dependents start?"""
        if self.kind == 'oneshot':
            return self.state == 'done'
        return self.state in ('running', 'done', 'off') or (self.state == 'waiting' and self.started > 0)


def table():
    s = f'{HOME}/scripts'
    sh = lambda name, *a: ['/usr/bin/env', 'bash', f'{s}/{name}', *a]
    py = lambda name, *a: ['/usr/bin/python3', '-u', f'{s}/{name}', *a]
    return [
        Service('preflight', sh('preflight.sh'), 'oneshot'),
        Service('storage', sh('init-storage.sh'), 'oneshot', ['preflight']),
        Service('secrets', sh('init-secrets.sh'), 'oneshot', ['storage']),
        Service('tls', sh('init-tls.sh'), 'oneshot', ['secrets']),
        Service('lease-acquire', py('pg-lease.py', 'acquire'), 'oneshot', ['storage']),
        Service('lease', py('pg-lease.py', 'run'), deps=['lease-acquire']),
        Service('init-postgres', sh('init-databases.sh'), 'oneshot', ['tls', 'lease-acquire']),
        Service('postgres', sh('run-postgres.sh', 'main'), deps=['init-postgres', 'lease'], stop_signal=signal.SIGINT),
        Service('postgres-vector', sh('run-postgres.sh', 'vector'), deps=['init-postgres', 'lease'], stop_signal=signal.SIGINT),
        Service('tika', sh('start-tika.sh'), deps=['storage']),
        Service('searxng', sh('start-searxng.sh'), deps=['secrets']),
        Service('sshd', sh('start-sshd.sh'), deps=['storage']),
        Service('hub-proxy', sh('start-hub-proxy.sh'), deps=['storage']),
        Service('model-download', sh('run-download.sh'), 'oneshot', ['storage']),
        Service('vllm', sh('start-inference.sh'), deps=['model-download', 'secrets'], max_fast_failures=3),
        # Stopped after Open WebUI and before PostgreSQL, so its last backup sees every write.
        Service('db-backup', sh('db-backup.sh'), deps=['postgres', 'postgres-vector']),
        Service('openwebui', sh('run-openwebui.sh'),
                deps=['db-backup', 'tika', 'searxng', 'model-download', 'secrets']),
        Service('ready', sh('mark-ready.sh'), 'task', ['openwebui']),
    ]


def log(message):
    print(f'[supervisor] {message}', flush=True)


def holds_permissions(directory):
    """Can this filesystem change owners and keep modes? Runpod's shared /workspace cannot."""
    probe = Path(directory) / '.permission-probe'
    try:
        probe.write_text('')
        os.chmod(probe, 0o600)
        os.chown(probe, 1001, 1001)
        info = probe.stat()
        return (info.st_mode & 0o777) == 0o600 and info.st_uid == 1001
    except OSError:
        return False
    finally:
        probe.unlink(missing_ok=True)


def state_dir(env):
    """Where databases and secrets live: on the volume if it can protect them, else on local disk."""
    root = env.get('OWUI_ROOT', '/workspace')
    mode = env.get('OWUI_DB_STORAGE', 'auto')
    if mode not in ('auto', 'volume', 'local'):
        raise SystemExit('OWUI_DB_STORAGE must be auto, volume or local')
    Path(root).mkdir(parents=True, exist_ok=True)
    if mode == 'local' or (mode == 'auto' and not holds_permissions(root)):
        return env.get('OWUI_LOCAL_STATE', '/var/lib/owui')
    return root


class Supervisor:
    def __init__(self, services, grace=60, restart_delay=5):
        self.services = {s.name: s for s in services}
        for s in services:
            unknown = set(s.deps) - set(self.services)
            if unknown:
                raise ValueError(f'{s.name} depends on unknown services {unknown}')
        self.grace, self.restart_delay = grace, restart_delay
        self.stopping = False
        self.exit_code = 0

    def spawn(self, s):
        process = subprocess.Popen(s.argv, start_new_session=True)
        process.returncode = 0  # reaped by this class, not by Popen
        s.pid, s.state, s.started = process.pid, 'running', time.monotonic()

    def finished(self, s, code):
        s.pid = None
        if self.stopping:
            s.state = 'off'
        elif s.kind == 'oneshot':
            if code == 0:
                s.state = 'done'
            else:
                # Staying up avoids a restart loop and keeps this message at the end of the log.
                s.state = 'off'
                log(f'ERROR: {s.name} failed with status {code}. Startup stopped here; fix the cause above and restart the pod.')
        elif s.kind == 'task':
            s.state = 'done'
            if code:
                log(f'{s.name} ended with status {code}')
        elif code == HALT:
            s.state = 'off'
            log(f'{s.name} asked to stop the container')
            self.halt(1)
        elif code in (0, GIVE_UP):
            s.state = 'off'
            if code:
                log(f'{s.name} is down and will not be restarted')
        else:
            s.fast_failures = s.fast_failures + 1 if time.monotonic() - s.started < FAST else 1
            if s.max_fast_failures and s.fast_failures >= s.max_fast_failures:
                s.state = 'off'
                log(f'{s.name} failed {s.fast_failures} times; not restarting. Fix the cause above and restart the pod.')
            else:
                s.state = 'waiting'
                delay = min(self.restart_delay * s.fast_failures, 60)
                s.not_before = time.monotonic() + delay
                log(f'{s.name} exited with status {code}; restarting in {delay:g}s')

    def halt(self, code=0):
        if not self.stopping:
            self.stopping, self.exit_code = True, code

    def reap(self):
        while True:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            for s in self.services.values():
                if s.pid == pid:
                    self.finished(s, os.waitstatus_to_exitcode(status))
                    break

    def start_ready(self):
        now = time.monotonic()
        for s in self.services.values():
            if s.state == 'waiting' and now >= s.not_before and all(self.services[d].satisfied() for d in s.deps):
                self.spawn(s)

    @staticmethod
    def send(s, sig):
        try:
            os.killpg(s.pid, sig)
        except ProcessLookupError:
            pass

    def control(self):
        for request in sorted((RUN / 'control').glob('*')):
            action, _, name = request.name.partition('.')
            request.unlink(missing_ok=True)
            s = self.services.get(name)
            if not s or s.kind != 'service':
                continue
            if action == 'stop':
                if s.pid:
                    self.send(s, s.stop_signal)
                    deadline = time.monotonic() + self.grace
                    while s.pid and time.monotonic() < deadline:
                        pid, _status = os.waitpid(s.pid, os.WNOHANG)
                        if pid:
                            s.pid = None
                        time.sleep(0.1)
                s.pid, s.state = None, 'off'
                log(f'{name} stopped on request')
            elif action == 'start' and s.state == 'off':
                s.state, s.fast_failures, s.not_before = 'waiting', 0, 0.0
                log(f'{name} start requested')

    def shutdown(self):
        log('shutting down')
        deadline, signalled = {}, set()
        while any(s.pid for s in self.services.values()):
            for s in self.services.values():
                if not s.pid:
                    continue
                if any(o.pid and s.name in o.deps for o in self.services.values()):
                    continue  # stop what depends on it first
                if s.name not in signalled:
                    signalled.add(s.name)
                    deadline[s.name] = time.monotonic() + self.grace
                    self.send(s, s.stop_signal)
                elif time.monotonic() > deadline[s.name]:
                    log(f'{s.name} did not stop in {self.grace}s; killing it')
                    self.send(s, signal.SIGKILL)
            self.reap()
            time.sleep(0.1)
        log('all services stopped')

    def run(self):
        signal.signal(signal.SIGTERM, lambda *_: self.halt(0))
        signal.signal(signal.SIGINT, lambda *_: self.halt(0))
        while not self.stopping:
            self.reap()
            self.control()
            if not self.stopping:
                self.start_ready()
            time.sleep(0.2)
        self.shutdown()
        return self.exit_code


def main(argv):
    if len(argv) == 2 and argv[0] in ('stop', 'start'):
        (RUN / 'control').mkdir(parents=True, exist_ok=True)
        (RUN / 'control' / f'{argv[0]}.{argv[1]}').touch()
        return 0
    # Adopt orphaned grandchildren so they are reaped even when we are not PID 1.
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
    (RUN / 'control').mkdir(parents=True, exist_ok=True)
    for stale in [RUN / 'ready', *(RUN / 'control').glob('*')]:
        stale.unlink(missing_ok=True)
    (RUN / 'supervisor.pid').write_text(str(os.getpid()))
    os.environ['OWUI_STATE_DIR'] = state = state_dir(os.environ)
    (RUN / 'state-dir').write_text(state)
    if state != os.environ.get('OWUI_ROOT', '/workspace'):
        log(f'the volume cannot protect database files; databases and keys are in {state} and backed up to the volume')
    return Supervisor(table()).run()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
