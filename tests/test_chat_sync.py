"""Use a real SQLite host and a WASM host to process the same delivery log."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest

from sakust.library import SUFFIX, build_library
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/chat_sync'
EXPORTS = ('apply_batch', 'unread')
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
EVENT = struct.Struct('<IIII')
STATE = struct.Struct('<II')


def fixture(chats, size):
    # Compute counts from last read positions in the sequence of incoming messages.
    rng = random.Random(1752026)
    last, messages, seen = ([0] * chats for _ in range(3))
    log = bytearray()
    for _ in range(size):
        chat = rng.randrange(chats)
        incoming = not last[chat] or rng.randrange(5) >= 2
        number = last[chat] + 1 if incoming else rng.randint(1, last[chat])
        kind = rng.randrange(3)
        payload = rng.randrange(16777217) if kind != 2 else 0
        log.extend(EVENT.pack(chat, number, kind, payload))
        if incoming:
            last[chat] = number
            messages[chat] += kind == 0
            if kind == 2:
                seen[chat] = messages[chat]
    counts = [n - previous for n, previous in zip(messages, seen)]
    return bytes(log), b''.join(STATE.pack(*row) for row in zip(last, counts)), counts


class ChatSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust sync ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for filename in ('store.py', 'demo.mjs', 'records.mjs'):
            shutil.copyfile(APP / filename, cls.root / filename)
        name = 'sync' if os.name == 'nt' else 'libsync'
        cls.build = cls.root / 'build'
        build_library(APP / 'sync.sak', EXPORTS, cls.build / (name + SUFFIX), python=True)
        cls.log, cls.expected, cls.counts = fixture(337, 135121)

    def invoke(self, db, data, chats, *options, error=None):
        path = self.root / 'доставка.bin'
        path.write_bytes(data)
        result = subprocess.run([sys.executable, '-B', 'store.py', db, path, str(chats), *options],
                                cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(path.read_bytes(), data)
        if error is not None:
            self.assertEqual((result.returncode, result.stdout), (1, b''), result.stderr)
            self.assertIn(error.encode(), result.stderr)
        else:
            self.assertEqual((result.returncode, result.stderr), (0, b''))
            return json.loads(result.stdout)

    def saved(self, db):
        with closing(sqlite3.connect(db)) as connection:
            [(data,)] = connection.execute('SELECT snapshot FROM chat_sync')
            return data

    def test_retry_after_process_restart_and_late_error_are_atomic(self):
        db = self.root / 'archive.sqlite'
        chats = len(self.counts)
        for data in (self.log, self.log, b''):
            self.assertEqual(self.invoke(db, data, chats),
                             dict(chats=chats, unread=sum(self.counts), first=self.counts[0]))
            self.assertEqual(self.saved(db), self.expected)
        next_seq = STATE.unpack_from(self.expected)[0] + 1
        one = EVENT.pack(0, next_seq, 0, 0)
        for broken, reason in [(b'x', 'incomplete'), (EVENT.pack(0, next_seq + 2, 1, 3), 'gap'),
                               (EVENT.pack(0, 1, 2, 1), 'invalid event'), (EVENT.pack(chats, 1, 0, 4), 'invalid event'),
                               (EVENT.pack(1, 0, 0, 0), 'invalid event'), (EVENT.pack(0, 1, 1, 16777217), 'invalid event'),
                               (EVENT.pack(0, 1, 3, 0), 'invalid event')]:
            with self.subTest(reason=reason):
                self.invoke(db, one * 65536 + broken, chats, error=reason)
                self.assertEqual(self.saved(db), self.expected)
        self.invoke(db, b'', chats + 1, error='snapshot size')
        self.assertEqual(self.saved(db), self.expected)
        self.assertEqual(self.invoke(db, one, chats)['first'], self.counts[0] + 1)

    def test_independent_processes_merge_updates_and_preserve_input(self):
        db = self.root / 'concurrent.sqlite'
        self.invoke(db, b'', 3)
        commands = []
        for chat in range(3):
            path = self.root / f'input-{chat}.bin'
            path.write_bytes(b''.join(EVENT.pack(chat, n, 0, 41) for n in range(1, 70002)))
            commands.append([sys.executable, '-B', 'store.py', db, path, '3'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda cmd: subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=30),
                                    commands))
        for proc in results:
            self.assertEqual((proc.returncode, proc.stderr), (0, b''), proc.stderr)
        self.assertEqual(sorted(json.loads(proc.stdout)['unread'] for proc in results), [70001, 140002, 210003])
        self.assertEqual(self.saved(db), STATE.pack(70001, 70001) * 3)
        before = db.read_bytes()
        proc = subprocess.run([sys.executable, '-B', 'store.py', db, db, '3'], cwd=self.root, capture_output=True,
                              timeout=30)
        self.assertEqual(proc.returncode, 1)
        self.assertIn(b'separate files', proc.stderr)
        self.assertEqual(db.read_bytes(), before)

    def test_sparse_global_numbers_and_full_unsigned_range(self):
        db = self.root / 'global.sqlite'
        high = 2**32 - 1
        self.invoke(db, EVENT.pack(32767, high, 0, 17), 32768, '--allow-gaps')
        self.assertEqual(self.saved(db), bytes(32767 * 8) + STATE.pack(high, 1))
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute('UPDATE chat_sync SET snapshot=?', (STATE.pack(high - 1, high - 1),))
        last = EVENT.pack(0, high, 0, 16777216)
        stale = EVENT.pack(0, high - 1, 2, 0)
        self.assertEqual(self.invoke(db, last + last + stale, 1)['first'], high)
        self.assertEqual(self.saved(db), STATE.pack(high, high))
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute('UPDATE chat_sync SET snapshot=?', (STATE.pack(7, 8),))
        self.invoke(db, b'', 1, error='invalid unread count')
        self.assertEqual(self.saved(db), STATE.pack(7, 8))

    @unittest.skipUnless(NODE and ZIG, 'requires Node and Zig')
    def test_javascript_same_bytes_across_different_batch_boundaries(self):
        build_library(APP / 'sync.sak', EXPORTS, self.build / 'sync.wasm', js=True)
        self.assertEqual(subprocess.check_output([NODE, 'demo.mjs'], cwd=self.root, timeout=20).strip(), b'[3,0]')
        (self.root / 'messages.bin').write_bytes(self.log)
        proc = subprocess.run([NODE, '--input-type=module', '-e', r'''
            import {readFileSync} from 'node:fs';
            import assert from 'node:assert/strict';
            import {loadSakust, SakustError} from './build/sync.mjs';
            const api = await loadSakust();
            const data = readFileSync('messages.bin');
            let state = new Uint8Array(337 * 8);
            const initial = state;
            const step = 4097 * 16;
            for (let p = 0; p < data.length; p += step) {
              state = api.apply_batch(state, data.subarray(p, p + step), 337, true);
            }
            assert.deepEqual(initial, new Uint8Array(initial.length));
            assert.deepEqual(api.apply_batch(state, data, 337, true), state);
            for (const call of [() => api.unread(state, 337), () => api.unread(new Uint8Array(7), 0),
                 () => api.apply_batch(state, data.subarray(1), 337, true),
                 () => api.apply_batch(new Uint8Array(), new Uint8Array(), 0, false)]) {
              assert.throws(call, e => e instanceof SakustError && e.status === 3);
            }
            assert.equal(api.unread(new Uint8Array(8).fill(255), 0), 4294967295);
            assert.equal(api.unread(state, 0), new DataView(state.buffer, state.byteOffset).getUint32(4, true));
            process.stdout.write(state);
        '''], cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual((proc.returncode, proc.stderr), (0, b''))
        self.assertEqual(proc.stdout, self.expected)

    def test_native_export_excludes_input_from_heap_and_cleans_up_errors(self):
        unit, _ = build_library(APP / 'sync.sak', EXPORTS, self.build / 'sync.c', emit_c=True)
        source = self.root / 'measured.c'
        source.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 4096\n' +
                          (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + unit.read_text('ascii') + r'''
int main(void) {
    static uint8_t data[16 * 65536];
    uint8_t snapshot[8] = {0};
    for (size_t i = 0; i < 65536; ++i) {
        uint32_t n = (uint32_t)i + 1;
        for (size_t k = 0; k < 4; ++k) data[16*i + 4 + k] = (uint8_t)(n >> (8*k));
    }
    sakust_buffer out = {0};
    for (int retry = 0; retry < 8; ++retry) {
        data[sizeof(data) - 8] = 3;
        if (sakust_sync_apply_batch(snapshot, 8, data, sizeof(data), 1, 1, &out) != SAKUST_ERR) return 1;
        if (meter_live || out.data || out.length) return 2;
        data[sizeof(data) - 8] = 0;
        if (sakust_sync_apply_batch(snapshot, 8, data, sizeof(data), 1, 1, &out)) return 3;
        if (out.length != 8 || out.data[2] != 1 || out.data[6] != 1 || snapshot[6]) return 4;
        sakust_sync_buffer_free(&out);
        if (meter_live) return 5;
    }
    return 0;
}
''', encoding='ascii')
        app = self.root / 'meter.exe'
        compile_c_file(source, app)
        run = subprocess.run([app], capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout), (0, b''), run.stderr)
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')
