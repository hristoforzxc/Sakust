"""Typed string interpolation, including source coordinates, lifetimes and evaluation order."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.formatter import format_source
from sakust.source import CompileError, SourceFile


SAMPLE = r'''
    struct Item { name: String; price: Int; }
    func label<T: Number>(n: T) -> String { return f"[{n}]"; }
    func main() {
        let item = Item { name: "чай", price: -40 };
        let data = {"}": 5, "{": 1};
        print(f"{{{item.name}}}: {item.price * data["}"]} ₽");
        print(f"{true}|{1.25}|{1 < 2}|{label(-9223372036854775808)}");
        print(f"{Item { name: "a", price: 2 }.price}/{ {"x": 42}["x"] }");
        print(f"{f"{data["{"]}{data["}"]}"} {"}" /* brace } */}");
        let x = f"\"{{}}\"\\\t\n";
        print(x);
        print(f"");
        print("{a} {{still literal}}");
    }
'''
EXPECTED = ('{чай}: -200 ₽\ntrue|1.25|true|[-9223372036854775808]\n'
            '2/42\n15 }\n"{}"\\\t\n\n\n{a} {{still literal}}\n').encode()


class InterpolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust interpolate ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / 'main.sak'

    def compile(self, code):
        self.file.write_text(code, encoding='utf-8')
        return compile_source_file(self.file)

    def run_code(self, code, *, prefix='#define SK_GC_STRESS 1\n', status=0):
        program = self.compile(code)
        source, exe = self.root / 'main.c', self.root / 'main.exe'
        source.write_text(prefix + program.emit_c(), 'ascii')
        program.link(source, exe, 'native', ())
        result = subprocess.run([exe], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        if not status:
            self.assertEqual(result.stderr, b'')
        return result.stdout

    def test_expression_types_escaped_braces_and_nested_literals(self):
        self.assertEqual(self.run_code(SAMPLE), EXPECTED)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'needs Zig and Node.js')
    def test_wasi(self):
        exe = build_executable(self.compile(SAMPLE), self.root / 'main.wasm', 'wasm32-wasi')
        output = subprocess.check_output(['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), exe], timeout=15)
        self.assertEqual(output, EXPECTED)

    def test_fields_are_evaluated_once_and_survive_collection(self):
        program = '''
            func note(n: Int) -> String {
                print(n);
                return slice(copy_text(".ёж."), 1, 5);
            }
            func mark(n: Int) -> Int { print(n); return n; }
            func report() -> String { return f"{note(1)}:{mark(2)}:{note(3)}"; }
            func main() {
                let line = report();
                defer print(line);
                var saved: Array<String> = [];
                for i in 0..100 { push(saved, f"{i}{true}{1.25}"); }
                print(saved[0] + "/" + saved[99]);
                let prefix = copy_text("#");
                let result = array_map([2, 4], x => f"{prefix}{x * 2}");
                print(join(result, ","));
                print(f"{note(4)}:{mark(5)}");
            }
        '''
        expected = '1\n2\n3\n0true1.25/99true1.25\n#4,#8\n4\n5\nёж:5\nёж:2:ёж\n'
        self.assertEqual(self.run_code(program), expected.encode())

    def test_failure_never_prints_a_partial_line(self):
        code = 'func main() { print("before"); print(f"invisible {1 / arg_count()}"); }'
        self.assertEqual(self.run_code(code, status=70), b'before\n')

    def test_propagation_stops_later_fields_and_runs_deferred_calls(self):
        code = '''
            import std.result;
            func next(n: Int) -> Result<Int, String> {
                print(n);
                if n == 0 { return ::Err(copy_text("zero")); }
                return ::Ok(n);
            }
            func row(n: Int) -> Result<String, String> {
                defer print(f"done {n}");
                print(f"row {next(1)?}/{next(n)?}/{next(3)?}");
                return ::Ok(f"kept {next(n)?}");
            }
            func main() {
                for n in [0, 2] {
                    match row(n) { Ok(s) { print(s); } Err(s) { print(s); } }
                }
            }
        '''
        self.assertEqual(self.run_code(code), b'1\n0\ndone 0\nzero\n1\n2\n3\nrow 1/2/3\n2\ndone 2\nkept 2\n')

    def test_constrained_type_parameters_print_like_concrete_values(self):
        code = '''
            func render<T: Ordered>(value: T) -> String {
                print(value);
                assert(f"{value}" == str(value), "conversion");
                return f"<{value}>";
            }
            func twice<T: Number>(x: T) { print(f"{x + x}"); }
            func main() {
                print(render("Июнь")); print(render(-5)); print(render(0.25));
                twice(7); twice(0.125);
            }
        '''
        self.assertEqual(self.run_code(code), 'Июнь\n<Июнь>\n-5\n<-5>\n0.25\n<0.25>\n14\n0.25\n'.encode())
        for parameter in ('T', 'T: Equatable'):
            for body in ('print(x)', 'str(x)', 'print(f"{x}")'):
                with self.subTest(parameter=parameter, body=body), self.assertRaisesRegex(CompileError, 'accepts only'):
                    self.compile(f'func bad<{parameter}>(x: T) {{ {body}; }} func main() {{}}')

    def test_format_map_at_field_boundary_does_not_create_an_escape(self):
        code = 'func main(){print(f"{{{  {"a":1+2}["a"] }}} {f"x={ {"x":2}["x"]}"}");}'
        formatted = format_source(SourceFile('t.sak', code))
        self.assertIn('f"{{{ { "a": 1 + 2 }["a"]}}}', formatted)
        self.assertEqual(format_source(SourceFile('t.sak', formatted)), formatted)
        self.assertEqual(self.run_code(formatted), b'{3} x=2\n')

    def test_constant_allocation_budget_for_print_and_flat_string_build(self):
        budget = '''
            #include <stdlib.h>
            static void *limited(size_t bytes) {
                static unsigned calls;
                return ++calls > 64 ? NULL : malloc(bytes);
            }
            #define malloc limited
        '''
        code = '''
            func row(n: Int) -> String { return f"''' + '{n}' * 80 + '''"; }
            func main() {
                let saved = row(23);
                for i in 0..2048 { print(f"row={i},{-i}"); }
                print(saved);
            }
        '''
        want = ''.join(f'row={i},{-i}\n' for i in range(2048)) + '23' * 80 + '\n'
        self.assertEqual(self.run_code(code, prefix=budget), want.encode())

    def test_bad_interpolation_reports_the_original_field(self):
        for example, message, marker in [
            ('f"a {}"', 'expected an expression', '}'), ('f"}"', "unmatched '}'", '}'),
            ('f"{1 2}"', "expected '}'", '2'), ('f"{1', "expected '}'", '{'),
            ('f"a\nb"', 'newline', '\n'), ('f"{1 +\n2}"', 'newline', '\n'),
            ('f"{1 /*\n*/}"', 'newline', '\n'), (r'f"\q"', 'escape', '\\'),
            ('f"a\0b"', 'NUL', 'a'), ('f"🐈{unknown}"', 'unknown variable', 'unknown'),
            ('f"{[1,2]}"', 'interpolat', '['), ('f"{print(1)}"', 'interpolat', 'print(1)'),
            ('f"{encode_utf8("x")}"', 'interpolat', 'encode_utf8'),
        ]:
            with self.subTest(example=example):
                prefix = 'func main() { print('
                code = prefix + example + ('' if example == 'f"{1' else '); }')
                with self.assertRaises(CompileError) as error:
                    self.compile(code)
                self.assertIn(message, error.exception.message)
                self.assertEqual(error.exception.span.start, len(prefix) + example.index(marker))

    def test_formatter_preserves_text_and_formats_nested_expressions(self):
        code = 'func main(){let i=1;print(f"  {{  {i+1}  {f"/{i*2}/"}  }}  ");}'
        want = 'func main() {\n    let i = 1;\n    print(f"  {{  {i + 1}  {f"/{i * 2}/"}  }}  ");\n}\n'
        formatted = format_source(SourceFile('t.sak', code))
        self.assertEqual(formatted, want)
        self.assertEqual(format_source(SourceFile('t.sak', formatted)), want)
        self.assertEqual(self.run_code(formatted), b'  {  2  /2/  }  \n')
