import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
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

    def test_prepare_can_retry_without_overwriting_output(self):
        output = self.root / 'build' / 'publish'
        (self.root / r.KIT).rename(self.root / 'windows-x64.zip')
        with patch.object(r.subprocess, 'check_output', return_value=self.commit), \
                patch.object(r.subprocess, 'run', side_effect=self.copy_source), \
                patch.object(r, 'ROOT', self.root):
            args = self.root, self.root / r.VSIX, output, 'v' + r.__version__
            with self.assertRaises(FileNotFoundError):
                r.prepare(*args)
            self.assertEqual(list(output.parent.iterdir()), [])
            (self.root / r.COURSE).rename(self.root / 'sakust-academy.zip')
            (self.root / 'benchmarks').mkdir()
            for name in r.BENCHMARKS:
                (self.root / name).rename(self.root / 'benchmarks' / name)
            r.prepare(*args)
            self.assertEqual(len(list(output.iterdir())), 9)
            with self.assertRaises(FileExistsError):
                r.prepare(*args)
            r.verify(output, self.commit)

    def copy_source(self, command, **kwargs):
        path = next(v.removeprefix('--output=') for v in command if v.startswith('--output='))
        Path(path).write_bytes((self.root / r.SOURCE).read_bytes())
