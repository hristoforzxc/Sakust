"""Ownership transfer, array aliases, collectors and native buffer lifetimes."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.library import build_library
from sakust.native import compile_c_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
METER = '#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
PROGRAM = '''
import std.binary;
func recycle(data: Array<U8>) { push(data, 42); }
func handoff(data: Array<U8>) -> Bytes {
    defer recycle(data);
    return take_bytes(data);
}
func main() {
    let src = bytes_from([7, 255, 0, 11, 22]);
    var a = byte_array(slice(src, 1, 4));
    var alias = a;
    let old = bytes_from(alias);
    let moved = take_bytes(a);
    assert(len(alias) == 0 && len(a) == 0, "alias not cleared");
    push(alias, 71);
    assert(len(a) == 1 && a[0] == 71, "alias lost");
    assert(moved == old && byte_at(moved, 1) == 0, "original changed");
    assert(handoff(a) == bytes_from([71]), "defer affected result");
    assert(a[0] == 42, "defer did not observe empty array");
    let pair = [take_bytes(a), take_bytes(alias)];
    assert(pair[0] == bytes_from([42]) && len(pair[1]) == 0, "order");
    reserve(a, 10000);
    assert(len(take_bytes(a)) == 0, "empty reserved");
    reserve(alias, 50000);
    push(a, 128);
    let tiny = take_bytes(alias);
    push(a, 19);
    let full: Array<U8> = array_filled(4, 33);
    let mid = slice(handoff(full), 1, 3);
    var parts = [slice(moved, 0, 2), tiny, mid];
    for i in 0..4000 {
        let b = take_bytes(a);
        assert(len(b) == 1 && len(alias) == 0, "reuse");
        push(a, to_u8(i % 251));
    }
    write_stdout_bytes(std.binary.join(parts, bytes_from([0])));
    write_stdout_bytes(src);
}
'''
EXPECTED = bytes([255, 0, 0, 128, 0, 33, 33, 7, 255, 0, 11, 22])


class TakeBytesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust handoff ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'packet.sak'

    def compile(self, text):
        self.path.write_text(text, 'utf-8')
        return compile_source_file(self.path)

    def run_native(self, text, limit):
        app = self.compile(text)
        src = self.root / 'unit.c'
        exe = self.root / 'unit.exe'
        prefix = f'#define HEAP_LIMIT {limit}\n#define SK_GC_STRESS 1\n' + METER
        if app.checked.threaded:
            prefix += (ROOT / 'tests/parallel_meter.h').read_text('ascii') + '\n'
        src.write_text(prefix + app.emit_c(), 'ascii')
        app.link(src, exe, 'native', ())
        return self.checked([exe], limit)

    def checked(self, command, limit):
        proc = subprocess.run(command, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', proc.stderr)
        self.assertIsNotNone(match, proc.stderr)
        self.assertLessEqual(int(match[1]), limit)
        return proc.stdout

    def test_aliases_deferred_reuse_and_interior_slices(self):
        self.assertEqual(self.run_native(PROGRAM, 65536), EXPECTED)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node WASI')
    def test_wasi(self):
        wasm = build_executable(self.compile(PROGRAM), self.root / 'packet.wasm', 'wasm32-wasi')
        proc = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                              capture_output=True, timeout=30)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, EXPECTED, b''))

    def test_rejects_non_u8_and_non_mutable_arguments(self):
        for source, detail in [
            ('var a = [1, 2]; take_bytes(a);', 'expected Array<U8>'),
            ('var a: Array<I8> = [1]; take_bytes(a);', 'expected Array<U8>'),
            ('let a: Array<U8> = [1]; take_bytes(a);', 'mutable array variable'),
            ('take_bytes(byte_array(encode_utf8("A")));', 'requires an array variable'),
            ('take_bytes(1);', 'requires an Array'),
            ('take_bytes();', 'expects 1'),
            ('var a: Array<U8> = [1]; take_bytes(a, 2);', 'expects 1'),
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, detail):
                self.compile('func main() {' + source + '}')

    def test_large_handoff_fits_one_payload_and_short_results_release_reservations(self):
        data = self.run_native('''
            func main() {
                var input: Array<U8> = array_filled(1048576, 217);
                let result = take_bytes(input);
                var history: Array<Bytes> = [];
                for i in 0..40 {
                    reserve(input, 90000);
                    push(input, to_u8(i));
                    push(history, take_bytes(input));
                }
                print(byte_at(result, 1048575));
                for item in history { write_stdout_bytes(item); }
            }
        ''', 1160000)
        self.assertEqual(data, b'217\n' + bytes(range(40)))

    def test_releasing_a_reservation_does_not_suppress_file_collection(self):
        (self.root / 'stream.bin').write_bytes(b'x' * (1048576 * 3))
        app = self.compile('''
            import std.fs;
            func forget(a: Array<U8>) -> Bytes {
                // At entry, the live reservation is part of the last GC budget.
                let guard = copy_text("ok");
                return take_bytes(a);
            }
            func main() {
                var a: Array<U8> = [];
                reserve(a, 950000);
                push(a, 17);
                let saved = forget(a);
                let f = std.fs.open(arg_at(0)).value;
                defer std.fs.close(f);
                for i in 0..24 {
                    let chunk = std.fs.read(f, 131072);
                    assert(chunk.ok && len(chunk.value) == 131072, "chunk");
                }
                print(byte_at(saved, 0));
            }
        ''')
        src = self.root / 'stream.c'
        exe = self.root / 'stream.exe'
        limit = 1000000
        src.write_text(f'#define HEAP_LIMIT {limit}\n' + METER + app.emit_c(), 'ascii')
        app.link(src, exe, 'native', ())
        self.assertEqual(self.checked([exe, self.root / 'stream.bin'], limit), b'17\n')

    def test_worker_transfers_own_arrays_and_borrows_parent_views(self):
        data = self.run_native('''
            func worker(s: Bytes) -> Bytes {
                var a = byte_array(s);
                push(a, 99);
                let b = take_bytes(a);
                return slice(b, 1, len(b));
            }
            func main() {
                var a: Array<U8> = [0, 1, 2, 3];
                let original = take_bytes(a);
                let rows = array_filled(240, original);
                let items = parallel_map(rows, 4, worker);
                for b in items {
                    assert(b == bytes_from([1, 2, 3, 99]), "worker data");
                }
                write_stdout_bytes(original);
            }
        ''', 2000000)
        self.assertEqual(data, bytes(range(4)))

    def test_native_results_are_independent_terminated_and_freed_on_errors(self):
        self.path.write_text('''
            import std.fs;
            pub func convert(raw: Bytes, mode: Int) -> Bytes {
                var a = byte_array(raw);
                if mode == 1 { return slice(take_bytes(a), 1, len(raw)); }
                if mode == 2 { return slice(take_bytes(a), 0, 3); }
                if mode == 3 { return slice(take_bytes(a), 0, -1); }
                if mode == 4 { return raw; }
                if mode == 5 { clear(a); return take_bytes(a); }
                return take_bytes(a);
            }
            pub func exact(n: Int) -> Bytes {
                var a: Array<U8> = array_filled(n, 255);
                return take_bytes(a);
            }
            pub func text(raw: Bytes) -> String {
                var a = byte_array(raw);
                return decode_utf8(take_bytes(a));
            }
        ''', 'ascii')
        unit, _ = build_library(self.path, ('convert', 'exact', 'text'), self.path.with_suffix('.c'), emit_c=True)
        src = self.root / 'host.c'
        exe = self.root / 'host.exe'
        src.write_text('#define HEAP_LIMIT 270000\n#define SK_GC_STRESS 1\n' + METER + unit.read_text('ascii') + r'''
int main(void) {
    static uint8_t raw[262144];
    sakust_buffer first = {0}, out = {0};
    raw[0] = 99; raw[2] = 255; raw[3] = 77;
    if (sakust_packet_convert(raw, sizeof(raw), 0, &first) || first.length != sizeof(raw)) return 1;
    if (first.data == raw || first.data[first.length] || memcmp(raw, first.data, first.length)) return 2;
    first.data[0] = 11;
    if (raw[0] != 99 || meter_live != sizeof(raw) + 1) return 3;
    if (sakust_packet_convert(raw, sizeof(raw), 0, &out) != SAKUST_RUNTIME_ERROR || out.data || out.length) return 4;
    for (int i = 0; i < 100; ++i) {
        for (int mode = 0; mode < 6; ++mode) {
            int status = sakust_packet_convert(raw, 4, mode, &out);
            if (mode == 3) {
                if (status != SAKUST_RUNTIME_ERROR || out.data || out.length) return 5;
            } else {
                size_t n = mode == 5 ? 0 : (mode == 1 || mode == 2) ? 3 : 4;
                if (status || !out.data || out.data == raw || out.length != n || out.data[n]) return 6;
                if (memcmp(out.data, raw + (mode == 1), n)) return 7;
                sakust_packet_buffer_free(&out);
                sakust_packet_buffer_free(&out);
            }
            if (meter_live != sizeof(raw) + 1 || sk_gc.live || sk_gc.untraced || sk_gc.objects) return 8;
        }
    }
    if (first.data[0] != 11 || first.data[2] != 255) return 9;
    sakust_packet_buffer_free(&first);
    if (sakust_packet_text(raw, 4, &out) != SAKUST_RUNTIME_ERROR || meter_live) return 10;
    if (sakust_packet_text((const uint8_t *)"abc", 3, &out) || memcmp(out.data, "abc", 4)) return 11;
    sakust_packet_buffer_free(&out);
    if (sakust_packet_exact(262144, &out) || out.length != 262144 || out.data[262144]) return 12;
    for (size_t i = 0; i < out.length; ++i) if (out.data[i] != 255) return 13;
    sakust_packet_buffer_free(&out);
    // The payload and two handles fit exactly. Growing for the terminator fails.
    if (sakust_packet_exact(HEAP_LIMIT - 2 * sizeof(sk_array), &out) != SAKUST_RUNTIME_ERROR) return 14;
    if (out.data || out.length || meter_live || sk_gc.live || sk_gc.untraced) return 15;
    if (sakust_packet_convert(NULL, 0, 0, &out) || !out.data || *out.data || out.length) return 16;
    sakust_packet_buffer_free(&out);
    return meter_live ? 17 : 0;
}
''', 'ascii')
        compile_c_file(src, exe)
        self.assertEqual(self.checked([exe], 270000), b'')
