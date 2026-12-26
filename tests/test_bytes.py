import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file, build_executable
from sakust.native import compile_c_file
from sakust.source import CompileError


class BytesTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.exe = self.root / ('bytes.exe' if os.name == 'nt' else 'bytes')

    def program(self, code):
        path = self.root / 'main.sak'
        path.write_text(code, encoding='utf-8')
        return compile_source_file(path)

    def test_binary_files_pipes_and_explicit_text_boundary(self):
        build_executable(self.program('''
            func main() -> Int {
                let input: BytesResult = try_read_stdin_bytes();
                if !input.ok { return 1; }
                let data: Bytes = input.value;
                let path = slice(arg_at(0), 1, len(arg_at(0)) - 1);
                assert(!try_read_bytes(path).ok, "file must start absent");
                assert(try_write_bytes(path, data).ok, "write failed");
                let loaded = read_bytes(path);
                assert(data == loaded && len(data) == len(loaded), "round trip");
                let text = try_decode_utf8(loaded);
                if text.ok { assert(encode_utf8(text.value) == data, "UTF-8"); }
                else { eprint(text.error); }
                assert(!try_write_bytes("", loaded).ok, "empty path");
                write_stdout_bytes(loaded);
                return 0;
            }
        '''), self.exe)
        cases = [(b'', b''), ('ёж🙂\r\n'.encode(), b''), (b'x\0y', b'NUL'),
                 (b'\xed\xa0\x80', b'UTF-8'), (b'x' * 4095 + '😺'.encode(), b''),
                 (bytes(range(256)) * 8192, b'NUL')]
        for i, (data, diagnostic) in enumerate(cases):
            target = self.root / f'данные {i}.bin'
            run = subprocess.run([self.exe, f'[{target}]'], input=data, capture_output=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, data)
            self.assertEqual(target.read_bytes(), data)
            if diagnostic:
                self.assertIn(diagnostic, run.stderr)
            else:
                self.assertEqual(run.stderr, b'')

    def test_bulk_reads_with_a_preincluded_runtime_header(self):
        # A C host or heap meter may already have selected strict ISO C. In
        # that case size hints are optional, but the stream must still work.
        program = self.program('func main() { write_stdout_bytes(read_stdin_bytes()); }')
        c = self.root / 'embedded.c'
        c.write_text('#include <stdint.h>\n#include <stdlib.h>\n' + program.emit_c(), encoding='ascii')
        compile_c_file(c, self.exe)
        data = bytes(range(256)) * 33
        run = subprocess.run([self.exe], input=data, capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, data, b''))

    def test_bulk_reads_fit_the_file_and_do_not_double_to_check_eof(self):
        program = self.program('''
            func main() {
                if arg_count() > 0 { write_stdout_bytes(read_bytes(arg_at(0))); }
                else { write_stdout_bytes(read_stdin_bytes()); }
            }
        ''')
        meter = Path(__file__).with_name('heap_meter.h').read_text(encoding='ascii')
        c = self.root / 'budget.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 1200000\n' + meter +
                     '\n' + program.emit_c(), encoding='ascii')
        compile_c_file(c, self.exe)
        target = self.root / 'данные.bin'
        raw = bytes(range(256)) * 4500
        for size in (0, 4096, 4097, 1048576, len(raw)):
            data = raw[:size]
            target.write_bytes(data)
            for mode in ('path', 'redirected', 'pipe'):
                if mode == 'pipe' and size > 1048576:
                    continue  # A pipe does not advertise a size.
                with self.subTest(size=size, mode=mode), target.open('rb') as source:
                    args = [self.exe, target] if mode == 'path' else [self.exe]
                    run = subprocess.run(args, stdin=source if mode == 'redirected' else None,
                                         input=data if mode == 'pipe' else None, capture_output=True, timeout=15)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(run.stdout, data)
                    self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_bulk_size_hint_can_be_stale_or_exceed_the_allocation_limit(self):
        program = self.program('''
            func main() {
                let input = try_read_stdin_bytes();
                if input.ok { write_stdout_bytes(input.value); }
                else { print(input.error); }
            }
        ''')
        # Model growth and truncation between fstat and the first fread
        # without racing a child process or assuming a particular filesystem.
        source = program.emit_c()
        hint = 'sk_file_hint(file, length)'
        self.assertEqual(source.count(hint), 1)
        source = source.replace(hint, '(size_t)strtoul(getenv("TEST_HINT"), NULL, 10)')
        meter = Path(__file__).with_name('heap_meter.h').read_text(encoding='ascii')
        c = self.root / 'hint.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + source, encoding='ascii')
        compile_c_file(c, self.exe)
        data = bytes(range(255, -1, -1)) * 40
        for size, payload in [(1, data), (256, data), (4096, data), (len(data) - 1, data),
                              (900000, data), (900000, b''), (3000000, data), (0, b'z' * 2097152)]:
            with self.subTest(size=size, length=len(payload)):
                run = subprocess.run([self.exe], input=payload, capture_output=True, timeout=15,
                                     env={**os.environ, 'TEST_HINT': str(size)})
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, payload if len(payload) < 2097152 else b'out of memory\n')
                self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_snapshots_arbitrary_offsets_bounds_and_byte_values(self):
        build_executable(self.program('''
            import std.binary;
            func main() {
                var ints = [0, 1, 127, 128, 254, 255];
                let b = bytes_from(ints);
                ints[1] = 8;
                if arg_count() > 0 {
                    let n = parse_int(arg_at(0));
                    if arg_count() == 2 { print(byte_at(b, n)); }
                    print(len(bytes_from([n]))); return;
                }
                var sum = 0;
                for n in b { sum = sum + n; }
                print(sum);
                print(std.binary.hex(b));
                print(std.binary.u16le(b, 1));
                print(std.binary.u32le(b, 2));
                print(std.binary.u32be(b, 2));
                let raw = encode_utf8("a🥝z");
                print(len(slice(raw, 2, 2)));
                print(try_decode_utf8(slice(raw, 1, 4)).ok);
                print(decode_utf8(slice(raw, 1, 5)));
                print(slice(raw, 1, 2) + slice(raw, 2, 5) == encode_utf8("🥝"));
                write_stdout_bytes(b + read_stdin_bytes());
            }
        '''), self.exe)
        data = bytes([0, 1, 127, 128, 254, 255])
        expected = [sum(data), data.hex(), int.from_bytes(data[1:3], 'little'),
                    int.from_bytes(data[2:], 'little'), int.from_bytes(data[2:], 'big'),
                    0, 'false', '🥝', 'true']
        self.assertEqual(subprocess.check_output([self.exe], input=b'\x80\0', timeout=10),
                         ''.join(f'{v}\n' for v in expected).encode() + data + b'\x80\0')
        for args in [('-1',), ('256',), ('4294967296',), ('6', 'byte'), ('-1', 'byte')]:
            run = subprocess.run([self.exe, *args], capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout), (70, b''))
            self.assertIn(b'0..255' if len(args) == 1 else b'bounds', run.stderr)

    def test_binary_values_cannot_silently_enter_text_apis(self):
        for body, reason in [
            ('let s: String = encode_utf8("x");', 'expected String, found Bytes'),
            ('print(trim(bytes_from([0])));', 'expected String'),
            ('write_text("out", bytes_from([]));', 'expected String'),
            ('print(decode_utf8("x"));', 'expected Bytes'),
            ('let s = encode_utf8("a") + "b";', 'expected Bytes'),
            ('let b = bytes_from([true]);', 'expected Array<Int>'),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, reason):
                self.program('func main() { ' + body + ' }')

    def test_gc_keeps_slices_in_generic_records_and_validated_views(self):
        program = self.program('''
            struct Part<T> { data: T; }
            func keep<T>(x: T) -> Part<T> { return Part<T> { data: x }; }
            func fresh() -> Bytes { return slice(read_stdin_bytes(), 1, 5); }
            func main() {
                var table: Map<Int, Part<Bytes>> = {};
                table[2] = keep(fresh());
                let text = decode_utf8(slice(encode_utf8("x" + str(123)), 1, 4));
                for i in 0..800 { let b = bytes_from([i % 256]); }
                print(text);
                write_stdout_bytes(table[2].data);
            }
        ''')
        c = self.root / 'stress.c'
        meter = Path(__file__).with_name('heap_meter.h').read_text(encoding='ascii')
        c.write_text('#define SK_GC_STRESS 1\n' + meter + '\n' + program.emit_c(), encoding='ascii')
        compile_c_file(c, self.exe)
        run = subprocess.run([self.exe], input=b'X\xff\0\x81aY', capture_output=True, timeout=10)
        self.assertEqual((run.returncode, run.stdout), (0, b'123\n\xff\0\x81a'), run.stderr)
        self.assertRegex(run.stderr, rb'heap peak=\d+ live=0\s*$')

    def test_wav_metadata_matches_wave_and_handles_padding_and_truncation(self):
        import io
        import struct
        import wave
        path = Path(__file__).resolve().parents[1] / 'examples/wav_info.sak'
        build_executable(compile_source_file(path), self.exe)

        def check(data, expected=None, *args):
            run = subprocess.run([self.exe, *args], input=data, capture_output=True, timeout=10)
            if expected is None:
                self.assertEqual((run.returncode, run.stdout), (1, b''), run.stderr)
                self.assertTrue(run.stderr)
            else:
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, expected, b''))

        for channels, width, rate, frames in [(1, 1, 8000, 2), (2, 2, 44100, 0), (2, 2, 48000, 24000)]:
            buf = io.BytesIO()
            with wave.open(buf, 'wb') as writer:
                writer.setparams((channels, width, rate, frames, 'NONE', 'not compressed'))
                writer.writeframes(b'\0' * (channels * width * frames))
            pcm = buf.getvalue()
            want = f'channels={channels} rate={rate} bits={width*8} frames={frames}\n'.encode()
            check(pcm, want)
            source = self.root / 'звук.wav'
            source.write_bytes(pcm)
            check(b'', want, source)
            payload = pcm[8:12] + b'JUNK\x03\0\0\0abc\0' + pcm[12:]
            check(b'RIFF' + struct.pack('<I', len(payload)) + payload, want)
        for data in (b'', pcm[:8], pcm[:-1], pcm + b'x', pcm[:20] + b'\x03' + pcm[21:],
                     pcm[:32] + b'\0\0' + pcm[34:], pcm[:40] + b'\xff' * 4 + pcm[44:]):
            check(data)
        for chunk in (b'x', b'JUNK\x01\0\0\0x', pcm[12:36], pcm[36:]):
            payload = pcm[8:] + chunk
            check(b'RIFF' + struct.pack('<I', len(payload)) + payload)
