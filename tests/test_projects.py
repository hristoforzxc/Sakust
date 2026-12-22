import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / 'пакеты A'
        self.app = self.base / 'demo'

    def cli(self, *args, code=0):
        run = subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT,
                             env={**os.environ, 'PYTHONUTF8': '1'}, capture_output=True, timeout=60)
        self.assertEqual(run.returncode, code, (args, run.stdout, run.stderr))
        self.assertNotIn(b'Traceback', run.stderr)
        return run

    def package(self, name, source, deps=(), *, lib=True):
        folder = self.base / name
        (folder / 'src').mkdir(parents=True, exist_ok=True)
        (folder / 'src' / ('lib.sak' if lib else 'main.sak')).write_text(source, encoding='utf-8')
        (folder / 'sakust.toml').write_text(
            f'[package]\nname = "{name}"\nversion = "0.1.0"\n[dependencies]\n' + ''.join(
                f'{dep} = {{ path = "../{dep}", version = "0.1.0" }}\n' for dep in deps), encoding='utf-8')
        return folder

    def graph(self):
        self.package('core', 'pub func first<T>(xs: Array<T>) -> T { return xs[0]; }')
        lib = self.package('records', '''
            import core; import records.detail; import std.queue;
            pub func describe(xs: Array<String>) -> String {
                let q = std.queue.from_array([core.first(xs)]);
                return records.detail.label(std.queue.take(q));
            }
        ''', ['core'])
        self.detail = lib / 'src/detail.sak'
        self.detail.write_text('pub func label(x: String) -> String { return "id=" + x; }', encoding='utf-8')
        self.package('demo', '''
            import records;
            func main() { print(records.describe([arg_at(0)])); }
        ''', ['records'], lib=False)

    def test_init_build_check_and_run_from_another_directory(self):
        self.cli('init', self.app)
        self.cli('check', self.app)
        self.cli('build', self.app / 'sakust.toml')
        exe = self.app / 'build' / ('demo.exe' if os.name == 'nt' else 'demo')
        self.assertEqual(subprocess.check_output([exe]), b'Hello, demo!\n')
        self.cli('init', self.base / 'util', '--lib')
        self.cli('check', self.base / 'util')
        self.assertIn(b'library', self.cli('run', self.base / 'util', code=1).stderr)

    def test_no_overwrite_on_init_or_invalid_package_name(self):
        (self.app / 'src').mkdir(parents=True)
        source = self.app / 'src/main.sak'
        source.write_text('original', encoding='utf-8')
        self.assertIn(b'exists', self.cli('init', self.app, code=1).stderr)
        self.assertEqual(source.read_text(), 'original')
        self.assertFalse((self.app / 'sakust.toml').exists())
        for name in ('std', 'bad-name', 'func', 'Int'):
            with self.subTest(name=name):
                self.assertIn(b'package name', self.cli('init', self.base / name, code=1).stderr)
                self.assertFalse((self.base / name).exists())

    def test_lock_covers_transitive_modules_and_moves_with_the_tree(self):
        self.graph()
        self.assertIn(b'sakust lock', self.cli('check', self.app, code=1).stderr)
        self.cli('lock', self.app)
        lock = self.app / 'sakust.lock'
        original = lock.read_bytes()
        self.assertEqual(set(json.loads(original)['dependencies']), {'records', 'core'})
        self.assertNotIn(str(self.base).encode(), original)
        self.cli('lock', self.app / 'sakust.toml')
        self.assertEqual(lock.read_bytes(), original)
        clone = self.base.parent / 'copy'
        shutil.copytree(self.base, clone)
        output = self.cli('run', clone / 'demo', '--', 'ёж').stdout
        self.assertEqual(output, 'id=ёж\n'.encode())
        self.detail.write_text('pub func label(x: String) -> String { return "changed=" + x; }', encoding='utf-8')
        self.assertIn(b'sakust lock', self.cli('run', self.app, '--', 'abc', code=1).stderr)
        self.assertEqual(lock.read_bytes(), original)
        self.cli('lock', self.app)
        self.assertNotEqual(lock.read_bytes(), original)
        self.assertEqual(self.cli('run', self.app, '--', 'abc').stdout, b'changed=abc\n')
        (self.base / 'core/src/lib.sak').write_text('invalid', encoding='utf-8')
        self.assertIn(b'sakust lock', self.cli('check', self.app, code=1).stderr)

    def test_project_output_cannot_replace_metadata_or_dependency(self):
        self.graph()
        self.cli('lock', self.app)
        for path in [self.app / 'sakust.toml', self.app / 'sakust.lock', self.detail,
                     self.base / 'core/sakust.toml']:
            with self.subTest(path=path):
                data = path.read_bytes()
                self.assertIn(b'overwrite', self.cli('emit-c', self.app, '-o', path, code=1).stderr)
                self.assertEqual(path.read_bytes(), data)

    def test_indirect_import_denied_even_when_module_already_loaded(self):
        self.graph()
        self.cli('lock', self.app)
        (self.app / 'src/main.sak').write_text('import records; import core; func main() {}', encoding='utf-8')
        error = self.cli('check', self.app, code=1).stderr
        self.assertIn(b'main.sak:1:17:', error)
        self.assertIn(b'not a direct dependency', error)

    def test_dependency_errors_do_not_replace_a_good_lock(self):
        self.graph()
        self.cli('lock', self.app)
        lock = self.app / 'sakust.lock'
        data = lock.read_bytes()
        core = self.base / 'core/sakust.toml'
        for change, diagnostic in [
            ('[package]\nname="core"\nversion="1.2.3"', b'version'),
            ('[package]\nname="other"\nversion="0.1.0"', b'expected package'),
            ('[package]\nname="core"\nversion="0.1.0"\n[dependencies]\ndemo={path="../demo"}', b'cycle'),
            ('[package]\nname="core"\nversion="0.1.0"\n[dependencies]\nstd={path=".."}', b'package name'),
            ('[package', b'sakust.toml'),
        ]:
            with self.subTest(change=change):
                core.write_text(change, encoding='utf-8')
                self.assertIn(diagnostic, self.cli('lock', self.app, code=1).stderr)
                self.assertEqual(lock.read_bytes(), data)
