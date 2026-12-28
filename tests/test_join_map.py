"""Mapped String/Bytes joins keep eager ordering and live initialized slots."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
import std.binary;

func label(n: Int) -> String {
    let s = copy_text(f"!{n}!");
    return slice(s, 1, len(s) - 1);
}
func sep() -> String { print("sep"); return copy_text("/"); }
func glue(xs: Array<Int>) -> String { return join(array_map(xs, label), sep()); }
func binary(xs: Array<Int>) -> Bytes {
    let base = 3;
    return std.binary.join(array_map(xs, n => std.binary.pack_u16le(n + base)), bytes_from([0]));
}
func nested(xs: Array<Int>) -> String {
    return join(array_map(xs, n => join(array_map([1, 2], x => label(n+x)), copy_text("-"))), sep());
}
func filtered(xs: Array<String>) -> String {
    return join(array_map(array_filter(xs, n => n != ""), x => x), "|");
}
func materialized(xs: Array<Int>) -> String {
    var results = array_map(xs, label);
    results[1] = "changed";
    return join(results, "-");
}
func effect(xs: Array<Int>, n: Int) -> String {
    print(n);
    if n == 1 { xs[1] = 7; }
    if n == 7 { reserve(xs, 99); push(xs, 13); }
    if n == 99 { clear(xs); }
    return label(n);
}
func main() {
    if arg_count() != 0 {
        let data = [99, 3, 4];
        print(join(array_map(data, n => effect(data, n)), sep()));
        return;
    }
    var inputs: Array<Int> = [];
    for count in [0, 1, 2, 15, 16, 17, 1000] {
        clear(inputs);
        for i in 0..count { push(inputs, i); }
        let text = glue(inputs);
        let raw = binary(inputs);
        let reference = array_map(inputs, label);
        assert(text == join(reference, "/"), "joined view");
        if count == 0 { assert(len(raw) == 0, "empty"); }
        else { assert(len(raw) == 3 * count - 1, "binary size"); }
        for i in 0..count {
            assert(std.binary.u16le(raw, 3*i) == i+3, "binary value");
            if i > 0 { assert(byte_at(raw, 3*i-1) == 0, "separator"); }
        }
        print(len(text));
    }
    print(nested([1, 2, 3]));
    print(filtered(["", "3", "", "10"]));
    print(materialized([5, 6]));
    let xs = [1, 2, 3];
    print(join(array_map(xs, x => effect(xs, x)), sep()));
    print(len(xs));
}
'''


class JoinMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix='sakust mapped join ')
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        src = cls.root / 'main.sak'
        src.write_text(SOURCE, encoding='utf-8')
        cls.program = compile_source_file(src)
        cls.code = cls.program.emit_c()
        c = cls.root / 'stress.c'
        c.write_text('#define SK_GC_STRESS 1\n' + cls.code, encoding='ascii')
        cls.exe = c.with_suffix('.exe')
        cls.program.link(c, cls.exe, 'native', ())

    def body(self, name):
        return self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]

    def test_private_fixed_size_maps_only(self):
        for name in ('glue', 'binary', 'nested'):
            self.assertEqual(self.body(name).count('sk_join_begin('), 2 if name == 'nested' else 1)
        self.assertNotIn('sk_join_begin(', self.body('materialized'))
        self.assertIn('sk_array_make(', self.body('materialized'))
        self.assertIn('sk_array_push(', self.body('filtered'))
        self.assertNotIn('sk_join_begin(', self.body('filtered'))

    def check_run(self, command):
        result = subprocess.run(command, capture_output=True, timeout=45)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        sizes = ''.join(f'sep\n{len("/".join(map(str, range(n))))}\n' for n in (0, 1, 2, 15, 16, 17, 1000))
        self.assertEqual(result.stdout, (sizes + 'sep\n2-3/3-4/4-5\n3|10\n5-changed\n1\n7\n3\nsep\n1/7/3\n4\n').encode())

    def test_both_storage_paths_preserve_views_aliases_and_evaluation_order(self):
        self.check_run([self.exe])

    def test_invalidated_source_traps_before_separator(self):
        result = subprocess.run([self.exe, 'shrink'], capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stdout), (70, b'99\n'))
        self.assertIn(b'Array index out of bounds', result.stderr)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_portable_joins(self):
        wasm = build_executable(self.program, self.root / 'join.wasm', 'wasm32-wasi')
        self.check_run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])
