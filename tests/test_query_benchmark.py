"""Check independent byte queries, block boundaries and recorded measurements."""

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
    import query_bytes
finally:
    sys.path.pop(0)


class QueryBenchmarkTests(unittest.TestCase):
    def test_reference_covers_positions_all_byte_values_and_tail_blocks(self):
        rules = {
            'separators': lambda block: sum(b in (9, 10, 13, 44, 58, 59, 124) for b in block),
            'unreserved': lambda block: sum(48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122 or
                                            b in (45, 46, 95, 126) for b in block),
            'any': lambda block: int(any(b == 0 for b in block)),
            'all': lambda block: int(all(32 <= b <= 126 or b in (9, 10, 13) for b in block)),
        }
        self.assertEqual(tuple(rules), query_bytes.CASES)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'records.bin'
            stream, signature = query_bytes.generate(path, 8 * 65536 + 29)
            self.assertEqual(stream, path.read_bytes())
            self.assertEqual(signature, sha256(stream).hexdigest())
            self.assertEqual(query_bytes.generate(path, len(stream)), (stream, signature))
        self.assertEqual([stream[i] for i in (65536, 4 * 65536 - 1, 5 * 65536 + 32768,
                                               7 * 65536 + 32768)], [0, 0, 255, 0])
        for raw in (b'', bytes(range(256)), b'|' * 65536, b'\0' * 65535 + b'Z\x80', stream):
            digest = sha256(raw).hexdigest()
            for key, rule in rules.items():
                values = [rule(raw[i:i + 65536]) for i in range(0, len(raw), 65536)]
                total = sum(values)
                weighted = sum(i * v for i, v in enumerate(values, 1))
                expected = ('%d\t%d\t%d\n' % (len(values), total, weighted)).encode('ascii')
                info, output = query_bytes.oracle(raw, digest, key)
                self.assertEqual(output, expected)
                self.assertEqual(info, dict(rows=len(raw), bytes=len(raw), block_bytes=65536, blocks=len(values),
                                            total=total, weighted=weighted, mode=key, sha256=digest,
                                            output_sha256=sha256(expected).hexdigest()))
        with self.assertRaises(ValueError):
            query_bytes.oracle(stream, signature, 'unsupported')

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_native_round_trip_and_invalid_evidence(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=8 * 65536 + 29, cycles=1, output=folder / 'report.json', baseline=None,
                             clang=False, rattle=None, static=False)
            byte_stream.measure(folder, args, query_bytes.suite())
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), query_bytes.CASES)
            self.assertEqual(list(report['builds']), [*query_bytes.REQUIRED, *(query_bytes.WIDE if report['avx2'] else ())])
            self.assertEqual(report['runs'], 2 * len(report['builds']))
            for case in report['cases'].values():
                h = case['results']['Sakust']['heap']
                self.assertGreater(h['calls'], 0)
                self.assertLessEqual(h['calls'], 10)
                self.assertLess(h['requested_bytes'], 65536 + 4096)
                self.assertLess(h['peak_bytes'], 65536 + 4096)
                self.assertEqual(h['live_bytes'], 0)
            case = ('cases', 'unreserved')
            result = (*case, 'results', 'Sakust')
            edits = [('schema', 'transform/1'), ('builds', dict(reversed(list(report['builds'].items())))),
                     ('builds', 'Sakust scalar', 'flags', ['-O0']), ('order', []), ('warmups', []), ('cycles', 0), ('rows', 5),
                     ('avx2', not report['avx2']), ('cases', dict(list(report['cases'].items())[:-1])),
                     ('builds', 'Rust checked', 'flags', []), ('builds', 'C++17', 'executable_bytes', 0),
                     ('builds', 'Sakust', 'emitted_c_sha256', 'a' * 64),
                     ('builds', 'Sakust scalar', 'metered_c_sha256', 'b' * 64),
                     ('sources', 'benchmarks/query/scan.rs', 'c' * 64),
                     ('sources', 'benchmarks/byte_stream.py', 'd' * 64),
                     (*case, 'input', 'weighted', -1), (*case, 'input', 'mode', 'all'), (*case, 'input', 'block_bytes', 8192),
                     (*case, 'input', 'total', -1), (*case, 'input', 'blocks', 8),
                     ('cases', 'any', 'input', 'total', 4), ('cases', 'all', 'input', 'total', 4),
                     (*case, 'input', 'output_sha256', 'e' * 64), (*case, 'input', 'sha256', 'f' * 64),
                     (*result, 'samples', 0, 'wall_ns', -1), (*result, 'samples', 1, 'slot', 99),
                     (*result, 'samples', 0, 'output_sha256', '0' * 64), (*result, 'summary', 'median_ms', 0),
                     (*result, 'heap', 'calls', 1000), (*result, 'heap', 'live_bytes', 1),
                     (*result, 'heap', 'peak_bytes', 0), (*result, 'heap', 'requested_bytes', 2 ** 20)]
            code = query_bytes.units(folder, None)
            with patch.object(query_bytes, 'units', return_value=code):
                suite = query_bytes.suite()
                byte_stream.verify(report, folder, suite)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        byte_stream.verify(damaged, folder, suite)
