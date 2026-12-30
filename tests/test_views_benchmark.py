"""Retained file slices have exact output and separate process and allocator metrics."""

from argparse import Namespace
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'benchmarks'), *sys.path]):
    import byte_stream
    import views


class ViewBenchmarkTests(unittest.TestCase):
    def test_static_controls_must_be_complete_in_order_and_really_static(self):
        base = [*views.REQUIRED, 'Sakust clang', 'Rattle']
        complete = [*base, *byte_stream.STATIC, 'Sakust buffer musl']
        self.assertEqual(byte_stream.static_builds(('Sakust',)), byte_stream.STATIC)
        self.assertEqual(byte_stream.options('Sakust buffer musl', 'linux'),
                         byte_stream.options('Sakust musl', 'linux'))
        byte_stream.check_set(complete, views.REQUIRED, None, 'linux')
        byte_stream.check_set(base, views.REQUIRED, None, 'linux')
        for system, names in [('win32', complete), ('linux', complete[:-1]), ('linux', complete[1:]),
                              ('linux', [*base, *reversed(byte_stream.STATIC), 'Sakust buffer musl'])]:
            with self.subTest(system=system, names=names), self.assertRaises(ValueError):
                byte_stream.check_set(names, views.REQUIRED, None, system)
        with patch.object(byte_stream.subprocess, 'check_output', return_value=b'  LOAD   0x000'):
            byte_stream.check_static(Path('server'))
        for output in (b'', b'LOAD  INTERP', b'LOAD  (NEEDED)  libc'):
            with patch.object(byte_stream.subprocess, 'check_output', return_value=output), self.assertRaises(ValueError):
                byte_stream.check_static(Path('dynamic'))

    def test_buffer_budget_allows_only_the_short_snapshot(self):
        info = dict(blocks=1, saved_bytes=24576, bytes=24577)
        heap = dict(calls=11, peak_bytes=65536 + 61440 + 24576 + 500)
        for name in ('Sakust buffer', 'Sakust buffer musl'):
            views.check_heap(name, 'dense', info, heap)
            with self.assertRaises(ValueError):
                views.check_heap(name, 'dense', info, dict(heap, peak_bytes=heap['peak_bytes'] + 65536))
            with self.assertRaises(ValueError):
                views.check_heap(name, 'dense', dict(info, saved_bytes=61440, bytes=65536), heap)

    def test_reference_reverses_records_without_reversing_bytes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.bin'
            raw, signature = views.generate(path, 3 * 65536 + 1)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(sha256(raw).hexdigest(), signature)
            self.assertEqual(views.generate(path, len(raw)), (raw, signature))
        self.assertEqual(views.WIDTHS, dict(none=0, sparse=24, page=4096, dense=61440))
        self.assertEqual(views.suite().max_bytes, 67108864)
        first = bytes(range(256)) * 256
        second = bytes(reversed(range(256))) * 256
        for tail in (b'', b'h', b'x' * 256, b'\xff' + b'q' * 255 + b'a', b'x' * 8193):
            raw = first + second + tail
            total = 510 + (tail[0] + tail[-1] if tail else 0)
            start = tail[0] + 1 if len(tail) > 256 else 0
            for key, count in views.WIDTHS.items():
                parts = tail[start:start + count] + second[256:256 + count] + first[1:1 + count]
                expected = f'{len(raw)} {total}\n'.encode() + parts
                sig = sha256(raw).hexdigest()
                info, output = views.oracle(raw, sig, key)
                self.assertEqual(output, expected)
                self.assertEqual(info, dict(rows=len(raw), bytes=len(raw), block_bytes=65536, blocks=2 + bool(tail),
                                            mode=key, saved_bytes=len(parts), sha256=sig,
                                            output_sha256=sha256(output).hexdigest()))
        self.assertEqual(views.oracle(b'', sha256(b'').hexdigest(), 'sparse')[1], b'0 0\n')

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_native_variants_and_tampered_reports(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=16 * 65536 + 29, cycles=1, output=folder / 'report.json', baseline=None,
                             clang=False, rattle=None, static=False)
            byte_stream.measure(folder, args, views.suite())
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), tuple(views.WIDTHS))
            self.assertEqual(tuple(report['builds']), views.REQUIRED)
            self.assertEqual(report['runs'], 2 * len(views.REQUIRED))
            sparse = report['cases']['sparse']['results']
            self.assertLess(sparse['Sakust']['heap']['calls'], sparse['Sakust copy']['heap']['calls'])
            self.assertLess(sparse['Sakust']['heap']['peak_bytes'] * 4, sparse['Sakust keep']['heap']['peak_bytes'])
            self.assertNotIn('heap', sparse['Rust release'])
            self.assertLessEqual(sparse['Sakust buffer']['heap']['calls'], 24)
            self.assertLess(sparse['Sakust buffer']['heap']['peak_bytes'], 80 * 1024)
            self.assertIn('examples/buffered_views.sak', report['sources'])
            case = ('cases', 'page')
            result = (*case, 'results', 'Sakust')
            edits = [('schema', 'transform/1'), ('order', []), ('warmups', []), ('runs', 0),
                     ('rows', views.MAX + 1), ('builds', 'Sakust copy', 'emitted_c_sha256', '0' * 64),
                     ('builds', 'Sakust keep', 'flags', []), ('sources', 'benchmarks/views/scan.cpp', '1' * 64),
                     (*case, 'input', 'saved_bytes', args.rows), (*case, 'input', 'blocks', 16),
                     (*case, 'input', 'mode', 'dense'), (*case, 'input', 'output_sha256', '2' * 64),
                     (*result, 'samples', 0, 'output_sha256', '3' * 64), (*result, 'samples', 0, 'slot', 99),
                     (*result, 'samples', 1, 'cpu_ns', -1), (*result, 'summary', 'rows_per_second', 0),
                     (*result, 'heap', 'live_bytes', 1), (*result, 'heap', 'calls', 1000),
                     ('builds', 'Sakust buffer', 'emitted_c_sha256', '0' * 64),
                     ('cases', 'sparse', 'results', 'Sakust buffer', 'heap', 'calls', 25),
                     ('cases', 'none', 'results', 'Sakust', 'heap', 'calls', 25),
                     ('cases', 'sparse', 'results', 'Sakust keep', 'heap', 'peak_bytes', 131072),
                     ('cases', 'dense', 'results', 'Sakust', 'heap', 'peak_bytes', 65536),
                     ('cases', 'page', 'results', 'Rust checked', 'heap', sparse['Sakust']['heap'])]
            with patch.object(views, 'units', return_value=views.units(folder, None)):
                suite = views.suite()
                byte_stream.verify(report, folder, suite)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        byte_stream.verify(damaged, folder, suite)
