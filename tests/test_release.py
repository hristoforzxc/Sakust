import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import release as r


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.commit = 'a' * 40
        self.kit = {'COMMIT': (self.commit + '\n').encode(), 'cli/sakust.exe': b'cli',
                    'academy/play.html': b'editor', 'src/README.md': b'source'}
        for name in (r.WHEEL, r.VSIX, *r.BENCHMARKS):
            (self.root / name).write_bytes(name.encode())
            self.kit[('src/benchmarks/' if name in r.BENCHMARKS else 'install/') + name] = name.encode()
        self.kit['SHA256SUMS'] = r.manifest({k: hashlib.sha256(v).hexdigest() for k, v in self.kit.items()})
        self.archive(r.KIT, self.kit)
        for name, directory in ((r.COURSE, 'academy/'), (r.CLI, 'cli/'), (r.SOURCE, 'src/')):
            prefix = r.PREFIX + '/' if name == r.SOURCE else ''
            self.archive(name, {prefix + k[len(directory):]: v for k, v in self.kit.items() if k.startswith(directory)})

    def archive(self, name, files):
        with ZipFile(self.root / name, 'w') as archive:
            for key, value in files.items():
                archive.writestr(key, value)

    def test_matching_build(self):
        r.verify(self.root, self.commit)

    def test_wrong_tag_and_commit(self):
        with self.assertRaisesRegex(ValueError, 'tag'):
            r.prepare(self.root, self.root / r.VSIX, self.root / 'output', 'v0.0.0')
        self.assertFalse((self.root / 'output').exists())
        with self.assertRaisesRegex(ValueError, 'commit'):
            r.verify(self.root, '0' * 40)

    def test_stale_manifest(self):
        self.archive(r.KIT, {**self.kit, 'bin/program.exe': b'wrong'})
        with self.assertRaisesRegex(ValueError, 'manifest'):
            r.verify(self.root, self.commit)

    def test_extra_file_in_course(self):
        with ZipFile(self.root / r.COURSE, 'a') as archive:
            archive.writestr('stale.txt', b'stale')
        with self.assertRaisesRegex(ValueError, 'standalone'):
            r.verify(self.root, self.commit)

    def test_different_installers_or_benchmarks(self):
        for name in (r.WHEEL, r.VSIX, *r.BENCHMARKS):
            with self.subTest(name=name):
                (self.root / name).write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'differs'):
                    r.verify(self.root, self.commit)
                (self.root / name).write_bytes(name.encode())
