"""Check closed byte transforms against independent results and the checked loop."""

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file
from sakust.library import SUFFIX, build_library


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
SIZES = [0, 1, 2, 7, 8, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 159, 160, 161, 255, 256, 257, 767]


def trunc(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


CASES = {
    'lower': ('if x >= 65 && x <= 90 { to_int(x) + 32 } else { to_int(x) }',
              lambda b: b + 32 if 65 <= b <= 90 else b),
    'mirror': ('255 - to_int(x)', lambda b: 255 - b),
    'identity': ('x', lambda b: b),
    'constant': ('to_u8(194)', lambda b: 194),
    'odd': ('if x >= 128 { 383 - to_int(x) } else { to_int(x) }', lambda b: b ^ 127 if b >= 128 else b),
    'quarter': ('(to_int(x) - 128) / -4 + 100', lambda b: trunc(b - 128, -4) + 100),
    'remainder': ('(to_int(x) - 128) % -7 + 16', lambda b: b - 128 + 7 * trunc(b - 128, -7) + 16),
    'absval': ('min(125, max(8, abs(to_int(x) - 128)))', lambda b: min(125, max(8, abs(b - 128)))),
    'square': ('to_int(x) * to_int(x) / 255', lambda b: b * b // 255),
    'lift': ('33 + (to_int(x) * 182 + 127) / 255', lambda b: 33 + (b * 182 + 127) // 255),
    'darken': ('210 - (to_int(x) * 182 + 127) / 255', lambda b: 210 - (b * 182 + 127) // 255),
    'reverse': ('(255 - to_int(x)) * (255 - to_int(x)) / 255', lambda b: (255 - b) ** 2 // 255),
    'negate': ('255 - to_int(x) * to_int(x) / 255', lambda b: 255 - b ** 2 // 255),
    'wash': ('255 - (255 - to_int(x)) * (255 - to_int(x)) / 255', lambda b: 255 - (255 - b) ** 2 // 255),
    'scale': ('(to_int(x) * 182 + 127) / 255', lambda b: (b * 182 + 127) // 255),
    'ceiling': ('(to_int(x) * to_int(x) + 254) / 255', lambda b: (b * b + 254) // 255),
    'almost': ('if x == 211 { 42 } else { to_int(x) * to_int(x) / 255 }',
               lambda b: 42 if b == 211 else b * b // 255),
    'guard': ('if x == 0 || 255 / to_int(x) > 4 { 111 } else { 12 }',
              lambda b: 111 if not b or 255 // b > 4 else 12),
    'negative': ('if !(x != 0 && 100 / to_int(x) == 1) { 78 } else { 36 }',
                 lambda b: 36 if b and 100 // b == 1 else 78),
    'wide': ('(9223372036854775552 + to_int(x)) % 251', lambda b: (9223372036854775552 + b) % 251),
    'signed': ('to_int(to_i8(to_int(x) - 128)) + 128', lambda b: b),
}


def source():
    functions = []
    checks = []
    for name, (expr, _) in CASES.items():
        functions.append(f'''
            func {name}(input: Bytes) -> Bytes {{
                let values = byte_array(input);
                let mapped = array_map(values, x => {expr});
                return bytes_from(mapped);
            }}''')
        checks.append(f'write_stdout_bytes({name}(view));')
        checks.append(f'write_stdout_bytes({name}(copy_bytes(view)));')
    return '\n'.join(functions) + '''
        func brighten(x: U8) -> U8 { return to_u8((to_int(x) + 31) % 256); }
        func dim(x: U8) -> Int { return to_int(x) / 2; }
        func named(d: Bytes) -> Bytes {
            return bytes_from(array_map(array_map(byte_array(d), brighten), dim));
        }
        func fresh(d: Bytes) -> Bytes {
            let owned = copy_bytes(d);
            return mirror(lower(owned));
        }
        func shared(d: Bytes) -> Bytes {
            let b = copy_bytes(d);
            let alias = slice(b, 0, len(b));
            let result = mirror(b);
            write_stdout_bytes(alias);
            return result;
        }
        func repeat(d: Bytes) {
            let b = copy_bytes(d);
            for i in 0..3 { write_stdout_bytes(mirror(b)); }
            let c = copy_bytes(d);
            let rows = array_map([0,1,2], i => mirror(c));
            for item in rows { write_stdout_bytes(item); }
        }
        func effect(d: Bytes) -> Bytes {
            print(123);
            return mirror(d);
        }
        func main() {
            var xs: Array<U8> = [];
            for i in 0..820 { push(xs, to_u8((i * 181 + 97) % 256)); }
            let data = take_bytes(xs);
            for offset in [0, 1, 13, 31] {
                for n in SIZES {
                    let view = slice(data, offset, offset + n);
                    CHECKS
                    write_stdout_bytes(named(view));
                    write_stdout_bytes(fresh(view));
                    write_stdout_bytes(shared(view));
                    repeat(view);
                    var raw = byte_array(view);
                    let mapped = array_map(raw, brighten);
                    write_stdout_bytes(bytes_from(mapped));
                    write_stdout_bytes(mirror(take_bytes(raw)));
                    assert(len(raw) == 0, "take must empty the array");
                    write_stdout_bytes(view);
                }
            }
            write_stdout_bytes(effect(copy_bytes(encode_utf8("ABC"))));
        }
    '''.replace('SIZES', str(SIZES)).replace('CHECKS', '\n'.join(checks))


def oracle():
    tables = {k: bytes(map(f, range(256))) for k, (_, f) in CASES.items()}
    data = bytes((i * 181 + 97) % 256 for i in range(820))
    result = bytearray()
    for pos in (0, 1, 13, 31):
        for n in SIZES:
            view = data[pos:pos + n]
            for table in tables.values():
                result += view.translate(table) * 2
            bright = bytes((b + 31) % 256 for b in view)
            result += bytes(b // 2 for b in bright)
            result += view.lower().translate(tables['mirror'])
            result += view + view.translate(tables['mirror']) * 7
            result += bright + view.translate(tables['mirror']) + view
    return bytes(result) + b'123\n' + b'ABC'.translate(tables['mirror'])


class ByteMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust byte maps ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'main.sak'
        path.write_text(source(), 'ascii')
        cls.program = compile_source_file(path)
        cls.code = cls.program.emit_c()
        cls.expected = oracle()

    def body(self, name):
        return self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]

    def test_unique_only_and_no_hidden_effects(self):
        for name in CASES:
            body = self.body(name)
            self.assertIn('sk_packed_map(', body, name)
            self.assertNotIn('sk_byte_array(', body, name)
            self.assertNotIn('for (', body, name)
        self.assertIn('sk_translate_table(', self.body('fresh'))
        for name in ('scale', 'ceiling', 'square', 'lift', 'darken', 'reverse', 'negate', 'wash'):
            self.assertIn('sk_byte_product(', self.body(name))
        self.assertIn('sk_translate_table(', self.body('almost'))
        self.assertNotIn('sk_packed_map(', self.body('fresh'))
        self.assertNotIn('sk_byte_array(', self.body('named'))
        self.assertNotIn('sk_fn_8_brighten(', self.body('named'))
        for name in ('shared', 'repeat'):
            self.assertIn('sk_fn_6_mirror(', self.body(name))
        self.assertIn('sk_fn_6_effect(', self.body('main'))

    def test_integer_product_bounded_identity(self):
        from sakust.byte_map import normalized_product
        for p in range(255 * 256):
            t = p + 1
            self.assertEqual(p // 255, t * 257 >> 16)
            self.assertEqual(p // 255, (t + (t >> 8)) >> 8)
        for m in (0, 1, 17, 31, 127, 128, 191, 254, 255, None):
            for bias in (0, 1, 64, 127, 128, 253, 254):
                table = bytes((x * (x if m is None else m) + bias) // 255 for x in range(256))
                square, factor, add = normalized_product(table)
                self.assertEqual(table, bytes((x * (x if square else factor) + add) // 255 for x in range(256)))

    def test_tail_sizes_and_aliases_match_oracle_and_checked_code(self):
        for mode in ('default', 'SK_NO_AVX2', 'SK_MAP_SCALAR', 'checked'):
            with self.subTest(mode=mode), ExitStack() as stack:
                code = self.code
                flags = '#define SK_GC_STRESS 1\n'
                if mode == 'checked':
                    for name in ('pipeline', 'byte_map', 'BytePlans.transform'):
                        stack.enter_context(patch('sakust.codegen.' + name, return_value=None))
                    stack.enter_context(patch('sakust.codegen.join_bindings', side_effect=lambda f: f))
                    stack.enter_context(patch('sakust.codegen.proven_operations', return_value=set()))
                    code = self.program.emit_c()
                elif mode != 'default':
                    flags += f'#define {mode} 1\n'
                c = self.root / (mode + '.c')
                c.write_text(flags + code, 'ascii')
                exe = c.with_suffix('.exe')
                self.program.link(c, exe, 'native', ())
                p = subprocess.run([exe], capture_output=True, timeout=30)
                self.assertEqual((p.returncode, p.stderr), (0, b''))
                self.assertTrue(p.stdout == self.expected, (len(p.stdout), len(self.expected)))

    @unittest.skipUnless(ZIG and NODE, 'needs Zig and Node WASI')
    def test_portable_wasm32(self):
        wasm = build_executable(self.program, self.root / 'maps.wasm', 'wasm32-wasi')
        actual = subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], timeout=30)
        self.assertTrue(actual == self.expected, (len(actual), len(self.expected)))

    def test_overflow_narrowing_and_invalid_bytes_fall_back(self):
        path = self.root / 'checked.sak'
        path.write_text('''
            func main() {
                let data = read_stdin_bytes();
                let mode = arg_at(0);
                if mode == "add" {
                    write_stdout_bytes(bytes_from(array_map(byte_array(data),
                        x => (9223372036854775553 + to_int(x)) % 128)));
                }
                if mode == "div" {
                    write_stdout_bytes(bytes_from(array_map(byte_array(data), x => 20 / (255 - to_int(x)))));
                }
                if mode == "narrow" {
                    write_stdout_bytes(bytes_from(array_map(byte_array(data), x => to_u8(1 + to_int(x)))));
                }
                if mode == "byte" {
                    write_stdout_bytes(bytes_from(array_map(byte_array(data), x => 1 + to_int(x))));
                }
                if mode == "min" {
                    write_stdout_bytes(bytes_from(array_map(byte_array(data),
                        x => (-9223372036854775808 / (to_int(x) - 256)) % 128)));
                }
            }
        ''', 'ascii')
        p = compile_source_file(path)
        exe = build_executable(p, self.root / 'traps.exe')
        self.assertNotIn('sk_translate', p.emit_c())
        for mode, text in [('add', b'addition overflow'), ('div', b'division by zero'),
                           ('narrow', b'U8'), ('byte', b'byte must be'), ('min', b'division overflow')]:
            with self.subTest(mode=mode):
                self.assertEqual(subprocess.check_output([exe, mode], input=b'', timeout=15), b'')
                self.assertEqual(len(subprocess.check_output([exe, mode], input=b'\x00', timeout=15)), 1)
                bad = subprocess.run([exe, mode], input=b'\x00\xff', capture_output=True, timeout=15)
                self.assertEqual((bad.returncode, bad.stdout), (70, b''))
                self.assertIn(text, bad.stderr)

    def test_native_library_returns_independent_storage_and_recovers(self):
        path = self.root / 'mapper.sak'
        path.write_text('''
            pub func invert(d: Bytes) -> Bytes {
                return bytes_from(array_map(byte_array(d), x => 255 - to_int(x)));
            }
            pub func invert_copy(d: Bytes) -> Bytes { return invert(copy_bytes(d)); }
            pub func inc(d: Bytes) -> Bytes {
                return bytes_from(array_map(byte_array(d), x => 1 + to_int(x)));
            }
        ''', 'ascii')
        lib = self.root / (('' if os.name == 'nt' else 'lib') + 'mapper' + SUFFIX)
        build_library(path, ('invert', 'invert_copy', 'inc'), lib, python=True)
        subprocess.run([sys.executable, '-B', '-c', '''
import mapper
for i in range(100):
    data = bytes(range(256)) * i
    expected = data[::-1]
    a = mapper.invert(data)
    b = mapper.invert_copy(data)
    try:
        mapper.inc(bytes([255]))
    except mapper.SakustError as exc:
        assert 'byte must be' in str(exc)
    else:
        raise AssertionError('missing conversion failure')
    assert mapper.inc(bytes([0, 254])) == bytes([1, 255])
    assert a == b == expected and data == bytes(range(256)) * i
'''], cwd=self.root, check=True, timeout=30)
