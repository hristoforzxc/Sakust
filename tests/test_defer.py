"""Observable cleanup order, captured values and GC lifetimes of deferred calls."""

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


class DeferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust defer ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path)

    def output(self, text, *, link=()):
        program = self.compile(text)
        source = self.root / 'generated.c'
        source.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), encoding='ascii')
        exe = self.root / 'app.exe'
        program.link(source, exe, 'native', link)
        result = subprocess.run([exe], cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual((result.returncode, result.stderr), (0, b''), result.stderr)
        return result.stdout

    def test_capture_left_to_right_and_save_the_return_value_before_cleanup(self):
        got = self.output('''
            func log(n: Int) -> Int { print(n); return n; }
            func pair(a: Int, b: Int) { print(a * 10 + b); }
            func take(xs: Array<Int>) -> Int {
                defer print("outer");
                if len(xs) > 0 {
                    defer pair(log(1), log(2));
                    defer clear(xs);
                    return log(xs[0]);
                }
                defer print("empty");
                return -1;
            }
            func early() { defer print("end"); return print("start"); }
            func main() {
                var xs = [9];
                print(take(xs));
                print(take(xs));
                early();
            }
        ''')
        self.assertEqual(got, b'1\n2\n9\n12\nouter\n9\nempty\nouter\n-1\nstart\nend\n')

    def test_terminal_loop_keeps_defers_on_retry_inner_break_and_return(self):
        got = self.output('''
            import std.result;
            func first<T>(items: Array<T>) -> T {
                defer print("exit");
                var i = 0;
                while true {
                    defer print(i);
                    while true { defer print("inner"); break; }
                    if i == 0 { i = i + 1; continue; }
                    return items[i];
                }
            }
            func number(s: String) -> Result<Int, String> {
                while true {
                    defer print("parsed");
                    let n = std.result.integer(s)?;
                    return ::Ok(n);
                }
            }
            func main() {
                for s in [first(["x", "42"]), "bad"] {
                    match number(s) { Ok(n) { print(n); } Err(reason) { print(reason); } }
                }
            }
        ''')
        self.assertEqual(got, b'inner\n0\ninner\n1\nexit\nparsed\n42\nparsed\ninvalid decimal Int\n')

    def test_leave_only_exited_blocks_on_continue_break_and_fallthrough(self):
        got = self.output('''
            func main() {
                defer print("done");
                for i in 1..3 {
                    defer print(i * 100);
                    for j in [1, 2, 3] {
                        defer print(j * 10);
                        if j == 1 { defer print(i); continue; }
                        { defer print(j); break; }
                    }
                    print("after");
                }
                var n = 0;
                while n < 6 { defer print(n); n = n + 1; }
                while n > 0 {
                    defer print(n);
                    n = n - 1;
                    if n == 5 { continue; }
                    break;
                }
            }
        ''')
        self.assertEqual(got, b'1\n10\n2\n20\nafter\n100\n2\n10\n2\n20\nafter\n200\n0\n1\n2\n3\n4\n5\n6\n5\ndone\n')

    def test_array_rebinding_mutations_and_contextual_keyword(self):
        got = self.output('''
            func defer(n: Int) { print(n); }
            func main() {
                var defer = 1;
                defer(defer);
                defer = 2;
                var xs = [8];
                let alias = xs;
                {
                    defer defer(defer);
                    defer print(xs[0]);
                    defer push(xs, defer);
                    defer pop(xs);
                    defer reserve(xs, 40);
                    defer = 3;
                    xs[0] = 9;
                    xs = [42];
                    { let defer = 4; print(defer); }
                }
                print(alias[0]); print(xs[0]);
            }
        ''')
        self.assertEqual(got, b'1\n4\n8\n2\n2\n42\n')

    def test_captured_owners_and_fresh_return_survive_gc_in_cleanup(self):
        (self.root / 'events.sak').write_text('''
            pub func append<T>(to: Array<T>, value: T) {
                for i in 0..12 { copy_text("allocation" + str(i)); }
                push(to, value);
            }
        ''', encoding='utf-8')
        got = self.output('''
            import events;
            struct Record { note: String; payload: Bytes; }
            func make<T>(rows: Array<T>, value: T) -> Record {
                defer events.append<T>(rows, value);
                defer print(trim(copy_text("  captured  ")));
                for i in 0..20 { copy_text(str(i)); }
                return Record {note: trim(copy_text("  answer  ")), payload: bytes_from([0,255])};
            }
            func main() {
                var rows: Array<String> = [];
                let result = make(rows, "first");
                print(result.note); print(byte_at(result.payload, 1));
                print(rows[0]);
                var values: Array<Int> = [];
                make(values, 123); print(values[0]);
            }
        ''')
        self.assertEqual(got, b'captured\nanswer\n255\nfirst\ncaptured\n123\n')

    def test_early_return_releases_sqlite_lock_and_rolls_back(self):
        got = self.output('''
            import std.sqlite;
            func edit(db: std.sqlite.Database, abort: Bool) {
                assert(std.sqlite.begin(db).ok, "begin");
                if abort {
                    defer std.sqlite.rollback(db);
                    assert(std.sqlite.exec(db, "insert into events values(1)", []).ok, "insert");
                    return;
                }
                assert(std.sqlite.exec(db, "insert into events values(2)", []).ok, "insert");
                assert(std.sqlite.commit(db).ok, "commit");
            }
            func main() {
                let db = std.sqlite.open("test.db").value;
                assert(std.sqlite.exec(db, "create table events(id)", []).ok, "schema");
                let second = std.sqlite.open_timeout("test.db", 0).value;
                { defer std.sqlite.close(db); edit(db, true); edit(second, false); }
                print(std.sqlite.close(db).ok);
                defer std.sqlite.close(second);
                print(std.sqlite.query(second, "select id from events", [], 1).rows[0][0].i);
            }
        ''')
        self.assertEqual(got, b'false\n2\n')

    def test_worker_owns_cleanup_and_shared_streams_remain_forbidden(self):
        got = self.output('''
            func job(n: Int) -> Array<String> {
                var xs: Array<String> = [];
                defer push(xs, "item-" + str(n));
                return xs;
            }
            func main() {
                for row in parallel_map([1,2,3], 2, job) { print(row[0]); }
            }
        ''')
        self.assertEqual(got, b'item-1\nitem-2\nitem-3\n')
        with self.assertRaisesRegex(CompileError, 'parallel_map'):
            self.compile('''
                func cleanup() {print("worker");}
                func job(n: Int) -> Int {defer cleanup(); return n;}
                func main() {parallel_map([1], 2, job);}
            ''')

    def test_deferred_parallel_transform_and_builtin_arguments_keep_the_first_binding(self):
        got = self.output('''
            func positive(n: Int) -> Int { assert(n > 0, "wrong batch"); return n; }
            func show(m: Map<String,String>) { print(m["item"]); }
            func main() {
                var xs = [1];
                var m: Map<String,String> = {"item": copy_text("first")};
                defer flush_stdout();
                defer show(m);
                defer print(get_or(m, "item", "missing"));
                defer get_or(m, "item", copy_text("default"));
                defer has(m, "item");
                defer parallel_map(xs, 2, positive);
                defer slice(bytes_from([0,255]), 1, 2);
                defer len(xs);
                defer str(1.0);
                m["item"] = copy_text("last");
                m = {};
                xs = [-1];
            }
        ''')
        self.assertEqual(got, b'first\nlast\n')

    def test_rejects_non_calls_and_checks_even_unused_defers(self):
        for body, reason in [('let n = 2; defer n;', 'call'), ('defer len("x") + 1;', 'call'),
                             ('defer absent();', 'unknown function'), ('defer print();', 'expects'),
                             ('defer write_text("x", 1);', 'type mismatch'),
                             ('let xs = [1]; defer clear(xs);', 'mutable array')]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, reason):
                self.compile('func unused<T>(x: T) {' + body + '} func main() {}')

    def test_deferred_assert_reports_its_own_line_and_aborts_remaining_calls(self):
        program = self.compile('func main() {\n    defer print("not reached");\n'
                               '    defer assert(false, "cleanup");\n    print("before");\n}')
        exe = build_executable(program, self.root / 'assert.exe')
        result = subprocess.run([exe], capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout), (70, b'before\n'))
        self.assertIn(b'main.sak:3:11: assertion failed: cleanup', result.stderr)

    def test_captured_temporaries_survive_later_arguments_shadowing_and_recursion(self):
        got = self.output('''
            func letter(n: Int) -> String { return "v" + str(n); }
            func show(a: String, b: String) { print(a + b); }
            func visit(n: Int) {
                defer show(letter(n), letter(n+1));
                if n == 0 { return; }
                { let n = n - 1; visit(n); }
            }
            func main() { visit(3); }
        ''')
        self.assertEqual(got, b'v0v1\nv1v2\nv2v3\nv3v4\n')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_and_native_execute_ffi_cleanup_before_exit(self):
        adapter = self.root / 'log.c'
        adapter.write_text('#include <stdio.h>\nvoid sakust_ffi_log_id(int64_t n) { putchar((int)n); }\n')
        text = '''
            extern func log_id(n: Int);
            func main() -> Int {
                defer log_id(67);
                for i in 65..69 { defer log_id(i); if i == 66 { return 0; } }
                return 1;
            }
        '''
        self.assertEqual(self.output(text, link=(adapter,)), b'ABC')
        wasm = build_executable(self.compile(text), self.root / 'a.wasm', 'wasm32-wasi', link_c=(adapter,))
        self.assertEqual(subprocess.check_output(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                                                 cwd=self.root, timeout=15), b'ABC')
