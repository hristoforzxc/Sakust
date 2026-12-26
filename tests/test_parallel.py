"""Ordered parallel transforms, including actual overlap and cross-heap lifetimes."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))


class ParallelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust map ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'main.sak'

    def compile(self, text):
        self.source.write_text(text, encoding='utf-8')
        return compile_source_file(self.source)

    def build(self, text, *, stress=False, fail_second_launch=False):
        program = self.compile(text)
        c = self.root / 'generated.c'
        source = program.emit_c()
        if fail_second_launch:
            # Keep the first OS thread alive. The caller must handle all
            # unlaunched ranges without reissuing that thread's requests.
            launch = 'sk_launch(&parts[started])'
            self.assertEqual(source.count(launch), 1)
            source = source.replace(launch, 'started != 1 && ' + launch)
        c.write_text(('#define SK_GC_STRESS 1\n' if stress else '') + source, encoding='ascii')
        exe = self.root / 'app.exe'
        program.link(c, exe, 'native', ())
        return exe

    def output(self, *command):
        p = subprocess.run(command, cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (0, b''), p.stderr)
        return p.stdout

    def test_order_and_exactly_once_evaluation_even_with_empty_input(self):
        exe = self.build('''
            func data() -> Array<Int> { print("data"); return [3, -5, 2, 1, -1, 10, 0]; }
            func workers() -> Int { print("workers"); return parse_int(arg_at(0)); }
            func square(n: Int) -> Int { return n * n; }
            func main() {
                for x in parallel_map(data(), workers(), square) { print(x); }
                print(len(parallel_map([], 3, square)));
            }
        ''')
        for workers in ('1', '2', '3', '64'):
            self.assertEqual(self.output(exe, workers), b'data\nworkers\n9\n25\n4\n1\n1\n100\n0\n0\n')

    def test_borrowed_views_and_worker_owned_graphs_survive_further_collections(self):
        exe = self.build('''
            struct Input { name: String; raw: Bytes; }
            struct Row { label: String; raw: Bytes; values: Map<String, Array<String>>; }
            func convert(item: Input) -> Row {
                var parts: Array<String> = [];
                for j in 0..6 { push(parts, item.name + "-" + str(j)); }
                return Row { label: trim(item.name), raw: slice(item.raw, 1, 3), values: {item.name: parts} };
            }
            func batch() -> Array<Row> {
                let text = copy_text("  чай  ");
                let shared = Input { name: text, raw: bytes_from([3, 0, 255, 7]) };
                var items: Array<Input> = [];
                for i in 0..49 { push(items, shared); }
                return parallel_map(items, 4, convert);
            }
            func suffix(s: String) -> String { return slice(s, 1, len(s)); }
            func main() {
                let rows = batch();
                var x = parallel_map(["!" + rows[0].label, "!" + rows[48].label], 2, suffix);
                for i in 0..8 { x = parallel_map(["!" + x[1], "!" + x[0]], 2, suffix); }
                print(join(x, ":"));
                for row in rows {
                    assert(row.label == "чай" && row.raw == bytes_from([0,255]), "borrowed views");
                    print(row.values["  чай  "][5]);
                }
            }
        ''', stress=True)
        self.assertEqual(self.output(exe), ('чай:чай\n' + '  чай  -5\n' * 49).encode())

    def test_private_readers_survive_collection_and_keep_the_callers_pending_writes(self):
        (self.root / 'input').write_bytes('skip\r\nчай\n42\n'.encode())
        source = '''
            import std.fs;
            func one(path: String) -> String {
                let opened = std.fs.open(path);
                assert(opened.ok, opened.error);
                assert(std.fs.line(opened.value, 16).value == "skip", "head");
                for i in 0..3 { assert(len(copy_text(str(i))) == 1, "gc"); }
                let keep = std.fs.line(opened.value, 20).value;
                assert(decode_utf8(std.fs.read(opened.value, 2).value) == "42", "tail");
                // No explicit close. A worker must release the file after each item.
                return keep;
            }
            func main() {
                let file = std.fs.open(arg_at(0)).value;
                let writer = std.fs.stage(arg_at(1)).value;
                assert(std.fs.line(file, 16).value == "skip", "caller head");
                var paths: Array<String> = [];
                for i in 0..50 { push(paths, copy_text(arg_at(0))); }
                for n in [1, 5] {
                    let values = parallel_map(paths, n, one);
                    for item in values { assert(item == "чай", "worker slice"); }
                }
                assert(std.fs.text(writer, std.fs.line(file, 20).value).ok, "writer");
                assert(std.fs.close(file).ok && std.fs.commit(writer).ok, "commit");
                print("done");
            }
        '''
        exe = self.build(source, stress=True, fail_second_launch=True)
        self.assertEqual(self.output(exe, 'input', 'native'), b'done\n')
        self.assertEqual((self.root / 'native').read_bytes(), 'чай'.encode())
        if ZIG and shutil.which('node'):
            module = build_executable(self.compile(source), self.root / 'map.wasm', 'wasm32-wasi')
            self.assertEqual(self.output('node', '--no-warnings', ROOT / 'tests/wasi.cjs', module,
                                         '/data/input', '/data/wasi'), b'done\n')
            self.assertEqual((self.root / 'wasi').read_bytes(), 'чай'.encode())

    def test_no_file_handle_can_cross_the_parallel_map_boundary(self):
        for source, error in [
            ('func one(p:String)->std.fs.OpenResult{return std.fs.open(p);}', 'cannot return std.fs.Reader'),
            ('func one(p:String)->Array<std.fs.Reader>{return [std.fs.open(p).value];}',
             'cannot return std.fs.Reader'),
            ('func one(p:String)->Bool{return std.fs.stage(p).ok;}', 'cannot call extern .*std.fs.stage'),
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(CompileError, error):
                self.compile('import std.fs; ' + source + ' func main(){parallel_map(["input"],1,one);}')

    def test_generic_workers_in_imported_modules_and_specialized_callers(self):
        (self.root / 'ops.sak').write_text('''
            pub func twice<T: Number>(x: T) -> T { return x + x; }
            pub func echo<T>(x: T) -> T { return x; }
        ''', encoding='utf-8')
        exe = self.build('''
            import ops;
            func doubles<T: Number>(x: Array<T>) -> Array<T> { return parallel_map(x, 3, ops.twice); }
            func main() {
                print(doubles([1, 2, 3])[2]); print(doubles([1.25, 2.5])[0]);
                print(parallel_map([false, true], 2, ops.echo)[1]);
                print(parallel_map(["a" + "b"], 1, ops.echo)[0]);
            }
        ''')
        self.assertEqual(self.output(exe), b'6\n2.5\ntrue\nab\n')

    def test_worker_contract_is_checked_through_imports_recursion_and_struct_fields(self):
        (self.root / 'ops.sak').write_text('''
            func hidden(x: Int) -> Int { return x; }
            pub func outer(x: Int) -> Int { return inner(x); }
            func inner(x: Int) -> Int { if x > 0 { return outer(x - 1); } print(x); return 0; }
        ''', encoding='utf-8')
        for declaration, call, reason in [
            ('', '1, 2, f', 'Array'),
            ('', '[1], true, f', 'Int'),
            ('', '[1], 2, f(1)', 'function name'),
            ('', '[1], 2, unknown', 'unknown function'),
            ('', '[1], 2, ops.hidden', 'private'),
            ('', '[1], 2, ops.outer', 'print'),
            ('', '[1], 2, f, f', '3 arguments'),
            ('func g(x: Int) {}', '[1], 2, g', 'Unit'),
            ('func g(x: Int, y: Int) -> Int {return y;}', '[1], 2, g', 'expects 2 arguments, found 1'),
            ('func g(x: Float) -> Int {return 0;}', '[1], 2, g', 'Float'),
            ('func g(x: Int) -> Int {return len(read_stdin());}', '[1], 2, g', 'read_stdin'),
            ('extern func g(x: Int) -> Int;', '[1], 2, g', 'extern'),
            ('func g(x: Int) -> Int {return parallel_map([x], 1, f)[0];}', '[1], 2, g', 'nested'),
            ('func g(x: Array<Int>) -> Int {return pop(x);}', '[[1]], 2, g', 'Array'),
            ('func same<T>(x: T) -> T {return x;} '
             'func batch<T>(xs: Array<T>) -> Array<T> {return parallel_map(xs, 2, same);} '
             'func alias(){batch([[1]]);}', '[1], 2, f', 'cannot share Array'),
            ('func g(x: Int) -> Bool {return try_write_bytes("file", bytes_from([x])).ok;}',
             '[1], 2, g', 'try_write_bytes'),
            ('func g(x: Int) -> String {return {1: try_read_line().value}[1];}',
             '[1], 2, g', 'try_read_line'),
            ('struct Box<T>{ v: T; } func g(x: Box<Map<Int, Bool>>) -> Bool {return x.v[1];}',
             '[Box<Map<Int,Bool>> { v: {1:true} }], 2, g', 'Map'),
            ('import std.sqlite; func g(x: Int) -> Bool {return std.sqlite.open(":memory:").ok;}',
             '[1], 2, g', 'sqlite'),
            ('import std.sqlite; func g(x: std.sqlite.PrepareResult) -> Bool {return x.ok;}',
             '[std.sqlite.prepare_exec(std.sqlite.open_temporary().value, "BEGIN")], 2, g',
             'cannot share std.sqlite.Statement'),
            ('import std.csv_stream; func g(x: std.csv_stream.Reader) -> Int {return 0;}',
             '[std.csv_stream.stdin()], 2, g', 'cannot share'),
            ('import std.csv_stream; func g(x: Int) -> Bool {var row: Array<String> = []; '
             'return std.csv_stream.next(std.csv_stream.stdin(), row, x).ok;}',
             '[1], 2, g', 'cannot call extern .*csv_stream'),
        ]:
            with self.subTest(call=call, declaration=declaration):
                with self.assertRaisesRegex(CompileError, reason):
                    self.compile('import ops; func f(n: Int) -> Int {return n;} ' + declaration +
                                 ' func main() {parallel_map(' + call + ');}')

    def test_invalid_limits_and_fatal_worker_errors_do_not_publish_partial_results(self):
        exe = self.build('''
            func divide(n: Int) -> Int { return 10 / n; }
            func main() {
                let workers = parse_int(arg_at(0));
                let result = parallel_map([1, 2, 0, 4], workers, divide);
                print(result[0]);
            }
        ''')
        for workers in ('0', '-1', '65', '4294967297', '2'):
            p = subprocess.run([exe, workers], capture_output=True, timeout=8)
            self.assertEqual((p.returncode, p.stdout), (70, b''), p.stderr)
            self.assertIn(b'division by zero' if workers == '2' else b'1..64', p.stderr)

    def test_cyclic_results_keep_their_own_back_edges_after_join(self):
        exe = self.build('''
            struct Node { label: String; edges: Array<Node>; }
            func cycle(n: Int) -> Node {
                var edges: Array<Node> = [];
                let result = Node { label: "node " + str(n), edges: edges };
                push(edges, result);
                return result;
            }
            func main() {
                let keep = parallel_map([8, 7, 6, 5, 4, 3, 2, 1], 3, cycle);
                for i in 0..20 { let discard = parallel_map([i, i + 1, i + 2], 3, cycle); }
                for node in keep { print(node.edges[0].edges[0].label); }
            }
        ''', stress=True)
        self.assertEqual(self.output(exe), ''.join(f'node {i}\n' for i in range(8, 0, -1)).encode())

    def test_pool_reuses_slots_after_partial_launch_and_joins_on_return(self):
        # Fail the second launch once, then alternate batch widths, callbacks
        # and output layouts. The next large batch must fill all seven slots.
        program = self.compile('''
            func inc(n: Int) -> Int { return n + 1; }
            func label(n: Int) -> String { return "n=" + str(n); }
            func main() -> Int {
                var xs = [1, 2, 3, 4, 5, 6, 7, 8];
                let keep = parallel_map(xs, 8, label);
                for round in 0..240 {
                    let n = round % 8 + 1;
                    xs = parallel_map(xs, n, inc);
                    let labels = parallel_map(xs, 9 - n, label);
                    for i in 0..8 {
                        assert(labels[i] == label(i + 2 + round), "wrong range or worker");
                    }
                    assert(len(parallel_map([], 64, label)) == 0, "empty");
                }
                print(join(keep, " "));
                return 0;
            }
        ''')
        source = program.emit_c()
        for needle, replacement in [
            ('static bool sk_pool_stopping;', 'static bool sk_pool_stopping; static int tries, joins;'),
            ('if (!sk_thread_launch(&slot->thread', 'if (++tries == 2 || !sk_thread_launch(&slot->thread'),
            ('if (!sk_thread_join(sk_pool_slots[i].thread))', '++joins; if (!sk_thread_join(sk_pool_slots[i].thread))'),
            ('    sk_parallel_shutdown();', '    sk_parallel_shutdown(); printf("%d %d\\n", tries, joins);'),
        ]:
            self.assertEqual(source.count(needle), 1)
            source = source.replace(needle, replacement)
        c = self.root / 'pool.c'
        c.write_text('#define SK_GC_STRESS 1\n' + source, 'ascii')
        exe = self.root / 'pool.exe'
        program.link(c, exe, 'native', ())
        self.assertEqual(self.output(exe), b'n=1 n=2 n=3 n=4 n=5 n=6 n=7 n=8\n8 7\n')

    def test_jsonl_command_keeps_the_valid_prefix_across_batch_boundaries(self):
        exe = build_executable(compile_source_file(ROOT / 'examples/jsonl_get.sak'), self.root / 'select.exe')
        def encode(v):
            return json.dumps(v, ensure_ascii=False, separators=(',', ':')).encode()
        values = [None, False, 'чай\n☕', 123456789012345678901, [1, 2], {'nested': 'a"b'}]
        rows = [values[i % len(values)] for i in range(1031)]
        data = b'\r\n'.join(encode({'a/b': [row]}) for row in rows)
        expected = b''.join(encode(row) + b'\n' for row in rows)
        for workers in ('1', '3', '8'):
            run = subprocess.run([exe, workers, '/a~1b/0'], input=data, capture_output=True, timeout=20)
            self.assertEqual((run.returncode, run.stderr, run.stdout), (0, b'', expected))
        for extra, why in [(b'{}\n{', b'pointer'), (b'{\n{}', b'JSON'), (b'\xff', b'UTF-8'),
                           (b'1' * 65537, b'limit'), (b'{\n' + b'z' * 65537, b'JSON')]:
            with self.subTest(why=why):
                run = subprocess.run([exe, '4', '/a~1b/0'], input=data + b'\n' + extra,
                                     capture_output=True, timeout=20)
                self.assertEqual((run.returncode, run.stdout), (1, expected))
                self.assertIn(b'line 1032: ', run.stderr)
                self.assertIn(why, run.stderr)
        for args, data, code, out in [([], b'', 2, b''), (['0'], b'1', 2, b''), (['65'], b'', 2, b''),
                                      (['4'], b'', 0, b''), (['2'], b'1.2300e9\n-0', 0, b'1.2300e9\n-0\n')]:
            run = subprocess.run([exe, *args], input=data, capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout), (code, out), run.stderr)

    def test_two_http_workers_really_overlap_without_exceeding_limit(self):
        self.check_overlap(2)

    def test_partial_thread_launch_does_not_repeat_or_skip_http_requests(self):
        self.check_overlap(4, fail_second_launch=True)

    def check_overlap(self, workers, *, fail_second_launch=False):
        exe = self.build('''
            import std.http;
            func fetch(path: String) -> String {
                let r = std.http.get(arg_at(0) + path, 128, 5000);
                assert(r.ok, r.error);
                return decode_utf8(r.body);
            }
            func main() {
                let n = parse_int(arg_at(1));
                print(join(parallel_map(["/a", "/b", "/c", "/d"], n, fetch), ","));
            }
        ''', stress=True, fail_second_launch=fail_second_launch)
        gate = threading.Barrier(2, timeout=3)
        lock = threading.Lock()
        seen = []
        active = peak = 0

        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                    seen.append(self.path)
                try:
                    if not fail_second_launch or self.path in ('/a', '/b'):
                        gate.wait()
                    body = self.path.upper().encode()
                except threading.BrokenBarrierError:
                    body = b'no overlap'
                finally:
                    with lock:
                        active -= 1
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(('127.0.0.1', 0), Peer) as server:
            t = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            t.start()
            try:
                actual = self.output(exe, f'http://127.0.0.1:{server.server_port}', str(workers))
            finally:
                server.shutdown()
                t.join(5)
        self.assertEqual(actual, b'/A,/B,/C,/D\n')
        self.assertEqual(peak, 2)
        self.assertCountEqual(seen, ['/a', '/b', '/c', '/d'])

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_runs_the_same_transform_serially(self):
        module = self.compile('''
            func label(x: String) -> String { return "[" + x + "]"; }
            func main() {print(join(parallel_map(["one", "ёж", ""], 4, label), " "));}
        ''')
        wasm = build_executable(module, self.root / 'out.wasm', 'wasm32-wasi')
        self.assertEqual(self.output('node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm),
                         '[one] [ёж] []\n'.encode())
