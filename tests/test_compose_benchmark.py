"""Reproduce compose workloads, edge cases, process counters and report checks."""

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
    import compose


class ComposeBenchmarkTests(unittest.TestCase):
    def test_reference_preserves_unicode_empty_lines_and_partial_frames(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'text'
            for size in (1, 2, 7, 39, 1234, 131072):
                raw, sig = compose.generate(path, size)
                self.assertEqual(len(raw), size)
                raw.decode('utf-8')
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(sha256(raw).hexdigest(), sig)
                self.assertEqual(compose.generate(path, size), (raw, sig))
        raw = 'α\r\n\n🐈\rx'.encode()
        for key, want in [('numbered', '0\tα\n1\t\n2\t🐈\n3\tx\n'), ('reverse', '> x\n> 🐈\n> \n> α\n')]:
            info, out = compose.oracle(raw, sha256(raw).hexdigest(), key)
            self.assertEqual(out, want.encode())
            self.assertEqual(info['records'], 4)
            self.assertEqual(info['output_bytes'], len(out))
            with self.assertRaises(ValueError):
                compose.oracle(b'bad\x00', '', key)
        for n in (0, 1, 31, 32, 33, 255, 256):
            raw = bytes(range(n))
            info, out = compose.oracle(raw, sha256(raw).hexdigest(), 'frames')
            chunks = []
            while out:
                count = int.from_bytes(out[:2], 'little')
                self.assertTrue(1 <= count <= 32 and count + 2 <= len(out))
                chunks.append(out[2:2 + count])
                out = out[count + 2:]
            self.assertEqual(b''.join(chunks), raw)
            self.assertEqual(info['records'], len(chunks))
            self.assertTrue(all(len(c) == 32 for c in chunks[:-1]))

    def test_limit_quadratic_control_before_building(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = Namespace(rows=compose.SMALL + 1, baseline=root)
            with self.assertRaisesRegex(ValueError, 'baseline'):
                byte_stream.measure(root, args, compose.suite())
            self.assertFalse(list(root.iterdir()))

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_native_programs_and_replay(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=131085, cycles=1, output=folder / 'report.json', baseline=None,
                             clang=False, rattle=None, static=False)
            byte_stream.measure(folder, args, compose.suite())
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), compose.CASES)
            self.assertEqual(tuple(report['builds']), compose.REQUIRED)
            self.assertEqual(report['runs'], 2 * len(compose.REQUIRED))
            for case in report['cases'].values():
                results = case['results']
                self.assertLess(results['Sakust']['heap']['calls'], results['Sakust incremental']['heap']['calls'])
                self.assertNotIn('heap', results['Rust release'])
            case = ('cases', 'numbered')
            result = (*case, 'results', 'Sakust')
            edits = [('schema', 'views/1'), ('order', []), ('runs', 1), ('rows', compose.MAX + 1),
                     ('builds', 'Sakust incremental', 'emitted_c_sha256', '1' * 64),
                     ('sources', 'benchmarks/compose/scan.cpp', '0' * 64),
                     (*case, 'input', 'records', 0), (*case, 'input', 'output_bytes', 1),
                     (*result, 'samples', 0, 'output_sha256', '0' * 64), (*result, 'samples', 0, 'slot', 42),
                     (*result, 'heap', 'peak_bytes', 1), (*result, 'heap', 'requested_bytes', 2**30),
                     (*result, 'heap', 'calls', 250), (*result, 'summary', 'median_ms', -1)]
            with patch.object(compose, 'units', return_value=compose.units(folder, None)):
                suite = compose.suite()
                byte_stream.verify(report, folder, suite)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        byte_stream.verify(damaged, folder, suite)
