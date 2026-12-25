import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestCommandTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / 'проверка.sak'

    def cli(self, *args, code=0):
        run = subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT,
                             capture_output=True, timeout=30, env={**os.environ, 'PYTHONUTF8': '1'})
        self.assertEqual(run.returncode, code, (args, run.stdout, run.stderr))
        self.assertNotIn(b'Traceback', run.stderr)
        return run.stdout.decode(), run.stderr.decode()

    def test_single_file_without_main_runs_private_tests_and_filters(self):
        self.source.write_text('''
            func double<T: Number>(x: T) -> T { return x + x; }
            func test_one() { assert(double(21) == 42, "integer"); }
            func test_two() { assert(arg_count() == 0, "unexpected argument"); }
        ''', encoding='utf-8')
        out, err = self.cli('test', self.source)
        self.assertIn('PASS test_one', out)
        self.assertIn('PASS test_two', out)
        self.assertIn('2 passed, 0 failed', out)
        self.assertEqual(err, '')
        out, _ = self.cli('test', self.source, '--filter', 'two')
        self.assertIn('PASS test_two', out)
        self.assertNotIn('test_one', out)
        self.assertIn('no matching tests', self.cli('test', self.source, '--filter', 'none', code=1)[1])
        self.assertIn('must declare', self.cli('check', self.source, code=1)[1])

    def test_module_exports_do_not_shadow_builtins_in_loose_or_packaged_tests(self):
        lib = self.root / 'stats'
        self.cli('init', lib, '--lib')
        module = lib / 'src/lib.sak'
        module.write_text('pub func len(n: Int) -> Int { return n + 1; }\n'
                          'func test_builtin() { assert(len("abc") == 3, "byte count"); }', 'utf-8')
        self.cli('check', lib)
        self.assertIn('PASS stats.test_builtin', self.cli('test', lib)[0])
        self.assertIn('PASS test_builtin', self.cli('test', module)[0])
        self.assertIn('must declare', self.cli('check', module, code=1)[1])

    def test_failures_have_locations_and_do_not_abort_other_tests_or_run_main(self):
        self.source.write_text('''func main() { print("DO NOT RUN"); }
func test_error() { print(7 / arg_count()); }
func test_assert() {
    assert(false, "wrong " + "ёж");
}
func test_z() { assert(true, "works"); }
''', encoding='utf-8')
        out, err = self.cli('test', self.source, code=1)
        self.assertIn('1 passed, 2 failed', out)
        self.assertIn('PASS test_z', out)
        self.assertIn('FAIL test_error', out)
        self.assertIn('FAIL test_assert', out)
        self.assertNotIn('DO NOT RUN', out + err)
        self.assertIn('проверка.sak:4:5: assertion failed: wrong ёж', err)
        self.assertNotIn(str(self.root), err)
        self.assertIn('division by zero', err)
        self.assertEqual(self.cli('run', self.source)[0].strip(), 'DO NOT RUN')

    def test_runtime_locations_use_logical_paths_and_are_relocatable(self):
        outputs = []
        for folder in ('first build', 'вторая сборка'):
            root = self.root / folder
            (root / 'inner').mkdir(parents=True)
            (root / 'inner/checks.sak').write_text(
                'pub func check() { assert(false, "nested"); }', encoding='utf-8')
            entry = root / 'проверка.sak'
            entry.write_text('import inner.checks; func main() { assert(true, "root"); inner.checks.check(); }',
                             encoding='utf-8')
            generated = root / 'test.c'
            self.cli('emit-c', entry, '-o', generated)
            outputs.append(generated.read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        _, err = self.cli('run', entry, code=70)
        self.assertIn('inner/checks.sak:1:20: assertion failed: nested', err)
        self.assertNotIn(str(self.root), err)

    def test_library_modules_have_distinct_test_names_and_exclude_other_packages(self):
        self.cli('init', self.root / 'component', '--lib')
        self.cli('init', self.root / 'app')
        (self.root / 'component/src/lib.sak').write_text('''
            pub func number() -> Int { return 42; }
            func test_external() { assert(false, "only run for component"); }
        ''', encoding='utf-8')
        app = self.root / 'app'
        with (app / 'sakust.toml').open('a', encoding='utf-8') as file:
            file.write('component = {path="../component"}\n')
        (app / 'src/main.sak').write_text('''
            import component; import app.helper;
            func main() {}
            func test_same() { assert(component.number() == 42, "answer"); }
        ''', encoding='utf-8')
        (app / 'src/helper.sak').write_text('func test_same() {}', encoding='utf-8')
        self.assertIn('sakust lock', self.cli('test', app, code=1)[1])
        self.cli('lock', app)
        out, _ = self.cli('test', app)
        self.assertIn('2 passed, 0 failed', out)
        self.assertIn('PASS app.helper.test_same', out)
        self.assertNotIn('external', out)
        out, err = self.cli('test', self.root / 'component', code=1)
        self.assertIn('FAIL component.test_external', out)
        self.assertIn('only run for component', err)

    def test_invalid_signatures_assert_arguments_and_missing_tests(self):
        for text, message in [
            ('func test_bad<T>(x: T) {}', 'test functions must'),
            ('func test_bad(x: Int) {}', 'test functions must'),
            ('func test_bad() -> Int { return 0; }', 'test functions must'),
            ('func test_bad() { assert(1, "x"); }', 'expected Bool'),
            ('func test_bad() { assert(true, false); }', 'expected String'),
            ('func main() {}', 'no matching tests'),
        ]:
            with self.subTest(text=text):
                self.source.write_text(text, encoding='utf-8')
                self.assertIn(message, self.cli('test', self.source, code=1)[1])

    def test_timeout_is_a_failure_and_remaining_tests_still_run(self):
        self.source.write_text('func test_hang() { while true {} } func test_next() {}', encoding='utf-8')
        out, err = self.cli('test', self.source, '--timeout', '1', code=1)
        self.assertIn('FAIL test_hang', out)
        self.assertIn('timed out', err)
        self.assertIn('PASS test_next', out)
