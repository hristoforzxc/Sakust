"""Integrity tests for the published and reproducible benchmark data."""

import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


BENCH = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCH))
try:
    import history_scan as history
    import provenance
    from process_sample import sample
finally:
    sys.path.pop(0)


class HistoryBenchmarkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    @unittest.skipIf(os.name == 'nt', 'Unix rustup uses symlinks')
    def test_rustc_keeps_proxy_name(self):
        rustup = self.folder / 'rustup'
        rustup.write_text('#!/bin/sh\ntest "$(basename "$0")" = rustc || exit 3\necho "rustc driver"\n')
        rustup.chmod(0o755)
        rustc = self.folder / 'rustc'
        rustc.symlink_to(rustup)
        with patch.dict(os.environ, PATH=str(self.folder) + os.pathsep + os.environ['PATH']):
            self.assertEqual(history._find_rustc(), (rustc, 'rustc driver'))

    def test_schedule_balances_pairs_and_positions(self):
        for size in range(2, 10):
            names = list(range(size))
            order = history.schedule(names, 4 * size)
            self.assertEqual(len(order), 4 * size)
            for i in range(0, len(order), 2):
                self.assertEqual(order[i], order[i + 1][::-1])
            for position in zip(*order):
                for item in names:
                    self.assertEqual(position.count(item), 4)

    def fixture(self):
        # Small synthetic measurements test the verifier without timing a build.
        names = list(history.MANDATORY)
        runs = 2 * len(names)
        order = history.schedule(names, runs)
        builds = {k: dict(flags=history.flags(k, 'win32'), version='test', executable_sha256='1' * 64,
                          executable_bytes=123) for k in names}
        builds['Sakust']['emitted_c_sha256'] = history.emitted(history.ROOT, self.folder / 'fresh.c')
        builds['Rust memchr'].update(memchr='2.8.4', lto='fat', codegen_units=1)
        cases = {}
        for mode in history.SCENARIOS:
            info, _ = history.describe_input(self.folder / 'input.tsv', mode, 100)
            results = {}
            for name in names:
                samples = [dict(round=i, slot=seq.index(name), wall_ns=1000 + i, cpu_ns=800,
                                peak_rss_bytes=2048, peak_commit_bytes=1024, output_sha256=info['output_sha256'])
                           for i, seq in enumerate(order)]
                results[name] = dict(samples=samples, summary=history.summary(samples, info['rows']))
            cases[mode] = dict(input=info, results=results)
        return dict(schema=2, rows=100, cycles=1, runs=runs, order=order, warmups=history.schedule(names, 2),
                    sources=history.source_hashes(), builds=builds, cases=cases, system='win32', platform='Windows',
                    cpu='test', python='test', logical_cpus=2)

    def test_verifier_rejects_inconsistent_reports(self):
        data = self.fixture()
        with contextlib.redirect_stdout(io.StringIO()):
            history.verify(data, self.folder)
        changes = [
            ('cycles', 0), ('rows', 99), ('order', []), ('warmups', []), ('schema', 1),
            ('sources', 'benchmarks/history/fast.rs', 'a' * 64),
            ('builds', 'Sakust', 'emitted_c_sha256', 'b' * 64),
            ('builds', 'Rust checked', 'flags', history.flags('Rust release', 'win32')),
            ('cases', 'short', 'input', 'sha256', 'c' * 64),
            ('cases', 'international', 'input', 'output_sha256', 'd' * 64),
            ('cases', 'long', 'results', 'C++17', 'summary', 'rows_per_second', 1),
            ('cases', 'short', 'results', 'Sakust', 'samples', []),
        ]
        for field, bad in [('slot', 99), ('round', -1), ('wall_ns', 0), ('cpu_ns', -1),
                           ('peak_rss_bytes', 0), ('peak_commit_bytes', None), ('output_sha256', 'e' * 64)]:
            changes.append(('cases', 'absent', 'results', 'Rust memchr', 'samples', 3, field, bad))
        with patch.object(history, 'emitted', return_value=data['builds']['Sakust']['emitted_c_sha256']):
            for *keys, bad in changes:
                changed = deepcopy(data)
                node = changed
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = bad
                with self.subTest(keys=keys), self.assertRaises(ValueError):
                    history.verify(changed, self.folder)

    def test_archived_report_and_current_signatures_are_independent(self):
        original = 'sakust-0.3.0-words.json'
        with patch.object(provenance, 'HERE', self.folder):
            path = self.folder / original
            path.write_bytes((BENCH / original).read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
            self.assertEqual(provenance.archived(original)['runs'], 12)
            path.write_bytes(path.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'published report changed'):
                provenance.archived(original)
        before = deepcopy(provenance.ARCHIVE)
        tracked = json.loads(provenance.CURRENT.read_bytes())
        signatures = provenance.Signatures()
        with self.assertRaisesRegex(ValueError, 'current compiler'):
            signatures.measured('jsonl', '0' * 64)
        with patch.object(provenance, 'CURRENT', self.folder / 'scratch.json'):
            capture = provenance.Signatures(capture=True)
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                capture.finish()
            self.assertFalse(provenance.CURRENT.exists())
            for key, fresh in tracked.items():
                self.assertEqual(capture.measured(key, fresh), before['signatures'][key])
            capture.finish()
            self.assertEqual(json.loads(provenance.CURRENT.read_bytes()), tracked)
        self.assertEqual(provenance.ARCHIVE, before)

    @unittest.skipUnless(sys.platform in ('linux', 'win32'), 'OS process counters')
    def test_process_sample_reads_own_peak_and_checks_the_whole_output(self):
        python = Path(sys.executable).resolve()
        # An earlier large child must not be counted in a later small one.
        big = sample([python, '-S', '-c', 'x = bytearray(32 * 1024**2)'], b'')
        small = sample([python, '-S', '-c', 'pass'], b'')
        self.assertGreater(big.peak_rss_bytes, small.peak_rss_bytes + 16 * 1024**2)
        self.assertGreater(small.wall_ns, 0)
        self.assertEqual(small.peak_commit_bytes is None, sys.platform == 'linux')
        for code in ["print('extra')", "import sys; sys.stderr.write('unexpected')", 'raise SystemExit(1)']:
            with self.assertRaises(RuntimeError):
                sample([python, '-S', '-c', code], b'')
        with self.assertRaises(subprocess.TimeoutExpired):
            sample([python, '-S', '-c', 'import time; time.sleep(20)'], b'', timeout=0.1)
