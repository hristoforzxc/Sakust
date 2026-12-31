"""Verify ordered session snapshots, the four event streams and recorded measurements."""

from argparse import Namespace
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import platform
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
try:
    import byte_stream
    import presence
finally:
    sys.path.pop(0)


class PresenceBenchmarkTests(unittest.TestCase):
    def reference(self, events, key):
        # Keep arrival numbers independently, then rebuild the result as a
        # sorted list. No reliance on the iteration order of Python dicts.
        stream = bytearray()
        first, count = {}, {}
        peak = dropped = restarts = 0
        for i, (client, amount) in enumerate(events):
            stream += struct.pack('<II', client, amount)
            if client == 0 and amount == 0xffffffff:
                first, count = {}, {}
                restarts += 1
            elif amount == 0:
                if client in first:
                    del first[client], count[client]
                    dropped += 1
            else:
                if client not in first:
                    first[client], count[client] = i, 0
                count[client] += amount
                peak = max(peak, len(first))
        output = struct.pack('<IIII', len(stream) // 8, dropped, restarts, len(first))
        output += b''.join(struct.pack('<IQ', c, count[c]) for c in sorted(first, key=first.get))
        digest = sha256(stream).hexdigest()
        info, actual = presence.oracle(stream, digest, key)
        self.assertEqual(actual, output)
        self.assertEqual(info, dict(rows=len(stream) // 8, bytes=len(stream), sha256=digest,
                                    peak_sessions=peak, active=len(first), removed=dropped, resets=restarts,
                                    output_bytes=len(output), output_sha256=sha256(output).hexdigest()))
        return stream, digest, info

    def test_distinct_inputs_match_arrival_order_and_counts(self):
        self.assertEqual(presence.CASES, ('rolling', 'scattered', 'reconnect', 'updates'))
        self.assertEqual(presence.suite().unit, 'events')
        self.reference([], 'rolling')
        self.reference([(1, 5), (0xffffffff, 7), (2, 8), (1, 0), (1, 0), (1, 42), (2, 9)], 'updates')
        self.reference([(1, 1), (0, 0xffffffff), (0, 7), (8, 1), (0, 0), (0, 19)], 'reconnect')
        self.reference([(0xffffffff, 1048576)] * 8193, 'scattered')
        signatures = set()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'stream.bin'
            size = 233333 + 17
            for key, signature, (info, _) in presence.suite().inputs(path, size):
                stream, digest, expected = self.reference(presence.events(size, key), key)
                self.assertEqual(path.read_bytes(), stream)
                self.assertEqual((signature, info), (digest, expected))
                self.assertEqual(info['resets'], int(key == 'reconnect'))
                if key in ('rolling', 'scattered'):
                    self.assertEqual((info['peak_sessions'], info['active'], info['removed']), (8192, 8192, 112579))
                signatures.add(signature)
        self.assertEqual(len(signatures), 4)

    def test_limits_and_format(self):
        for raw in (b'x', b'\x00' * 65543, struct.pack('<II', 1, 1048577), struct.pack('<II', 42, 0xffffffff),
                    b''.join(struct.pack('<II', i, 1) for i in range(16385))):
            with self.assertRaises(ValueError):
                presence.oracle(raw, sha256(raw).hexdigest(), 'rolling')
        with self.assertRaises(ValueError):
            list(presence.events(1, 'missing'))
        with self.assertRaises(ValueError):
            presence.oracle(b'', '', 'missing')

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc'), 'requires Rust and x86-64 process counters')
    def test_native_round_trip_and_invalid_evidence(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(rows=16385, cycles=1, output=folder / 'report.json', baseline=None,
                             clang=False, rattle=None, static=False)
            byte_stream.measure(folder, args, presence.suite())
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), presence.CASES)
            self.assertEqual(list(report['builds']), list(presence.REQUIRED))
            self.assertEqual(report['runs'], 2 * len(report['builds']))
            for case in report['cases'].values():
                h = case['results']['Sakust']['heap']
                self.assertGreater(h['calls'], 0)
                self.assertLess(h['calls'], 32)
                self.assertLess(h['requested_bytes'], 2 * 1024 * 1024)
                self.assertLess(h['peak_bytes'], 2 * 1024 * 1024)
                self.assertEqual(h['live_bytes'], 0)
            case = ('cases', 'rolling')
            result = (*case, 'results', 'Sakust')
            edits = [('schema', 'query/1'), ('builds', dict(reversed(list(report['builds'].items())))),
                     ('builds', 'Rust checked', 'flags', []), ('builds', 'C++17', 'executable_bytes', 0),
                     ('builds', 'Sakust', 'emitted_c_sha256', 'a' * 64),
                     ('builds', 'Sakust', 'metered_c_sha256', 'b' * 64), ('order', []), ('warmups', []),
                     ('sources', 'benchmarks/presence/scan.rs', 'c' * 64), ('cycles', 0), ('rows', 5),
                     ('sources', 'examples/presence.sak', 'd' * 64), ('cases', dict(list(report['cases'].items())[:-1])),
                     (*case, 'input', 'removed', -1), (*case, 'input', 'active', -1), (*case, 'input', 'resets', -1),
                     (*case, 'input', 'peak_sessions', 0), (*case, 'input', 'output_bytes', 0),
                     (*case, 'input', 'output_sha256', 'e' * 64), (*case, 'input', 'sha256', 'f' * 64),
                     ('cases', 'updates', 'input', report['cases']['scattered']['input']),
                     (*result, 'samples', 0, 'wall_ns', -1), (*result, 'samples', 1, 'slot', 99),
                     (*result, 'samples', 0, 'output_sha256', '0' * 64), (*result, 'summary', 'median_ms', 0),
                     (*result, 'heap', 'calls', 128), (*result, 'heap', 'live_bytes', 1),
                     (*result, 'heap', 'peak_bytes', 65536), (*result, 'heap', 'requested_bytes', 8 * 1024 * 1024)]
            code = presence.units(folder, None)
            with patch.object(presence, 'units', return_value=code):
                suite = presence.suite()
                byte_stream.verify(report, folder, suite)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        byte_stream.verify(damaged, folder, suite)
