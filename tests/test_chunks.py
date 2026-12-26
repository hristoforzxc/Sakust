"""Bounded reads interleaved with lines, bulk reads, FFI and live pipe replies."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.library import build_library
from sakust.native import NativeCompilerError
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
MIXED = '''
    func main() {
        let first = try_read_line();
        assert(first.ok && first.value == "start", "start");
        for n in [0, -1, 16777217, 4294967297, 9223372036854775807] {
            let invalid = try_read_chunk(n);
            assert(!invalid.ok && len(invalid.value) == 0 && len(invalid.error) > 0, "bad size");
        }
        let head: BytesResult = try_read_chunk(3);
        assert(head.ok && head.value == bytes_from([255, 0, 13]), "raw");
        let body = try_read_chunk(70000);
        assert(body.ok && len(body.value) == 70000, "middle");
        assert(try_read_line_limit(5).value == "end", "end");
        let a = try_read_chunk(1);
        assert(a.ok && !try_decode_utf8(a.value).ok, "first byte");
        let tail = read_stdin_bytes();
        let eof = try_read_chunk(7);
        assert(eof.ok && len(eof.value) == 0 && len(eof.error) == 0, "eof");
        write_stdout_bytes(head.value);
        write_stdout_bytes(body.value);
        write_stdout_bytes(a.value + tail);
    }
'''
RAW = bytes([255, 0, 13]) + bytes(range(250)) * 280
TAIL = 'я🙂'.encode() + bytes([0, 255])
DATA = b'start\r\n' + RAW + b'end\r' + TAIL


class ChunkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust chunk ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'input.sak'
        self.exe = self.root / 'read.exe'

    def compile(self, text):
        self.path.write_text(text, encoding='utf-8')
        return compile_source_file(self.path)

    def checked(self, command, data, expected, *, meter=False):
        path = self.root / 'redirected.bin'
        path.write_bytes(data)
        for pipe in (False, True):
            with self.subTest(pipe=pipe), path.open('rb') as stream:
                proc = subprocess.run(command, input=data if pipe else None, stdin=None if pipe else stream,
                                      cwd=self.root, capture_output=True, timeout=20)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, expected)
                if meter:
                    self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')
                else:
                    self.assertFalse(proc.stderr)

    def test_line_window_shared_cursor_limits_partial_scalar_and_eof(self):
        self.checked([build_executable(self.compile(MIXED), self.exe)], DATA, RAW + TAIL)

    @unittest.skipUnless(NODE and ZIG, 'requires Zig and Node WASI')
    def test_wasi_checks_64_bit_size_before_narrowing(self):
        wasm = build_executable(self.compile(MIXED), self.root / 'test.wasm', 'wasm32-wasi')
        self.checked([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], DATA, RAW + TAIL)

    def test_reads_only_the_requested_frame_while_writer_is_still_open(self):
        build_executable(self.compile('''
            func main() {
                while true {
                    let frame = try_read_chunk(4);
                    assert(frame.ok, "read");
                    if len(frame.value) == 0 { break; }
                    write_stdout_bytes(frame.value);
                    flush_stdout();
                }
            }
        '''), self.exe)
        with ThreadPoolExecutor(max_workers=1) as pool, subprocess.Popen(
                [self.exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                for packet in [b'abcd', b'\x00\xff\x01\x02', b'\r\nxy']:
                    child.stdin.write(packet[:1])
                    child.stdin.flush()
                    child.stdin.write(packet[1:])
                    child.stdin.flush()
                    self.assertEqual(pool.submit(child.stdout.read, 4).result(10), packet)
                out, err = child.communicate(b'two', timeout=10)
                self.assertEqual((child.returncode, out, err), (0, b'two', b''))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)

    def test_short_final_block_retained_views_and_allocation_failure(self):
        app = self.compile('''
            func main() {
                let too_big = try_read_chunk(16777216);
                assert(!too_big.ok && too_big.error == "out of memory", "allocation");
                let first = try_read_chunk(65536).value;
                let keep = slice(first, 3, 10);
                var total = 0;
                while true {
                    let frame = try_read_chunk(65536);
                    assert(frame.ok, "read");
                    if len(frame.value) == 0 { break; }
                    total = total + len(frame.value);
                    if len(frame.value) < 65536 { write_stdout_bytes(frame.value); }
                }
                write_stdout_bytes(keep);
                print(total);
            }
        ''')
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        src = self.root / 'measured.c'
        src.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 270000\n' + meter + '\n' + app.emit_c(), 'ascii')
        app.link(src, self.exe, 'native', ())
        data = bytes(range(256)) * 32768 + b'xyz'
        self.checked([self.exe], data, b'xyz' + data[3:10] + str(len(data) - 65536).encode() + b'\n', meter=True)

    def test_reuse_exhausted_blocks_with_retained_slices_and_no_spare_leak(self):
        app = self.compile('''
            struct Saved { views: Array<Bytes>; }
            func both(a: Bytes, b: Bytes) { write_stdout_bytes(a); write_stdout_bytes(b); }
            func main() {
                var saved: Array<Saved> = [];
                both(slice(try_read_chunk(65536).value, 11, 13), slice(try_read_chunk(65536).value, 0, 2));
                var index = 0;
                while true {
                    let block = try_read_chunk(65536);
                    assert(block.ok, block.error);
                    if len(block.value) == 0 { break; }
                    assert(len(block.value) == 65536, "size");
                    if index == 0 || index == 32 {
                        push(saved, Saved { views: [slice(block.value, 10, 14)] });
                    }
                    write_stdout_bytes(slice(block.value, 0, 1));
                    index = index + 1;
                }
                for item in saved { write_stdout_bytes(item.views[0]); }
            }
        ''')
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        c = self.root / 'repeat.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 202000\n' + meter + '\n' + totals +
                     '\n' + app.emit_c(), 'ascii')
        app.link(c, self.exe, 'native', ())
        data = b''.join(bytes([i]) * 65536 for i in range(98))
        expected = b'\0\0\1\1' + bytes(range(2, 98)) + bytes([2]) * 4 + bytes([34]) * 4
        source = self.root / 'blocks.bin'
        source.write_bytes(data)
        for pipe in (True, False):
            with self.subTest(pipe=pipe), source.open('rb') as file:
                proc = subprocess.run([self.exe], input=data if pipe else None, stdin=None if pipe else file,
                                      capture_output=True, timeout=20)
                self.assertEqual((proc.returncode, proc.stdout), (0, expected), proc.stderr)
                self.assertRegex(proc.stderr, rb'^calls=\d+ requested=\d+ heap peak=\d+ live=0\s*$')
                # Retain at most two slices plus the current block. The first
                # two arguments expire together and only one spare is cached.
                totals = proc.stderr.split()
                self.assertLess(int(totals[3].split(b'=')[1]), 202000)
                self.assertLess(int(totals[1].split(b'=')[1]), 4 * 65536 + 4096)

    def test_eof_reuses_unconsumed_tail_without_large_reservation(self):
        app = self.compile('''
            import std.fs;
            func main() {
                let file = std.fs.open("tiny").value;
                assert(std.fs.line(file, 10).value == "first", "line");
                let last = std.fs.read(file, 16777216);
                assert(last.ok && !last.done && last.value == encode_utf8("end"), "tail");
                assert(std.fs.read(file, 16777216).done, "file EOF");
                assert(std.fs.close(file).ok, "close");
                let short = try_read_chunk(128);
                assert(short.ok && short.value == encode_utf8("first\\r\\nend"), "input");
                for i in 0..10 {
                    let eof = try_read_chunk(16777216);
                    assert(eof.ok && len(eof.value) == 0, "stdin EOF");
                }
                write_stdout_bytes(last.value);
            }
        ''')
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        src = self.root / 'eof.c'
        src.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 100000\n' + meter + '\n' + app.emit_c(), 'ascii')
        app.link(src, self.exe, 'native', ())
        data = b'first\r\nend'
        (self.root / 'tiny').write_bytes(data)
        self.checked([self.exe], data, b'end', meter=True)

    def test_parallel_allocations_and_saved_temporaries_do_not_alias_stdin(self):
        app = self.compile('''
            func consume(part: Bytes) -> Bytes {
                for i in 0..12 { let copy = copy_bytes(part); }
                return slice(part, 3, 7);
            }
            func run() -> Bytes {
                let first = try_read_chunk(65536).value;
                defer write_stdout_bytes(slice(first, 0, 2));
                let views = parallel_map([first, first, first, first], 4, consume);
                for i in 0..12 {
                    let next = try_read_chunk(65536);
                    assert(next.ok && len(next.value) == 65536, "chunk");
                }
                return views[2] + slice(try_read_chunk(65536).value, 1, 3);
            }
            func main() { write_stdout_bytes(run()); }
        ''')
        src = self.root / 'parallel.c'
        src.write_text('#define SK_GC_STRESS 1\n' + app.emit_c(), 'ascii')
        app.link(src, self.exe, 'native', ())
        data = b''.join(bytes([65 + i]) * 65536 for i in range(14))
        self.checked([self.exe], data, b'AAAAAANN')

    def test_shared_c_cursor_with_pending_cr(self):
        adapter = self.root / 'cursor.c'
        adapter.write_text('#include <stdio.h>\n#include <stdint.h>\nint64_t sakust_ffi_next(void) {return fgetc(stdin);}', 'ascii')
        app = self.compile('''
            extern func next() -> Int;
            func main() {
                assert(try_read_line().value == "go", "line");
                assert(!try_read_chunk(0).ok, "size");
                write_stdout_bytes(try_read_chunk(4).value);
                print(next());
                write_stdout_bytes(try_read_chunk(6).value);
            }
        ''')
        self.checked([build_executable(app, self.exe, link_c=(adapter,))], b'go\r\nabcdEfg', b'abcd69\nfg')

    def test_host_restrictions_and_size_type(self):
        for body, message in [('try_read_chunk(true);', 'expected Int'), ('try_read_chunk();', 'expects 1')]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                self.compile('func main() {' + body + '}')
        with self.assertRaisesRegex(CompileError, 'try_read_chunk'):
            self.compile('''
                func read(n: Int) -> Bytes { return try_read_chunk(n).value; }
                func main() { parallel_map([1], 1, read); }
            ''')
        self.path.write_text('pub func get(n: Int) -> Bytes { return try_read_chunk(n).value; }', 'ascii')
        with self.assertRaisesRegex(NativeCompilerError, 'try_read_chunk'):
            build_library(self.path, ('get',), js=True)
