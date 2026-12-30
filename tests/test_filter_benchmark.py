"""Check full-output byte filters, shuffle coverage and the saved measurement format."""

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


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
try:
    import byte_stream
    import filter_bytes
finally:
    sys.path.pop(0)


class FilterBenchmarkTests(unittest.TestCase):
    def test_reference_covers_the_byte_domain_and_partial_blocks(self):
        functions = {'printable': lambda n: n if 32 <= n <= 126 else None,
                     'nonzero': lambda n: n or None,
                     'digits': lambda n: n - 48 if 48 <= n <= 57 else None,
                     'letters': lambda n: (n | 32) if 97 <= (n | 32) <= 122 else None}
        for key, fn in functions.items():
            masks = filter_bytes.masks(key)
            self.assertEqual(len(masks), 256 * 32)
            for group in range(4):
                seen = {sum((fn(value) is not None) << i for i, value in enumerate(masks[start:start + 8]))
                        for start in range(group * 8, len(masks), 32)}
                self.assertEqual(seen, set(range(256)))
        self.assertEqual(tuple(functions), filter_bytes.CASES)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'signal.bin'
            stream, signature = filter_bytes.generate(path, 65536 + 29)
            self.assertEqual(stream, path.read_bytes())
            self.assertEqual(signature, sha256(stream).hexdigest())
            self.assertEqual(filter_bytes.generate(path, len(stream)), (stream, signature))
        for raw in (b'', bytes(range(256)), stream):
            signature = sha256(raw).hexdigest()
            for key, fn in functions.items():
                info, output = filter_bytes.oracle(raw, signature, key)
                self.assertEqual(output, bytes(y for b in raw if (y := fn(b)) is not None))
                self.assertEqual(info, dict(rows=len(raw), bytes=len(raw), block_bytes=65536, mode=key,
                                            sha256=signature, output_bytes=len(output),
                                            output_sha256=sha256(output).hexdigest()))
        with self.assertRaises(ValueError):
            filter_bytes.oracle(stream, signature, 'unsupported')

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_native_round_trip_and_invalid_evidence(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=5 * 65536 + 29, cycles=1, output=folder / 'report.json', baseline=None,
                             clang=False, rattle=None, static=False)
            byte_stream.measure(folder, args, filter_bytes.suite())
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), filter_bytes.CASES)
            self.assertEqual(list(report['builds']), [*filter_bytes.REQUIRED, *(filter_bytes.WIDE if report['avx2'] else ())])
            self.assertEqual(report['runs'], 2 * len(report['builds']))
            for case in report['cases'].values():
                h = case['results']['Sakust']['heap']
                self.assertLessEqual(h['calls'], 12)
                self.assertLess(h['peak_bytes'], 65536 + 4096)
                self.assertEqual(h['live_bytes'], 0)
            case = ('cases', 'digits')
            result = (*case, 'results', 'Sakust')
            edits = [('schema', 'transform/1'), ('builds', dict(reversed(list(report['builds'].items())))),
                     ('builds', 'Sakust scalar', 'flags', ['-O0']), ('order', []), ('warmups', []), ('cycles', 0), ('rows', 5),
                     ('avx2', not report['avx2']), ('cases', dict(list(report['cases'].items())[:-1])),
                     ('builds', 'Rust checked', 'flags', []), ('builds', 'C++17', 'executable_bytes', 0),
                     ('builds', 'Sakust', 'emitted_c_sha256', 'a' * 64),
                     ('builds', 'Sakust scalar', 'metered_c_sha256', 'b' * 64),
                     ('sources', 'benchmarks/filter/scan.rs', 'c' * 64),
                     ('sources', 'benchmarks/byte_stream.py', 'd' * 64),
                     (*case, 'input', 'output_bytes', -1), (*case, 'input', 'mode', 'letters'), (*case, 'input', 'block_bytes', 8192),
                     (*case, 'input', 'output_sha256', 'e' * 64), (*case, 'input', 'sha256', 'f' * 64),
                     (*result, 'samples', 0, 'wall_ns', -1), (*result, 'samples', 1, 'slot', 99),
                     (*result, 'samples', 0, 'output_sha256', '0' * 64), (*result, 'summary', 'median_ms', 0),
                     (*result, 'heap', 'calls', 1000), (*result, 'heap', 'live_bytes', 1),
                     (*result, 'heap', 'peak_bytes', 0), (*result, 'heap', 'requested_bytes', 2 ** 20)]
            code = filter_bytes.units(folder, None)
            with patch.object(filter_bytes, 'units', return_value=code):
                suite = filter_bytes.suite()
                byte_stream.verify(report, folder, suite)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        byte_stream.verify(damaged, folder, suite)
