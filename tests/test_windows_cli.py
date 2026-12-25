"""Run the portable package checks on every host, without downloading CPython or running MSVC."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'tools'), *sys.path]):
    from check_windows_cli import check_manifest, manifest
    import windows_kit
    from windows_cli import ROOT, compiler_files, extract_cli, runtime_files, write_archive


class WindowsCliTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust cli ё ')
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)

    def test_runtime_digest_checked_before_opening_archive(self):
        damaged = self.directory / 'python.zip'
        damaged.write_bytes(b'not a zip')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            runtime_files(damaged)

    def test_wheel_payload_must_match_the_checkout(self):
        package = ROOT / 'sakust'
        files = {path.relative_to(ROOT).as_posix(): path.read_bytes()
                 for folder, pattern in [(package, '*.py'), (package / 'std', '*.sak'), (package / 'runtime', '*.h')]
                 for path in folder.glob(pattern)}

        def read(payload):
            wheel = self.directory / 'source.whl'
            with ZipFile(wheel, 'w') as archive:
                for name, data in payload.items():
                    archive.writestr(name, data)
            return compiler_files(wheel)

        self.assertEqual(read(files), {'runtime/' + name: data for name, data in files.items()})
        with self.assertRaisesRegex(ValueError, 'differs from source'):
            read({**files, 'sakust/cli.py': files['sakust/cli.py'] + b'\n'})
        with self.assertRaisesRegex(ValueError, 'wheel contents'):
            read({**files, 'sakust/extra.py': b''})
        del files['sakust/signature_help.py']
        with self.assertRaisesRegex(ValueError, 'wheel contents'):
            read(files)

    def test_reproducible_zip_and_manifest_under_a_new_path(self):
        files = {'sakust.exe': b'binary', 'runtime/файл': 'текст'.encode()}
        files['SHA256SUMS'] = manifest(files)
        first = self.directory / 'a.zip'
        second = self.directory / 'b.zip'
        write_archive(first, files)
        write_archive(second, dict(reversed(list(files.items()))))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with self.assertRaises(FileExistsError):
            write_archive(first, files)
        cli = self.directory / 'комплект' / 'cli'
        with ZipFile(first) as archive:
            self.assertEqual(archive.namelist(), sorted(files))
            archive.extractall(cli)
        check_manifest(cli)
        extra = cli / 'extra'
        extra.write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'extra files'):
            check_manifest(cli)
        extra.unlink()
        item = cli / 'runtime' / 'файл'
        item.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            check_manifest(cli)
        item.unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            check_manifest(cli)

    def cli_fixture(self):
        runtime = {'runtime/python314.dll': b'python', 'runtime/python314._pth': b'python314.zip\n.\n'}
        digest = sha256(manifest(runtime)).hexdigest()
        self.enterContext(patch('windows_cli.RUNTIME_SHA256', digest))
        expected = {'sakust.exe': b'launcher', 'runtime/sakust/_version.py': b'__version__ = "1.0.0"\n',
                    'runtime/sakust/cli.py': b'compiler', 'START.ru.txt': b'instructions'}
        return {**runtime, **expected}, expected

    def test_cli_archive_rejects_changes_even_with_recomputed_checksums(self):
        files, expected = self.cli_fixture()
        dest = self.directory / 'cli'
        cases = [({**files, name: b'changed'}, 'runtime differs' if name.endswith('.dll') else 'differs from local')
                 for name in [*expected, 'runtime/python314.dll']]
        cases += [({**files, '../outside': b'file'}, 'extra files'),
                  ({k: v for k, v in files.items() if k != 'sakust.exe'}, 'missing'),
                  ({**files, 'SHA256SUMS': b'wrong'}, 'SHA256SUMS')]
        for index, (payload, error) in enumerate(cases):
            with self.subTest(case=index):
                archive = self.directory / f'{index}.zip'
                payload.setdefault('SHA256SUMS', manifest(payload))
                write_archive(archive, payload)
                with self.assertRaisesRegex(ValueError, error):
                    extract_cli(archive, dest, expected)
                self.assertFalse(dest.exists())
                self.assertFalse((self.directory / 'outside').exists())
        duplicate = self.directory / 'duplicate.zip'
        write_archive(duplicate, {**files, 'SHA256SUMS': manifest(files)})
        with ZipFile(duplicate, 'a') as z, self.assertWarns(UserWarning):
            z.writestr('sakust.exe', files['sakust.exe'])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            extract_cli(duplicate, dest, expected)
        self.assertFalse(dest.exists())

    def test_kit_with_and_without_cli_checks_the_unpacked_copy(self):
        files, expected = self.cli_fixture()
        cli = self.directory / 'cli.zip'
        write_archive(cli, {**files, 'SHA256SUMS': manifest(files)})
        source = BytesIO()
        with ZipFile(source, 'w') as tree:
            tree.writestr('tools/book/START.ru.txt', b'start')

        def check_copy(path, version, native):
            self.assertEqual((version, native), ('1.0.0', True))
            self.assertEqual(path.name, 'cli')
            self.assertNotIn(self.directory, path.parents)
            check_manifest(path)
            self.assertIn(b'  cli/SHA256SUMS\n', (path.parent / 'SHA256SUMS').read_bytes())

        for included in (False, True):
            with (self.subTest(cli=included), redirect_stdout(StringIO()),
                  patch.object(windows_kit, 'os', SimpleNamespace(name='nt')),
                  patch.object(windows_kit, 'git', side_effect=[b'abc\n', b'', source.getvalue()]),
                  patch.object(windows_kit, 'compile_kit'), patch.object(windows_kit, 'smoke'),
                  patch.object(windows_kit, 'local_cli_files', return_value=(expected, '1.0.0')) as local,
                  patch.object(windows_kit, 'smoke_cli', side_effect=check_copy) as smoke):
                dest = self.directory / ('full' if included else 'plain')
                windows_kit.build(dest, None, None, None, cli=cli if included else None)
                self.assertEqual(local.call_count, int(included))
                self.assertEqual(smoke.call_count, int(included))
                self.assertEqual((dest / 'cli').exists(), included)
                with ZipFile(dest.with_suffix('.zip')) as z:
                    self.assertEqual('cli/sakust.exe' in z.namelist(), included)
                    if included:
                        self.assertEqual(z.read('cli/SHA256SUMS'), manifest(files))
