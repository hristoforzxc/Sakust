"""Differential and ownership tests for stable one-pass byte filters."""

from contextlib import ExitStack
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sakust.byte_map import filter_band, filter_set
from sakust.compiler import build_executable, compile_source_file
from sakust.library import SUFFIX, build_library


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
SIZES = [0, 1, 2, 7, 8, 9, 15, 16, 17, 31, 32, 33, *range(63, 97), 127, 128, 129, 255, 256, 257, 511, 1024]
LIMITS = [-(1 << 63), -1, 0, 1, 17, 99, 128, 253, 255, 256, (1 << 63) - 1]
CASES = {
    'middle': ('array_filter(raw, x => 17 <= x && x < 203)', lambda x: x if 17 <= x < 203 else None),
    'outside': ('array_filter(raw, x => x < 8 || x > 221)', lambda x: x if x < 8 or x > 221 else None),
    'odd': ('array_filter(raw, x => to_int(x) % 2 != 0)', lambda x: x if x % 2 else None),
    'upper': ('array_map(array_filter(raw, x => (x >= 65 && x <= 90) || (x >= 97 && x <= 122)), '
              'x => if x >= 97 { to_int(x) - 32 } else { to_int(x) })',
              lambda x: x & ~32 if 65 <= (x & ~32) <= 90 else None),
    'partial': ('array_map(array_filter(raw, x => (x >= 65 && x <= 90) || (x >= 97 && x <= 121)), '
                'x => if x <= 90 { to_int(x) + 32 } else { to_int(x) })',
                lambda x: x | 32 if 65 <= x <= 90 or 97 <= x < 122 else None),
    'reject': ('array_filter(raw, x => x != x)', lambda x: None),
    'accept': ('array_filter(raw, x => true)', lambda x: x),
    'fill': ('array_map(array_filter(raw, x => x != 9), x => 17)', lambda x: 17 if x != 9 else None),
    'offset': ('array_map(array_filter(raw, x => x <= 250), x => to_u8(to_int(x) + 5))',
               lambda x: x + 5 if x <= 250 else None),
    'invert': ('array_map(array_filter(raw, is_odd), inverse)', lambda x: 255 - x if x % 2 else None),
    'sparse': ('array_filter(raw, x => x == 127)', lambda x: x if x == 127 else None),
    'guard': ('array_map(array_filter(raw, x => x != 0), x => 255 / to_int(x))',
              lambda x: 255 // x if x else None),
    'narrow': ('array_map(array_filter(array_map(raw, x => 1024 + to_int(x)), y => y > 1088), y => y - 1024)',
               lambda x: x if x > 64 else None),
    'complex': ('array_filter(array_map(array_filter(raw, x => x != 0), x => 255 / to_int(x)), y => y % 3 != 0)',
                lambda x: 255 // x if x and (255 // x) % 3 else None),
}


def letters(data):
    return bytes(x for x in data.lower() if 97 <= x <= 122)


def select(data, fn):
    return bytes(y for x in data if (y := fn(x)) is not None)


def source():
    helpers, actions = [], []
    for name, (expr, _) in CASES.items():
        helpers.append(f'''
            func {name}(data: Bytes) -> Bytes {{
                let raw = byte_array(data);
                let result = {expr};
                return bytes_from(result);
            }}''')
        actions.append(f'write_stdout_bytes({name}(data));')
        actions.append(f'write_stdout_bytes({name}(copy_bytes(data)));')
    return '\n'.join(helpers) + '''
        func is_odd(x: U8) -> Bool { return to_int(x) % 2 != 0; }
        func inverse(x: U8) -> Int { return 255 - to_int(x); }
        func letters(d: Bytes) -> Bytes {
            let kept = array_filter(byte_array(d), x => (x >= 65 && x <= 90) || (x >= 97 && x <= 122));
            return bytes_from(array_map(kept, x => if x <= 90 { to_int(x) + 32 } else { to_int(x) }));
        }
        func chain(d: Bytes) -> Bytes { return outside(invert(middle(copy_bytes(d)))); }
        func captured(d: Bytes, a: Int, b: Int) {
            write_stdout_bytes(bytes_from(array_filter(byte_array(copy_bytes(d)), x => a <= to_int(x) && to_int(x) < b)));
            write_stdout_bytes(bytes_from(array_filter(byte_array(d), x => to_int(x) <= a || b <= to_int(x))));
            let input = byte_array(d);
            write_stdout_bytes(bytes_from(array_filter(input, x => to_int(x) != a)));
            write_stdout_bytes(bytes_from(input));
        }
        func aliases(d: Bytes) {
            let raw = copy_bytes(d);
            let view = slice(raw, 0, len(raw));
            let result = invert(raw);
            write_stdout_bytes(view);
            write_stdout_bytes(result);
            var a = byte_array(d);
            let b = a;
            write_stdout_bytes(letters(take_bytes(a)));
            assert(len(b) == 0, "take_bytes alias");
            var c = byte_array(d);
            let snapshot = bytes_from(array_filter(c, is_odd));
            if len(c) > 0 { c[0] = 42; }
            write_stdout_bytes(snapshot);
            write_stdout_bytes(d);
        }
        func main() {
            var a: Array<U8> = [];
            for i in 0..1100 { push(a, to_u8((i * 181 + 97) % 256)); }
            let input = take_bytes(a);
            for start in [0, 1, 13, 31] {
                for n in SIZES {
                    let data = slice(input, start, start + n);
                    ACTIONS
                    write_stdout_bytes(chain(data));
                    aliases(data);
                }
            }
            for i, lo in LIMITS { captured(input, lo, 255 - i * 17); }
            let chunk = try_read_stdin_bytes();
            assert(chunk.ok, chunk.error);
            write_stdout_bytes(invert(chunk.value));
        }
    '''.replace('SIZES', str(SIZES)).replace('LIMITS', str(LIMITS)).replace('ACTIONS', '\n'.join(actions))


def oracle():
    raw = bytes((i * 181 + 97) % 256 for i in range(1100))
    result = bytearray()
    for start in (0, 1, 13, 31):
        for n in SIZES:
            data = raw[start:start+n]
            for _, fn in CASES.values():
                result += select(data, fn) * 2
            chain = data
            for name in ('middle', 'invert', 'outside'):
                chain = select(chain, CASES[name][1])
            result += chain + data + select(data, CASES['invert'][1]) + letters(data)
            result += select(data, CASES['odd'][1]) + data
    for i, lo in enumerate(LIMITS):
        hi = 255 - i * 17
        result += bytes(x for x in raw if lo <= x < hi)
        result += bytes(x for x in raw if x <= lo or hi <= x)
        result += bytes(x for x in raw if x != lo) + raw
    return bytes(result)


# Realize every eight-lane shuffle mask, including adjacent all-keep and
# all-reject groups. Vary the upper bits independently of the predicate.
MASKS = bytes(((mask * 13 + i * 97) & 254) | (mask >> i & 1) for mask in range(256) for i in range(8))


class ByteFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust filter ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'main.sak'
        path.write_text(source(), 'ascii')
        cls.program = compile_source_file(path)
        cls.code = cls.program.emit_c()
        cls.expected = oracle()

    def body(self, name):
        return self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]

    def test_specialization_and_ownership(self):
        for name in [*CASES, 'letters', 'chain']:
            body = self.body(name)
            self.assertNotIn('sk_byte_array(', body, name)
            self.assertNotIn('sk_array_push(', body, name)
            self.assertNotIn('for (', body, name)
        self.assertIn('sk_filter_table(', self.body('guard'))
        self.assertIn('SK_FILTER_NORMALIZE', self.body('letters'))
        self.assertIn('SK_FILTER_NORMALIZE', self.body('upper'))
        self.assertNotIn('SK_FILTER_NORMALIZE', self.body('partial'))
        self.assertIn('sk_filter_bytes(', self.body('chain'))
        self.assertNotIn('sk_packed_map(', self.body('chain'))
        self.assertEqual(self.body('captured').count('sk_filter_bytes('), 3)
        self.assertIn('sk_fn_6_invert(', self.body('aliases'))
        self.assertIn('sk_private_read(', self.body('main'))
        self.assertEqual(self.code.count('static const uint8_t sk_filter_order['), 1)

    def test_shuffle_masks_extreme_thresholds_aliases_and_checked_fallback(self):
        expected = self.expected + select(MASKS, CASES['invert'][1])
        for mode in ('default', 'SK_NO_AVX2', 'SK_FILTER_SCALAR', 'checked'):
            with self.subTest(mode=mode), ExitStack() as stack:
                code = self.code
                flags = '#define SK_GC_STRESS 1\n'
                if mode == 'checked':
                    for name in ('pipeline', 'byte_map', 'BytePlans.transform', 'byte_test'):
                        stack.enter_context(patch('sakust.codegen.' + name, return_value=None))
                    stack.enter_context(patch('sakust.codegen.join_bindings', side_effect=lambda f: f))
                    stack.enter_context(patch('sakust.codegen.proven_operations', return_value=set()))
                    code = self.program.emit_c()
                    self.assertNotIn('sk_filter_bytes(', code)
                elif mode != 'default':
                    flags += f'#define {mode} 1\n'
                unit = self.root / (mode + '.c')
                unit.write_text(flags + code, 'ascii')
                exe = unit.with_suffix('.exe')
                self.program.link(unit, exe, 'native', ())
                p = subprocess.run([exe], input=MASKS, capture_output=True, timeout=45)
                self.assertEqual((p.returncode, p.stderr), (0, b''))
                self.assertTrue(p.stdout == expected, (mode, len(p.stdout), len(expected)))

    @unittest.skipUnless(ZIG and NODE, 'needs Zig and Node WASI')
    def test_wasi(self):
        wasm = build_executable(self.program, self.root / 'filter.wasm', 'wasm32-wasi')
        actual = subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], input=MASKS, timeout=45)
        expected = self.expected + select(MASKS, CASES['invert'][1])
        self.assertTrue(actual == expected, (len(actual), len(expected)))

    def test_selector_encoding(self):
        rng = random.Random(413)
        for _ in range(256):
            lo, hi = sorted(rng.sample(range(256), 2))
            for inside in (False, True):
                keep = bytes(int((lo <= x <= hi) == inside) for x in range(256))
                a, b, sense = filter_band(keep)
                self.assertEqual(keep, bytes(int((a <= x <= b) == sense) for x in range(256)))
            keep = bytes(rng.getrandbits(1) for _ in range(256))
            bits = filter_set(keep)
            self.assertEqual(len(bits), 32)
            self.assertEqual(keep, bytes(bits[(x & 15) + (x // 128) * 16] >> (x // 16 % 8) & 1 for x in range(256)))

    def test_eager_diagnostics_after_filter_and_only_for_kept_ints(self):
        path = self.root / 'checks.sak'
        path.write_text('''
            func logged(x: Int) -> Bool { print(x); return x != -1; }
            func mapper(x: U8) -> Int { print(x); return to_int(x) + 1; }
            func bad(x: Int) -> Bool { print(x); return 10 / x >= 0; }
            func source() -> Bytes { print(101); return bytes_from([10, 20, 255, 0]); }
            func main() {
                let mode = arg_at(0);
                if mode == "ok" {
                    assert(len(bytes_from(array_filter([], logged))) == 0, "empty literal");
                    write_stdout_bytes(bytes_from(array_filter([-1, 65, 66], logged)));
                }
                if mode == "late" { write_stdout_bytes(bytes_from(array_filter([256, 10, 20], logged))); }
                if mode == "earlier" { write_stdout_bytes(bytes_from(array_filter([256, 10, 0], bad))); }
                if mode == "map" {
                    let kept = array_filter(byte_array(source()), x => x != 20);
                    write_stdout_bytes(bytes_from(array_map(kept, mapper)));
                }
                if mode == "guard" {
                    write_stdout_bytes(bytes_from(array_filter(byte_array(source()), x => 255 / to_int(x) > 1)));
                }
                if mode == "narrow" {
                    write_stdout_bytes(bytes_from(array_filter(array_map(byte_array(source()),
                        x => to_u8(to_int(x) + 1)), y => y != 0)));
                }
                if mode == "overflow" {
                    write_stdout_bytes(bytes_from(array_filter(byte_array(source()),
                        x => to_int(x) + 9223372036854775553 > 0)));
                }
            }
        ''', 'ascii')
        prog = compile_source_file(path)
        exe = build_executable(prog, self.root / 'checks.exe')
        self.assertNotIn('sk_filter_bytes(', prog.emit_c())
        self.assertEqual(subprocess.check_output([exe, 'ok'], timeout=15), b'-1\n65\n66\nAB')
        for mode, prints, text in [('late', b'256\n10\n20\n', b'byte must be'),
                                   ('earlier', b'256\n10\n0\n', b'division by zero'),
                                   ('map', b'101\n10\n255\n0\n', b'byte must be'),
                                   ('guard', b'101\n', b'division by zero'),
                                   ('narrow', b'101\n', b'U8'), ('overflow', b'101\n', b'addition overflow')]:
            with self.subTest(mode=mode):
                p = subprocess.run([exe, mode], capture_output=True, timeout=15)
                self.assertEqual((p.returncode, p.stdout), (70, prints))
                self.assertIn(text, p.stderr)

    def test_sparse_results_do_not_pin_full_private_or_shared_buffers(self):
        path = self.root / 'storage.sak'
        path.write_text('''
            func only_zero(data: Bytes) -> Bytes {
                return bytes_from(array_filter(byte_array(data), x => x == 0));
            }
            func main() {
                var results: Array<Bytes> = [];
                for i in 0..64 {
                    var raw = array_filled(65536, to_u8(255));
                    raw[i] = 0;
                    let data = take_bytes(raw);
                    push(results, only_zero(data));
                    push(results, only_zero(copy_bytes(data)));
                    assert(byte_at(data, 200) == 255, "shared bytes changed");
                }
                for v in results { assert(len(v) == 1 && byte_at(v, 0) == 0, "bad compact view"); }
                print(len(results));
            }
        ''', 'ascii')
        prog = compile_source_file(path)
        c = self.root / 'storage.c'
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        # Turn off collection-time compaction. The producer alone must keep
        # all 128 sparse results under the requested heap ceiling.
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_KEEP_WINDOWS 1\n#define SK_GC_STRESS 1\n'
        c.write_text(flags + '#define HEAP_LIMIT 393216\n' + meter + '\n' + prog.emit_c(), 'ascii')
        exe = c.with_suffix('.exe')
        prog.link(c, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual((p.returncode, p.stdout), (0, b'128\n'), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_native_library_detaches_and_terminates_sparse_and_full_results(self):
        path = self.root / 'compact.sak'
        path.write_text('''
            pub func select(data: Bytes) -> Bytes {
                return bytes_from(array_filter(byte_array(data), x => x == 0));
            }
            pub func sparse(data: Bytes) -> Bytes { return select(copy_bytes(data)); }
        ''', 'ascii')
        dest = self.root / (('' if os.name == 'nt' else 'lib') + 'compact' + SUFFIX)
        build_library(path, ('select', 'sparse'), dest, python=True)
        subprocess.run([sys.executable, '-B', '-c', '''
import compact
for data in (b'', bytes(range(256)) * 400, bytes(65536), b'a' * 80000):
    before = bytes(bytearray(data))
    expected = bytes(data.count(0))
    for _ in range(10):
        assert compact.select(data) == expected == compact.sparse(data)
        assert data == before
'''], cwd=self.root, check=True, timeout=30)
