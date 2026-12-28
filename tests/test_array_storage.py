"""Only private arrays with stable storage may reuse a data pointer."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file


PROGRAM = '''
import std.binary;

struct Pair { first: I16; second: U32; }
struct Holder { rows: Array<Int>; }
func relocate(rows: Array<Int>) -> Int {
    reserve(rows, 3000);
    rows[0] = rows[0] + 2;
    return rows[0];
}
func fixed(n: Int) {
    var pairs = array_filled(n, Pair { first: -1, second: 5 });
    for i in 0..n {
        let p = pairs[i];
        pairs[i] = Pair { second: p.second + 3, first: p.first - 1 };
    }
    var total = 0;
    for k, p in pairs { total = total + to_int(p.second) + to_int(pairs[k].first); }
    print(total);
    var texts = [copy_text("one"), copy_text("two"), copy_text("three")];
    for k in 0..len(texts) {
        texts[k] = copy_text(texts[k] + "!");
        let cap = array_map([0, 1], x => texts[k] + str(x));
        print(cap[1]);
    }
    var bytes = byte_array(encode_utf8("AABB"));
    copy_into(bytes, 0, bytes, 2, 2);
    for index, item in bytes { bytes[index] = item + 1; }
    print(decode_utf8(bytes_from(bytes)));
    let rows = std.binary.records(encode_utf8("abcdeftgh"), 3);
    var seen: U8 = 0;
    for r in rows { seen = seen + 85; }
    print(seen);
}
func moved() {
    var direct = [1];
    for j in 0..5 { push(direct, j); direct[0] = direct[0] + 1; }
    print(direct[0]);
    var late = [3];
    for j in 0..2 { defer reserve(late, 1000); late[0] = late[0] + 1; }
    print(late[0]);
    var alias = [10];
    var other = alias;
    for j in 0..3 { reserve(other, 1000); alias[0] = alias[0] + 1; }
    print(other[0]);
    var call = [11];
    for j in 0..5 { call[0] = relocate(call) + call[0]; }
    print(call[0]);
    var nested = [2];
    let holder = Holder { rows: nested };
    for j in 0..5 { nested[0] = relocate(holder.rows); }
    print(nested[0]);
    var captured = [5];
    for j in 0..3 {
        let answers = array_map([1, 2], x => relocate(captured) + x);
        captured[0] = answers[0] + captured[0];
    }
    print(captured[0]);
    var detached: Array<U8> = [66];
    for j in 0..3 { let data = take_bytes(detached); push(detached, to_u8(byte_at(data, 0) + 1)); }
    print(detached[0]);
    var rebound = [0];
    for j in 0..5 { rebound = [rebound[0] + 1]; print(rebound[0]); }
    var hidden = [2];
    for j in 0..2 { var hidden = [hidden[0] + j]; print(hidden[0]); }
}
func main() { fixed(parse_int(arg_at(0))); moved(); }
'''


class ArrayStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust stable arrays ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        src = cls.root / 'main.sak'
        src.write_text(PROGRAM, 'utf-8')
        cls.program = p = compile_source_file(src)
        with patch('sakust.codegen.proven_operations', return_value=set()):
            slow = p.emit_c()
        cls.c = p.emit_c()
        for name, code in (('fast', cls.c), ('checked', slow)):
            path = cls.root / (name + '.c')
            path.write_text('#define SK_GC_STRESS 1\n' + code, 'ascii')
            p.link(path, path.with_suffix('.exe'), 'native', ())

    def test_private_allocations_only(self):
        body = self.c.split('sk_fn_5_fixed(')[2].split('\n}')[0]
        for name in ['pairs', 'texts', 'bytes', 'rows']:
            self.assertEqual(body.count(f'*const sk_storage_{name} = '), 1)
            self.assertIn(f'sk_storage_{name} + ', body)
        self.assertIn('sk_to_u8(', body)  # Unknown byte plus one still needs a check.
        self.assertNotIn('sk_to_u8(', body.split('sk_v_seen = ', 1)[1])
        self.assertNotIn('sk_storage_', self.c.split('sk_fn_5_moved(')[2].split('\n}')[0])

    def test_aliased_and_private_arrays_survive_gc(self):
        for n in (0, 1, 16, 17, 513):
            reference = subprocess.check_output([self.root / 'checked.exe', str(n)], timeout=25)
            got = subprocess.check_output([self.root / 'fast.exe', str(n)], timeout=25)
            self.assertEqual(got, reference)
            self.assertTrue(got.startswith(f'{n * 6}\none!1\ntwo!1\nthree!1\nCCCC\n255\n'.encode()))

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi(self):
        wasm = build_executable(self.program, self.root / 'arrays.wasm', 'wasm32-wasi')
        command = ['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm, '33']
        self.assertEqual(subprocess.check_output(command, timeout=25),
                         subprocess.check_output([self.root / 'checked.exe', '33'], timeout=25))
