"""Check event folding and the independent benchmark oracle."""

from copy import deepcopy
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
try:
    import chat_events as events
finally:
    sys.path.pop(0)


class EventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust events ')
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.exe = build_executable(compile_source_file(events.SAK), cls.folder / 'events.exe')
        cls.path = cls.folder / 'события 📦.bin'

    def test_edge_inputs_and_usage(self):
        events.check_inputs({'Sakust': self.exe}, self.folder)
        for size in ('0', '-1', '32769', 'x'):
            result = subprocess.run([self.exe, self.path, size], capture_output=True, timeout=15)
            self.assertEqual((result.returncode, result.stdout), (2, b''))
            self.assertIn(b'1..32768', result.stderr)

    def test_replayed_incoming_event_at_maximum_counter(self):
        # Seed the reachable state after 2**32 - 1 incoming messages without
        # writing a 64 GiB fixture. A stale event must never increment a U32.
        source = events.SAK.read_text(encoding='utf-8')
        seed = 'array_filled(size, Chat { last: 0, unread: 0 })'
        self.assertEqual(source.count(seed), 1)
        path = self.folder / 'full.sak'
        path.write_text(source.replace(seed, 'array_filled(size, Chat { last: 4294967295, unread: 4294967295 })'),
                        encoding='utf-8')
        exe = build_executable(compile_source_file(path), self.folder / 'full.exe')
        # The first block switches to replay mode for the next incoming event.
        self.path.write_bytes(events.RECORD.pack(0, 4294967295, 0, 100) * 4097 + events.RECORD.pack(0, 1, 2, 0))
        result = subprocess.run([exe, self.path, '1'], capture_output=True, timeout=15)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        self.assertEqual(result.stdout, b'0\t4098\t1\t4294967295\t0\t4294967295\n')

    def test_randomized_reference_and_block_boundaries(self):
        rng = random.Random(2327)
        for size, count in [(1, 27), (16, 4095), (2, 4096), (337, 4097), (32768, 110001)]:
            rows = {}
            total = 0
            with self.path.open('wb') as output:
                for i in range(count):
                    chat = rng.randrange(size)
                    row = rows.setdefault(chat, [0, 0, 0])
                    seq = max(1, row[0] + rng.randrange(-2, 6))
                    kind = rng.randrange(3)
                    length = rng.randrange(16777217) if kind != 2 else 0
                    output.write(struct.pack('<4I', chat, seq, kind, length))
                    if seq > row[0]:
                        total += 1
                        row[0] = seq
                        row[1] = (row[1] + (kind == 0)) if kind != 2 else 0
                        row[2] += length
            expected = [total, count - total, len(rows), sum(r[1] for r in rows.values()),
                        sum(r[2] for r in rows.values()), sum((k + 1) * r[0] for k, r in rows.items())]
            p = subprocess.run([self.exe, self.path, str(size)], capture_output=True, timeout=30)
            self.assertEqual((p.returncode, p.stderr), (0, b''))
            self.assertEqual(p.stdout, ('\t'.join(map(str, expected)) + '\n').encode())

    def test_generated_cases_and_report_integrity(self):
        names = events.REQUIRED
        count = 8129
        rounds = len(names) * 2
        order = events.schedule(names, rounds)
        cases = {}
        for key in events.CASES:
            info, expected = events.generate(self.path, key, count)
            events.sample([self.exe, self.path, str(info['chats'])], expected)
            self.assertEqual(info['totals'][1] > 0, key == 'reconnect')
            results = {}
            for name in names:
                samples = [dict(round=i, slot=seq.index(name), wall_ns=1000 + i, cpu_ns=800,
                                peak_rss_bytes=4096, peak_commit_bytes=2048, output_sha256=info['output_sha256'])
                           for i, seq in enumerate(order)]
                results[name] = dict(samples=samples, summary=events.summary(samples, count))
            cases[key] = dict(input=info, results=results)
        builds = {name: dict(version='test', executable_bytes=1234, executable_sha256='a' * 64,
                             flags=events.flags(name, 'win32')) for name in names}
        builds['Sakust']['emitted_c_sha256'] = 'b' * 64
        report = dict(schema='events/1', rows=count, runs=rounds, cycles=1, order=order,
                      warmups=events.schedule(names, 2), sources=events.sources(), builds=builds, cases=cases,
                      system='win32', platform='Windows', cpu='test', python='test', logical_cpus=4)
        with patch.object(events, 'emitted', return_value='b' * 64):
            events.verify(json.loads(json.dumps(report)), self.folder)
            for *keys, bad in [
                ('rows', 0), ('sources', {}), ('order', []), ('builds', 'Rust release', 'flags', []),
                ('cases', 'notifications', 'input', 'totals', [1]),
                ('cases', 'reconnect', 'results', 'Rust checked', 'summary', 'median_ms', 0),
                ('cases', 'many chats', 'results', 'C++17', 'samples', 0, 'peak_rss_bytes', -1),
                ('cases', 'many chats', 'results', 'Sakust', 'samples', 0, 'output_sha256', 'a' * 64),
            ]:
                altered = deepcopy(report)
                node = altered
                for k in keys[:-1]:
                    node = node[k]
                node[keys[-1]] = bad
                with self.subTest(keys=keys), self.assertRaises(ValueError):
                    events.verify(altered, self.folder)
