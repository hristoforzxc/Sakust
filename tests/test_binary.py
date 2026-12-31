"""Endian reads, record iteration, lifetime of views and bounded streaming heaps."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
METER = '#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
STRESS = '#define SK_GC_STRESS 1\n'
FIELDS = [(f'{kind}{suffix}', int(kind[1:]) // 8, order)
          for kind in ('u16', 'i16', 'u32', 'i32', 'i64')
          for suffix, order in [('le', 'little'), ('be', 'big')]]


def field_source():
    checks, read = [], []
    for name, width, _ in FIELDS:
        checks.append(f'if mode == "{name}" {{ write_stdout_bytes(std.binary.pack_{name}(n)); }}')
        read.append(f'''
            if i + {width} <= len(data) {{
                let x = std.binary.{name}(data, i);
                if encode {{ write_stdout_bytes(std.binary.pack_{name}(x)); }} else {{ print(x); }}
            }}''')
    return '''
        import std.binary;
        func main() {
            let raw = read_stdin_bytes();
            if arg_count() == 2 {
                let mode = arg_at(0);
                let n = parse_int(arg_at(1));
                if mode == "offset" { print(std.binary.i64be(raw, n)); }
                VALIDATE
                return;
            }
            let data = slice(raw, 1, len(raw) - 1);
            let encode = arg_count() > 0;
            for i in 0..len(data) { READ }
        }
    '''.replace('VALIDATE', '\n'.join(checks)).replace('READ', '\n'.join(read))


FIELD_SOURCE = field_source()
READ = '''
import std.binary;
func main() {
    let data = read_stdin_bytes();
    if arg_count() > 0 {
        let mode = arg_at(0);
        let n = parse_int(arg_at(1));
        if mode == "read16" { print(std.binary.u16le(data, n)); }
        if mode == "read32" { print(std.binary.u32be(data, n)); }
        if mode == "list" { print(len(std.binary.records(data, n))); }
        if mode == "loop" {
            for record in std.binary.records(data, n) { print(len(record)); break; }
        }
        return;
    }
    let view = slice(data, 1, len(data) - 1);
    for i in 0..len(view) - 1 {
        print(std.binary.u16le(view, i));
        print(std.binary.u16be(view, i));
        if i + 4 <= len(view) {
            print(std.binary.u32le(view, i));
            print(std.binary.u32be(view, i));
        }
    }
}
'''


FRAME_WRITES = '''
    import std.binary;
    func main() {
        let raw = read_stdin_bytes();
        let empty = encode_utf8("");
        var dest: Array<U8> = array_filled(1037, 170);
        let alias = dest;
        let original = bytes_from(dest);
        for i in [0, 1, 2, 3, 17, 253, 254, 255, 256, 257, 510, 511, 512, 513, 1024] {
            for cut in [0, min(1, i), i / 2, i] {
                let prefix = slice(raw, 3, 3 + cut);
                let body = slice(raw, 3 + cut, 3 + i);
                let start = len(dest) - 4 - i;
                let saved = bytes_from(dest);
                for pos in [-9223372036854775808, -1, start + 1, 1037, 4294967296, 9223372036854775807] {
                    assert(std.binary.try_put_frame_be(dest, pos, prefix, body) == -1, "bad BE range");
                    assert(std.binary.try_put_frame_le(dest, pos, prefix, body) == -1, "bad LE range");
                }
                assert(bytes_from(alias) == saved, "partial write");
                assert(std.binary.try_put_frame_be(dest, start, prefix, body) == len(dest), "BE end");
                write_stdout_bytes(bytes_from(alias));
                assert(std.binary.try_put_frame_le(dest, 1, prefix, body) == i + 5, "LE end");
                write_stdout_bytes(bytes_from(alias));
            }
        }
        var tiny: Array<U8> = [];
        assert(std.binary.try_put_frame_be(tiny, 0, empty, empty) == -1, "no header room");
        assert(std.binary.try_put_frame_le(tiny, 0, empty, empty) == -1, "no header room");
        let retained = take_bytes(dest);
        assert(std.binary.try_put_frame_be(dest, 0, retained, empty) == -1, "detached storage");
        write_stdout_bytes(retained);
        write_stdout_bytes(original);
    }
'''


def frame_writes():
    raw = random.Random(9275).randbytes(1030)
    data = bytearray([170]) * 1037
    result = bytearray()
    for n in (0, 1, 2, 3, 17, 253, 254, 255, 256, 257, 510, 511, 512, 513, 1024):
        for _ in range(4):
            data[-4 - n:] = n.to_bytes(4, 'big') + raw[3:3 + n]
            result.extend(data)
            data[1:5 + n] = n.to_bytes(4, 'little') + raw[3:3 + n]
            result.extend(data)
    return raw, result + data + bytes([170]) * 1037


class BinaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust binary ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.program = cls.compile(READ)
        cls.data = bytes(5) + b'\xff' * 4 + bytes(range(256)) + random.Random(3217).randbytes(2001) + b'\xff' * 5
        payload = cls.data[1:-1]
        cls.expected = b''.join(f'{int.from_bytes(payload[i:i + n], order)}\n'.encode()
                                for i in range(len(payload)) for n in (2, 4) if i + n <= len(payload)
                                for order in ('little', 'big'))

    @classmethod
    def compile(cls, text):
        source = cls.root / 'main.sak'
        source.write_text(text, encoding='utf-8')
        try:
            return compile_source_file(source)
        except CompileError as exc:
            raise AssertionError(exc.format()) from exc

    def build(self, text, prefix=''):
        app = self.compile(text)
        unit, exe = self.root / 'unit.c', self.root / 'unit.exe'
        unit.write_text(prefix + app.emit_c(), encoding='ascii')
        app.link(unit, exe, 'native', ())
        return [exe]

    def invoke(self, command, data=b'', code=0, diagnostic=b''):
        run = subprocess.run(command, cwd=self.root, input=data, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, code, (command, run.stderr))
        if diagnostic:
            self.assertIn(diagnostic, run.stderr)
        else:
            self.assertEqual(run.stderr, b'')
        return run.stdout

    def test_packed_fields_and_numbers_release_unreferenced_neighbors(self):
        # A dense array amortizes tiny headers. A sparse one must not pin a
        # whole backing page for every saved id, even without importing fs.
        program = '''
            import std.binary;
            struct Saved { key: Bytes; number: String; tail: Bytes; }
            func main() {
                let n = parse_int(arg_at(0));
                let step = parse_int(arg_at(1));
                var saved: Array<Saved> = [];
                reserve(saved, (n + step - 1) / step);
                var checksum = 0;
                for i in 0..n {
                    let field = std.binary.pack_u32be(i);
                    let number = str(i);
                    checksum = checksum + byte_at(field, 3) + len(number);
                    if i % step == 0 {
                        push(saved, Saved { key: field, number: number, tail: slice(field, 2, 4) });
                    }
                }
                for k, s in saved {
                    let value = k * step;
                    assert(std.binary.u32be(s.key, 0) == value && parse_int(s.number) == value, "expired");
                    assert(std.binary.u16be(s.tail, 0) == value % 65536, "overlap");
                }
                print(checksum);
            }
        '''
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n'
        exe = self.build(program, '#define HEAP_LIMIT (16 * 1024 * 1024)\n' + METER + totals)
        for count, stride, limit in [(128000, 1, 12 * 1024 * 1024), (500000, 1024, 600 * 1024)]:
            with self.subTest(count=count, stride=stride):
                run = subprocess.run([*exe, str(count), str(stride)], capture_output=True, timeout=20)
                expected = sum(i % 256 + len(str(i)) for i in range(count))
                self.assertEqual((run.returncode, run.stdout), (0, f'{expected}\n'.encode()), run.stderr)
                info = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', run.stderr)
                self.assertIsNotNone(info, run.stderr)
                self.assertLess(int(info[1]), count // 40, run.stderr)
                self.assertLess(int(info[3]), limit, run.stderr)

    def test_join_keeps_raw_bytes_and_lifetimes_across_slices(self):
        exe = self.build('''
            import std.binary;
            func main() {
                let data = read_stdin_bytes();
                let empty: Array<Bytes> = [];
                assert(len(std.binary.join(empty, data)) == 0, "empty");
                assert(std.binary.join([data], data) == data, "single");
                var parts = [slice(data, 1, 4), encode_utf8(""), slice(data, 4, len(data))];
                let value = std.binary.join(parts, bytes_from([0, 255]));
                clear(parts);
                write_stdout_bytes(value);
            }
        ''', STRESS)
        self.assertEqual(self.invoke(exe, b'abc\x00\x81\xff'), b'bc\x00\x00\xff\x00\xff\x81\xff')

    def test_hex_output_needs_no_array_of_digits(self):
        exe = self.build('''
            import std.binary;
            func main() {
                let raw = read_stdin_bytes();
                let text = std.binary.hex(slice(raw, 1, len(raw) - 1));
                assert(std.binary.hex(encode_utf8("")) == "", "empty");
                write_stdout(text);
            }
        ''', STRESS + METER)
        raw = bytes(range(256)) * 1024
        self.assertEqual(self.invoke(exe, b'x' + raw + b'y', diagnostic=b'live=0'), raw.hex().encode())

    def test_hex_decoder_preserves_binary_data_or_returns_a_complete_error(self):
        source = r'''
            import std.binary;
            func main() {
                for bad in ["0", "6 10", "0x00", "fg", "aA-1", "雪1", "é", "ＦＦ", "z0", "00\n1", "31@0"] {
                    let result = std.binary.try_unhex(bad);
                    assert(!result.ok && len(result.value) == 0 && result.error != "", "bad hex");
                }
                let empty = std.binary.try_unhex("");
                assert(empty.ok && len(empty.value) == 0 && empty.error == "", "empty");
                let text = read_stdin();
                let result = std.binary.try_unhex(slice(text, 1, len(text) - 1));
                assert(result.ok && result.error == "", "valid input");
                let encoded = std.binary.hex(result.value);
                assert(std.binary.try_unhex(encoded).value == result.value, "round trip");
                write_stdout_bytes(result.value);
                write_stdout(encoded);
            }
        '''
        raw = bytes(range(256)) * 16
        upper = b'_' + raw.hex().upper().encode() + b'_'
        expected = raw + raw.hex().encode()
        self.assertEqual(self.invoke(self.build(source, STRESS + METER), upper, diagnostic=b'live=0'), expected)
        if ZIG and shutil.which('node'):
            wasm = build_executable(self.compile(source), self.root / 'decode.wasm', 'wasm32-wasi')
            self.assertEqual(self.invoke(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], upper), expected)

    def test_hex_invalid_suffix_releases_the_unpublished_buffer(self):
        exe = self.build('''
            import std.binary;
            func main() {
                let text = read_stdin();
                for i in 0..40 {
                    let result = std.binary.try_unhex(text);
                    assert(!result.ok && result.error == "invalid hex digit", "suffix");
                }
            }
        ''', METER)
        self.assertEqual(self.invoke(exe, b'ab' * 131072 + b'4x', diagnostic=b'live=0'), b'')

    def check_mutable_fields(self, command):
        data = bytes.fromhex('80000000000000000000000000000080ffffffffffffffff') + self.data
        expected = bytearray()
        for offset in range(len(data)):
            for name, width, order in FIELDS:
                field = data[offset:offset + width]
                if len(field) == width:
                    expected.extend(int.from_bytes(field, order, signed=name[0] == 'i').to_bytes(8, 'little', signed=True))
                    expected.extend(b'<' + field + b'>')
        self.assertEqual(self.invoke(command, data), expected)
        for name, width, order in FIELDS:
            for offset in [-1, 9 - width, 2**32, 2**63 - 1]:
                for operation in ('get', 'put'):
                    with self.subTest(field=name, offset=offset, operation=operation):
                        self.assertEqual(self.invoke([*command, operation + '_' + name, str(offset), '0'],
                                                     bytes(8), 70, b'bounds'), b'')
            if width < 8:
                limit = 1 << (width * 8 - int(name[0] == 'i'))
                for n in (limit, -limit - 1 if name[0] == 'i' else -1):
                    with self.subTest(field=name, value=n):
                        self.assertEqual(self.invoke([*command, 'put_' + name, '0', str(n)], bytes(8), 70,
                                                     b'out of range for ' + name[:3].encode()), b'')

    @staticmethod
    def mutable_source():
        cases, checks = [], []
        for name, width, _ in FIELDS:
            cases.append(f'if mode == "get_{name}" {{ print(std.binary.get_{name}(data, pos)); }}')
            cases.append(f'if mode == "put_{name}" {{ std.binary.put_{name}(data, pos, n); }}')
            checks.append(f'''
                if i + {width} <= len(data) {{
                    let x = std.binary.get_{name}(data, i);
                    var buf: Array<U8> = array_filled({width + 2}, 0);
                    buf[0] = 60;
                    buf[{width + 1}] = 62;
                    std.binary.put_{name}(buf, 1, x);
                    assert(std.binary.get_{name}(buf, 1) == x, "unaligned read");
                    write_stdout_bytes(std.binary.pack_i64le(x));
                    write_stdout_bytes(bytes_from(buf));
                }}''')
        return '''
            import std.binary;
            func main() {
                var data = byte_array(read_stdin_bytes());
                if arg_count() == 3 {
                    let mode = arg_at(0);
                    let pos = parse_int(arg_at(1));
                    let n = parse_int(arg_at(2));
                    CASES
                    return;
                }
                for i in 0..len(data) { CHECKS }
            }
        '''.replace('CASES', '\n'.join(cases)).replace('CHECKS', '\n'.join(checks))

    def test_mutable_fields_preserve_surrounding_bytes_and_reject_invalid_offsets(self):
        self.check_mutable_fields(self.build(self.mutable_source()))

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_mutable_fields_in_wasm32(self):
        wasm = build_executable(self.compile(self.mutable_source()), self.root / 'mutable.wasm', 'wasm32-wasi')
        self.check_mutable_fields(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])

    def test_frame_writes_are_atomic_for_both_byte_orders_and_preserve_aliases(self):
        raw, expected = frame_writes()
        for flags in (STRESS, '#define SK_BINARY_PORTABLE 1\n'):
            with self.subTest(flags=flags):
                self.assertEqual(self.invoke(self.build(FRAME_WRITES, flags), raw), expected)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_frame_writes_check_64_bit_offsets_before_narrowing_in_wasi(self):
        raw, expected = frame_writes()
        wasm = build_executable(self.compile(FRAME_WRITES), self.root / 'frames.wasm', 'wasm32-wasi')
        self.assertEqual(self.invoke(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], raw), expected)

    def test_mutable_field_loop_does_not_allocate_or_change_existing_snapshots(self):
        source = '''
            import std.binary;
            func update(data: Array<U8>, n: Int) {
                for i in 0..n {
                    std.binary.put_u32be(data, 1, std.binary.get_u32be(data, 1) + 1);
                    std.binary.put_i64le(data, 5, -i);
                }
            }
            func main() {
                var data: Array<U8> = array_filled(13, 0);
                let saved = bytes_from(data);
                let alias = data;
                update(data, 1000000);
                assert(std.binary.get_u32be(alias, 1) == 1000000, "shared");
                assert(std.binary.get_i64le(data, 5) == -999999, "signed");
                assert(std.binary.u32be(saved, 1) == 0, "snapshot");
                assert(std.binary.i64le(saved, 5) == 0, "snapshot");
            }
        '''
        from sakust.heap_effects import collecting_functions
        self.assertNotIn(((), 'update'), collecting_functions(self.compile(source).checked.signatures))
        exe = self.build(source, '#define HEAP_LIMIT 2048\n#define SK_BINARY_PORTABLE 1\n' + STRESS + METER)
        self.assertEqual(self.invoke(exe, diagnostic=b'live=0'), b'')

    def check_binary_fields(self, cmd):
        values = bytearray()
        encoded = bytearray()
        # Both ends of every signed range and an unaligned read at every index.
        data = b'<' + bytes.fromhex('00000000000000808000000000000000ffffffffffffffff') + self.data + b'>'
        raw = data[1:-1]
        for start in range(len(raw)):
            for name, width, order in FIELDS:
                if start + width <= len(raw):
                    field = raw[start:start + width]
                    n = int.from_bytes(field, order, signed=name.startswith('i'))
                    values.extend(f'{n}\n'.encode())
                    encoded.extend(field)
        self.assertEqual(self.invoke(cmd, data), values)
        self.assertEqual(self.invoke([*cmd, 'pack'], data), encoded)
        for name, width, order in FIELDS:
            if width < 8:
                border = 1 << (width * 8 - int(name.startswith('i')))
                lower = -border if name.startswith('i') else 0
                for val in (lower - 1, border, 2**63 - 1, -2**63):
                    with self.subTest(function=name, value=val):
                        self.assertEqual(self.invoke([*cmd, name, str(val)], code=70,
                                                     diagnostic=b'out of range for ' + name[:3].encode()), b'')
        for offset in (-2**63, -1, 1, 2**32, 2**63 - 8, 2**63 - 1):
            reason = b'Int addition overflow' if offset == 2**63 - 1 else b'Bytes slice out of bounds'
            self.assertEqual(self.invoke([*cmd, 'offset', str(offset)], bytes(8), 70, reason), b'')

    def test_signed_reads_and_field_encoding_match_python(self):
        self.check_binary_fields(self.build(FIELD_SOURCE))
        self.check_binary_fields(self.build(FIELD_SOURCE, STRESS + '#define SK_BINARY_PORTABLE 1\n'))

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_signed_reads_and_field_encoding_in_wasi(self):
        wasm = build_executable(self.compile(FIELD_SOURCE), self.root / 'fields.wasm', 'wasm32-wasi')
        self.check_binary_fields(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])

    def check_offsets(self, command):
        self.assertEqual(self.invoke(command, self.data), self.expected)
        for mode, size in [('read16', 2), ('read32', 4)]:
            for off in [-2**63, -1, 1, 2**32, 2**63 - 3, 2**63 - 2, 2**63 - 1]:
                why = b'Int addition overflow' if off >= 2**63 - 2 else b'Bytes slice out of bounds'
                with self.subTest(mode=mode, offset=off):
                    self.assertEqual(self.invoke([*command, mode, str(off)], bytes(size), 70, why), b'')
        for mode in ['list', 'loop']:
            for width in (-1, 0, 3, 2**32, 2**63 - 1):
                why = b'width must be positive' if width <= 0 else b'incomplete binary record'
                self.assertEqual(self.invoke([*command, mode, str(width)], bytes(4), 70, why), b'')
            self.assertEqual(self.invoke([*command, mode, str(2**32)]), b'0\n' if mode == 'list' else b'')

    def test_unaligned_signed_bounds_and_portable_endian_paths(self):
        self.assertEqual(self.program.emit_header(), '')
        self.check_offsets(self.build(READ))
        self.check_offsets(self.build(READ, STRESS + '#define SK_BINARY_PORTABLE 1\n'))

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_checks_before_narrowing(self):
        wasm = build_executable(self.program, self.root / 'read.wasm', 'wasm32-wasi')
        self.check_offsets(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])

    def test_records_materialized_streamed_borrowed_and_nested(self):
        exe = self.build('''
            import std.binary;
            func input() -> Bytes { print("input"); return copy_bytes(encode_utf8("aabbccdd")); }
            func width() -> Int { print("width"); return len(copy_text("..")); }
            func collect() -> Array<Bytes> {
                var saved: Array<Bytes> = [];
                for i, item in std.binary.records(input(), width()) {
                    if i == 1 { continue; }
                    if i == 3 { break; }
                    for j, sub in std.binary.records(item, 1) {
                        print(f"{i}/{j}/{decode_utf8(sub)}");
                    }
                    push(saved, slice(item, 1, 2));
                }
                return saved;
            }
            func last(data: Bytes) -> Bytes {
                let rows = std.binary.records(copy_bytes(data), 2);
                let temp = copy_text("trigger");
                return rows[len(rows) - 1];
            }
            func main() {
                let keep = collect();
                let rows = std.binary.records(input(), width());
                for row in parallel_map(rows, 4, last) { write_stdout_bytes(row); }
                for row in keep { write_stdout_bytes(row); }
                for row in std.binary.records(encode_utf8(""), 1) { print(0); }
            }
        ''', STRESS)
        self.assertEqual(self.invoke(exe), b'input\nwidth\n0/0/a\n0/1/a\n2/0/c\n2/1/c\ninput\nwidth\naabbccddac')

    def test_stream_never_allocates_an_array_of_views(self):
        exe = self.build('''
            import std.binary;
            func main() {
                var total = 0;
                for record in std.binary.records(read_stdin_bytes(), 4) {
                    total = total + std.binary.u32be(record, 0);
                }
                print(total);
            }
        ''', METER)
        raw = b'\x00\xff\xff\xff' * 180000
        self.assertEqual(self.invoke(exe, raw, diagnostic=b'live=0'), f'{16777215 * 180000}\n'.encode())

    def test_collected_windows_reuse_only_matching_capacities_and_retain_views(self):
        sizes = [16384, 65536, 65536, 32768, 34816, 131072, 24576, 1, 32768] * 7
        path = self.root / 'blocks.bin'
        chunks = [bytes([i + 1]) * n for i, n in enumerate(sizes)]
        path.write_bytes(b''.join(chunks) + b'line\r\n' + b'\xfe' * 65536 + b'last')
        exe = self.build('''
            import std.binary;
            import std.fs;
            func main() {
                let reader = std.fs.open("blocks.bin").value;
                let sizes = SIZES;
                var first: Array<Bytes> = [];
                for i, n in sizes {
                    let chunk = std.fs.read(reader, n);
                    assert(chunk.ok && len(chunk.value) == n, "size");
                    assert(byte_at(chunk.value, 0) == i + 1 && byte_at(chunk.value, n - 1) == i + 1, "raw");
                    if i < 4 { push(first, slice(chunk.value, 1, 5)); }
                }
                assert(std.fs.line(reader, 8).value == "line", "line");
                let block = std.fs.read(reader, 65536).value;
                assert(std.fs.line(reader, 8).value == "last", "last");
                assert(std.fs.close(reader).ok, "close");
                assert(std.binary.u32be(block, 65532) == 4278124286, "tail");
                for item in first { write_stdout_bytes(item); }
            }
        '''.replace('SIZES', str(sizes)), STRESS + METER)
        self.assertEqual(self.invoke(exe, diagnostic=b'live=0'), b''.join(c[1:5] for c in chunks[:4]))

    def test_pointer_free_table_does_not_pin_streaming_blocks(self):
        exe = self.build('''
            import std.fs;
            func main() {
                let reader = std.fs.open("big.bin").value;
                var totals: Array<Int> = [];
                reserve(totals, 131072);
                var i = 0;
                while true {
                    let chunk = std.fs.read(reader, 65536);
                    assert(chunk.ok, chunk.error);
                    if chunk.done { break; }
                    push(totals, byte_at(chunk.value, i));
                    i = i + 1;
                }
                print(totals[255]);
                assert(std.fs.close(reader).ok, "close");
            }
        ''', '#define HEAP_LIMIT 1200000\n' + METER)
        (self.root / 'big.bin').write_bytes(bytes(range(256)) * 65536)
        self.assertEqual(self.invoke(exe, diagnostic=b'live=0'), b'255\n')
