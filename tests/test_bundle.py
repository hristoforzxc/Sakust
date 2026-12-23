"""Read format-1 archives from a producer independent of sakust pack."""

from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from sakust.bundle import Bundle, pack
from sakust.native import NativeCompilerError
from sakust.project import Project, ProjectError, init_package
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / 'tools.sakpkg'
        self.dest = self.base / 'restored'
        self.sources = {'app': {'main.sak': b'import left; import right; func main() { print(left.x()+right.y()); }'},
                        'left': {'lib.sak': b'import common; pub func x() -> Int { return common.value(); }'},
                        'right': {'lib.sak': b'import common; pub func y() -> Int { return common.value()+1; }'},
                        'common': {'lib.sak': b'pub func value() -> Int { return 5; }'}}
        self.deps = {'app': ['left', 'right'], 'left': ['common'], 'right': ['common'], 'common': []}

    def write(self, *, raw=None, extra=(), omit=(), corrupt=None, mode=stat.S_IFREG, compression=0):
        files, packages = [], {}
        for name, sources in self.sources.items():
            hashes = {p: sha256(data).hexdigest() for p, data in sources.items()}
            packages[name] = {'version': '1.2.3', 'dependencies': self.deps[name], 'sources': hashes}
            for p, data in sources.items():
                key = f'packages/{name}/src/{p}'
                if key not in omit:
                    files.append((key, b'// edited' if key == corrupt else data))
        index = {'root': 'app', 'format': 1, 'packages': packages}
        if raw is None:
            raw = json.dumps(index, separators=(',', ':'), sort_keys=True).encode() + b'\n'
        with ZipFile(self.path, 'w') as archive, warnings.catch_warnings():
            warnings.filterwarnings('ignore', 'Duplicate name:', UserWarning)
            for key, data in sorted([*files, *extra, ('sakust.json', raw)]):
                info = ZipInfo(key, (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (mode | 0o644) << 16
                archive.writestr(info, data, compress_type=compression)
        return raw

    def test_diamond_relocates_once_and_locks_each_subgraph(self):
        self.write()
        bundle = Bundle.read(self.path)
        bundle.restore(self.dest)
        project = Project(self.dest)
        for name, package in project.packages.items():
            consumer = Project(package.directory)
            consumer.verify_lock()
            self.assertEqual(sorted(consumer.root.dependencies), self.deps[name])
            if name in ('left', 'right'):
                self.assertEqual(consumer.packages['common'].directory, (self.dest / 'vendor/common').resolve())
                self.assertEqual(set(consumer.packages), {name, 'common'})
        self.assertEqual(len(list(self.dest.rglob('lib.sak'))), 3)
        copy, _ = pack(self.dest, None)
        self.assertEqual(copy.read_bytes(), self.path.read_bytes())

    def test_invalid_dependency_graphs(self):
        for owner, deps, message in [('app', ['missing'], 'dependencies'), ('left', ['common', 'common'], 'dependencies'),
                                     ('common', ['left'], 'cycle'), ('app', ['right'], 'unreachable')]:
            with self.subTest(owner=owner, deps=deps):
                old = self.deps[owner]
                self.deps[owner] = deps
                self.write()
                with self.assertRaisesRegex(ProjectError, message):
                    Bundle.read(self.path)
                self.deps[owner] = old

    def test_nonportable_names_in_index(self):
        for module in ('../bad.sak', 'a//b.sak', '/root.sak', 'x\\y.sak', 'dir/AuX.sak', 'C:/demo.sak',
                       'bar/func.sak', 'Int/part.sak', 'trailing.sak.', 'bad.name.sak', 'Lpt1/output.sak'):
            with self.subTest(module=module):
                self.sources['app'][module] = b''
                self.write()
                with self.assertRaisesRegex(ProjectError, 'module path'):
                    Bundle.read(self.path)
                del self.sources['app'][module]
        self.sources['app'].update({'Data/a.sak': b'', 'data/b.sak': b''})
        self.write()
        with self.assertRaisesRegex(ProjectError, 'case'):
            Bundle.read(self.path)
        self.sources['LEFT'] = self.sources['left']
        self.deps['LEFT'] = []
        self.write()
        with self.assertRaisesRegex(ProjectError, 'package names differ'):
            Bundle.read(self.path)

    def test_index_and_member_list_must_agree_with_actual_bytes(self):
        raw = self.write()
        key = 'packages/common/src/lib.sak'
        for change, message in [({'raw': b'{'}, 'invalid bundle'),
                                ({'raw': raw.replace(b'{', b'{"root":"app",', 1)}, 'duplicate index'),
                                ({'raw': raw.replace(b'"format":1', b'"format":true')}, 'format'),
                                ({'raw': raw.replace(b'1.2.3', b'1.2.x')}, 'version'),
                                ({'omit': [key]}, 'unexpected'), ({'corrupt': key}, 'checksum mismatch'),
                                ({'extra': [(key, b'')]}, 'duplicate files'),
                                ({'extra': [('unused', b'data')]}, 'unexpected'),
                                ({'mode': stat.S_IFLNK}, 'regular'), ({'compression': ZIP_DEFLATED}, 'stored')]:
            with self.subTest(message=message):
                self.write(**change)
                with self.assertRaisesRegex(ProjectError, message):
                    Bundle.read(self.path)

    def test_limits_on_index_packages_and_files(self):
        self.write(raw=b' ' * (1024 * 1024 + 1))
        with self.assertRaisesRegex(ProjectError, 'index exceeds'):
            Bundle.read(self.path)
        for i in range(125):
            name = f'p{i}'
            self.sources[name] = {'lib.sak': b''}
            self.deps[name] = []
        self.write()
        with self.assertRaisesRegex(ProjectError, 'too many packages'):
            Bundle.read(self.path)
        self.sources['app'].update({f'm{i}.sak': b'' for i in range(4096)})
        self.write()
        with self.assertRaisesRegex(ProjectError, 'archive directory'):
            Bundle.read(self.path)

    def test_bad_source_with_matching_digest_leaves_no_partial_project(self):
        for source, error, message in [(b'func main() -> Int { return false; }', CompileError, 'type mismatch'),
                                       (b'\xff', NativeCompilerError, 'UTF-8'),
                                       (b'import left; func main() {}', CompileError, 'not a direct dependency')]:
            with self.subTest(source=source):
                # Even an unused command in a dependency has its own import scope.
                self.sources['common']['main.sak'] = source
                self.write()
                bundle = Bundle.read(self.path)
                with self.assertRaisesRegex(error, message):
                    bundle.restore(self.dest)
                self.assertEqual(list(self.base.iterdir()), [self.path])

    def test_excessive_nesting_returns_a_cli_diagnostic_and_cleans_up(self):
        self.sources['app']['main.sak'] = b'func main() { print(' + b'(' * 1100 + b'1' + b')' * 1100 + b'); }'
        self.write()
        run = subprocess.run([sys.executable, '-m', 'sakust', 'unpack', self.path, '-o', self.dest],
                             cwd=ROOT, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 1)
        self.assertNotIn(b'Traceback', run.stderr[:100])
        self.assertIn(b'nesting', run.stderr)
        self.assertEqual(list(self.base.iterdir()), [self.path])

    def test_output_cannot_alias_project_inputs(self):
        project = self.base / 'app'
        init_package(project, False)
        source = project / 'src/main.sak'
        original = source.read_bytes()
        self.path.hardlink_to(source)
        with self.assertRaisesRegex(NativeCompilerError, 'overwrite'):
            pack(project, self.path)
        self.assertTrue(self.path.samefile(source))
        self.assertEqual(source.read_bytes(), original)
