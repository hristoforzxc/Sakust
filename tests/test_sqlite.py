"""Run native Sakust programs against the system SQLite library and real files."""

from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import compile_source_file


ROOT = Path(__file__).resolve().parents[1]


class SQLiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust sql ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'main.sak'
        self.db = self.root / 'склад 1.db'

    def cli(self, *args, code=0):
        run = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sakust', *args], cwd=ROOT,
                             capture_output=True, timeout=45)
        self.assertEqual(run.returncode, code, run.stderr.decode(errors='replace'))
        return run

    def program(self, body, *, stress=False):
        self.source.write_text('import std.sqlite;\nfunc main() {\n' + body + '\n}', encoding='utf-8')
        if not stress:
            return self.cli('run', self.source, '--', self.db).stdout
        self.cli('check', self.source)
        compilation = compile_source_file(self.source)
        c, exe = self.root / 'stress.c', self.root / 'stress.exe'
        c.write_text('#define SK_GC_STRESS 1\n' + compilation.emit_c(), encoding='ascii')
        compilation.link(c, exe, 'native', ())
        return subprocess.check_output([exe, self.db], timeout=15)

    def test_compare_next_uses_strict_types_and_shares_cursor_progress(self):
        self.program('''
            let db = std.sqlite.open_temporary().value;
            let sql = "SELECT ?1,?2,-1,1.25,NULL,x'' UNION ALL SELECT 'a',x'00',4,5,NULL,x''";
            let fields = [std.sqlite.text(copy_text("猫")), std.sqlite.blob(bytes_from([0,255]))];
            let cur = std.sqlite.cursor(db, sql, fields).value;
            let first = std.sqlite.compare_next(cur, [std.sqlite.text("猫"), std.sqlite.blob(bytes_from([0,255])),
                std.sqlite.integer(-1), std.sqlite.real(1.25), std.sqlite.null(), std.sqlite.blob(bytes_from([]))]);
            assert(first.ok && !first.done && first.equal && first.code == 0, first.error);
            assert(std.sqlite.next(cur).values[2].i == 4, "consumed exactly one row");
            for i in 0..2 {
                let end = std.sqlite.compare_next(cur, []);
                assert(end.ok && end.done && !end.equal, "EOF");
            }
            for bad in [std.sqlite.real(-1.0), std.sqlite.text("-1"), std.sqlite.null(), std.sqlite.integer(0)] {
                assert(std.sqlite.restart(cur, fields).ok, "restart");
                let r = std.sqlite.compare_next(cur, [fields[0], fields[1], bad, std.sqlite.real(1.25),
                    std.sqlite.null(), std.sqlite.blob(bytes_from([]))]);
                assert(r.ok && !r.done && !r.equal, "type or value mismatch");
                let short = std.sqlite.compare_next(cur, [std.sqlite.text("a")]);
                assert(short.ok && !short.done && !short.equal && std.sqlite.next(cur).done, "arity");
            }
            assert(std.sqlite.finish(cur).ok && !std.sqlite.compare_next(cur, []).ok, "closed");
            let fail = std.sqlite.cursor(db, "SELECT abs(?)", [std.sqlite.integer(-9223372036854775807-1)]).value;
            let broken = std.sqlite.compare_next(fail, [std.sqlite.integer(1)]);
            assert(!broken.ok && !broken.done && !broken.equal && broken.code != 0, "step failed");
            assert(!std.sqlite.next(fail).ok, "restarted after failure");
            assert(std.sqlite.restart(fail, [std.sqlite.integer(-1)]).ok, "restart");
            assert(std.sqlite.compare_next(fail, [std.sqlite.integer(1)]).equal, "recovered");
            assert(std.sqlite.close(db).ok && !std.sqlite.compare_next(fail, []).ok, "closed db");
        ''', stress=True)

    def test_cursor_reuse_aliases_retained_rows_and_eof_under_gc(self):
        result = self.program('''
            let db = std.sqlite.open(arg_at(0)).value;
            let sql = "SELECT ?1,?2,10 UNION ALL SELECT 'other',x'',NULL";
            let params = [std.sqlite.text(trim(" чай ")), std.sqlite.blob(bytes_from([128, 0, 254]))];
            let opened = std.sqlite.cursor(db, sql, params);
            assert(opened.ok, opened.error);
            let saved = std.sqlite.next(opened.value);
            assert(saved.ok && !saved.done && len(saved.values) == 3, saved.error);
            let alias = opened.value;
            let second = std.sqlite.next(alias);
            assert(second.ok && !second.done && second.values[0].text == "other", "second");
            assert(second.values[1].kind == "blob" && len(second.values[1].bytes) == 0, "empty blob");
            assert(second.values[2].kind == "null", "SQL NULL");
            for i in 0..3 {
                let end = std.sqlite.next(opened.value);
                assert(end.ok && end.done && len(end.values) == 0, "restart at EOF");
            }
            assert(!std.sqlite.restart(alias, [std.sqlite.integer(88)]).ok, "too few bindings");
            assert(!std.sqlite.next(alias).ok, "old bindings");
            assert(std.sqlite.restart(alias, [std.sqlite.text("new"), std.sqlite.real(2.5)]).ok, "restart");
            let row = std.sqlite.next(opened.value);
            assert(row.values[0].text == "new" && row.values[1].f == 2.5, "new bindings");
            assert(std.sqlite.restart(alias, params).ok, "discard tail");
            assert(std.sqlite.next(alias).values[2].i == 10, "new execution");
            assert(std.sqlite.finish(alias).ok && !std.sqlite.finish(opened.value).ok, "double close");
            let again = std.sqlite.cursor(db, "SELECT 4", []).value;
            assert(!std.sqlite.next(alias).ok && !std.sqlite.restart(alias, params).ok, "stale id");
            assert(std.sqlite.next(again).values[0].i == 4, "fresh cursor");
            assert(std.sqlite.close(db).ok, "close connection");
            assert(!std.sqlite.next(again).ok && !std.sqlite.finish(again).ok, "closed parent");
            assert(saved.values[1].bytes == bytes_from([128, 0, 254]), "expired blob");
            print(saved.values[0].text);
        ''', stress=True)
        self.assertEqual(result, 'чай\n'.encode())

    def test_cursor_rejects_mutations_and_discards_partial_rows_after_errors(self):
        result = self.program('''
            let db = std.sqlite.open(arg_at(0)).value;
            assert(std.sqlite.exec(db, "CREATE TABLE t(x INTEGER)", []).ok, "schema");
            for sql in ["INSERT INTO t VALUES (7)", "SELECT 1; SELECT 2", "SELECT ?", "", "bad"] {
                let invalid = std.sqlite.cursor(db, sql, []);
                assert(!invalid.ok && !std.sqlite.next(invalid.value).ok, "invalid query");
            }
            assert(std.sqlite.query(db, "SELECT COUNT(*) FROM t", [], 1).rows[0][0].i == 0, "mutation");
            let opened = std.sqlite.cursor(db, "SELECT 11, CAST(? AS TEXT)", [std.sqlite.blob(bytes_from([255]))]);
            assert(opened.ok, opened.error);
            let bad = std.sqlite.next(opened.value);
            assert(!bad.ok && !bad.done && len(bad.values) == 0 && bad.code != 0, "partial row");
            assert(!std.sqlite.next(opened.value).ok, "implicit restart");
            assert(std.sqlite.restart(opened.value, [std.sqlite.text("ok")]).ok, "recover");
            print(std.sqlite.next(opened.value).values[1].text);
            assert(std.sqlite.finish(opened.value).ok, "finalize");
            let step = std.sqlite.cursor(db, "SELECT abs(?)", [std.sqlite.integer(-9223372036854775807 - 1)]);
            assert(step.ok && !std.sqlite.next(step.value).ok, "step error");
            assert(std.sqlite.restart(step.value, [std.sqlite.integer(-3)]).ok, "reset step failure");
            print(std.sqlite.next(step.value).values[0].i);
            assert(std.sqlite.close(db).ok, "close");
        ''', stress=True)
        self.assertEqual(result, b'ok\n3\n')

    def test_cursor_streams_large_result_with_bounded_managed_heap(self):
        self.source.write_text('''import std.sqlite;
            func main() {
                let db = std.sqlite.open(":memory:").value;
                defer std.sqlite.close(db);
                let sql = "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r WHERE i<100000) SELECT i, zeroblob(256) FROM r";
                let opened = std.sqlite.cursor(db, sql, []);
                assert(opened.ok, opened.error);
                defer std.sqlite.finish(opened.value);
                var total = 0;
                while true {
                    let row = std.sqlite.next(opened.value);
                    assert(row.ok, row.error);
                    if row.done { break; }
                    total = total + row.values[0].i;
                    assert(len(row.values[1].bytes) == 256, "blob");
                }
                print(total);
            }''', 'utf-8')
        app = compile_source_file(self.source)
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        c, exe = self.root / 'meter.c', self.root / 'meter.exe'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + app.emit_c(), 'ascii')
        app.link(c, exe, 'native', ())
        r = subprocess.run([exe], timeout=30, capture_output=True, check=True)
        self.assertEqual(r.stdout, b'5000050000\n')
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertLess(int(r.stderr.split(b'=')[1].split()[0]), 1024 * 1024)

    def test_temporary_databases_are_private_and_disappear_on_close(self):
        result = self.program('''
            assert(!std.sqlite.open("").ok, "empty filename must stay invalid");
            let a = std.sqlite.open_temporary();
            let b = std.sqlite.open_temporary();
            assert(a.ok && b.ok, "temporary databases");
            let db = a.value;
            assert(std.sqlite.exec(db, "CREATE TABLE items(id INTEGER PRIMARY KEY)", []).ok, "schema");
            assert(std.sqlite.begin(db).ok, "transaction");
            assert(std.sqlite.exec(db, "INSERT INTO items VALUES(7)", []).ok, "insert");
            assert(std.sqlite.commit(db).ok, "commit");
            let sql = "SELECT id FROM items";
            assert(!std.sqlite.query(b.value, sql, [], 1).ok, "shared storage");
            print(std.sqlite.query(db, sql, [], 1).rows[0][0].i);
            print(std.sqlite.query(db, "PRAGMA foreign_keys", [], 1).rows[0][0].i);
            assert(std.sqlite.close(db).ok && !std.sqlite.close(a.value).ok, "alias");
            let c = std.sqlite.open_temporary();
            assert(c.ok && !std.sqlite.query(c.value, sql, [], 1).ok, "previous storage survived");
            assert(std.sqlite.close(c.value).ok && std.sqlite.close(b.value).ok, "close");
        ''', stress=True)
        self.assertEqual(result, b'7\n1\n')

    def test_prepared_writes_rebind_after_partial_binding_and_constraint_failures(self):
        result = self.program('''
            let db = std.sqlite.open(arg_at(0)).value;
            assert(std.sqlite.exec(db, "CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, data BLOB)", []).ok, "schema");
            let sql = "INSERT INTO t VALUES(?1,?2,?3);";
            let prepared = std.sqlite.prepare_exec(db, slice("!" + sql + "extra", 1, len(sql) + 1));
            assert(prepared.ok, prepared.error);
            let stmt = prepared.value;
            let alias = stmt;
            let one = std.sqlite.integer(1);
            let text = std.sqlite.text("чай' ?");
            let data = std.sqlite.blob(bytes_from([0, 255]));
            assert(std.sqlite.begin(db).ok, "transaction");
            assert(std.sqlite.execute(stmt, [one, text, data]).ok, "first");
            let duplicate = std.sqlite.execute(alias, [one, text, data]);
            assert(!duplicate.ok && duplicate.code == 19 && duplicate.error != "", "duplicate");
            let two = std.sqlite.integer(2);
            assert(std.sqlite.execute(stmt, [two, text]).code == 25, "missing blob");
            assert(std.sqlite.execute(stmt, [two, text, data, one]).code == 25, "extra parameter");
            var invalid = data;
            invalid.kind = "unknown";
            assert(std.sqlite.execute(stmt, [two, text, invalid]).code == 20, "partial binding");
            let ok = std.sqlite.execute(alias, [two, std.sqlite.null(), std.sqlite.blob(encode_utf8(""))]);
            assert(ok.ok && ok.code == 0 && ok.error == "", ok.error);
            assert(std.sqlite.commit(db).ok, "commit");
            assert(std.sqlite.finalize(alias).ok && !std.sqlite.finalize(stmt).ok, "double finalize");
            let reuse = std.sqlite.prepare_exec(db, "DELETE FROM t WHERE id=?1 AND ?1=3");
            assert(reuse.ok && std.sqlite.execute(reuse.value, [one]).ok, "one numbered parameter");
            assert(!std.sqlite.execute(stmt, [std.sqlite.integer(3), text, data]).ok, "stale statement");
            assert(std.sqlite.close(db).ok, "close");
            print(duplicate.code);
        ''', stress=True)
        self.assertEqual(result, b'19\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT * FROM t ORDER BY id').fetchall(),
                             [(1, "чай' ?", b'\x00\xff'), (2, None, b'')])

    def test_prepare_checks_the_entire_command_and_close_invalidates_only_its_own_statements(self):
        result = self.program('''
            let a = std.sqlite.open_temporary().value;
            let b = std.sqlite.open_temporary().value;
            for db in [a, b] { assert(std.sqlite.exec(db, "CREATE TABLE t(x)", []).ok, "create"); }
            for sql in ["", " ", "NOT SQL", "SELECT 1", "INSERT INTO t VALUES(1); DELETE FROM t"] {
                let bad = std.sqlite.prepare_exec(a, sql);
                assert(!bad.ok && bad.code != 0 && bad.error != "", "invalid SQL accepted");
                assert(!std.sqlite.execute(bad.value, []).ok && !std.sqlite.finalize(bad.value).ok, "invalid token");
            }
            let sql = "INSERT INTO t VALUES(4)";
            let first = std.sqlite.prepare_exec(a, sql).value;
            let second = std.sqlite.prepare_exec(a, "DELETE FROM t").value;
            let other = std.sqlite.prepare_exec(b, sql).value;
            assert(std.sqlite.query(a, "SELECT * FROM t", [], 0).ok, "prepare changed rows");
            assert(std.sqlite.execute(first, []).ok, "insert a");
            assert(std.sqlite.close(a).ok, "unreleased statements blocked close");
            assert(!std.sqlite.prepare_exec(a, sql).ok, "closed connection");
            let c = std.sqlite.open_temporary().value;
            let third = std.sqlite.prepare_exec(c, "CREATE TABLE t(x)").value;
            assert(!std.sqlite.execute(first, []).ok && !std.sqlite.finalize(second).ok, "closed token reused");
            assert(std.sqlite.execute(third, []).ok && std.sqlite.close(c).ok, "unrelated db");
            assert(std.sqlite.execute(other, []).ok, "lost other statement");
            assert(std.sqlite.exec(b, "DROP TABLE t", []).ok, "drop");
            let failed = std.sqlite.execute(other, []);
            assert(!failed.ok && failed.error != "", "schema error lost");
            assert(std.sqlite.exec(b, "CREATE TABLE t(x)", []).ok, "recreate");
            assert(std.sqlite.execute(other, []).ok, "retry after schema change");
            print(std.sqlite.query(b, "SELECT x FROM t", [], 1).rows[0][0].i);
            assert(std.sqlite.close(b).ok, "close");
        ''', stress=True)
        self.assertEqual(result, b'4\n')

    def test_prepared_statement_survives_busy_and_rollback_without_replaying_a_row(self):
        result = self.program('''
            let a = std.sqlite.open_timeout(arg_at(0), 0).value;
            let b = std.sqlite.open_existing(arg_at(0), 0).value;
            defer std.sqlite.close(a);
            defer std.sqlite.close(b);
            assert(std.sqlite.exec(a, "CREATE TABLE t(x INTEGER UNIQUE ON CONFLICT ROLLBACK)", []).ok, "table");
            let command = std.sqlite.prepare_exec(b, "INSERT INTO t VALUES(?)");
            assert(command.ok, command.error);
            defer std.sqlite.finalize(command.value);
            assert(std.sqlite.begin(a).ok, "lock");
            let busy = std.sqlite.execute(command.value, [std.sqlite.integer(42)]);
            assert(!busy.ok && busy.code == 5, busy.error);
            assert(std.sqlite.rollback(a).ok, "unlock");
            assert(std.sqlite.begin(b).ok, "begin");
            let arg = [std.sqlite.integer(7)];
            assert(std.sqlite.execute(command.value, arg).ok, "first insert");
            let failed = std.sqlite.execute(command.value, arg);
            assert(failed.code == 19 && !std.sqlite.in_transaction(b), "implicit rollback");
            assert(std.sqlite.begin(b).ok, "restart");
            assert(std.sqlite.execute(command.value, [std.sqlite.integer(8)]).ok, "new value");
            assert(std.sqlite.commit(b).ok, "commit");
            print(failed.code);
        ''', stress=True)
        self.assertEqual(result, b'19\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT x FROM t').fetchall(), [(8,)])

    def test_open_existing_does_not_create_a_database_on_a_missing_path(self):
        output = self.program('''
            let path = arg_at(0);
            assert(!std.sqlite.open_existing(":memory:", 0).ok, "temporary database");
            assert(!std.sqlite.open_existing("file::memory:", 0).ok, "URI");
            let first = std.sqlite.open_existing(path, 1000);
            assert(!first.ok && first.code != 0 && first.error != "", "created missing database");
            assert(!try_read_bytes(path).ok, "stray file");
            let created = std.sqlite.open(path).value;
            assert(std.sqlite.exec(created, "create table t(i)", []).ok, "create");
            assert(std.sqlite.close(created).ok, "close");
            let db = std.sqlite.open_existing(path, 0);
            assert(db.ok, db.error);
            assert(std.sqlite.exec(db.value, "insert into t values(11)", []).ok, "write");
            print(std.sqlite.close(db.value).ok);
        ''', stress=True)
        self.assertEqual(output, b'true\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select * from t').fetchall(), [(11,)])

    def test_open_readonly_cannot_write_or_create_and_supports_read_transactions(self):
        output = self.program('''
            let path = arg_at(0);
            for bad in ["", ":memory:", "file::memory:", path] {
                let r = std.sqlite.open_readonly(bad, 0);
                assert(!r.ok && r.code != 0 && r.error != "", "accepted invalid or missing database");
            }
            assert(!try_read_bytes(path).ok, "created file");
            let writer = std.sqlite.open(path).value;
            assert(std.sqlite.exec(writer, "CREATE TABLE t(id)", []).ok, "create");
            assert(std.sqlite.exec(writer, "INSERT INTO t VALUES(42)", []).ok, "insert");
            assert(std.sqlite.close(writer).ok, "close");
            for n in [-1, 2147483648] { assert(!std.sqlite.open_readonly(path, n).ok, "timeout"); }
            let opened = std.sqlite.open_readonly(slice(path + "!", 0, len(path)), 1000);
            assert(opened.ok, opened.error);
            let db = opened.value;
            assert(std.sqlite.begin_read(db).ok && std.sqlite.in_transaction(db), "begin");
            let rows = std.sqlite.query(db, "SELECT id FROM t", [], 1);
            assert(rows.ok, rows.error);
            print(rows.rows[0][0].i);
            assert(std.sqlite.commit(db).ok && !std.sqlite.in_transaction(db), "commit");
            for sql in ["DELETE FROM t", "INSERT INTO t VALUES(1)", "DROP TABLE t", "PRAGMA user_version=1"] {
                let r = std.sqlite.exec(db, sql, []);
                assert(!r.ok && r.code == 8 && r.error != "", sql);
            }
            assert(std.sqlite.close(db).ok, "close reader");
            assert(!std.sqlite.begin_read(db).ok, "closed");
        ''', stress=True)
        self.assertEqual(output, b'42\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT id FROM t').fetchall(), [(42,)])
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (0,))

    def test_first_read_pins_a_wal_snapshot_until_the_transaction_ends(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
            db.executescript('CREATE TABLE t(id INTEGER); INSERT INTO t VALUES (1);')
        output = self.program('''
            let writer = std.sqlite.open_existing(arg_at(0), 0).value;
            defer std.sqlite.close(writer);
            let reader = std.sqlite.open_readonly(arg_at(0), 0).value;
            defer std.sqlite.close(reader);
            assert(std.sqlite.begin_read(reader).ok, "begin");
            assert(std.sqlite.exec(writer, "INSERT INTO t VALUES(2)", []).ok, "before read");
            print(std.sqlite.query(reader, "SELECT count(*) FROM t", [], 1).rows[0][0].i);
            assert(std.sqlite.exec(writer, "INSERT INTO t VALUES(3)", []).ok, "during read");
            print(std.sqlite.query(reader, "SELECT count(*) FROM t", [], 1).rows[0][0].i);
            assert(std.sqlite.commit(reader).ok, "commit");
            print(std.sqlite.query(reader, "SELECT count(*) FROM t", [], 1).rows[0][0].i);
        ''')
        self.assertEqual(output, b'2\n2\n3\n')

    def test_empty_error_text_and_automatic_rollback_are_distinct_from_success(self):
        output = self.program('''
            let db = std.sqlite.open(":memory:").value;
            assert(std.sqlite.exec(db, "CREATE TABLE t(x)", []).ok, "create");
            let sql = "CREATE TRIGGER no BEFORE INSERT ON t BEGIN SELECT raise(rollback, ''); END";
            assert(std.sqlite.exec(db, sql, []).ok, "trigger");
            assert(!std.sqlite.in_transaction(db), "initial");
            assert(std.sqlite.begin(db).ok && std.sqlite.in_transaction(db), "begin");
            let result = std.sqlite.exec(db, "INSERT INTO t VALUES(1)", []);
            assert(!result.ok && result.code == 19 && result.error != "", "lost error");
            print(std.sqlite.in_transaction(db));
            assert(std.sqlite.close(db).ok && !std.sqlite.in_transaction(db), "closed");
        ''')
        self.assertEqual(output, b'false\n')

    def test_mixed_columns_remain_independent_after_stepping_restarting_and_closing(self):
        out = self.program('''
            let db = std.sqlite.open(arg_at(0)).value;
            let sql = """
                SELECT ?1,?2,'👁',x'0000ff',zeroblob(8192),zeroblob(4079),null,'',x'',
                       '9','10','11','12','13','14','15','16','17','18','19','20',0,0.125
                UNION ALL
                SELECT 'new',x'09','other',x'00',x'',x'',null,'',x'',
                       '9','10','11','12','13','14','15','16','17','18','19','20',1,1.0
            """;
            let cur = std.sqlite.cursor(db, sql, [std.sqlite.text(copy_text("owned")),
                std.sqlite.blob(bytes_from([0,1,255]))]).value;
            let first = std.sqlite.next(cur);
            assert(first.ok && !first.done, first.error);
            let bytes = first.values[1].bytes;
            let eye = first.values[2].text;
            assert(std.sqlite.next(cur).values[0].text == "new", "next row");
            let again = std.sqlite.restart(cur, [std.sqlite.text("next"), std.sqlite.blob(bytes_from([6]))]);
            assert(again.ok, again.error);
            let other = std.sqlite.next(cur);
            assert(other.ok && other.values[0].text == "next", other.error);
            assert(std.sqlite.finish(cur).ok, "finish");
            let wide = std.sqlite.query(db, """
                SELECT 'a','b','c','d','e','f','g','h','i','j','k','l','m','n','o','p','q','r', x'ff00'
            """, [], 1);
            assert(wide.ok, wide.error);
            assert(std.sqlite.close(db).ok, "close");
            for i in 0..120 { let junk = copy_text(f"trash {i}"); }
            let row = first.values;
            assert(row[0].text == "owned" && eye == "👁" && bytes == bytes_from([0,1,255]), "slices");
            assert(row[3].bytes == bytes_from([0,0,255]) && len(row[4].bytes) == 8192, "large blob");
            assert(len(row[5].bytes) == 4079 && row[6].kind == "null", "tail");
            assert(row[7].text == "" && row[8].kind == "blob" && len(row[8].bytes) == 0, "empty");
            for i in 9..21 { assert(row[i].text == str(i), "column mismatch"); }
            assert(row[21].i == 0 && row[22].f == 0.125, "numbers");
            assert(wide.rows[0][18].bytes == bytes_from([255,0]), "extra blob");
            for i in 0..18 { write_stdout(wide.rows[0][i].text); }
        ''', stress=True)
        self.assertEqual(out, b'abcdefghijklmnopqr')

    def test_short_keys_do_not_keep_large_blob_allocations_alive(self):
        self.source.write_text('''
            import std.sqlite;
            func key(cur: std.sqlite.Cursor) -> String {
                let row = std.sqlite.next(cur);
                assert(row.ok && len(row.values[1].bytes) == 131072, "large blob");
                return row.values[0].text;
            }
            func main() {
                let db = std.sqlite.open_temporary().value;
                let cur = std.sqlite.cursor(db, """
                    WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i+1 FROM n WHERE i<63)
                    SELECT 'k'||i, zeroblob(131072), x'000102ff' FROM n
                """, []).value;
                var saved: Array<String> = [];
                for i in 0..64 { push(saved, key(cur)); }
                assert(std.sqlite.finish(cur).ok && std.sqlite.close(db).ok, "close");
                for i in 0..64 { assert(saved[i] == f"k{i}", "stale view"); }
                print(len(saved));
            }
        ''', encoding='ascii')
        app = compile_source_file(self.source)
        unit = self.root / 'bounded.c'
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        unit.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + meter + '\n' + app.emit_c(), 'ascii')
        exe = unit.with_suffix('.exe')
        app.link(unit, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, cwd=self.root, timeout=25)
        self.assertEqual((p.returncode, p.stdout), (0, b'64\n'), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_typed_parameters_and_owned_results_survive_gc_and_close(self):
        output = self.program('''
            let name = arg_at(0) + "!";
            let opened = std.sqlite.open(slice(name, 0, len(name) - 1));
            assert(opened.ok, opened.error);
            let db = opened.value;
            assert(std.sqlite.exec(db, "CREATE TABLE t(i, f, s, b, n, e, z)", []).ok, "schema");
            let buf = bytes_from([9, 0, 255, 1]);
            let args = [std.sqlite.integer(-9223372036854775808), std.sqlite.real(1.25),
                        std.sqlite.text(slice("!чай' ?!", 1, 10)), std.sqlite.blob(slice(buf, 1, 3)),
                        std.sqlite.null(), std.sqlite.text(""), std.sqlite.blob(encode_utf8(""))];
            let inserted = std.sqlite.exec(db, "INSERT INTO t VALUES(?,?,?,?,?,?,?)", args);
            assert(inserted.ok, inserted.error);
            let r = std.sqlite.query(db, "SELECT * FROM t WHERE i = ?1 OR i = ?1;  ", [args[0]], 1);
            assert(r.ok && len(r.rows) == 1, r.error);
            assert(std.sqlite.close(db).ok, "close");
            let row = r.rows[0];
            for i in 0..100 { let s = copy_text(str(i)); }
            assert(row[0].kind == "integer" && row[0].i == -9223372036854775808, "int");
            assert(row[1].kind == "real" && row[1].f == 1.25, "real");
            assert(row[2].kind == "text", "text");
            assert(row[3].kind == "blob" && row[3].bytes == bytes_from([0,255]), "blob");
            assert(row[4].kind == "null", "null");
            assert(row[5].kind == "text" && len(row[5].text) == 0, "empty text");
            assert(row[6].kind == "blob" && len(row[6].bytes) == 0, "empty blob");
            print(row[2].text);
        ''', stress=True)
        self.assertEqual(output, "чай' ?\n".encode())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select * from t').fetchall(),
                             [(-2**63, 1.25, "чай' ?", b'\0\xff', None, '', b'')])

    def test_error_recovery_never_returns_partial_rows_or_runs_extra_sql(self):
        output = self.program('''
            let db = std.sqlite.open(":memory:").value;
            assert(std.sqlite.exec(db, "create table t(x integer primary key)", []).ok, "create");
            assert(!std.sqlite.exec(db, "insert into t values(1); delete from t", []).ok, "tail");
            assert(!std.sqlite.exec(db, "insert into t values(?)", []).ok, "missing binding");
            assert(!std.sqlite.exec(db, "insert into t values(2)", [std.sqlite.null()]).ok, "extra binding");
            assert(!std.sqlite.query(db, "insert into t values(3)", [], 1).ok, "query wrote");
            assert(!std.sqlite.exec(db, "select 1", []).ok, "discarded row");
            assert(!std.sqlite.exec(db, "   ", []).ok, "empty SQL");
            assert(std.sqlite.query(db, "select x from t", [], 0).ok, "unexpected write");
            assert(std.sqlite.exec(db, "insert into t values(1),(2)", []).ok, "insert");
            let duplicate = std.sqlite.exec(db, "insert into t values(1)", []);
            assert(!duplicate.ok && duplicate.code == 19 && len(duplicate.error) > 0, "constraint");
            let limited = std.sqlite.query(db, "select * from t", [], 1);
            assert(!limited.ok && len(limited.rows) == 0, "truncation");
            assert(!std.sqlite.query(db, "select 1", [], -1).ok, "negative budget");
            for bad in ["select 1 union all select cast(x'80' as text)", "select char(0)"] {
                let r = std.sqlite.query(db, bad, [], 2);
                assert(!r.ok && len(r.rows) == 0, "invalid String");
            }
            print(std.sqlite.query(db, "select sum(x) from t", [], 1).rows[0][0].i);
            assert(std.sqlite.close(db).ok, "close");
        ''')
        self.assertEqual(output, b'3\n')

    def test_busy_rollback_close_and_stale_handles(self):
        output = self.program('''
            let path = arg_at(0);
            assert(!std.sqlite.open_timeout(path, -1).ok, "timeout");
            assert(!std.sqlite.open("").ok, "empty file");
            let a = std.sqlite.open(path).value;
            let b = std.sqlite.open_timeout(path, 0).value;
            assert(std.sqlite.exec(a, "create table t(s)", []).ok, "schema");
            assert(std.sqlite.begin(a).ok, "first writer");
            assert(std.sqlite.begin(b).code == 5, "second writer");
            assert(std.sqlite.exec(a, "insert into t values(4)", []).ok, "pending");
            assert(std.sqlite.rollback(a).ok, "rollback");
            assert(std.sqlite.begin(b).ok, "lock release");
            assert(std.sqlite.exec(b, "insert into t values(5)", []).ok, "insert");
            assert(std.sqlite.commit(b).ok, "commit");
            assert(std.sqlite.begin(a).ok, "begin again");
            assert(std.sqlite.exec(a, "insert into t values(6)", []).ok, "pending");
            assert(std.sqlite.close(a).ok, "close active");
            let c = std.sqlite.open(path).value;
            assert(!std.sqlite.close(a).ok, "double close");
            assert(!std.sqlite.query(a, "select 1", [], 1).ok, "stale handle");
            print(std.sqlite.query(c, "select sum(s) from t", [], 1).rows[0][0].i);
            assert(std.sqlite.close(b).ok && std.sqlite.close(c).ok, "cleanup");
        ''')
        self.assertEqual(output, b'5\n')

    def test_only_importers_require_native_sqlite_and_ffi_still_works(self):
        self.source.write_text('''
            import std.sqlite;
            extern func twice(x: Int) -> Int;
            func test_db() {
                let db = std.sqlite.open(":memory:").value;
                assert(twice(std.sqlite.query(db, "SELECT 21", [], 1).rows[0][0].i) == 42, "adapter");
                assert(std.sqlite.close(db).ok, "close");
            }
            func main() { test_db(); }
        ''', encoding='ascii')
        adapter = self.root / 'double.c'
        adapter.write_text('int64_t sakust_ffi_twice(int64_t x) { return x * 2; }', encoding='ascii')
        header = self.cli('emit-c', '--header', self.source).stdout
        self.assertIn(b'sakust_ffi_twice', header)
        self.assertNotIn(b'sqlite', header)
        self.assertIn(b'1 passed', self.cli('test', self.source, '--link-c', adapter).stdout)
        for target in ['wasm32-wasi', 'linux-x64', 'linux-arm64']:
            result = self.cli('build', '--target', target, self.source, '--link-c', adapter, code=1)
            self.assertIn(b'std.sqlite', result.stderr)
            self.assertIn(b'native', result.stderr)

    def test_abrupt_process_exit_during_write_recovers_original_pages(self):
        # A separate process bypasses both explicit close and the atexit hook.
        # Spill more pages than the cache holds, so recovery must use the journal.
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('create table t(x blob)')
            db.execute("insert into t values(x'41')")
            db.commit()
        self.source.write_text('''
            import std.sqlite;
            extern func stop();
            func main() {
                let db = std.sqlite.open(arg_at(0)).value;
                assert(std.sqlite.exec(db, "PRAGMA cache_size = 5", []).ok, "cache");
                assert(std.sqlite.begin(db).ok, "begin");
                assert(std.sqlite.exec(db, "UPDATE t SET x=zeroblob(1000000)", []).ok, "write");
                assert(std.sqlite.exec(db, "INSERT INTO t VALUES(zeroblob(1000000))", []).ok, "insert");
                stop();
            }
        ''', encoding='ascii')
        adapter = self.root / 'stop.c'
        adapter.write_text('#include <stdlib.h>\nvoid sakust_ffi_stop(void) { _Exit(42); }', encoding='ascii')
        self.cli('run', '--link-c', adapter, self.source, '--', self.db, code=42)
        self.assertTrue(Path(str(self.db) + '-journal').is_file())
        self.assertEqual(self.program('''
            let db = std.sqlite.open(arg_at(0)).value;
            let r = std.sqlite.query(db, "SELECT hex(x) FROM t", [], 1);
            assert(r.ok, r.error);
            print(r.rows[0][0].text);
            assert(std.sqlite.close(db).ok, "close");
        '''), b'41\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('pragma integrity_check').fetchone(), ('ok',))
