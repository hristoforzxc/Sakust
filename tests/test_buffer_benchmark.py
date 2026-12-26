"""Exercise real emitters, OS counters and verification on a small buffer workload."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
try:
    import buffers
finally:
    sys.path.pop(0)


@unittest.skipUnless(sys.platform in ('win32', 'linux'), 'requires OS process counters')
class BufferBenchmarkTests(unittest.TestCase):
    def test_validated_programs_and_observations(self):
        cases = {'sync': {'small': (103, 16, 4), 'single': (1, 1, 1)}, 'storage': {'small': (1001,)}}
        cases['session'] = dict(cases['sync'], bulk=(8193, 1024, 4096))
        cases['host'] = dict(cases['session'], large=(77, 32768, 1))
        with TemporaryDirectory() as tmp, patch.object(buffers, 'CASES', cases), redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            for suite in cases:
                data = buffers.measure(folder, suite, 1)
                buffers.verify(data, folder)
                name = next(iter(data['builds']))
                result = ('cases', 'small', 'results', name)
                changes = [
                    ('sources', 'tests/heap_meter.h', '0' * 64), ('order', []), ('runs', 3),
                    ('builds', name, 'c_sha256', '0' * 64), ('cases', 'small', 'input', 'rows', 44),
                    (*result, 'heap', 'live_bytes', 1), (*result, 'heap', 'peak_bytes', 1),
                    (*result, 'summary', 'median_ms', 0), (*result, 'samples', 0, 'slot', 99),
                    (*result, 'samples', 0, 'wall_ns', 0), (*result, 'samples', 1, 'output_sha256', 'e' * 64),
                ]
                for *keys, bad in changes:
                    copied = deepcopy(data)
                    node = copied
                    for field in keys[:-1]:
                        node = node[field]
                    node[keys[-1]] = bad
                    with self.subTest(suite=suite, keys=keys), self.assertRaises(ValueError):
                        buffers.verify(copied, folder)
