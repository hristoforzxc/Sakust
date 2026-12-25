"""Exercise selected, isolated Sakust tests through the native executable cache."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / 'private cache'
        self.suites = self.cache / 'tests'
        self.src = self.root / 'suite.sak'
        self.src.write_text('''
            func main() { print("ordinary main"); }
            func test_a() { print("alpha"); }
            func test_b() { print("beta"); }
        ''', encoding='utf-8')

    def cli(self, command, *args, code=0):
        proc = subprocess.run([sys.executable, '-m', 'sakust', command, '--cache-dir', self.cache,
                               self.src, *args], cwd=ROOT, capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, code, (args, proc.stdout, proc.stderr))
        self.assertNotIn(b'Traceback', proc.stderr)
        return proc.stdout.replace(b'\r\n', b'\n'), proc.stderr.replace(b'\r\n', b'\n')

    def test_build_run_and_different_test_selections_do_not_collide(self):
        self.cli('build', '-o', self.root / 'out.exe')
        (app,) = self.cache.glob('*.sakbuild')
        self.assertFalse(self.suites.exists())
        out, err = self.cli('test', '--filter', 'test_b')
        self.assertEqual((out, err), (b'beta\nPASS test_b\n1 passed, 0 failed\n', b''))
        (beta,) = self.suites.glob('*.sakbuild')
        stamp = beta.stat().st_mtime_ns
        self.assertIn(b'alpha\nPASS test_a', self.cli('test', '--filter', 'test_a')[0])
        self.assertEqual(self.cli('test')[0], b'alpha\nPASS test_a\nbeta\nPASS test_b\n2 passed, 0 failed\n')
        self.assertEqual(self.cli('test', '--filter', '_b')[0], out)
        self.assertEqual(beta.stat().st_mtime_ns, stamp)
        self.assertEqual(self.cli('run'), (b'ordinary main\n', b''))
        self.assertEqual(list(self.cache.glob('*.sakbuild')), [app])
        self.assertIn(b'no matching tests', self.cli('test', '--filter', 'absent', code=1)[1])
        self.assertEqual(len(list(self.suites.iterdir())), 3)

    def test_corrupt_or_swapped_entry_rebuilds_selected_tests(self):
        expected = self.cli('test', '--filter', 'test_b')
        (beta,) = self.suites.glob('*.sakbuild')
        self.cli('test', '--filter', 'test_a')
        (alpha,) = set(self.suites.glob('*.sakbuild')) - {beta}
        good = beta.read_bytes()
        for damaged in (b'', good[:32], good[:-1], good + b'!', alpha.read_bytes()):
            with self.subTest(size=len(damaged)):
                beta.write_bytes(damaged)
                self.assertEqual(self.cli('test', '--filter', 'test_b'), expected)
                self.assertNotEqual(beta.read_bytes(), damaged)

    def test_reused_suite_honors_new_timeout_and_runs_remaining_tests(self):
        self.src.write_text('''
            import std.time;
            func test_delay() { std.time.sleep_ms(1500); }
            func test_next() { assert(arg_count() == 0, "isolation"); }
        ''', encoding='utf-8')
        self.assertIn(b'2 passed, 0 failed', self.cli('test', '--timeout', '10')[0])
        (entry,) = self.suites.glob('*.sakbuild')
        stamp = entry.stat().st_mtime_ns
        out, err = self.cli('test', '--timeout', '1', code=1)
        self.assertEqual(out, b'FAIL test_delay\nPASS test_next\n1 passed, 1 failed\n')
        self.assertIn(b'test_delay: timed out after 1s', err)
        self.assertIn(b'--timeout must be positive', self.cli('test', '--timeout', '0', code=2)[1])
        self.assertEqual(list(self.suites.iterdir()), [entry])
        self.assertEqual(entry.stat().st_mtime_ns, stamp)

    def test_changed_import_reruns_assertions_and_reports_errors(self):
        self.src.write_text('import util; func test_check() { assert(util.value() == 1, "changed"); }')
        lib = self.root / 'util.sak'
        lib.write_text('pub func value() -> Int { return 1; }')
        stat = lib.stat()
        self.assertIn(b'PASS test_check', self.cli('test')[0])
        lib.write_text('pub func value() -> Int { return 2; }')
        os.utime(lib, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        for _ in range(2):
            out, err = self.cli('test', code=1)
            self.assertIn(b'FAIL test_check', out)
            self.assertIn(b'assertion failed: changed', err)
        lib.write_text('pub func value() -> Int { return true; }')
        self.assertIn(b'expected Int', self.cli('test', code=1)[1])
        self.assertEqual(len(list(self.suites.iterdir())), 2)

    def test_replaced_c_adapter_and_missing_link_never_reuse_tests(self):
        self.src.write_text('extern func answer() -> Int; func test_answer() { assert(answer() == 7, "adapter"); }')
        adapter = self.root / 'answer.c'
        adapter.write_text('int64_t sakust_ffi_answer(void) { return 7; }')
        stat = adapter.stat()
        self.assertIn(b'PASS test_answer', self.cli('test', '--link-c', adapter)[0])
        adapter.write_text('int64_t sakust_ffi_answer(void) { return 8; }')
        os.utime(adapter, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertIn(b'assertion failed: adapter', self.cli('test', '--link-c', adapter, code=1)[1])
        self.assertIn(b'--link-c', self.cli('test', code=1)[1])
        self.assertFalse(self.cache.exists())
