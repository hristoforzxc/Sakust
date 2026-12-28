"""Check SQLite literal specialization against ordinary managed Values."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import compile_source_file


SOURCE = '''
import std.sqlite;

func tick(n: Int) -> Int { print(n); return n; }
func blob(n: Int) -> Bytes {
    print(n);
    for i in 0..9 { let garbage = array_filled(90, copy_text(str(i))); }
    return bytes_from([128, 0, n, 255]);
}
func val(n: Int) -> std.sqlite.Value {
    print(n);
    return std.sqlite.text(copy_text(f"# {n}"));
}
func last(stmt: std.sqlite.Statement) -> Int {
    assert(std.sqlite.finalize(stmt).ok, "close statement");
    return tick(9);
}
func checked(db: std.sqlite.Database) {
    let stmt = std.sqlite.prepare_exec(db, "INSERT INTO t VALUES(?,?,?,?,?,?)").value;
    defer std.sqlite.finalize(stmt);
    var bad = std.sqlite.null();
    bad.kind = "other";
    assert(std.sqlite.execute(stmt, [std.sqlite.text("a"), bad, bad, bad, bad, bad]).code == 20, "bad kind");
    assert(std.sqlite.execute(stmt, [std.sqlite.text("a"), bad]).code == 25, "arity first");
    for length in [0, 95, 96, 97, 128, 765] {
        let s = decode_utf8(bytes_from(array_filled(length, 65)));
        let r = std.sqlite.execute(stmt, [std.sqlite.text(f"{s}{tick(1)}"), std.sqlite.blob(blob(2)), val(3),
                std.sqlite.integer(tick(4)), std.sqlite.real(0.25), std.sqlite.null()]);
        assert(r.ok, r.error);
        let cur = std.sqlite.cursor(db, "SELECT * FROM t ORDER BY rowid DESC LIMIT 1", []).value;
        defer std.sqlite.finish(cur);
        let eq = std.sqlite.compare_next(cur, [std.sqlite.text(f"{s}{tick(1)}"), std.sqlite.blob(blob(2)), val(3),
                std.sqlite.integer(tick(4)), std.sqlite.real(0.25), std.sqlite.null()]);
        assert(eq.ok && !eq.done && eq.equal, "literal mismatch");
        assert(std.sqlite.restart(cur, []).ok, "restart");
        let mismatch = std.sqlite.compare_next(cur, [std.sqlite.text(s + "1"), std.sqlite.blob(blob(2)), val(3),
                std.sqlite.integer(4), std.sqlite.real(0.25), bad]);
        assert(mismatch.ok && !mismatch.done && !mismatch.equal, "invalid tag is not null");
    }
    let later = std.sqlite.prepare_exec(db, "INSERT INTO t(a) VALUES(?)").value;
    defer std.sqlite.finalize(later);
    defer std.sqlite.execute(later, [std.sqlite.text(f"after {tick(6)}")]);
    let stale = std.sqlite.prepare_exec(db, "INSERT INTO t(a,b) VALUES(?,?)").value;
    let closed = std.sqlite.execute(stale, [std.sqlite.text(f"{tick(8)}"), std.sqlite.integer(last(stale))]);
    assert(!closed.ok && closed.code == 21, "lookup before arguments");
}
func main() {
    let db = std.sqlite.open(":memory:").value;
    defer std.sqlite.close(db);
    assert(std.sqlite.exec(db, "CREATE TABLE t(a,b,c,d,e,f)", []).ok, "create");
    checked(db);
    let rows = std.sqlite.query(db, "SELECT a FROM t ORDER BY rowid", [], 7);
    assert(rows.ok && len(rows.rows) == 7, "missing row");
    print(rows.rows[6][0].text);
}
'''


class SQLiteArgumentTests(unittest.TestCase):
    def test_literal_dynamic_and_deferred_arguments(self):
        with tempfile.TemporaryDirectory(prefix='sakust sql arguments ') as tmp:
            path = Path(tmp) / 'args.sak'
            path.write_text(SOURCE, 'utf-8')
            program = compile_source_file(path)
            current = program.emit_c()
            with patch('sakust.codegen.CEmitter._sqlite_constructor', return_value=None):
                baseline = program.emit_c()
            self.assertNotIn('sk_sqlite_literals(sk_tmp_', baseline)
            self.assertEqual(current.count('sk_sqlite_literals(sk_tmp_'), 6)
            self.assertIn('sk_fn_3_std6_sqlite7_execute(&sk_tmp_', current)  # Deferred list.
            lines = current.splitlines()
            for i, line in enumerate(lines):
                if 'sk_sqlite_literals(sk_tmp_' in line:
                    self.assertTrue(lines[i - 1].strip().startswith('sk_gc_poll('), line)
            expected = b'1\n2\n3\n4\n1\n2\n3\n4\n2\n3\n' * 6 + b'6\n8\n9\nafter 6\n'
            for tag, text, flags in [('base', baseline, ''), ('packed', current, ''),
                                     ('copy', current, '#define SK_SQLITE_COPY_INPUT 1\n')]:
                c = Path(tmp) / (tag + '.c')
                exe = c.with_suffix('.exe')
                c.write_text(flags + '#define SK_GC_STRESS 1\n' + text, encoding='ascii')
                program.link(c, exe, 'native', ())
                p = subprocess.run([exe], timeout=20, capture_output=True)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (0, expected, b''), tag)
