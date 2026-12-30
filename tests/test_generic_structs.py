import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


class GenericStructTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path)

    def run_program(self, text):
        try:
            compilation = self.compile(text)
        except CompileError as error:
            self.fail(error.format())
        exe = build_executable(compilation, self.root / 'main.exe')
        result = subprocess.run([exe], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_reordered_parameters_nested_fields_and_copy_semantics(self):
        output = self.run_program('''
            struct Request { payload: Box<Pair<String, Int>>; }
            struct Box<T> { item: T; }
            struct Pair<A, B> { first: A; second: B; }
            func flip<X, Y>(p: Pair<X, Y>) -> Pair<Y, X> {
                return Pair<Y, X> { first: p.second, second: p.first };
            }
            func wrap<V>(v: V) -> Box<V> { return Box<V> { item: v }; }
            func main() {
                let p: Pair<String, Int>=Pair<String, Int> { first: "abc", second: 7 };
                var r = Request { payload: wrap(p) };
                r.payload.item.second = 12;
                print(flip(r.payload.item).first);
                print(flip(flip(p)).second);
                print(wrap(wrap(p)).item.item.first);
                let x = p.second; let y = r.payload.item.second;
                print(x < y && y > x);
            }
        ''')
        self.assertEqual(output, b'12\n7\nabc\ntrue\n')

    def test_type_inference_through_maps_and_generic_fields(self):
        output = self.run_program('''
            struct Index<K, V> { data: Map<K, Array<V>>; }
            struct Pair<A, B> { left: A; right: B; }
            func lookup<K, X, Y>(i: Index<K, Pair<X, Y>>, key: K) -> Y {
                return i.data[key][0].right;
            }
            func main() {
                let idx = Index<String, Pair<Int, Bool>> { data: {} };
                var alias = idx.data;
                alias["k"] = [Pair<Int, Bool> { left: 1, right: true }];
                print(lookup(idx, "k"));
                let items: Map<String, Pair<Int, String>> = {
                    "a": Pair<Int, String> { left: 2, right: "yes" }
                };
                print(items["a"].right);
            }
        ''')
        self.assertEqual(output, b'true\nyes\n')

    def test_recursive_storage_through_arrays_is_finite(self):
        output = self.run_program('''
            struct Node<T> { value: T; children: Array<Node<T>>; }
            func leaf<T>(v: T) -> Node<T> { return Node<T> { value: v, children: [] }; }
            func main() {
                let n = Node<String> { value: "root", children: [leaf("child")] };
                print(n.children[0].value);
                print(len(leaf(7).children));
            }
        ''')
        self.assertEqual(output, b'child\n0\n')

    def test_layout_order_reuse_and_finite_permutation(self):
        program = self.compile('''
            struct Envelope<T> { root: Node<T, Bool>; }
            struct Node<X, Y> { key: X; edges: Array<Node<Y, X>>; }
            struct Unused<T> { payload: T; }
            func make<T>(key: T) -> Envelope<T> {
                return Envelope<T> { root: Node<T, Bool> { key: key, edges: [] } };
            }
            func main() {
                let a = make(1);
                let b = make(2);
                var children = a.root.edges;
                push(children, Node<Bool, Int> { key: true, edges: [b.root] });
                print(a.root.edges[0].edges[0].key);
            }
        ''')
        types = list(program.checked.struct_layouts)
        self.assertEqual({t for t in types if '<' in t},
                         {'Envelope<Int>', 'Node<Int, Bool>', 'Node<Bool, Int>'})
        self.assertLess(types.index('Node<Int, Bool>'), types.index('Envelope<Int>'))
        c = program.emit_c()
        self.assertNotIn('$', c)
        self.assertNotIn('Unused', c)
        self.assertEqual(len(re.findall(r'^struct sk_layout_\w+ \{', c, re.M)), 3)
        self.assertEqual(len(re.findall(r'^static .* sk_inst_\d+_make\(.*\) \{', c, re.M)), 1)
        exe = build_executable(program, self.root / 'graph.exe')
        self.assertEqual(subprocess.check_output([exe], timeout=10), b'2\n')

    def test_queue_preserves_fifo_over_pivot_alias_and_distinct_types(self):
        self.assertEqual(self.run_program('''
            import std.queue;
            struct Job { id: Int; }
            func main() {
                var jobs = [Job { id: 7 }, Job { id: 8 }];
                let q = std.queue.from_array(jobs);
                clear(jobs);
                let alias = q;
                print(std.queue.take(q).id);
                std.queue.add(alias, Job { id: 9 });
                print(std.queue.size(q));
                print(std.queue.take(q).id);
                print(std.queue.take(alias).id);
                print(std.queue.size(q));
                let names = std.queue.Queue<String> { incoming: [], outgoing: [] };
                std.queue.add(names, "next");
                print(std.queue.take(names));
            }
        '''), b'7\n2\n8\n9\n0\nnext\n')

    def test_same_names_in_two_modules_keep_their_own_layout_and_visibility(self):
        (self.root / 'a.sak').write_text('''
            pub struct Box<T> { value: T; }
            pub func make<T>(v: T) -> Box<T> { return Box<T> { value: v }; }
            pub func unpack<T>(v: Box<T>) -> T { return v.value; }
        ''', encoding='utf-8')
        (self.root / 'b.sak').write_text('''
            pub struct Box<T> { count: Int; items: Array<T>; }
        ''', encoding='utf-8')
        output = self.run_program('''
            import a; import b;
            struct Local { name: String; }
            func main() {
                let p = b.Box<Int> { count: 2, items: [1, 42] };
                let x: a.Box<Int> = a.make(p.items[1]);
                print(a.unpack(x));
                print(a.unpack(a.make(Local { name: "mine" })).name);
            }
        ''')
        self.assertEqual(output, b'42\nmine\n')
        with self.assertRaisesRegex(CompileError, 'ambiguous'):
            self.compile('import a; import b; func main() { let v = Box<Int> { value: 1 }; }')
        with self.assertRaisesRegex(CompileError, 'expected a.Box<T>, found b.Box<Int>'):
            self.compile('import a; import b; func main() { a.unpack(b.Box<Int> { count: 0, items: [] }); }')

    def test_struct_literals_cannot_infer_private_types_from_empty_containers(self):
        (self.root / 'peers.sak').write_text('''
            struct State { id: Int; }
            pub struct Peer { slots: Array<State>; }
            pub struct Table<T> { value: T; rows: Map<Int, Array<State>>; }
            pub func create() -> Peer { return Peer { slots: [State { id: 8 }] }; }
            pub func id(p: Peer) -> Int { return p.slots[0].id; }
        ''', encoding='utf-8')
        for expr in ('peers.Peer { slots: [] }', 'peers.Table<Int> { value: 9, rows: {} }',
                     'peers.Table<Int> { rows: {0: []}, value: 9 }'):
            with self.subTest(expr=expr), self.assertRaisesRegex(CompileError, "struct 'State' is private"):
                self.compile('import peers; func main() { let p = ' + expr + '; }')
        (self.root / 'wrap.sak').write_text('''
            pub struct Box<T> { items: Array<T>; }
            pub func wrap<T>(v: T) -> Box<T> { return Box<T> { items: [v] }; }
        ''', encoding='utf-8')
        self.assertEqual(self.run_program('''
            import wrap; import peers;
            struct Local { n: Int; }
            func main() {
                print(peers.id(wrap.wrap(peers.create()).items[0]));
                print(wrap.wrap(Local { n: 5 }).items[0].n);
            }
        '''), b'8\n5\n')

    def test_hidden_argument_of_public_wrapper_cannot_leak(self):
        (self.root / 'secret.sak').write_text('''
            struct Hidden { id: Int; }
            pub struct Box<T> { values: Array<T>; }
            pub func create() -> Box<Hidden> { return Box<Hidden> { values: [] }; }
            pub func nested() -> Map<String, Array<Box<Array<Hidden>>>> { return {}; }
        ''', encoding='utf-8')
        for name in ('create', 'nested'):
            with self.subTest(name=name), self.assertRaisesRegex(CompileError, "struct 'Hidden' is private"):
                self.compile('import secret; func main() { let hidden = secret.' + name + '(); }')

    def test_mutually_recursive_generic_structs_behind_maps(self):
        self.assertEqual(self.run_program('''
            struct Group<T> { entries: Map<String, Entry<T>>; }
            struct Entry<U> { name: U; children: Group<U>; }
            func main() {
                let root = Group<String> { entries: {} };
                var entries = root.entries;
                entries["here"] = Entry<String> { name: "node", children: root };
                print(root.entries["here"].children.entries["here"].name);
            }
        '''), b'node\n')

    def test_wrong_parameters_invalid_unused_declarations_and_substituted_key(self):
        for program, diagnostic in [
            ('struct Bad<T, T> {}', 'duplicate type parameter'),
            ('struct Bad<IntResult> {}', 'reserved'),
            ('struct Bad<T> { value: NotFound; }', 'unknown type'),
            ('struct A { item: Box; }', 'expects 1 type argument'),
            ('struct A { item: Box<Int, Bool>; }', 'expects 1 type argument'),
            ('struct C {} struct A { item: C<Int>; }', 'expects 0 type arguments'),
            ('struct A { item: Box<Unit>; }', 'Unit'),
            ('struct Dict<K> { m: Map<K, String>; } struct A { x: Array<Dict<Float>>; }', 'Map key'),
            ('func f<T>(t: T) -> Box<T> { return Box<T> { value: 1 }; }', 'expected T, found Int'),
            ('func f() { let x = Box<Int> { value: false }; }', 'expected Int, found Bool'),
            ('func f<T>(a: Box<T>, b: T) {} func g() { f(Box<Int> { value: 1 }, false); }',
             'expected Int, found Bool'),
        ]:
            with self.subTest(program=program), self.assertRaisesRegex(CompileError, diagnostic):
                self.compile('struct Box<T> { value: T; } ' + program + ' func main() {}')

    def test_recursive_layouts_and_unbounded_specialization_are_rejected(self):
        for decl in [
            'struct A<T> { x: A<T>; }',
            'struct A<T> { x: Box<A<T>>; }',
            'struct A<T> { x: B<T>; } struct B<U> { y: A<U>; }',
            'struct A<T> { x: A<Array<T>>; }',
            'struct A<T> { x: Array<B<T>>; } struct B<U> { y: A<Box<U>>; }',
            'func grow<T>(v: T) { grow(Box<T> { value: v }); }',
        ]:
            with self.subTest(decl=decl), self.assertRaisesRegex(CompileError, 'recursive.*type'):
                self.compile('struct Box<T> { value: T; } ' + decl + ' func main() {}')
