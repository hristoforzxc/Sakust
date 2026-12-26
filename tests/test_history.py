"""Check the standalone history reader independently from the timing harness."""

import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
SOURCE = ROOT / 'examples/history_scan.sak'


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust history ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.path = cls.folder / 'архив 🗃.tsv'
        cls.app = compile_source_file(SOURCE)
        cls.exe = build_executable(cls.app, cls.folder / 'scan.exe')
        cls.scalar = cls.folder / 'scalar.exe'
        src = cls.folder / 'scan.c'
        src.write_text('#define SK_GC_STRESS 1\n#define SK_FS_SCALAR 1\n#define SK_SEARCH_SCALAR 1\n'
                       + cls.app.emit_c(), 'ascii')
        cls.app.link(src, cls.scalar, 'native', ())

    def run_cli(self, args, expected, *, code=0, error=b''):
        r = subprocess.run(args, cwd=self.folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr, r.stdout), (code, error, expected))

    def test_randomized_delimiters_unicode_and_retained_match(self):
        rng = random.Random(39127)
        rows = [(9223372036854775807, 1, 1, 'saved 🫖')]
        choices = ('', '咖啡', 'x' * 106, 'чай\tс мятой', '茶 🍵', 'together', 'unread', 'a' * 70 + 'b')
        rows.extend((rng.randrange(1, 100), i, rng.randrange(2), rng.choice(choices)) for i in range(2, 6604))
        data = b''.join(f'{chat}\t{i}\t{flag}\t{body}'.encode() +
                        (rng.choice([b'\r\n', b'\n', b'\r']) if i < len(rows) else b'')
                        for chat, i, flag, body in rows)
        self.path.write_bytes(data)
        for query in ['🫖', 'й\tс', '🍵', 'a' * 48 + 'b', 'a' * 49 + 'c', '', 'missing']:
            found = [row for row in rows if query in row[3]]
            answer = f'{len(rows)}\t{sum(r[2] for r in rows)}\t{len(found)}\t{sum(r[2] for r in found)}\n'
            if found:
                chat, i, _, body = found[-1]
                answer += f'{chat}\t{i}\t{body}\n'
            for exe in (self.exe, self.scalar):
                with self.subTest(exe=exe, query=query):
                    self.run_cli([exe, self.path, query], answer.encode())
        self.assertEqual(self.path.read_bytes(), data)

    def test_errors_have_a_line_number_and_no_partial_output(self):
        bad_fields = b'expected chat, id, unread and text'
        bad_values = b'expected positive IDs and unread 0 or 1'
        bad_decimal = b'expected two signed decimal fields followed by tabs'
        for tail, why in [(b'bad', bad_decimal), (b'1\t2\t0', bad_fields), (b'0\t2\t1\t', bad_values),
                          (b'1\t9223372036854775808\t1\t', bad_decimal), (b'1\t2\t2\t', bad_values),
                          (b'3\t4\t1\t\xff', b'input line is not valid UTF-8'),
                          (b'3\t4\t1\t\0', b'input line contains a NUL byte'),
                          (b'1\t2\t1\t' + b'a' * 1048571, b'line exceeds byte limit')]:
            self.path.write_bytes(b'1\t1\t1\tvalid\r\n' + tail)
            self.run_cli([self.exe, self.path, 'valid'], b'', code=1, error=b'line 2: ' + why + b'\n')
        self.path.write_bytes(b'')
        self.run_cli([self.exe, self.path, ''], b'0\t0\t0\t0\n')
        self.run_cli([self.exe], b'', code=2, error=b'usage: history_scan HISTORY.tsv QUERY\n')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_history_retains_first_match_across_many_blocks(self):
        wasm = build_executable(self.app, self.folder / 'scan.wasm', 'wasm32-wasi')
        self.path.write_bytes('7\t9\t1\tчай 🍵\r\n'.encode() + b'3\t1\t0\tdata\n' * 61000)
        self.run_cli(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/' + self.path.name, 'чай'],
                     '61001\t1\t1\t1\n7\t9\tчай 🍵\n'.encode())
