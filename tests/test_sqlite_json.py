"""Native streaming JSON Lines, including validation and failed publication."""

from contextlib import closing
import json
from pathlib import Path
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import compile_source_file

ROOT = Path(__file__).resolve().parents[1]
IMPORTS = 'import std.fs; import std.sqlite; import std.sqlite_json;\n'


class SQLiteJsonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust sql json ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'данные 1.jsonl'

    def build(self, source, prefix='#define SK_GC_STRESS 1\n'):
        src = self.root / 'export.sak'
        src.write_text(IMPORTS + source, 'utf-8')
        unit = compile_source_file(src)
        c, self.exe = src.with_suffix('.c'), src.with_suffix('.exe')
        code = unit.emit_c()
        c.write_text(prefix + code, encoding='ascii')
        unit.link(c, self.exe, 'native', ())
        return code

    def run_app(self, *args):
        result = subprocess.run([self.exe, self.path, *args], cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return result

    def test_parameters_keys_values_and_append(self):
        code = self.build(r'''
            func flag() -> String {
                var value = "";
                for j in 0..50 { value = f"live_{j}"; }
                return slice(value, 0, 4);
            }
            func main() {
                let db = std.sqlite.open_temporary().value;
                let f = std.fs.stage(arg_at(0)).value;
                assert(std.sqlite.begin_read(db).ok, "transaction");
                let empty = std.sqlite_json.write_lines(db, "SELECT 1 WHERE 0", [], [], f);
                assert(empty.ok && empty.rows == 0, empty.error);
                let sql = "SELECT ?1 AS [имя\"\\],?2 AS live,?3 AS min,?4 AS max,NULL AS none";
                let a = std.sqlite_json.write_lines(db, sql,
                    [std.sqlite.text(copy_text("☀\n\t\r\\\"猫")), std.sqlite.integer(1),
                     std.sqlite.integer(-9223372036854775807 - 1), std.sqlite.integer(9223372036854775807)],
                    [flag()], f);
                assert(a.ok && a.code == 0 && a.rows == 1, a.error);
                let other = "SELECT 0 AS x,1.75 AS d, char(1,8,12,31) AS s UNION ALL SELECT NULL, -2.5, ''";
                let b = std.sqlite_json.write_lines(db, other, [], ["x"], f);
                assert(b.ok && b.rows == 2, b.error);
                assert(std.sqlite.in_transaction(db), "unexpected commit");
                assert(std.sqlite.commit(db).ok && std.sqlite.close(db).ok, "close");
                assert(std.fs.commit_new(f).ok, "publish");
            }
        ''')
        self.run_app()
        self.assertRegex(code, r'sk_fn_3_std11_sqlite_json11_write_lines\([^;\n]+, &sk_tmp_\d+, &sk_tmp_\d+,')
        expected = [{'имя"\\': '☀\n\t\r\\"猫', 'live': True, 'min': -2**63, 'max': 2**63-1, 'none': None},
                    {'x': False, 'd': 1.75, 's': '\x01\b\f\x1f'}, {'x': None, 'd': -2.5, 's': ''}]
        wire = ''.join(json.dumps(x, ensure_ascii=False, separators=(',', ':')) + '\n' for x in expected)
        self.assertEqual(self.path.read_bytes(), wire.encode())

    def test_rejection_consumes_neither_db_nor_writer_but_prevents_publication(self):
        self.path.write_bytes(b'original')
        self.build('''
            func reject(db: std.sqlite.Database, sql: String, flags: Array<String>, rows: Int) {
                let f = std.fs.stage(arg_at(0)).value;
                assert(std.fs.text(f, "prefix").ok, "write");
                let r = std.sqlite_json.write_lines(db, sql, [], flags, f);
                assert(!r.ok && r.code != 0 && r.error != "" && r.rows == rows, sql);
                assert(!std.sqlite_json.write_lines(db, "SELECT 1", [], [], f).ok, "writer revived");
                assert(!std.fs.commit(f).ok, "published incomplete file");
                assert(!std.fs.discard(f).ok, "writer was not consumed");
            }
            func main() {
                let db = std.sqlite.open_temporary().value;
                assert(std.sqlite.exec(db, "CREATE TABLE t(x)", []).ok, "schema");
                for sql in ["SELECT x'12'", "SELECT CAST(x'80' AS TEXT)", "SELECT char(0)",
                            "SELECT 1e999", "SELECT 1 AS x,2 AS x", "SELECT 1 AS x,2 AS x WHERE 0",
                            "SELECT ?", "SELECT 1; SELECT 2", "INSERT INTO t VALUES(1)", "", "bad"] {
                    reject(db, sql, [], 0);
                }
                for sql in ["SELECT '1' AS x", "SELECT 1.0 AS x", "SELECT -1 AS x", "SELECT 2 AS x",
                            "SELECT 1 AS y WHERE 0", "SELECT 1 AS X"] { reject(db, sql, ["x"], 0); }
                reject(db, "SELECT 1 AS x,0 AS y", ["x", "x"], 0);
                reject(db, "SELECT 1 AS x", ["x", "x"], 0);
                reject(db, "SELECT 1 UNION ALL SELECT abs(-9223372036854775808)", [], 1);
                reject(db, "SELECT hex(zeroblob(70000)) UNION ALL SELECT x'00'", [], 1);
                assert(std.sqlite.query(db, "SELECT * FROM t", [], 0).ok, "mutation");
                let file = std.fs.stage(arg_at(0)).value;
                assert(std.fs.discard(file).ok, "discard");
                let stale = std.sqlite_json.write_lines(db, "SELECT 1", [], [], file);
                assert(!stale.ok && stale.code != 0 && stale.rows == 0, "closed file");
                assert(std.sqlite.close(db).ok, "close");
                reject(db, "SELECT 1", [], 0);
            }
        ''')
        self.run_app()
        self.assertEqual(self.path.read_bytes(), b'original')
        self.assertEqual(list(self.root.glob(self.path.name + '*')), [self.path])

    def test_large_fields_and_precision_through_system_sqlite(self):
        db = self.root / 'data.db'
        rng = random.Random(1024)
        rows = [(0.125, 'я' * 32767 + '\n😅\\' + 'z' * 140000), (2.0**-1074, '\r' * 65535),
                (sys.float_info.max, '"\\\t'), (-sys.float_info.min, 'ok'), (1.0000000000000002, '1')]
        rows.extend((rng.uniform(-1, 1) * (2.0**rng.randrange(-1022, 1024)), '') for _ in range(500))
        with closing(sqlite3.connect(db)) as conn:
            conn.execute('CREATE TABLE t(d REAL, x TEXT)')
            conn.executemany('INSERT INTO t VALUES(?,?)', rows)
            conn.commit()
        self.build('''
            func main() {
                let db = std.sqlite.open_readonly(arg_at(1), 0).value;
                let f = std.fs.stage(arg_at(0)).value;
                let r = std.sqlite_json.write_lines(db, "SELECT d,x FROM t ORDER BY rowid", [], [], f);
                assert(r.ok && r.rows == 505, r.error);
                assert(std.sqlite.close(db).ok && std.fs.commit(f).ok, "commit");
            }
        ''')
        self.run_app(db)
        lines = self.path.read_bytes().splitlines()
        self.assertEqual(len(lines), len(rows))
        for line, (x, s) in zip(lines, rows, strict=True):
            parsed = json.loads(line)
            self.assertEqual(parsed['d'], x)
            self.assertEqual(parsed['x'], s)

    def test_bounded_allocation_count_across_a_hundred_thousand_rows(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        self.build('''
            func main() {
                let db = std.sqlite.open_temporary().value;
                let f = std.fs.stage(arg_at(0)).value;
                let n = parse_int(arg_at(1));
                let sql = "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM r WHERE i<?) SELECT i,'ok' AS tag,i%2 AS b FROM r";
                let r = std.sqlite_json.write_lines(db, sql, [std.sqlite.integer(n)], ["b"], f);
                assert(r.ok && r.rows == n, r.error);
                assert(std.sqlite.close(db).ok && std.fs.commit(f).ok, "commit");
            }
        ''', '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n')
        calls = []
        for n in (1, 100000):
            result = self.run_app(str(n))
            m = re.fullmatch(rb'calls=(\d+) requested=\d+ heap peak=(\d+) live=0\s*', result.stderr)
            self.assertIsNotNone(m, result.stderr)
            calls.append(int(m[1]))
            self.assertLess(int(m[2]), 256 * 1024)
            self.assertEqual(self.path.read_bytes().count(b'\n'), n)
        # A tiny first write may additionally allocate the stdio buffer.
        self.assertLessEqual(calls[1], calls[0])
