import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


class CollectionTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def compile(self, program):
        source = self.root / 'main.sak'
        source.write_text(program, encoding='utf-8')
        return compile_source_file(source)

    def build(self, program):
        return build_executable(self.compile(program), self.root / 'main.exe')

    def output(self, exe, *args):
        result = subprocess.run([exe, *args], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode('utf-8')

    def test_small_array_records_preserve_padding_fields_snapshot_and_index_effects(self):
        code = '''
            struct Row<T> { enabled: Bool; cost: T; left: Int; seen: Bool; }
            func once() -> Int { print("index"); return parse_int(arg_at(0)); }
            func main() {
                var rows = [Row<Float> {enabled: true, cost: 1.25, left: -8, seen: false}];
                let saved = rows[once()];
                rows[0] = Row<Float> {enabled: false, cost: 2.5, left: 3, seen: true};
                print(saved.enabled); print(saved.cost); print(saved.left); print(saved.seen);
                print(rows[0].cost);
            }
        '''
        app = self.compile(code)
        self.assertIn('offsetof(', app.emit_c())
        exe = build_executable(app, self.root / 'main.exe')
        self.assertEqual(self.output(exe, '0'), 'index\ntrue\n1.25\n-8\nfalse\n2.5\n')
        for i in ('-1', '1', '9223372036854775807'):
            p = subprocess.run([exe, i], capture_output=True, timeout=10)
            self.assertEqual((p.returncode, p.stdout), (70, b'index\n'))
            self.assertIn(b'out of bounds', p.stderr)

    def test_record_write_computes_the_offset_after_rhs_resize_and_checks_the_new_bounds(self):
        program = """
            struct Row { n: Int; flag: Bool; }
            func index() -> Int { print("index"); return parse_int(arg_at(0)); }
            func grow(data: Array<Row>) -> Row {
                print("value");
                var items = data;
                for i in 0..100 { push(items, Row {n: i, flag: false}); }
                return Row {n: 1234, flag: true};
            }
            func main() {
                var a: Array<Row> = [];
                a[index()] = grow(a);
                print(a[99].flag);
                print(a[99].n);
                print(a[0].n);
            }
        """
        app = self.compile(program)
        self.assertRegex(app.emit_c(), r'memcpy\(sk_tmp_\d+ \+ offsetof\(')
        exe = build_executable(app, self.root / 'update.exe')
        self.assertEqual(self.output(exe, '99'), 'index\nvalue\ntrue\n1234\n0\n')
        for bad in ['-1', '100', '9223372036854775807']:
            p = subprocess.run([exe, bad], capture_output=True, timeout=10)
            self.assertEqual((p.returncode, p.stdout), (70, b'index\nvalue\n'))
            self.assertIn(b'out of bounds', p.stderr)

    def test_slice_length_equality_and_io_use_the_view_only(self):
        exe = self.build(r'''
            func main() {
                let path = trim(" " + arg_at(0) + " ");
                let s = slice("aёж!", 1, 5);
                print(len(s));
                print(byte_at(s, 3));
                print(s);
                print(s == "ёж");
                print(s != "ёж!");
                write_text(path, s);
                var v = read_text(path);
                while v == s { v = v + "!"; }
                print(v);
            }
        ''')
        path = self.root / 'файл.txt'
        self.assertEqual(self.output(exe, path), '4\n182\nёж\ntrue\ntrue\nёж!\n')
        self.assertEqual(path.read_bytes(), 'ёж'.encode())

    def test_text_operations_on_empty_fields_multibyte_separator_and_scalars(self):
        exe = self.build(r'''
            func main() {
                print(join(split("🐱a🐱🐱b🐱", "🐱"), ":"));
                print(len(split("", "x")));
                print(join(words(" \tcat\nёж\r\n  42 "), ", "));
                print(len(words("  \t")));
                let empty: Array<String> = [];
                print(len(join(empty, " ")));
                print(len(trim("\t  \r\n")));
                print(str(-9223372036854775808) + "/" + str(1.25) + "/" + str(false));
                print(str(slice("aéz", 3, 3)) + "done");
            }
        ''')
        self.assertEqual(self.output(exe),
                         ':a::b:\n1\ncat, ёж, 42\n0\n0\n0\n-9223372036854775808/1.25/false\ndone\n')

    def test_array_iteration_evaluates_once_tracks_updates_and_ignores_appends(self):
        exe = self.build('''
            func items<T>(xs: Array<T>) -> Array<T> { print(1); return xs; }
            func main() {
                var a = [1, 2, 3, 4];
                for v in items(a) {
                    push(a, 5);
                    a[1] = 9;
                    if v == 1 { continue; }
                    if v == 4 { break; }
                    print(v);
                }
                print(len(a));
                for b in "é" { print(b); }
                for a in [7, 8] { print(a); }
                for x in [] { print(x); }
            }
        ''')
        self.assertEqual(self.output(exe), '1\n9\n3\n8\n195\n169\n7\n8\n')

    def test_indexed_iteration_evaluates_once_and_keeps_the_original_array(self):
        exe = self.build('''
            func once<T>(xs: Array<T>) -> Array<T> { print("once"); return xs; }
            func find<T: Equatable>(xs: Array<T>, target: T) -> Int {
                for i, item in xs { if item == target { return i; } }
                return -1;
            }
            func main() {
                var xs = ["first", "old", "last", "stop"];
                var alias = xs;
                for i, item in once(xs) {
                    xs = ["other"];
                    push(alias, "extra");
                    if i == 0 { alias[1] = "updated"; continue; }
                    defer print(item);
                    if i == 3 { break; }
                    print(i);
                }
                print(find(alias, "extra"));
                print(find([7, 4], 7));
                print(find(xs, "first"));
                for i, item in [] { print(i); }
                for i, item in {8: "key"} { print(i); print(item); }
            }
        ''')
        self.assertEqual(self.output(exe), 'once\n1\nupdated\n2\nlast\nstop\n4\n0\n-1\n8\nkey\n')

    def test_indexed_bytes_are_unsigned_and_offsets_are_zero_based(self):
        exe = self.build('''
            func main() {
                let text = "é!";
                for offset, text in text { print(str(offset) + ":" + str(text)); }
                for i, b in bytes_from([0, 128, 255]) { print(i * 1000 + b); }
                for i, b in "" { print(i); }
                for i, b in encode_utf8("") { print(b); }
            }
        ''')
        self.assertEqual(self.output(exe), '0:195\n1:169\n2:33\n0\n1128\n2255\n')

    def test_indexed_streams_count_empty_lines_and_advance_before_continue(self):
        exe = self.build(r'''
            func source() -> String { print("read"); return "one  two\tthree\r\n\rZ\n"; }
            func main() {
                var totals: Map<String, Int> = {};
                for i, token in words("a a b") { totals[token] = get_or(totals, token, 0) + i; }
                print(totals["a"]); print(totals["b"]);
                var by_index: Map<Int, Int> = {};
                for i, token in words("a a b") { by_index[i] = get_or(by_index, i, 0) + 1; }
                print(len(by_index));
                for i, line in lines(source()) {
                    for j, word in words(line) {
                        if j == 1 { continue; }
                        print(str(i) + ":" + str(j) + ":" + word);
                    }
                    if line == "" { print(i); continue; }
                }
            }
        ''')
        self.assertEqual(self.output(exe), '1\n2\n3\nread\n0:0:one\n0:2:three\n1\n2:0:Z\n')

    def test_indexed_array_read_checks_the_current_length(self):
        exe = self.build('''func main() {
            var a = [1, 2];
            for i, item in a { print(i); pop(a); }
        }''')
        p = subprocess.run([exe], capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout), (70, b'0\n'))
        self.assertIn(b'Array index out of bounds', p.stderr)

    def test_map_lookup_by_content_order_updates_and_eager_default(self):
        exe = self.build('''
            func fallback() -> Int { print(10); return 100; }
            func main() {
                var counts: Map<String, Int> = {};
                for w in words("ёж fox ёж fox dog") {
                    counts[w] = get_or(counts, w, 0) + 1;
                }
                print(has(counts, "ёж"));
                print(has(counts, "ё"));
                print(get_or(counts, "fox", fallback()));
                print(get_or(counts, "bird", 5));
                print(len(counts));
                for key, value in counts {
                    counts["new"] = 7;
                    print(key + "=" + str(value));
                }
                for key in counts { print(key); }
                let flags = {true: "t", false: "f", true: "yes",};
                print(flags[true] + flags[false]);
            }
        ''')
        self.assertEqual(self.output(exe),
                         'true\nfalse\n10\n2\n5\n3\nёж=2\nfox=2\ndog=1\nёж\nfox\ndog\nnew\nyesf\n')

    def test_map_rehash_preserves_negative_keys_aliases_and_iteration(self):
        exe = self.build('''
            func main() {
                var table: Map<Int, Int> = {};
                var alias = table;
                for i in 0..4096 { table[i * 8192 - 1] = i; }
                var sum = 0;
                for k in alias {
                    alias[k + 1] = 0;
                    sum = sum + table[k];
                }
                print(sum);
                print(len(table));
                for i in 0..4096 {
                    if table[i * 8192 - 1] != i { print("lost value"); break; }
                }
            }
        ''')
        self.assertEqual(self.output(exe), '8386560\n8192\n')

    def test_nested_generic_maps_cross_module_and_struct_boundary(self):
        (self.root / 'tools.sak').write_text('''
            pub func put<K, V>(m: Map<K, V>, key: K, value: V) { m[key] = value; }
            pub func first<K, V>(m: Map<K, Array<V>>, k: K) -> V { return m[k][0]; }
            pub func box<T>(x: T) -> Map<Bool, T> { return {true: x}; }
        ''', encoding='utf-8')
        exe = self.build('''
            import tools;
            struct Entry { name: String; }
            struct Table { entries: Map<Int, Array<Entry>>; }
            func main() {
                var m: Map<Int, Array<Entry>> = {};
                tools.put(m, -1, [Entry {name: "ready"}]);
                let t = Table {entries: m};
                let all = [tools.box(t.entries)];
                print(tools.first(all[0][true], -1).name);
                print(tools.first({"a": [32]}, "a"));
            }
        ''')
        self.assertEqual(self.output(exe), 'ready\n32\n')

    def test_runtime_failures_are_checked_before_access(self):
        exe = self.build('''
            func main() {
                let mode = arg_at(0);
                if mode == "key" { let m = {1: false}; print(m[2]); }
                if mode == "separator" { split("a", ""); }
                if mode == "utf8" { slice("aé", 1, 2); }
                if mode == "negative" { slice("a", -1, 1); }
                if mode == "reverse" { slice("ab", 2, 1); }
                if mode == "past" { slice("a", 0, 2); }
                if mode == "byte" { byte_at(slice("abc", 0, 1), 1); }
                if mode == "pop" { var a = [1, 2]; for x in a { pop(a); } }
            }
        ''')
        for mode, diagnostic in [('key', 'Map key not found'), ('separator', 'empty separator'),
                                 ('utf8', 'UTF-8 boundary'), ('negative', 'slice out of bounds'),
                                 ('reverse', 'slice out of bounds'), ('past', 'slice out of bounds'),
                                 ('byte', 'String byte index out of bounds'), ('pop', 'Array index out of bounds')]:
            with self.subTest(mode=mode):
                result = subprocess.run([exe, mode], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 70, result.stderr)
                self.assertIn(diagnostic, result.stderr.decode())

    def test_rejects_invalid_map_shapes_and_writes(self):
        for body, message in [
            ('var m: Map<Float, Int> = {};', 'Map key'),
            ('let m = {[1]: true};', 'Map key'),
            ('let m: Map<String, Unit> = {};', 'Map values cannot have type Unit'),
            ('let m = {};', 'empty Map'),
            ('let m = {1: true, "x": false};', 'expected Int, found String'),
            ('let m = {1: true, 2: 4};', 'expected Bool, found Int'),
            ('let m = {1: true}; m[1] = false;', 'immutable'),
            ('var m = {true: 2}; m[0] = 3;', 'expected Bool, found Int'),
            ('var m = {true: 2}; m[true] = false;', 'expected Int, found Bool'),
            ('let m = {true: 2}; print(m[1]);', 'expected Bool, found Int'),
            ('get_or({"x": 4}, "y", true);', 'expected Int, found Bool'),
            ('has({"x": 4}, true);', 'expected String, found Bool'),
            ('has([1], 0);', 'requires a Map'),
            ('get_or({1: 2}, 1);', 'expects 3 arguments'),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                self.compile('func main() { ' + body + ' }')

    def test_rejects_invalid_loops_and_text_arguments(self):
        for body, message in [
            ('for i in 5 {}', 'not iterable'), ('for k, v in 5 {}', 'not iterable'),
            ('for i, v in 0..3 {}', 'a range has only one loop variable'),
            ('for i, i in [1] {}', 'already declared'),
            ('for i, v in [1] { i = 1; }', 'immutable'),
            ('for i, v in words("x") { v = "y"; }', 'immutable'),
            ('for i, v in ["x"] { let n: Int = v; }', 'expected Int, found String'),
            ('for i, v in [1] {} print(v);', 'unknown variable'),
            ('for k in {1: true} { k = 2; }', 'immutable'),
            ('for x in [1] {} print(x);', 'unknown variable'),
            ('let x = "a" + 1;', 'expected String, found Int'), ('str([1]);', 'accepts only'),
            ('join([1], "");', 'expected Array<String>'), ('slice("x", false, 1);', 'expected Int'),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                self.compile('func main() { ' + body + ' }')

    def test_map_generics_reject_wrong_keys_and_recursive_growth(self):
        with self.assertRaisesRegex(CompileError, 'expected String, found Int'):
            self.compile('func f<K,V>(m: Map<K,V>, k: K) {} func main() { f({"a": 4}, 1); }')
        with self.assertRaisesRegex(CompileError, 'grow type arguments'):
            self.compile('func f<T>(x: T) { f({1: x}); } func main() {}')
        with self.assertRaisesRegex(CompileError, 'Map key'):
            self.compile('func f<K>(x: K) -> Map<K,Int> { return {x: 1}; } func main() { f(1.5); }')

    def test_private_struct_hidden_in_map_is_not_exported(self):
        (self.root / 'lib.sak').write_text(
            'struct Hidden {} pub func f() -> Map<Int, Array<Hidden>> { return {1: [Hidden {}]}; }',
            encoding='utf-8')
        with self.assertRaisesRegex(CompileError, "struct 'Hidden' is private"):
            self.compile('import lib; func main() { lib.f(); }')
