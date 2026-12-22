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
