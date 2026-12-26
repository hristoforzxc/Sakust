"""Conditional values preserve evaluation order, ownership and checked arithmetic."""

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
NODE = shutil.which('node')
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
PROGRAM = '''
import std.result;
struct Item { name: String; }
func choose<T>(flag: Bool, a: T, b: T) -> T { return if flag { a } else { b }; }
func mark(n: Int) -> Int { print(n); return n; }
func twice(a: String, b: String) -> String { return a + b; }
func make(n: Int) -> String {
    var text = "";
    for i in 0..50 { text = "demo" + str(n); }
    return text;
}
func parse(s: String, ignore: Bool) -> Result<Int, String> {
    defer print("done");
    let n = if ignore { 10 } else { std.result.integer(s)? };
    return if n < 0 { ::Err("negative") } else { ::Ok(n + 1) };
}
func main() {
    let flag = mark(1) > 0;
    let n = if mark(2) > 1 { mark(3) } else if mark(4) > 1 { mark(5) } else { mark(6) };
    print(n + if flag { 7 } else { 1 / 0 });
    let data: Array<String> = if flag { [make(2)] } else { [] };
    let row: Map<String, String> = if flag { {"item": data[0]} } else { {} };
    print(if flag { Item { name: row["item"] } } else { Item { name: "unused" } }.name);
    print(if !flag { [] } else { [11, 12] }[1]);
    print(twice(if flag { make(3) } else { make(4) }, make(5)));
    print(choose(false, "bad", make(7)));
    let limit = 2;
    let values = array_map([1, 2, 3], x => if x > limit { x } else { limit });
    print(array_fold(values, 0, (sum, x) => sum + if x == limit { 1 } else { x }));
    print(f"score={if flag { 42 } else { 9223372036854775807 + 1 }}");
    for text in ["ignore", "7", "-2", "bad"] {
        match if flag { parse(text, text == "ignore") } else { parse("-3", false) } {
            Ok(value) { print(value); }
            Err(reason) { print(reason); }
        }
    }
}
'''
EXPECTED = (b'1\n2\n3\n10\ndemo2\n12\ndemo3demo5\ndemo7\n5\nscore=42\ndone\n11\ndone\n8\n'
            b'done\nnegative\ndone\ninvalid decimal Int\n')


class IfExpressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust if ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, source):
        path = self.root / 'main.sak'
        path.write_text(source, encoding='utf-8')
        return compile_source_file(path)

    def run_native(self, source):
        try:
            app = self.compile(source)
        except CompileError as error:
            self.fail(error.format())
        c = self.root / 'main.c'
        c.write_text('#define SK_GC_STRESS 1\n' + app.emit_c(), encoding='ascii')
        exe = self.root / 'main.exe'
        app.link(c, exe, 'native', ())
        return subprocess.run([exe], cwd=self.root, capture_output=True, timeout=20)

    def test_lazy_evaluation_contextual_types_and_cleanup(self):
        program = format_source(SourceFile('original', PROGRAM))
        self.assertEqual(format_source(SourceFile('formatted', program)), program)
        run = self.run_native(program)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, EXPECTED, b''))

    def test_scalar_selection_and_unchosen_operations(self):
        source = '''
            func select(flag: Bool, left: Int, right: Int) -> Int {
                return if flag { left } else { right };
            }
            func main() {
                let yes = select(true, 1, 0) == 1;
                let x = if yes { -9223372036854775808 } else { 9223372036854775807 };
                print(x);
                print(if yes { false } else { true } || !yes);
                print(if !yes { 2.5 } else if yes { 0.5 } else { 0.0 } == 0.5);
                let values = [7];
                print(if yes { values[0] } else { values[100] });
            }'''
        self.assertIn('sk_v_flag ? sk_v_left : sk_v_right', self.compile(source).emit_c())
        run = self.run_native(source)
        self.assertEqual((run.returncode, run.stdout, run.stderr),
                         (0, b'-9223372036854775808\nfalse\ntrue\n7\n', b''))

    def test_selected_arithmetic_still_checks_overflow(self):
        run = self.run_native('func main() { print(if false { 7 } else { 9223372036854775807 + 1 }); }')
        self.assertEqual((run.returncode, run.stdout), (70, b''))
        self.assertIn(b'overflow', run.stderr)

    def test_bad_condition_arm_and_missing_else(self):
        for expression, reason in [
                ('if 1 { 2 } else { 3 }', 'expected Bool, found Int'),
                ('if true { 1 } else { 2.0 }', 'expected Int, found Float'),
                ('if false { 1 }', "expected 'else' in if expression"),
                ('if false { 1; } else { 0 }', "expected '}' after if value"),
                ('if true { print(1) } else { print(2) }', 'must produce a value'),
                ('if true { 4 } else { missing }', 'missing')]:
            with self.subTest(expression=expression), self.assertRaises(CompileError) as error:
                self.compile('func main() { let value = ' + expression + '; }')
            self.assertIn(reason, error.exception.message)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi(self):
        wasm = build_executable(self.compile(PROGRAM), self.root / 'main.wasm', 'wasm32-wasi')
        run = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                             cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, EXPECTED, b''))
