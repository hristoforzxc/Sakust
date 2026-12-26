"""Check every bit count against Python integer arithmetic and exercise both C paths."""

import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
MASK = (1 << 64) - 1
FIELD = (1 << 32) - 1
PROGRAM = '''
import std.bits;
import std.binary;
func main() {
    if arg_count() > 0 {
        let a = parse_int(arg_at(1));
        let b = parse_int(arg_at(2));
        let mode = arg_at(0);
        if mode == "pack32" { print(std.bits.pack32(a, b)); }
        if mode == "shl" { print(std.bits.shl(a, b)); }
        if mode == "shr" { print(std.bits.shr(a, b)); }
        if mode == "sar" { print(std.bits.sar(a, b)); }
        if mode == "rotl" { print(std.bits.rotl(a, b)); }
        if mode == "rotr" { print(std.bits.rotr(a, b)); }
        return;
    }
    for row in std.binary.records(read_stdin_bytes(), 17) {
        let x = std.bits.pack32(std.binary.u32be(row, 0), std.binary.u32be(row, 4));
        let y = std.bits.pack32(std.binary.u32be(row, 8), std.binary.u32be(row, 12));
        let n = byte_at(row, 16);
        print(x);
        print(std.bits.high32(x));
        print(std.bits.low32(x));
        print(std.bits.and(x, y));
        print(std.bits.or(x, y));
        print(std.bits.xor(x, y));
        print(std.bits.not(x));
        print(std.bits.shl(x, n));
        print(std.bits.shr(x, n));
        print(std.bits.sar(x, n));
        print(std.bits.rotl(x, n));
        print(std.bits.rotr(x, n));
        print(std.bits.popcount(x));
        print(std.bits.leading_zeros(x));
        print(std.bits.trailing_zeros(x));
    }
}
'''


def signed(n):
    word = n & MASK
    return word if word < 2**63 else word - 2**64


def vectors():
    rng = random.Random(4301)
    data, result = bytearray(), bytearray()
    for n in range(64):
        for x in (0, 1, MASK, FIELD, 1 << 63, MASK >> 1, 1 << n, MASK ^ (1 << n),
                  FIELD << 32, 0xAA55AA55AA55AA55, *(rng.getrandbits(64) for _ in range(10))):
            y = rng.getrandbits(64)
            data.extend(struct.pack('>QQB', x, y, n))
            values = (x, x >> 32, x & FIELD, x & y, x | y, x ^ y, ~x, x << n, x >> n,
                      signed(x) >> n, (x << n) | (x >> (64 - n)), (x >> n) | (x << (64 - n)),
                      x.bit_count(), 64 - x.bit_length(), (x & -x).bit_length() - 1 if x else 64)
            result.extend(''.join(f'{signed(v)}\n' for v in values).encode('ascii'))
    return data, result


class BitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust bits ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        src = cls.root / 'main.sak'
        src.write_text(PROGRAM, encoding='utf-8')
        try:
            cls.app = compile_source_file(src)
        except CompileError as exc:
            raise AssertionError(exc.format()) from exc
        cls.data, cls.expected = vectors()

    def check(self, cmd, errors=True):
        run = subprocess.run(cmd, input=self.data, capture_output=True, timeout=40)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        self.assertEqual(run.stdout, bytes(self.expected))
        if errors:
            invalid = [(op, -1, n, b'bit count') for n in (-1, 64, 2**32, -(2**63))
                       for op in ('shl', 'shr', 'sar', 'rotl', 'rotr')]
            invalid.extend(('pack32', a, b, b'pack32 fields') for v in (-1, 2**32, 2**63 - 1)
                           for a, b in ((v, 0), (0, v)))
            for op, a, b, message in invalid:
                with self.subTest(op=op, left=a, right=b):
                    run = subprocess.run([*cmd, op, str(a), str(b)], capture_output=True, timeout=10)
                    self.assertEqual((run.returncode, run.stdout), (70, b''))
                    self.assertIn(message, run.stderr)

    def test_native_and_portable_counts(self):
        self.assertEqual(self.app.emit_header(), '')
        for i, header in enumerate(('', '#define SK_BITS_PORTABLE 1\n#define SK_GC_STRESS 1\n')):
            with self.subTest(portable=bool(i)):
                c, exe = self.root / f'check{i}.c', self.root / f'check{i}.exe'
                c.write_text(header + self.app.emit_c(), 'ascii')
                self.app.link(c, exe, 'native', ())
                self.check([exe], errors=i == 0)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasm_checks_before_narrowing(self):
        wasm = build_executable(self.app, self.root / 'bits.wasm', 'wasm32-wasi')
        self.check(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])
