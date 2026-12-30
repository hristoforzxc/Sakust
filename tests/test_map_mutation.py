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

# Leave a non-zero circular origin, then break FIFO order in a live loop.
# Continue to grow the table with an older, nested cursor still on the stack.
WINDOW = '''
    func main() {
        var m: Map<U32, Int> = {};
        var alias = m;
        reserve(m, 32);
        for i in 0..32 {
            let k = to_u32(i);
            m[k] = get_or(m, k, 10) + i;
        }
        for i in 0..8199 {
            let old = to_u32(i);
            let k = to_u32(i + 32);
            assert(map_remove(alias, old) && !has(m, old), "fifo");
            m[k] = get_or(m, k, 42) + i;
            m[k] = get_or(m, k, 0) + 9;
        }
        var outer: Array<Int> = [];
        var inner: Array<Int> = [];
        for k, v in alias {
            push(outer, to_int(k));
            if k == 8200 {
                for j, w in m {
                    push(inner, to_int(j));
                    if j == 8201 {
                        for i in 8199..8206 { assert(map_remove(m, to_u32(i)), "prefix"); }
                        assert(map_remove(m, 8209), "hole");
                        m[8209] = 7;
                        reserve(m, 128);
                        for i in 8212..8226 { assert(map_remove(m, to_u32(i)), "compact"); }
                        for i in 0..2050 {
                            let id = to_u32(i);
                            m[id] = get_or(m, id, 8) + i;
                        }
                        m[8226] = 5;
                        assert(w == 8220 && v == 8219, "saved values");
                    }
                }
            }
            if k == 8226 { assert(v == 5, "visible update"); }
        }
        for k in outer { print(k); }
        for k in inner { print(k); }
        assert(len(m) == 2061 && m[8209] == 7, "length");
        var count = 0;
        for k, v in m {
            assert(m[k] == v && v == get_or(alias, k, -1), "lookup");
            if count >= 11 { assert(to_int(k) == count - 11 && v == count - 3, "appended"); }
            count = count + 1;
        }
        assert(count == len(m), "count");
        clear(m);
        m[4294967295] = 1;
        m[0] = 2;
        assert(map_remove(m, 4294967295) && m[0] == 2, "extremes");
    }
'''
SURVIVORS = [8206, 8207, 8208, 8210, 8211, *range(8226, 8231)]
WINDOW_OUTPUT = ''.join(f'{n}\n' for n in [8199, 8200, *SURVIVORS, 8199, 8200, 8201, *SURVIVORS]).encode()


# Exercise each side of a bitmap boundary, a whole-word FIFO prefix, growth
# before the first snapshot, and the transition to mutation in a live cursor.
SPARSE = '''
    func main() {
        for n in [63, 64, 65, 127, 128, 129, 191, 192, 193, 255, 256, 257] {
            var m: Map<U32, Int> = {};
            var a = m;
            reserve(m, n);
            for i in 0..n { a[to_u32(i)] = i; }
            for i in 0..(n / 3) { assert(map_remove(m, to_u32(i)), "prefix"); }
            assert(map_remove(a, to_u32(n - 1)), "last");
            reserve(a, n + 1);
            for i in n..(n + n / 2) {
                let k = to_u32(i);
                m[k] = get_or(m, k, 3) + i;
            }
            for i in (n / 3)..n {
                if i % 3 == 0 { map_remove(m, to_u32(i)); }
            }
            reserve(m, 3 * n);
            print(len(m));
            var started = false;
            for k, v in a {
                print(to_int(k)); print(v);
                if !started {
                    started = true;
                    for j in m {
                        if to_int(j) % 2 == 0 {
                            assert(map_remove(a, j), "displaced");
                            a[j] = -1;
                        }
                    }
                    a[to_u32(n - 1)] = -2;
                    reserve(a, 5 * n);
                }
            }
            print(len(a));
            for k, v in m { print(to_int(k)); print(v); }
            clear(a);
            for i in 0..n { m[to_u32(i)] = n - i; }
            for k, v in m { assert(to_int(k) + v == n, "refill"); }
        }
    }
'''


def sparse_output():
    out = []
    for n in (63, 64, 65, 127, 128, 129, 191, 192, 193, 255, 256, 257):
        model = {i: i for i in range(n // 3, n - 1) if i % 3}
        model.update({i: i + 3 for i in range(n, n + n // 2)})
        out.append(len(model))
        for index, (k, v) in enumerate(model.items()):
            if not index or k % 2:
                out.extend((k, v))
        for k in list(model):
            if not k % 2:
                del model[k]
                model[k] = -1
        model[n - 1] = -2
        out.append(len(model))
        for k, v in model.items():
            out.extend((k, v))
    return ''.join(f'{n}\n' for n in out).encode()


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
        # Mix ordinary counters, high-only variations and the full signed
        # domain, including multiple distinct keys with the same folded tag.
        keys = [-(1 << 63), (1 << 63) - 1, -1, 0, 1, 6949403057, 6949403056]
        keys.extend(i * (1 << 32) for i in range(-384, 385))
        keys.extend(rng.randrange(-(1 << 63), 1 << 63) for _ in range(1024))
        send('clear')
        send('reserve', 4096)
        for key in keys:
            send('set', key, 7)
        for i in range(9000):
            k = rng.choice(keys)
            send(rng.choice(('set', 'add', 'del', 'del', 'get')), k, rng.randrange(-900, 900))
            if i in (400, 5000):
                send('dump')
                send('reserve', 8192)
        send('dump')
        self.check([exe], ''.join(f'{v}\n'.lower() for v in result).encode(), ''.join(commands).encode())

    def test_nonzero_common_upper_direct_collision_clear_and_fallback(self):
        # Same low bits, different tags, then an actual folded-tag collision.
        # Neither read misses nor changing ranges may lose or insert a row.
        source = '''
            func main() {
                var m: Map<Int, Int> = {};
                var second = m;
                for base in [4294967296, -4294967296, 0] {
                    clear(m);
                    reserve(m, 1024);
                    for i in 0..700 {
                        let id = base + i;
                        m[id] = get_or(m, id, 2) + i;
                    }
                    assert(!has(m, base - 4294967296) && !has(m, base + 2048), "false positive");
                    assert(!map_remove(m, base + 4294967296) && len(m) == 700, "read miss");
                    var count = 0;
                    for k, v in second {
                        assert(k == base + count && v == count + 2, "iteration changed");
                        if count == 0 {
                            m[base + 2048] = 80;
                            m[base + 2048] += 4;
                            m[base + 4294967296] = 99;
                            assert(m[k] == 2 && m[base + 2048] == 84, "direct fallback");
                        }
                        count += 1;
                    }
                    assert(count == 700 && len(m) == 702 && m[base + 4294967296] == 99, "new range");
                }
                m[6949403057] = 9;
                m[6949403057] += 1;
                assert(m[0] == 2 && m[6949403057] == 10, "tag collision");
                for i in 0..700 { assert(m[i] == i + 2, "unrelated key"); }
                print(len(m));
            }
        '''
        self.check([self.build(source, stress=True)], b'703\n')
        if ZIG and NODE:
            app = build_executable(self.compile(source), self.root / 'ranges.wasm', 'wasm32-wasi')
            self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], b'703\n')

    def test_int_projection_collisions_before_and_during_live_iteration(self):
        # Each pair shares a fingerprint under the folded Int index. Exercise
        # both a tiny probing table and a direct one after the FIFO origin wraps.
        source = '''
            struct Row { count: Int; text: String; }
            func main() {
                for first in [0, 4608] {
                    let other = if first == 0 { 6949403057 } else { OTHER };
                    var m: Map<Int, Int> = {};
                    var alias = m;
                    let n = if first == 0 { 4 } else { 768 };
                    reserve(m, n);
                    for i in 0..n { m[i] = get_or(m, i, 10) + i; }
                    for i in 0..first {
                        assert(map_remove(alias, i), "fifo erase");
                        let k = i + n;
                        m[k] = get_or(m, k, 10) + k;
                    }
                    assert(!has(m, other) && !map_remove(alias, other), "same tag, different key");
                    assert(get_or(m, other, 17) == 17 && m[first] == first + 10, "lookup");
                    var seen = 0;
                    for k, value in m {
                        assert(k == first + seen && value == k + 10, "order after collision");
                        if seen == 0 {
                            alias[other] = get_or(alias, other, 3) + 8;
                            m[other] = get_or(m, other, 0) + 1;
                            assert(m[first] == first + 10 && m[other] == 12, "separate counters");
                            assert(map_remove(m, first), "remove inside loop");
                            alias[first] = 91;
                            reserve(m, 8192);
                        }
                        seen = seen + 1;
                    }
                    assert(seen == n && len(alias) == n + 1 && m[first] == 91, "fence");
                    var index = 0;
                    for k, value in m {
                        if index == n - 1 { assert(k == other && value == 12, "first append"); }
                        if index == n { assert(k == first && value == 91, "last append"); }
                        index = index + 1;
                    }
                    assert(index == n + 1 && map_remove(m, other) && !has(m, other), "erase");
                }
                var rows: Map<Int, Row> = {};
                for k in [0, 6949403057, -9223372036854775808, 9223372036854775807, -1, 4294967296] {
                    rows[k] = Row { count: 0, text: str(k) };
                    rows[k].count = k;
                }
                for k, v in rows {
                    assert(v.text == str(k) && rows[k].count == k, "complete key");
                    print(v.text);
                }
            }
        '''.replace('OTHER', str((1 << 32) + (4608 ^ 0x9e3779b1)))
        code = self.compile(source).emit_c()
        self.assertIn('sk_map_add64(sk_v_m,', code)
        self.assertIn('sk_map_remove64(sk_tmp_', code)
        want = b'0\n6949403057\n-9223372036854775808\n9223372036854775807\n-1\n4294967296\n'
        self.check([self.build(source, stress=True)], want)
        if ZIG and NODE:
            app = build_executable(self.compile(source), self.root / 'wide.wasm', 'wasm32-wasi')
            self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], want)

    def test_int_mixed_index_checks_whole_key_even_when_all_tags_match(self):
        # Force identical mixed tags to exercise deletion repair across a
        # wrap, pack live rows, then resize and look them up again.
        app = self.compile('''
            func main() {
                var m: Map<Int, Int> = {};
                m[0] = 3;
                m[6949403057] = 5;
                for i in 1..200 {
                    let key = i * 4294967296;
                    m[key] = get_or(m, key, 0) + i;
                }
                for i in 1..200 {
                    if i % 3 != 0 { assert(map_remove(m, i * 4294967296), "remove"); }
                }
                reserve(m, 4096);
                for i in 1..200 {
                    let key = i * 4294967296;
                    assert(get_or(m, key, -1) == if i % 3 == 0 { i } else { -1 }, "exact equality");
                }
                assert(m[0] == 3 && m[6949403057] == 5 && len(m) == 68, "survivors");
                for k, v in m { assert(m[k] == v, "stable lookup"); }
            }
        ''')
        code = app.emit_c()
        marker = 'return sk_map_mix(x);'
        self.assertEqual(code.count(marker), 1)
        c = self.root / 'equal.c'
        c.write_text(code.replace(marker, 'return UINT32_C(1640531535);'), 'ascii')
        exe = self.root / 'equal.exe'
        app.link(c, exe, 'native', ())
        self.check([exe], b'')

    def test_u32_churn_before_first_traversal_matches_python_insertion_order(self):
        # Start with an unobserved map each time. Traversing even once during
        # setup would bypass the bitmap path this test is intended to cover.
        program = '''
            func run() {
                var m: Map<U32, Int> = {};
                var a = m;
                while true {
                    let line = try_read_line();
                    assert(line.ok && !line.done, "short input");
                    let op = words(line.value);
                    if op[0] == "visit" { break; }
                    let k = to_u32(parse_int(op[1]));
                    let n = parse_int(op[2]);
                    if op[0] == "set" { a[k] = n; }
                    if op[0] == "add" { m[k] = get_or(m, k, 7) + n; }
                    if op[0] == "del" { print(map_remove(a, k)); }
                    if op[0] == "clear" { clear(m); }
                    if op[0] == "reserve" { reserve(a, n); }
                    print(len(m)); print(get_or(a, k, -9));
                }
                var first = true;
                for k, v in m {
                    print(to_int(k)); print(v);
                    if first {
                        first = false;
                        for j, w in a {
                            if to_int(j) % 3 != 0 {
                                assert(map_remove(m, j), "reinsert");
                                a[j] = w + 2;
                            } else { m[j] = w - 1; }
                        }
                        reserve(a, len(m) * 5);
                    }
                }
                print(len(a));
                for k, v in a { print(to_int(k)); print(m[k]); }
            }
            func main() { for i in 0..12 { run(); } }
        '''
        rng = random.Random(27181)
        commands, result = [], []
        for trial in range(12):
            model = {}

            def edit(op, key=0, n=0):
                commands.append(f'{op} {key} {n}\n')
                if op == 'set':
                    model[key] = n
                elif op == 'add':
                    model[key] = model.get(key, 7) + n
                elif op == 'del':
                    result.append(str(key in model).lower())
                    model.pop(key, None)
                elif op == 'clear':
                    model.clear()
                result.extend((len(model), model.get(key, -9)))

            keys = [0, 2**32 - 1, 2**31, *(rng.getrandbits(32) for _ in range(390))]
            for i, key in enumerate(keys[:193]):
                edit('set', key, i)
            for key in keys[:63 + trial % 3]:
                edit('del', key)
            edit('del', keys[128])
            for i in range(1800):
                if trial % 2 and i == 677:
                    edit('clear')
                elif i % 127 == 42:
                    edit('reserve', n=rng.randrange(750))
                elif i % 11 == 0 and model:
                    edit('del', next(iter(model)))
                else:
                    edit(rng.choice(('set', 'add', 'del', 'del', 'get')),
                         rng.choice(keys), rng.randrange(-900, 900))
            commands.append('visit\n')
            for i, (key, value) in enumerate(list(model.items())):
                if not i or key % 3 == 0:
                    result.extend((key, value if not i else value - 1))
                if key % 3:
                    model[key] = model.pop(key) + 2
                else:
                    model[key] -= 1
            result.append(len(model))
            for key, value in model.items():
                result.extend((key, value))
        self.check([self.build(program)], ''.join(f'{v}\n' for v in result).encode(),
                   ''.join(commands).encode())

    def test_direct_index_collision_during_iteration_and_after_fifo_wrap(self):
        # At capacity 2048 the second set of keys collides with every live
        # primary slot. Lookups and failed removals must leave it untouched.
        source = '''
            func main() {
                for step in [1, 65536] {
                    var table: Map<U32, Int> = {};
                    var alias = table;
                    reserve(table, 1024);
                    for i in 0..768 {
                        let id = to_u32(i * step);
                        table[id] = get_or(table, id, 7) + i;
                    }
                    for i in 0..4200 {
                        let old = to_u32(i * step);
                        assert(map_remove(alias, old) && !has(table, old), "old key");
                        let fresh = to_u32((i + 768) * step);
                        table[fresh] = get_or(alias, fresh, 7) + (i + 768);
                    }
                    for i in 4200..4968 {
                        let missing = to_u32((i + 2048) * step);
                        assert(!has(alias, missing) && !map_remove(table, missing), "occupied miss");
                        assert(get_or(table, missing, -1) == -1, "unrelated key");
                    }
                    var count = 0;
                    for k, v in table {
                        let i = to_int(k) / step;
                        assert(i == 4200 + count && v == i + 7, "original order");
                        if count == 2 {
                            let fresh = to_u32((i + 2048) * step);
                            alias[fresh] = get_or(alias, fresh, 19) + 1;
                            assert(table[k] == v && table[fresh] == 20, "both keys retained");
                            assert(map_remove(alias, to_u32(4967 * step)), "remove last");
                            reserve(alias, 8192);
                        }
                        count = count + 1;
                    }
                    assert(count == 767 && len(table) == 768, "insertion fence");
                    var n = 0;
                    for k, v in alias {
                        let i = to_int(k) / step;
                        if n == 767 { assert(i == 6250 && v == 20, "new tail"); }
                        else { assert(i == 4200 + n && v == i + 7, "retained row"); }
                        n = n + 1;
                    }
                    assert(n == 768, "complete snapshot");
                    clear(alias);
                    table[0] = 55;
                    table[to_u32(16384 * step)] = 77;
                    assert(len(table) == 2 && alias[0] == 55, "store after clear");
                }
            }
        '''
        self.check([self.build(source, stress=True)], b'')

    def test_direct_index_handles_generic_stores_and_a_missing_index(self):
        source = '''
            struct Row { label: String; count: Int; }
            func main() {
                var m: Map<U32, Row> = {};
                reserve(m, 1024);
                for i in 0..1024 { m[to_u32(i)] = Row { label: str(i), count: i }; }
                if arg_count() != 0 { print(m[2053].count); }
                assert(!has(m, 2053), "conflicting tag");
                m[2053] = Row { label: "new", count: 66 };
                m[5].count = 99;
                assert(m[5].label == "5" && m[5].count == 99 && m[2053].label == "new", "separate values");
                for i in 1024..8000 { m[to_u32(i)] = Row { label: str(i), count: i }; }
                assert(len(m) == 8000, "overwrite count");
                for k, v in m {
                    let i = to_int(k);
                    assert(v.label == str(i) && v.count == if i == 5 { 99 } else { i }, "rehash");
                }
            }
        '''
        app = self.compile(source)
        self.assertNotIn('#define SK_MAP_EDITS', app.emit_c())
        exe = self.build(source)
        self.check([exe], b'')
        run = subprocess.run([exe, 'missing'], capture_output=True, timeout=10)
        self.assertEqual((run.returncode, run.stdout), (70, b''))
        self.assertIn(b'Map key not found', run.stderr)

    def test_fifo_wrap_then_arbitrary_removal_in_nested_loops(self):
        code = self.compile(WINDOW).emit_c()
        self.assertIn('sk_map_add32(sk_v_m,', code)
        self.assertIn('sk_map_remove32(sk_tmp_', code)
        self.check([self.build(WINDOW, stress=True)], WINDOW_OUTPUT)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_fifo_and_sparse_order_with_32_bit_indices(self):
        app = build_executable(self.compile(WINDOW), self.root / 'window.wasm', 'wasm32-wasi')
        self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], WINDOW_OUTPUT)

    def test_holes_on_word_boundaries_before_and_during_iteration(self):
        self.check([self.build(SPARSE, stress=True)], sparse_output())

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_sparse_word_boundaries_with_32_bit_indices(self):
        app = build_executable(self.compile(SPARSE), self.root / 'holes.wasm', 'wasm32-wasi')
        self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], sparse_output())

    def test_churn_before_first_snapshot_keeps_metadata_small(self):
        exe = self.build('''
            func main() {
                var m: Map<U32, Int> = {};
                reserve(m, 16384);
                for i in 0..16384 { m[to_u32(i)] = i; }
                for i in 0..65536 {
                    let k = to_u32(i * 3329 % 16384);
                    assert(map_remove(m, k), "remove");
                    m[k] = get_or(m, k, 1) + i;
                }
                var at = 49152;
                for k, v in m {
                    assert(v == at + 1 && to_int(k) == at * 3329 % 16384, "arrival order");
                    at = at + 1;
                }
                print(at);
            }
        ''', meter=True)
        result = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout), (0, b'65536\n'), result.stderr)
        self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')
        # Buckets and the two columns fit in 544 KiB on 64-bit targets.
        # Leave space for a bit per row, headers and the first snapshot.
        self.assertLess(int(result.stderr.split()[1].split(b'=')[1]), 600 * 1024)

    def test_signed_keys_wrapped_probes_and_accumulation_overflow(self):
        source = '''
            func main() {
                var m: Map<I32, Int> = {};
                // All six products start in the last bucket of a table of eight.
                let keys: Array<I32> = [8, 16, 21, 29, 42, 50];
                for i, k in keys {
                    m[k] = get_or(m, k, 9) + i;
                }
                assert(map_remove(m, 16) && map_remove(m, 42), "shift wrapped probes");
                for i, k in keys {
                    assert(has(m, k) == (i != 1 && i != 4), "reachable");
                    m[k] = get_or(m, k, 8) + (i + 1);
                }
                reserve(m, 100);
                let lo: I32 = -2147483648;
                let hi: I32 = 2147483647;
                m[lo] = get_or(m, lo, 0) + 8;
                m[hi] = get_or(m, hi, 0) + 9;
                for k, v in m { print(to_int(k)); print(v); }
                if arg_count() != 0 {
                    if arg_at(0) == "hit" { m[lo] = 9223372036854775807; }
                    else { assert(map_remove(m, lo), "absent"); }
                    m[lo] = get_or(m, lo, 9223372036854775807) + 1;
                }
            }
        '''
        self.assertIn('sk_map_add32(sk_v_m,', self.compile(source).emit_c())
        exe = self.build(source, stress=True)
        rows = [8, 10, 21, 14, 29, 16, 50, 20, 16, 10, 42, 13, -(1 << 31), 8, (1 << 31) - 1, 9]
        expected = ''.join(f'{n}\n' for n in rows).encode()
        self.check([exe], expected)
        for case in ('hit', 'miss'):
            run = subprocess.run([exe, case], capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout), (70, expected))
            self.assertIn(b'Int addition overflow', run.stderr)

    def test_counter_transitions_keep_every_value_and_position(self):
        # Probe through another handle without traversing the map. Stop each
        # stream at a different point where the packed index may be retired.
        source = '''
            func exercise() {
                var m: Map<Int, Int> = {};
                var alias = m;
                reserve(m, 1024);
                while true {
                    let line = try_read_line();
                    assert(line.ok && !line.done, "short stream");
                    let fields = words(line.value);
                    let op = fields[0];
                    if op == "dump" { break; }
                    let id = parse_int(fields[1]);
                    let value = parse_int(fields[2]);
                    if op == "add" { m[id] = get_or(m, id, -3) + value; }
                    if op == "remove" { print(map_remove(alias, id)); }
                    if op == "clear" { clear(alias); }
                    if op == "set" { alias[id] = value; }
                    if op == "change" { alias[id] += value; }
                    if op == "reserve" { reserve(alias, value); }
                    if op == "probe" {
                        let found = has(alias, id);
                        print(found);
                        print(get_or(m, id, -42));
                        if found { print(alias[id]); }
                    }
                }
                print(len(alias));
                for k, v in m {
                    print(k);
                    print(v);
                    assert(v == alias[k], "lost key");
                }
            }
            func main() { for i in 0..COUNT { exercise(); } }
        '''
        rng = random.Random(731907)
        commands, expected = [], []
        streams = 0
        for base, step in ((0, 1), (-(1 << 63), 1), ((1 << 63) - 1, -1),
                           (-400, 1), (37, 1 << 32), (0, 65536), ((1 << 32) - 400, 1),
                           (-101, (1 << 31) - 1), (17, (1 << 32) + 1), (0, -((1 << 32) + 1)),
                           (-101, 10000001), (33, 50000010), (123456789, -86400000000),
                           (-(1 << 63) + 13, 4294967301), ((1 << 63) - 23, -10000019)):
            for transition in ('dump', 'reserve', 'set', 'change', 'collision', 'expand', 'clear', 'twin', 'wide'):
                streams += 1
                model = {}

                def send(op, index=0, n=0, *, twin=False):
                    k = base + index * step
                    if twin:
                        # Same low word, different high word, still a signed Int.
                        k ^= 1 << 32
                    commands.append(f'{op} {k} {n}\n')
                    if op == 'add':
                        model[k] = model.get(k, -3) + n
                    elif op == 'set':
                        model[k] = n
                    elif op == 'change':
                        model[k] += n
                    elif op == 'remove':
                        expected.append(str(k in model).lower())
                        model.pop(k, None)
                    elif op == 'clear':
                        model.clear()
                    elif op == 'probe':
                        expected.extend((str(k in model).lower(), model.get(k, -42)))
                        if k in model:
                            expected.append(model[k])

                for i in range(720):
                    send('add', i, i % 7)
                for i in range(2368):
                    send('remove', i)
                    send('add', i + 720, -i)
                    if i % 257 == 0:
                        send('probe', i + 720, twin=True)
                        send('remove', i + 720, twin=True)
                        send('probe', i + 720)
                for i in range(850):
                    key = rng.randrange(2368, 3248)
                    send(rng.choice(('add', 'remove', 'add')), key, rng.randrange(-1000, 1000))
                    if not i % 71:
                        send('probe', key)
                send('add', 2391, 6)
                send('probe', 2391)
                send('probe', 2391 + 2048)
                send('remove', 2391 + 2048)
                if transition == 'twin':
                    send('add', 2391, 21, twin=True)
                    send('probe', 2391)
                    send('probe', 2391, twin=True)
                    send('remove', 2391)
                    send('probe', 2391, twin=True)
                    send('add', 2391, -2)
                elif transition == 'wide':
                    send('add', 2391, 1 << 34)
                    send('probe', 2391)
                elif transition == 'collision':
                    send('add', 2391 + 2048, 19)
                elif transition == 'expand':
                    for i in range(2300, 4320):
                        send('add', i, -11)
                elif transition == 'clear':
                    send('clear')
                    for i in range(1100):
                        send('add', i, i)
                elif transition != 'dump':
                    send(transition, 2391, 8192)
                commands.append('dump\n')
                expected.append(len(model))
                for k, v in model.items():
                    expected.extend((k, v))
        source = source.replace('COUNT', str(streams))
        self.check([self.build(source)], ''.join(f'{v}\n' for v in expected).encode(), ''.join(commands).encode())

    def test_counters_without_deletion_keep_plain_iteration_and_live_aliases(self):
        source = '''
            func populate(table: Map<Int, Int>, start: Int, stop: Int) {
                var shared = table;
                for i in start..stop { shared[i] = get_or(shared, i, 7) + i; }
            }
            func check(table: Map<Int, Int>, n: Int) {
                var seen = 0;
                for key, value in table {
                    assert(key == seen && value == table[seen], "snapshot");
                    if key == 0 { populate(table, 0, 24000); }
                    if key > 0 { assert(value == 7 + 2 * key, "live value"); }
                    seen += 1;
                }
                assert(seen == n && len(table) == 24000, "appended rows escaped the fence");
                for key in table {
                    let expect = if key < n { 7 + 2 * key } else { 7 + key };
                    assert(table[key] == expect, "extension");
                }
            }
            func main() {
                for n in [4, 800, 12000] {
                    var m: Map<Int, Int> = {};
                    populate(m, 0, n);
                    check(m, n);
                    var ids: Map<U32, Int> = {};
                    reserve(ids, 2048);
                    for j in 0..2 {
                        for i in 0..1800 {
                            let k = to_u32(i * 65536);
                            ids[k] = get_or(ids, k, -1) + i;
                        }
                    }
                    assert(ids[0] == -1 && !has(ids, 4294967295), "packed reads");
                    var total = 0;
                    for k, v in ids {
                        assert(k == to_u32(total * 65536) && v == 2 * total - 1, "high placement");
                        total += 1;
                    }
                    print(total);
                }
            }
        '''
        code = self.compile(source).emit_c()
        self.assertIn('#define SK_MAP_COUNTERS 1', code)
        self.assertNotIn('#define SK_MAP_EDITS', code)
        self.assertIn('sk_map_observe(sk_tmp_', code)
        self.check([self.build(source, stress=True)], b'1800\n' * 3)
        if ZIG and NODE:
            app = build_executable(self.compile(source), self.root / 'plain.wasm', 'wasm32-wasi')
            self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], b'1800\n' * 3)

    def test_probe_chain_movement_while_totals_are_packed(self):
        # Neighbouring keys collide under both direct placements. Force
        # repeated probe repairs, FIFO shifts and bitmap compactions before
        # the first traversal, with and without a shared high word.
        source = '''
            func verify(stride: Int, finish: Int) {
                var m: Map<Int, Int> = {};
                var alias = m;
                reserve(m, 1024);
                for i in 0..850 {
                    let key = i * stride;
                    m[key] = get_or(m, key, 5) + i;
                }
                for i in 0..2800 {
                    let next = (i + 850) * stride;
                    assert(map_remove(alias, i * stride), "fifo drop");
                    assert(!has(m, i * stride) && !map_remove(m, i * stride), "removed");
                    m[next] = get_or(m, next, 855) + i;
                }
                for i in 0..2600 {
                    let id = 2800 + (i * 371 % 850);
                    let key = id * stride;
                    assert(alias[key] == id + 5, "displaced key");
                    assert(map_remove(m, key), "hole");
                    alias[key] = get_or(alias, key, -10) + id;
                    m[key] = get_or(m, key, 42) + 15;
                    assert(has(alias, key) && get_or(alias, key, 42) == id + 5, "reused row");
                }
                let key = 3020 * stride;
                let other = key + 4294967296;
                assert(!has(m, other) && !map_remove(alias, other), "same low word");
                for i in 2800..3650 { assert(alias[i * stride] == i + 5, "repaired chain"); }
                if finish == 1 { reserve(alias, 8192); }
                if finish == 2 { m[other] = get_or(m, other, 20) + 2; }
                if finish == 3 { m[key] = get_or(m, key, 0) + 4294967296; }
                if finish == 4 { clear(m); }
                if finish == 5 { alias[key] += 9; }
                var n = 0;
                for k, v in alias {
                    assert(v == m[k], "materialized row");
                    if k == other { assert(finish == 2 && n == 850 && v == 22, "twin"); }
                    else {
                        let id = 2800 + ((n + 1750) * 371 % 850);
                        var expect = id + 5;
                        if k == key && finish == 3 { expect += 4294967296; }
                        if k == key && finish == 5 { expect += 9; }
                        assert(k == id * stride && v == expect, "restored order");
                    }
                    n += 1;
                }
                print(n);
            }
            func main() {
                for stride in [2048, 4294969344, -4294969344] {
                    for finish in 0..6 { verify(stride, finish); }
                }
            }
        '''
        self.check([self.build(source, stress=True)], b'850\n850\n851\n850\n0\n850\n' * 3)

    def test_counter_snapshot_restores_only_live_rows_and_can_grow_again(self):
        # 23,984 physical positions, but only 16,384 values to restore.
        # The next insertion crosses the value capacity before the key one.
        source = '''
            func main() {
                var m: Map<Int, Int> = {};
                var alias = m;
                reserve(m, 16384);
                for i in 0..16384 { m[i] = get_or(m, i, 0) + i; }
                for i in 0..7600 {
                    let k = i * 7313 % 16384;
                    assert(map_remove(alias, k), "remove");
                    m[k] = get_or(m, k, 16384) + i;
                }
                var prev = -1;
                var n = 0;
                for k, v in alias {
                    assert(v == m[k], "lookup");
                    if n < 8784 {
                        assert(k == v && k > prev, "original order");
                        prev = k;
                    } else {
                        let i = n - 8784;
                        assert(k == i * 7313 % 16384 && v == 16384 + i, "new order");
                    }
                    n += 1;
                }
                print(n);
                if arg_count() > 0 {
                    for i in n..36000 { m[i] = get_or(m, i, 7) + i; }
                    for i in n..36000 { assert(alias[i] == i + 7, "grown"); }
                    print(len(alias));
                }
            }
        '''
        exe = self.build(source, meter=True)
        for args, expected in (([], b'16384\n'), (['grow'], b'16384\n36000\n')):
            result = subprocess.run([exe, *args], capture_output=True, timeout=30)
            self.assertEqual((result.returncode, result.stdout), (0, expected), result.stderr)
            self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')
            if not args:
                # 256 KiB buckets + 192 KiB keys + 128 KiB values, plus headers and bitmap.
                self.assertLess(int(result.stderr.split()[1].split(b'=')[1]), 600 * 1024)

    def test_counter_crosses_zero_and_rejects_foreign_keys_with_the_same_tag(self):
        # Both direct and probing layouts leave their first window. Without
        # edits a probing table may have no saved row numbers at all.
        program = '''
            func exercise(start: Int, step: Int) {
                var m: Map<Int, Int> = {};
                var a = m;
                reserve(m, 1024);
                for i in 0..960 {
                    let key = start + i * step;
                    m[key] = get_or(m, key, 7) + i;
                }
                let k = start + 437 * step;
                let other = k + 4294967296;
                assert(!has(a, other) && get_or(a, other, -1) == -1, "foreign");
                EDIT
                a[other] = get_or(a, other, 4) + 2;
                m[k] -= 3;
                assert(a[other] == 6 && a[k] == 441, "independent");
                var n = 0;
                for key, v in m {
                    if n < 960 {
                        assert(key == start + n * step && v == if n == 437 { 441 } else { n + 7 }, "order");
                    } else { assert(key == other && v == 6, "last"); }
                    assert(a[key] == v, "restored");
                    n += 1;
                }
                assert(n == 961, "count");
            }
            func main() {
                for step in [1, 2048, 65536, 10000001, 50000010, 4294967297, 86400000000] {
                    exercise(-600 * step, step);
                    exercise(600 * step, -step);
                    exercise(-101, step);
                    exercise(9223372036854, step);
                }
                print(28);
            }
        '''
        for edits in (False, True):
            source = program.replace('EDIT', 'assert(!map_remove(a, other), "foreign removal");' if edits else '')
            self.assertEqual('#define SK_MAP_EDITS 1' in self.compile(source).emit_c(), edits)
            self.check([self.build(source, stress=True)], b'28\n')
            if ZIG and NODE:
                app = build_executable(self.compile(source), self.root / f'step{edits}.wasm', 'wasm32-wasi')
                self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], b'28\n')

    def test_counter_width_and_checked_addition(self):
        source = '''
            func calculate(n: Int, amount: Int, fresh: Bool) -> Int {
                var m: Map<I32, Int> = {};
                reserve(m, 1024);
                for i in 0..700 {
                    let key = to_i32(i - 350);
                    m[key] = get_or(m, key, 0) + n;
                }
                let id: I32 = if fresh { 999 } else { 0 };
                assert(map_remove(m, -1), "remove");
                let other = m;
                assert(other[0] == n && !has(m, -1), "initial value");
                m[id] = get_or(m, id, n) + amount;
                assert(other[-350] == n && other[349] == n, "neighbors");
                var total = 0;
                for k, v in other {
                    assert(v == if k == id { n + amount } else { n }, "restore");
                    total += 1;
                }
                assert(total == if fresh { 700 } else { 699 }, "length");
                return other[id];
            }
            func main() {
                if arg_count() > 0 {
                    print(calculate(parse_int(arg_at(0)), parse_int(arg_at(1)), arg_at(2) == "new"));
                    return;
                }
                for fresh in [true, false] {
                    print(calculate(0, 0, fresh));
                    print(calculate(-2147483647, -1, fresh));
                    print(calculate(2147483647, 1, fresh));
                    print(calculate(-2147483648, 1, fresh));
                    print(calculate(0, -9223372036854775808, fresh));
                    print(calculate(0, 9223372036854775807, fresh));
                }
            }
        '''
        expected = b'0\n-2147483648\n2147483648\n-2147483647\n-9223372036854775808\n9223372036854775807\n' * 2
        exe = self.build(source, stress=True)
        self.check([exe], expected)
        for op in ('new', 'hit'):
            for n, delta in ((1, (1 << 63) - 1), (-1, -(1 << 63))):
                run = subprocess.run([exe, str(n), str(delta), op], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70, b''), run.stderr)
                self.assertIn(b'Int addition overflow', run.stderr)
        if ZIG and NODE:
            app = build_executable(self.compile(source), self.root / 'counter.wasm', 'wasm32-wasi')
            self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], expected)

    def test_preloaded_compound_updates_widen_and_keep_the_missing_key_error(self):
        source = '''
            func change(m: Map<Int, Int>, key: Int, n: Int) {
                var shared = m;
                shared[key] += n;
                shared[key] -= 1;
            }
            func main() {
                var m: Map<Int, Int> = {};
                reserve(m, 1024);
                for i in 0..1000 { m[7 + i * 2048] = i; }
                for i in 0..4000 { change(m, 7 + (i % 1000) * 2048, 2); }
                let first = 7;
                if arg_count() == 1 {
                    let name = arg_at(0);
                    let low = -9223372036854775808;
                    if name == "plus" { m[first] += 9223372036854775807; }
                    if name == "minus" { m[first] -= low; }
                    if name == "missing" { m[8] += 0; }
                    if name == "same" { m[4294967303] -= 10; }
                    return;
                }
                m[first] -= 2147483652;
                assert(m[first] == -2147483648, "widen");
                m[first] += 2147483652;
                var n = 0;
                for k, v in m {
                    assert(v == n + 4 && k == 7 + 2048 * n, "source order");
                    if n == 0 { for i in 0..2000 { change(m, 7 + (i % 1000) * 2048, 1); } }
                    n += 1;
                }
                var ids: Map<U32, Int> = {};
                for i in 0..4096 { ids[to_u32(i)] = 1; }
                for i in 0..32768 { ids[to_u32(i % 4096)] += 2; }
                ids[0] += 2147483647;
                assert(ids[0] == 2147483664 && ids[4095] == 17, "unsigned key");
                print(n);
            }
        '''
        exe = self.build(source, stress=True)
        self.check([exe], b'1000\n')
        for arg, message in [('plus', b'Int addition overflow'), ('minus', b'Int subtraction overflow'),
                             ('missing', b'Map key not found'), ('same', b'Map key not found')]:
            result = subprocess.run([exe, arg], capture_output=True, timeout=10)
            self.assertEqual((result.returncode, result.stdout), (70, b''), result.stderr)
            self.assertIn(message, result.stderr)
        if ZIG and NODE:
            app = build_executable(self.compile(source), self.root / 'change.wasm', 'wasm32-wasi')
            self.check([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], b'1000\n')

    def test_all_shared_alignment_widths_check_low_bits_and_rebuild(self):
        # Each stride has exactly the advertised power of two as a factor.
        # The live interval crosses zero and is wider than 32 bits.
        source = '''
            func exercise(stride: Int, suffix: Int) {
                var m: Map<Int, Int> = {};
                var alias = m;
                reserve(m, 1024);
                for i in 0..850 { m[(i - 400) * stride + suffix] = i; }
                for j in 0..2 {
                    for i in 0..850 {
                        let id = (i - 400) * stride + suffix;
                        m[id] += i;
                        assert(!has(alias, id - 1) && !has(alias, id + 1), "low bits");
                        assert(get_or(m, id, -1) == i * (j + 2), "aligned sum");
                    }
                }
                let key = stride + suffix;
                assert(!map_remove(alias, key - 1), "unaligned miss");
                assert(map_remove(alias, key) && !has(m, key), "aligned removal");
                m[key] = get_or(m, key, 2) + 3;
                let next = key + 1;
                m[next] = get_or(m, next, 6) + 1;
                var n = 0;
                for k, v in alias {
                    if n < 849 {
                        let i = if n < 401 { n } else { n + 1 };
                        assert(k == (i - 400) * stride + suffix && v == 3 * i, "restored");
                    } else if n == 849 { assert(k == key && v == 5, "reinserted"); }
                    else { assert(k == next && v == 7, "unaligned"); }
                    assert(m[k] == v, "reachable");
                    n += 1;
                }
                assert(n == 851, "size");
            }
            func main() {
                var step = 1;
                for bits in 1..33 {
                    step *= 2;
                    let factor = if bits == 32 { 1500001 } else { 3000001 };
                    exercise(step * factor, step - 1);
                }
                print(32);
            }
        '''
        self.check([self.build(source, stress=True)], b'32\n')

    def test_different_windows_can_share_the_old_fingerprint(self):
        # The low word of b xor the folded high word equals a. In the
        # temporary 32-bit window both are distinct and fit at once.
        source = '''
            func main() {
                var m: Map<Int, Int> = {};
                reserve(m, 1024);
                for i in 0..700 {
                    let k = 4294966896 + i;
                    m[k] = get_or(m, k, 3) + i;
                }
                let a = 4294967295;
                let b = 5935498830;
                m[b] = get_or(m, b, 0) + 11;
                assert(m[a] == 402 && m[b] == 11, "projected keys");
                reserve(m, 4096);
                assert(m[a] == 402 && m[b] == 11, "restored keys");
                assert(map_remove(m, a) && !has(m, a) && m[b] == 11, "independent removal");
                var seen = 0;
                for k, v in m {
                    assert(m[k] == v, "reachable key");
                    seen += 1;
                }
                print(seen);
            }
        '''
        self.check([self.build(source, stress=True)], b'700\n')

    def test_insertion_limit_does_not_wrap_live_iteration_fences(self):
        source = '''
            func main() {
                var m: Map<U32, Int> = {};
                reserve(m, 8);
                let k: U32 = 0;
                m[k] = get_or(m, k, 10) + 1;
                m[k] = get_or(m, k, 20) + 1;
                for id, count in m { print(count); }
                assert(map_remove(m, k), "removed");
                if arg_count() == 0 { m[k] = get_or(m, k, 5) + 7; }
                else { m[k] = 12; }
            }
        '''
        # Reach the last valid insertion without billions of iterations.
        app = self.compile(source)
        code = app.emit_c()
        init = 'map->kind = kind;'
        self.assertEqual(code.count(init), 1)
        c = self.root / 'limit.c'
        c.write_text(code.replace(init, init + ' map->issued = (UINT64_MAX >> 1) - 1;'), 'ascii')
        exe = self.root / 'limit.exe'
        app.link(c, exe, 'native', ())
        for args in ([], ['store']):
            run = subprocess.run([exe, *args], capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout), (70, b'12\n'))
            self.assertIn(b'Map insertion limit reached', run.stderr)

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
