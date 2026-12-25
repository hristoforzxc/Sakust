"""Local coding exercises use the real native compiler and a user-selected source."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sakust.formatter import format_source
from sakust.source import SourceFile
from tools.check_practice import Case, EXERCISES, difference


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / 'tools/check_practice.py'
LAB = ROOT / 'site/lab'
ANSWERS = LAB / 'answers'


class PracticeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust practice ')
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / 'моя работа.sak'

    def cli(self, *args, code=0):
        before = {p: p.read_bytes() for p in self.folder.iterdir() if p.is_file()}
        env = dict(os.environ, TEMP=str(self.folder), TMP=str(self.folder), TMPDIR=str(self.folder))
        run = subprocess.run([sys.executable, '-I', '-X', 'utf8', CHECK, *args], cwd=self.folder,
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=60, env=env)
        out = run.stdout.decode().replace('\r\n', '\n')
        err = run.stderr.decode().replace('\r\n', '\n')
        self.assertEqual(run.returncode, code, (out, err))
        self.assertNotIn('Traceback', err)
        self.assertEqual(set(self.folder.iterdir()), set(before))
        for path, original in before.items():
            self.assertEqual(path.read_bytes(), original)
        if code == 2:
            self.assertTrue(err)
            return err
        self.assertFalse(err)
        return out

    def test_list_and_show_cover_the_five_starters_and_their_cases(self):
        names = {'cart', 'words', 'threshold', 'records', 'release'}
        self.assertEqual(set(EXERCISES), names)
        for folder in (LAB, ANSWERS):
            self.assertEqual({p.stem for p in folder.glob('*.sak')}, names)
        listing = self.cli('--list')
        self.assertEqual([line.split()[0] for line in listing.splitlines()], list(EXERCISES))
        for name, exercise in EXERCISES.items():
            text = self.cli('--show', name)
            self.assertIn(f'site/lab/{name}.sak', text)
            self.assertIn(exercise.title, text)
            self.assertEqual(text.count('   stdin '), len(exercise.cases))
            self.assertTrue(any(case.result is None for case in exercise.cases))
            self.assertTrue(any(case.result is not None for case in exercise.cases))

    def test_bad_invocations_do_not_build_anything(self):
        self.source.write_text('invalid syntax', encoding='utf-8')
        for args in [(), ('cart',), ('other', self.source), ('cart', 'missing.sak'), ('cart', CHECK),
                     ('cart', self.folder), ('--list', 'cart', self.source), ('--show', 'cart', 'cart', self.source)]:
            with self.subTest(args=args):
                self.assertNotIn('invalid syntax', self.cli(*args, code=2))

    def test_reference_programs_pass_and_original_programs_fail(self):
        for name, exercise in EXERCISES.items():
            with self.subTest(task=name):
                answer = ANSWERS / f'{name}.sak'
                text = answer.read_text('utf-8')
                self.assertEqual(format_source(SourceFile(str(answer), text)), text)
                self.source.write_bytes(answer.read_bytes())
                count = len(exercise.cases)
                self.assertIn(f'Пройдено {count} из {count}', self.cli(name, self.source.name))
                failed = self.cli(name, LAB / answer.name, code=1)
                self.assertIn('Не пройдена проверка 1', failed)
                self.assertIn('Ожидалось', failed)
                self.assertIn('Получено', failed)
                self.assertIn(exercise.hint, failed)

    def test_bad_source_shows_diagnostic(self):
        self.source.write_text('func main() { print(7) }', encoding='utf-8')
        error = self.cli('cart', self.source, code=2)
        self.assertIn(self.source.name + ':1:', error)
        self.assertIn('print(7)', error)

    def test_endless_programs_are_stopped_and_cleaned_up(self):
        for loop, message in [('while true {}', 'Лимит'), ('while true { print("123456789"); }', 'stdout превысил'),
                              ('while true { eprint("123456789"); }', 'stderr превысил')]:
            with self.subTest(loop=loop):
                self.source.write_text('func main() { ' + loop + ' }', encoding='utf-8')
                self.assertIn(message, self.cli('cart', self.source, code=1))

    def test_strict_output_channels_line_numbers_and_record_numbers(self):
        ok = Case('Two lines', '', 'a\nb')
        self.assertFalse(difference(ok, 0, 'a\nb\n', ''))
        self.assertIn('строке 2, столбец 2', difference(ok, 0, 'a\nb', ''))
        self.assertIn('строке 2, столбец 1', difference(ok, 0, 'a\nB\n', ''))
        self.assertIn('строке 3, столбец 1', difference(ok, 0, 'a\nb\n\n', ''))
        self.assertIn('stderr', difference(ok, 0, 'a\nb\n', 'debug'))
        bad = Case('Bad CSV', '', record=2)
        self.assertFalse(difference(bad, 1, '', 'Запись 2. Нет номера.\n'))
        for code, out, err in [(0, '', 'Запись 2. Нет номера.'), (1, '[]', 'Запись 2. Нет номера.'),
                               (1, '', '  '), (1, '', 'Запись 2. \n'), (1, '', 'Запись 20. Нет номера.')]:
            self.assertTrue(difference(bad, code, out, err))
