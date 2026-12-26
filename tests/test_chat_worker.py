"""Drive the stateful Sakust implementation over pipes, including recovery."""

from concurrent.futures import ThreadPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/chat_sync'
SPEC = spec_from_file_location('chat_live', APP / 'live.py')
live = module_from_spec(SPEC)
SPEC.loader.exec_module(live)
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
EVENT = struct.Struct('<IIII').pack
ROW = struct.Struct('<II').pack
NUMBER = struct.Struct('<I').pack


def frame(command, data=b''):
    return ROW(command, len(data)) + data


class ChatWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust worker ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.app = compile_source_file(APP / 'worker.sak')
        cls.exe = build_executable(cls.app, cls.root / 'worker.exe')

    def test_sakust_session_ownership_and_sparse_journal(self):
        shutil.copyfile(APP / 'sync.sak', self.root / 'sync.sak')
        source = self.root / 'direct.sak'
        source.write_text('''
            import sync;
            import std.binary;
            import std.result;
            func event(id: Int, n: Int) -> Bytes {
                return std.binary.pack_u32le(id) + std.binary.pack_u32le(n) + std.binary.pack_i64le(0);
            }
            func check() -> Result<Int, String> {
                let rows: Array<U8> = array_filled(256 * 8, 0);
                let old = bytes_from(rows);
                let live = sync.restore(old, 256)?;
                let other = sync.restore(old, 256)?;
                let alias = live;
                let first = event(9, 1);
                let n = sync.apply(alias, first, true)?;
                assert(n == 1 && sync.pending(live, 9)? == 1, "shared state");
                let saved = sync.snapshot(live);
                var batch = event(9, 2) + event(9, 3);
                for i in 10..100 { batch = batch + event(i, 1); }
                for i in 0..32 {
                    match sync.apply(live, batch + event(99, 3), true) {
                        Ok(value) { return ::Err("accepted gap"); }
                        Err(message) { assert(sync.snapshot(live) == saved, "rollback"); }
                    }
                }
                let count = sync.apply(live, batch, true)?;
                assert(sync.pending(alias, 9)? == 3 && count == 92, "order");
                assert(sync.snapshot(other) == old, "independent state");
                assert(saved == sync.apply_batch(old, first, 256, true)?, "independent checkpoint");
                let restored = sync.load(alias, old)?;
                assert(sync.snapshot(live) == old && restored == 256, "reload");
                return ::Ok(count);
            }
            func main() -> Int {
                match check() {
                    Err(message) { eprint(message); return 1; }
                    Ok(value) { print(value); return 0; }
                }
            }
        ''', 'utf-8')
        app = compile_source_file(source)
        c = self.root / 'direct.c'
        exe = self.root / 'direct.exe'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' +
                     (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + app.emit_c(), 'ascii')
        app.link(c, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout), (0, b'92\n'), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_live_open_writer_replay_and_resume(self):
        rng = random.Random(66452)
        chats = 337
        # Independently track incoming messages and the last acknowledged index.
        serial, incoming, read = ([0] * chats for _ in range(3))
        checkpoint = bytes(chats * 8)
        for _ in range(3):
            with live.Client(chats, self.exe) as client:
                self.assertEqual(client.snapshot(), bytes(chats * 8))
                client.restore(checkpoint)
                for n in [0, 1, 2, 5, 64, 4097, 65536, 3, 1]:
                    accepted = 0
                    batch = bytearray()
                    for _ in range(n):
                        chat, kind = rng.randrange(chats), rng.randrange(3)
                        if serial[chat] and rng.randrange(5) < 2:
                            seq = rng.randint(1, serial[chat])
                        else:
                            serial[chat] += 1
                            seq = serial[chat]
                            accepted += 1
                            incoming[chat] += kind == 0
                            if kind == 2:
                                read[chat] = incoming[chat]
                        batch.extend(EVENT(chat, seq, kind, 0 if kind == 2 else rng.randrange(16777217)))
                    self.assertEqual(client.apply(bytes(batch)), accepted)
                    self.assertEqual(client.apply(bytes(batch)), 0)
                    checkpoint = b''.join(ROW(s, i - r) for s, i, r in zip(serial, incoming, read))
                    self.assertEqual(client.snapshot(), checkpoint)
                    self.assertIsNone(client._process.poll())
                self.assertEqual([client.pending(i) for i in range(chats)], [i - r for i, r in zip(incoming, read)])
            self.assertEqual(client._process.returncode, 0)
            client.close()
            with self.assertRaisesRegex(RuntimeError, 'closed'):
                client.snapshot()

    def test_lazy_rollback_same_row_many_times_and_invalid_restore(self):
        before = ROW(3, 2) + ROW(5, 5)
        many = b''.join(EVENT(0, i, i % 3, 0) for i in range(4, 65540)) + EVENT(1, 6, 2, 0)
        with live.Client(2, self.exe) as client:
            client.restore(before)
            for bad, reason in [(b'x', 'incomplete'), (EVENT(0, 65541, 1, 0), 'gap'),
                                (EVENT(2, 1, 0, 4), 'invalid event'), (EVENT(1, 1, 3, 0), 'invalid event'),
                                (EVENT(1, 1, 2, 1), 'invalid event'), (EVENT(0, 1, 0, 16777217), 'invalid event')]:
                with self.subTest(reason=reason), self.assertRaisesRegex(live.Rejected, reason):
                    client.apply(many + bad)
                self.assertEqual(client.snapshot(), before)
            for bad in [b'', before + b'x', ROW(9, 9) + ROW(5, 6)]:
                with self.assertRaises(live.Rejected):
                    client.restore(bad)
                self.assertEqual(client.snapshot(), before)
            self.assertEqual(client.apply(many), 65537)
            self.assertEqual(client.pending(1), 0)
            saved = client.snapshot()
            with self.assertRaisesRegex(live.Rejected, 'gap'):
                client.apply(EVENT(1, 7, 0, 1) + EVENT(1, 9, 0, 2))
            self.assertEqual(client.snapshot(), saved)
            self.assertEqual(client.apply(EVENT(1, 7, 0, 1)), 1)
            self.assertEqual(client.pending(1), 1)

    def test_journal_growth_full_range_and_gaps(self):
        top = 2**32 - 1
        batch = b''.join(EVENT(i, 1, 0, 0) for i in range(32768))
        with live.Client(32768, self.exe) as client:
            with self.assertRaisesRegex(live.Rejected, 'gap'):
                client.apply(batch + EVENT(32767, 3, 2, 0))
            self.assertEqual(client.snapshot(), bytes(32768 * 8))
            self.assertEqual(client.apply(batch), 32768)
            self.assertEqual(client.snapshot(), ROW(1, 1) * 32768)
            jump = EVENT(32767, top, 0, 16777216)
            with self.assertRaisesRegex(live.Rejected, 'gap'):
                client.apply(jump)
            self.assertEqual(client.apply(jump, contiguous=False), 1)
            self.assertEqual(client.pending(32767), 2)
            client.restore(ROW(0, 0) * 32767 + ROW(top - 1, top - 1))
            self.assertEqual(client.apply(jump * 3), 1)
            self.assertEqual(client.pending(32767), top)
            self.assertEqual(client.snapshot(), bytes(32767 * 8) + ROW(top, top))

    def test_complete_frames_recover_truncated_input_stops(self):
        good = frame(1, EVENT(0, 1, 0, 1))
        reply = frame(0, NUMBER(1))
        for bad, error in [(b'\x01', b'truncated request header'), (ROW(1, 16) + b'x', b'truncated request body'),
                           (ROW(1, 16777217), b'request exceeds 16 MiB')]:
            p = subprocess.run([self.exe, '1'], input=good + bad, capture_output=True, timeout=10)
            self.assertEqual((p.returncode, p.stdout, p.stderr.strip()), (1, reply, error))
        for cmd in [frame(3, b'x'), frame(0, b'x'), frame(6, b'\xff\x00'), frame(4, b'x')]:
            p = subprocess.run([self.exe, '1'], input=good + cmd + frame(4), capture_output=True, timeout=10)
            expected = reply + frame(1, b'unknown command or invalid payload size') + frame(0, ROW(1, 1))
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, expected, b''))
        for arg in ['0', '32769', '-1', 'two', '4294967297']:
            p = subprocess.run([self.exe, arg], input=b'', capture_output=True, timeout=10)
            self.assertEqual((p.returncode, p.stdout), (2, b''))

    def test_shared_client_serializes_requests_and_reaps_worker(self):
        with live.Client(8, self.exe) as client:
            with ThreadPoolExecutor(max_workers=8) as pool:
                counts = list(pool.map(client.apply, [EVENT(i % 8, 1, 0, 0) for i in range(400)]))
            self.assertEqual(sum(counts), 8)
            self.assertEqual(client.snapshot(), ROW(1, 1) * 8)
            with self.assertRaises(ValueError):
                client.pending(8)
            with self.assertRaises(TypeError):
                client.apply('')
            with self.assertRaises(ValueError):
                client.apply(bytes(16777217))
            client._process.kill()
            client._process.wait(timeout=5)
            with self.assertRaises((OSError, EOFError)):
                client.snapshot()
        self.assertTrue(client._process.stdout.closed and client._process.stdin.closed)

    @unittest.skipUnless(NODE and ZIG, 'requires Zig and Node WASI')
    def test_wasi_same_protocol_and_atomicity(self):
        wasm = build_executable(self.app, self.root / 'sync.wasm', 'wasm32-wasi')
        data = frame(5, ROW(10, 10)) + frame(1, EVENT(0, 11, 2, 0) + EVENT(0, 13, 0, 2)) + frame(4) + frame(0)
        expected = frame(0) + frame(1, b'gap in chat 0 at event 2, expected 12') + frame(0, ROW(10, 10)) + frame(0)
        p = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '1'], input=data,
                           cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stderr), (0, b''))
        self.assertEqual(p.stdout, expected)

    def test_memory_is_bounded_across_requests_errors_and_restarts(self):
        source = self.root / 'meter.c'
        exe = self.root / 'meter.exe'
        source.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 3145728\n' +
                          (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + self.app.emit_c(), 'ascii')
        self.app.link(source, exe, 'native', ())
        bad = frame(1, EVENT(0, 1, 0, 8) + EVENT(1, 2, 2, 0))
        cycle = frame(5, bytes(262144)) + bad * 1024 + frame(1, EVENT(1, 1, 0, 8)) + frame(3, b'\x01\x00')
        reply = frame(0) + frame(1, b'gap in chat 1 at event 2, expected 1') * 1024 + frame(0, NUMBER(1)) * 2
        p = subprocess.run([exe, '32768'], input=cycle * 32 + frame(4), capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertEqual(p.stdout, reply * 32 + frame(0, ROW(0, 0) + ROW(1, 1) + bytes(32766 * 8)))
