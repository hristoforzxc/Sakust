import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'main.sak'

    def cli(self, *args):
        return subprocess.run([sys.executable, '-m', 'sakust', 'check', self.path, *args],
                              cwd=Path(__file__).resolve().parents[1], capture_output=True,
                              timeout=10, env={**os.environ, 'PYTHONUTF8': '1'})

    def test_text_points_at_the_bad_argument_in_an_imported_file(self):
        self.path.write_text('import calc; func main() {}', encoding='utf-8')
        line = '\tprint("ёж"); to_int(123);'
        (self.root / 'calc.sak').write_bytes(('func f() {\r\n' + line + '\r\n}').encode())
        result = self.cli()
        self.assertEqual((result.returncode, result.stdout), (1, b''))
        diagnostic = result.stderr.decode().splitlines()
        self.assertIn(f'calc.sak:2:{line.index("123") + 1}: error:', diagnostic[0])
        self.assertIn('expected Float, found Int', diagnostic[0])
        self.assertEqual(diagnostic[1], line.expandtabs(4))
        self.assertEqual(diagnostic[2], ' ' * line.expandtabs(4).index('123') + '^^^')

    def test_json_is_one_document_with_half_open_unicode_coordinates(self):
        line = 'func main() { print("🙂"); print(bad); }'
        self.path.write_text(line, encoding='utf-8')
        result = self.cli('--json')
        self.assertEqual((result.returncode, result.stderr), (1, b''))
        error, = json.loads(result.stdout)['diagnostics']
        self.assertEqual(Path(error['path']), self.path)
        col = line.index('bad') + 1
        self.assertEqual((error['start'], error['end']), ([1, col], [1, col + 3]))
        self.assertIn("unknown variable 'bad'", error['message'])
        self.path.write_text('func main() {\n', encoding='utf-8')
        result = self.cli('--json')
        self.assertEqual(result.returncode, 1)
        error, = json.loads(result.stdout)['diagnostics']
        self.assertEqual((error['start'], error['end']), ([2, 1], [2, 1]))

    def test_json_distinguishes_invalid_input_from_a_clean_check(self):
        for data in [None, b'\xff', b'func main() {}']:
            if data is not None:
                self.path.write_bytes(data)
            result = self.cli('--json')
            good = data == b'func main() {}'
            self.assertEqual((result.returncode, result.stderr), (0 if good else 1, b''))
            doc = json.loads(result.stdout)
            self.assertIs(doc['ok'], good)
            if good:
                self.assertEqual(doc['diagnostics'], [])
            else:
                error, = doc['diagnostics']
                self.assertTrue(error['message'])
                self.assertIsNone(error['start'])
                self.assertIsNone(error['end'])
