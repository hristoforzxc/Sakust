"""Differential checks for signed decimal cursors, including binary input."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file

ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
PROBE = r'''
import std.scan;
func show(result: std.scan.Integer) {
    print(f"{result.ok} {result.value} {result.next}");
}
func main() {
    let stream = read_stdin_bytes();
    var i = 0;
    while i < len(stream) {
        let count = byte_at(stream, i);
        let offset = byte_at(stream, i + 1) - 1;
        let separator = byte_at(stream, i + 2);
        let data = slice(stream, i + 3, i + 3 + count);
        show(std.scan.integer(data, offset));
        show(std.scan.integer_field(data, offset, separator));
        i = i + count + 3;
    }
    let bytes = encode_utf8("12:3");
    for offset in [-1, 4, 5, 4294967296, 9223372036854775807] {
        assert(!std.scan.integer(bytes, offset).ok, "offset");
        assert(!std.scan.integer_field(bytes, offset, 58).ok, "field offset");
    }
    for sep in [-1, 48, 57, 256, 4294967354] {
        assert(!std.scan.integer_field(bytes, 0, sep).ok, "separator");
    }
}
'''


def fixtures(seed, samples):
    rng = random.Random(seed)
    payload = bytearray()
    expected = []

    def add(data, start, sep):
        payload.extend(bytes([len(data), start + 1, sep]) + data)
        prefix = re.match(rb'[+-]?[0-9]+', data[start:]) if start >= 0 else None
        if prefix and -(2**63) <= (number := int(prefix[0])) < 2**63:
            end = start + prefix.end()
            expected.append(f'true {number} {end}')
            if data[end:end + 1] == bytes([sep]) and not (48 <= sep <= 57):
                expected.append(f'true {number} {end + 1}')
                return
        else:
            expected.append('false 0 -1')
        expected.append('false 0 -1')

    for n in [b'', b'-', b'+', b'+0', b'-0', b'0' * 110, b'-00017', b'++8', b' 1', b'4\x80', b'\xff'] + [
        str(x).encode() for x in range(-2**63 - 2, -2**63 + 3)
    ] + [str(x).encode() for x in range(2**63 - 3, 2**63 + 3)]:
        for sep in (0, 9, 43, 45, 47, 48, 57, 58, 127, 128, 255):
            add(b'\x80' + n + bytes([sep, 97]), 1, sep)
            add(n, 0, sep)
    # Every split around the unrolled loop, with and without the eighth
    # byte in the view. A sign byte may also be the requested separator.
    for length in range(0, 22):
        for sign in (b'', b'-', b'+'):
            for sep in (0, 9, 43, 45, 255):
                digits = sign + b'9' * length
                for padding in (0, 1, 7, 16):
                    add(b'\xff' + digits + bytes([sep]) + b'1' * padding, 1, sep)
                add(digits, 0, sep)
    for _ in range(samples):
        before = rng.randbytes(rng.randrange(16))
        sep = rng.randrange(256)
        n = rng.choice([b'', b'+', b'-']) + b'0' * rng.randrange(4) + bytes(rng.choices(b'0123456789', k=rng.randrange(28)))
        data = before + n + bytes([sep]) + rng.randbytes(rng.randrange(6))
        add(data, rng.choice([len(before), rng.randrange(-1, len(data) + 4)]), sep)
    return bytes(payload), ('\n'.join(expected) + '\n').encode()


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust scan ')
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'main.sak'
        self.file.write_text(PROBE, 'utf-8')

    def test_binary_slices_signs_overflow_and_absolute_offsets(self):
        exe = build_executable(compile_source_file(self.file), self.file.with_suffix('.exe'))
        data, expected = fixtures(31, 10000)
        self.assertEqual(subprocess.check_output([exe], input=data, timeout=20), expected)

    def test_pure_scanners_can_run_in_parallel(self):
        self.file.write_text('''import std.scan;
            func read(row: String) -> Int {return std.scan.integer_field(encode_utf8(row), 0, 58).value;}
            func main() {
                for value in parallel_map(["7:one", "-9:two", "+11:three"], 3, read) {print(value);}
            }''', 'utf-8')
        exe = build_executable(compile_source_file(self.file), self.file.with_suffix('.exe'))
        self.assertEqual(subprocess.check_output([exe], timeout=15), b'7\n-9\n11\n')

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node')
    def test_wasi_does_not_truncate_offsets_or_separators(self):
        wasm = build_executable(compile_source_file(self.file), self.file.with_suffix('.wasm'), 'wasm32-wasi')
        data, expected = fixtures(62, 1000)
        cmd = [NODE, '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm]
        self.assertEqual(subprocess.check_output(cmd, input=data, cwd=self.file.parent, timeout=30), expected)
