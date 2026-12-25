"""Exercise select_csv across the native CLI, metered runtime and WASI."""

import csv
import io
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/select_csv.sak'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
BOM = b'\xef\xbb\xbf'
USAGE = 'usage: select_csv INPUT|- OUTPUT COLUMN [COLUMN ...]'


class SelectCSVTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust select CSV ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.program = compile_source_file(APP)
        cls.exe = build_executable(cls.program, cls.root / 'select.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.src = self.folder / 'экспорт 1.csv'
        self.dest = self.folder / 'выборка.csv'
        self.dest.write_bytes(b'old report')

    def invoke(self, *args, data=b'', rows=0, code=0, error='', meter=None):
        before = {p: p.read_bytes() if p.is_file() else None for p in self.folder.iterdir()}
        run = subprocess.run([meter or self.exe, *args], cwd=self.folder, input=data,
                             capture_output=True, timeout=40)
        self.assertEqual(run.returncode, code, run.stderr[:200])
        summary = b'{"rows":%d,"columns":%d}\n' % (rows, len(args) - 2)
        self.assertEqual(run.stdout, b'' if code else summary)
        expected = (error + '\n').encode() if error else b''
        if meter:
            self.assertTrue(run.stderr.startswith(expected), run.stderr)
            self.assertRegex(run.stderr[len(expected):], rb'^heap peak=[1-9]\d* live=0\s*$')
        else:
            self.assertEqual(run.stderr, expected)
        # Neither rollback nor successful replacement may leave a staging file.
        files = set(before) if code else set(before) | {args[1]}
        self.assertEqual(set(self.folder.iterdir()), files)
        for path, original in before.items():
            if original is None:
                self.assertTrue(path.is_dir())
            elif code or path != args[1]:
                self.assertEqual(path.read_bytes(), original)

    def test_unicode_exact_names_quotes_line_endings_and_in_place(self):
        self.src.write_bytes(('\ufeff"и,мя",drop,е\u0308,ё,ID,id, note \r\n'
                              '"he said ""hi""",-,007,7,1.20,000,"x\r\ny"\r'
                              '"",-,+3,-0,1e20,0,\ufeffdata').encode())
        columns = (' note ', 'ё', 'е\u0308', 'id', 'ID', 'и,мя')
        want = (' note ,ё,е\u0308,id,ID,"и,мя"\n'
                '"x\r\ny",7,007,000,1.20,"he said ""hi"""\n'
                '"\ufeffdata",-0,+3,0,1e20,\n').encode()
        for _ in range(2):
            self.invoke(self.src, self.src, *columns, rows=2)
            self.assertEqual(self.src.read_bytes(), want)

    def test_header_only_blank_data_and_bom_in_selected_header(self):
        self.dest.unlink()
        self.invoke('-', self.dest, '\ufeffid', data='omit,\ufeffid'.encode())
        self.assertEqual(self.dest.read_bytes(), '"\ufeffid"\n'.encode())
        self.invoke('-', self.dest, 'n', data=b'n\r\n\r""\n0\n', rows=3)
        self.assertEqual(self.dest.read_bytes(), b'n\n""\n""\n0\n')
        self.invoke('-', self.dest, 'n', data=b'x,n\na,\nb,""', rows=2)
        self.assertEqual(self.dest.read_bytes(), b'n\n""\n""\n')

    def test_random_selections_match_python_csv(self):
        rng = random.Random(4631)
        names = ['id', 's,n', '"label"', '☕', 'line\nbreak', 'X', 'x', ' b ']
        tokens = ['', '001', 'false', '"', 'x,y', 'ёж', '🦉', 'a\r', '\nb', '\r\n', '\ufeffx', '=2+3', ' ']
        for quoting in (csv.QUOTE_MINIMAL, csv.QUOTE_ALL):
            for width in (1, 2, 4, len(names)):
                header = names[:width]
                records = [[rng.choice(tokens) for _ in header] for _ in range(513)]
                stream = io.StringIO(newline='')
                csv.writer(stream, quoting=quoting).writerows([header, *records])
                for count in sorted({1, max(1, width - 1), width}):
                    selected = rng.sample(header, count)
                    with self.subTest(quoting=quoting, columns=selected):
                        self.invoke('-', self.dest, *selected, data=stream.getvalue().encode(), rows=len(records))
                        actual = list(csv.reader(io.StringIO(self.dest.read_bytes().decode(), newline=''), strict=True))
                        expected = [[record[header.index(name)] for name in selected] for record in records]
                        self.assertEqual(actual, [selected, *expected])

    def test_header_validation_includes_unselected_columns_and_quotes_diagnostics(self):
        for data, column, error in [
            (b'', 'id', 'missing CSV header'), (BOM, 'id', 'missing CSV header'),
            (b'id,', 'id', 'record 1: empty column name'),
            (b'id,extra,"extra"', 'id', 'record 1: duplicate column "extra"'),
            (b'id,"x\ny","x\ny"', 'id', 'record 1: duplicate column "x\\ny"'),
            (b'Id,ID', 'id', 'column not found: "id"'),
            (b'id', 'absent"name', 'column not found: "absent\\"name"'),
            (b'id,"x', 'id', 'record 1: unterminated CSV quote'),
        ]:
            with self.subTest(data=data):
                self.invoke('-', self.dest, column, data=data, code=1, error=error)

    def test_late_error_in_discarded_column_leaves_source_and_full_report_untouched(self):
        prefix = b'id,x\n' + b'7,"x\r\ny"\n' * 4096
        for last, reason in [
            (b'8', 'expected 2 fields, got 1'), (b'8,x,y', 'expected 2 fields, got 3'),
            (b'8,"abc', 'unterminated CSV quote'), (b'8,a"b', 'unexpected quote in CSV field'),
            (b'8,\xff', 'CSV record is not valid UTF-8'), (b'8,\x00', 'CSV record contains a NUL byte'),
            (b'8,' + b'x' * 65535, 'CSV record exceeds byte limit'),
        ]:
            with self.subTest(reason=reason):
                self.src.write_bytes(prefix + last)
                self.invoke(self.src, self.src, 'id', code=1, error='record 4098: ' + reason)
        self.invoke('-', self.dest, 'id', data=b'id\n1,2', code=1, error='record 2: expected 1 field, got 2')

    def test_input_and_reencoded_output_have_separate_byte_limits(self):
        exact = 'ё'.encode() * 32768
        self.invoke('-', self.dest, 'x', data=b'x\n' + exact + b'\r\n', rows=1)
        self.assertEqual(self.dest.read_bytes(), b'x\n' + exact + b'\n')
        self.invoke('-', self.dest, 'x', data=b'x\n' + exact + b'1', code=1,
                    error='record 2: CSV record exceeds byte limit')
        # A leading U+FEFF gains two quotes after its column moves to the front.
        row = b',' + BOM + b'a' * (65536 - 2 - len(BOM) - 1)
        self.invoke('-', self.dest, 'x', 'y', data=b'y,x\n' + row, rows=1)
        self.assertEqual(self.dest.read_bytes(), b'x,y\n"' + row[1:] + b'",\n')
        self.invoke('-', self.dest, 'x', 'y', data=b'y,x\n' + row + b'1', code=1,
                    error='record 2: output record exceeds byte limit')
        self.invoke('-', self.dest, 'id', data=BOM + b'id,' + b'x' * 65531, code=1,
                    error='record 1: CSV record exceeds byte limit')

    def test_invalid_arguments_are_rejected_before_opening_any_file(self):
        for args in [(), ('-',), ('-', self.dest), ('-', self.dest, 'id', ''), ('', self.dest, 'x'), ('-', '', 'x')]:
            with self.subTest(args=args):
                self.invoke(*args, code=2, error=USAGE)
        self.invoke(self.src, self.dest, 'id', 'x', 'id', code=2, error='duplicate requested column: "id"')

    def test_missing_input_or_impossible_destination_never_publishes(self):
        self.invoke(self.src, self.dest, 'id', code=1, error='could not open file for reading')
        self.invoke('-', self.folder / 'missing' / 'x', 'id', data=b'id', code=1,
                    error='could not create temporary file beside destination')
        blocked = self.folder / 'blocked'
        blocked.mkdir()
        self.invoke('-', blocked, 'id', data=b'id\n1', code=1, error='could not replace destination file')

    def test_metered_heap_under_gc_stress_with_late_rollback(self):
        source, meter = self.root / 'meter.c', self.root / 'meter.exe'
        prefix = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        source.write_text(prefix + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + self.program.emit_c(), 'ascii')
        self.program.link(source, meter, 'native', ())
        data = b'id,note,extra\n' + (b'007,"a""b",' + b'y' * 256 + b'\n') * 8193
        self.assertGreater(len(data), 2**21)
        self.invoke('-', self.dest, 'note', 'id', data=data, rows=8193, meter=meter)
        self.assertEqual(self.dest.read_bytes(), b'note,id\n' + b'"a""b",007\n' * 8193)
        self.invoke('-', self.dest, 'note', 'id', data=data + b'bad', code=1, meter=meter,
                    error='record 8195: expected 3 fields, got 1')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_reorders_in_place_and_rolls_back(self):
        wasm = build_executable(self.program, self.root / 'select.wasm', 'wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/in.csv', '/data/in.csv', 'n', 'id']
        src = self.folder / 'in.csv'
        data = b'id,x,n\r\n007,true,"ab\r\ncd"\n'
        for suffix, code in [(b'bad', 1), (b'', 0)]:
            src.write_bytes(data + suffix)
            before = set(self.folder.iterdir())
            run = subprocess.run(cmd, cwd=self.folder, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(run.stdout, b'' if code else b'{"rows":1,"columns":2}\n')
            self.assertEqual(run.stderr, b'record 3: expected 3 fields, got 1\n' if code else b'')
            self.assertEqual(src.read_bytes(), data + suffix if code else b'n,id\n"ab\r\ncd",007\n')
            self.assertEqual(set(self.folder.iterdir()), before)
