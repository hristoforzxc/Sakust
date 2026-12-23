"""Logical CSV records from a pipe and a file, including exact embedded line endings."""

import csv
import io
import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
TOTALS = ROOT / 'examples/csv_totals.sak'
DATABASE = ROOT / 'examples/csv_totals_db.sak'
CONVERT = ROOT / 'examples/csv_to_jsonl.sak'
READER = '''
import std.csv;
import std.csv_stream;
import std.fs;

func copy(input: std.csv_stream.Reader, limit: Int) -> Int {
    var fields = ["stale"];
    var count = 0;
    while true {
        let r = std.csv_stream.next(input, fields, limit);
        if !r.ok {
            assert(!r.done && len(fields) == 0 && r.record == count + 1, "partial record");
            let again = std.csv_stream.next(input, fields, limit);
            assert(!again.ok && again.error == r.error && again.record == r.record, "resumed after failure");
            eprint(str(r.record) + ": " + r.error);
            return 1;
        }
        if r.done {
            assert(len(fields) == 0 && r.record == count, "bad EOF count");
            assert(std.csv_stream.next(input, fields, limit).done, "lost EOF");
            break;
        }
        count = count + 1;
        assert(r.record == count && r.error == "", "bad record count");
        write_stdout(std.csv.row(fields) + "\\r\\n");
    }
    return 0;
}

func main() -> Int {
    let limit = parse_int(arg_at(0));
    if arg_count() == 1 { return copy(std.csv_stream.stdin(), limit); }
    let opened = std.fs.open(arg_at(1));
    assert(opened.ok, opened.error);
    defer std.fs.close(opened.value);
    return copy(std.csv_stream.from_file(opened.value), limit);
}
'''


class StreamingCSVTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust csv ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / 'данные 1.csv'
        self.exe = self.root / 'test.exe'

    def build(self, source=READER, *, meter=False):
        if isinstance(source, str):
            path = self.root / 'main.sak'
            path.write_text(source, encoding='utf-8')
        else:
            path = source
        self.assertTrue(path.is_file(), f'missing program: {path.name}')
        try:
            program = compile_source_file(path)
        except CompileError as exc:
            self.fail(exc.format())
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        if meter:
            flags += (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
        c = self.root / 'test.c'
        c.write_text(flags + program.emit_c(), encoding='ascii')
        program.link(c, self.exe, 'native', ())

    def run_app(self, data, *args, code=0):
        result = subprocess.run([self.exe, *args], cwd=self.root, input=data, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, code, result.stderr[:300])
        return result

    def test_multiline_and_escaped_fields_round_trip_with_python(self):
        self.build()
        rng = random.Random(46)
        rows = [['first\r\nline', 'a"b'], ['\ufeffvisible'], [''], ['', ''], ['\r', '\n', '\r\n']]
        for _ in range(1000):
            rows.append([''.join(rng.choices('ab, "\t\r\nЁ🍵', k=rng.randrange(18))) for _ in range(rng.randrange(1, 6))])
        for quoting in [csv.QUOTE_MINIMAL, csv.QUOTE_ALL]:
            output = io.StringIO(newline='')
            csv.writer(output, quoting=quoting).writerows(rows)
            data = ('\ufeff' + output.getvalue()[:-2]).encode()
            self.file.write_bytes(data)
            for paths in [(), (self.file,)]:
                r = self.run_app(b'' if paths else data, '4096', *paths)
                self.assertEqual(r.stderr, b'')
                got = csv.reader(io.StringIO(r.stdout.decode(), newline=''), strict=True)
                self.assertEqual(list(got), rows)

    def test_eof_blank_records_and_limits_in_bytes(self):
        self.build()
        for data, limit, out in [(b'', 0, b''), (b'\xef\xbb\xbf', 3, b''), (b'\r\n\n\r', 0, b'""\r\n' * 3),
                                 (b'\xef\xbb\xbf\n', 3, b'""\r\n'), (b',\r\n,\r,\n,', 1, b',\r\n' * 4),
                                 ('"🍵\r\n"'.encode(), 8, '"🍵\r\n"\r\n'.encode()),
                                 (b'""""', 4, b'""""\r\n'), (b'x', 16777216, b'x\r\n')]:
            with self.subTest(data=data):
                r = self.run_app(data, str(limit))
                self.assertEqual((r.stdout, r.stderr), (out, b''))
        for limit in [-1, 16777217]:
            self.assertIn(b'limit', self.run_app(b'a', str(limit), code=1).stderr)
        for bad, limit, error in [(b'"ab\r\ncd"', 7, b'limit'), ('🍵'.encode(), 3, b'limit'),
                                  (b'"""', 4, b'unterminated'), (b'a"', 4, b'unexpected quote'),
                                  (b'""x', 4, b'after CSV quote'), (b'\x00', 4, b'NUL'), (b'\xff', 4, b'UTF-8')]:
            with self.subTest(bad=bad):
                r = self.run_app(b'a\r\n' + bad, str(limit), code=1)
                self.assertEqual(r.stdout, b'a\r\n')
                self.assertTrue(r.stderr.startswith(b'2: '), r.stderr)
                self.assertIn(error, r.stderr)

    def test_readers_share_position_only_with_their_own_aliases(self):
        self.build(r'''
            import std.fs;
            import std.csv_stream;
            func main() {
                let f = std.fs.open("file").value;
                let a = std.csv_stream.from_file(f);
                let alias = a;
                let b = std.csv_stream.stdin();
                var row: Array<String> = [];
                assert(std.csv_stream.next(a, row, 40).record == 1, "first");
                let saved = row[0];
                assert(std.csv_stream.next(b, row, 40).record == 1, "stdin");
                print(row[0]);
                assert(std.csv_stream.next(alias, row, 40).record == 2, "alias");
                print(row[0]);
                assert(std.fs.close(f).ok, "borrowed");
                let stale = std.csv_stream.next(a, row, 40);
                assert(!stale.ok && len(row) == 0 && stale.error != "", "closed");
                print(saved);
                print(try_read_line().value);
            }
        ''')
        (self.root / 'file').write_bytes(b'"a\r\nb"\rnext\n')
        r = self.run_app(b'pipe\r\ntail\n')
        self.assertEqual((r.stdout, r.stderr), (b'pipe\nnext\na\r\nb\ntail\n', b''))

    def test_csv_does_not_wait_for_an_lf_after_a_complete_record(self):
        self.build('''
            import std.csv_stream;
            func main() {
                var fields: Array<String> = [];
                let r = std.csv_stream.next(std.csv_stream.stdin(), fields, 7);
                assert(r.ok && !r.done && len(fields) == 2, "bad record");
                print(fields[0]);
            }
        ''')
        with subprocess.Popen([self.exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, cwd=self.root) as proc:
            try:
                proc.stdin.write(b'"a\rb",1\r')
                proc.stdin.flush()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual((proc.stdout.read(), proc.stderr.read()), (b'a\rb\n', b''))
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_read_record_preserves_a_leading_bom_and_rejects_an_extra_record(self):
        self.build(r'''
            import std.csv;
            func main() {
                var row: Array<String> = [];
                let body = read_stdin();
                let r = std.csv.read_record(body, row);
                print(r.ok);
                print(r.next);
                print(len(row));
                if r.ok { write_stdout(row[0]); }
            }
        ''')
        self.assertEqual(self.run_app(b'').stdout, b'true\n0\n1\n')
        self.assertEqual(self.run_app(b'\xef\xbb\xbfx,').stdout, b'true\n5\n2\n\xef\xbb\xbfx')
        self.assertEqual(self.run_app(b'"a\rb",x').stdout, b'true\n7\n2\na\rb')
        for tail in (b'\r', b'\nnext', b'\r\n'):
            self.assertEqual(self.run_app(b'a,b' + tail).stdout, b'false\n3\n0\n')

    def test_convert_matches_python_dict_reader_without_type_inference(self):
        self.build(CONVERT)
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['id', 'цена, ₽', 'tag"name', 'comment\r\nextra', 'a/b'])
        for i in range(2048):
            writer.writerow([f'{i:05}', '1.00', ['null', 'true', ''][i % 3], '"🍵"\r\nline\n2\t\\', '\ufeffvalue'])
        text = stream.getvalue()[:-2]
        rows = csv.DictReader(io.StringIO(text, newline=''), strict=True)
        want = ''.join(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n' for row in rows).encode()
        self.assertEqual(want.count(b'\n'), 2048)
        self.file.write_bytes(('\ufeff' + text).encode())
        dest = self.root / 'отчёт.jsonl'
        for source, data in [(self.file, b''), ('-', self.file.read_bytes())]:
            r = self.run_app(data, source, dest)
            self.assertEqual((r.stdout, r.stderr), (b'', b''))
            self.assertTrue(dest.read_bytes() == want)
        self.run_app(b'id,name\r\n', '-', dest)
        self.assertEqual(dest.read_bytes(), b'')

    def test_convert_preserves_previous_version_on_invalid_header_or_late_error(self):
        self.build(CONVERT)
        dest = self.root / 'report.jsonl'
        dest.write_bytes(b'old\r\n')
        prefix = b'id,note\n' + b'001,"a\r\nb"\r\n' * 2000
        self.run_app(b'a\n\n', '-', dest)
        self.assertEqual(dest.read_bytes(), b'{"a":""}\n')
        dest.write_bytes(b'old\r\n')
        for data, message in [(b'', b'header'), (b'a,"a"\n', b'duplicate'), (b'a,\n', b'empty'),
                              (prefix + b'2,x,y', b'record 2002:'),
                              (prefix + b'3', b'record 2002:'), (prefix + b'"open', b'unterminated'),
                              (prefix + b'\xff,x', b'UTF-8'), (prefix + b'x,' + b'1' * 65535, b'limit')]:
            self.file.write_bytes(data)
            before = {p: p.read_bytes() for p in self.root.iterdir() if p.suffix != '.exe'}
            r = self.run_app(b'', self.file, dest, code=1)
            self.assertEqual(r.stdout, b'')
            self.assertIn(message, r.stderr)
            self.assertEqual({p: p.read_bytes() for p in self.root.iterdir() if p.suffix != '.exe'}, before)
        self.assertIn(b'usage:', self.run_app(b'', self.file, self.file, code=2).stderr)
        self.assertIn(b'usage:', self.run_app(b'', code=2).stderr)
        self.assertIn(b'open', self.run_app(b'', 'absent.csv', dest, code=1).stderr)
        self.assertEqual(dest.read_bytes(), b'old\r\n')

    def test_convert_checks_encoded_json_size_before_publishing(self):
        self.build(CONVERT)
        dest = self.root / 'events.jsonl'
        data = b'x\n' + b'\\' * 32764
        self.run_app(data, '-', dest)
        want = b'{"x":"' + b'\\\\' * 32764 + b'"}\n'
        self.assertEqual(len(want), 65537)
        self.assertEqual(dest.read_bytes(), want)
        r = self.run_app(data + b'a', '-', dest, code=1)
        self.assertIn(b'record 2: JSON line exceeds byte limit', r.stderr)
        self.assertEqual(dest.read_bytes(), want)

    def test_convert_streams_more_than_the_heap_budget(self):
        self.build(CONVERT, meter=True)
        dest = self.root / 'events.jsonl'
        row = b'007,' + b'x' * 32768 + b'\r\n'
        data = b'id,note\n' + row * 128
        result = self.run_app(data, '-', dest)
        self.assertEqual(result.stdout, b'')
        self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertTrue(dest.read_bytes() == (b'{"id":"007","note":"' + b'x' * 32768 + b'"}\n') * 128)

    def test_both_totals_match_python_on_first_seen_order_signed_sums_and_multiline_keys(self):
        rng = random.Random(34)
        keys = ['', '7', '007', 'A', 'a', 'a\rb', 'a\r\nb', 'a\nb', '"чай",🍵', '\ufeffx', "it's ?"]
        keys.extend(f'g{i}' for i in range(530))
        rng.shuffle(keys)
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['group', 'amount'])
        for name in keys + rng.choices(keys, k=4096):
            writer.writerow([name, f' {rng.randrange(-9999, 10000):+06d} '])
        data = ('\ufeff' + stream.getvalue()[:-2]).encode()
        sums = {}
        for row in csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True):
            key = row['group']
            sums[key] = sums.get(key, 0) + int(row['amount'])
        want = [['group', 'amount']] + [[name, str(n)] for name, n in sums.items()]
        self.build(TOTALS)
        first = self.run_app(data)
        self.assertEqual(list(csv.reader(io.StringIO(first.stdout.decode(), newline=''), strict=True)), want)
        self.build(DATABASE)
        self.file.write_bytes(data)
        dest = self.root / 'итог.csv'
        for src, stdin in [(self.file, b''), ('-', data)]:
            result = self.run_app(stdin, src, dest)
            self.assertEqual((result.stdout, result.stderr), (b'', b''))
            self.assertEqual(dest.read_bytes(), first.stdout)

    def test_database_totals_preserve_output_on_overflow_input_failure_and_commit_failure(self):
        self.build(DATABASE)
        header = b'group,amount\r\n'
        ends = header + b'x,9223372036854775807\ny,-9223372036854775808\n'
        self.file.write_bytes(ends)
        self.run_app(b'', self.file, self.file)
        original = ends.replace(b'\r\n', b'\n')
        self.assertEqual(self.file.read_bytes(), original)
        for data, message in [(ends + b'x,1\nx,-1', b'record 4: integer overflow'),
                              (ends + b'y,-1\ny,1', b'record 4: integer overflow'),
                              (ends + b'x,bad', b'record 4:'), (ends + b'"open', b'record 4:'),
                              (ends + b'x,1,2', b'record 4:'), (b'', b'header'), (b'x,y\n', b'header')]:
            before = set(self.root.iterdir())
            r = self.run_app(data, '-', self.file, code=1)
            self.assertEqual(r.stdout, b'')
            self.assertIn(message, r.stderr)
            self.assertEqual(self.file.read_bytes(), original)
            self.assertEqual(set(self.root.iterdir()), before)
        blocked = self.root / 'folder.csv'
        blocked.mkdir()
        before = set(self.root.iterdir())
        self.run_app(ends, '-', blocked, code=1)
        self.assertTrue(blocked.is_dir())
        self.assertEqual(set(self.root.iterdir()), before)
        self.run_app(header, '-', self.file)
        self.assertEqual(self.file.read_bytes(), b'group,amount\n')
        self.assertIn(b'usage:', self.run_app(b'', code=2).stderr)
        self.assertIn(b'open', self.run_app(b'', 'missing.csv', self.file, code=1).stderr)

    def test_database_totals_can_page_more_unique_key_bytes_than_the_sakust_heap(self):
        self.build(DATABASE, meter=True)
        keys = [f'{n:05d}'.encode() + b'x' * 256 for n in range(8193)]
        self.assertGreater(sum(map(len, keys)), 2 ** 21)
        header = b'group,amount\n'
        data = header + b''.join(k + b',1\n' for k in keys) + keys[0] + b',-2\n' + keys[-1] + b',4'
        want = header + keys[0] + b',-1\n' + b''.join(k + b',1\n' for k in keys[1:-1]) + keys[-1] + b',5\n'
        r = self.run_app(data, '-', self.file)
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertTrue(self.file.read_bytes() == want)

    def test_database_totals_never_replace_input_with_an_unreadably_long_sum(self):
        self.build(DATABASE)
        key = b'x' * 65534
        original = b'group,amount\nshort,1\n' + key + b',9\n'
        self.file.write_bytes(original)
        self.run_app(b'', self.file, self.file)
        self.assertTrue(self.file.read_bytes() == original)
        data = original + key + b',1\n'
        self.file.write_bytes(data)
        r = self.run_app(b'', self.file, self.file, code=1)
        self.assertIn(b'record 3: CSV total exceeds byte limit', r.stderr)
        self.assertTrue(self.file.read_bytes() == data)

    def test_totals_does_not_retain_file_or_padding_of_first_key_occurrences(self):
        self.build(TOTALS, meter=True)
        # Distinct short keys keep every large record alive if stored as views.
        data = b'group,amount\r\n' + b''.join(f'g{i},'.encode() + b' ' * 65536 + b'1\r\n' for i in range(64))
        data += b'g0,2\n' * 20000
        want = b'group,amount\n' + b''.join(f'g{i},{40001 if i == 0 else 1}\n'.encode() for i in range(64))
        self.file.write_bytes(data)
        for stdin, args in [(data, ()), (b'', (self.file,))]:
            with self.subTest(args=args):
                r = self.run_app(stdin, *args)
                self.assertEqual(r.stdout, want)
                self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_totals_preserves_noninitial_bom_and_reports_logical_numbers(self):
        self.build(TOTALS)
        data = '\ufeff"group",amount\r\n"a\rb\n",7\r\n\ufefftea,2\rtea,3\n"a\rb\n",-2\r'.encode()
        r = self.run_app(data)
        self.assertEqual(r.stdout, 'group,amount\n"a\rb\n",5\n"\ufefftea",2\ntea,3\n'.encode())
        for bad in (b'"open\r\n', b'\xff,3', b'x,\0', b'x,not-an-int'):
            r = self.run_app(data + bad, code=1)
            self.assertEqual(r.stdout, b'')
            self.assertIn(b'record 6:', r.stderr)
