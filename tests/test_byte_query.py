"""Pure byte queries must preserve source evaluation and eager failures."""

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
SIZES = [0, 1, 2, 7, 8, 9, 15, 16, 17, 31, 32, 33, *range(61, 98), 127, 128, 129, 255, 256, 257, 513, 4096]
DATA = bytes((i * 83 + 17) % 256 for i in range(4127))
PROGRAM = '''
func shifted(x: U8, by: Int) -> I16 { return to_i16(to_int(x) - by); }
func choose(ok: Bool, x: I16) -> Bool { return ok && (x == 0 || 256 / to_int(x) > 1); }
func outside(x: U8) -> Bool { return x < 17 || x > 211; }
func punctuation(x: U8) -> Bool { return x == 46 || x == 33 || x == 63 || x == 255; }
func extract(d: Bytes) -> Bytes {
    return bytes_from(array_filter(byte_array(d), punctuation));
}
func flip(d: Bytes) -> Bytes {
    return bytes_from(array_map(byte_array(d), x => 255 - to_int(x)));
}
func compose(d: Bytes) {
    print(len(byte_array(extract(d))));
    print(array_any(byte_array(flip(extract(d))), x => x == 0));
    print(array_all(byte_array(flip(extract(d))), x => x >= 192));
    print(len(array_filter(byte_array(extract(flip(d))), x => x != 255)));
}
func run(d: Bytes, lo: Int, hi: Int) {
    compose(d);
    let raw = byte_array(d);
    let selected = array_filter(raw, x => x >= 65 && x <= 90);
    let packed = bytes_from(array_map(selected, x => to_int(x) + 32));
    print(len(packed));
    print(len(extract(d)));
    print(len(bytes_from(array_filter(byte_array(d), outside))));
    print(len(bytes_from(array_filter(byte_array(d), x => to_int(x) < lo || to_int(x) > hi))));
    print(len(bytes_from(array_filter(byte_array(d), x => to_int(x) == lo))));
    print(len(bytes_from(array_map(byte_array(d), x => 255 - to_int(x)))));
    print(len(array_map(array_filter(byte_array(d), x => x != 0), x => 4096 / to_int(x))));
    print(len(array_filter(array_map(byte_array(d), x => 300 + to_int(x)), y => y % 7 == 2)));
    print(array_any(byte_array(d), punctuation));
    print(array_all(byte_array(d), x => !punctuation(x)));
    print(len(array_filter(byte_array(d), x => choose(!punctuation(x), shifted(x, 64)))));
    print(array_all(array_filter(byte_array(d), outside), y => to_int(y) % 7 != 3));
    print(array_any(array_filter(byte_array(d), x => x != 0), y => 255 / to_int(y) == 3));
    print(array_all(array_filter(byte_array(d), x => x != x), y => 1 / to_int(y) == 0));
    print(array_any(array_filter(byte_array(d), x => x != x), y => 1 / to_int(y) == 0));
    print(len(array_filter(byte_array(d), x => x == x)));
    print(len(array_filter(byte_array(d), x => x != x)));
}
func main() {
    let chunk = try_read_stdin_bytes();
    assert(chunk.ok, chunk.error);
    let data = chunk.value;
    for offset in [0, 1, 13, 31] {
        for n in SIZES { run(slice(data, offset, offset + n), n - 1, 255 - n); }
    }
    run(data, -9223372036854775808, 9223372036854775807);
    run(data, 9223372036854775807, -9223372036854775808);
    write_stdout_bytes(data);
}
'''.replace('SIZES', str(SIZES))


def expected(data):
    out = bytearray()

    def check(d, lo, hi):
        p = sum(x in (46, 33, 63, 255) for x in d)
        values = (p, 255 in d, 255 not in d, sum(x in (222, 209, 192) for x in d),
                  sum(65 <= x <= 90 for x in d), p, sum(x < 17 or x > 211 for x in d),
                  sum(x < lo or x > hi for x in d), d.count(lo) if 0 <= lo <= 255 else 0, len(d),
                  len(d) - d.count(0), sum((300 + x) % 7 == 2 for x in d), p > 0, p == 0,
                  sum(64 <= x <= 192 and x not in (46, 33, 63, 255) for x in d),
                  all(x % 7 != 3 for x in d if x < 17 or x > 211), any(255 // x == 3 for x in d if x),
                  True, False, len(d), 0)
        for value in values:
            out.extend((str(value).lower() + '\n').encode())
    for offset in [0, 1, 13, 31]:
        for n in SIZES:
            check(data[offset:offset + n], n - 1, 255 - n)
    check(data, -(1 << 63), (1 << 63) - 1)
    check(data, (1 << 63) - 1, -(1 << 63))
    return bytes(out) + data


class ByteQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust query ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'main.sak'
        path.write_text(PROGRAM, 'ascii')
        cls.program = compile_source_file(path)
        cls.code = cls.program.emit_c()

    def test_compiles_queries_without_materializing_results(self):
        body = self.code.split('sk_fn_3_run(')[2].split('\n}')[0]
        composed = self.code.split('sk_fn_7_compose(')[2].split('\n}')[0]
        for op in ('sk_parent', 'sk_gc_poll', 'sk_fn_7_extract', 'sk_fn_4_flip', 'sk_byte_array', 'sk_array_make'):
            self.assertNotIn(op, composed)
        self.assertIn('sk_class_scan(', body)
        self.assertIn('sk_byte_fold(', body)
        self.assertIn('sk_byte_match(', body)
        self.assertNotIn('sk_filter_bytes(', body)
        self.assertNotIn('sk_packed_map(', body)
        self.assertNotIn('sk_fn_7_extract(', body)
        for op in ('sk_array_push', 'sk_byte_array', 'sk_array_make', 'sk_array_get',
                   'sk_fn_11_punctuation', 'sk_fn_7_shifted', 'sk_fn_6_choose'):
            self.assertNotIn(op + '(', body)

    def test_avx2_scalar_and_eager_evaluation(self):
        for mode in ('default', 'SK_NO_AVX2', 'SK_FOLD_SCALAR', 'checked'):
            with self.subTest(mode=mode), ExitStack() as stack:
                code = self.code
                flags = '#define SK_GC_STRESS 1\n'
                if mode == 'checked':
                    for name in ('pipeline', 'byte_map', 'BytePlans.transform', 'BytePlans.query', 'byte_test'):
                        stack.enter_context(patch('sakust.codegen.' + name, return_value=None))
                    stack.enter_context(patch('sakust.codegen.join_bindings', side_effect=lambda f: f))
                    code = self.program.emit_c()
                    self.assertNotIn('sk_class_scan(', code)
                elif mode != 'default':
                    flags += f'#define {mode} 1\n'
                unit = self.root / (mode + '.c')
                unit.write_text(flags + code, 'ascii')
                exe = unit.with_suffix('.exe')
                self.program.link(unit, exe, 'native', ())
                for data in (DATA, b'\x00' * len(DATA), b'Z' * len(DATA)):
                    out = subprocess.check_output([exe], input=data, timeout=45)
                    self.assertTrue(out == expected(data), mode)

    @unittest.skipUnless(ZIG and NODE, 'needs Zig and Node WASI')
    def test_wasi(self):
        wasm = build_executable(self.program, self.root / 'query.wasm', 'wasm32-wasi')
        out = subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], input=DATA, timeout=45)
        self.assertTrue(out == expected(DATA))

    def test_match_at_vector_boundaries_and_partial_tails(self):
        path = self.root / 'boundaries.sak'
        path.write_text('''
            func run(data: Bytes) {
                print(array_any(byte_array(data), x => x == 255));
                print(array_all(byte_array(data), x => x != 255));
                print(len(array_filter(byte_array(data), x => x == 0 || x == 128 || x == 255)));
                print(array_any(byte_array(data), x => x == 0 || x == 128 || x == 255));
            }
            func main() {
                var a: Array<U8> = array_filled(1057, 11);
                for start in [0, 1, 15, 31] {
                    for n in [0, 1, 31, 32, 127, 128, 255, 256, 257, 383, 384, 385, 1025] {
                        for i in [-1, 0, 31, 32, 63, 64, 95, 96, 127, 128, 191, 223, 255, 256, n - 1, n] {
                            a[start + n] = 255;
                            if i >= 0 && i < n { a[start + i] = 255; }
                            run(slice(bytes_from(a), start, start + n));
                            if i >= 0 && i < n { a[start + i] = 11; }
                            a[start + n] = 11;
                        }
                    }
                }
            }
        ''', 'ascii')
        want = bytearray()
        for _ in range(4):
            for n in (0, 1, 31, 32, 127, 128, 255, 256, 257, 383, 384, 385, 1025):
                for i in (-1, 0, 31, 32, 63, 64, 95, 96, 127, 128, 191, 223, 255, 256, n - 1, n):
                    want.extend(b'true\nfalse\n1\ntrue\n' if 0 <= i < n else b'false\ntrue\n0\nfalse\n')
        program = compile_source_file(path)
        code = program.emit_c()
        self.assertIn('sk_equal_wide(', code)
        self.assertIn('sk_class_scan(', code)
        for mode in ('default', 'SK_NO_AVX2', 'SK_FOLD_SCALAR'):
            unit = self.root / ('edge-' + mode + '.c')
            flags = '' if mode == 'default' else f'#define {mode} 1\n'
            unit.write_text(flags + code, 'ascii')
            exe = unit.with_suffix('.exe')
            program.link(unit, exe, 'native', ())
            self.assertEqual(subprocess.check_output([exe], timeout=30), want, mode)

    def test_ascii_counts_at_lane_overflow_and_unaligned_tails(self):
        sizes = [31, 32, 33, 63, 64, 65, 8128, 8159, 8160, 8161, 8192, 8193,
                 16319, 16320, 16321, 16384, 65535, 65536, 65537]
        path = self.root / 'counters.sak'
        path.write_text('''
            func main() {
                let input = try_read_stdin_bytes();
                assert(input.ok, input.error);
                for start in [0, 1, 15, 31] {
                    for n in SIZES {
                        let data = slice(input.value, start, start + n);
                        print(len(array_filter(byte_array(data), x => x == 0 || x == 65 || x == 127)));
                        print(len(array_filter(byte_array(data), x => x == 0 || x == 65 || x == 255)));
                    }
                }
            }
        '''.replace('SIZES', str(sizes)), 'ascii')
        program = compile_source_file(path)
        code = program.emit_c()
        self.assertIn('sk_class_scan(', code)
        exe = build_executable(program, self.root / 'counters.exe', 'native')
        for data in (bytes(range(256)) * 257, b'A' * 65568, b'\x80' * 65568, b'\xff' * 65568):
            expected = []
            for start in (0, 1, 15, 31):
                for n in sizes:
                    chunk = data[start:start + n]
                    for last in (127, 255):
                        expected.append(chunk.count(0) + chunk.count(65) + chunk.count(last))
            want = ''.join(f'{n}\n' for n in expected).encode()
            self.assertEqual(subprocess.check_output([exe], input=data, timeout=30), want)

    def test_recursive_and_large_helpers_keep_checked_calls(self):
        path = self.root / 'bounded.sak'
        layers = ['func step0(x: U8) -> Bool { return x == 0; }']
        for i in range(1, 11):
            layers.append(f'func step{i}(x: U8) -> Bool {{ return step{i-1}(x) == step{i-1}(x); }}')
        path.write_text('\n'.join(layers) + '''
            func even(n: Int) -> Bool { return n == 0 || odd(n - 1); }
            func odd(n: Int) -> Bool { return n != 0 && even(n - 1); }
            func again(n: Int) -> Bool { return n == 0 || again(n - 1); }
            func run(d: Bytes) {
                print(len(array_filter(byte_array(d), x => even(to_int(x)))));
                print(array_all(byte_array(d), x => again(to_int(x))));
                print(array_any(byte_array(d), x => step10(x)));
            }
            func main() { run(bytes_from([0, 1, 2, 3, 4, 5, 255])); }
        ''', 'ascii')
        program = compile_source_file(path)
        body = program.emit_c().split('sk_fn_3_run(')[2].split('\n}')[0]
        for name in ('even', 'again', 'step10'):
            self.assertIn(f'sk_fn_{len(name)}_{name}(', body)
        exe = build_executable(program, self.root / 'bounded.exe')
        self.assertEqual(subprocess.check_output([exe], timeout=15), b'3\ntrue\ntrue\n')

    def test_no_suppressed_failure_or_callback_side_effect(self):
        path = self.root / 'effects.sak'
        path.write_text('''
            func produce() -> Bytes { print(101); return bytes_from([65, 0, 255]); }
            func visible(x: U8) -> Bool { print(x); return x == 0; }
            func trace(x: U8) -> Bool { return !visible(x); }
            func discard(x: Int) -> Bool { return true; }
            func narrow(x: U8) -> U8 { return to_u8(to_int(x) + 1); }
            func main() {
                let mode = arg_at(0);
                if mode == "bad" { print(len(bytes_from(array_map(byte_array(produce()), x => to_int(x) + 1)))); }
                if mode == "early" {
                    print(array_any(array_map(byte_array(produce()), x => 65 / to_int(x)), y => y == 1));
                }
                if mode == "unused" {
                    print(len(array_filter(byte_array(produce()), x => discard(9 / to_int(x)))));
                }
                if mode == "narrow" {
                    print(len(array_map(byte_array(produce()), x => narrow(x))));
                }
                if mode == "nested" {
                    print(len(byte_array(produce())));
                    print(array_all(byte_array(produce()), x => trace(x)));
                    print(len(array_filter(byte_array(produce()), x => !trace(x))));
                }
                if mode == "effects" {
                    print(len(array_filter(byte_array(produce()), visible)));
                    print(array_any(byte_array(produce()), visible));
                    print(array_all(byte_array(produce()), visible));
                    print(len(array_filter(byte_array(produce()), x => false)));
                }
            }
        ''', 'ascii')
        exe = build_executable(compile_source_file(path), self.root / 'effects.exe')
        self.assertEqual(subprocess.check_output([exe, 'effects'], timeout=15),
                         b'101\n65\n0\n255\n1\n101\n65\n0\ntrue\n101\n65\nfalse\n101\n0\n')
        self.assertEqual(subprocess.check_output([exe, 'nested'], timeout=15),
                         b'101\n3\n101\n65\n0\nfalse\n101\n65\n0\n255\n1\n')
        for mode, fragment in [('bad', b'byte'), ('early', b'division by zero'),
                               ('unused', b'division by zero'), ('narrow', b'u8')]:
            proc = subprocess.run([exe, mode], capture_output=True, timeout=15)
            self.assertEqual((proc.returncode, proc.stdout), (70, b'101\n'))
            self.assertIn(fragment, proc.stderr.lower())
