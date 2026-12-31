"""Round trips must bind the timing archive to the same byte-checked workload."""

import contextlib
from copy import deepcopy
from hashlib import sha256
import io
import json
import lzma
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


BENCH = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCH))
try:
    import roundtrip as net
finally:
    sys.path.pop(0)


class RoundtripTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_transcript_includes_handshake_peer_index_and_every_frame(self):
        case = (2, 3, 2, 20, 0)
        for direction, opcode in [('request', 1), ('reply', 0)]:
            for peer in range(2):
                wire = bytearray(net.message(peer, 16, 0, 0, opcode))
                for i in range(6):
                    wire.extend(net.message(peer, 20, (i % 2) * 24, i + 1, opcode))
                path = self.folder / f'{direction}-{peer}.bin'
                path.write_bytes(wire)
        audit = net.transcript(self.folder, case)
        self.assertEqual(audit['output_sha256'], net.oracle(case)['output_sha256'])
        for name in ('request-1.bin', 'reply-0.bin'):
            path = self.folder / name
            raw = path.read_bytes()
            for offset in (0, 5, 19, 20, 24, 29, 81, len(raw) - 1):
                changed = bytearray(raw)
                changed[offset] ^= 1
                path.write_bytes(changed)
                with self.assertRaisesRegex(ValueError, 'captured bytes'):
                    net.transcript(self.folder, case)
            path.write_bytes(raw[:-1])
            with self.assertRaisesRegex(ValueError, 'captured length'):
                net.transcript(self.folder, case)
            path.write_bytes(raw)

    def test_client_batch_ranks_and_slow_peer(self):
        case = (3, 3, 2, 16, 10)
        block = b'12000000 32 8388736\r\n200 6 120 1 12 45\r\n300 6 120 160 43 10\r\n'
        self.assertEqual(net.parse_times(block, case),
                         dict(wall_ns=12000000, active_ns=300, batches=6, p50_ns=12, p95_ns=160, p99_ns=160))
        for before, after in [(b'12000000', b'9999999'), (b'200 ', b'57 '), (b' 120 ', b' 119 '),
                              (b' 45', b' 0'), (b' 43', b''), (b' 6 ', b' 5 '), (b' 10', b' -1')]:
            with self.assertRaises(ValueError):
                net.parse_times(block.replace(before, after), case)
        with self.assertRaises(ValueError):
            net.parse_times(block + b'\n', case)

    def test_port_line_is_bounded_and_preserves_following_output(self):
        child = SimpleNamespace(poll=lambda: 0, args=['server'])
        reader = io.BytesIO(b'65535\r\n47\n')
        self.assertEqual(net.port_line(reader, child), 65535)
        self.assertEqual(reader.read(), b'47\n')
        for value in (b'', b'0\n', b'123', b'+123\n', b'65536\n', b'1' * 200, b'12 \n'):
            with self.assertRaises(ValueError):
                net.port_line(io.BytesIO(value), child)

    @unittest.skipUnless(sys.platform in ('linux', 'win32'), 'OS process counters')
    def test_stalled_server_dies_on_interaction_timeout(self):
        path = self.folder / 'server.log'
        seen = []
        with path.open('wb') as writer, path.open('rb') as reader, (self.folder / 'stderr').open('w+b') as err:
            def interact(child):
                seen.append(child)
                net.port_line(reader, child, timeout=0.3)
            cmd = [Path(sys.executable).resolve(), '-S', '-c',
                   'import sys,time; sys.stdout.write("12"); sys.stdout.flush(); time.sleep(30)']
            with self.assertRaises(subprocess.TimeoutExpired):
                net.process_sample.run(cmd, writer, err, 5, subprocess.DEVNULL, interact=interact)
        self.assertIsNotNone(seen[0].returncode)

    def test_cpu_pair_skips_siblings_and_unrelated_packages(self):
        layout = {2: (3, 5), 5: (3, 5), 7: (4, 1), 9: (3, 8)}

        def read(path):
            cpu = int(path.parent.parent.name[3:])
            return str(layout[cpu][int(path.name == 'core_id')])

        with (patch.object(net.sys, 'platform', 'linux'), patch.object(Path, 'read_text', read),
              patch.object(net.os, 'sched_setaffinity', create=True),
              patch.object(net.os, 'sched_getaffinity', return_value=set(layout), create=True) as available):
            self.assertEqual(net.cpu_pair(), {'server': [2, 3, 5], 'client': [9, 3, 8]})
            available.return_value = {2, 5, 7}
            self.assertIsNone(net.cpu_pair())
            available.side_effect = OSError('unavailable')
            self.assertIsNone(net.cpu_pair())

    def test_placement_validation_and_restoration_on_failure(self):
        pair = {'server': [0, 0, 1], 'client': [2, 0, 3]}
        net.check_pair(pair, 'linux')
        for bad in ([0, 0, 3], [2, 0, 1], [2, 1, 3], [True, 0, 3], [2, -1, 3], [2, 3], None):
            with self.assertRaises(ValueError):
                net.check_pair(dict(pair, client=bad), 'linux')
        with self.assertRaises(ValueError):
            net.check_pair(pair, 'win32')
        current = {0, 1, 2, 3}

        def switch(pid, target):
            self.assertEqual(pid, 0)
            current.clear()
            current.update(target)

        with (patch.object(net.os, 'sched_setaffinity', switch, create=True),
              patch.object(net.os, 'sched_getaffinity', lambda pid: current.copy(), create=True)):
            with self.assertRaisesRegex(RuntimeError, 'aborted'):
                with net.inherit_cpu(pair, 'server'):
                    self.assertEqual(current, {0})
                    with net.inherit_cpu(pair, 'client'):
                        self.assertEqual(current, {2})
                    self.assertEqual(current, {0})
                    raise RuntimeError('aborted')
            self.assertEqual(current, {0, 1, 2, 3})

    def fake_trial(self, server, client, case, *, capture=False, pair=None):
        self.assertIsNone(pair)
        # Exercise the actual writer and reader using a compact, deterministic fixture.
        run = self.runs[server] = self.runs.get(server, 0) + 1
        data = f'{100 + run} 2 40 10 {11 + run}\n'.encode()
        audit = {k: net.oracle(case)[k] for k in ('input_sha256', 'output_sha256')} if capture else None
        row = dict(cpu_ns=24, peak_rss_bytes=4096, peak_commit_bytes=2048, **net.parse_times(data, case))
        return row, data, audit

    def fixture(self):
        self.runs = {}
        self.timings = self.folder / 'timings.xz'
        path = self.folder / 'report.json'
        self.enterContext(patch.object(net, 'CASES', {'small': (1, 2, 1, 16, 0)}))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        units = {name: self.folder / (name + '.c') for name in net.PROGRAMS}
        for name, dest in units.items():
            dest.write_text(name, 'ascii')
        self.enterContext(patch.object(net, 'code_units', return_value=units))
        builds = {}
        for name in (*net.REQUIRED, 'client'):
            build = dict(version='test', flags=net.options(name, 'win32'), executable_bytes=1024,
                         executable_sha256=sha256(name.encode()).hexdigest())
            if name in units:
                build['emitted_c_sha256'] = net.digest(units[name])
            builds[name] = build
        commands = {name: name for name in net.REQUIRED}
        built = (commands, builds, 'client', builds.pop('client'))
        args = SimpleNamespace(output=path, timings=self.timings, cycles=1)
        with (patch.object(net, 'prepare', return_value=built), patch.object(net, 'trial', self.fake_trial),
              patch.object(net, 'cpu_name', return_value='fixture'), patch.object(net.sys, 'platform', 'win32'),
              patch.object(net.platform, 'machine', return_value='AMD64'),
              patch.object(net.platform, 'platform', return_value='Windows')):
            net.measure(self.folder, args)
        self.assertEqual(set(self.runs.values()), {2 + 2 * len(net.REQUIRED)})
        return json.loads(path.read_bytes())

    def test_report_rejects_tampered_measurements_and_launch_order(self):
        report = self.fixture()
        net.verify_archive(report, self.folder, self.timings)
        net.verify_archive(report, self.folder, None)
        prefix = ('cases', 'small', 'results', 'Sakust')
        changes = [('schema', 'roundtrip/2'), ('cycles', True), ('order', 0, []), ('warmups', []),
                   ('sources', {}), ('builds', 'Sakust', 'flags', []), ('client', 'version', 'mixed'),
                   ('single_peer_cpus', {'server': [0, 0, 0], 'client': [1, 0, 1]}),
                   ('builds', 'Sakust framed', 'emitted_c_sha256', 'a' * 64), ('cases', 'small', 'input', 'rows', 0),
                   ('builds', 'Sakust channel', 'emitted_c_sha256', 'f' * 64),
                   ('builds', 'Sakust channel', 'version', 'other'),
                   (*prefix, 'summary', 'median_ms', 17), (*prefix, 'latency', 'p95_us', 1),
                   (*prefix, 'audit', 'input_sha256', '3' * 64), (*prefix, 'audit', 'output_sha256', '0' * 64)]
        for field, bad in [('round', True), ('slot', 100), ('wall_ns', 0), ('cpu_ns', -7), ('batches', 1),
                           ('peak_rss_bytes', None), ('peak_commit_bytes', 0), ('output_sha256', 'a' * 64),
                           ('active_ns', 2), ('p50_ns', 42), ('p95_ns', 1), ('p99_ns', 500), ('timings_sha256', 'x')]:
            changes.append((*prefix, 'samples', 1, field, bad))
        for *keys, bad in changes:
            changed = deepcopy(report)
            node = changed
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = bad
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                net.verify(changed, self.folder)

    def test_every_sakust_program_has_a_distinct_source_and_emitted_unit(self):
        self.assertEqual(list(net.PROGRAMS), ['Sakust', 'Sakust framed', 'Sakust channel'])
        units = net.code_units(self.folder)
        self.assertEqual(len({net.digest(units[name]) for name in net.PROGRAMS}), len(net.PROGRAMS))
        for name in net.PROGRAMS.values():
            self.assertIn('benchmarks/roundtrip/' + name + '.sak', net.sources())

    def test_timing_file_integrity_and_recomputation(self):
        report = self.fixture()
        original = self.timings.read_bytes()
        raw = lzma.decompress(original)
        for bad in (original[:-5], original + b'junk', original[1:]):
            self.timings.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, 'archive digest'):
                net.verify_archive(report, self.folder, self.timings)
        rows = raw.splitlines(keepends=True)
        for bad in (raw + b'x', raw[:-10], b''.join(rows[4:] + rows[:4])):
            self.timings.write_bytes(lzma.compress(bad))
            report['timings_xz_sha256'] = net.digest(self.timings)
            with self.assertRaises(ValueError):
                net.verify_archive(report, self.folder, self.timings)
        rows[0] = rows[0].replace(b' 10 ', b' 9 ')
        report['cases']['small']['results']['Sakust']['samples'][0]['timings_sha256'] = sha256(rows[0]).hexdigest()
        self.timings.write_bytes(lzma.compress(b''.join(rows)))
        report['timings_xz_sha256'] = net.digest(self.timings)
        with self.assertRaisesRegex(ValueError, 'timings'):
            net.verify_archive(report, self.folder, self.timings)
