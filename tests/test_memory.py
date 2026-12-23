import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import compile_source_file
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
METER = Path(__file__).with_name('heap_meter.h').read_text(encoding='ascii')


class HeapTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def run_metered(self, source, expected, data=b'', *args, stress=False):
        if isinstance(source, str):
            path = self.root / 'main.sak'
            path.write_text(source, encoding='utf-8')
            source = path
        c = self.root / 'meter.c'
        exe = self.root / 'meter.exe'
        flags = '#define SK_GC_STRESS 1\n' if stress else ''
        c.write_text(flags + METER + '\n' + compile_source_file(source).emit_c(), encoding='ascii')
        compile_c_file(c, exe)
        result = subprocess.run([exe, *args], input=data, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        report = re.fullmatch(rb'heap peak=(\d+) live=0\s*', result.stderr)
        self.assertIsNotNone(report, result.stderr)
        self.assertLess(int(report[1]), 2 * 1024 * 1024)

    def test_indexed_words_and_lines_stream_without_an_array_of_views(self):
        self.run_metered('''
            func main() {
                let data = read_stdin();
                var count = 0;
                for i, token in words(data) { count = i + len(token); }
                print(count);
                for i, line in lines(data) { count = i + len(line); }
                print(count);
            }
        ''', b'120000\n120000\n', b'x\n' * 120000)

    def test_indexed_aggregate_survives_overwrite_and_collection(self):
        self.run_metered('''
            struct Item { name: String; }
            func copy(s: String) -> String { return copy_text(s); }
            func main() {
                var values = [Item { name: copy("saved") }];
                for i, current in values {
                    values[i] = Item { name: copy("other") };
                    defer print(current.name);
                    print(copy(values[i].name));
                    print(copy(current.name));
                }
                for i, s in words(copy("left right")) { print(copy(s) + str(i)); }
            }
        ''', b'other\nsaved\nsaved\nleft0\nright1\n', stress=True)

    def test_tail_uses_bounded_storage_for_discarded_lines(self):
        data = b'ignored\r\n' * 100000 + 'one\ntwo\r\nёж'.encode()
        self.run_metered(ROOT / 'examples/tail_lines.sak', 'one\ntwo\nёж\n'.encode(), data, '3')

    def test_propagated_error_releases_input_before_deferred_allocation(self):
        self.run_metered('''
            import std.result;
            func failure(s: String) -> Result<Int, String> {
                return Result<Int, String>::Err(copy_text(slice(s, 0, 3)));
            }
            func cleanup() {
                let line = try_read_line_limit(1200000);
                assert(line.ok, line.error);
                print(len(line.value));
            }
            func work() -> Result<Bool, String> {
                defer cleanup();
                return Result<Bool, String>::Ok(failure(try_read_line_limit(1200000).value)? == 0);
            }
            func main() {
                match work() { Err(problem) { print(problem); } Ok(v) { print(v); } }
            }
        ''', b'1100000\nbad\n', b'bad' + b'a' * 1099997 + b'\n' + b'b' * 1100000 + b'\n', stress=True)

    def test_propagation_keeps_only_registered_captures_and_error_during_cleanup(self):
        self.run_metered('''
            import std.result;
            func consume(text: String, n: Int) { print(len(text) + n); }
            func read_again() {
                let line = try_read_line_limit(1200000);
                assert(line.ok, line.error);
                print(len(line.value));
            }
            func attempt(register: Bool) -> Result<Int, String> {
                defer print(copy_text("still here"));
                defer read_again();
                if register {
                    defer consume(try_read_line_limit(1200000).value, std.result.integer("x")?);
                } else {
                    consume(try_read_line_limit(1200000).value, std.result.integer("x")?);
                }
                return Result<Int, String>::Ok(0);
            }
            func main() {
                for flag in [false, true] {
                    match attempt(flag) { Ok(n) { print(n); } Err(s) { print(s); } }
                }
            }
        ''', b'1100000\nstill here\ninvalid decimal Int\n' * 2, (b'a' * 1100000 + b'\n') * 4, stress=True)

    def test_owned_keys_release_large_input_buffers(self):
        self.run_metered('''
            func main() {
                var counts: Map<String, Int> = {};
                while true {
                    let line = try_read_line();
                    if !line.ok { eprint(line.error); return; }
                    if line.done { break; }
                    let key = copy_text(slice(line.value, 0, 4));
                    counts[key] = get_or(counts, key, 0) + 1;
                }
                print(len(counts)); print(counts["0123"]);
            }
        ''', b'800\n1\n', b''.join(b'%04d' % i + b'x' * 4000 + b'\n' for i in range(800)))

    def test_line_limit_drains_oversized_records_and_can_resume(self):
        self.run_metered('''
            func main() {
                assert(!try_read_line_limit(-1).ok, "negative limit accepted");
                let empty = try_read_line_limit(0);
                assert(empty.ok && !empty.done && empty.value == "", "empty record");
                for i in 0..4 {
                    let line = try_read_line_limit(4);
                    if line.ok { print(line.value); } else { print(line.error); }
                }
                let eof = try_read_line_limit(0);
                assert(eof.ok && eof.done, "EOF");
            }
        ''', 'line exceeds byte limit\nёж\nline exceeds byte limit\nlast\n'.encode(),
            b'\n' + b'x' * 3000000 + '\r\nёж\rёжя\nlast'.encode())

    def test_garbage_cycles_and_transitive_slices(self):
        self.run_metered('''
            struct Tree<T> { label: T; next: Array<Tree<T>>; }
            func cycle(text: String) -> Tree<String> {
                var children: Array<Tree<String>> = [];
                let node = Tree<String> { label: text, next: children };
                push(children, node);
                return node;
            }
            func build(i: Int) -> Map<String, Array<Tree<String>>> {
                let text = "key-" + str(i) + ": value-" + str(i) + " ";
                let fields = split(text, ":");
                return {fields[0]: [cycle(trim(fields[1]))]};
            }
            func main() {
                var keep = build(0);
                let first = keep;
                for i in 1..20000 { keep = build(i); }
                print(first["key-0"][0].next[0].label);
                print(keep["key-19999"][0].label);
            }
        ''', b'value-0\nvalue-19999\n')

    def test_collection_inside_expressions_keeps_caller_and_iterator_alive(self):
        self.run_metered('''
            struct Pair { a: String; b: String; }
            func churn(i: Int) -> String {
                for j in 0..4 { let garbage = [str(j) + ":" + str(i)]; }
                return "n" + str(i);
            }
            func combine(left: String, right: String) -> String { return left + right; }
            func main() {
                let x = slice(read_stdin(), 1, 5);
                {
                    let x = combine(churn(1), churn(2));
                    let p = Pair { a: churn(3), b: churn(4) };
                    print(x + p.a + p.b);
                }
                var items = [churn(5), churn(6)];
                for item in items {
                    items[0] = churn(7);
                    if item == "n5" && churn(8) == "n8" { print(item); continue; }
                    print(item); break;
                }
                for s in words("a b " + churn(9)) { print(s + churn(0)); }
                let rows = lines(churn(1) + "\\n" + churn(2));
                print(join(rows, churn(0)));
                print(x);
            }
        ''', 'n1n2n3n4\nn5\nn6\nan0\nbn0\nn9n0\nn1n0n2\nёж\n'.encode(),
                         '!ёж?'.encode(), stress=True)

    def test_deep_live_chain_uses_an_iterative_mark_stack(self):
        self.run_metered('''
            struct Node { n: Int; children: Array<Node>; }
            func main() {
                var node = Node { n: 0, children: [] };
                for i in 1..12501 { node = Node { n: i, children: [node] }; }
                var total = 0;
                while len(node.children) > 0 {
                    total = total + node.n;
                    node = node.children[0];
                }
                print(total);
            }
        ''', b'78131250\n')

    def test_deferred_slices_expire_per_iteration_and_only_results_stay_rooted(self):
        self.run_metered('''
            func save(out: Array<String>, value: String) {
                clear(out);
                push(out, copy_text(value));
            }
            func make(n: Int) -> String { return "#" + str(n) + "!"; }
            func last() -> String {
                var out: Array<String> = [];
                for i in 0..10000 {
                    let line = try_read_line_limit(2048);
                    assert(line.ok && !line.done, "line");
                    defer save(out, slice(line.value, 1000, 1004));
                    if i % 2 == 0 { continue; }
                    let garbage = make(i);
                }
                defer save(out, "changed");
                return make(parse_int(out[0]));
            }
            func main() { print(last()); }
        ''', b'#9999!\n', b''.join(b'x' * 1000 + b'%04d\n' % i for i in range(10000)), stress=True)

    def test_match_retains_only_the_result_not_the_input_to_its_producer(self):
        # Each record fits the meter's budget, but the two together do not.
        self.run_metered('''
            enum Outcome { Size(Int); Error(String); }
            func measure(line: LineResult) -> Outcome {
                if !line.ok { return Outcome::Error(line.error); }
                return Outcome::Size(len(line.value));
            }
            func next_size() -> Int {
                let line = try_read_line_limit(1200000);
                assert(line.ok, line.error);
                return len(line.value);
            }
            func main() {
                match measure(try_read_line_limit(1200000)) {
                    Size(n) { print(n + next_size()); }
                    Error(message) { print(message); }
                }
            }
        ''', b'2200000\n', (b'x' * 1100000 + b'\n') * 2, stress=True)

    def test_variant_cycles_release_dead_graphs_and_trace_swapped_type_parameters(self):
        self.run_metered('''
            enum Node<A, B> { End; Label(A); Next(Array<Node<B, A>>); }
            func cycle(i: Int) -> Node<Int, String> {
                var edge: Array<Node<String, Int>> = [];
                let root = Node<Int, String>::Next(edge);
                push(edge, Node<String, Int>::Next([root]));
                push(edge, Node<String, Int>::Label(trim(" " + str(i) + " ")));
                return root;
            }
            func show(root: Node<Int, String>) {
                match root {
                    End {} Label(n) {}
                    Next(edge) {
                        match edge[1] { End {} Next(xs) {} Label(s) { print(s); } }
                    }
                }
            }
            func main() {
                let first = cycle(0);
                var last = Node<Int, String>::End;
                for i in 1..10000 { last = cycle(i); }
                show(first); show(last);
            }
        ''', b'0\n9999\n', stress=True)
