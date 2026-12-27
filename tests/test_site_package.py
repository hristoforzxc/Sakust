"""Exercise the ZIP and Windows course export without needing Node, Chrome or Zig."""

from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', list(sys.path)):
    MODULE = runpy.run_path(str(ROOT / 'site/package.py'))
package = MODULE['package']


class CoursePackaging(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust academy ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site, self.checked = self.root / 'сайт', self.root / 'verified'
        self.checked.mkdir()
        for folder in ('solutions', 'assets', 'lab', 'projects'):
            (self.site / folder).mkdir(parents=True)
        for name in MODULE['GENERATED'] | {'.sakust-site', 'lab/fragment.html'}:
            (self.site / name).write_bytes(b'generated')
        (self.site / 'reports').mkdir()
        for name, path in MODULE['reports']().items():
            (self.site / name).write_bytes(path.read_bytes())
        for name in MODULE['STATIC']:
            (self.site / name).write_bytes((ROOT / 'site' / name).read_bytes())
        for name in MODULE['ASSETS']:
            (self.site / name).write_bytes((ROOT / name).read_bytes())
        (self.site / 'lab/answers').mkdir()
        for folder in ('lab', 'lab/answers'):
            for path in (ROOT / 'site' / folder).glob('*.sak'):
                (self.site / folder / path.name).write_bytes(path.read_bytes())
        for page in MODULE['chapters']():
            (self.site / (page.stem + '.html')).write_bytes(b'chapter')
            for label, code, _, _ in MODULE['examples'](page):
                self.name = label + '.sak'
                for base in (self.site / 'solutions', self.checked):
                    (base / self.name).write_bytes(code.encode())
        self.zip = self.root / 'course.zip'

    def test_zip_is_reproducible_and_matches_unpacked_kit(self):
        second, copy = self.root / 'second.zip', self.root / 'kit'
        with redirect_stdout(StringIO()):
            package(self.site, self.checked, self.zip)
            os.utime(self.site / 'index.html', (1711000000, 1711000000))
            package(self.site, self.checked, copy, directory=True)
            package(copy, self.checked, second)
        self.assertEqual(self.zip.read_bytes(), second.read_bytes())
        with ZipFile(second) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), sorted(set(archive.namelist())))
            self.assertIn('.nojekyll', archive.namelist())
            self.assertIn('coding.html', archive.namelist())
            for name in ('checkout', 'release'):
                self.assertIn(name + '.html', archive.namelist())
                self.assertEqual(archive.read('projects/' + name + '.md'),
                                 (ROOT / 'site/projects' / (name + '.md')).read_bytes())
            self.assertIn('lab/answers/release.sak', archive.namelist())
            self.assertNotIn('.sakust-site', archive.namelist())
            self.assertNotIn('lab/fragment.html', archive.namelist())
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (copy / name).read_bytes())

    def test_editor_assets_are_optional_and_must_be_complete(self):
        for name in MODULE['PLAY_GENERATED']:
            asset = self.site / name
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(b'generated')
        for name in MODULE['PLAY_STATIC']:
            (self.site / name).write_bytes((ROOT / 'site' / name).read_bytes())
        with redirect_stdout(StringIO()):
            package(self.site, self.checked, self.zip)
        with ZipFile(self.zip) as archive:
            self.assertIsNone(archive.testzip())
            for name in MODULE['PLAY_GENERATED'] | set(MODULE['PLAY_STATIC']):
                self.assertEqual(archive.read(name), (self.site / name).read_bytes())
        self.zip.unlink()
        for name in ('demos/search.html', 'demos/sync.html'):
            demo = self.site / name
            demo.unlink()
            with self.assertRaisesRegex(ValueError, name):
                package(self.site, self.checked, self.zip)
            demo.write_bytes(b'generated')
        clang = self.site / 'play/clang.js'
        clang.write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'Empty editor asset'):
            package(self.site, self.checked, self.zip)
        clang.unlink()
        with self.assertRaisesRegex(ValueError, 'play/clang.js'):
            package(self.site, self.checked, self.zip)
        (self.site / 'play.html').unlink()
        with self.assertRaisesRegex(ValueError, 'play/frontend.js'):
            package(self.site, self.checked, self.zip)
        self.assertFalse(self.zip.exists())

    def test_rejects_modified_offline_report(self):
        report = next((self.site / 'reports').glob('*.json'))
        report.write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Changed course asset'):
            package(self.site, self.checked, self.zip)
        self.assertFalse(self.zip.exists())

    def test_rejects_both_changed_and_missing_verified_examples(self):
        lesson, reference = self.site / 'solutions' / self.name, self.checked / self.name
        lesson.write_bytes(b'wrong program')
        with self.assertRaisesRegex(ValueError, 'Changed course asset'):
            package(self.site, self.checked, self.zip)
        reference.write_bytes(lesson.read_bytes())
        with self.assertRaisesRegex(ValueError, 'differs from the chapter'):
            package(self.site, self.checked, self.zip)
        reference.unlink()
        lesson.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing or unexpected solutions'):
            package(self.site, self.checked, self.zip)
        self.assertFalse(self.zip.exists())

    def test_rejects_extra_files_stale_labs_and_missing_pages(self):
        extra = self.site / 'old.html'
        extra.write_bytes(b'old')
        with self.assertRaisesRegex(ValueError, 'old.html'):
            package(self.site, self.checked, self.zip)
        extra.unlink()
        (self.site / 'lab/cart.sak').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Changed course asset'):
            package(self.site, self.checked, self.zip)
        (self.site / 'index.html').unlink()
        with self.assertRaisesRegex(ValueError, 'index.html'):
            package(self.site, self.checked, self.zip)
        self.assertFalse(self.zip.exists())

    def test_never_writes_into_inputs_or_replaces_an_existing_file(self):
        for folder in (self.site, self.checked):
            with self.assertRaisesRegex(ValueError, 'outside'):
                package(self.site, self.checked, folder / 'new.zip')
            self.assertFalse((folder / 'new.zip').exists())
        self.zip.write_bytes(b'previous')
        with self.assertRaises(FileExistsError):
            package(self.site, self.checked, self.zip)
        self.assertEqual(self.zip.read_bytes(), b'previous')
