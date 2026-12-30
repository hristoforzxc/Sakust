"""Run the checked pipeline and its native controls, then mutate real observations."""

from argparse import Namespace
from contextlib import redirect_stdout
from copy import deepcopy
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
    import telemetry
finally:
    sys.path.pop(0)


class TelemetryBenchmarkTests(unittest.TestCase):
    def test_generator_and_oracle_use_inclusive_unsigned_limits(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.bin'
            counts, signature = telemetry.generate(path, 131073)
            data = path.read_bytes()
            self.assertEqual(signature, telemetry.digest(path))
            self.assertEqual(len(counts), 256)
            for key, (first, last) in telemetry.CASES.items():
                info, output = telemetry.oracle(counts, signature, key)
                total = sum(n for n in data if first <= n <= last)
                self.assertEqual(info['total'], total)
                self.assertEqual(output, f'{len(data)}\t{total}\n'.encode('ascii'))

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_real_samples_use_one_block_and_bad_metadata_is_rejected(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=4 * 65536 + 29, cycles=1, output=folder / 'out.json', baseline=None,
                             clang=False, rattle=None, static=False)
            telemetry.measure(folder, args)
            report = json.loads(args.output.read_bytes())
            code = telemetry.units(folder, None)
            case = ('cases', 'middle')
            result = (*case, 'results', 'Sakust')
            self.assertEqual(set(report['builds']) & set(telemetry.WIDE),
                             set(telemetry.WIDE) if report['avx2'] else set())
            changes = [('order', []), ('runs', 3), ('machine', 'aarch64'), ('cycles', 0),
                       ('avx2', not report['avx2']), ('avx2', 1),
                       ('builds', 'Sakust SSE2', 'emitted_c_sha256', report['builds']['Sakust']['emitted_c_sha256']),
                       ('sources', 'benchmarks/telemetry/simd.rs', 'd' * 64),
                       ('builds', 'Sakust', 'metered_c_sha256', 'e' * 64),
                       ('builds', 'Sakust scalar', 'emitted_c_sha256', report['builds']['Sakust']['emitted_c_sha256']),
                       ('builds', 'Rust SSE2', 'version', 'other'), ('builds', 'C++17 SSE2', 'flags', []),
                       (*case, 'input', 'low', 63), (*case, 'input', 'total', 0),
                       (*result, 'samples', 0, 'wall_ns', 0), (*result, 'samples', 0, 'slot', 77),
                       (*result, 'samples', 1, 'output_sha256', '0' * 64), (*result, 'summary', 'p95_ms', -1),
                       (*result, 'heap', 'calls', 9000), (*result, 'heap', 'live_bytes', 1),
                       (*result, 'heap', 'peak_bytes', 1), (*result, 'heap', 'requested_bytes', 2 ** 20)]
            with patch.object(telemetry, 'units', return_value=code):
                telemetry.verify(report, folder)
                for *keys, value in changes:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        telemetry.verify(damaged, folder)
