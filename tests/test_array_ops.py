"""Sequential typed array operations, including GC and worker boundaries."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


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
