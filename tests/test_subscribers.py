"""Check long-lived TCP samples independently of the host compiler."""

import contextlib
from copy import deepcopy
from hashlib import sha256
import io
import json
import lzma
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


BENCH = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCH))
try:
    import subscribers as sub
    import check_results
finally:
    sys.path.pop(0)


class SubscriberTests(unittest.TestCase):
    def test_transcript_has_distinct_peers_and_sequence_spaces(self):
        case = (4, 3, 2, 2, 3)
        visits = [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (2, 2), (1, 3),
                  (3, 0x40000001), (2, 0x40000002), (1, 0x40000003), (0, 0x40000004)]
        info = sub.oracle(case)
        for opcode, field in [(1, 'input_sha256'), (0, 'output_sha256')]:
            wire = bytearray()
            for peer, seq in visits:
                wire.extend([0, 0, 0, 64, opcode])
                wire.extend(peer.to_bytes(4, 'big'))
                wire.extend(seq.to_bytes(4, 'big'))
                value = peer * 31 + seq * 53 + 13 * 127
                for _ in range(55):
                    wire.append(value & 255)
                    value += 127
            self.assertEqual(info[field], sha256(wire).hexdigest())
        self.assertEqual(info['timed_wire_bytes_each_way'], 7 * 68)
        self.assertEqual(info['rows'], 7)
        self.assertEqual(info['handshakes'], 4)
        for peers, singles, waves, width, stride in sub.CASES.values():
            self.assertEqual({i * stride % peers for i in range(peers)}, set(range(peers)))
            self.assertLessEqual(width, peers)
            self.assertGreaterEqual(singles, peers)
            self.assertGreaterEqual(waves * width, peers)

    def test_order_reversal_and_individual_wave_ranks(self):
        case = (4, 4, 3, 2, 3)
        a, b = b'1 200 7 13 6 15\r\n', b'2 230 18 12 100\r\n'
        want = dict(single_ns=200, wave_ns=230, wall_ns=430,
                    single_p50_ns=7, single_p95_ns=15, single_p99_ns=15,
                    wave_p50_ns=18, wave_p95_ns=100, wave_p99_ns=100)
        self.assertEqual(sub.parse_times(a + b, case, False), want)
        self.assertEqual(sub.parse_times(b + a, case, True), want)
        for bad in (a, b + a, a + b + b, a + b[2:], a + b.replace(b'230', b'129'),
                    a.replace(b'13', b'0') + b, a + b.replace(b'100', b'-100')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sub.parse_times(bad, case, False)

    def test_reports_server_state_before_sampler_cleanup(self):
        proc = SimpleNamespace(returncode=1, stderr=b'connect peer 1489/2048, OS error 111')
        for state in (None, 0, 1, 137):
            with self.subTest(state=state):
                child = SimpleNamespace(poll=lambda: state)
                msg = sub.connection_error(child, 35001, sub.monotonic(), proc)
                self.assertIn('peer 1489/2048', msg)
                self.assertIn(f'server status={state}', msg)
                self.assertIn('port=35001', msg)
                self.assertIn('elapsed=', msg)

    def test_same_rust_loop_and_only_the_matching_native_adapter(self):
        core = (sub.SUB / 'serve.rs').read_bytes().replace(b'\r\n', b'\n')
        for system, rattle, key in [('linux', True, b'linux::epoll_wait'),
                                    ('linux', False, b'fn epoll_wait'), ('win32', False, b'fn WSAPoll')]:
            unit = sub.rust_source(system, rattle)
            self.assertTrue(unit.startswith(core))
            self.assertIn(key, unit)
            self.assertEqual(unit.count(b'fn main()'), 1)
            self.assertEqual(b'WSAPoll' in unit, system == 'win32')
            self.assertEqual(b'epoll_create1' in unit, system == 'linux')
            self.assertEqual(b'use std::os::linux' in unit, rattle)
        self.assertIn('hall', sub.cases('linux'))
        self.assertEqual(set(sub.cases('win32')), {'small', 'room'})

    def fake_trial(self, server, client, case, *, capture, reverse, pair):
        self.assertIsNone(pair)
        run = self.calls[server] = self.calls.get(server, 0) + 1
        self.assertEqual(reverse, run % 2 == 0)
        self.assertEqual(capture, run == 1)
        n = run + sub.REQUIRED.index(server) * 12
        a, b = f'1 {n + 100} 11 {n + 17}\n', f'2 {n + 200} 50 40\n'
        block = ((b + a) if reverse else (a + b)).encode()
        audit = {k: sub.oracle(case)[k] for k in ('input_sha256', 'output_sha256')} if capture else None
        row = dict(cpu_ns=25, peak_rss_bytes=4096, peak_commit_bytes=2048, **sub.parse_times(block, case, reverse))
        return row, block, audit

    def fixture(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / 'subscribers-windows.json'
        self.timings = self.folder / 'timings.xz'
        self.calls = {}
        self.enterContext(patch.object(sub, 'CASES', {'small': (4, 2, 2, 2, 3)}))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(sub, 'emitted', return_value='d' * 64))
        names = [*sub.REQUIRED, 'client']
        builds = {name: dict(flags=sub.build_flags(name, 'win32'), version='test', executable_bytes=1024,
                             executable_sha256=sha256(name.encode()).hexdigest()) for name in names}
        builds['Sakust']['emitted_c_sha256'] = 'd' * 64
        builds['Rust release']['unit_sha256'] = sha256(sub.rust_source('win32', False)).hexdigest()
        with (patch.object(sub, 'prepare', return_value=({name: name for name in names}, builds)),
              patch.object(sub, 'trial', self.fake_trial), patch.object(sub, 'cpu_pair', return_value=None),
              patch.object(sub, 'cpu_name', return_value='fixture'), patch.object(sub.sys, 'platform', 'win32'),
              patch.object(sub.platform, 'machine', return_value='AMD64'),
              patch.object(sub.platform, 'platform', return_value='Windows')):
            sub.measure(self.folder, SimpleNamespace(output=self.file, timings=self.timings, cycles=1))
        self.assertEqual(set(self.calls.values()), {2 + 2 * len(sub.REQUIRED)})
        return json.loads(self.file.read_bytes())

    def test_verifier_binds_inputs_builds_and_measurements(self):
        report = self.fixture()
        sub.verify(report, self.folder)
        self.assertEqual(check_results.check(self.file, sub.digest(self.file), 'windows'), 18)
        prefix = ('cases', 'small', 'results', 'Sakust')
        edits = [('schema', 'subscribers/2'), ('cycles', False), ('runs', 5), ('warmups', []), ('order', 0, []),
                 ('cpus', {'server': [0, 0, 1], 'client': [1, 0, 2]}), ('sources', {}), ('client', 'version', 'bad'),
                 ('builds', 'Rust release', 'unit_sha256', 'a' * 64), ('builds', 'Sakust', 'flags', []),
                 ('builds', 'Sakust', 'emitted_c_sha256', '0' * 64), ('cases', 'small', 'input', 'stride', 1),
                 (*prefix, 'summary', 'median_ms', 3), (*prefix, 'latency', 'wave', 'p95_us', 12),
                 (*prefix, 'audit', 'input_sha256', '0' * 64), (*prefix, 'audit', 'output_sha256', 'e' * 64)]
        for field, bad in [('round', True), ('slot', 99), ('wave_first', 1), ('cpu_ns', -1), ('peak_rss_bytes', 0),
                           ('peak_commit_bytes', None), ('wall_ns', 1), ('output_sha256', 'a' * 64),
                           ('single_p50_ns', 0), ('wave_p95_ns', 1000), ('timings_sha256', 'not a digest')]:
            edits.append((*prefix, 'samples', 1, field, bad))
        for *keys, bad in edits:
            changed = deepcopy(report)
            node = changed
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = bad
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                sub.verify(changed, self.folder)
        report['timings_xz_sha256'] = None
        self.file.write_bytes(json.dumps(report).encode())
        with self.assertRaisesRegex(ValueError, 'timing archive'):
            check_results.check(self.file, sub.digest(self.file), 'windows')

    def test_raw_archive_requires_the_right_order_and_recomputed_ranks(self):
        report = self.fixture()
        original = self.timings.read_bytes()
        raw = lzma.decompress(original)
        self.timings.write_bytes(original[:-1])
        with self.assertRaisesRegex(ValueError, 'archive digest'):
            sub.verify(report, self.folder, self.timings)
        lines = raw.splitlines(keepends=True)
        for bad in (raw + b'x', raw[:-8], b''.join(lines[2:4] + lines[:2] + lines[4:])):
            self.timings.write_bytes(lzma.compress(bad))
            report['timings_xz_sha256'] = sub.digest(self.timings)
            with self.assertRaises(ValueError):
                sub.verify(report, self.folder, self.timings)
        lines[0] = lines[0].replace(b' 11 ', b' 9 ')
        self.timings.write_bytes(lzma.compress(b''.join(lines)))
        report['timings_xz_sha256'] = sub.digest(self.timings)
        first = report['cases']['small']['results']['Sakust']['samples'][0]
        first['timings_sha256'] = sha256(lines[0] + lines[1]).hexdigest()
        with self.assertRaisesRegex(ValueError, 'timings'):
            sub.verify(report, self.folder, self.timings)
