"""Fixed-width integer storage, checked arithmetic and explicit widening."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.library import Library
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
KINDS = {'U8': (0, 255), 'I8': (-128, 127), 'U16': (0, 65535), 'I16': (-32768, 32767),
         'U32': (0, 4294967295), 'I32': (-2147483648, 2147483647)}


class IntegerStorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust integers ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.exe = self.root / 'test.exe'

    def compile(self, text, *, library=False):
        path = self.root / 'main.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path, library=library)

    def build(self, text, prefix=''):
        program = self.compile(text)
        c = self.root / 'test.c'
        c.write_text(prefix + program.emit_c(), encoding='ascii')
        program.link(c, self.exe, 'native', ())

    def run_ok(self, *args, expected, command=None):
        run = subprocess.run([*(command or [self.exe]), *args], capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, expected, b''))

    def bounds(self):
        sections, expected = [], []
        for kind, (low, high) in KINDS.items():
            name = kind.lower()
            sections.append(f'''
                {{
                    let a: {kind} = {low};
                    let b: {kind} = {high};
                    let small: {kind}Result = try_to_{name}(to_int(a) - 1);
                    let large = try_to_{name}(to_int(b) + 1);
                    assert(!small.ok && len(small.error) > 0 && small.value == 0, "small");
                    assert(!large.ok && len(large.error) > 0 && large.value == 0, "large");
                    let ok = try_to_{name}({high});
                    assert(ok.ok && ok.error == "" && ok.value == b, "high");
                    assert(to_{name}(to_int(a)) == a && a < b && {low} == a, "low");
                    assert(str(a) == f"{{a}}" && show(b) == str(b), "str");
                    var xs: Array<{kind}> = [{low}, {high}, 2];
                    xs[2] = twice(xs[2]);
                    let next = if a == 0 {{ b }} else {{ a }};
                    print(f"{{a}}/{{b}} {{xs[2]}} {{next}} {{b % 7}}");
                    defer print(a);
                    print(b);
                }}
            ''')
            expected.extend([f'{low}/{high} 4 {high if low == 0 else low} {high % 7}', str(high), str(low)])
        text = '''
            func twice<T: Number>(x: T) -> T { return x + x; }
            func show<T: Ordered>(x: T) -> String { return f"{x}"; }
            func main() {
        ''' + ''.join(sections) + '}'
        return text, ('\n'.join(expected) + '\n').encode()

    def test_all_boundaries_and_formatting(self):
        text, output = self.bounds()
        self.build(text, '#define SK_GC_STRESS 1\n')
        self.run_ok(expected=output)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_limits(self):
        text, output = self.bounds()
        module = build_executable(self.compile(text), self.root / 'narrow.wasm', 'wasm32-wasi')
        self.run_ok(expected=output, command=[NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module])

    def test_no_implicit_conversion_or_out_of_range_constant(self):
        for kind, (low, high) in KINDS.items():
            for body, error in [
                (f'let x: {kind} = {low - 1};', f'outside the {kind} range'),
                (f'let x: {kind} = {high + 1};', f'outside the {kind} range'),
                (f'let x: Array<{kind}> = [0, {high + 1}];', f'outside the {kind} range'),
                (f'let x: {kind} = 0; print(x + {high + 1});', f'outside the {kind} range'),
                (f'let x: {kind} = 0; print({low - 1} < x);', f'outside the {kind} range'),
                (f'let n = 5; let x: {kind} = n;', f'expected {kind}, found Int'),
                (f'let x: {kind} = 5; let y: Int = x;', f'expected Int, found {kind}'),
                (f'let x: {kind} = 5; print(x + len("x"));', f'expected {kind}, found Int'),
                (f'let x: {kind} = 1; print([3][x]);', f'expected Int, found {kind}'),
            ]:
                with self.subTest(body=body), self.assertRaisesRegex(CompileError, error):
                    self.compile('func main() { ' + body + ' }')
        for body in ['let a: U16 = 1; let b: U8 = 2; print(a + b);',
                     'let a: U32 = 1; let b: I32 = 1; print(a == b);']:
            with self.assertRaisesRegex(CompileError, 'expected U'):
                self.compile('func main() { ' + body + ' }')

    def test_arithmetic_never_wraps_and_checks_survive_loop_optimization(self):
        cases = {
            'add': ('let n: U8 = 255; print(n + 1);', 'U8'),
            'sub': ('let n: I16 = -32768; print(n - 1);', 'I16'),
            'multiply': ('let n: U32 = 4294967295; print(n * n);', 'U32'),
            'promotion': ('let n: U16 = 65535; print(n * n);', 'U16'),
            'wide': ('let n: I32 = -2147483648; print(n * n);', 'I32'),
            'negate': ('let n: I8 = -128; print(-n);', 'I8'),
            'unsigned': ('let n: U32 = 1; print(-n);', 'U32'),
            'divide': ('let n: I32 = -2147483648; print(n / -1);', 'I32'),
            'zero': ('let n: U16 = 10; print(n / 0);', 'division by zero'),
            'remainder': ('let n: I8 = 10; print(n % 0);', 'division by zero'),
            'intermediate': ('let x: U8 = (255 + 1) - 1; print(x);', 'U8'),
            'fold': ('var i: U8 = 0; var total: U8 = 0; '
                     'while i < 30 { total = total + i; i = i + 1; } print(total);', 'U8'),
            'generic': ('let x: I8 = 70; print(twice(x));', 'I8'),
            'runtime': ('print(to_i8(parse_int(arg_at(1))));', 'I8'),
        }
        branches = ''.join(f'if op == "{name}" {{ {body} }}' for name, (body, _) in cases.items())
        self.build('func twice<T: Number>(x: T) -> T { return x + x; } '
                   'func main() { let op = arg_at(0); ' + branches + '''
                       let x: I32 = -2147483648;
                       let y: I8 = -13;
                       let z: U32 = 4294967295;
                       print(x % -1); print(y / 5); print(y % 5); print(z / 2);
                       print(if op == "ok" { z } else { z + 1 });
                   }''')
        self.run_ok('ok', expected=b'0\n-2\n-3\n2147483647\n4294967295\n')
        for name, (_, diagnostic) in cases.items():
            with self.subTest(name=name):
                run = subprocess.run([self.exe, name, '128'], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70, b''), run.stderr)
                self.assertIn(diagnostic, run.stderr.decode())

    def test_mutable_byte_arrays_are_independent_snapshots(self):
        self.build('''
            func main() {
                var data = byte_array(slice(encode_utf8("start"), 1, 4));
                let first = bytes_from(data);
                data[0] = 255;
                push(data, 0);
                let second = bytes_from(data);
                clear(data);
                assert(len(bytes_from(data)) == 0, "empty data");
                assert(len(byte_array(bytes_from([]))) == 0, "empty bytes");
                var other = byte_array(second);
                other[0] = 42;
                for i in 0..900 { let s = copy_bytes(first); }
                write_stdout_bytes(first + second + bytes_from(other));
            }
        ''', '#define SK_GC_STRESS 1\n')
        self.run_ok(expected=b'tar\xffar\0*ar\0')

    def test_packed_records_and_sequential_and_parallel_transforms(self):
        self.build('''
            struct Entry<T> { seq: U32; pending: U16; flags: U8; adjustment: T; }
            func make(n: U8) -> Entry<I8> {
                return Entry<I8> { seq: 4294967295, pending: 65535, flags: n, adjustment: -128 };
            }
            func read(row: Entry<I8>) -> U8 {
                assert(row.seq == 4294967295 && row.pending == 65535 && row.adjustment == -128, "row");
                return row.flags;
            }
            func main() {
                var xs: Array<U8> = [];
                for i in 0..5000 { push(xs, to_u8(i % 256)); }
                var rows = parallel_map(xs, 4, make);
                rows[1] = make(255);
                xs[1] = 255;
                assert(bytes_from(parallel_map(rows, 3, read)) == bytes_from(xs), "parallel");
                let odd = array_filter(xs, n => n % 2 == 1);
                let values = array_map(odd, n => to_int(n));
                print(array_fold(values, 0, (a, b) => a + b));
                print(pop(rows).flags);
            }
        ''', '#define SK_GC_STRESS 1\n')
        total = sum(i % 256 for i in range(1, 5000, 2)) + 254
        self.run_ok(expected=f'{total}\n{4999 % 256}\n'.encode())

    def test_arrays_use_exact_element_width_under_a_heap_budget(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
        prefix = '#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 10000000\n' + meter + '\n'
        code = []
        lengths = {kind: int(kind[1:]) // 8 for kind in KINDS}
        lengths.update(Int=8, Header=8)
        for kind in lengths:
            value = 'Header { seq: 42, size: 18, x: 0, y: -1 }' if kind == 'Header' else '42'
            code.append(f'''
                if arg_at(0) == "{kind}" {{
                    var a: Array<{kind}> = [];
                    reserve(a, 1000000);
                    for i in 0..1000000 {{ push(a, {value}); }}
                    print(len(a)); print(a[999999]{'.seq' if kind == 'Header' else ''}); return;
                }}
            ''')
        self.build('struct Header { seq: U32; size: U16; x: U8; y: I8; } '
                   'func main() {' + ''.join(code) + '}', prefix)
        for kind, width in lengths.items():
            with self.subTest(kind=kind):
                p = subprocess.run([self.exe, kind], capture_output=True, timeout=20)
                self.assertEqual((p.returncode, p.stdout), (0, b'1000000\n42\n'), p.stderr)
                match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', p.stderr)
                self.assertIsNotNone(match, p.stderr)
                self.assertTrue(0 <= int(match[1]) - width * 1000000 < 4096, p.stderr)

    def maps(self):
        blocks = []
        for kind, (low, high) in KINDS.items():
            blocks.append(f'''
                {{
                    var table: Map<{kind}, {kind}> = {{{high}: {low}}};
                    for i in 0..120 {{
                        let key = to_{kind.lower()}(i);
                        table[key] = key + 1;
                    }}
                    table[0] = 7;
                    assert(has(table, 1) && table[0] == 7 && table[{high}] == {low}, "fixed key");
                    assert(!has(table, 124) && get_or(table, 124, 15) == 15, "missing key");
                    var n = 0;
                    for key, value in table {{
                        if n == 0 {{ assert(key == {high} && value == {low}, "first"); }}
                        else {{ assert(to_int(key) == n - 1 && (n == 1 || to_int(value) == n), "order"); }}
                        n = n + 1;
                    }}
                    assert(n == 121, "rehash");
                }}
            ''')
        return 'func main() {' + ''.join(blocks) + '''
            var counts: Map<I8, Int> = {};
            for i in 0..2000 {
                let key = to_i8((i % 256) - 128);
                counts[key] = get_or(counts, key, 0) + 1;
            }
            print(counts[-128]); print(counts[127]);
        }'''

    def test_map_keys_values_rehash_and_insertion_order(self):
        self.build(self.maps(), '#define SK_GC_STRESS 1\n')
        self.run_ok(expected=b'8\n7\n')

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_map_keys_values_rehash_and_order(self):
        module = build_executable(self.compile(self.maps()), self.root / 'maps.wasm', 'wasm32-wasi')
        self.run_ok(expected=b'8\n7\n', command=[NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module])

    def test_contextual_arithmetic_and_nested_choices_are_symmetric(self):
        self.build('''
            func check(x: I8) -> I8 { return -(1 + 2) + x; }
            func main() {
                let x: I8 = 7;
                let a = (1 + 2) * 2 + x;
                let b = x + (1 + 2) * 2;
                let c = if true { if false { 1 } else { -128 } } else { x };
                let d = if false { 3 } else if true { 1 + 2 } else { x };
                let e: U8 = if false { (255 + 1) - 1 } else { 7 };
                let f: I8 = -(1 + 2);
                print(to_int(a) + to_int(b)); print(c); print(to_int(d));
                print(check(7)); print(e); print(f);
                print(if false { 2 } else { x } == (3 + 4));
            }
        ''')
        self.run_ok(expected=b'26\n-128\n3\n4\n7\n-3\ntrue\n')
        for part in ('let y = (256 - 1) + x;', 'let y = if true { 1 } else if false { 256 } else { x };'):
            with self.subTest(part=part), self.assertRaisesRegex(CompileError, 'outside the U8 range'):
                self.compile('func main() { let x: U8 = 1; ' + part + ' }')
        for part in ('let y = (n + 1) + x;', 'let y = if true { n } else { x };'):
            with self.subTest(part=part), self.assertRaisesRegex(CompileError, 'expected Int, found U8'):
                self.compile('func main() { let x: U8 = 1; let n = 4; ' + part + ' }')

    def test_emit_only_needed_conversions_and_layouts(self):
        empty = self.compile('func main() { print(1); }').emit_c()
        for name in KINDS:
            self.assertNotIn('sk_to_' + name.lower() + '(', empty)
            self.assertNotIn('sk_try_to_' + name.lower() + '(', empty)
            self.assertNotIn('_' + name + 'Result', empty)
        self.assertNotIn('sk_mul_u32(', empty)
        code = self.compile('func main() { let n: U8 = 3; print(n + n); }').emit_c()
        self.assertNotIn('sk_to_u8(', code)  # Both operands have the exact value 3.
        code = self.compile('func twice(n: U8) -> U8 { return n + n; } func main() { print(twice(3)); }').emit_c()
        self.assertIn('sk_to_u8(', code)
        self.assertNotIn('sk_try_to_u8(', code)
        self.assertNotIn('_U8Result', code)
        self.build('''
            struct Box { status: I16Result; }
            func choose(f: Bool) -> U32Result {
                return if f { try_to_u32(42) } else { U32Result { ok: false, value: 1, error: "err" } };
            }
            func main() {
                let m: Map<U8, Array<I8Result>> = {};
                let a = Box { status: I16Result { ok: true, value: -500, error: "" } };
                print(a.status.value); print(choose(true).value); print(len(m));
            }
        ''')
        self.run_ok(expected=b'-500\n42\n0\n')

    def test_seeded_arithmetic_and_comparison_against_integer_oracle(self):
        # Drive the emitted code with input unknown at compile time. Python's
        # // rounds down, so calculate the truncating quotient explicitly.
        rng = random.Random(120497)
        inputs, expected, branches = [], [], []
        for kind, (low, high) in KINDS.items():
            conv = 'to_' + kind.lower()
            branches.append(f'''
                if fields[0] == "{kind}" {{
                    let a = {conv}(parse_int(fields[1]));
                    let b = {conv}(parse_int(fields[2]));
                    let op = fields[3];
                    let value = if op == "+" {{ a + b }} else if op == "-" {{ a - b }}
                                else if op == "*" {{ a * b }} else if op == "/" {{ a / b }} else {{ a % b }};
                    print(f"{{value}} {{a < b}} {{a == b}} {{a >= b}}");
                }}
            ''')
            boundary = [low, low + 1, 0, 1, high - 1, high] + ([-1] if low < 0 else [])
            pairs = [(a, b) for a in boundary for b in boundary]
            pairs.extend((rng.randint(low, high), rng.randint(low, high)) for _ in range(250))
            pairs.extend((rng.randint(max(-100, low), 100), rng.randint(max(-100, low), 100)) for _ in range(50))
            for a, b in pairs:
                values = {'+': a + b, '-': a - b, '*': a * b}
                if b:
                    quotient = (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
                    values.update({'/': quotient, '%': a - b * quotient})
                for op, value in values.items():
                    if low <= value <= high:
                        inputs.append(f'{kind} {a} {b} {op}\n')
                        expected.append(f'{value} {a < b} {a == b} {a >= b}\n'.lower())
        self.assertGreater(len(inputs), 5000)
        self.build('''func main() {
            for row in lines(read_stdin()) {
                let fields = words(row);
        ''' + ''.join(branches) + '} }')
        result = subprocess.run([self.exe], input=''.join(inputs).encode(), capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        self.assertListEqual(result.stdout.splitlines(), ''.join(expected).encode().splitlines())

    def test_filled_arrays_preserve_evaluation_order_and_references(self):
        self.build('''
            struct Row<T> { id: U32; amount: T; title: String; tags: Array<I16>; }
            func size() -> Int { print("size"); return 10000; }
            func seed() -> Row<I8> {
                print("seed");
                return Row<I8> { id: 4294967295, amount: -128, title: "a" + str(42), tags: [33, -7] };
            }
            func init<T>(n: Int, value: T) -> Array<T> { return array_filled(n, value); }
            func main() {
                var rows = array_filled(size(), seed());
                let ignored = array_filled(0, seed());
                print(len(ignored));
                var first = rows[0];
                first.amount = 42;
                rows[0] = first;
                var tags = rows[1].tags;
                push(tags, -1234);
                for i in 0..1000 { let garbage = array_filled(50, "t" + str(i)); }
                let last = pop(rows);
                print(f"{last.id} {last.amount} {last.title} {last.tags[2]} {rows[0].amount}");
                var bytes: Array<U8> = array_filled(65539, 255);
                bytes[0] = 128;
                print(byte_at(bytes_from(bytes), 0)); print(bytes[65538]);
                var empty: Array<U8> = array_filled(0, 0);
                push(empty, 101); print(empty[0]);
                var nested: Array<Array<U16>> = array_filled(3, [1, 65535]);
                print(nested[2][1]);
                let dicts: Array<Map<I8, U32>> = array_filled(5, {});
                print(len(dicts[4]));
                let flags = init(13, true); print(flags[12]);
                let costs = array_filled(127, 3.75); print(costs[63]);
            }
        ''', '#define SK_GC_STRESS 1\n')
        self.run_ok(expected=b'size\nseed\nseed\n0\n4294967295 -128 a42 -1234 42\n128\n255\n101\n65535\n0\ntrue\n3.75\n')

    def test_filled_arrays_check_length_type_and_byte_size(self):
        for part, error in [
            ('array_filled(1);', 'expects 2 arguments'),
            ('array_filled<Int>(1, 2);', 'not generic'),
            ('array_filled(true, 3);', 'expected Int, found Bool'),
            ('array_filled(3, print(8));', 'Unit'),
            ('let x: Array<U8> = array_filled(3, 256);', 'outside the U8 range'),
            ('let n = 5; let x: Array<U8> = array_filled(2, n);', 'expected Array<U8>, found Array<Int>'),
        ]:
            with self.subTest(part=part), self.assertRaisesRegex(CompileError, error):
                self.compile('func main() { ' + part + ' }')
        self.build('''func main() {
            let data = array_filled(parse_int(arg_at(0)), 123);
            print(len(data));
        }''')
        for size in ('-1', '9223372036854775807', '2305843009213693951'):
            with self.subTest(size=size):
                p = subprocess.run([self.exe, size], capture_output=True, timeout=10)
                self.assertEqual((p.returncode, p.stdout), (70, b''))
                self.assertIn(b'Array', p.stderr)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_filled_arrays_check_before_converting_to_wasi_size_t(self):
        module = build_executable(self.compile('''
            func main() {
                let data: Array<U8> = array_filled(parse_int(arg_at(0)), 255);
                print(len(data)); print(data[0]);
            }
        '''), self.root / 'filled.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module]
        self.run_ok('65537', expected=b'65537\n255\n', command=command)
        for bad in ('-1', '4294967297', '4294967295'):
            p = subprocess.run([*command, bad], capture_output=True, timeout=15)
            self.assertEqual((p.returncode, p.stdout), (70, b''), p.stderr)
            self.assertIn(b'Array', p.stderr)

    def test_public_abi_uses_exact_widths_and_keeps_int_and_bool_layouts(self):
        for kind, name in [('U8', 'uint8_t'), ('I8', 'int8_t'), ('U16', 'uint16_t'), ('I16', 'int16_t'),
                           ('U32', 'uint32_t'), ('I32', 'int32_t'), ('Int', 'int64_t'), ('Bool', 'uint8_t')]:
            with self.subTest(kind=kind):
                app = self.compile(f'pub func echo(x: {kind}) -> {kind} {{ return x; }}', library=True)
                for wasm in (False, True):
                    abi = Library.select(app, 'lib', ('echo',), wasm=wasm)
                    self.assertIn(f'int32_t sakust_lib_echo({name} arg0, {name} *result);', abi.header())
                native = 'bool' if kind == 'Bool' else name
                adapter = self.compile(f'extern func echo(x: {kind}) -> {kind}; func main() {{}}')
                self.assertIn(f'extern {native} sakust_ffi_echo({native});', adapter.emit_header())
