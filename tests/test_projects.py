import hashlib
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

    def test_new_projects_already_pass_format_check(self):
        for name, entry, options in [('app', 'main.sak', ()), ('helpers', 'lib.sak', ('--lib',))]:
            with self.subTest(entry=entry):
                folder = self.base / name
                self.cli('init', folder, *options)
                source = folder / 'src' / entry
                self.assertEqual(self.cli('fmt', '--check', folder).stdout, b'')
                self.assertEqual(self.cli('fmt', '--stdout', source).stdout, source.read_bytes())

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

    def test_pack_relocates_transitive_sources_without_the_original_workspace(self):
        self.graph()
        # Neither the checkout layout nor untracked data belongs in the archive.
        moved = self.base / 'other folder' / 'numeric'
        moved.parent.mkdir()
        (self.base / 'core').rename(moved)
        manifest = self.base / 'records/sakust.toml'
        manifest.write_bytes(manifest.read_bytes().replace(b'../core', b'../other folder/numeric'))
        raw = b'\xef\xbb\xbf// sample\r\n' + self.detail.read_bytes()
        self.detail.write_bytes(raw)
        (self.app / 'src/other.txt').write_bytes(b'not a module')
        (self.app / 'stock.db').write_bytes(b'not a source')
        self.cli('lock', self.app)
        bundle = self.base.parent / 'delivery 1.sakpkg'
        result = self.cli('pack', self.app / 'sakust.toml', '-o', bundle)
        original = bundle.read_bytes()
        sha = hashlib.sha256(original).hexdigest()
        self.assertIn(sha.encode(), result.stdout)
        self.assertNotIn(b'other folder', original)
        self.assertNotIn(b'not a module', original)
        self.assertNotIn(b'not a source', original)
        shutil.rmtree(self.base)
        info = json.loads(self.cli('inspect', bundle, '--json').stdout)
        self.assertEqual((info['root'], info['sha256']), ('demo', sha))
        self.assertEqual(set(info['packages']), {'demo', 'records', 'core'})
        self.assertEqual(info['packages']['records']['dependencies'], ['core'])
        restored = self.base.parent / 'получено' / 'renamed'
        self.cli('unpack', bundle, '-o', restored, '--sha256', sha.upper())
        self.assertEqual(self.cli('run', restored, '--', 'ёж').stdout, 'id=ёж\n'.encode())
        records = restored / 'vendor/records'
        self.assertEqual((records / 'src/detail.sak').read_bytes(), raw)
        self.cli('check', records)
        copy = bundle.with_name('again.sakpkg')
        self.cli('pack', restored, '-o', copy)
        self.assertEqual(copy.read_bytes(), original)
        (restored / 'vendor/core/src/lib.sak').write_bytes(b'// changed')
        for project in (restored, records):
            self.assertIn(b'stale', self.cli('check', project, code=1).stderr)

    def test_pack_library_preserves_nested_modules_and_tests(self):
        lib = self.package('rate', 'import rate.table; pub func percent() -> Int { return rate.table.zero(); }\n'
                                  'func test_rate() { assert(percent() == 0, "unexpected"); }')
        (lib / 'src/table.sak').write_bytes(b'pub func zero() -> Int { return 0; }')
        self.cli('pack', lib)
        archive = lib / 'build/rate-0.1.0.sakpkg'
        self.cli('unpack', archive, '-o', self.app / 'vendor/rate')
        self.assertIn(b'1 passed', self.cli('test', self.app / 'vendor/rate').stdout)
        self.package('demo', 'import rate; func main() { print(rate.percent()); }', lib=False)
        with (self.app / 'sakust.toml').open('ab') as manifest:
            manifest.write(b'rate = { path = "vendor/rate", version = "0.1.0" }\n')
        self.cli('lock', self.app)
        self.assertEqual(self.cli('run', self.app).stdout, b'0\n')

    def test_pack_never_publishes_stale_or_unchecked_sources(self):
        self.graph()
        out = self.base / 'delivery.sakpkg'
        self.assertIn(b'sakust lock', self.cli('pack', self.app, '-o', out, code=1).stderr)
        self.assertFalse(out.exists())
        self.cli('lock', self.app)
        self.cli('pack', self.app, '-o', out)
        good = out.read_bytes()
        self.detail.write_bytes(b'pub func label(x: String) -> String { return false; }')
        self.assertIn(b'stale', self.cli('pack', self.app, '-o', out, code=1).stderr)
        self.cli('lock', self.app)
        self.assertIn(b'type mismatch', self.cli('pack', self.app, '-o', out, code=1).stderr)
        self.assertEqual(out.read_bytes(), good)

    def test_pack_checks_detached_modules_unused_dependencies_and_secondary_commands(self):
        self.graph()
        (self.app / 'src/main.sak').write_bytes(b'func main() {}')
        self.cli('lock', self.app)
        archive = self.base / 'app.sakpkg'
        self.cli('pack', self.app, '-o', archive)
        original = archive.read_bytes()
        for folder, module in [('demo', 'unused'), ('records', 'lib'), ('core', 'main')]:
            with self.subTest(package=folder, module=module):
                path = self.base / folder / 'src' / (module + '.sak')
                old = path.read_bytes() if path.exists() else None
                path.write_bytes(b'func main() -> Int { return true; }')
                self.cli('lock', self.app)
                self.cli('check', self.app)
                err = self.cli('pack', self.app, '-o', archive, code=1).stderr
                self.assertIn(b'type mismatch', err)
                self.assertEqual(archive.read_bytes(), original)
                if old is not None:
                    path.write_bytes(old)
                else:
                    path.unlink()

    def test_pack_requires_exact_case_even_on_case_insensitive_filesystems(self):
        self.cli('init', self.app)
        (self.app / 'src/Title.sak').write_bytes(b'pub func label() -> Int { return 7; }')
        (self.app / 'src/main.sak').write_bytes(b'import demo.title; func main() { print(demo.title.label()); }')
        err = self.cli('pack', self.app, code=1).stderr
        self.assertIn(b'title.sak', err)
        self.assertFalse((self.app / 'build').exists())

    def test_unpack_checks_integrity_and_refuses_existing_destinations(self):
        self.cli('init', self.app)
        archive = self.base / 'hello.sakpkg'
        self.cli('pack', self.app, '-o', archive)
        dest = self.base / 'restored'
        error = self.cli('unpack', archive, '-o', dest, '--sha256', '0' * 64, code=1).stderr
        self.assertIn(b'SHA-256', error)
        self.assertFalse(dest.exists())
        dest.mkdir()
        self.assertIn(b'exists', self.cli('unpack', archive, '-o', dest, code=1).stderr)
        self.assertEqual(list(dest.iterdir()), [])
        marker = dest / 'keep'
        marker.write_bytes(b'old')
        self.cli('unpack', archive, '-o', dest, code=1)
        self.assertEqual(marker.read_bytes(), b'old')
        damaged = archive.read_bytes().replace(b'Hello', b'Hallo')
        self.assertNotEqual(archive.read_bytes(), damaged)
        archive.write_bytes(damaged)
        self.assertIn(b'checksum', self.cli('inspect', archive, code=1).stderr)
        self.cli('unpack', archive, '-o', self.base / 'bad', code=1)
        self.assertFalse((self.base / 'bad').exists())

    def test_inspect_rejects_truncated_or_extra_bytes(self):
        self.cli('init', self.app)
        archive = self.base / 'hello.sakpkg'
        self.cli('pack', self.app, '-o', archive)
        data = archive.read_bytes()
        for changed in (data[:-1], data + b'unexpected', b'unexpected' + data):
            with self.subTest(size=len(changed)):
                archive.write_bytes(changed)
                self.cli('inspect', archive, code=1)
