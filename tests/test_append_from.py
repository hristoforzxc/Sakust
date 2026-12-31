"""Grow an array from a range, including aliases and compact backing storage."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
PROGRAM = '''
struct Entry { name: String; data: Array<U8>; }
func duplicate<T>(dest: Array<T>, start: Int) {
    append_from(dest, dest, start, len(dest) - start);
}
func stage(rows: Array<Entry>) {
    var payload: Array<U8> = [42, 0];
    var src = [Entry { name: copy_text("live"), data: payload }];
    append_from(rows, src, 0, 1);
    clear(src);
    payload[0] = 255;
}
func hold(a: Array<U8>) {
    defer append_from(a, slice(encode_utf8(copy_text("@xy!")), 1, 3), 0, 2);
    push(a, 42);
}
func capture(trace: Array<Int>) -> Array<Int> { push(trace, 31); return [13, 15, 17]; }
func step(trace: Array<Int>, x: Int) -> Int { push(trace, x); return x; }
func main() {
    var empty: Array<U8> = [];
    append_from(empty, [], 0, 0);
    append_from(empty, encode_utf8(""), 0, 0);
    assert(len(empty) == 0, "empty");
    append_from(empty, [5, 0, 255, 7], 1, 2);
    let alias = empty;
    append_from(empty, alias, 0, 2);
    let snap = take_bytes(empty);
    assert(len(alias) == 0, "detached");
    reserve(empty, 9);
    append_from(empty, snap, 0, 3);
    duplicate(empty, 1);
    append_from(empty, snap, 4, 0);
    append_from(empty, alias, len(alias), 0);
    hold(empty);
    assert(snap == bytes_from([0, 255, 0, 255]), "immutable");
    assert(len(alias) == 8, "alias");
    var small = [7, 11, 19];
    append_from(small, small, 1, 2);
    assert(small[3] == 11 && small[4] == 19, "compact");
    for i in 0..5 {
        append_from(small, small, 0, len(small));
        small[0] += 1;
        assert(small[0] == 8 + i && small[len(small) - 1] == 19, "moved");
    }
    assert(len(small) == 160, "growth");
    var dest: Array<Int> = [];
    var trace: Array<Int> = [];
    append_from(dest, capture(trace), step(trace, 1), step(trace, 2));
    assert(len(trace) == 3 && trace[0] == 31 && trace[1] == 1 && trace[2] == 2, "order");
    assert(len(dest) == 2 && dest[0] == 15 && dest[1] == 17, "source");
    var rows: Array<Entry> = [];
    stage(rows);
    duplicate(rows, 0);
    for i in 0..2000 { let tmp = copy_text("transient"); }
    assert(rows[1].name == "live" && rows[1].data[0] == 255, "traced elements");
    write_stdout_bytes(take_bytes(empty));
}
'''
EXPECTED = bytes([0, 255, 0, 255, 0, 42, 120, 121])


class AppendFromTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust append ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.exe = self.folder / 'run.exe'

    def compile(self, source):
        path = self.folder / 'main.sak'
        path.write_text(source, 'utf-8')
        return compile_source_file(path)

    def test_alias_growth_gc_and_traced_elements(self):
        app = self.compile(PROGRAM)
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        c = self.folder / 'meter.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n#define HEAP_LIMIT 8192\n' +
                     meter + '\n' + app.emit_c(), 'ascii')
        app.link(c, self.exe, 'native', ())
        proc = subprocess.run([self.exe], capture_output=True, timeout=15)
        self.assertEqual((proc.returncode, proc.stdout), (0, EXPECTED), proc.stderr)
        self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')

    @unittest.skipUnless(NODE and ZIG, 'requires Node and Zig')
    def test_wasi_append_from(self):
        wasm = build_executable(self.compile(PROGRAM), self.folder / 'app.wasm', 'wasm32-wasi')
        proc = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], capture_output=True, timeout=15)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, EXPECTED, b''))

    def test_invalid_ranges_before_narrowing(self):
        app = self.compile('''
            func main() {
                var a: Array<U8> = [1, 2];
                let start = parse_int(arg_at(1));
                let n = parse_int(arg_at(2));
                if arg_at(0) == "a" { append_from(a, a, start, n); }
                else { append_from(a, encode_utf8("xy"), start, n); }
                print("unexpected");
            }
        ''')
        commands = [[build_executable(app, self.exe)]]
        if NODE and ZIG:
            wasm = build_executable(app, self.folder / 'bad.wasm', 'wasm32-wasi')
            commands.append([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])
        for cmd in commands:
            for mode in ('a', 'b'):
                for start, n in ((-1, 0), (0, -1), (3, 0), (1, 2), (2**32, 0), (0, 2**32), (1, 2**63 - 1)):
                    with self.subTest(cmd=cmd, mode=mode, start=start, n=n):
                        p = subprocess.run([*cmd, mode, str(start), str(n)], cwd=self.folder,
                                           capture_output=True, timeout=12)
                        self.assertEqual((p.returncode, p.stdout), (70, b''), p.stderr)
                        self.assertIn(b'append range out of bounds', p.stderr)

    def test_static_checks(self):
        cases = [('append_from();', 'expects 4'),
                 ('append_from([1], [1], 0, 1);', 'requires an array variable'),
                 ('let a = [1]; append_from(a, a, 0, 1);', 'requires a mutable array variable'),
                 ('var a = [1]; append_from(a, encode_utf8("x"), 0, 1);', 'expected Array<Int>'),
                 ('var a: Array<I8> = [1]; append_from(a, encode_utf8("x"), 0, 1);', 'expected Array<I8>'),
                 ('var a: Array<U8> = []; append_from(a, "x", 0, 1);', 'expected Array<U8>'),
                 ('var a: Array<U8> = []; let b = [1]; append_from(a, b, 0, 1);', 'expected Array<U8>'),
                 ('var a = [1]; append_from(a, a, true, 1);', 'expected Int'),
                 ('var a = [1]; append_from(a, a, 0, false);', 'expected Int')]
        for line, reason in cases:
            with self.subTest(line=line), self.assertRaisesRegex(CompileError, reason):
                self.compile('func main() {' + line + '}')

    def test_parallel_local_buffers(self):
        app = self.compile('''
            func duplicate(src: Bytes) -> Bytes {
                var buf: Array<U8> = [];
                append_from(buf, src, 0, len(src));
                append_from(buf, buf, 0, len(buf));
                return take_bytes(buf);
            }
            func main() {
                let result = parallel_map([encode_utf8("one"), encode_utf8("two")], 2, duplicate);
                for data in result { write_stdout_bytes(data); }
            }
        ''')
        p = subprocess.run([build_executable(app, self.exe)], capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'oneonetwotwo', b''))
