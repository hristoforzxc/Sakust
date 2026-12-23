"""Public formatter behavior: layout, syntax preservation and publication."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class FormatTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust fmt ё ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def fmt(self, *args, data=b'', code=0):
        run = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sakust', 'fmt', *args], cwd=ROOT,
                             capture_output=True, input=data, timeout=20)
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        if not code:
            self.assertEqual(run.stderr, b'')
        return run

    def test_stdin_preserves_literals_comments_and_contextual_operators(self):
        source = '''// пример 😀
import std.result;func parse<T:Number>(a:T,b:T)->Result<Array<T>,String>{
var xs:Array<T>=[-a,b-a]; // keep }
if a<b&&b>=(a){return ::Ok(xs);}else{return ::Err("/*  */ //  \\" ");}}
func main(){match parse<Int>(1,2){Ok(x){print(x[0]);}Err(e){eprint(e);}}}'''
        want = '''// пример 😀
import std.result;

func parse<T: Number>(a: T, b: T) -> Result<Array<T>, String> {
    var xs: Array<T> = [-a, b - a]; // keep }
    if a < b && b >= (a) {
        return ::Ok(xs);
    } else {
        return ::Err("/*  */ //  \\" ");
    }
}

func main() {
    match parse<Int>(1, 2) {
        Ok(x) {
            print(x[0]);
        }
        Err(e) {
            eprint(e);
        }
    }
}
'''
        self.assertEqual(self.fmt('-', data=source.encode()).stdout, want.encode())
        self.assertEqual(self.fmt('-', data=want.encode()).stdout, want.encode())

    def test_no_change_to_literals_blocks_or_program_output(self):
        path = self.root / 'hello.sak'
        src = '''struct Box<T>{v:T;}func main(){let m:Map<String,Array<Int>>={"x":[3,4]};
        /*  above
            next */let box=Box<Int>{v:m["x"][0]};for i in 0..2{print(box.v- -i);}}'''
        path.write_bytes(src.encode())
        preview = self.fmt('--stdout', path).stdout
        self.assertIn(b'/*  above\n            next */', preview)
        self.assertIn(b'let m: Map<String, Array<Int>> = { "x": [3, 4] };', preview)
        self.assertIn(b'let box = Box<Int> { v: m["x"][0] };', preview)
        self.assertIn(b'for i in 0..2 {\n        print(box.v - -i);', preview)
        self.assertEqual(path.read_bytes(), src.encode())
        for step in range(2):
            if step:
                self.fmt(path)
                self.assertEqual(path.read_bytes(), preview)
            p = subprocess.run([sys.executable, '-m', 'sakust', 'run', path], cwd=ROOT, capture_output=True, timeout=40)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'3\n4\n', b''))

    def test_generic_close_before_assignment_and_multiline_expressions(self):
        source = '''struct Box<T>{v:T;}func main(){let box:Box<Int>=Box<Int>{v:1};
let rows:Array<Array<Int>>=[[1,2],[3,4]];print(box.v+rows[0][1]);
let n=1+2+
       3+4;print(n);let m:Map<String,Array<Int>>={"key":[1]};}'''
        expected = '''struct Box<T> {
    v: T;
}

func main() {
    let box: Box<Int> = Box<Int> { v: 1 };
    let rows: Array<Array<Int>> = [[1, 2], [3, 4]];
    print(box.v + rows[0][1]);
    let n = 1 + 2 +
        3 + 4;
    print(n);
    let m: Map<String, Array<Int>> = { "key": [1] };
}
'''
        self.assertEqual(self.fmt('-', data=source.encode()).stdout, expected.encode())
        self.assertEqual(self.fmt('-', data=expected.encode()).stdout, expected.encode())

    def test_package_preflights_every_source_and_leaves_dependencies_and_lock_alone(self):
        src = self.root / 'src'
        (src / 'sub').mkdir(parents=True)
        main = src / 'main.sak'
        module = src / 'sub/z.sak'
        manifest = self.root / 'sakust.toml'
        manifest.write_bytes(b'[package]\nname="app"\nversion="0.1.0"\n')
        lock = self.root / 'sakust.lock'
        lock.write_bytes(b'stale lock')
        vendor = self.root / 'vendor.sak'
        vendor.write_bytes(b'bad syntax')
        original = b'\xef\xbb\xbffunc main(){\r\nmissing();}'
        main.write_bytes(original)
        module.write_bytes(b'func z( {}')
        failed = self.fmt(self.root, code=1)
        self.assertIn(b'z.sak:1:', failed.stderr)
        self.assertEqual(failed.stdout, b'')
        self.assertEqual(main.read_bytes(), original)
        module.write_bytes(b'pub func z( ){}')
        check = self.fmt('--check', manifest, code=1)
        self.assertEqual(check.stdout.decode().splitlines(), [str(main), str(module)])
        self.assertFalse(check.stderr)
        self.assertEqual(main.read_bytes(), original)
        self.fmt(self.root)
        self.assertEqual(main.read_bytes(), b'\xef\xbb\xbffunc main() {\r\n    missing();\r\n}\r\n')
        self.assertEqual(module.read_bytes(), b'pub func z() {}\n')
        before = main.stat().st_mtime_ns
        self.assertEqual(self.fmt('--check', self.root).stdout, b'')
        self.assertEqual(self.fmt(manifest).stdout, b'')
        self.assertEqual(main.stat().st_mtime_ns, before)
        self.assertEqual(lock.read_bytes(), b'stale lock')
        self.assertEqual(vendor.read_bytes(), b'bad syntax')

    def test_rejects_invalid_bytes_syntax_and_non_sources_without_writing(self):
        for name, data in [('a.sak', b'\xff'), ('a.sak', b'/*oops'), ('a.sak', b'func a(){'),
                           ('a.txt', b'func a(){}')]:
            path = self.root / name
            path.write_bytes(data)
            p = self.fmt(path, code=1)
            self.assertTrue(p.stderr)
            self.assertNotIn(b'Traceback', p.stderr)
            self.assertEqual(p.stdout, b'')
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.fmt('-', data=b'func a(\n', code=1).stdout, b'')
        self.fmt('--check', '--stdout', '-', code=2)

    def test_does_not_break_hard_links(self):
        path, link = self.root / 'main.sak', self.root / 'shared.sak'
        path.write_bytes(b'func main(){}')
        os.link(path, link)
        self.fmt(link, code=1)
        self.assertTrue(path.samefile(link))
        self.assertEqual(path.read_bytes(), b'func main(){}')

    def test_formatting_a_dependency_requires_refreshing_the_consumers_lock(self):
        def cli(*args):
            return subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT, capture_output=True, timeout=15)

        lib, app = self.root / 'libbox', self.root / 'buyer'
        for name in (lib, app):
            (name / 'src').mkdir(parents=True)
            deps = 'libbox={path="../libbox"}\n' if name == app else ''
            (name / 'sakust.toml').write_text(f'[package]\nname="{name.name}"\nversion="0.1.0"\n'
                                             f'[dependencies]\n{deps}', encoding='utf-8')
        (lib / 'src/lib.sak').write_bytes(b'pub func seven()->Int{return 7;}')
        (app / 'src/main.sak').write_bytes(b'import libbox;func main(){print(libbox.seven());}\n')
        self.assertEqual(cli('lock', app).returncode, 0)
        self.assertEqual(cli('check', app).returncode, 0)
        lock = app / 'sakust.lock'
        original = lock.read_bytes()
        self.fmt(lib)
        self.assertEqual(lock.read_bytes(), original)
        stale = cli('check', app)
        self.assertEqual(stale.returncode, 1)
        self.assertIn(b'missing or stale', stale.stderr)
        self.assertEqual(cli('lock', app).returncode, 0)
        self.assertNotEqual(lock.read_bytes(), original)
        self.assertEqual(cli('check', app).returncode, 0)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'POSIX FIFO')
    def test_does_not_open_a_fifo_with_a_source_extension(self):
        path = self.root / 'pipe.sak'
        os.mkfifo(path)
        failed = self.fmt(path, code=1)
        self.assertIn(b'expected a regular source file', failed.stderr)

    def test_preserves_empty_input_and_rejects_stdout_for_a_package(self):
        self.assertEqual(self.fmt('-', data=b'\n\n').stdout, b'')
        self.assertEqual(self.fmt('--check', '-', data=b'', code=0).stdout, b'')
        self.assertEqual(self.fmt('--check', '-', data=b'\n', code=1).stdout, b'')
        (self.root / 'sakust.toml').touch()
        (self.root / 'src').mkdir()
        failed = self.fmt('--stdout', self.root, code=1)
        self.assertIn(b'--stdout requires one .sak file', failed.stderr)

    def test_defer_match_and_question_mark_keep_their_roles(self):
        source = ('import std.option;func next(x:Option<Int>)->Option<Int>{let y=x?;return ::Some(y);}'
                  'func defer(x:Int){print(x);}func match(x:Int)->Int{return x;}'
                  'func main(){defer(match(2));match next(::Some(1)){Some(i){defer defer(i);}None{}}}')
        data = self.fmt('-', data=source.encode()).stdout
        self.assertIn(b'let y = x?;', data)
        self.assertIn(b'defer(match(2));\n    match next(::Some(1)) {', data)
        self.assertIn(b'defer defer(i);', data)
        self.assertEqual(self.fmt('-', data=data).stdout, data)

    def test_checked_in_modules_have_a_stable_second_pass(self):
        from sakust.formatter import format_source
        from sakust.source import SourceFile
        for folder in ['sakust/std', 'examples', 'tests']:
            for path in (ROOT / folder).rglob('*.sak'):
                if 'build' in path.parts:
                    continue
                with self.subTest(path=path):
                    once = format_source(SourceFile(str(path), path.read_text('utf-8-sig')))
                    self.assertEqual(format_source(SourceFile(str(path), once)), once)
