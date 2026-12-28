"""Compare counted-loop proofs with the original checked operations."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file
from sakust.integer_ranges import INT


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')

PROGRAM = '''
import std.binary;
import std.fs;

func bounded() {
    var wide = 2;
    var left: I8 = 90;
    var flags: U8 = 15;
    for i in -12..12 {
        wide = i + wide;
        left = left - 5;
        flags = flags + 4;
        flags = flags + 6;
    }
    print(wide); print(left); print(flags);
    var bytes = 0;
    for j, value in "é🐈" { bytes = bytes + value; bytes = j + bytes; }
    print(bytes);
    var sum = 0;
    for item in array_filled(25, to_u8(7)) { sum = sum + to_int(item); }
    print(sum);
}
func chunks(path: String) {
    let handle = std.fs.open(path);
    defer std.fs.close(handle.value);
    let block = std.fs.read(handle.value, 256);
    let copy = block;
    let data = copy.value;
    let width = 4;
    var total = 0;
    var slots: U8 = 0;
    for pos, row in std.binary.records(data, width) {
        let x = std.binary.i32le(row, 0);
        if x == 0 { continue; }
        total = total + x;
        slots = slots + 3;
        if pos == 60 { break; }
    }
    print(total); print(slots);
}
func stdin_sum(seed: Int) {
    let chunk = try_read_chunk(128);
    var total = seed;
    for row in std.binary.records(chunk.value, 4) {
        total = total + std.binary.i32le(row, 0);
    }
    print(total);
}
func mark(n: Int) -> Int { print(n); return n; }
func guarded(seed: Int, stop: Int) {
    var total = seed;
    for j in 0..min(mark(32), 32) {
        defer print(f"done {j}");
        if j == stop { break; }
        total = total + min(max(mark(j), -3), 3);
        if j % 2 == 0 { continue; }
        total = total - 2;
    }
    print(total);
}
func small(seed: Int, sign: Int) {
    var result = to_i8(seed);
    for index in 0..20 {
        if sign < 0 { result = result - 3; } else { result = result + 2; }
    }
    print(result);
}
func nested(seed: Int) {
    var accumulator = seed;
    for j in 0..3 {
        for k in 0..24 { accumulator = accumulator + 1; }
        accumulator = accumulator - 1;
    }
    print(accumulator);
}
func repeated() {
    var tally: U8 = 0;
    var n = 0;
    while n < 3 {
        for index in 0..100 { tally = tally + 1; }
        print(tally);
        n = n + 1;
    }
}
func unsafe_cases(mode: String, seed: Int) {
    if mode == "replace" {
        var changed = 0;
        for i in 0..32 {
            if i == 1 { changed = seed; }
            changed = changed + 1;
        }
        print(changed);
    }
    if mode == "shadow" {
        var x = 0;
        for i in 0..32 {
            x = x + 1;
            if i == 3 { var x = seed; x = x + 1; print(x); }
        }
        print(x);
    }
    if mode == "before" {
        var a = 0;
        if seed > 0 { a = seed; }
        for i in 0..31 { a = a + 1; }
        print(a);
    }
    if mode == "prefix" {
        var p = seed;
        for i in 0..32 { p = p + 1; p = p - 1; }
        print(p);
    }
    if mode == "multiply" {
        var q = 1;
        for i in 0..32 { q = q * 4; q = q + 1; }
        print(q);
    }
    if mode == "many" {
        var v: U8 = 0;
        for i in 0..128 { v = v + 1; v = 1 + v; }
        print(v);
    }
    if mode == "mutable" {
        var block = try_read_chunk(1);
        block.value = bytes_from(array_filled(256, 1));
        var u: U8 = 0;
        for byte in block.value { u = u + 1; }
        print(u);
    }
    if mode == "aliases" {
        var xs = [1];
        let view = xs;
        for j in 0..255 { push(xs, j); }
        var count: U8 = 0;
        for item in view { count = count + 1; }
        print(count);
    }
    if mode == "wide" {
        var number = seed;
        for i in -9223372036854775808..9223372036854775807 {
            number = number + 2;
            break;
        }
        print(number);
    }
    if mode == "negate" {
        var z = seed;
        for i in 0..64 { z = z - (-9223372036854775808); }
        print(z);
    }
}
func main() {
    let mode = arg_at(0);
    if mode == "bounded" { bounded(); return; }
    if mode == "chunks" { chunks(arg_at(1)); return; }
    if mode == "repeat" { repeated(); return; }
    let seed = parse_int(arg_at(1));
    if mode == "guarded" { guarded(seed, parse_int(arg_at(2))); return; }
    if mode == "small" { small(seed, parse_int(arg_at(2))); return; }
    if mode == "stdin" { stdin_sum(seed); return; }
    if mode == "nested" { nested(seed); return; }
    unsafe_cases(mode, seed);
}
'''


class LoopRangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust counted loops ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        main = cls.folder / 'main.sak'
        main.write_text(PROGRAM, encoding='utf-8')
        cls.program = p = compile_source_file(main)
        cls.code = p.emit_c()
        with patch('sakust.codegen.proven_operations', return_value=set()):
            base = p.emit_c()
        for name, code in (('fast', cls.code), ('checked', base)):
            c = cls.folder / (name + '.c')
            c.write_text('#define SK_GC_STRESS 1\n' + code, 'ascii')
            p.link(c, c.with_suffix('.exe'), 'native', ())

    def compare(self, *args, data=b'', trap=None):
        def run(name):
            cmd = [self.folder / (name + '.exe'), *map(str, args)]
            r = subprocess.run(cmd, input=data, capture_output=True, timeout=15)
            return r.returncode, r.stdout, r.stderr
        result = run('checked')
        self.assertEqual(run('fast'), result, args)
        self.assertEqual(result[0], 70 if trap else 0, (args, result))
        if trap:
            self.assertIn(trap, result[2])
        return result[1]

    def test_proven_updates_and_guarded_paths(self):
        def body(name):
            return self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
        for name in ('bounded', 'chunks'):
            self.assertNotRegex(body(name), r'\bsk_(?:add|sub|to_i8|to_u8)\(')
        for name in ('stdin_sum', 'guarded'):
            self.assertIn('if (sk_v_total >=', body(name))
            self.assertIn('sk_add(', body(name))
        text = 'é🐈'.encode()
        self.assertEqual(self.compare('bounded'), f'-10\n-30\n255\n{sum(text) + 15}\n175\n'.encode())

    def test_fixed_records_short_reads_errors_and_maxima(self):
        file = self.folder / 'data.bin'
        for size in (0, 1, 2, 32, 60, 61, 63, 64, 65, 129):
            values = [(-2**31, 2**31 - 1, 0, 4)[i % 4] for i in range(size)]
            raw = struct.pack(f'<{size}i', *values)
            file.write_bytes(raw)
            taken = values[:61]
            want = f'{sum(taken)}\n{3 * (len(taken) - taken.count(0))}\n'.encode()
            self.assertEqual(self.compare('chunks', file), want)
            self.assertEqual(self.compare('stdin', 0, data=raw), f'{sum(values[:32])}\n'.encode())
        self.compare('stdin', INT[1], data=struct.pack('<i', 1), trap=b'addition overflow')
        self.compare('stdin', INT[0], data=struct.pack('<i', -1), trap=b'addition overflow')
        self.compare('stdin', INT[1], data=b'x', trap=b'incomplete binary record')

    def test_guards_preserve_order_cleanup_and_exact_overflow_points(self):
        for seed in (INT[0], -10, 0, INT[1] - 96, INT[1] - 95, INT[1] - 64):
            self.assertEqual(self.compare('guarded', seed, 0), b'32\ndone 0\n' + f'{seed}\n'.encode())
        for seed in (0, INT[1] - 64, INT[1] - 96, INT[0] + 1):
            out = self.compare('guarded', seed, 32)
            self.assertEqual(out.count(b'done '), 32)
            self.assertEqual(out.splitlines()[-1], str(seed + 58).encode())
        self.compare('guarded', INT[1], 31, trap=b'addition overflow')
        self.compare('guarded', INT[0], 31, trap=b'subtraction overflow')
        for seed, direction in ((-68, -1), (87, 1), (-128, 1), (127, -1)):
            self.compare('small', seed, direction)
        for seed, direction in ((-69, -1), (88, 1)):
            self.compare('small', seed, direction, trap=b'I8 value outside')

    def test_reassignment_shadowing_repeated_regions_and_prefixes(self):
        for mode in ('replace', 'shadow', 'before', 'prefix', 'wide'):
            with self.subTest(mode=mode):
                self.compare(mode, INT[1], trap=b'addition overflow')
        self.compare('multiply', 0, trap=b'multiplication overflow')
        self.compare('negate', 0, trap=b'subtraction overflow')
        self.compare('nested', INT[1] - 69, trap=b'addition overflow')
        self.assertEqual(self.compare('nested', INT[1] - 70), f'{INT[1] - 1}\n'.encode())
        for mode in ('many', 'repeat', 'aliases', 'mutable'):
            with self.subTest(mode=mode):
                self.compare(mode, 0, data=b'a', trap=b'U8 value outside')

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_static_fast_and_checked_fallback(self):
        module = build_executable(self.program, self.folder / 'loops.wasm', 'wasm32-wasi')
        for args in [('bounded',), ('guarded', 0, 24), ('guarded', INT[1], 0), ('small', -128, 1),
                     ('stdin', INT[0] + 5), ('nested', INT[1] - 70)]:
            data = struct.pack('<ii', -3, 6)
            cmd = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module, *map(str, args)]
            got = subprocess.check_output(cmd, cwd=self.folder, input=data, timeout=30)
            self.assertEqual(got, self.compare(*args, data=data))
