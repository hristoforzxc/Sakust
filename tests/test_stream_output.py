"""Check record buffering against unbuffered output, including short writes."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.library import build_library


PROGRAM = '''
    func main() -> Int {
        let tag = try_read_line();
        assert(tag.ok, "tag");
        print(tag.value);
        if tag.value == "mixed" { eprint("pair"); }
        if tag.value == "abort" { assert(false, "stop here"); }
        if tag.value == "flush" { flush_stdout(); eprint("ready"); }
        while true {
            let line = try_read_line_limit(65536);
            if !line.ok { return 1; }
            if line.done { break; }
            print(line.value);
            print(f"before:{line.value}:after");
            print(123);
            print(line.value);
            print(false);
            print(line.value);
            print(1.25);
            print(line.value);
            write_stdout("|");
            print(line.value);
            write_stdout_bytes(bytes_from([0, 13, 255]));
        }
        print("last");
        return 3;
    }
'''


class StreamOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='Sakust record output ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        src = cls.root / 'output.sak'
        src.write_text(PROGRAM, 'utf-8')
        cls.app = compile_source_file(src)
        cls.exe = build_executable(cls.app, cls.root / 'stream.exe')
        cls.dest = cls.root / 'output.bin'

    def variant(self, name, code):
        source = self.root / (name + '.c')
        exe = source.with_suffix('.exe')
        source.write_text(code, 'ascii')
        self.app.link(source, exe, 'native', ())
        return exe

    def run_file(self, exe, data):
        with self.dest.open('wb') as out:
            result = subprocess.run([exe], input=data, stdout=out, stderr=subprocess.PIPE, timeout=20)
        return result.returncode, self.dest.read_bytes(), result.stderr

    def test_mixed_output_preserves_order_and_final_partial_block(self):
        lines = ['🥝'.encode(), b'', *(b'x' * n for n in (1, 16, 17, 30, 31, 32, 511, 512, 513,
                                                       16370, 16371, 16383, 16384, 16385, 65536))]
        wire = b'test\n' + b'\n'.join(lines) + b'\n'
        want = b'test\n' + b''.join(
            x + b'\nbefore:' + x + b':after\n123\n' + x + b'\nfalse\n' + x + b'\n1.25\n' + x +
            b'\n|' + x + b'\n\x00\r\xff' for x in lines) + b'last\n'
        c = self.app.emit_c()
        self.assertIn('sk_output_regular = sk_fs_regular(stdout)', c)
        for exe in (self.exe, self.variant('tiny', '#define SK_OUTPUT_BYTES 31\n' + c),
                    self.variant('stdio', '#define SK_NO_OUTPUT_BUFFER 1\n' + c)):
            with self.subTest(exe=exe):
                self.assertEqual(self.run_file(exe, wire), (3, want, b''))
                r = subprocess.run([exe], input=wire, capture_output=True, timeout=20)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (3, want, b''))

    def test_binary_batches_cross_blocks_and_do_not_hold_managed_views(self):
        src = self.root / 'bytes.sak'
        src.write_text('''
            import std.fs;
            func main() {
                let file = std.fs.open(arg_at(0));
                assert(file.ok, file.error);
                defer std.fs.close(file.value);
                write_stdout_bytes(bytes_from([0, 255]));
                print("Q");
                while true {
                    let chunk = std.fs.read(file.value, 17);
                    assert(chunk.ok, chunk.error);
                    if chunk.done { break; }
                    write_stdout_bytes(chunk.value);
                    write_stdout_bytes(encode_utf8(""));
                }
                write_stdout("!");
                write_stdout_bytes(bytes_from([13, 10, 127]));
                eprint("end");
            }
        ''', 'ascii')
        code = compile_source_file(src).emit_c()
        self.assertIn('#define SK_BYTE_OUTPUT 1', code)
        path = self.root / 'input.bin'
        raw = bytes(range(256)) * 271 + b'\x01'
        path.write_bytes(raw)
        want = b'\x00\xffQ\n' + raw + b'!\r\n\x7f'
        for name, flags in [('default', ''), ('tiny', '#define SK_OUTPUT_BYTES 31\n'),
                            ('whole', '#define SK_OUTPUT_BYTES 17\n'), ('one', '#define SK_OUTPUT_BYTES 1\n'),
                            ('normal', '#define SK_NO_OUTPUT_BUFFER 1\n')]:
            exe = self.variant('binary_' + name, '#define SK_GC_STRESS 1\n' + flags + code)
            with self.subTest(name=name), self.dest.open('wb') as out:
                r = subprocess.run([exe, path], stdout=out, stderr=subprocess.STDOUT, timeout=20)
                self.assertEqual(r.returncode, 0)
                self.assertEqual(self.dest.read_bytes(), want + b'end\n')
            r = subprocess.run([exe, path], capture_output=True, timeout=20)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, want, b'end\n'))
        self.assertEqual(path.read_bytes(), raw)

    def test_binary_short_write_and_failed_flush_do_not_resubmit(self):
        src = self.root / 'chunk.sak'
        src.write_text('''
            func main() {
                let data = try_read_chunk(64);
                assert(data.ok, data.error);
                write_stdout_bytes(data.value);
                write_stdout_bytes(data.value);
                if len(data.value) == 2 { flush_stdout(); }
            }
        ''', 'ascii')
        code = '#define SK_OUTPUT_BYTES 7\n' + compile_source_file(src).emit_c()
        self.assertIn('#define SK_BYTE_OUTPUT 1', code)
        call = 'fwrite(sk_output_block, 1, n, stdout)'
        self.assertEqual(code.count(call), 1)
        short = self.variant('binary_short', code.replace(call, 'fwrite(sk_output_block, 1, n - 1, stdout)'))
        for data, expected, action in [(b'a', b'a', b'flush'), (b'abcd', b'abcdab', b'write')]:
            status, out, err = self.run_file(short, data)
            self.assertEqual((status, out), (70, expected))
            self.assertEqual(err.count(b'could not ' + action + b' standard output'), 1)
        call = 'fflush(stdout) || ferror(stdout)'
        self.assertIn(call, code)
        broken = self.variant('binary_flush', code.replace(call, '(fputs("attempt\\n", stderr), 1)'))
        for data in (b'a', b'ab'):
            status, out, err = self.run_file(broken, data)
            self.assertEqual((status, out), (70, data * 2))
            self.assertEqual(err.count(b'attempt'), 1)
            self.assertEqual(err.count(b'could not flush standard output'), 1)

    def test_byte_buffer_is_limited_to_owned_serial_streams(self):
        src = self.root / 'conditions.sak'
        body = 'let b = try_read_chunk(4); write_stdout_bytes(b.value);'
        for code in ['func main() { write_stdout_bytes(encode_utf8("simple")); }',
                     'extern func f(); func main() { ' + body + ' }',
                     'func plus(x: Int) -> Int { return x + 1; } func main() { ' + body +
                     ' let a = parallel_map([1, 2], 2, plus); print(len(a)); }']:
            src.write_text(code, 'ascii')
            self.assertNotIn('#define SK_BYTE_OUTPUT 1', compile_source_file(src).emit_c())

    def test_explicit_flush_precedes_next_blocking_input(self):
        with ThreadPoolExecutor(max_workers=1) as pool, self.dest.open('wb') as out, subprocess.Popen(
                [self.exe], stdin=subprocess.PIPE, stdout=out, stderr=subprocess.PIPE) as child:
            try:
                child.stdin.write(b'flush\n')
                child.stdin.flush()
                self.assertEqual(pool.submit(child.stderr.readline).result(timeout=10), b'ready\n')
                self.assertEqual(self.dest.read_bytes(), b'flush\n')
                child.stdin.close()
                self.assertEqual(child.wait(timeout=10), 3)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(self.dest.read_bytes(), b'flush\nlast\n')

    def test_runtime_error_keeps_completed_prefix(self):
        status, data, error = self.run_file(self.exe, b'abort\n')
        self.assertEqual((status, data), (70, b'abort\n'))
        self.assertIn(b'stop here', error)

    def test_short_write_is_not_retried_on_exit(self):
        code = self.app.emit_c()
        call = 'fwrite(sk_output_block, 1, n, stdout)'
        self.assertEqual(code.count(call), 1)
        exe = self.variant('short', code.replace(call, 'fwrite(sk_output_block, 1, n - 1, stdout)'))
        status, data, error = self.run_file(exe, b'test\n')
        self.assertEqual((status, data), (70, b'test\nlast'))
        self.assertEqual(error.count(b'could not flush standard output'), 1)
        status, data, error = self.run_file(exe, b'test\nx\n')
        self.assertEqual((status, data), (70, b'test\nx\nbefore:x:after'))
        self.assertEqual(error.count(b'could not write standard output'), 1)

    def test_shared_output_file_keeps_diagnostics_after_completed_records(self):
        for tag, status in [(b'mixed', 3), (b'abort', 70)]:
            with self.subTest(tag=tag), self.dest.open('wb') as out:
                r = subprocess.run([self.exe], input=tag + b'\n', stdout=out, stderr=subprocess.STDOUT, timeout=20)
            self.assertEqual(r.returncode, status)
            data = self.dest.read_bytes()
            if tag == b'mixed':
                self.assertEqual(data, b'mixed\npair\nlast\n')
            else:
                self.assertTrue(data.startswith(b'abort\n'), data)
                self.assertTrue(data.endswith(b'assertion failed: stop here\n'), data)

    def test_worker_failure_never_enters_callers_output_buffer(self):
        src = self.root / 'parallel.sak'
        src.write_text('''
            func check(x: Int) -> Int { assert(x != 6, "failed job"); return x; }
            func main() {
                print(try_read_line().value);
                let rows = parallel_map([1,2,3,4,5,6,7,8], parse_int(arg_at(0)), check);
                print(len(rows));
            }
        ''', 'ascii')
        exe = build_executable(compile_source_file(src), self.root / 'parallel.exe')
        for n in (1, 2, 4):
            with self.subTest(n=n), self.dest.open('wb') as out:
                r = subprocess.run([exe, str(n)], input=b'prefix\n', stdout=out, stderr=subprocess.STDOUT, timeout=20)
            self.assertEqual(r.returncode, 70)
            data = self.dest.read_bytes()
            self.assertTrue(data.startswith(b'prefix\n'), data)
            self.assertEqual(data.count(b'prefix\n'), 1)
            self.assertIn(b'assertion failed: failed job', data)

    def test_libraries_and_programs_with_adapters_use_host_stdio(self):
        src = self.root / 'foreign.sak'
        src.write_text('extern func other();\n' + PROGRAM, 'ascii')
        self.assertNotIn('static char sk_output_block', compile_source_file(src).emit_c())
        src.write_text('pub func copy_line() { print(try_read_line().value); }', 'ascii')
        c, _ = build_library(src, ('copy_line',), src.with_suffix('.c'), emit_c=True)
        self.assertNotIn('static char sk_output_block', c.read_text('ascii'))
