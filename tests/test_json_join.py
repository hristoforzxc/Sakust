"""Combining quoted fields must preserve the observable behavior of join."""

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
PROGRAM = r'''
    import std.json;
    func value(n: Int, s: String) -> String {
        print(n);
        var t = "";
        for i in 0..5 { t = f"!{s}{i}"; }
        return slice(t, 1, len(t)-1);
    }
    func join_fields(s: String) -> String {
        return join([std.json.quote(value(1, s)), "", str(-9223372036854775808),
                     std.json.quote(str(58)), str(1.25), str(false), value(2, "🚴"),
                     std.json.quote(value(3, s))], value(4, "#"));
    }
    func main() {
        while true {
            let row = try_read_line();
            if row.done { break; }
            assert(row.ok, row.error);
            let result = join_fields(row.value);
            print(result);
        }
    }
'''


class JsonJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust quoted join ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / 'join.sak'
        cls.source.write_text(PROGRAM, encoding='utf-8')
        cls.app = compile_source_file(cls.source)
        cls.exe = build_executable(cls.app, cls.root / 'join.exe')

    def run_code(self, cmd, raw):
        r = subprocess.run(cmd, cwd=self.root, input=raw, capture_output=True, timeout=40)
        self.assertEqual((r.returncode, r.stderr), (0, b''))
        return r.stdout

    def test_order_nested_calls_escape_widths_slices_and_gc(self):
        chars = ''.join(chr(i) for i in range(1, 128) if i not in (10, 13)) + '🥥🚴Привет漢字'
        rng = random.Random(832)
        data = ['', 'a', '\\' * 700, '"', '🥥🚴\t', chars, *(''.join(rng.choices(chars, k=n)) for n in range(60))]
        raw = ''.join(s + '\n' for s in data).encode()
        def expected(s):
            quoted = json.dumps(s, ensure_ascii=False)
            return f'1\n2\n3\n4\n{quoted}##-9223372036854775808#"58"#1.25#false#🚴#{quoted}\n'
        want = ''.join(expected(s) for s in data).encode()
        code = self.app.emit_c()
        self.assertIn('return sk_json_join(', code)
        self.assertEqual(self.run_code([self.exe], raw), want)
        c = self.root / 'stress.c'
        c.write_text('#define SK_GC_STRESS 1\n#define SK_JSON_SCALAR 1\n' + code, 'ascii')
        exe = c.with_suffix('.exe')
        self.app.link(c, exe, 'native', ())
        self.assertEqual(self.run_code([exe], raw), want)

    def test_reference_join_and_fallback_for_wider_arrays(self):
        for n in (1, 2, 15, 16, 17):
            with self.subTest(n=n):
                parts = ','.join(f'std.json.quote(str({i}))' for i in range(n))
                src = self.root / f'case{n}.sak'
                src.write_text('import std.json; func main() { print(join([' + parts + '], "|")); }', 'ascii')
                app = compile_source_file(src)
                code = app.emit_c()
                self.assertEqual('sk_json_join(sk_tmp_' in code, 2 <= n <= 16)
                exe = build_executable(app, src.with_suffix('.exe'))
                want = '|'.join(json.dumps(str(i)) for i in range(n)) + '\n'
                self.assertEqual(self.run_code([exe], b''), want.encode())

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_escaped_output_is_identical(self):
        wasm = build_executable(self.app, self.root / 'join.wasm', target='wasm32-wasi')
        raw = ('🌿\t"\\\n' * 30).encode()
        self.assertEqual(self.run_code(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], raw),
                         self.run_code([self.exe], raw))
