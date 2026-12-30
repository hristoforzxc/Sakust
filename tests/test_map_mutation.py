"""Ordered Map updates through aliases, including while one or more loops are active."""

import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
COLLISIONS = (9, 19, 33, 44, 49, 52)
METER = Path(__file__).with_name('heap_meter.h').read_text('ascii')

EDIT = '''
    func drop<K, V>(m: Map<K, V>, key: K) -> Bool { return map_remove(m, key); }
    func fill(m: Map<Int, String>, end: Int) {
        reserve(m, end);
        for i in 0..end { m[i] = str(i); }
    }
    func main() {
        var table: Map<Int, String> = {};
        var alias = table;
        var outer: Array<Int> = [];
        var inner: Array<Int> = [];
        fill(table, 128);
        for k, v in table {
            push(outer, k);
            if k == 0 {
                for j, w in alias {
                    push(inner, j);
                    assert(w == str(j), "snapshot");
                    if j == 3 {
                        for z in 0..90 { assert(drop(alias, z), "drop past, current and future"); }
                        reserve(alias, 4096);
                        for z in 0..90 { alias[z] = "replaced"; }
                        assert(w == "3" && v == "0", "live loop values");
                    }
                }
                table[91] = "updated";
                assert(map_remove(alias, 92), "remove ahead");
                alias[92] = "new";
                continue;
            }
            if k == 91 { assert(v == "updated", "update visible"); }
            assert(map_remove(alias, k), "remove current");
            assert(!map_remove(alias, k), "remove twice");
            table[k] = "another";
        }
        assert(len(outer) == 38 && len(inner) == 42 && len(table) == 128, "loop sizes");
        for i, n in inner { assert(n == if i < 4 { i } else { i + 86 }, "inner order"); }
        for i, n in outer {
            let expected = if i == 0 { 0 } else { if i < 3 { i + 89 } else { i + 90 } };
            assert(n == expected, "outer order");
        }
        var visited = 0;
        for k in alias {
            assert(k == 0, "clear ended loop");
            clear(table);
            fill(table, 600);
            visited = visited + 1;
        }
        assert(visited == 1 && len(alias) == 600, "clear and refill");
        for k in table { assert(drop(alias, k), "remove while iterating"); }
        assert(len(table) == 0, "remove all");
        clear(table);
        var fresh: Map<Bool, String> = {false: "no", true: "yes"};
        for b, text in fresh {
            assert(!b && text == "no", "implicit order");
            clear(fresh); fresh[true] = "reinserted"; fresh[false] = "last";
        }
        assert(drop(fresh, true) && !drop(fresh, true), "Bool keys");
        for b, text in fresh { assert(!b && text == "last", "Bool order"); }
        var words: Map<String, Int> = {"ёж": 1, "🙂": 2, "": 3};
        assert(drop(words, join(["ё", "ж"], "")), "equal contents");
        assert(!has(words, "ёж") && get_or(words, "ёж", 55) == 55, "erased");
        for w in split("ёж ёж 🙂", " ") { words[w] = get_or(words, w, 0) + 1; }
        assert(words["ёж"] == 2 && words["🙂"] == 3 && drop(words, ""), "rehash");
        for w, n in words { print(w); print(n); }
    }
'''
EXPECTED = '🙂\n3\nёж\n2\n'.encode()


class MapMutationTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust map ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def compile(self, source):
        p = self.root / 'main.sak'
        p.write_text(source, 'utf-8')
        return compile_source_file(p)

    def build(self, source, *, stress=False, meter=False):
        try:
            app = self.compile(source)
        except CompileError as error:
            self.fail(error.format())
        c = self.root / 'map.c'
        exe = self.root / 'map.exe'
        flags = '#define SK_GC_STRESS 1\n' if stress else ''
        c.write_text(flags + (METER if meter else '') + '\n' + app.emit_c(), 'ascii')
        app.link(c, exe, 'native', ())
        return exe

    def check(self, command, expected, data=b''):
        result = subprocess.run(command, input=data, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        self.assertEqual(result.stderr, b'')

    def test_nested_live_loops_compaction_aliases_and_reinsertion(self):
        self.check([self.build(EDIT, stress=True)], EXPECTED)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_map_iteration(self):
        app = build_executable(self.compile(EDIT), self.root / 'map.wasm', 'wasm32-wasi')
        self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], EXPECTED)

    def test_against_python_dict_including_wrapped_collision_chains(self):
        exe = self.build('''
            func main() {
                var m: Map<Int, Int> = {};
                var alias = m;
                while true {
                    let line = try_read_line();
                    assert(line.ok, line.error);
                    if line.done { break; }
                    let op = words(line.value);
                    let k = parse_int(op[1]);
                    if op[0] == "set" { alias[k] = parse_int(op[2]); }
                    if op[0] == "add" { m[k] = get_or(m, k, 0) + 1; }
                    if op[0] == "del" { print(map_remove(m, k)); }
                    if op[0] == "clear" { clear(alias); }
                    if op[0] == "reserve" { reserve(m, k); }
                    if op[0] == "dump" {
                        print(len(alias));
                        for name, value in m { print(name); print(value); }
                    }
                    print(has(alias, k)); print(get_or(m, k, -1));
                }
            }
        ''')
        commands, result, model = [], [], {}

        def send(op, k=0, v=0):
            commands.append(f'{op} {k} {v}\n')
            if op == 'set':
                model[k] = v
            if op == 'add':
                model[k] = model.get(k, 0) + 1
            if op == 'del':
                result.append(k in model)
                model.pop(k, None)
            if op == 'clear':
                model.clear()
            if op == 'dump':
                result.append(len(model))
                for key, value in model.items():
                    result.extend((key, value))
            result.extend((k in model, model.get(k, -1)))

        # The initial capacity is eight. All six keys enter at the final slot.
        for key in COLLISIONS:
            send('set', key, -key)
        for key in COLLISIONS[::2] + COLLISIONS[1::2]:
            send('del', key)
            for probe in COLLISIONS:
                send('get', probe)
            send('dump')
        rng = random.Random(740971)
        for i in range(18000):
            k = rng.randrange(-130, 151)
            send(rng.choice(('set', 'set', 'add', 'del', 'del', 'get')), k, rng.randrange(-900, 900))
            if i % 41 == 0:
                send('dump')
            if i % 367 == 0:
                send('reserve', rng.randrange(1000))
            if i % 2081 == 2080:
                send('clear')
        send('dump')
        self.check([exe], ''.join(f'{v}\n'.lower() for v in result).encode(), ''.join(commands).encode())

    def test_narrow_integer_extremes_and_contextual_literals(self):
        source = 'func main() {\n'
        for kind, lo, hi in [('U8', 0, 255), ('I8', -128, 127), ('U16', 0, 65535), ('I16', -32768, 32767),
                             ('U32', 0, 4294967295), ('I32', -2147483648, 2147483647),
                             ('Int', -9223372036854775808, 9223372036854775807)]:
            source += f'''
                {{
                    var m: Map<{kind}, U8> = {{{lo}: 255, {hi}: 17, 1: 12}};
                    reserve(m, 12);
                    assert(map_remove(m, {hi}) && !has(m, {hi}), "upper");
                    assert(map_remove(m, {lo}) && m[1] == 12, "lower");
                    m[{hi}] = 99;
                    assert(m[{hi}] == 99 && len(m) == 2, "new");
                    clear(m);
                    assert(!map_remove(m, 1) && len(m) == 0, "clear");
                }}
            '''
        self.check([self.build(source + '}', stress=True)], b'')

    def test_removed_keys_and_cyclic_values_release_their_entire_graph(self):
        exe = self.build('''
            struct Node { data: Array<U8>; children: Array<Node>; }
            func create() -> Node {
                var children: Array<Node> = [];
                let node = Node { data: array_filled(110000, 17), children: children };
                push(children, node);
                return node;
            }
            func main() {
                var m: Map<String, Node> = {};
                for i in 0..100 {
                    let k = str(i);
                    m[k] = Node { data: [42], children: [] };
                }
                for i in 0..120 {
                    let line = try_read_line();
                    assert(line.ok && !line.done, "input");
                    m[line.value] = create();
                    assert(m[line.value].children[0].data[1] == 17, "live cycle");
                    assert(map_remove(m, copy_text(line.value)), "remove");
                }
                for i in 0..100 { assert(m[str(i)].data[0] == 42, "retained row"); }
                for i in 0..50 { clear(m); m[str(i)] = create(); }
                print(len(m["49"].data));
            }
        ''', stress=True, meter=True)
        run = subprocess.run([exe], input=(b'x' * 100000 + b'\n') * 120, capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (0, b'110000\n'), run.stderr)
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_rhs_and_keys_may_remove_clear_reinsert_or_detach_the_parent(self):
        exe = self.build('''
            struct Item { text: String; note: String; }
            func row(s: String) -> Item { return Item { text: s, note: "note-" + s }; }
            func key(m: Map<String, Item>) -> String {
                print(1);
                assert(map_remove(m, "old"), "remove old");
                for i in 0..50 { m[str(i)] = row(str(i)); }
                return copy_text("x");
            }
            func change(m: Map<String, Item>, keep: Bool) -> String {
                print(2);
                assert(map_remove(m, "x"), "remove");
                clear(m);
                if keep { m["x"] = row("replaced"); }
                for i in 0..30 { m[str(i)] = row(str(i)); }
                return copy_text("changed");
            }
            func detach(m: Map<Int, Map<String, Item>>) -> String {
                assert(map_remove(m, 9), "detach");
                m[9] = {"x": row("new")};
                return "saved";
            }
            func main() {
                var m: Map<String, Item> = {"old": row("start"), "x": row("original")};
                m[key(m)].text = change(m, arg_count() == 0);
                assert(m["x"].text == "changed" && m["x"].note == "note-replaced", "stale address");
                var parents = {9: m};
                parents[9]["x"].text = detach(parents);
                print(m["x"].text); print(parents[9]["x"].text);
            }
        ''', stress=True)
        self.check([exe], b'1\n2\nsaved\nnew\n')
        failure = subprocess.run([exe, 'absent'], capture_output=True, timeout=10)
        self.assertEqual((failure.returncode, failure.stdout), (70, b'1\n2\n'))
        self.assertIn(b'Map key not found', failure.stderr)

    def test_bounded_churn_repeated_reserve_and_deferred_edits(self):
        exe = self.build('''
            func reset<K, V>(data: Map<K, V>) { defer clear(data); reserve(data, 2); }
            func main() {
                var m: Map<Int, Int> = {};
                reserve(m, 1024);
                for i in 0..1024 { m[i] = i + 20; }
                for i in 0..200000 {
                    if i % 128 == 0 { reserve(m, 1024); }
                    assert(map_remove(m, i), "expired");
                    m[i + 1024] = i + 1044;
                }
                var want = 200000;
                for k, v in m {
                    assert(k == want && v == k + 20, "window");
                    want = want + 1;
                }
                print(want); reset(m); print(len(m));
            }
        ''', meter=True)
        run = subprocess.run([exe], capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stdout), (0, b'201024\n0\n'), run.stderr)
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_invalid_capacity_and_non_mutating_program_layout(self):
        program = '''func main() {
            var m: Map<Int, Int> = {1: 1}; reserve(m, parse_int(arg_at(0)));
            for k, v in m { print(v); }
        }'''
        code = self.compile(program).emit_c()
        self.assertNotIn('#define SK_MAP_EDITS', code)
        exe = self.build(program)
        self.check([exe, '0'], b'1\n')
        for arg in ('-1', '9223372036854775807'):
            run = subprocess.run([exe, arg], capture_output=True, timeout=5)
            self.assertEqual((run.returncode, run.stdout), (70, b''))
            self.assertIn(b'Map capacity is invalid', run.stderr)

    def test_mutation_requires_a_variable_and_checks_key_types_and_arity(self):
        for expr, cause in [
            ('map_remove(locked, 0)', 'mutable map'), ('reserve(locked, 3)', 'mutable map'),
            ('clear(locked)', 'mutable map'), ('map_remove({1: 2}, 1)', 'mutable map'),
            ('map_remove([1], 0)', 'requires a Map'), ('map_remove(m, 256)', 'U8'),
            ('map_remove(m, "1")', 'expected U8'), ('reserve(m, false)', 'expected Int'),
            ('map_remove()', 'expects 2'), ('map_remove(m)', 'expects 2'),
            ('map_remove(m, 1, 2)', 'expects 2'), ('clear(m, 0)', 'expects 1'), ('reserve(m)', 'expects 2'),
        ]:
            with self.subTest(expr=expr), self.assertRaisesRegex(CompileError, cause):
                self.compile('func main() { var m: Map<U8, Int> = {}; let locked = m; ' + expr + '; }')
