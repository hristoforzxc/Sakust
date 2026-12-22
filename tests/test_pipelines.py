import csv
import io
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / 'main.sak'
        self.exe = self.root / 'main.exe'

    def compile(self, program):
        self.source.write_text(program, encoding='utf-8')
        return compile_source_file(self.source)

    def build(self, program):
        try:
            build_executable(self.compile(program), self.exe)
        except CompileError as error:
            self.fail(error.format())

    def call(self, data, *args, code=0):
        result = subprocess.run([self.exe, *args], input=data, capture_output=True,
                                timeout=20, cwd=self.root)
        self.assertEqual(result.returncode, code, result.stderr)
        if not code:
            self.assertEqual(result.stderr, b'')
        return result

    def test_pipes_preserve_bytes_and_eof_and_keep_errors_off_stdout(self):
        self.build('''
            func main() -> Int {
                let input: IoResult = try_read_stdin();
                if !input.ok { eprint(input.error); return 1; }
                write_stdout(input.value);
                write_stdout(read_stdin());
                return 0;
            }
        ''')
        for data in (b'', b'a\x1ab\r\n', b'z' * 4095 + '🙂'.encode(), b'x' * 65536):
            self.assertEqual(self.call(data).stdout, data)
        for bad, message in [(b'\0', b'NUL'), (b'\xed\xa0\x80', b'UTF-8'), (b'\xc2', b'UTF-8')]:
            result = self.call(b'a' * 4095 + bad, code=1)
            self.assertEqual(result.stdout, b'')
            self.assertIn(message, result.stderr)

    def test_lines_make_the_same_views_when_collected_and_iterated(self):
        self.build(r'''
            func once(t: String) -> String { print("once"); return t; }
            func main() {
                let t = read_stdin();
                let xs = lines(t);
                print(len(xs));
                print(join(xs, "|"));
                for line in lines(once(t)) { print("[" + line + "]"); }
            }
        ''')
        for text, parts in [('', []), ('\r\n', ['']), ('\r\r', ['', '']),
                            ('a\r\n\nёж\rb\n', ['a', '', 'ёж', 'b']), ('x\v🙂', ['x\v🙂'])]:
            expected = [str(len(parts)), '|'.join(parts), 'once', *(f'[{s}]' for s in parts)]
            self.assertEqual(self.call(text.encode()).stdout, ('\n'.join(expected) + '\n').encode())

    def test_decimal_parser_checks_entire_slice_and_signed_limits(self):
        self.build('''
            func main() {
                if arg_count() == 1 { print(parse_int(arg_at(0))); return; }
                for s in lines(read_stdin()) {
                    let result: IntResult = try_parse_int(s);
                    if result.ok { print(result.value); }
                    else { print(result.error); }
                }
                print(parse_int(slice("1234", 0, 2)));
            }
        ''')
        numbers = ['+0', '-0', '0000023', '-9223372036854775808', '9223372036854775807']
        bad = ['', ' 1', '1 ', '+', '-', '--1', '1.5', '1e2', '０', '0x2', '1_0', '12x']
        large = ['9223372036854775808', '-9223372036854775809', '9' * 2000]
        data = '\n'.join(numbers + bad + large).encode()
        values = self.call(data).stdout.decode().splitlines()
        self.assertEqual(values[:5], ['0', '0', '23', '-9223372036854775808', '9223372036854775807'])
        self.assertEqual(len(values), len(numbers + bad + large) + 1)
        for error in values[5:-4]:
            self.assertIn('invalid', error)
        for error in values[-4:-1]:
            self.assertIn('overflow', error)
        self.assertEqual(values[-1], '12')
        self.assertIn(b'overflow', self.call(b'', large[0], code=70).stderr)

    def test_pipeline_calls_are_statically_checked(self):
        for program, message in [
            ('func main() { let v = [1]; clear(v); }', 'mutable array'),
            ('func main() { clear(); }', 'expects 1'),
            ('func main() { parse_int(1); }', 'expected String'),
            ('func main() { try_read_stdin(0); }', 'expects 0'),
            ('func main() { let s: String = try_parse_int("3").value; }', 'found Int'),
            ('struct IntResult {} func main() {}', 'reserved'),
            ('func f<IntResult>(x: IntResult) {} func main() {}', 'reserved'),
            ('import std.csv; func main() { std.csv.row([1]); }', 'expected Array<String>'),
        ]:
            with self.subTest(program=program), self.assertRaisesRegex(CompileError, message):
                self.compile(program)

    def test_csv_matches_independent_reader_and_writer_including_multiline_fields(self):
        self.build(r'''
            import std.csv;
            func main() -> Int {
                let rows: std.csv.Table = std.csv.parse(read_stdin());
                if !rows.ok { eprint(str(rows.record) + ": " + rows.error); return 1; }
                for row in rows.value { write_stdout(std.csv.row(row) + "\r\n"); }
                return 0;
            }
        ''')
        rng = random.Random(9941)
        records = [[''], ['a', '', 'b', ''], ['"', 'a"b', 'x\r\ny', '🙂'], ['\ufeffx']]
        for _ in range(400):
            records.append([''.join(rng.choices('aб🙂, "\r\n\t', k=rng.randrange(18)))
                            for _ in range(1 + rng.randrange(5))])
        stream = io.StringIO(newline='')
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerows(records)
        data = ('\ufeff' + stream.getvalue()).encode()
        output = self.call(data).stdout.decode()
        self.assertEqual(list(csv.reader(io.StringIO(output, newline=''), strict=True)), records)
        self.assertEqual(self.call(b'a,\rb,c\r\n\n"x"').stdout, b'a,\r\nb,c\r\n""\r\nx\r\n')
        for empty in (b'', b'\xef\xbb\xbf'):
            self.assertEqual(self.call(empty).stdout, b'')
        for bad in [b'x"y', b'"x"y', b'"x\n', b'a,"""']:
            result = self.call(b'"one\ntwo"\r\n' + bad, code=1)
            self.assertEqual(result.stdout, b'')
            self.assertIn(b'2:', result.stderr)

    def test_read_row_clears_partial_results_and_rejects_bad_offsets(self):
        self.build('''
            import std.csv;
            func main() {
                let text = read_stdin();
                var row = ["old"];
                for i in [-1, 1, 999, 0] {
                    let r = std.csv.read_row(text, i, row);
                    print(r.ok);
                    print(len(row));
                }
            }
        ''')
        self.assertEqual(self.call('ёж,"broken'.encode()).stdout, b'false\n0\n' * 4)

    def test_reusing_fields_does_not_require_an_allocation_per_plain_record(self):
        program = self.compile('''
            import std.csv;
            func main() -> Int {
                let text = read_stdin();
                var fields: Array<String> = [];
                var cursor = 0;
                var sum = 0;
                while cursor < len(text) {
                    let r = std.csv.read_row(text, cursor, fields);
                    if !r.ok || r.next <= cursor || len(fields) != 2 { return 1; }
                    sum = sum + parse_int(fields[1]);
                    cursor = r.next;
                }
                print(sum);
                return 0;
            }
        ''')
        path = self.root / 'budget.c'
        path.write_text('''
            #include <stdlib.h>
            static int budget = 64;
            static void *limited(size_t n) { return --budget < 0 ? NULL : malloc(n); }
            static void *grow(void *p, size_t n) { return --budget < 0 ? NULL : realloc(p, n); }
            #define malloc limited
            #define realloc grow
        ''' + program.emit_c(), encoding='ascii')
        compile_c_file(path, self.exe)
        self.assertEqual(self.call(b'"a,b",42\r\n' * 10000).stdout, b'420000\n')

    def test_totals_accepts_path_or_pipe_and_rejects_bad_records_before_output(self):
        build_executable(compile_source_file(ROOT / 'examples/csv_totals.sak'), self.exe)
        path = self.root / 'данные 1.csv'
        data = ('\ufeffgroup,amount\r\n"a,b",+09\nёж,12\r\n"a,b",-4\n'
                '"line\nbreak",2\n"a""b",-1\nёж, 1 ').encode()
        path.write_bytes(data)
        want = 'group,amount\n"a,b",5\nёж,13\n"line\nbreak",2\n"a""b",-1\n'.encode()
        for args in [(), ('-',), (path,)]:
            self.assertEqual(self.call(data if args != (path,) else b'', *args).stdout, want)
        for data, message in [(b'', b'header'), (b'bad,header', b'header'),
                              (b'group,amount\na,7\nq', b'record 3'),
                              (b'group,amount\nq,no', b'record 2'),
                              (b'group,amount\na,2\n"bad', b'record 3'),
                              (b'group,amount\na,9223372036854775808', b'overflow'),
                              (b'\xff', b'UTF-8')]:
            result = self.call(data, code=1)
            self.assertEqual(result.stdout, b'')
            self.assertIn(message, result.stderr)
        self.assertIn(b'open', self.call(b'', 'missing.csv', code=1).stderr)
        self.assertIn(b'usage', self.call(b'', 'a', 'b', code=2).stderr)
        self.assertIn(b'overflow', self.call(b'group,amount\na,9223372036854775807\na,1', code=70).stderr)
