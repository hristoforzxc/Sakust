"""Temporary formatting must be safe even if the next argument collects."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


BOUNDARIES = '''
func note(n: Int) -> String {
    print(n);
    var v = "";
    for i in 0..10 { v = f"!{i}!"; }
    return slice(v, 1, 2);
}
func index() -> Int { print(4); return 1; }
func ident(s: String) -> String { return s; }
func kept(n: Int) -> String { return ident(f"kept:{n}"); }
func main() {
    let source = copy_text("''' + 'k' * 4096 + '''");
    for n in [0, 1, 95, 96, 97, 4096] {
        let piece = slice(source, 0, n);
        let a = slice(piece, 0, n / 2);
        let b = slice(piece, n / 2, n);
        assert(f"{a}{b}" == piece, "left");
        assert(piece == a + b, "right");
        assert(len(f"{a}{b}") == n, "length");
        assert(len(str(n)) == len(f"{n}"), "integer");
        assert(f"{piece}!" < f"{a}{b}?" && f"{piece}1" != piece, "ordering");
        if n > 0 { assert(byte_at(a + b, n - 1) == 107, "tail"); }
        print(n);
    }
    let s = kept(17);
    defer print(f"deferred:{s}");
    assert(f"{note(1)}:{-9223372036854775808}" == note(2) + ":" + str(-9223372036854775808), "number");
    assert(byte_at(f"{note(3)}ж", index()) == 208, "byte");
    assert(f"{f"{true}{0.25}"}" == str(true) + str(0.25), "nested");
    assert(f"{source}_" == ident(f"{source}{note(5)}") + "_" || s == "kept:17", "escaped");
    assert(f"{source}{s}" == copy_text(source) + kept(17), "long");
    print(s);
}
'''
EXPECTED = b'0\n1\n95\n96\n97\n4096\n1\n2\n3\n4\n5\nkept:17\ndeferred:kept:17\n'


class LocalTextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust scratch strings ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, code):
        path = self.root / 'main.sak'
        path.write_text(code, encoding='utf-8')
        return compile_source_file(path)

    def run_code(self, program, expected, *, prefix='#define SK_GC_STRESS 1\n', status=0):
        app = self.compile(program)
        c = self.root / 'check.c'
        source = app.emit_c()
        c.write_text(prefix + source, encoding='ascii')
        exe = c.with_suffix('.exe')
        app.link(c, exe, 'native', ())
        p = subprocess.run([exe], cwd=self.root, timeout=25, capture_output=True)
        self.assertEqual(p.returncode, status, p.stderr)
        self.assertEqual(p.stdout, expected)
        if status == 0:
            self.assertEqual(p.stderr, b'')
        return source, p.stderr

    def test_boundaries_order_lifetimes_and_escaping_results(self):
        self.run_code(BOUNDARIES, EXPECTED)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_portable(self):
        wasm = build_executable(self.compile(BOUNDARIES), self.root / 'scratch.wasm', 'wasm32-wasi')
        p = subprocess.run(['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm],
                           capture_output=True, timeout=25)
        self.assertEqual((p.returncode, p.stderr, p.stdout), (0, b'', EXPECTED))

    def test_no_allocation_per_short_key(self):
        budget = '''
            #include <stdlib.h>
            static void *limited(size_t n) {
                static unsigned calls;
                return ++calls > 8 ? NULL : malloc(n);
            }
            #define malloc limited
        '''
        self.run_code('''
            func main() {
                for i in 0..4096 {
                    assert(f"k_{i}" == "k_" + str(i), "comparison");
                    assert(len(f"k_{i}") == 2 + len(str(i)), "length");
                    assert(byte_at("k_" + str(i), 1) == 95, "byte");
                }
                print("ok");
            }
        ''', b'ok\n', prefix=budget)

    def test_index_error_happens_after_both_arguments(self):
        _, error = self.run_code('''
            func value(n: Int) -> Int { print(n); return n; }
            func main() { print(byte_at(f"a{value(1)}", value(2))); }
        ''', b'1\n2\n', status=70)
        self.assertIn(b'String byte index out of bounds', error)

    def test_sqlite_borrow_copy_restart_clear_and_compare(self):
        source, _ = self.run_code('''
            import std.sqlite;
            func noise(n: Int) -> String {
                var val = "";
                for i in 0..40 { val = f"reset:{i}:{n}"; }
                return val;
            }
            func open_rows(db: std.sqlite.Database, n: Int) -> std.sqlite.Cursor {
                return std.sqlite.cursor(db, "SELECT ?, ?", [std.sqlite.text(f"first_{n}"),
                    std.sqlite.text(f"second_{noise(n)}")]).value;
            }
            func again(cur: std.sqlite.Cursor, n: Int) {
                let r = std.sqlite.restart(cur, [std.sqlite.text("new_" + str(n)),
                    std.sqlite.text(f"other_{noise(n)}")]);
                assert(r.ok, r.error);
            }
            func main() {
                let db = std.sqlite.open_temporary().value;
                let ddl = std.sqlite.exec(db, "CREATE TABLE t(k TEXT UNIQUE)", []);
                assert(ddl.ok, ddl.error);
                let stmt = std.sqlite.prepare_exec(db, "INSERT INTO t VALUES(?)").value;
                for i in [1, 1, 2] {
                    let r = std.sqlite.execute(stmt, [std.sqlite.text(f"msg_{i}")]);
                    print(r.ok);
                }
                assert(std.sqlite.finalize(stmt).ok, "finalize");
                let three = 3;
                assert(std.sqlite.exec(db, "INSERT INTO t VALUES(?)", [std.sqlite.text(f"msg_{three}")]).ok, "insert");
                let rows = std.sqlite.query(db, "SELECT k FROM t WHERE k<=? ORDER BY k",
                    [std.sqlite.text("msg_" + str(three))], len(noise(3)));
                let cur = open_rows(db, 4);
                let a = noise(5);
                let first = std.sqlite.next(cur);
                again(cur, 6);
                let b = noise(7);
                let cmp = std.sqlite.compare_next(cur, [std.sqlite.text(f"new_{three * 2}"),
                    std.sqlite.text(f"other_{noise(6)}")]);
                assert(cmp.ok && !cmp.done && cmp.equal, "compare");
                assert(std.sqlite.finish(cur).ok && std.sqlite.close(db).ok, "close");
                for row in rows.rows { print(row[0].text); }
                print(first.values[0].text);
                print(first.values[1].text);
            }
        ''', b'true\nfalse\ntrue\nmsg_1\nmsg_2\nmsg_3\nfirst_4\nsecond_reset:39:4\n')
        self.assertGreaterEqual(source.count('sk_format_local(&'), 9)
