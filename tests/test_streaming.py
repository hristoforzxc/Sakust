import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


ROOT = Path(__file__).resolve().parents[1]


class StreamingTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def build(self, source):
        try:
            program = compile_source_file(source)
        except CompileError as error:
            self.fail(error.format())
        return build_executable(program, self.root / 'stream.exe')

    def test_empty_lines_unicode_cr_lf_and_final_unterminated_record(self):
        exe = self.build(ROOT / 'examples/tail_lines.sak')
        big = ('a' * 4095 + 'ёж' * 7000).encode()
        for args, data, expected in [
            ([], b'', b''), ([], b'\r\n\n', b'\n\n'),
            (['2'], b'a\nb\rc\r\nd\re', b'd\ne\n'),
            (['0'], b'a\nb\n', b''), (['1'], b'first\n' + big, big + b'\n'),
            ([], b'x\n' * 11 + b'y', b'x\n' * 9 + b'y\n'),
        ]:
            with self.subTest(args=args, size=len(data)):
                run = subprocess.run([exe, *args], input=data, capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, expected, b''))
        for args, data, code, diagnostic in [
            (['-1'], b'', 2, b'usage'), (['bad'], b'', 2, b'usage'),
            (['1', '2'], b'', 2, b'usage'), ([], b'a\nb\x00z', 1, b'NUL'),
            ([], b'a\n\xf0\x80\x80\x80\n', 1, b'UTF-8'),
        ]:
            with self.subTest(args=args, data=data):
                run = subprocess.run([exe, *args], input=data, capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (code, b''))
                self.assertIn(diagnostic, run.stderr)

    def test_recover_after_bad_line_and_mix_with_bulk_read(self):
        source = self.root / 'mixed.sak'
        source.write_text('''
            func main() {
                let bad: LineResult = try_read_line();
                print(bad.ok); print(bad.done);
                print(try_read_line().value);
                print(read_stdin());
                let end = try_read_line();
                print(end.ok && end.done && len(end.value) == 0);
            }
        ''', encoding='utf-8')
        data = b'bad\xffline\r\nsecond\rthird\nlast'
        actual = subprocess.check_output([self.build(source)], input=data, timeout=10)
        self.assertEqual(actual, b'false\nfalse\nsecond\nthird\nlast\ntrue\n')

    def test_a_bare_cr_can_finish_a_record_while_the_writer_remains_open(self):
        source = self.root / 'one.sak'
        source.write_text('func main() { let r = try_read_line_limit(4); assert(r.ok, r.error); print(r.value); }',
                          encoding='utf-8')
        with subprocess.Popen([self.build(source)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(b'tea!\r')
                proc.stdin.flush()
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual((proc.stdout.read(), proc.stderr.read()), (b'tea!\n', b''))
            finally:
                if proc.poll() is None:
                    proc.kill()

    def redirected(self, source, data, *, test=False, block=32768, meter=False):
        from sakust.codegen import CEmitter

        path = self.root / 'redirected.sak'
        path.write_text(source, encoding='utf-8')
        try:
            program = compile_source_file(path, testing=test)
        except CompileError as error:
            self.fail(error.format())
        if test:
            function = program.checked.signatures[((), 'test_stream')].declaration
            code = CEmitter(program.checked).emit(tests=(function,))
        else:
            code = program.emit_c()
        self.assertIn('#define SK_STDIN_WINDOW 1', code)
        flags = f'#define SK_GC_STRESS 1\n#define SK_FS_BLOCK {block}\n'
        if meter:
            flags += '#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
        c, exe = self.root / 'app.c', self.root / 'app.exe'
        c.write_text(flags + code, encoding='ascii')
        program.link(c, exe, 'native', ())
        path = self.root / 'stdin.bin'
        path.write_bytes(data)
        with path.open('rb') as f:
            run = subprocess.run([exe, '0'] if test else [exe], stdin=f, capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0, run.stderr[:300])
        if meter:
            self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\n$')
        else:
            self.assertEqual(run.stderr, b'')
        return run.stdout

    def test_redirected_file_mixes_lines_csv_and_raw_bytes_across_crlf(self):
        text = '''
            import std.csv_stream;
            func main() {
                let csv = std.csv_stream.stdin();
                var fields: Array<String> = [];
                assert(std.csv_stream.next(csv, fields, 100).ok, "csv header");
                print(join(fields, "|"));
                let line = try_read_line();
                assert(line.ok && !line.done, "first");
                print(len(line.value));
                assert(!try_read_line_limit(-1).ok, "limit");
                assert(std.csv_stream.next(csv, fields, 100).ok, "csv body");
                print(join(fields, "|"));
                print(try_read_line_limit(32).value);
                write_stdout_bytes(read_stdin_bytes());
                assert(try_read_line().done && len(read_stdin()) == 0, "EOF");
            }
        '''
        tail = bytes(range(256)) * 33
        for n in (5, 30, 31, 32):
            with self.subTest(n=n):
                data = b'a,b\r\n' + b'x' * n + '\r\n"кофе\r\nчай",2\rnext\r\n'.encode() + tail
                self.assertEqual(self.redirected(text, data, block=32, meter=True),
                                 f'a|b\n{n}\nкофе\r\nчай|2\nnext\n'.encode() + tail)

    def test_redirected_file_checks_only_the_current_record_and_recovers(self):
        text = '''
            func test_stream() {
                let keep = try_read_line();
                print(keep.value);
                print(try_read_line_limit(0).value);
                print(try_read_line_limit(2).error);
                print(try_read_line().error);
                print(try_read_line().error);
                let wide = try_read_line_limit(9223372036854775807);
                assert(wide.ok, wide.error);
                print(len(wide.value));
                print(try_read_line().value);
                assert(try_read_line().done, "EOF");
                print(keep.value);
            }
        '''
        data = ('чай\r\n\n'.encode() + b'x' * 1000000 + b'\r\nb\xffd\no\x00k\r' +
                '🎵'.encode() * 32000 + b'\r\nend')
        self.assertEqual(self.redirected(text, data, test=True, block=257, meter=True),
                         ('чай\n\nline exceeds byte limit\ninput line is not valid UTF-8\n'
                          'input line contains a NUL byte\n128000\nend\nчай\n').encode())

    def test_stdin_views_across_worker_heaps_and_main_collections(self):
        text = '''
            import std.task;
            import std.result;
            func trim_first(line: String) -> String { return slice(line, 1, len(line)); }
            func run() -> Result<String, String> {
                let job = task_start(try_read_line().value, trim_first)?;
                var rows: Array<String> = [];
                for n in 0..32 { push(rows, try_read_line().value); }
                let result = parallel_map(rows, 3, trim_first);
                for i in 0..2000 {
                    let line = try_read_line();
                    assert(line.ok && !line.done && line.value == str(i), "lost record");
                }
                print(try_read_line().value);
                print(join(result, "|"));
                return std.task.join(job);
            }
            func main() {
                match run() {
                    Ok(s) { print(s); }
                    Err(e) { assert(false, e); }
                }
            }
        '''
        rows = [f'строка {i}' for i in range(32)]
        data = ['#первая'] + ['#' + x for x in rows] + list(map(str, range(2000))) + ['последняя']
        self.assertEqual(self.redirected(text, '\r\n'.join(data).encode(), block=127),
                         ('последняя\n' + '|'.join(rows) + '\nпервая\n').encode())
