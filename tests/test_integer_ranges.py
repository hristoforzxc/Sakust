"""Regression tests for integer proofs, preserving traps and lexical scope."""

import itertools
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file
from sakust.integer_ranges import INT, _arithmetic


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')


PROGRAM = '''
import std.binary;
import std.bits;

func guarded(x: Int) -> U16 {
    if x < 0 || x >= 65536 { return 0; }
    return to_u16(x);
}
func narrow(x: Int) -> Int {
    if -33 <= x && x < 32 { return (x * 7 - 3) / 2; }
    return x;
}
func bounded(src: Bytes, flag: Bool) -> Int {
    let n = std.binary.u32le(src, 0);
    let bytes = byte_at(src, 0);
    let p = if flag { n } else { bytes };
    let q = max(to_int(to_u32(p)), std.bits.high32(-1));
    let a = std.binary.i16be(src, 0);
    let b = std.binary.get_u16le(byte_array(src), 2);
    let c = to_int(to_u8(bytes));
    return q + a * b + c + (p % 4) - (-b);
}
func main() {
    let data = bytes_from([255, 254, 255, 255]);
    print(bounded(data, true));
    print(bounded(data, false));
    for x in [-34, -33, 0, 10, 31, 32, 65535, 65536] {
        print(f"{narrow(x)}/{guarded(x)}");
    }
    for i in 9223372036854775806..9223372036854775807 { print(i + 1); }
    for i, byte in data { print(to_u8(byte) + 0); print(i + 1); }
    let m: Map<Int, Int> = {-1: 5};
    for k, v in m { print(k * v); }
}
'''

TRAPS = '''
enum Choice { Value(Int); Empty; }
func bump(x: Int) -> Int { print(x); return x + 1; }
func calc(mode: String, x: Int) {
    let n = 1;
    if mode == "shadow" { let n = x; print(to_u8(n)); }
    if mode == "init" { let n = n + x; print(n); }
    if mode == "var" { var n = 0; n = x; print(to_u8(n)); }
    if mode == "match" {
        match Choice::Value(x) { Value(n) { print(n + 1); } Empty {} }
    }
    if mode == "for" { for n in [x] { print(n + 1); } }
    if mode == "range" { for n in x..0 { print(-n); break; } }
    if mode == "lambda" { print(array_map([x], n => n + 1)[0]); }
    if mode == "defer" { defer print(to_u8(x)); { let x = 0; return; } }
    if mode == "outside" { if x >= 0 && x < 256 { print(to_u8(x)); } print(to_u8(x)); }
    if mode == "mutable" { var a = 1; if a < 256 { a = x; print(to_u8(a)); } }
    if mode == "array" { var a = [0]; if a[0] < 256 { a[0] = x; print(to_u8(a[0])); } }
    if mode == "map" { let m: Map<Int, Int> = {x: 1}; for n, v in m { print(n + 1); } }
    if mode == "rhs" { print(bump(x) * 0); }
    if mode == "div" { print(x / -1); }
    if mode == "rem" { print(x % -1); }
    if mode == "zero" { print(17 / x); }
    if mode == "mul" { let a = to_u32(x); print(a * a); }
    if mode == "add" { let a = to_i8(x); print(a + 1); }
    if mode == "neg" { let a = to_i8(x); print(-a); }
    if mode == "either" { print(if x < 0 { -x } else { x }); }
    if mode == "order" { print(bump(0) * 0 + bump(4) % 1); }
}
func main() { calc(arg_at(0), parse_int(arg_at(1))); }
'''


class IntegerRangeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='sakust integer ranges ')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def compile(self, text):
        p = self.root / 'main.sak'
        p.write_text(text, encoding='utf-8')
        return compile_source_file(p)

    def test_checked_and_proven_results_match(self):
        p = self.compile(PROGRAM)
        baseline = self.root / 'base.c'
        with patch('sakust.codegen.proven_operations', return_value=set()):
            baseline.write_text(p.emit_c(), 'ascii')
        path = self.root / 'base.exe'
        p.link(baseline, path, 'native', ())
        actual = build_executable(p, self.root / 'fast.exe')
        reference = subprocess.check_output([path], timeout=15)
        self.assertEqual(subprocess.check_output([actual], timeout=15), reference)
        self.assertIn(b'9223372036854775807\n', reference)
        self.assertTrue(reference.endswith(b'-5\n'))
        emitted = p.emit_c()
        for name in ('guarded', 'narrow', 'bounded'):
            code = emitted.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertNotRegex(code, r'\bsk_(?:add|sub|mul|neg|rem|div|to_u\d+)\(')

    def test_uncertain_operands_trap_at_the_original_operation(self):
        p = self.compile(TRAPS)
        path = build_executable(p, self.root / 'traps.exe')
        cases = [
            *((m, 256, b'U8 value outside') for m in ('shadow', 'var', 'mutable', 'array', 'defer', 'outside')),
            *((m, INT[1], b'Int addition overflow') for m in ('match', 'for', 'init', 'lambda', 'map', 'rhs')),
            ('div', INT[0], b'Int division overflow'), ('zero', 0, b'division by zero'),
            ('range', INT[0], b'Int negation overflow'), ('either', INT[0], b'Int negation overflow'),
            ('neg', -128, b'I8 value outside'), ('add', 127, b'I8 value outside'),
            ('mul', 4294967295, b'U32 multiplication overflow'),
        ]
        for mode, x, why in cases:
            with self.subTest(mode=mode):
                r = subprocess.run([path, mode, str(x)], capture_output=True, timeout=15)
                self.assertEqual(r.returncode, 70, (r.stdout, r.stderr))
                self.assertIn(why, r.stderr)
                self.assertEqual(r.stdout, b'9223372036854775807\n' if mode == 'rhs' else b'')
        for mode, x, expected in [('rem', INT[0], b'0\n'), ('order', 0, b'0\n4\n0\n'), ('shadow', 255, b'255\n')]:
            self.assertEqual(subprocess.check_output([path, mode, str(x)], timeout=15), expected)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_proofs_across_wasi(self):
        p = self.compile(PROGRAM)
        module = build_executable(p, self.root / 'ranges.wasm', 'wasm32-wasi')
        exe = build_executable(p, self.root / 'ranges.exe')
        self.assertEqual(subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module], timeout=20),
                         subprocess.check_output([exe], timeout=15))

    def test_interval_arithmetic_encloses_every_result(self):
        points = [INT[0], -(2**32), -2, -1, 0, 1, 2, 255, 2**32 - 1, INT[1]]
        pairs = list(itertools.combinations_with_replacement(points, 2))
        for left, right in itertools.product(pairs, repeat=2):
            for op in '+-*/%':
                interval = _arithmetic(op, left, right)
                if interval is None:
                    self.assertIn(op, '/%')
                    continue
                low, high = interval
                for x in {left[0], left[1], sum(left) // 2}:
                    for y in {right[0], right[1], sum(right) // 2}:
                        if op in '/%':
                            self.assertNotEqual(y, 0)
                            self.assertNotEqual((x, y), (INT[0], -1))
                            q = (abs(x) // abs(y)) * (-1 if (x < 0) != (y < 0) else 1)
                            result = q if op == '/' else x - q * y
                        else:
                            result = {'+': x + y, '-': x - y, '*': x * y}[op]
                        self.assertTrue(low <= result <= high, (op, left, right, x, y, interval, result))
