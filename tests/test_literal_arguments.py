"""Immediate borrowed arrays must preserve ownership, length and argument order."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file


class LiteralArgumentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust literal ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile_and_run(self, program, expected):
        source = self.root / 'literal.sak'
        source.write_text(program, encoding='utf-8')
        app = compile_source_file(source)
        c = self.root / 'literal.c'
        code = app.emit_c()
        c.write_text('#define SK_GC_STRESS 1\n' + code, 'ascii')
        exe = c.with_suffix('.exe')
        app.link(c, exe, 'native', ())
        r = subprocess.run([exe], cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr, r.stdout), (0, b'', expected))
        return code

    def test_borrowed_elements_and_separator_are_rooted_in_source_order(self):
        code = self.compile_and_run('''
            import std.binary;
            func part(n: Int) -> String {
                print(n);
                var s = "";
                for i in 0..29 { s = f"temporary {n} {i}"; }
                return slice(s, 10, 11);
            }
            func main() {
                print(join([part(1), part(2), part(3)], part(4)));
                let joined = std.binary.join([encode_utf8(part(5)), encode_utf8(part(6))], encode_utf8(part(7)));
                write_stdout_bytes(joined);
                print("");
                print(join([join([part(8)], ""), part(9)], "-"));
                print(len(std.binary.join([], bytes_from([1]))));
                print(len(join([], "unused")));
            }
        ''', b'1\n2\n3\n4\n14243\n5\n6\n7\n576\n8\n9\n8-9\n0\n0\n')
        self.assertRegex(code, r'sk_fn_3_std6_binary4_join\([^;\n]*, &sk_tmp_\d+,')
        self.assertIn('sk_join(&sk_tmp_', code)

    def test_literal_cutoff_and_user_owned_arrays(self):
        def nums(n):
            return ','.join(map(str, range(n)))

        code = self.compile_and_run('''
            func keep(data: Array<Int>) -> Array<Int> { push(data, 99); return data; }
            func later(parts: Array<String>) { push(parts, "end"); print(join(parts, ":")); }
            func main() {
                defer later([copy_text("deferred")]);
                let saved = keep([41, 42]);
                write_stdout_bytes(bytes_from([''' + nums(16) + ''']));
                write_stdout_bytes(bytes_from([''' + nums(17) + ''']));
                var data: Array<U8> = [0, 99, 255];
                let moved = take_bytes(data);
                write_stdout_bytes(moved);
                print(saved[2]);
            }
        ''', bytes(range(16)) + bytes(range(17)) + b'\0c\xff99\ndeferred:end\n')
        self.assertRegex(code, r'\.length = sk_tmp_\d+\.capacity = 16;')
        self.assertNotRegex(code, r'\.length = sk_tmp_\d+\.capacity = 17;')
        self.assertNotRegex(code, r'sk_take_bytes\(&sk_tmp_')

    def test_temporary_sqlite_bindings_remain_valid_after_statement_returns(self):
        code = self.compile_and_run('''
            import std.sqlite;
            func cell(n: Int) -> std.sqlite.Value {
                var s = "";
                for i in 0..15 { s = f"row{n} value{i}"; }
                return std.sqlite.text(s);
            }
            func limit() -> Int { let item = cell(8); return len(item.text); }
            func main() {
                let db = std.sqlite.open_temporary().value;
                let create = std.sqlite.exec(db, "CREATE TABLE t(x,y)", []);
                assert(create.ok, create.error);
                let cmd = std.sqlite.prepare_exec(db, "INSERT INTO t VALUES(?,?)").value;
                let ok = std.sqlite.execute(cmd, [cell(1), cell(2)]);
                assert(ok.ok && std.sqlite.finalize(cmd).ok, ok.error);
                let results = std.sqlite.query(db, "SELECT x,y,? FROM t", [cell(3)], limit());
                assert(results.ok, results.error);
                let cursor = std.sqlite.cursor(db, "SELECT ?,?", [cell(4), cell(5)]).value;
                for i in 0..35 { let temp = cell(i); }
                let first = std.sqlite.next(cursor);
                let again = std.sqlite.restart(cursor, [cell(6), std.sqlite.blob(bytes_from([9,0,8]))]);
                assert(again.ok, again.error);
                for i in 0..35 { let temp = cell(i); }
                let second = std.sqlite.next(cursor);
                assert(std.sqlite.finish(cursor).ok && std.sqlite.close(db).ok, "close");
                for v in results.rows[0] { print(v.text); }
                for v in first.values { print(v.text); }
                print(second.values[0].text);
                write_stdout_bytes(second.values[1].bytes);
            }
        ''', b''.join(f'row{i} value14\n'.encode() for i in range(1, 7)) + b'\x09\0\x08')
        for fn in ('exec', 'execute', 'query', 'cursor', 'restart'):
            self.assertRegex(code, rf'sk_fn_3_std6_sqlite\d+_{fn}\([^;\n]*, &sk_tmp_\d+')
