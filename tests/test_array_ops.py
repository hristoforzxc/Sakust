"""Sequential typed array operations, including GC and worker boundaries."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.formatter import format_source
from sakust.source import CompileError, SourceFile


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
PIPELINE = '''
    func odd(n: Int) -> Bool { return n % 2 != 0; }
    func label(n: Int) -> String { return "#" + str(n); }
    func append(s: String, item: String) -> String { return s + "/" + item; }
    func main() {
        let data = [3, 0, -5, 3, 4];
        print(array_fold(array_map(array_filter(data, odd), label), "go", append));
        print(len(data));
    }
'''

LAMBDAS = '''
    func main() {
        let limit = 3;
        let xs = array_filter([0, 3, 4, 7, 4], n => n > limit);
        let label = copy_text("#");
        print(join(array_map(xs, (n) => label + str(n)), ","));
        print(array_fold(xs, 0, (total, n) => total * 10 + n));
        print(array_any(xs, n => n == 7));
        print(array_all(xs, n => n > limit));
    }
'''


class ArrayOperations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust arrays ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, source):
        path = self.root / 'main.sak'
        path.write_text(source, encoding='utf-8')
        return compile_source_file(path)

    def run_program(self, source, *, stress=False, code=0):
        program = self.compile(source)
        c, exe = self.root / 'main.c', self.root / 'main.exe'
        flags = '#define SK_GC_STRESS 1\n' if stress else ''
        c.write_text(flags + program.emit_c(), encoding='ascii')
        program.link(c, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, timeout=15)
        self.assertEqual(p.returncode, code, p.stderr)
        if not code:
            self.assertEqual(p.stderr, b'')
        return p

    def test_pipeline_preserves_order_duplicates_and_input(self):
        self.assertEqual(self.run_program(PIPELINE, stress=True).stdout, b'go/#3/#-5/#3\n5\n')

    def test_lambda_captures_with_order_and_duplicates(self):
        p = self.run_program(LAMBDAS, stress=True)
        self.assertEqual(p.stdout, b'#4,#7,#4\n474\ntrue\ntrue\n')

    def test_any_all_short_circuit_empty_and_named_predicates(self):
        p = self.run_program('''
            func positive(n: Int) -> Bool { print(n); return n > 0; }
            func values() -> Array<Int> { print("start"); return [1, 2, 0]; }
            func main() {
                print(array_any([], positive));
                print(array_all([], x => positive(x)));
                print(array_any([-1, 1, 2], positive));
                print(array_all([1, -2, 3], x => positive(x)));
                print(array_any(values(), n => 6 / n == 3));
                print(array_all(values(), n => 6 / n != 3));
                print(array_any([0, 0], n => n != 0));
                print(array_all([1, 1], positive));
            }
        ''')
        self.assertEqual(p.stdout, b'false\ntrue\n-1\n1\ntrue\n1\n-2\nfalse\nstart\ntrue\nstart\nfalse\nfalse\n1\n1\ntrue\n')

    def test_lambda_nested_captures_shadowing_and_expression_order(self):
        p = self.run_program('''
            func source() -> Array<Int> { print("source"); return [1, 3]; }
            func seed() -> String { print("seed"); return copy_text("s"); }
            func main() {
                let x = 100;
                let label = copy_text("x");
                let out = array_fold(source(), seed(), (s, x) =>
                    s + join(array_map([x, x + 1], y => label + str(x * y)), ":"));
                print(out);
                let nested = array_map([1, 2], x => array_map([x, 7], x => x * 3)[0] + x);
                print(nested[0]); print(nested[1]); print(x);
                print(array_all([[1, 2], [3]], xs => array_any(xs, x => x < 4)));
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'source\nseed\nsx1:x2x9:x12\n4\n8\n100\ntrue\n')

    def test_specialized_captures_and_result_hints(self):
        (self.root / 'scale.sak').write_text('''
            pub func times<T: Number>(xs: Array<T>, by: T) -> Array<T> {
                return array_map(xs, x => x * by);
            }
            pub func matches<T: Equatable>(xs: Array<T>, value: T) -> Bool {
                return array_any(xs, x => x == value);
            }
        ''', 'utf-8')
        p = self.run_program('''
            import scale;
            import std.result;
            func main() {
                print(scale.times([2, 7], 3)[1]);
                print(scale.times([0.5, 2.5], 1.5)[0]);
                print(scale.matches([1, 2], 3));
                print(scale.matches([copy_text("ok")], copy_text("ok")));
                let out: Array<Result<Int, String>> = array_map([3, 8], n => ::Ok(n));
                let last = array_fold([4, 5], out[0], (prev, x) => ::Ok(x));
                match last { Ok(n) { print(n); } Err(e) { eprint(e); } }
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'21\n0.75\nfalse\ntrue\n5\n')

    def test_expected_types_reach_filter_input_and_fold_seed(self):
        p = self.run_program('''
            import std.result;
            func nonempty(s: String) -> Bool { return len(s) > 0; }
            func keep(m: Map<String, Int>, n: Int) -> Map<String, Int> { m[str(n)] = n; return m; }
            func last() -> Result<Int, String> {
                return array_fold([1, 2], ::Ok(0), (a, n) => ::Ok(n));
            }
            func show(xs: Array<String>) { print(len(xs)); }
            func main() {
                let xs: Array<String> = array_filter([], s => len(s) > 0);
                print(len(xs));
                show(array_filter([], nonempty));
                let empty: Map<String, Int> = array_fold([1], {}, (m, n) => m);
                let by_id: Map<String, Int> = array_fold([7], {}, keep);
                print(len(empty)); print(by_id["7"]);
                let nested: Array<Result<Int, String>> =
                    array_filter(array_map([8], n => ::Ok(n)), x => true);
                match nested[0] { Ok(n) { print(n); } Err(e) { eprint(e); } }
                match last() { Ok(n) { print(n); } Err(e) { eprint(e); } }
                var labels: Array<String> = ["a"];
                labels = array_fold([1], [], (a, n) => [str(n)]);
                print(labels[0]);
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'0\n0\n0\n7\n8\n2\n1\n')

    def test_array_hints_do_not_coerce_or_leak_into_other_arguments(self):
        for code, reason in [
            ('let xs: Array<String> = array_filter([1], n => n > 0);', 'expected Array<String>, found Array<Int>'),
            ('let xs: Array<String> = array_map([], n => str(n + 1));', None),
            ('let xs: Array<String> = array_fold([], ["x"], (a, n) => [str(n + 1)]);', None),
            ('let xs: Array<String> = array_fold([1], [2], (a, n) => a);', 'expected Array<String>, found Array<Int>'),
            ('let x = array_fold([1], {}, (a, n) => a);', 'empty Map requires'),
            ('let x = array_fold([1], ::Ok(0), (a, n) => a);', 'cannot infer the enum type'),
        ]:
            with self.subTest(code=code):
                source = 'import std.result; func main() { ' + code + ' }'
                if reason is None:
                    self.compile(source)
                else:
                    with self.assertRaisesRegex(CompileError, reason):
                        self.compile(source)

    def test_lambda_result_diagnostic_points_to_the_body(self):
        for code, text in [
            ('let xs: Array<String> = array_filter(array_map([1], n => n + 2), x => true);', 'n + 2'),
            ('array_any([1], n => str(n));', 'str(n)'),
            ('array_fold([1], 0, (sum, n) => sum > n);', 'sum > n'),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(CompileError, 'type mismatch') as error:
                self.compile('func main() { ' + code + ' }')
            exc = error.exception
            self.assertEqual(exc.source.text[exc.span.start:exc.span.end], text)

    def test_defer_snapshots_values_and_shares_collections_through_propagation(self):
        p = self.run_program('''
            import std.result;
            func log(s: String) -> String { print(s); return copy_text(s); }
            func check() -> Result<Int, String> {
                var text = copy_text("old");
                var cols = [copy_text("a")];
                var indices = [0];
                defer array_map(indices, i => log(text + cols[i]));
                text = copy_text("new"); cols[0] = copy_text("b");
                push(cols, "c"); push(indices, 1);
                { let text = "shadow"; return ::Ok(std.result.integer("bad")?); }
            }
            func main() {
                match check() { Err(e) { print("error"); } Ok(n) { print(n); } }
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'oldb\noldc\nerror\n')

    def test_defer_nested_only_capture_and_no_late_lookup_on_shadowed_return(self):
        p = self.run_program('''
            func show(s: String) -> String { print(s); return s; }
            func work() -> String {
                var prefix = copy_text("before");
                defer array_map([2], x => array_map([3], y => show(prefix + str(x*y))));
                prefix = copy_text("after");
                { let prefix = copy_text("inside"); return prefix; }
            }
            func main() { print(work()); }
        ''', stress=True)
        self.assertEqual(p.stdout, b'before6\ninside\n')

    def test_alias_changes_and_current_value_survives_collection(self):
        p = self.run_program('''
            func erase(xs: Array<String>, s: String) -> Bool {
                xs[0] = copy_text("gone"); xs[1] = copy_text("later");
                push(xs, s); pop(xs);
                return copy_text(s) != "gone";
            }
            func main() {
                var xs = [copy_text("first"), copy_text("second")];
                print(join(array_filter(xs, s => erase(xs, s)), ":"));
                var stack = [1, 3, 5];
                print(array_fold([1, 2], 0, (a, n) => a + n * pop(stack)));
                print(len(stack));
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'first:later\n11\n1\n')

    def test_lambda_worker_effects_and_parallel_caller(self):
        p = self.run_program('''
            func work(n: Int) -> Bool {
                let ys = array_map([1, 2], x => str(n + x));
                return array_any(ys, y => y == "5");
            }
            func main() { for v in parallel_map([2, 3, 4, 5], 2, work) { print(v); } }
        ''', stress=True)
        self.assertEqual(p.stdout, b'false\ntrue\ntrue\nfalse\n')
        for pred in ['array_all([1], log)', 'array_any([1], x => log(x))',
                     'array_all([1], x => array_any([x], y => false && log(y)))']:
            with self.subTest(pred=pred), self.assertRaisesRegex(CompileError, "worker cannot call 'print'"):
                self.compile('''
                    func log(x: Int) -> Bool { print(x); return true; }
                    func work(n: Int) -> Bool { return ''' + pred + '''; }
                    func main() { parallel_map([1], 1, work); }
                ''')

    def test_lambda_diagnostics_and_no_escaping_closure(self):
        for code, reason in [
            ('let f = x => x;', 'only valid as the final callback'),
            ('array_filter([1], (a, b) => true);', 'expects 1 parameter, found 2'),
            ('array_fold([], 0, x => x);', 'expects 2 parameters, found 1'),
            ('array_any([], () => true);', 'expects 1 parameter, found 0'),
            ('array_fold([], 1, (x, x) => x);', 'already declared'),
            ('array_map([], x => print(x));', 'cannot return Unit'),
            ('array_all([1], x => x);', 'expected Bool, found Int'),
            ('array_any([1], x => str(x));', 'expected Bool, found String'),
            ('array_fold([], 0, (s, x) => s > x);', 'expected Int, found Bool'),
            ('array_map([], x => missing + x);', "unknown variable 'missing'"),
            ('array_map([], x => x); print(x);', "unknown variable 'x'"),
            ('array_map([1], x => std.result.integer(str(x))?);', 'cannot return from a lambda'),
            ('parallel_map([1], 2, x => x);', 'requires a named worker'),
            ('array_map([], x => y => x + y);', 'only valid as the final callback'),
            ('array_map([1], x => );', 'expected an expression'),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(CompileError, reason):
                self.compile('import std.result; func main() { ' + code + ' }')

    def test_lambda_gc_poll_limits_transient_allocations(self):
        program = self.compile('''
            func all(xs: Array<Int>) -> Bool { return array_all(xs, n => len(str(n)) > 0); }
            func main() {
                var xs: Array<Int> = []; reserve(xs, 60000);
                for i in 0..60000 { push(xs, i); }
                let name = copy_text("retained");
                print(all(xs)); print(name);
            }
        ''')
        c, exe = self.root / 'meter.c', self.root / 'meter.exe'
        c.write_text((ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + program.emit_c(), 'ascii')
        program.link(c, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout), (0, b'true\nretained\n'), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=[1-9]\d* live=0\s*$')

    def test_lambda_formatter_preserves_grouped_arithmetic_and_comments(self):
        raw = 'func main(){let z=array_fold([1,2],0,(a,x)=>a+(x));print(array_any([z],n=>/* hi */n>=1));}'
        pretty = format_source(SourceFile('example.sak', raw))
        self.assertIn('array_fold([1, 2], 0, (a, x) => a + (x))', pretty)
        self.assertIn('array_any([z], n => /* hi */ n >= 1)', pretty)
        self.assertEqual(pretty, format_source(SourceFile('example.sak', pretty)))
        self.assertEqual(self.run_program(pretty).stdout, b'true\n')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_lambda_captures_and_predicates_on_wasi(self):
        wasm = build_executable(self.compile(LAMBDAS), self.root / 'captures.wasm', 'wasm32-wasi')
        p = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                           capture_output=True, cwd=self.root, timeout=25)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'#4,#7,#4\n474\ntrue\ntrue\n', b''))

    def test_source_seed_and_callback_order_empty_and_noncommutative_fold(self):
        run = self.run_program('''
            func data() -> Array<Int> { print("data"); return [2, 4, 1]; }
            func seed() -> Int { print("seed"); return 0; }
            func digit(a: Int, b: Int) -> Int { print(b); return 10 * a + b; }
            func zero(x: Int) -> Bool { print(x); return false; }
            func bump(x: Int) -> Int { print(x); return x + 1; }
            func main() {
                print(array_fold(data(), seed(), digit));
                print(array_fold([], seed(), digit));
                print(len(array_map([], bump)));
                print(len(array_filter([], zero)));
                print(len(array_filter(array_map(data(), bump), zero)));
            }
        ''')
        self.assertEqual(run.stdout, b'data\nseed\n2\n4\n1\n241\nseed\n0\n0\n0\ndata\n2\n4\n1\n3\n5\n2\n0\n')

    def test_imported_generics_and_callback_specialization(self):
        (self.root / 'ops.sak').write_text('''
            pub func twice<T: Number>(x: T) -> T { return x + x; }
            pub func add<T: Number>(a: T, b: T) -> T { return a + b; }
        ''', encoding='utf-8')
        run = self.run_program('''
            import ops;
            import std.result;
            func sum<T: Number>(xs: Array<T>, init: T) -> T {
                return array_fold(array_map(xs, ops.twice), init, ops.add);
            }
            func main() {
                print(sum([2, 3], 10)); print(sum([1.25, 2.5], 0.25));
                match std.result.collect(array_map(["12","-3"], std.result.integer)) {
                    Ok(ns) { print(sum(ns, 0)); } Err(e) { eprint(e); }
                }
            }
        ''', stress=True)
        self.assertEqual(run.stdout, b'20\n7.75\n18\n')

    def test_nested_alias_and_captured_defer(self):
        run = self.run_program('''
            func keep(xs: Array<String>) -> Bool { return len(xs) != 0; }
            func add(xs: Array<String>, x: String) -> Array<String> {
                push(xs, copy_text(x)); return xs;
            }
            func show(s: String) -> String { print(s); return s; }
            func main() {
                var input = [[copy_text("a")], [copy_text("b")]];
                var kept = array_filter(input, keep);
                var first = kept[0]; push(first, "c"); pop(kept);
                print(len(input)); print(join(input[0], ":"));
                var seed: Array<String> = [];
                let result = array_fold(input[0], seed, add);
                defer array_map(result, show);
                push(seed, copy_text("d"));
                print("before");
            }
        ''', stress=True)
        self.assertEqual(run.stdout, b'2\na:c\nbefore\na\nc\nd\n')

    def test_current_item_and_partial_results_survive_collection(self):
        run = self.run_program('''
            struct Row { text: String; parent: Array<Row>; }
            func save(row: Row) -> String {
                var parent = row.parent;
                parent[0] = Row { text: "gone", parent: [] };
                return copy_text(row.text);
            }
            func main() {
                var xs: Array<Row> = [];
                push(xs, Row { text: copy_text("first"), parent: xs });
                push(xs, Row { text: copy_text("second"), parent: xs });
                print(join(array_map(xs, save), ":"));
            }
        ''', stress=True)
        self.assertEqual(run.stdout, b'first:second\n')

    def test_fold_reads_later_updates_but_does_not_visit_appended_elements(self):
        run = self.run_program('''
            func append(xs: Array<Int>, n: Int) -> Array<Int> {
                xs[1] = 9; push(xs, n); return xs;
            }
            func main() {
                var xs = [1, 2, 3];
                for n in array_fold(xs, xs, append) { print(n); }
            }
        ''')
        self.assertEqual(run.stdout, b'1\n9\n3\n1\n9\n3\n')
        bad = self.run_program('''
            func shorten(xs: Array<Int>, n: Int) -> Array<Int> { pop(xs); return xs; }
            func main() { var xs = [1, 2]; array_fold(xs, xs, shorten); }
        ''', code=70)
        self.assertIn(b'Array index out of bounds', bad.stderr)

    def test_callback_calls_checked_inside_workers(self):
        ok = self.run_program('''
            func square(n: Int) -> Int { return n*n; }
            func calc(n: Int) -> Int { return array_map([n], square)[0]; }
            func main() { print(parallel_map([5], 1, calc)[0]); }
        ''')
        self.assertEqual(ok.stdout, b'25\n')
        for expr in ['array_map([n], leak)', 'array_filter([n], select)', 'array_fold([n], 0, plus)']:
            with self.subTest(expr=expr), self.assertRaisesRegex(CompileError, "worker cannot call 'print'"):
                self.compile('''
                    func leak(i: Int) -> Int { print(i); return i; }
                    func select(i: Int) -> Bool { return leak(i) == 1; }
                    func plus(a: Int, b: Int) -> Int { return a + leak(b); }
                    func work(n: Int) -> Int { defer ''' + expr + '''; return n; }
                    func main() { parallel_map([1], 1, work); }
                ''')

    def test_fold_alone_keeps_gc_roots_through_transitive_callbacks(self):
        p = self.run_program('''
            func add(s: String, n: Int) -> String { return s + str(n); }
            func combine(xs: Array<Int>, s: String) -> String { return array_fold(xs, s, add); }
            func main() {
                let name = copy_text("saved");
                print(combine([1, 2, 3], copy_text("s")));
                print(name);
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b's123\nsaved\n')

    def test_short_circuit_and_propagation_skip_the_callback(self):
        p = self.run_program('''
            import std.result;
            func plus(x: Int) -> Int { print("called"); return x + 1; }
            func produce() -> Result<Array<Int>, String> { return ::Err("no input"); }
            func transform() -> Result<Array<Int>, String> {
                defer print("cleanup");
                return ::Ok(array_map(produce()?, plus));
            }
            func main() {
                if false && len(array_map([1], plus)) > 0 { print(0); }
                match transform() { Ok(xs) { print(len(xs)); } Err(e) { print(e); } }
            }
        ''', stress=True)
        self.assertEqual(p.stdout, b'cleanup\nno input\n')

    def test_diagnostics_for_invalid_inputs_callbacks_and_results(self):
        (self.root / 'ops.sak').write_text('func secret(x: Int) -> Int { return x; }', encoding='utf-8')
        for expr, reason in [
            ('array_map(2, echo)', 'requires an Array'), ('array_map([1], echo(1))', 'function name'),
            ('array_map([1], missing)', 'unknown function'), ('array_map([1], ops.secret)', 'private'),
            ('array_map([1], sink)', 'cannot return Unit'), ('array_filter([1], echo)', 'expected Bool, found Int'),
            ('array_map([1], two)', 'expects 2 arguments'), ('array_fold([1], echo)', 'expects 3 arguments'),
            ('array_fold([1], false, two)', 'expected Int, found Bool'),
            ('array_fold([1], 0, wrong)', 'expected Int, found String'),
            ('array_filter([1], text)', 'expected String, found Int'),
            ('array_fold([1], sink(1), two)', 'cannot be Unit'),
        ]:
            with self.subTest(expr=expr), self.assertRaisesRegex(CompileError, reason):
                self.compile('''import ops;
                    func echo(x: Int) -> Int { return x; }
                    func sink(x: Int) {}
                    func two(a: Int, b: Int) -> Int { return a + b; }
                    func wrong(a: Int, b: Int) -> String { return str(a+b); }
                    func text(s: String) -> Bool { return s == ""; }
                    func main() { ''' + expr + '; }')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_sequential_pipeline_runs_without_threads_on_wasi(self):
        wasm = build_executable(self.compile(PIPELINE), self.root / 'ops.wasm', 'wasm32-wasi')
        p = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                           capture_output=True, cwd=self.root, timeout=25)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'go/#3/#-5/#3\n5\n', b''))
