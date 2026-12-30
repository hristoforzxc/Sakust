"""Differential checks for byte reductions, independent of the eager emitter."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')

LENGTHS = [*range(34), 47, 49, 63, 64, 65, *range(127, 161), 256, 509, 1024]
LIMITS = [-2**63, -5, -1, 0, 1, 3, 63, 127, 128, 191, 254, 255, 256, 258, 2**63 - 1]


SOURCE = '''
func test(data: Bytes, a: Int, b: Int) {
    let lo = min(a, b);
    let hi = max(a, b);
    let bytes = byte_array(data);
    print(array_fold(array_map(array_filter(byte_array(data), x => lo <= to_int(x) && to_int(x) <= hi),
        y => to_int(y) * 3 - 128), -5, (s, x) => s - x));
    print(array_fold(array_filter(array_filter(bytes, a => to_int(a) > lo), b => hi > to_int(b)),
        7, (s, x) => s + 9));
    print(array_fold(array_filter(byte_array(data), x => to_int(x) == a), 0, (s, x) => s + to_int(x)));
    print(array_fold(array_filter(byte_array(data), x => to_int(x) >= a && to_int(x) < b),
        0, (s, x) => s + to_int(x)));
    print(array_fold(bytes, 1, (s, x) => s + (7 - 2 * to_int(x))));
    print(len(array_filter(byte_array(data), x => a <= to_int(x) && to_int(x) <= b)));
    print(array_any(byte_array(data), x => to_int(x) > a && to_int(x) < b));
    print(array_all(bytes, x => to_int(x) >= lo && to_int(x) <= hi));
    print(array_all(byte_array(data), x => to_int(x) != a));
    print(array_any(array_map(byte_array(data), x => to_int(x)), x => x < a || b < x));
    print(array_any(array_filter(byte_array(data), x => x > 122), x => x < 124));
    var inclusive = -5;
    for x in data {
        if lo <= x && x <= hi { inclusive = inclusive - (x * 3 - 128); }
    }
    print(inclusive);
    var counted = 7;
    for x in bytes {
        if to_int(x) <= lo || to_int(x) >= hi { continue; }
        counted = counted + 9;
    }
    print(counted);
    var swapped = 1;
    for idx, x in data { swapped = (7 - 2 * x) + swapped; }
    print(swapped);
    // Non-affine terms, accumulator dependencies and checked operations
    // are outside the reduction. None may be silently grouped as a sum.
    print(array_fold(byte_array(data), 0, (s, x) => s + to_int(x) * to_int(x)));
    print(array_fold(bytes, 1, (s, x) => s + (s % 3 + to_int(x))));
    print(array_fold(array_filter(bytes, x => to_int(x) != b), 0, (s, x) => s - to_int(x)));
}
func main() {
    var xs: Array<U8> = [];
    for i in 0..1025 { push(xs, to_u8((i * 137 + 47) % 256)); }
    let data = take_bytes(xs);
    for n in LENGTHS {
        for index, a in LIMITS {
            test(slice(data, 1, n + 1), a, 253 - index * 13);
        }
    }
}
'''.replace('LENGTHS', str(LENGTHS)).replace('LIMITS', str(LIMITS))


def oracle():
    results = []
    for n in LENGTHS:
        block = [(i * 137 + 47) % 256 for i in range(1, n + 1)]
        for index, a in enumerate(LIMITS):
            b = 253 - index * 13
            lo, hi = sorted((a, b))
            dependent = 1
            for x in block:
                dependent += dependent % 3 + x
            results.extend((
                -5 - sum(3 * x - 128 for x in block if lo <= x <= hi),
                7 + 9 * sum(lo < x < hi for x in block),
                a * block.count(a), sum(x for x in block if a <= x < b),
                1 + 7 * n - 2 * sum(block),
                sum(a <= x <= b for x in block),
                str(any(a < x < b for x in block)).lower(),
                str(all(lo <= x <= hi for x in block)).lower(),
                str(a not in block).lower(),
                str(any(x < a or b < x for x in block)).lower(),
                str(123 in block).lower(),
                -5 - sum(3 * x - 128 for x in block if lo <= x <= hi),
                7 + 9 * sum(lo < x < hi for x in block), 1 + 7 * n - 2 * sum(block),
                sum(x * x for x in block),
                dependent, b * block.count(b) - sum(block),
            ))
    return ''.join(f'{x}\n' for x in results).encode('ascii')


class ByteFoldTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust byte reduction ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / 'main.sak'
        source.write_text(SOURCE, 'utf-8')
        self.program = compile_source_file(source)

    def test_scalar_and_native_all_tail_sizes_and_extreme_thresholds(self):
        code = self.program.emit_c()
        self.assertEqual(code.count(' = sk_byte_fold('), 9)
        # The closed filter x > 122 followed by any(x < 124) is a search for byte 123.
        self.assertEqual(code.count('sk_byte_match('), 6)
        self.assertIn(', 123, 123, true)', code)
        expected = oracle()
        for name, flags in (('native', ''), ('narrow', '#define SK_NO_AVX2 1\n'),
                            ('scalar', '#define SK_FOLD_SCALAR 1\n')):
            with self.subTest(name=name):
                c = self.root / f'{name}.c'
                c.write_text(flags + '#define SK_GC_STRESS 1\n' + code, 'ascii')
                exe = c.with_suffix('.exe')
                self.program.link(c, exe, 'native', ())
                self.assertEqual(subprocess.check_output([exe], timeout=20), expected)

    def test_all_inclusive_bands_and_unaligned_starts(self):
        # One block contains every byte exactly once. Rotate its unaligned
        # starting point to cover all offsets without changing the histogram.
        script = self.root / 'all.sak'
        script.write_text('''
            func main() {
                var bytes: Array<U8> = [];
                for i in 0..288 { push(bytes, to_u8(i % 256)); }
                let data = take_bytes(bytes);
                for a in 0..256 {
                    let start = a % 32;
                    let block = slice(data, start, start + 256);
                    var checksum = 0;
                    for b in 0..256 {
                        var total = -13;
                        for x in block {
                            if x < a || x > b { continue; }
                            total = total + (3 * x - 301);
                        }
                        checksum = checksum + total * (b + 1);
                    }
                    print(checksum);
                }
            }
        ''', 'utf-8')
        program = compile_source_file(script)
        self.assertEqual(program.emit_c().count(' = sk_byte_fold('), 1)
        exe = build_executable(program, self.root / 'all.exe')
        actual = subprocess.check_output([exe], timeout=15).splitlines()
        def total(a, b):
            return -13 + max(b + 1 - a, 0) * (3 * (a + b) - 602) // 2
        self.assertEqual([int(line) for line in actual],
                         [sum(total(a, b) * (b + 1) for b in range(256)) for a in range(256)])

    @unittest.skipUnless(ZIG, 'requires Zig cross compilation')
    def test_dispatch_links_without_host_cpu_runtime_on_static_linux(self):
        src = self.root / 'cross.c'
        src.write_text(self.program.emit_c(), 'ascii')
        for triple in ('x86_64-linux-musl', 'aarch64-linux-musl'):
            with self.subTest(target=triple):
                out = self.root / triple
                subprocess.run([ZIG, 'cc', '-target', triple, '-std=c11', '-static', '-O2', src, '-lm', '-o', out],
                               check=True, timeout=180)
                self.assertEqual(out.read_bytes()[:4], b'\x7fELF')

    def test_plain_loops_preserve_dependencies_evaluation_and_overflow(self):
        script = self.root / 'loops.sak'
        script.write_text('''
            func make() -> Bytes { print(22); return bytes_from([0, 1, 9, 2, 255]); }
            func bound(x: Int) -> Int { print(x); return 4; }
            func main() {
                let mode = arg_at(0);
                var count = 0;
                if mode == "plain" {
                    for x in make() { if x < 1 { continue; } if x <= 9 { count = count + x; } }
                    print(count);
                    var n = 0;
                    for x in "aé🎵b" { if x > 127 { n = n + 1; } }
                    print(n);
                }
                if mode == "dependent" {
                    for x in make() { if x >= count { count = count + x; } }
                    print(count);
                    for i, x in make() { if x >= i { count = count + 1; } }
                    print(count);
                    for x in make() { if x < bound(x) { count = count + 1; } }
                    print(count);
                    for i, x in make() { count = count + i; }
                    print(count);
                    for x in make() { if x == 9 { break; } count = count + x; }
                    print(count);
                }
                if mode == "overflow" {
                    count = 9223372036854775807 - 264;
                    for x in make() { count = count + x; }
                }
                if mode == "underflow" {
                    count = -9223372036854775808 + 265;
                    for x in make() { count = count - x; }
                }
                if mode == "exact" {
                    count = 9223372036854775807 - 267;
                    for x in make() { count = count + x; }
                    print(count);
                }
            }
        ''', 'utf-8')
        app = compile_source_file(script)
        self.assertEqual(app.emit_c().count(' = sk_byte_fold('), 5)
        exe = build_executable(app, self.root / 'loops.exe')
        for mode, output in [('plain', b'22\n12\n6\n'), ('exact', b'22\n9223372036854775807\n'),
                             ('dependent', b'22\n265\n22\n269\n22\n0\n1\n9\n2\n255\n272\n22\n282\n22\n283\n')]:
            with self.subTest(mode=mode):
                self.assertEqual(subprocess.check_output([exe, mode], timeout=10), output)
        for mode, msg in [('overflow', b'Int addition overflow'), ('underflow', b'Int subtraction overflow')]:
            result = subprocess.run([exe, mode], capture_output=True, timeout=10)
            self.assertEqual((result.returncode, result.stdout), (70, b'22\n'))
            self.assertIn(msg, result.stderr)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_portable_wasi_loop_matches_oracle(self):
        wasm = build_executable(self.program, self.root / 'fold.wasm', 'wasm32-wasi')
        self.assertEqual(subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], timeout=30),
                         oracle())
