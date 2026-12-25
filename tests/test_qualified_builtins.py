"""A module may export a built-in spelling without shadowing the operation."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.checker import BUILTIN_NAMES
from sakust.compiler import compile_source_file
from sakust.formatter import format_source
from sakust.source import CompileError, SourceFile


class QualifiedBuiltinTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust qualified ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.module = self.root / 'stats.sak'
        self.main = self.root / 'main.sak'

    def compile(self, module, main):
        self.module.write_text(module, encoding='utf-8')
        self.main.write_text('import stats;\n' + main, encoding='utf-8')
        return compile_source_file(self.main)

    def run_program(self, program, expected, target='native'):
        c = self.root / 'program.c'
        c.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), encoding='ascii')
        exe = self.root / ('program.exe' if target == 'native' else 'program.wasm')
        program.link(c, exe, target, ())
        cmd = [exe] if target == 'native' else ['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), exe]
        result = subprocess.run(cmd, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, expected, b''))

    def test_every_builtin_name_can_be_an_ordinary_qualified_call(self):
        names = sorted(BUILTIN_NAMES)
        exports = ''.join(f'pub func {name}() -> Int {{ return {i}; }}\n' for i, name in enumerate(names))
        calls = ''.join(f'print(stats.{name}());\n' for name in names)
        program = self.compile(exports, 'func main() {\n' + calls + '}')
        self.assertFalse(program.checked.threaded)
        self.run_program(program, ''.join(f'{i}\n' for i in range(len(names))).encode())

    def mixed_calls(self, target):
        program = self.compile('''
            pub func print<T: Number>(x: T) -> T { return x + x; }
            pub func str(n: Int) -> String { return "#" + str(n); }
            pub func len(n: Int) -> Int { return n + len("abc"); }
            pub func join(a: String, b: String) -> String { return join([a, b], "/"); }
            pub func push(xs: Array<Int>, ys: Array<String>) -> Int { return len(xs) + len(ys); }
            pub func get_or(m: Map<String, Int>, k: String, other: Array<String>) -> Int { return len(other); }
            pub func words(n: Int) -> Array<Int> { return [n, n+1]; }
            pub func eprint(n: Int) { print(f"last {n}"); }
        ''', '''
            func call<T:Number>(v:T)->T{return stats.print<T>(v);}
            func main(){
                defer stats.eprint(4);
                print(f"{stats.print(2)} {call(1.25)} {stats.str(3)}");
                print(stats.str(8));
                print(stats.join("a","b")+" "+join(["x","y"],","));
                print(stats.len(8)+len("x"));
                print(stats.push([5], [])+stats.get_or({"x":1}, "x", []));
                print(join(array_map([3,4],stats.str),","));
                for n in stats.words(9){print(n);}
            }
        ''')
        for path in [self.module, self.main]:
            text = format_source(SourceFile(str(path), path.read_text(encoding='utf-8')))
            self.assertEqual(format_source(SourceFile(str(path), text)), text)
            path.write_text(text, encoding='utf-8')
        self.assertEqual(compile_source_file(self.main).emit_c(), program.emit_c())
        self.run_program(program, b'4 2.5 #3\n#8\na/b x,y\n12\n1\n#3,#4\n9\n10\nlast 4\n', target)

    def test_qualified_calls_generics_contextual_literals_interpolation_and_defer(self):
        self.mixed_calls('native')

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'needs Zig and Node.js')
    def test_qualified_calls_on_wasi(self):
        self.mixed_calls('wasm32-wasi')

    def test_worker_checks_and_all_three_forms_of_join(self):
        program = self.compile('''
            pub func print<T: Number>(x: T) -> T { return x + x; }
            pub func join(n: Int) -> String { return join(["ok",str(n)],"/"); }
        ''', '''
            import std.task; import std.result;
            func job() -> Result<String, String> {
                let task = task_start(4, stats.join)?;
                return std.task.join(task);
            }
            func main() {
                for n in parallel_map([2, 3], 2, stats.print) { print(n); }
                match job() { Ok(s) { print(join([stats.join(1),s],"+")); } Err(e) { print(e); } }
            }
        ''')
        self.run_program(program, b'4\n6\nok/1+ok/4\n')

    def test_qualification_cannot_hide_errors_or_change_unqualified_calls(self):
        for module, body, message in [
            ('', 'func print(x: Int) {} func main() {}', 'reserved'),
            ('', 'pub func len(x: Int) {} func main() {}', 'reserved'),
            ('func join() {}', 'func main() {}', 'reserved'),
            ('', 'func main() { stats.print(1); }', "unknown function 'stats.print'"),
            ('', 'func main() { missing.str(1); }', "module 'missing' is not imported"),
            ('pub extern func print(n:Int)->Int;',
             'func main(){parallel_map([1],1,stats.print);}', "worker cannot call extern 'stats.print'"),
            ('pub func len<T>(x:T)->T{return x;} func g(){len<Int>(2);}', 'func main() {}', 'not generic'),
            ('pub func len(n:Int)->Int{return n;} func g(){array_map([2],len);}', 'func main() {}', 'named callback'),
            ('pub func print<T:Number>(x:T)->T{return x;}', 'func main(){stats.print(true);}', 'does not satisfy'),
            ('pub func len(n:Int)->Int{return n;}', 'func main(){stats.len("x");}', 'expected Int, found String'),
            ('pub func print(n:Int)->Int{print(n);return n;}',
             'func main(){parallel_map([1],1,stats.print);}', "worker cannot call 'print'"),
            ('pub func str(n:Int)->Int{return n;}',
             'func main(){parallel_map([[1]],1,stats.str);}', 'cannot share Array'),
        ]:
            with self.subTest(module=module, body=body), self.assertRaisesRegex(CompileError, message):
                self.compile(module, body)
