"""Reconcile ordered settlement and bank streams against independent keyed totals."""

import csv
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/reconcile_csv.sak'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
LEFT = b'id,amount,fee,net\n'
RIGHT = b'id,net\n'
REPORT = b'id,expected,actual,status\n'


class ReconciliationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust reconcile ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.exe = build_executable(compile_source_file(APP), cls.root / 'check.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.left, self.right, self.dest = [self.folder / p for p in ('касса.csv', 'bank.csv', 'diff.csv')]
        self.dest.write_bytes(b'old')

    def run_files(self, left, right, *, code=0, error=None, target=None):
        self.left.write_bytes(left)
        self.right.write_bytes(right)
        dest = target or self.dest
        before = {p: p.read_bytes() for p in self.folder.iterdir() if p.is_file()}
        p = subprocess.run([self.exe, self.left, self.right, dest], capture_output=True, timeout=20)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertEqual({f for f in self.folder.iterdir() if f.is_file()}, set(before))
        for f in before:
            if f != dest or code == 1:
                self.assertEqual(f.read_bytes(), before[f])
        if code == 1:
            self.assertEqual(p.stdout, b'')
            self.assertTrue(p.stderr)
            if error:
                self.assertEqual(p.stderr, error.encode() + b'\n')
        else:
            self.assertEqual(p.stderr, b'')
            return json.loads(p.stdout)

    def test_split_refund_zero_absence_and_tail_in_place(self):
        left = b'\xef\xbb\xbfid,amount,fee,net\r\n007,1.20,0.02,1.18\r\n007,-0.40,0,-0.4\n10,0,0,0\n2,2,0,2'
        right = RIGHT + b'007,0.7\r007,0.08\r2,2.01\r7,-0.00'
        result = self.run_files(left, right, code=3, target=self.left)
        self.assertEqual(result, dict(matched=1, missing=1, unexpected=1, different=1))
        self.assertEqual(self.left.read_bytes(), REPORT + b'10,0.00,,missing\n2,2.00,2.01,different\n7,,0.00,unexpected\n')

    def test_headers_only_and_maximum_gap(self):
        self.assertEqual(self.run_files(LEFT, RIGHT), dict(matched=0, missing=0, unexpected=0, different=0))
        self.assertEqual(self.dest.read_bytes(), REPORT)
        self.run_files(LEFT + b'a,-92233720368547758.08,0,-92233720368547758.08',
                       RIGHT + b'a,92233720368547758.07', code=3)
        self.assertEqual(self.dest.read_bytes(), REPORT + b'a,-92233720368547758.08,92233720368547758.07,different\n')

    def test_quotes_multiline_and_non_ascii_order(self):
        key = '"ё,\r\n""чай"""'.encode()
        prefix = 'е'.encode()
        self.run_files(LEFT + prefix + b',-1,0,-1\n' + key + b',0,0,0', RIGHT + key + b',1.20', code=3)
        self.assertEqual(self.dest.read_bytes(), REPORT + prefix + b',-1.00,,missing\n' + key + b',0.00,1.20,different\n')

    def test_late_corruption_or_wrong_order_cancels_previous_differences(self):
        a = LEFT + b'a,1,0,1\nc,0,0,0\n'
        b = RIGHT + b'b,0\nd,4\n'
        for left, right, error in [
            (b'', b, 'settled record 1: expected id,amount,fee,net'), (a, LEFT, 'bank record 1: expected id,net'),
            (a + b'b,0,0,0', b, 'settled record 4: id out of order'),
            (a, b + b'b,1', 'bank record 4: id out of order'),
            (a + b'x,1,0,0', b, 'settled record 4: amount does not equal fee + net'),
            (a + b'x,2,1.001,1', b, 'settled record 4: invalid amount'),
            (a + b'x,1,92233720368547758.07,1', b, 'settled record 4: amount overflow'),
            (a + b'x,1,2', b, 'settled record 4: expected four fields'),
            (a, b + b'x,1,2', 'bank record 4: expected two fields'),
            (a, b + b',0', 'bank record 4: empty id'), (a, b + b'x,1e2', 'bank record 4: invalid amount'),
            (a, b + b'"x\ny",0\n"z', 'bank record 5: unterminated CSV quote'),
            (a, b + b'd,92233720368547758.07', 'bank record 4: amount overflow'),
            (a + b'x,-92233720368547758.08,0,-92233720368547758.08\nx,-0.01,0,-0.01', b,
             'settled record 5: amount overflow'),
            (a, b + b'x' * 65535 + b',0', 'bank record 4: CSV record exceeds byte limit'),
            (a + b'x' * 65531 + b',0,0,0', b, 'settled record 4: CSV record exceeds byte limit'),
        ]:
            with self.subTest(error=error):
                self.run_files(left, right, code=1, error=error)
        self.run_files(a, b + b'\xff,1', code=1, target=self.right)
        self.run_files(a, b + b'x' * 65534 + b',0', code=3)
        self.assertTrue(self.dest.read_bytes().endswith(b'x' * 65534 + b',,0.00,unexpected\n'))

    def test_empty_side_huge_group_and_last_bad_row(self):
        data = RIGHT + b'a,0.01\n' * 65536
        self.run_files(LEFT, data, code=3)
        self.assertEqual(self.dest.read_bytes(), REPORT + b'a,,655.36,unexpected\n')
        self.run_files(LEFT, data + b'z,0.001', code=1, error='bank record 65538: invalid amount')
        self.run_files(LEFT + b'a,655.36,0,655.36', data)
        self.assertEqual(self.dest.read_bytes(), REPORT)

    def test_dictionary_reference_on_uneven_groups(self):
        rng = random.Random(7206)
        tables = [io.StringIO(), io.StringIO()]
        writers = [csv.writer(t) for t in tables]
        totals = [{}, {}]
        for i in range(4096):
            key = f'{i:05},«x»'
            for side in [0, 1]:
                for _ in range(rng.randrange(5)):
                    net = Decimal(rng.randint(-99, 99)).scaleb(-2)
                    totals[side][key] = totals[side].get(key, 0) + net
                    writers[side].writerow([key, net] if side else [key, net + 1, 1, net])
        counts = dict(matched=0, missing=0, unexpected=0, different=0)
        expected = io.StringIO()
        writer = csv.writer(expected, lineterminator='\n')
        for key in sorted(totals[0].keys() | totals[1].keys()):
            x, y = (t.get(key) for t in totals)
            status = 'unexpected' if x is None else 'missing' if y is None else 'different' if x != y else 'matched'
            counts[status] += 1
            if status != 'matched':
                writer.writerow([key, x, y, status])
        self.assertEqual(self.run_files(LEFT + tables[0].getvalue().encode(), RIGHT + tables[1].getvalue().encode(), code=3), counts)
        self.assertEqual(self.dest.read_bytes(), REPORT + expected.getvalue().encode())

    def test_usage_input_open_and_commit_failure(self):
        self.left.write_bytes(LEFT)
        for args, code in [([], 2), ([self.left, self.right, self.dest], 1), ([self.right, self.left, self.dest], 1)]:
            run = subprocess.run([self.exe, *args], capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout, self.dest.read_bytes()), (code, b'', b'old'))
            self.assertTrue(run.stderr)
            self.assertEqual(set(self.folder.iterdir()), {self.left, self.dest})
        directory = self.folder / 'target'
        directory.mkdir()
        self.run_files(LEFT, RIGHT, code=1, target=directory)
        self.assertTrue(directory.is_dir())

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_difference_then_rollback(self):
        wasm = build_executable(compile_source_file(APP), self.root / 'reconcile.wasm', 'wasm32-wasi')
        self.left.write_bytes(LEFT + b'x,1,0,1')
        for row, code in [(b'x,0', 3), (b'x,1\na,1', 1)]:
            self.right.write_bytes(RIGHT + row)
            run = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm,
                                  *('/data/' + f.name for f in (self.left, self.right, self.dest))],
                                 cwd=self.folder, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(self.dest.read_bytes(), REPORT + b'x,1.00,0.00,different\n')
