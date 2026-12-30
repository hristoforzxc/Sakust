"""Immediate calls may borrow stack owners, never replace their snapshot semantics."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file


ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
PROGRAM = '''
    struct Payload { text: String; }
    struct Row { id: Int; value: Payload; }
    enum Envelope { Text(String); Empty; }
    func large(code: U8) -> String {
        var data: Array<U8> = array_filled(65536, code);
        return decode_utf8(take_bytes(data));
    }
    func refill(rows: Array<Row>) -> Int {
        clear(rows);
        for n in 0..5 { push(rows, Row { id: n, value: Payload { text: large(88) } }); }
        return 5;
    }
    func expect(bytes: Bytes, count: Int, expected: Int) {
        let scratch = large(90);
        assert(len(scratch) == 65536 && count == 5 && len(bytes) == 3, "shape");
        for b in bytes { assert(b == expected, "stale bytes"); }
    }
    func relay(s: String, items: Array<Row>, code: Int) {
        expect(slice(encode_utf8(slice(s, 1, 6)), 1, 4), refill(items), code);
    }
    func make() -> Row { return Row { id: 1, value: Payload { text: large(65) } }; }
    func identity<T>(value: T) -> T { return value; }
    func main() {
        var rows = [make()];
        let alias = rows;
        expect(slice(encode_utf8(alias[0].value.text), 200, 203), refill(rows), 65);
        rows[0] = make();
        let row = rows[0];
        expect(encode_utf8(slice(row.value.text, 30, 33)), refill(rows), 65);
        relay(identity(row.value.text), rows, 65);
        var table: Map<Int, Row> = {1: make()};
        let fallback = Row { id: 99, value: Payload { text: "fallback" } };
        let hit = get_or(table, 1, fallback);
        assert(hit.id == 1 && fallback.id == 99, "fallback was overwritten");
        var data = large(66);
        {
            defer relay(data, rows, 66);
            data = large(67);
            { let data = large(68); relay(data, rows, 68); }
            relay(data, rows, 67);
        }
        let retained = Envelope::Text(large(69));
        match retained { Text(s) { relay(s, rows, 69); } Empty { assert(false, "tag"); } }
        let suffix = copy_text("!");
        let joined = array_map(["a", "b"], s => identity(copy_text(s + suffix)));
        assert(joined[0] == "a!" && joined[1] == "b!", "capture");
        print("ok");
    }
'''


class CallRootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust call roots ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, text):
        source = self.root / 'calls.sak'
        source.write_text(text, 'utf-8')
        return compile_source_file(source)

    def run_program(self, text, *, wasm=False):
        app = self.compile(text)
        unit = self.root / 'calls.c'
        unit.write_text('#define SK_GC_STRESS 1\n' + app.emit_c(), 'ascii')
        exe = self.root / ('calls.wasm' if wasm else 'calls.exe')
        app.link(unit, exe, 'wasm32-wasi' if wasm else 'native', ())
        cmd = [NODE, '--no-warnings', Path(__file__).with_name('wasi.cjs'), exe] if wasm else [exe]
        run = subprocess.run(cmd, timeout=20, capture_output=True)
        return run.returncode, run.stdout, run.stderr

    def test_nested_argument_aliases_deferred_snapshots_and_lambda_slots(self):
        self.assertEqual(self.run_program(PROGRAM), (0, b'ok\n', b''))

    @unittest.skipUnless(ZIG and NODE, 'need Zig and Node for WASI')
    def test_arguments_under_collection_wasm32(self):
        self.assertEqual(self.run_program(PROGRAM, wasm=True), (0, b'ok\n', b''))

    def test_discarded_expressions_and_deferred_pops_keep_all_effects_once(self):
        program = '''
            struct Item { value: String; }
            func log(n: Int) -> Int { print(n); return n; }
            func main() {
                var items = [Item { value: "one" }, Item { value: "two" }, Item { value: "three" }];
                {
                    pop(items);
                    defer pop(items);
                    log(len(items));
                    42;
                    items[0].value;
                }
                print(pop(items).value);
            }
        '''
        code = self.compile(program).emit_c()
        self.assertNotRegex(code, r'(?m)^ +sk_tmp_[0-9]+;$')
        self.assertEqual(self.run_program(program), (0, b'2\none\n', b''))

    def test_discarding_a_checked_expression_still_traps(self):
        code, out, err = self.run_program('func main() { var values = [1]; values[2]; }')
        self.assertEqual((code, out), (70, b''))
        self.assertIn(b'out of bounds', err)

    def test_failing_borrow_is_evaluated_before_the_next_argument(self):
        code, out, err = self.run_program('''
            func log(n: Int) -> Int { print(n); return n; }
            func take(a: String, b: Int) { print(a); print(b); }
            func main() {
                let s = copy_text("abc");
                take(slice(s, log(1), log(9)), log(3));
            }
        ''')
        self.assertEqual((code, out), (70, b'1\n9\n'))
        self.assertIn(b'String slice out of bounds', err)

    def test_only_stable_direct_arguments_reuse_their_roots(self):
        code = self.compile('''
            func hold(a: Bytes, b: String) -> Int { return len(copy_bytes(a)) + len(b); }
            func views(s: String) -> Int { return hold(slice(encode_utf8(s), 0, 1), s); }
            func element(ss: Array<String>) -> Int { return hold(encode_utf8(ss[0]), ss[1]); }
            func main() { print(views("xy") + element(["x", "yz"])); }
        ''').emit_c()
        for name, count in [('views', 0), ('element', 2)]:
            body = code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertEqual(body.count('const sk_root sk_tmp_'), count, body)

    def test_guard_in_loop_delegates_to_one_polling_target(self):
        source = '''
            func slow(x: Int) -> Int { return len(copy_text(str(x))); }
            func guard(x: Int) -> Int { if x < 2 { return 0; } return slow(x); }
            func local(x: Int) -> Int { let s = str(x); return slow(len(s)); }
            func cycle(x: Int) -> Int { if x == 0 { return 0; } return again(x - 1); }
            func again(x: Int) -> Int { let n = str(x); return cycle(x); }
            func main() {
                for i in 0..4 { print(guard(i) + local(i) + cycle(i)); }
            }
        '''
        code = self.compile(source).emit_c()
        for name in ('slow', 'guard', 'local', 'cycle', 'again', 'main'):
            symbol = f'sk_fn_{len(name)}_{name}('
            decl = next(line for line in code.splitlines() if symbol in line)
            self.assertEqual(decl.startswith('SK_INLINE '), name == 'guard', decl)
            body = next(part for part in code.split(symbol)[1:] if part.split('\n')[0].endswith(' {'))
            self.assertEqual('sk_gc_poll(' in body.split('\n}')[0], name != 'guard')
        self.assertEqual(self.run_program(source), (0, b'1\n1\n2\n2\n', b''))

    def test_record_guard_preserves_owned_views_and_recursive_entry_polls(self):
        source = '''
            struct Frame { payload: Bytes; ready: Bool; }
            func refresh(rows: Array<Frame>, value: Bytes) -> Frame {
                clear(rows);
                for i in 0..10 { push(rows, Frame { payload: copy_bytes(encode_utf8(str(i))), ready: false }); }
                return Frame { payload: copy_bytes(value), ready: true };
            }
            func open_row(rows: Array<Frame>) -> Bool { return rows[0].ready && len(rows[0].payload) > 0; }
            func guard(rows: Array<Frame>) -> Frame {
                let item = rows[0];
                if open_row(rows) { return item; }
                return refresh(rows, slice(item.payload, 1, len(item.payload)));
            }
            func local(rows: Array<Frame>) -> Frame {
                let data = copy_bytes(rows[0].payload);
                return refresh(rows, data);
            }
            func recurse(n: Int) -> Frame {
                if n == 0 { return Frame { payload: encode_utf8("end"), ready: true }; }
                return other(n - 1);
            }
            func other(n: Int) -> Frame { let seed = str(n); return recurse(n); }
            func main() {
                var rows: Array<Frame> = [];
                for i in 0..5 {
                    clear(rows);
                    push(rows, Frame { payload: encode_utf8(copy_text("hello")), ready: i == 2 });
                    let item = guard(rows);
                    let later = local(rows);
                    assert(item.ready && later.ready && recurse(i).ready, "ready");
                    print(decode_utf8(item.payload));
                }
            }
        '''
        code = self.compile(source).emit_c()
        for name in ('guard', 'open_row', 'refresh', 'local', 'recurse', 'other'):
            symbol = f'sk_fn_{len(name)}_{name}('
            decl = next(line for line in code.splitlines() if symbol in line)
            self.assertEqual(decl.startswith('SK_INLINE '), name in ('guard', 'open_row'), decl)
            fn = next(part for part in code.split(symbol)[1:] if part.split('\n')[0].endswith(' {'))
            self.assertEqual('sk_gc_poll(' in fn.split('\n}')[0], name not in ('guard', 'open_row'))
        expected = (0, b'ello\nello\nhello\nello\nello\n', b'')
        self.assertEqual(self.run_program(source), expected)
        if ZIG and NODE:
            self.assertEqual(self.run_program(source, wasm=True), expected)
