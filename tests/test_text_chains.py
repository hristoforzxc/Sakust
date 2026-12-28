"""Concatenated String and Bytes expressions preserve order, ownership and errors."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


HERE = Path(__file__).resolve().parent
STRESS = '#define SK_GC_STRESS 1\n'
METER = ('#define _POSIX_C_SOURCE 200809L\n' + STRESS + (HERE / 'heap_meter.h').read_text('ascii')
         + '\n' + (HERE.parent / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
PROGRAM = '''
import std.result;
func note(n: Int) -> String {
    print(n);
    var line = "";
    for i in 0..8 { line = f"-{n}:{i}"; }
    return slice(line, 1, 2);
}
func step(n: Int) -> Result<String, String> {
    let value = note(n);
    if n == 0 { return ::Err(copy_text("stop")); }
    return ::Ok(value);
}
func render(n: Int) -> Result<String, String> {
    defer print("leaving " + str(n) + "!");
    return ::Ok(note(1) + "" + (step(n)? + ("" + f"/{note(3)}")) + "Ж" + str(-9));
}
func part(n: Int) -> Bytes {
    print(n);
    return slice(copy_bytes(bytes_from([66, 0, 255, 65])), 1, 4);
}
func index(n: Int) -> Int { print(n); return 4; }
func binary() -> Bytes {
    let blank = encode_utf8("");
    return (blank + part(4)) + (part(5) + blank) + (part(6) + blank + blank);
}
func main() {
    for n in [0, 2] {
        match render(n) { Ok(s) { print(s); } Err(s) { print(s); } }
    }
    let a = binary();
    let b = copy_bytes(a);
    let empty = encode_utf8("");
    defer write_stdout_bytes(empty + a + (b + empty));
    assert(len(a) == 9 && a == bytes_from([0,255,65,0,255,65,0,255,65]), "escaped");
    for i in 0..10 {
        let lo = slice(a, 0, i);
        let hi = slice(a, i, 9);
        for j in 0..10 {
            assert(lo + empty + hi == slice(b, 0, j) + (empty + slice(b, j, 9)), "split");
            assert(lo + (hi + empty) != b + slice(b, 0, 1), "longer");
        }
        for j in 0..9 { assert(byte_at(empty + lo + (hi + empty), j) == byte_at(b, j), "index"); }
    }
    assert(byte_at(part(7) + (empty + part(8)), index(9)) == 255, "order");
    assert(note(1) + note(2) + "" == "" + (note(1) + note(2)), "sides");
    assert(("" + "") + "" == "" + "", "blank");
    assert("x" + "" + "" < "" + "x" + "a" && "Ё" + "x" >= "" + "Ёx", "prefix");
    assert("" + "β" + "z" > "α" + "zz" && "α" + "z" <= "" + "α" + "z", "unicode");
    print(len(note(1) + f"{note(2)}" + (note(3) + "🧊")));
}
'''
EXPECTED = ('1\n0\nleaving 0!\nstop\n1\n2\n3\nleaving 2!\n12/3Ж-9\n4\n5\n6\n7\n8\n9\n'
            '1\n2\n1\n2\n1\n2\n3\n7\n').encode() + b'\0\xffA' * 6


class TextChainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust fragments ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, program):
        src = self.root / 'main.sak'
        src.write_text(program, encoding='utf-8')
        return compile_source_file(src)

    def run_program(self, program, flags=STRESS, status=0):
        unit = self.compile(program)
        src = self.root / 'chain.c'
        src.write_text(flags + unit.emit_c(), 'ascii')
        exe = src.with_suffix('.exe')
        unit.link(src, exe, 'native', ())
        run = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual(run.returncode, status, run.stderr)
        return run.stdout, run.stderr

    def test_nested_chains_lifetimes_binary_zeros_defer_and_propagation(self):
        self.assertEqual(self.run_program(PROGRAM), (EXPECTED, b''))

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_chains(self):
        wasm = build_executable(self.compile(PROGRAM), self.root / 'chain.wasm', 'wasm32-wasi')
        run = subprocess.run(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, EXPECTED, b''))

    def test_out_of_range_index_evaluates_all_operands_once(self):
        for index in (-1, 3):
            program = '''
                func mark(i: Int) -> Bytes { print(i); return encode_utf8("x"); }
                func position() -> Int { print(4); return INDEX; }
                func main() { print(byte_at(mark(1) + (mark(2) + mark(3)), position())); }
            '''.replace('INDEX', str(index))
            out, err = self.run_program(program, status=70)
            self.assertEqual(out, b'1\n2\n3\n4\n')
            self.assertIn(b'String byte index out of bounds', err)

    def test_long_chains_allocate_only_the_two_returned_buffers(self):
        # Each result needs one buffer. Reading, measuring and comparing
        # the same pieces must not allocate once per iteration or field.
        chain = ' + '.join(['piece'] * 24)
        program = '''
            func text(piece: String) -> String { return CHAIN; }
            func data(piece: Bytes) -> Bytes { return CHAIN; }
            func main() {
                let part = "BLOCK";
                let x = text(part);
                let y = data(encode_utf8(part));
                assert(len(x) == 24576 && len(y) == 24576, "size");
                for i in 0..512 {
                    let piece = part;
                    assert(len(CHAIN) == len(x), "text");
                    assert(byte_at(CHAIN, i * 47) == 113, "byte");
                    assert(CHAIN == x && CHAIN < x + "z", "compare");
                }
                for i in 0..512 {
                    let piece = encode_utf8(part);
                    assert(len(CHAIN) == len(y), "binary");
                    assert(byte_at(CHAIN, i * 47) == 113, "byte");
                    assert(y == CHAIN && y + piece != CHAIN, "compare");
                }
                print(byte_at(x, 24575) + byte_at(y, 24575));
            }
        '''.replace('BLOCK', 'q' * 1024).replace('CHAIN', chain)
        out, err = self.run_program(program, METER)
        self.assertEqual(out, b'226\n')
        usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', err)
        self.assertIsNotNone(usage, err)
        calls, requested, peak = map(int, usage.groups())
        self.assertLessEqual(calls, 4)
        self.assertLessEqual(requested, 50 * 1024)
        self.assertGreaterEqual(peak, 2 * 24576)
