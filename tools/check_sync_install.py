"""Test an installed compiler with a separate native Python/SQLite client."""

import json
from pathlib import Path
import shutil
import struct
import subprocess


EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/chat_sync'
PUBLIC = ('apply_batch', 'unread', 'start', 'restore', 'load', 'apply', 'pending', 'snapshot')
EXPORTS = ('--handle', 'Session', *(arg for name in PUBLIC for arg in ('--export', name)))
DIRECT = [b'accepted 2', b'replayed 0', b'independent 0 0', b'gap in chat 1 at event 2, expected 2',
          b'after rollback 1 1', b'updated copy 0 0', b'restored 0 2']


def check_direct(cmd, cwd, env):
    proc = subprocess.run(cmd, capture_output=True, cwd=cwd, env=env, timeout=30, check=True)
    if proc.stderr or proc.stdout.splitlines() != DIRECT:
        raise ValueError(('direct chat session', proc.stdout, proc.stderr))
    print('PASS direct chat updates, independent sessions, rollback and restore in', cmd[-1])


def check_sync(run, cwd, python, env, *, with_js=False):
    for name in ('sync.sak', 'store.py', 'worker.sak', 'live.py', 'direct.py'):
        shutil.copyfile(EXAMPLE / name, cwd / name)
    run('lib', 'sync.sak', *EXPORTS, '--python')
    rows = [(0, 1, 0, 50), (1, 1, 0, 22), (0, 1, 0, 50), (1, 2, 2, 0)]
    (cwd / 'events.bin').write_bytes(b''.join(struct.pack('<IIII', *row) for row in rows))
    for _ in range(2):
        proc = subprocess.run([python, '-I', 'store.py', 'sync.sqlite', 'events.bin', '2'],
                              capture_output=True, cwd=cwd, env=env, timeout=30, check=True)
        if proc.stderr or json.loads(proc.stdout) != dict(chats=2, unread=1, first=1):
            raise ValueError(('native chat sync', proc.stdout, proc.stderr))
    print('PASS native chat library, SQLite and replay from an installed compiler')
    check_direct([python, '-I', 'direct.py'], cwd, env)
    run('build', 'worker.sak')
    proc = subprocess.run([python, '-I', 'live.py'], capture_output=True, cwd=cwd, env=env, timeout=30, check=True)
    if proc.stderr or proc.stdout.splitlines() != [b'accepted 2', b'gap in chat 1 at event 2, expected 2',
                                                  b'after rollback 1 1', b'after restart 0 1']:
        raise ValueError(('stateful chat sync', proc.stdout, proc.stderr))
    print('PASS live chat process, rollback and restore from an installed compiler')
    if with_js:
        for name in ('demo.mjs', 'records.mjs', 'direct.mjs'):
            shutil.copyfile(EXAMPLE / name, cwd / name)
        run('lib', 'sync.sak', *EXPORTS, '--js')
        proc = subprocess.run(['node', 'demo.mjs'], capture_output=True, cwd=cwd, env=env,
                              timeout=30, check=True)
        if proc.stderr or json.loads(proc.stdout) != [3, 0]:
            raise ValueError(('WebAssembly chat sync', proc.stdout, proc.stderr))
        print('PASS WebAssembly chat library, replay and gap recovery in Node')
        check_direct(['node', 'direct.mjs'], cwd, env)
