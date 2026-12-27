"""Bounds proofs must survive scope changes without relying on a stale length."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')

PROVEN = '''
struct Pair { n: Int; valid: Bool; }
func guarded(xs: Array<Int>, j: Int) -> Int {
    let count = len(xs);
    if j < 0 || j >= count { return -1; }
    xs[j] = xs[j] + 1;
    return xs[j];
}
func count_pairs(n: Int, i: Int) -> Int {
    var xs = array_filled(n, Pair { n: 2, valid: false });
    if i >= 0 && i < n {
        xs[i] = Pair { n: 5, valid: true };
        return xs[i].n;
    }
    return -1;
}
func copy(xs: Array<Int>, ys: Array<Int>) {
    for i in 0..min(len(xs), len(ys)) { xs[i] = ys[i]; }
    for k, v in xs { print(xs[k] + v); }
}
func literal(i: Int) -> Int {
    var xs = [1, 2, 3];
    reserve(xs, 100);
    if 0 <= i && i < 3 { return xs[i]; }
    return xs[2];
}
func get<T>(xs: Array<T>, i: Int, fallback: T) -> T {
    if i >= len(xs) || i < 0 { return fallback; }
    return xs[i];
}
func main() {
    var xs = [1, 2, 3, 4];
    print(guarded(xs, 1)); print(guarded(xs, -1)); print(guarded(xs, 4));
    print(count_pairs(3, 2)); print(count_pairs(0, 0));
    copy(xs, [10, 20]);
    print(literal(-1)); print(literal(1));
    print(get(xs, 2, 0)); print(get(["hello"], 0, "oops"));
    print(get(["hello"], -1, "absent"));
}
'''

PROBES = '''
struct Alias { rows: Array<Int>; }
func shorten(a: Array<Int>) -> Int { clear(a); print(41); return 7; }
func aliased(a: Array<Int>, b: Array<Int>) {
    for i in 0..len(a) { clear(b); print(a[i]); }
}
func test(mode: String, n: Int) {
    var a = [1, 2, 3];
    if mode == "mutate" { var i = 0; if i >= 0 && i < len(a) { i = n; print(a[i]); } }
    if mode == "alias" { var b = a; let k = len(a); clear(b); for i in 0..k { print(a[i]); } }
    if mode == "arg" { aliased(a, a); }
    if mode == "defer" { let k = len(a); { defer clear(a); } for i in 0..k { print(a[i]); } }
    if mode == "rhs" { a[2] = shorten(a); }
    if mode == "loop" { for v in a { clear(a); } }
    if mode == "assign" { for i in 0..len(a) { a = []; print(a[i]); } }
    if mode == "pop" { for i in 0..len(a) { if i == 2 { pop(a); print(a[i]); } } }
    if mode == "take" { var bytes: Array<U8> = [0]; let b = take_bytes(bytes); print(bytes[0]); }
    if mode == "field" { let obj = Alias { rows: a }; var rows = obj.rows; clear(rows); print(a[0]); }
    if mode == "lambda" { print(array_map([1], x => shorten(a))[0]); print(a[0]); }
    if mode == "rebind" { var b = [0]; let k = len(b); b = []; for i in 0..k { print(b[i]); } }
}
func scopes(mode: String, n: Int) {
    var a = array_filled(n, 17);
    let k = len(a);
    if mode == "array" { let a: Array<Int> = []; for i in 0..k { print(a[i]); } }
    if mode == "upper" { let k = n + 1; for i in n..k { print(a[i]); } }
    if mode == "length" { let n = k + 1; for i in k..n { print(a[i]); } }
    if mode == "index" { for i in 0..len(a) { let i = n; print(a[i]); } }
    if mode == "negative" { for i in -1..len(a) { print(a[i]); } }
    if mode == "incomplete" { let i = -1; if i < len(a) { print(a[i]); } }
    if mode == "inclusive" { if n >= 0 && n <= len(a) { print(a[n]); } }
    if mode == "outside" { if n >= 0 && n < len(a) { print(a[n]); } print(a[n]); }
    if mode == "other" { let b: Array<Int> = []; for i in 0..len(a) { print(b[i]); } }
}
func main() { let mode = arg_at(0); test(mode, 3); scopes(mode, 3); }
'''


class ArrayBoundsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust bounds ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def program(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, 'utf-8')
        return compile_source_file(path)

    def build_pair(self, text):
        program = self.program(text)
        baseline = self.root / 'base.c'
        with patch('sakust.codegen.proven_operations', return_value=set()):
            baseline.write_text(program.emit_c(), 'ascii')
        base = self.root / 'base.exe'
        program.link(baseline, base, 'native', ())
        return base, build_executable(program, self.root / 'fast.exe')

    def test_optimized_reads_and_stores(self):
        base, fast = self.build_pair(PROVEN)
        output = subprocess.check_output([fast], timeout=20)
        self.assertEqual(output, subprocess.check_output([base], timeout=20))
        self.assertEqual(output, b'3\n-1\n-1\n5\n-1\n20\n40\n6\n8\n3\n2\n3\nhello\nabsent\n')
        code = self.program(PROVEN).emit_c()
        for name in ('guarded', 'count_pairs', 'literal', 'copy'):
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertNotRegex(body, r'\bsk_array_(?:get|set|index)\(')
            self.assertIn('sk_array_check_element_size(', body)

    def test_compact_record_stores_capture_fields_before_taking_the_address(self):
        program = self.program('''
            struct Pair<T> { first: T; second: U32; }
            func index() -> Int { print(1); return 0; }
            func last(data: Array<Pair<U8>>) -> U32 { print(2); return to_u32(to_int(data[0].first)); }
            func first(data: Array<Pair<U8>>) -> U8 {
                print(3);
                let old = data[0].second;
                if arg_at(0) == "clear" { clear(data); }
                else { reserve(data, 65536); }
                return to_u8(to_int(old));
            }
            func main() {
                var a = [Pair<U8> { first: 47, second: 250 }];
                a[index()] = Pair<U8> { second: last(a), first: first(a) };
                print(a[0].first); print(a[0].second);
            }
        ''')
        body = program.emit_c().split('sk_fn_4_main(')[2].split('\n}')[0]
        self.assertIn('sk_array_index(', body)
        self.assertEqual(body.count('offsetof('), 2)
        exe = build_executable(program, self.root / 'store.exe')
        self.assertEqual(subprocess.check_output([exe, 'grow'], timeout=15), b'1\n2\n3\n250\n47\n')
        result = subprocess.run([exe, 'clear'], capture_output=True, timeout=15)
        self.assertEqual((result.returncode, result.stdout), (70, b'1\n2\n3\n'))
        self.assertIn(b'Array index out of bounds', result.stderr)

    def test_index_proofs_do_not_outlive_their_premises(self):
        base, fast = self.build_pair(PROBES)
        for mode in ('mutate', 'alias', 'arg', 'defer', 'rhs', 'loop', 'assign', 'pop', 'take', 'field',
                     'lambda', 'rebind', 'array', 'upper', 'length', 'index', 'negative', 'incomplete',
                     'inclusive', 'outside', 'other'):
            with self.subTest(mode=mode):
                ref = subprocess.run([base, mode], capture_output=True, timeout=15)
                result = subprocess.run([fast, mode], capture_output=True, timeout=15)
                self.assertEqual(ref.returncode, 70, (ref.stdout, ref.stderr))
                self.assertIn(b'Array index out of bounds', ref.stderr)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (ref.returncode, ref.stdout, ref.stderr))

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasm32_matches_native(self):
        program = self.program(PROVEN)
        wasm = build_executable(program, self.root / 'bounds.wasm', 'wasm32-wasi')
        native = build_executable(program, self.root / 'bounds.exe')
        self.assertEqual(subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], timeout=25),
                         subprocess.check_output([native], timeout=15))
