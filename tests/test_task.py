"""Typed background work, resource lifetime and overlap with the main thread."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import NativeCompilerError
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / 'tests/tasks.sak'


class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust tasks ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'main.sak'

    def compile(self, text):
        self.source.write_text(text, 'utf-8')
        try:
            return compile_source_file(self.source)
        except CompileError as exc:
            self.fail(exc.format())

    def build(self, text, *, fail_first=False):
        program = self.compile(text)
        source = program.emit_c()
        if '#define SK_TASK_FS 1' in source:
            site = 'sk_task_set(&job->done);'
            self.assertEqual(source.count(site), 1)
            source = source.replace(site, 'if (sk_fs_all) sk_runtime_error("reader left open"); ' + site)
        if fail_first:
            target = 'sk_thread_launch(&job->thread, sk_task_main, job)'
            self.assertEqual(source.count(target), 1)
            source = source.replace(target, '(job->id != 1 && ' + target + ')')
        c, exe = self.root / 'app.c', self.root / 'app.exe'
        c.write_text('#define SK_GC_STRESS 1\n' + source, 'ascii')
        program.link(c, exe, 'native', ())
        return exe

    def output(self, exe, *args):
        proc = subprocess.run([exe, *args], input=b'', capture_output=True, cwd=self.root, timeout=15)
        self.assertEqual((proc.returncode, proc.stderr), (0, b''), proc.stderr)
        return proc.stdout

    def test_borrowed_input_cyclic_output_cancellation_and_normal_shutdown(self):
        self.assertEqual(self.output(self.build(PROBE.read_text('utf-8'))), b'42\n')

    def test_generic_result_and_copied_handle_are_consumed_once(self):
        (self.root / 'ops.sak').write_text('pub func wrap<T>(v: T) -> Array<T> { return [v, v]; }', 'utf-8')
        exe = self.build('''
            import std.task; import std.result; import ops;
            func next() -> String { print("input"); return "a" + arg_at(0); }
            func duplicate<T>(item: T) -> Result<Array<T>, String> {
                let job = task_start(item, ops.wrap)?;
                let copy = job;
                let values = std.task.join(job)?;
                let replacement = task_start(item, ops.wrap)?;
                match std.task.join(copy) {
                    Ok(unexpected) { assert(false, "old handle reused"); }
                    Err(why) { print(why); }
                }
                assert(!std.task.discard(copy), "old handle still live");
                assert(std.task.discard(replacement), "could not discard");
                return ::Ok(values);
            }
            func main() {
                match duplicate(next()) { Ok(a) { print(join(a, ":")); } Err(e) { assert(false,e); } }
                match duplicate(9) { Ok(a) { print(a[1]); } Err(e) { assert(false,e); } }
            }
        ''')
        self.assertEqual(self.output(exe, 'b'), b'input\nclosed task\nab:ab\nclosed task\n9\n')

    def test_limit_counts_completed_but_unclaimed_tasks_and_slots_can_be_reused(self):
        exe = self.build('''
            import std.task; import std.result;
            func square(x: Int) -> Int { return x*x; }
            func run() -> Result<Int, String> {
                var jobs: Array<Task<Int>> = [];
                for i in 0..64 { push(jobs, task_start(i, square)?); }
                match task_start(80, square) {
                    Ok(extra) { assert(false, "limit exceeded"); }
                    Err(why) { print(why); }
                }
                var total = 0;
                while len(jobs) > 0 { total = total + std.task.join(pop(jobs))?; }
                for j in 0..100 { total = total + std.task.join(task_start(1, square)?)?; }
                return ::Ok(total);
            }
            func main() { match run() { Ok(x) {print(x);} Err(e) {assert(false,e);} } }
        ''')
        self.assertEqual(self.output(exe), b'task limit exceeded (64)\n85444\n')

    def test_launch_failure_is_recoverable_and_does_not_execute_synchronously(self):
        exe = self.build('''
            import std.task; import std.result;
            func divide(n: Int) -> Int { return 42/n; }
            func run(n: Int) -> Result<Int, String> { return std.task.join(task_start(n, divide)?); }
            func main() {
                for n in [0, 2] { match run(n) { Ok(x) {print(x);} Err(e) {print(e);} } }
            }
        ''', fail_first=True)
        self.assertEqual(self.output(exe), b'cannot start task thread\n21\n')

    def test_task_file_cursors_are_private_and_forgotten_readers_are_closed(self):
        (self.root / 'lines').write_bytes('чай\r\n42\n'.encode())
        exe = self.build('''
            import std.task; import std.result; import std.fs;
            func read(path: String) -> String {
                let opened = std.fs.open(path);
                assert(opened.ok, opened.error);
                let head = std.fs.line(opened.value, 20);
                let tail = std.fs.read(opened.value, 2);
                assert(head.ok && tail.ok, "read failed");
                // Intentionally leave this reader to the task's cleanup.
                return head.value + decode_utf8(tail.value);
            }
            func run() -> Result<String,String> {
                let own = std.fs.open("lines").value;
                defer std.fs.close(own);
                assert(std.fs.line(own, 20).value == "чай", "first line");
                for batch in 0..4 {
                    var active: Array<Task<String>> = [];
                    for i in 0..8 { push(active, task_start(copy_text("lines"), read)?); }
                    for job in active { assert(std.task.join(job)? == "чай42", "bad record"); }
                }
                return ::Ok(std.fs.line(own, 20).value);
            }
            func main() {match run() {Ok(s){print(s);} Err(e){assert(false,e);}}}
        ''')
        self.assertEqual(self.output(exe), b'42\n')

    def test_early_return_releases_tasks_and_keeps_outgoing_error_alive(self):
        exe = self.build('''
            import std.task; import std.result; import std.time;
            func wait(n:Int) -> Array<String> {
                while !std.task.cancelled() { std.time.sleep_ms(1); }
                return [str(n) + "-done"];
            }
            func fail(n:Int) -> Result<Int,String> {return ::Err("error-" + str(n));}
            func attempt(n:Int) -> Result<Int,String> {
                let job = task_start(n, wait)?;
                defer std.task.discard(job);
                return ::Ok(fail(n)?);
            }
            func main() {
                for i in 0..100 {
                    match attempt(i) {
                        Ok(n) {assert(false, "expected failure");}
                        Err(e) {assert(e == "error-" + str(i), e);}
                    }
                }
                print("released");
            }
        ''')
        self.assertEqual(self.output(exe), b'released\n')

    def test_worker_contract_includes_indirect_calls_and_generic_specializations(self):
        for decl, call, reason in [
            ('', 'task_start(1, id(2))', 'function name'),
            ('func empty(x:Int) {}', 'task_start(1, empty)', 'cannot return Unit'),
            ('', 'task_start(1, id)', 'expected String'),
            ('', 'std.task.join(3)', 'std.task.Task'),
            ('func echo<T>(v:T)->T{return v;} func go<T>(v:T){task_start(v,echo);}',
             'go([2])', 'cannot share Array'),
            ('func f(n:Int)->Int {if false {eprint("hidden");} return n;} func g(n:Int)->Int{return f(n);}',
             'task_start(3,g)', 'cannot call .*eprint'),
            ('func f(x:String)->String {task_start(x,id);return x;}', 'task_start("a", f)', 'nested task_start'),
            ('import std.env; func f(s:String)->String{return std.env.get(s).value;}',
             'task_start("v", f)', 'cannot call extern .*std.env.get'),
            ('import std.fs; func f(r:std.fs.OpenResult)->Bool{return r.ok;}',
             'task_start(std.fs.open("file"),f)', 'cannot share std.fs.Reader'),
            ('import std.fs; func f(path:String)->std.fs.OpenResult{return std.fs.open(path);}',
             'task_start("x",f)', 'cannot return std.fs.Reader'),
            ('import std.fs; enum R {Empty; File(Map<Int,Array<std.fs.Reader>>);}'
             'func f(s:String)->R{return ::Empty;}', 'task_start("x",f)', 'cannot return std.fs.Reader'),
            ('import std.fs; func f(s:String)->Bool{return std.fs.stage(s).ok;}',
             'task_start("x",f)', 'cannot call extern .*std.fs.stage'),
            ('import std.fs; func f(s:String)->Bool{return std.fs.open(s).ok;}'
             'func batch(){task_start("x",f);}', 'parallel_map(["x"],1,f)', 'parallel_map.*std.fs.open'),
            ('func f(s:String)->Bool{return std.task.cancelled();}',
             'parallel_map(["x"],1,f)', 'parallel_map.*cancelled'),
            ('func f(t:Task<Int>)->Bool{return true;} func go(t:Task<Int>){parallel_map([t],1,f);}',
             '', 'cannot share std.task.Task'),
            ('func f(t:Task<Int>)->Int{return t.token.id;}', '', 'private'),
            ('func f(t:Task<Int>){let x:Result<String,String> = std.task.join(t);}', '', 'type mismatch'),
        ]:
            with self.subTest(decl=decl, call=call):
                self.source.write_text('import std.task; import std.result; func id(s:String)->String{return s;}' +
                                       decl + ' func main(){' + (call + ';' if call else '') + '}', 'utf-8')
                with self.assertRaisesRegex(CompileError, reason):
                    compile_source_file(self.source)

    def test_main_thread_and_background_worker_make_progress_together(self):
        exe = self.build('''
            import std.http; import std.task; import std.result;
            func request(url: String) -> String {
                let r = std.http.get(url, 64, 8000);
                assert(std.http.success(r), r.error);
                return decode_utf8(r.body);
            }
            func run() -> Result<String,String> {
                let job = task_start(arg_at(0)+"/background", request)?;
                let second = request(arg_at(0)+"/main");
                return ::Ok(second + ":" + std.task.join(job)?);
            }
            func main() { match run() { Ok(s) {print(s);} Err(e) {assert(false,e);} } }
        ''')
        gate = threading.Barrier(2, timeout=4)
        seen = []

        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append(self.path)
                try:
                    gate.wait()
                    data = self.path.encode()
                except threading.BrokenBarrierError:
                    data = b'serialized'
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(('127.0.0.1', 0), Peer) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                output = self.output(exe, f'http://127.0.0.1:{server.server_port}')
            finally:
                server.shutdown()
                thread.join(5)
        self.assertEqual(output, b'/main:/background\n')
        self.assertCountEqual(seen, ['/main', '/background'])

    def test_wasi_does_not_pretend_to_start_a_thread(self):
        with self.assertRaisesRegex(NativeCompilerError, 'std.task'):
            build_executable(compile_source_file(PROBE), self.root / 'app.wasm', 'wasm32-wasi')

    def test_stock_diff_matches_python_and_rejects_invalid_snapshots_before_output(self):
        exe = self.root / 'stock.exe'
        build_executable(compile_source_file(ROOT / 'examples/stock_diff.sak'), exe)
        old, new = self.root / 'утро.jsonl', self.root / 'вечер.jsonl'

        def record(**fields):
            return json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode()

        def save(path, table):
            path.write_bytes(b'\r\n'.join(record(item=k, stock=v) for k, v in table.items()))

        before = {f'чай-🐈-"{i}"': i for i in range(4096)}
        after = {k: v + v % 2 for k, v in reversed(before.items()) if v % 3}
        after.update({'a\\b\n': 0, '007': 2**63 - 1, '7': 0})
        save(old, before)
        save(new, after)
        expected = b''.join(record(item=k, before=before.get(k), after=after.get(k)) + b'\n'
                            for k in before | after if before.get(k) != after.get(k))
        self.assertEqual(self.output(exe, old, new), expected)
        self.assertEqual(self.output(exe, old, old), b'')
        new.write_bytes(b'')
        self.assertEqual(self.output(exe, old, new), b''.join(
            record(item=k, before=v, after=None) + b'\n' for k, v in before.items()))

        def reject(args, message, code=1):
            proc = subprocess.run([exe, *args], capture_output=True, cwd=self.root, timeout=10)
            self.assertEqual((proc.returncode, proc.stdout), (code, b''))
            self.assertIn(message.encode(), proc.stderr)

        reject([], 'usage:', 2)
        reject([old, 'missing'], '"missing": could not open')
        reject(['missing', old], '"missing": could not open')
        reject(['first', 'second'], '"second": could not open')
        for data, error in [(b'\xff', 'input line is not valid UTF-8'), (b'\0', 'input line contains a NUL'),
                            (b' ' * 65537, 'line exceeds byte limit'), (b'\n', 'JSON byte')]:
            new.write_bytes(record(item='a', stock=1) + b'\r\n' + data)
            for args in ([old, new], [new, old]):
                reject(args, 'line 2: ' + error)
        new.write_bytes(record(item='a', stock=1).ljust(65536) + b'\r')
        self.assertEqual(self.output(exe, new, new), b'')
        for bad, reason in [(b'{', 'JSON byte'), (b'{}', 'expected nonempty item'),
                            (record(item='', stock=0), 'expected nonempty item'),
                            (record(item='b', stock='0'), 'expected stock number'),
                            (record(item='a', stock=1), 'duplicate item'),
                            (record(item='b', stock=-1), 'expected nonnegative Int'),
                            (record(item='b', stock=1.5), 'expected nonnegative Int'),
                            (record(item='b', stock=2**63), 'expected nonnegative Int')]:
            new.write_bytes(record(item='a', stock=0) + b'\n' + bad)
            for args in ([old, new], [new, old]):
                reject(args, 'line 2: ' + reason)
