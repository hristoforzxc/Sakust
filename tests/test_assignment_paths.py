"""Mixed assignment paths preserve shared collection and struct value semantics."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
PROGRAM = '''
    import std.result;
    struct Leaf<T> { value: T; flag: Bool; }
    struct Row<T> { detail: Leaf<T>; values: Array<T>; }
    struct Table<T> { data: Map<String, Array<Row<T>>>; }
    enum Color { Red; Green; }
    func assign<T>(rows: Array<Row<T>>, n: Int, value: T) {
        rows[n].detail.value = value;
        rows[n].values[0] = value;
    }
    func index(log: Array<Int>, n: Int) -> Int {
        push(log, n);
        return 0;
    }
    func key(log: Array<Int>) -> String {
        push(log, 1);
        return join(["ab", "c"], "");
    }
    func grow(rows: Array<Row<String>>, log: Array<Int>) -> String {
        push(log, 3);
        for i in 0..50 { push(rows, rows[0]); }
        rows[0].detail.flag = true;
        rows[0].values[1] = "sibling";
        return join(["new", "text"], " ");
    }
    func rehash(rows: Map<String, Row<String>>, log: Array<Int>) -> String {
        push(log, 3);
        for i in 0..130 { rows[str(i)] = rows["abc"]; }
        rows["abc"].detail.flag = true;
        return "changed";
    }
    func detach(rows: Array<Row<String>>) -> String {
        rows[0].values = ["replacement"];
        return "saved";
    }
    func checked(rows: Array<Row<String>>, idx: String, text: String) -> Result<Int, String> {
        rows[std.result.integer(idx)?].detail.value = str(std.result.integer(text)?);
        return ::Ok(1);
    }
    func main() {
        let initial = Row<String> { detail: Leaf<String> { value: "before", flag: false }, values: ["a", "b"] };
        var rows = [initial];
        var table = Table<String> { data: {} };
        table.data["abc"] = rows;
        var log: Array<Int> = [];
        table.data[key(log)][index(log, 2)].detail.value = grow(rows, log);
        assert(len(log) == 3 && log[0] == 1 && log[1] == 2 && log[2] == 3, "evaluation order");
        assert(len(rows) == 51 && rows[0].detail.value == "new text", "array relocation");
        assert(rows[0].detail.flag && rows[0].values[1] == "sibling", "lost sibling update");
        assert(!initial.detail.flag && initial.detail.value == "before", "struct copy");
        assert(rows[1].detail.value == "before" && initial.values[1] == "sibling", "collection alias");
        table.data["abc"][0].values[0] = detach(rows);
        assert(rows[0].values[0] == "replacement" && initial.values[0] == "saved", "owner capture");
        assign(rows, 0, "ok");
        assert(table.data["abc"][0].detail.value == "ok" && rows[0].values[0] == "ok", "generic parameter");
        var map: Map<String, Row<String>> = {"abc": initial};
        clear(log);
        map[key(log)].detail.value = rehash(map, log);
        assert(len(log) == 2 && log[0] == 1 && log[1] == 3, "map order");
        assert(map["abc"].detail.value == "changed" && map["abc"].detail.flag, "map relocation");
        assert(!map["100"].detail.flag && map["100"].detail.value == "before", "other keys");
        var grid = [[1, 2], [3, 4]];
        grid[1][0] = 12;
        assert(grid[1][0] == 12, "grid");
        var matrix: Array<Map<Int, Color>> = [{}];
        matrix[0][9] = ::Red;
        matrix[0][9] = ::Green;
        match matrix[0][9] { Red { assert(false, "old"); } Green {} }
        var tiny = [Row<U8> { detail: Leaf<U8> { value: 0, flag: false }, values: [0] }];
        tiny[0].detail.value = 255;
        tiny[0].values[0] = 23;
        assert(tiny[0].detail.value == 255 && tiny[0].values[0] == 23, "narrow");
        for step in ["x", "0"] {
            match checked(rows, step, "bad") {
                Ok(n) { assert(false, "expected rejection"); }
                Err(message) { assert(rows[0].detail.value == "ok", "partial assignment"); }
            }
        }
        match checked(rows, "0", "981") {
            Ok(n) { print(rows[0].detail.value); }
            Err(message) { assert(false, message); }
        }
    }
'''


class AssignmentPathTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust paths ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, 'utf-8')
        return compile_source_file(path)

    def build(self, text):
        try:
            app = self.compile(text)
        except CompileError as error:
            self.fail(error.format())
        code = app.emit_c()
        unit, exe = self.root / 'paths.c', self.root / 'paths.exe'
        unit.write_text('#define SK_GC_STRESS 1\n' + code, 'ascii')
        app.link(unit, exe, 'native', ())
        return exe

    def test_single_use_record_helpers_avoid_nested_forced_expansions(self):
        source = '''
            struct Pair { first: Int; second: Int; }
            func pair(x: Int) -> Pair { return Pair { first: x, second: x + 1 }; }
            func next_pair(x: Int) -> Pair { return pair(x); }
            func twice(x: Int) -> Pair { return Pair { first: x, second: 2 * x }; }
            func recursive(x: Int) -> Pair {
                if x > 0 { return recursive(x - 1); }
                return Pair { first: 1, second: 2 };
            }
            func loops(x: Int) -> Pair {
                var a = 0;
                for i in 0..x { a = a + i; }
                return Pair { first: a, second: x };
            }
            func alloc(x: Int) -> Pair { return Pair { first: len(str(x)), second: x }; }
            func main() {
                for i in 0..5 {
                    print(next_pair(i).second + twice(i).first + twice(i).second +
                          recursive(i).first + loops(i).first + alloc(i).first);
                }
            }
        '''
        code = self.compile(source).emit_c()
        for name in ('pair', 'next_pair', 'twice', 'recursive', 'loops', 'alloc'):
            symbol = f'sk_fn_{len(name)}_{name}('
            decl = next(line for line in code.splitlines() if symbol in line)
            self.assertEqual(decl.startswith('SK_INLINE '), name == 'next_pair', decl)
        run = subprocess.run([self.build(source)], capture_output=True, timeout=10)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'3\n7\n12\n18\n25\n', b''))

    def test_indexed_member_load_takes_only_the_leaf_after_key_effects(self):
        source = '''
            struct Item { value: String; value2: Int; data: Array<Int>; }
            struct Row { id: Int; state: Item; bytes: Bytes; }
            func item(n: Int) -> Row {
                return Row { id: n, state: Item { value: join(["row-", str(n)], ""), value2: n, data: [n] },
                             bytes: encode_utf8(str(n)) };
            }
            func grow(a: Array<Row>) -> Int {
                print(1);
                for i in 1..100 { push(a, item(i)); }
                a[0].state.value = join(["new", "value"], "-");
                return 0;
            }
            func locate(m: Map<String, Row>) -> String {
                print(2);
                for i in 2..100 { m[str(i)] = item(i); }
                m["one"].state.value2 = 81;
                return join(["o", "ne"], "");
            }
            func erase(rows: Array<Row>, m: Map<String, Row>) -> Int {
                clear(rows); m["33"] = item(123); m["one"] = item(456);
                for i in 0..500 { let scratch = item(i); }
                return 7;
            }
            func check(s: String, v: Int, d: Array<Int>, b: Bytes, last: Int) {
                assert(s == "new-value" && v == 81 && d[0] == 99, "field snapshot");
                assert(b == encode_utf8("33") && last == 7, "byte snapshot");
            }
            func read(rows: Array<Row>, m: Map<String, Row>) {
                check(rows[grow(rows)].state.value, m[locate(m)].state.value2,
                      rows[99].state.data, m["33"].bytes, erase(rows, m));
            }
            func main() {
                var a = [item(0)];
                var m: Map<String, Row> = {"one": item(1)};
                read(a, m);
                if arg_count() > 0 {
                    if arg_at(0) == "map" { print(m["absent"].state.value); }
                    else { print(a[0].state.value); }
                }
            }
        '''
        body = self.compile(source).emit_c().split('sk_fn_4_read(')[2].split('\n}')[0]
        self.assertNotIn('sk_array_get(', body)
        self.assertNotIn('sk_map_get(', body)
        self.assertEqual(body.count('offsetof('), 4)
        self.assertIn('sk_f_state.sk_f_value', body)
        self.assertIn('sk_array_index(', body)
        self.assertIn('sk_map_index(', body)
        exe = self.build(source)
        for args, error in [([], b''), (['array'], b'Array index out of bounds'), (['map'], b'Map key not found')]:
            with self.subTest(args=args):
                run = subprocess.run([exe, *args], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70 if error else 0, b'1\n2\n'), run.stderr)
                if error:
                    self.assertIn(error, run.stderr)
                else:
                    self.assertFalse(run.stderr)

    def test_native_aliases_generics_order_gc_and_propagation(self):
        run = subprocess.run([self.build(PROGRAM)], capture_output=True, timeout=10)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'981\n', b''))

    @unittest.skipUnless(ZIG and NODE, 'need Zig and Node for WASI')
    def test_wasm32_member_offsets_and_map_keys(self):
        app = build_executable(self.compile(PROGRAM), self.root / 'paths.wasm', 'wasm32-wasi')
        run = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'981\n', b''))

    def test_bounds_and_missing_keys_after_rhs(self):
        app = self.build('''
            struct Row { value: Int; }
            func clear_first(rows: Array<Row>) -> Int { clear(rows); print(1); return 33; }
            func rhs() -> Int { print(2); return 9; }
            func main() {
                var a = [Row { value: 1 }];
                var m: Map<Int, Row> = {};
                var pairs = [a];
                let op = arg_at(0);
                if op == "missing" { m[7].value = rhs(); }
                if op == "outer" { pairs[5][0].value = rhs(); }
                if op == "negative" { a[-1].value = rhs(); }
                if op == "shrink" { a[0].value = clear_first(a); }
            }
        ''')
        for name, expected in [('missing', b'2\n'), ('negative', b'2\n'), ('outer', b''), ('shrink', b'1\n')]:
            with self.subTest(name=name):
                run = subprocess.run([app, name], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70, expected), run.stderr)
                self.assertIn(b'Map key not found' if name == 'missing' else b'Array index out of bounds', run.stderr)

    def test_rejects_read_only_roots_invalid_paths_and_hidden_fields(self):
        prelude = '''
            struct Row { value: Int; bytes: Array<U8>; }
            func row() -> Row { return Row { value: 0, bytes: [0] }; }
        '''
        for code, reason in [
            ('let a = [row()]; a[0].value = 2;', 'immutable'),
            ('let r = row(); r.bytes[0] = 2;', 'immutable'),
            ('var a = [row()]; for item in a { item.bytes[0] = 3; }', 'immutable'),
            ('row().value = 21;', 'start with a variable'),
            ('var a = [row()]; a[0].missing = 2;', 'unknown field'),
            ('var a = [row()]; a[0].bytes[0] = 256;', 'U8'),
            ('var a = [row()]; a["bad"].bytes[0] = 7;', 'Int'),
            ('var a = [row()]; a[0].value[0] = 2;', 'indexing requires'),
            ('var a = [row()]; a[0].value = "2";', 'Int'),
            ('var a = [row()]; a[0].bytes[true] = 2;', 'Int'),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(CompileError, reason):
                self.compile(prelude + 'func main() {' + code + '}')
        (self.root / 'hidden.sak').write_text('''
            struct Inner { n: Int; }
            pub struct Outer { inner: Inner; }
            pub func make() -> Outer { return Outer { inner: Inner { n: 0 } }; }
        ''', 'utf-8')
        with self.assertRaisesRegex(CompileError, 'private'):
            self.compile('import hidden; func main() { var a = [hidden.make()]; a[0].inner.n = 2; }')
