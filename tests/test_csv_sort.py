"""A sorted CSV must still be a valid input to the bank reconciliation command."""

import csv
import io
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import NativeCompilerError


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/sort_csv.sak'


class SortCSVTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust csv sort ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.program = compile_source_file(APP)
        cls.exe = build_executable(cls.program, cls.root / 'sort.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.src = self.folder / 'сырьё.csv'
        self.dest = self.folder / 'по ключу.csv'
        self.dest.write_bytes(b'previous')

    def invoke(self, *args, data=b'', code=0, error=None, rows=0, exe=None):
        before = {f: f.read_bytes() for f in self.folder.iterdir() if f.is_file()}
        r = subprocess.run([exe or self.exe, *args], input=data, capture_output=True, cwd=self.folder, timeout=35)
        self.assertEqual(r.returncode, code, r.stderr[:240])
        self.assertEqual(r.stdout, b'' if code else b'{"rows":%d}\n' % rows)
        if code:
            self.assertTrue(r.stderr)
            if error:
                self.assertEqual(r.stderr, error.encode() + b'\n')
        elif exe is None:
            self.assertEqual(r.stderr, b'')
        self.assertEqual({p for p in self.folder.iterdir() if p.is_file()}, set(before))
        for path, original in before.items():
            if code or path != args[1]:
                self.assertEqual(path.read_bytes(), original)
        return r

    def test_exact_values_multiline_bom_and_empty_key_in_place(self):
        self.src.write_bytes(('\ufeffnote,"по,ле"\r\na,2\r\n"b\r\nc",10\r"d""e",2\n'
                              '\ufeffx,\nlast,"007"').encode())
        expected = 'note,"по,ле"\n"\ufeffx",\nlast,007\n"b\r\nc",10\na,2\n"d""e",2\n'.encode()
        for _ in range(2):
            self.invoke(self.src, self.src, 'по,ле', rows=5)
            self.assertEqual(self.src.read_bytes(), expected)

    def test_equal_keys_across_pages_match_python_stable_sort(self):
        rng = random.Random(4417)
        keys = ['', '007', '7', 'A', 'a', 'ё', 'е\u0308', '🐈', 'b\r', 'b\n', 'b\r\n', 'a,1', '"', '\ufeffa', "x'?"]
        rows = [[str(i), rng.choice(keys), f'#{i}\r\n"'] for i in range(8193)]
        stream = io.StringIO(newline='')
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerows([['seq', 'order by', 'detail'], *rows])
        self.invoke('-', self.dest, 'order by', data=stream.getvalue().encode(), rows=len(rows))
        result = list(csv.reader(io.StringIO(self.dest.read_bytes().decode(), newline=''), strict=True))
        self.assertEqual(result[0], ['seq', 'order by', 'detail'])
        self.assertEqual(result[1:], sorted(rows, key=lambda r: r[1].encode()))

    def test_empty_data_and_empty_single_fields_are_preserved(self):
        self.invoke('-', self.dest, 'id', data=b'id')
        self.assertEqual(self.dest.read_bytes(), b'id\n')
        self.invoke('-', self.dest, 'id', data=b'id\rz\r\r""\na', rows=4)
        self.assertEqual(self.dest.read_bytes(), b'id\n""\n""\na\nz\n')

    def test_bad_headers_width_text_and_late_failure_never_publish(self):
        for payload, error in [
            (b'', 'missing CSV header'), (b'ID,x', 'column not found'),
            (b'id,,n', 'record 1: empty column name'), (b'id,x,"x"', 'record 1: duplicate column name'),
            (b'id,id', 'record 1: duplicate column name'),
            (b'id,n\n"x\ny",a\nz', 'record 3: expected 2 fields, got 1'),
            (b'id\ny,z', 'record 2: expected 1 field, got 2'),
            (b'id\ny\n"x', 'record 3: unterminated CSV quote'),
            (b'id\na\xff', 'record 2: CSV record is not valid UTF-8'),
            (b'id\nx\0', 'record 2: CSV record contains a NUL byte'),
            (b'id\n' + b'x' * 65537, 'record 2: CSV record exceeds byte limit'),
            (b'id\n\xef\xbb\xbf' + b'x' * 65532, 'record 2: output record exceeds byte limit'),
            (b'id,n\n' + b'b,1\na,0\n' * 8192 + b'bad', 'record 16386: expected 2 fields, got 1'),
        ]:
            with self.subTest(error=error):
                self.src.write_bytes(payload)
                self.invoke(self.src, self.src, 'id', code=1, error=error)

    def test_exact_limit_survives_paging_of_long_keys(self):
        records = [bytes([i]) * 65536 for i in range(65, 85)]
        self.invoke('-', self.dest, 'id', data=b'id\n' + b'\r\n'.join(reversed(records)), rows=len(records))
        self.assertEqual(self.dest.read_bytes(), b'id\n' + b'\n'.join(records) + b'\n')

    def test_usage_missing_source_and_failed_commit(self):
        for args in [(), ('-', self.dest), ('-', self.dest, '')]:
            self.invoke(*args, code=2, error='usage: sort_csv INPUT|- OUTPUT COLUMN')
        self.invoke(self.src, self.dest, 'id', code=1)
        blocked = self.folder / 'blocked'
        blocked.mkdir()
        self.invoke('-', blocked, 'id', data=b'id\nx', code=1)
        self.assertTrue(blocked.is_dir())
        self.invoke('-', self.folder / 'absent' / 'out', 'id', data=b'id\nx', code=1)

    def test_bank_reconciliation_depends_on_stable_order_for_partial_sums(self):
        check = build_executable(compile_source_file(ROOT / 'examples/reconcile_csv.sak'), self.root / 'check.exe')
        report = self.folder / 'issues.csv'
        self.src.write_bytes(b'id,amount,fee,net\nb,0,0,0\na,92233720368547758.07,0,92233720368547758.07')
        self.invoke(self.src, self.src, 'id', rows=2)
        bank = b'id,net\na,92233720368547758.07\nb,0\na,-0.01\na,0.01'
        self.invoke('-', self.dest, 'id', data=bank, rows=4)
        args = [check, self.src, self.dest, report]
        ok = subprocess.run(args, capture_output=True, timeout=20)
        self.assertEqual((ok.returncode, ok.stdout, ok.stderr),
                         (0, b'{"matched":2,"missing":0,"unexpected":0,"different":0}\n', b''))
        self.invoke('-', self.dest, 'id', data=bank.replace(b'a,-0.01\na,0.01', b'a,0.01\na,-0.01'), rows=4)
        bad = subprocess.run(args, capture_output=True, timeout=20)
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (1, b'', b'bank record 3: amount overflow\n'))
        self.assertEqual(report.read_bytes(), b'id,expected,actual,status\n')

    def test_many_records_can_exceed_the_metered_heap(self):
        source, exe = self.root / 'meter.c', self.root / 'meter.exe'
        prefix = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        source.write_text(prefix + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + self.program.emit_c(), 'ascii')
        self.program.link(source, exe, 'native', ())
        records = [f'{i:05},'.encode() + b'y' * 256 + b'\n' for i in range(8193)]
        data = b'id,n\n' + b''.join(reversed(records))
        self.assertGreater(len(data), 2**21)
        ok = self.invoke('-', self.dest, 'id', data=data, rows=len(records), exe=exe)
        self.assertEqual(self.dest.read_bytes(), b'id,n\n' + b''.join(records))
        bad = self.invoke('-', self.dest, 'id', data=data + b'bad', code=1, exe=exe)
        self.assertRegex(ok.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertRegex(bad.stderr, rb'^record 8195: expected 2 fields, got 1\r?\nheap peak=\d+ live=0\s*$')

    def test_native_only_dependency_is_diagnosed_before_linking(self):
        for target in ('wasm32-wasi', 'linux-x64', 'linux-arm64'):
            with self.subTest(target=target), self.assertRaisesRegex(NativeCompilerError, 'std.sqlite requires a native build'):
                build_executable(self.program, self.folder / 'out', target)
