"""Verify exact nearest ranks against a full Python sort, including batch boundaries."""

import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/latency_report.sak'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
HEADER = b'status,ms\n'


def expected(rows):
    xs = sorted(ms for status, ms in rows if 200 <= status < 300)
    def rank(p):
        return str(xs[(len(xs) * p + 99) // 100 - 1]) if xs else 'null'
    return (f'{{"requests":{len(rows)},"ok":{len(xs)},"p50_ms":{rank(50)},"p95_ms":{rank(95)}}}\n').encode()


class LatencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust latency ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.program = compile_source_file(APP)
        cls.exe = build_executable(cls.program, cls.root / 'latency.exe')

    def invoke(self, data, *args, code=0, error=b''):
        p = subprocess.run([self.exe, *args], input=data, capture_output=True, timeout=30, cwd=self.root)
        self.assertEqual((p.returncode, p.stderr), (code, error))
        if code:
            self.assertEqual(p.stdout, b'')
        return p.stdout

    def test_exact_ranks_on_boundaries_and_last_partial_batch(self):
        rng = random.Random(570)
        for n in (0, 1, 2, 19, 20, 21, 255, 256, 257, 512, 513, 8193):
            rows = [(rng.choice([100, 199, 200, 201, 299, 300, 404, 599]), rng.randrange(60001)) for _ in range(n)]
            data = HEADER + b''.join(b'%d,%d\n' % row for row in rows)
            with self.subTest(n=n):
                self.assertEqual(self.invoke(data), expected(rows))
        for n in (19, 20, 21):
            data = HEADER + b'200,0\n' * (n - 1) + b'299,60000'
            self.assertEqual(self.invoke(data), expected([(200, 0)] * (n - 1) + [(299, 60000)]))

    def test_file_bom_quotes_zero_and_no_successes(self):
        path = self.root / 'журнал 1.csv'
        data = b'\xef\xbb\xbfstatus,ms\r\n"204","0"\r299,60000\n500,40'
        path.write_bytes(data)
        self.assertEqual(self.invoke(b'', path), b'{"requests":3,"ok":2,"p50_ms":0,"p95_ms":60000}\n')
        self.assertEqual(self.invoke(HEADER + b'599,1', '-'), b'{"requests":1,"ok":0,"p50_ms":null,"p95_ms":null}\n')
        self.assertEqual(path.read_bytes(), data)

    def test_invalid_last_record_even_if_filtered_has_no_partial_report(self):
        self.invoke(b'', 'x', 'y', code=2, error=b'usage: latency_report [INPUT|-]\n')
        self.invoke(b'ms,status', code=1, error=b'expected CSV header: status,ms\n')
        for last, reason in [(b'99,1', 'expected status 100..599'), (b'600,1', 'expected status 100..599'),
                             (b'200', 'expected two fields'), (b'500,60001', 'expected ms 0..60000'),
                             (b'404,-1', 'expected ms 0..60000'), (b'200,1.1', 'expected ms 0..60000'),
                             (b'200,9223372036854775808', 'expected ms 0..60000'),
                             (b'200,\xff', 'CSV record is not valid UTF-8'),
                             (b'200,' + b'0' * 253, 'CSV record exceeds byte limit')]:
            with self.subTest(reason=reason):
                self.invoke(HEADER + b'200,50\n' * 4096 + last, code=1, error=f'record 4098: {reason}\n'.encode())
        self.assertEqual(self.invoke(HEADER + b'200,' + b'0' * 252), expected([(200, 0)]))

    def test_histogram_and_batches_fit_under_two_mib(self):
        c, app = self.root / 'meter.c', self.root / 'meter.exe'
        prefix = '#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii')
        c.write_text(prefix + '\n' + self.program.emit_c(), 'ascii')
        self.program.link(c, app, 'native', ())
        data = HEADER + b'200,1\n200,35\n500,1\n' * 120000
        for suffix, code, want in [(b'', 0, b'{"requests":360000,"ok":240000,"p50_ms":1,"p95_ms":35}\n'),
                                   (b'bad', 1, b'')]:
            r = subprocess.run([app], input=data + suffix, capture_output=True, timeout=45)
            self.assertEqual((r.returncode, r.stdout), (code, want), r.stderr)
            self.assertRegex(r.stderr, rb'heap peak=\d+ live=0\s*$')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_crosses_batch_boundary(self):
        wasm = build_executable(self.program, self.root / 'stats.wasm', 'wasm32-wasi')
        r = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], cwd=self.root,
                           input=HEADER + b'200,30\n503,0\n' * 128 + b'200,45', capture_output=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, expected([(200, 30), (503, 0)] * 128 + [(200, 45)]), b''))
