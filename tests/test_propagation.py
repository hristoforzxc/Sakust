"""Postfix ? returns from one function, preserving evaluation order and cleanup."""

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
NODE = shutil.which('node')
PORTABLE = (ROOT / 'tests/propagation.sak').read_text(encoding='utf-8')
EXPECTED = b'30\ninvalid decimal Int\n0\nInt parsing overflow\nexpected two numbers\n0\n-1\n'


class PropagationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust question ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path)

    def output(self, text):
        try:
            compiled = self.compile(text)
        except CompileError as error:
            self.fail(error.format())
        source = self.root / 'app.c'
        source.write_text('#define SK_GC_STRESS 1\n' + compiled.emit_c(), encoding='ascii')
        exe = self.root / 'app.exe'
        compiled.link(source, exe, 'native', ())
        p = subprocess.run([exe], cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual((p.returncode, p.stderr), (0, b''), p.stderr)
        return p.stdout

    def test_workers_return_individual_errors_and_option_preserves_zero(self):
        self.assertEqual(self.output(PORTABLE), EXPECTED)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_propagates_both_standard_enums(self):
        path = build_executable(self.compile(PORTABLE), self.root / 'app.wasm', 'wasm32-wasi')
        p = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', path],
                           cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, EXPECTED, b''))

    def test_first_failure_skips_later_arguments_and_unregistered_defer(self):
        out = self.output('''
            import std.result;
            func step(n: Int, fail: Int) -> Result<Int, String> {
                print(n);
                if n == fail { return Result<Int, String>::Err("failure-" + str(n)); }
                return Result<Int, String>::Ok(n);
            }
            func log_pair(a: Int, b: Int) { print(a * 10 + b); }
            func run(fail: Int) -> Result<String, String> {
                defer print("outer");
                for i in 0..1 {
                    defer print("inner");
                    defer log_pair(step(1, fail)?, step(2, fail)?);
                    log_pair(step(3, fail)?, step(4, fail)?);
                }
                return Result<String, String>::Ok("ready");
            }
            func main() {
                for n in [2, 3, 0] {
                    match run(n) { Err(e) { print(e); } Ok(s) { print(s); } }
                }
            }
        ''')
        self.assertEqual(out, b'1\n2\ninner\nouter\nfailure-2\n1\n2\n3\n12\ninner\nouter\nfailure-3\n'
                              b'1\n2\n3\n4\n34\n12\ninner\nouter\nready\n')

    def test_generic_error_payload_is_rooted_across_deferred_mutation_and_collection(self):
        (self.root / 'items.sak').write_text('''
            import std.result;
            func cleanup<T>(xs: Array<T>) {
                clear(xs);
                for i in 0..60 { let garbage = "scratch-" + str(i); }
            }
            pub func wrap<T, E>(xs: Array<Result<T, E>>) -> Result<Array<T>, E> {
                defer cleanup(xs);
                return Result<Array<T>, E>::Ok([xs[0]?]);
            }
        ''', encoding='utf-8')
        out = self.output('''
            import items;
            import std.result;
            struct Problem { reasons: Map<String, Array<String>>; }
            func main() {
                var data = [Result<Int, Problem>::Err(Problem { reasons: {"field": [copy_text("bad ID")]} })];
                match items.wrap(data) { Ok(xs) { print("wrong"); } Err(e) { print(e.reasons["field"][0]); } }
                print(len(data));
                match items.wrap([Result<String, Int>::Ok(copy_text("kept"))]) {
                    Ok(xs) { print(xs[0]); } Err(n) { print(n); }
                }
            }
        ''')
        self.assertEqual(out, b'bad ID\n0\nkept\n')

    def test_postfix_chains_postfix_match_and_short_circuit(self):
        out = self.output('''
            import std.option;
            enum Flag { Value(Int); }
            func lookup(key: String) -> Option<Bool> { print(key); return Option<Bool>::None; }
            func compute(x: Option<Option<Flag>>) -> Option<Int> {
                defer print("leave");
                if false && lookup("and")? { print("wrong"); }
                if true || lookup("or")? {
                    match (x)?? { Value(n) { return Option<Int>::Some(-Option<Int>::Some(n)? + 1); } }
                }
                return Option<Int>::None;
            }
            func main() {
                let yes = Option<Flag>::Some(Flag::Value(4));
                for x in [Option<Option<Flag>>::None, Option<Option<Flag>>::Some(Option<Flag>::None),
                          Option<Option<Flag>>::Some(yes)] {
                    print(std.option.unwrap_or(compute(x), 99));
                }
            }
        ''')
        self.assertEqual(out, b'leave\n99\nleave\n99\nleave\n-3\n')

    def test_no_partial_store_or_skipped_loop_condition(self):
        out = self.output('''
            import std.result;
            func count(xs: Array<Int>, input: Array<String>) -> Result<Bool, String> {
                var i = 0;
                while std.result.integer(input[i])? > 0 {
                    xs[0] = xs[0] + std.result.integer(input[i + 1])?;
                    i = i + 2;
                }
                return Result<Bool, String>::Ok(true);
            }
            func main() {
                var xs = [1];
                for row in [["1", "2", "-"], ["1", "x"], ["1", "4", "0"]] {
                    match count(xs, row) { Ok(done) { print(done); } Err(e) { print(e); } }
                    print(xs[0]);
                }
            }
        ''')
        self.assertEqual(out, b'invalid decimal Int\n3\ninvalid decimal Int\n3\ntrue\n7\n')

    def test_invalid_propagation_marks_only_the_operator_even_in_unused_templates(self):
        for func, message in [
            ('func f() { 1?; }', 'requires std.result.Result or std.option.Option'),
            ('func f() { try_parse_int("2")?; }', 'found IntResult'),
            ('import std.json; func f() { std.json.parse("2")?; }', 'found std.json.Result'),
            ('import std.sqlite; func f(x: std.sqlite.Result) { x?; }', 'found std.sqlite.Result'),
            ('func f() { std.result.integer("1")?; }', 'returning std.result.Result'),
            ('func f(x: Option<Int>) -> Result<Int, String> { x?; }', 'returning std.option.Option'),
            ('func f(x: Result<Int, Int>) -> Option<Int> { x?; }', 'returning std.result.Result'),
            ('func f<T>(x: Result<Int, T>) -> Result<T, String> { x?; }', 'expected String, found T'),
            ('func f(x: Result<String, Int>) -> Result<Int, Bool> { x?; }', 'expected Bool, found Int'),
            ('enum Fake { Ok(Int); Err(String); } func f(x: Fake) -> Fake { x?; }', 'found Fake'),
            ('enum Option<T> { None; Some(T); } func f(x: Option<Int>) { x?; }', 'found Option<Int>'),
        ]:
            text = 'import std.result; import std.option; ' + func + ' func main() {}'
            with self.subTest(func=func):
                with self.assertRaises(CompileError) as raised:
                    self.compile(text)
                self.assertIn(message, raised.exception.message)
                span = raised.exception.span
                self.assertEqual((span.start, span.end), (text.index('?'), text.index('?') + 1))

    def test_success_path_still_needs_a_return_and_workers_cannot_hide_io(self):
        with self.assertRaisesRegex(CompileError, 'may finish without returning'):
            self.compile('import std.option; func f(x: Option<Int>) -> Option<Int> { x?; } func main() {}')
        with self.assertRaisesRegex(CompileError, 'worker cannot call.*read_stdin'):
            self.compile('''
                import std.result;
                func worker(x: Int) -> Result<Int, String> {
                    return Result<Int, String>::Ok(std.result.integer(read_stdin())?);
                }
                func main() { parallel_map([1], 1, worker); }
            ''')
