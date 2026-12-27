"""Compare fused traversals with the original checked, eager evaluation."""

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


PIPELINES = '''
struct Reading { tag: String; n: Int; }
func bytes(data: Bytes, base: Int, low: Int) -> Int {
    return array_fold(array_map(array_filter(byte_array(data), x => to_int(x) > low),
        x => to_int(x) * 3), base, (sum, n) => sum + n);
}
func window(xs: Array<Int>, base: Int) -> Int {
    return array_fold(array_map(array_filter(xs, n => -12 <= n && n < 12),
        x => x * 3 - 7), base, (a, x) => a - x);
}
func same<T: Equatable>(xs: Array<T>, value: T) -> Bool {
    return array_any(array_filter(xs, a => a == value), b => b == value);
}
func records(xs: Array<Reading>, name: String) -> Array<String> {
    return array_map(array_filter(array_map(xs, r => Reading { tag: r.tag, n: r.n }),
        r => r.n > 1 && r.tag != name), r => r.tag);
}
func source() -> Array<Int> { print("once"); return [4, 1, 4, 2, 9]; }
func main() {
    print(bytes(bytes_from([0, 1, 2, 127, 128, 255]), 3, 2));
    print(bytes(encode_utf8(""), -9, 2));
    print(window([-13, -12, -3, 11, 12], 9));
    print(same([1, 4, 5], 4)); print(same([copy_text("x")], "y"));
    let selected = records([Reading { n: 2, tag: copy_text("a") }, Reading { n: 3, tag: "b" },
        Reading { n: 4, tag: copy_text("c") }, Reading { n: 1, tag: "d" }], "b");
    print(join(selected, copy_text("/")));
    let a = 2;
    let xs = array_filter(array_map(array_filter(source(), x => x >= a), n => n), y => y < 9);
    print(array_fold(xs, 0, (total, x) => total * 10 + x));
    print(array_any(array_filter(xs, x => x < 0), y => 1 / y == 0));
    print(array_all(array_filter(xs, x => x < 0), y => false));
    print(array_any(array_map([1, 0], n => n), x => 1 / x == 1));
    print(array_all(array_map([2, 0], n => n), x => 6 / x == 2));
    print(array_fold([1, 2], 0, (s, n) => s + array_fold(
        array_map(array_filter(xs, x => x > n), y => y), n, (count, y) => count + y)));
    let data = byte_array(encode_utf8("abc"));
    var out = array_map(array_filter(data, x => to_int(x) >= 98), x => x);
    out[0] = 0;
    print(data[1]); print(out[0]);
    defer print(bytes(encode_utf8("x"), 0, 1));
    { let a = 0; print(a); }
}
'''


EFFECTS = '''
func overwrite(a: Array<Int>) -> Int { a[1] = 7; return 3; }
func shrink(a: Array<Int>) -> Int { clear(a); return 1; }
func log(x: Int) -> Int { print(x); return x; }
func observer(x: Int, a: Array<Int>) -> Int { print(x); a[1] = 8; return x; }
func main() {
    var a = [1, 2];
    print(array_fold(array_map(a, x => x), overwrite(a), (s, x) => s + x));
    print(a[1]);
    print(array_fold(array_map(a, x => x), 0, (s, x) => s + observer(x, a)));
    print(a[1]);
    print(array_any(array_map(a, x => log(x)), y => true));
    print(array_fold(array_filter(a, x => x > 0), shrink(a), (s, n) => s + n));
    print(len(a));
    var b = [1, 2];
    defer array_map(array_filter(b, x => x > 0), y => log(y));
    b[1] = 42;
    let c = [2, 5];
    print(array_fold(array_map(c, x => x), 0, (s, n) => s + shrink(c)));
}
'''


FAILURES = '''
func shrink(a: Array<Int>) -> Int { clear(a); return 1; }
func main() {
    let mode = arg_at(0);
    let hi = 9223372036854775807;
    let lo = -9223372036854775808;
    let b = bytes_from([1, 255, 255, 0]);
    if mode == "add" { print(array_fold(byte_array(b), hi - 255, (s, x) => s + to_int(x))); }
    if mode == "subtract" { print(array_fold(byte_array(b), lo + 255, (s, x) => s - to_int(x))); }
    if mode == "positive" { print(array_fold(array_map(byte_array(b), x => to_int(x) - 2), hi, (s, n) => s + n)); }
    if mode == "negative" { print(array_fold(array_map(byte_array(b), x => to_int(x) - 2), lo, (s, n) => s + n)); }
    if mode == "eager" { print(array_any(array_map([1, 0], x => 1 / x), x => x == 1)); }
    if mode == "eager_filter" { print(array_all(array_filter([1, 0], x => 2 / x > 0), x => false)); }
    if mode == "order" { print(array_fold(array_map([1, 0], x => 1 / x), hi, (s, n) => s + n)); }
    if mode == "index" { let a = [3]; print(array_any(array_map([0, 1], x => a[x]), y => true)); }
    if mode == "cast" { print(array_all(array_map([0, 256], x => to_u8(x)), y => false)); }
    if mode == "overflow" { print(array_any(array_map([0, hi], x => x + 1), y => true)); }
    if mode == "escaped" {
        var a = array_filter([1, 2], x => x > 0 && x < 3);
        a[1] = hi;
        print(array_fold(a, 0, (s, n) => s + n));
    }
    if mode == "callback" { let a = [1, 2]; print(array_fold(a, 0, (s, x) => s + shrink(a))); }
    if mode == "boundary" {
        print(array_fold(byte_array(b), hi - 511, (s, x) => s + to_int(x)));
        print(array_fold(byte_array(b), lo + 511, (s, x) => s - to_int(x)));
        print(array_fold(array_filter(byte_array(b), x => x == 0), hi, (s, x) => s + to_int(x)));
        print(array_fold(array_map(byte_array(b), x => to_int(x) - 2), 0, (s, n) => s - n));
    }
}
'''


class ArrayFusionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust fusion ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def program(self, text):
        source = self.root / 'main.sak'
        source.write_text(text, 'utf-8')
        return compile_source_file(source)

    def pair(self, text):
        program = self.program(text)
        for name in ('eager', 'fused'):
            with ExitStack() as stack:
                if name == 'eager':
                    stack.enter_context(patch('sakust.codegen.join_bindings', side_effect=lambda fn: fn))
                    stack.enter_context(patch('sakust.codegen.pipeline', return_value=None))
                    stack.enter_context(patch('sakust.codegen.byte_loop', return_value=None))
                    stack.enter_context(patch('sakust.codegen.byte_test', return_value=None))
                    stack.enter_context(patch('sakust.codegen.additive_range', return_value=None))
                    stack.enter_context(patch('sakust.codegen.proven_operations', return_value=set()))
                code = program.emit_c()
            c = self.root / f'{name}.c'
            c.write_text('#define SK_GC_STRESS 1\n' + code, encoding='ascii')
            program.link(c, self.root / f'{name}.exe', 'native', ())

    def compare(self, *args, status=0):
        values = []
        for name in ('eager', 'fused'):
            p = subprocess.run([self.root / f'{name}.exe', *args], capture_output=True, timeout=20)
            self.assertEqual(p.returncode, status, (name, args, p.stdout, p.stderr))
            values.append((p.stdout, p.stderr))
        self.assertEqual(*values)
        return values[0]

    def test_gc_roots_follow_remaining_allocations_and_deferred_snapshots(self):
        source = '''
            func pure(bytes: Bytes) -> Int {
                return array_fold(array_map(byte_array(bytes), x => to_int(x)), 0, (s, x) => s + x);
            }
            func wrapper(data: Bytes) -> Int { return pure(data); }
            func fresh(data: Bytes) -> Int { return pure(copy_bytes(data)); }
            func copy(data: Bytes) -> Array<Int> { return array_map(byte_array(data), x => to_int(x)); }
            func deferred(data: Bytes) {
                defer array_fold(byte_array(data), 0, (s, x) => s + to_int(x));
            }
            func main() {
                let data = encode_utf8(copy_text("zoo"));
                print(wrapper(data)); print(fresh(data)); print(copy(data)[1]); deferred(data);
            }
        '''
        self.pair(source)
        self.assertEqual(self.compare(), (b'344\n344\n111\n', b''))
        code = self.program(source).emit_c()
        for name in ('pure', 'wrapper', 'copy', 'fresh', 'deferred'):
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertEqual('sk_gc_poll(' in body, name not in ('pure', 'wrapper'), name)
            self.assertEqual('sk_byte_array(' in body, name == 'deferred', name)

    def test_cardinality_keeps_only_observable_work_and_the_original_errors(self):
        src = '''
            func observe(i: Int) -> Int { print(i); return i; }
            func values() -> Array<Int> { print(90); return [0, 1, 2, 3]; }
            func lengths(b: Bytes, xs: Array<Int>) {
                print(len(byte_array(b)));
                print(len(array_map(byte_array(b), x => 17 - to_int(x))));
                print(len(array_filter(byte_array(b), x => x >= 128)));
                print(len(array_map(array_filter(xs, x => x >= 2), x => x)));
                print(len(array_filter(array_map(xs, x => x), x => x < 1)));
            }
            func run(data: Bytes) {
                var total = 0;
                for i, x in byte_array(data) {
                    let copy: U8 = x;
                    total = total + i + to_int(copy);
                    if i == 1 { continue; }
                    print(copy);
                }
                print(total);
                for x in byte_array(data) { total = total + to_int(x); }
                print(total);
            }
            func main() {
                let data = bytes_from([0, 127, 128, 255]);
                if arg_at(0) == "bad" {
                    print(len(array_map(array_filter(values(), x => x <= 2), x => 10 / (2 - x))));
                    return;
                }
                lengths(data, values());
                run(data);
                print(len(array_map(array_map(values(), x => observe(x)), y => y)));
                var xs = [1, 2, 3];
                defer print(len(array_filter(xs, x => x > 1)));
                clear(xs);
            }
        '''
        self.pair(src)
        self.assertEqual(self.compare('ok'), (b'90\n4\n4\n2\n2\n1\n0\n128\n255\n516\n1026\n90\n0\n1\n2\n3\n4\n2\n', b''))
        out, err = self.compare('bad', status=70)
        self.assertEqual(out, b'90\n')
        self.assertIn(b'division by zero', err)
        code = self.program(src).emit_c()
        for name in ('lengths', 'run'):
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertNotRegex(body, r'\bsk_(byte_array|array_make|gc_poll)\(')
            self.assertEqual(body.count(' = sk_byte_fold('), 1)

    def test_single_traversal_with_empty_and_nested_inputs(self):
        self.pair(PIPELINES)
        self.assertEqual(self.compare(), (b'1533\n-9\n42\ntrue\nfalse\na/c\nonce\n442\nfalse\ntrue\ntrue\nfalse\n21\n98\n0\n0\n360\n', b''))

    def test_eager_order_and_snapshot_for_side_effects(self):
        self.pair(EFFECTS)
        self.assertEqual(self.compare(), (b'6\n7\n1\n7\n8\n8\n1\n8\ntrue\n10\n0\n2\n1\n2\n', b''))

    def test_adjacent_lets_preserve_source_order_aliases_and_lexical_scope(self):
        source = '''
            func band_sum(data: Bytes, low: Int, high: Int) -> Int {
                let readings = byte_array(data);
                let selected = array_filter(readings, x => low <= to_int(x) && to_int(x) <= high);
                let values = array_map(selected, x => to_int(x));
                return array_fold(values, 0, (total, x) => total + x);
            }
            func indexed(data: Bytes) -> Int {
                var sum = 0;
                let items = byte_array(data);
                for i, x in items { sum = sum + i + to_int(x); }
                return sum;
            }
            func count(data: Bytes) {
                let bytes = byte_array(data);
                let keep = array_filter(bytes, x => x > 64);
                print(len(keep));
            }
            func log(x: Int) -> Int { print(x); return x; }
            func store(xs: Array<Int>) -> Int { xs[1] = 42; return log(7); }
            func main() {
                let input = bytes_from([0, 64, 127, 191, 255]);
                print(band_sum(input, 64, 191));
                print(indexed(input));
                count(input);
                var xs = [2, 3];
                let snapshot = array_map(xs, x => log(x));
                print(array_fold(snapshot, store(xs), (s, x) => s + x));
                let shared = array_filter(xs, x => x > 0);
                let length = len(shared);
                print(shared[length - 1]);
                let saved = array_map(xs, x => x);
                xs[0] = 5;
                print(array_fold(saved, 0, (s, x) => s + x));
                { let xs = array_map(xs, x => x); print(array_fold(xs, 0, (s, x) => s + x)); }
                var movable = byte_array(input);
                let first = len(movable);
                clear(movable);
                print(first + len(movable));
            }
        '''
        self.pair(source)
        self.assertEqual(self.compare(), (b'382\n647\n3\n2\n3\n7\n12\n42\n44\n47\n5\n', b''))
        program = self.program(source)
        code = program.emit_c()
        self.assertEqual(program.emit_c(), code)
        for name in ('band_sum', 'indexed', 'count'):
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertNotRegex(body, r'\bsk_(byte_array|array_make|gc_poll)\(')
            self.assertEqual(body.count(' = sk_byte_fold('), int(name != 'indexed'))

    def test_overflow_in_checked_suffix_and_eager_diagnostics(self):
        self.pair(FAILURES)
        self.assertEqual(self.compare('boundary'), (b'9223372036854775807\n-9223372036854775808\n9223372036854775807\n-503\n', b''))
        for message, modes in [
            (b'division by zero', ['eager', 'eager_filter', 'order']),
            (b'Array index out of bounds', ['callback', 'index']),
            (b'U8 value outside', ['cast']),
            (b'Int addition overflow', ['add', 'positive', 'negative', 'overflow', 'escaped']),
            (b'Int subtraction overflow', ['subtract']),
        ]:
            for mode in modes:
                with self.subTest(mode=mode):
                    stdout, stderr = self.compare(mode, status=70)
                    self.assertEqual(stdout, b'')
                    self.assertIn(message, stderr)

    def test_removes_only_unobservable_intermediate_arrays(self):
        code = self.program(PIPELINES).emit_c()
        for name in ('bytes', 'window', 'records'):
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertEqual(body.count('sk_array_make('), int(name == 'records'))
            self.assertNotIn('sk_byte_array(', body)
            self.assertNotIn('sk_array_get(', body)
            if name != 'records':
                self.assertIn('UINT64_C(', body)
                # Disjoint proven and checked ranges. A vector reduction
                # replaces the proven loop only for affine byte expressions.
                self.assertEqual(body.count('sk_byte_fold('), int(name == 'bytes'))
                self.assertEqual(body.count('for ('), 1 if name == 'bytes' else 2)
                self.assertEqual(body.count('sk_add(') + body.count('sk_sub('), 1)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_portable_loop_matches_native(self):
        program = self.program(PIPELINES)
        wasm = build_executable(program, self.root / 'fusion.wasm', 'wasm32-wasi')
        exe = build_executable(program, self.root / 'fusion.exe')
        self.assertEqual(subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], timeout=20),
                         subprocess.check_output([exe], timeout=15))
