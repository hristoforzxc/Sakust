"""Range copies, overlap, static checks and references held only by the destination."""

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
SOURCE = '''
struct Entry { name: String; payload: Array<U8>; }
func shift<T>(data: Array<T>) {
    copy_into(data, 1, data, 0, len(data) - 1);
}
func advance(trace: Array<Int>, value: Int) -> Int {
    push(trace, value);
    return value;
}
func get_source(trace: Array<Int>) -> Array<Int> {
    push(trace, 57);
    return [13, 15, 17];
}
func keep(rows: Array<Entry>) {
    var conn: Array<U8> = [7, 0, 9];
    var a = [Entry { name: copy_text("stored"), payload: conn }];
    copy_into(rows, 1, a, 0, 1);
    clear(a);
    conn[0] = 13;
}
func deferred(data: Array<U8>) {
    defer copy_into(data, 1, encode_utf8("X!Y"), 1, 1);
    data[0] = 42;
}
func main() {
    var b: Array<U8> = [0, 1, 2, 3, 4, 5];
    let alias = b;
    copy_into(b, 1, alias, 0, 5);
    assert(bytes_from(b) == bytes_from([0, 0, 1, 2, 3, 4]), "right");
    copy_into(b, 0, b, 1, 5);
    assert(bytes_from(b) == bytes_from([0, 1, 2, 3, 4, 4]), "left");
    copy_into(b, 2, b, 2, 4);
    copy_into(b, 6, b, 6, 0);
    copy_into(b, 6, encode_utf8(""), 0, 0);
    var empty: Array<U8> = [];
    copy_into(empty, 0, [], 0, 0);
    copy_into(empty, 0, encode_utf8(""), 0, 0);
    copy_into(b, 2, [9, 255], 0, 2);
    let saved = bytes_from(b);
    copy_into(b, 3, slice(saved, 1, 5), 1, 3);
    deferred(b);
    assert(bytes_from(b) == bytes_from([42, 33, 9, 9, 255, 4]), "bytes");
    assert(saved == bytes_from([0, 1, 9, 255, 4, 4]), "immutable");
    var dest = [0, 0, 0];
    var log: Array<Int> = [];
    copy_into(dest, advance(log, 1), get_source(log), advance(log, 0), advance(log, 2));
    assert(len(log) == 4 && log[0] == 1 && log[1] == 57 && log[2] == 0 && log[3] == 2, "order");
    assert(dest[0] == 0 && dest[1] == 13 && dest[2] == 15, "typed");
    var rows = array_filled(3, Entry { name: "empty", payload: [] });
    keep(rows);
    shift(rows);
    for i in 0..5000 { let v = copy_text("warm"); }
    assert(rows[2].name == "stored" && rows[2].payload[0] == 13, "references");
    assert(rows[1].name == "empty", "value");
    write_stdout_bytes(take_bytes(b));
}
'''
EXPECTED = bytes([42, 33, 9, 9, 255, 4])


class CopyIntoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust copy ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.exe = self.folder / 'run.exe'

    def compile(self, source):
        p = self.folder / 'main.sak'
        p.write_text(source, 'utf-8')
        return compile_source_file(p)

    def test_native_overlaps_generic_elements_and_gc(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        app = self.compile(SOURCE)
        c = self.folder / 'meter.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n#define HEAP_LIMIT 8192\n' +
                     meter + '\n' + app.emit_c(), 'ascii')
        app.link(c, self.exe, 'native', ())
        proc = subprocess.run([self.exe], capture_output=True, timeout=15)
        self.assertEqual((proc.returncode, proc.stdout), (0, EXPECTED), proc.stderr)
        self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_bounds_including_unrepresentable_ends(self):
        app = self.compile('''
            func main() {
                var a: Array<U8> = [1, 2];
                let x = parse_int(arg_at(1));
                let y = parse_int(arg_at(2));
                let n = parse_int(arg_at(3));
                if arg_at(0) == "a" { copy_into(a, x, a, y, n); }
                else { copy_into(a, x, encode_utf8("ab"), y, n); }
                print("unexpected");
            }
        ''')
        for target in self.targets(app):
            for mode in ('a', 'b'):
                for pos in [(-1, 0, 0), (0, -1, 0), (0, 0, -1), (3, 2, 0), (2, 3, 0), (1, 0, 2), (0, 1, 2),
                            (2**32, 0, 0), (0, 2**32, 0), (0, 0, 2**32), (1, 1, 2**63 - 1)]:
                    with self.subTest(target=target, mode=mode, position=pos):
                        p = subprocess.run([*target, mode, *map(str, pos)], capture_output=True, cwd=self.folder,
                                           timeout=10)
                        self.assertEqual((p.returncode, p.stdout), (70, b''), p.stderr)
                        self.assertIn(b'copy range out of bounds', p.stderr)

    def targets(self, app):
        yield [build_executable(app, self.exe)]
        if NODE and ZIG:
            wasm = build_executable(app, self.folder / 'copy.wasm', 'wasm32-wasi')
            yield [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]

    @unittest.skipUnless(NODE and ZIG, 'requires Node and Zig')
    def test_wasi_overlaps_and_shallow_copy(self):
        wasm = build_executable(self.compile(SOURCE), self.folder / 'copy.wasm', 'wasm32-wasi')
        p = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], capture_output=True, timeout=15)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, EXPECTED, b''))

    def test_disallow_incompatible_types_and_temporary_destination(self):
        for line, reason in [
            ('copy_into();', 'expects 5'),
            ('copy_into([1], 0, [1], 0, 1);', 'requires an array variable'),
            ('let a = [1]; copy_into(a, 0, a, 0, 1);', 'requires a mutable array variable'),
            ('var a = [1]; copy_into(a, 0, encode_utf8("x"), 0, 1);', 'expected Array<Int>'),
            ('var a: Array<I8> = [1]; copy_into(a, 0, encode_utf8("x"), 0, 1);', 'expected Array<I8>'),
            ('var a: Array<U8> = [0]; copy_into(a, 0, "x", 0, 1);', 'expected Array<U8>'),
            ('var a: Array<U8> = [0]; let b = [1]; copy_into(a, 0, b, 0, 1);', 'expected Array<U8>'),
            ('var a = [1]; copy_into(a, false, a, 0, 1);', 'expected Int'),
            ('var a = [1]; copy_into(a, 0, a, false, 1);', 'expected Int'),
            ('var a = [1]; copy_into(a, 0, a, 0, false);', 'expected Int'),
        ]:
            with self.subTest(line=line), self.assertRaisesRegex(CompileError, reason):
                self.compile('func main() {' + line + '}')

    def test_parallel_local_buffers(self):
        app = self.compile('''
            func worker(source: Bytes) -> Bytes {
                var dest: Array<U8> = array_filled(len(source) + 1, 33);
                copy_into(dest, 0, source, 0, len(source));
                return take_bytes(dest);
            }
            func main() {
                let output = parallel_map([encode_utf8("one"), encode_utf8("two")], 2, worker);
                for data in output { write_stdout_bytes(data); }
            }
        ''')
        p = subprocess.run([build_executable(app, self.exe)], capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'one!two!', b''))
