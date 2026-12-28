"""Use real clients and compiled Sakust servers on OS-assigned loopback ports."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from sakust.native import NativeCompilerError
from tools.local_server import running


ROOT = Path(__file__).resolve().parents[1]


ECHO = '''
import std.server;
func main() {
    let s = std.server.listen(0);
    assert(s.ok, s.error);
    print("http://127.0.0.1:" + str(s.port));
    flush_stdout();
    let count = parse_int(arg_at(0));
    for i in 0..count {
        let r = std.server.receive(s, 65536, parse_int(arg_at(1)));
        assert(!r.idle, "no incoming connection");
        if !r.ok {
            assert(r.status >= 400 && r.error != "", "missing rejection code");
            continue;
        }
        if r.method == "POST" {
            let media = get_or(r.headers, "content-type", "application/octet-stream");
            let sent = std.server.respond(r, 201, media, r.body, 3000);
            assert(sent.ok, sent.error);
        } else {
            let shop = std.server.param(r, "shop");
            let reply = r.method + " " + std.server.path(r) + " " + get_or(r.headers, "x-label", "-") + " " + shop.value;
            let sent = std.server.text(r, 200, reply, 3000);
            assert(sent.ok, sent.error);
        }
    }
    assert(std.server.close(s).ok, "close");
}
'''


def exchange(url, method='GET', target='/', body=None, headers=None):
    client = HTTPConnection(url.removeprefix('http://'), timeout=5)
    try:
        client.request(method, target, body=body, headers=headers or {})
        with client.getresponse() as r:
            return r.status, r.read(), dict(r.getheaders())
    finally:
        client.close()


def connect(url):
    return socket.create_connection(('127.0.0.1', int(url.rsplit(':', 1)[1])), timeout=5)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust server ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / 'main.sak'

    def compile(self, source):
        self.source.write_text(source, encoding='utf-8')
        return compile_source_file(self.source)

    def build(self, source=ECHO, *, fail_launch=False):
        compilation = self.compile(source)
        c = self.root / 'test.c'
        code = compilation.emit_c()
        if fail_launch:
            launch = 'sk_thread_launch(&threads[started], sk_serve_worker, &slots[started])'
            self.assertEqual(code.count(launch), 1)
            code = code.replace(launch, 'started != 1 && ' + launch)
        c.write_text('#define SK_GC_STRESS 1\n' + code, encoding='ascii')
        exe = self.root / 'test.exe'
        compilation.link(c, exe, 'native', ())
        return exe

    @unittest.skipUnless(os.name == 'nt', 'MSVC executable')
    def test_winsock_is_delay_loaded_and_first_connection_works(self):
        # Read the x64 PE import directories with no external SDK utilities.
        exe = self.build()
        data = exe.read_bytes()
        pe, = struct.unpack_from('<I', data, 0x3c)
        self.assertEqual(data[pe:pe + 4], b'PE\0\0')
        sections, = struct.unpack_from('<H', data, pe + 6)
        size, = struct.unpack_from('<H', data, pe + 20)
        header = pe + 24
        self.assertEqual(struct.unpack_from('<H', data, header)[0], 0x20b)

        def offset(rva):
            for i in range(sections):
                start, length, raw = struct.unpack_from('<III', data, header + size + 40 * i + 12)
                if start <= rva < start + length:
                    return raw + rva - start
            self.fail(f'import outside section at {rva:#x}')

        def imports(directory, stride, name_offset):
            rva, length = struct.unpack_from('<II', data, header + 112 + 8 * directory)
            if not rva:
                return
            start = offset(rva)
            for entry in range(start, start + length, stride):
                name, = struct.unpack_from('<I', data, entry + name_offset)
                if not name:
                    break
                pos = offset(name)
                yield data[pos:data.index(b'\0', pos)].lower()

        self.assertNotIn(b'ws2_32.dll', imports(1, 20, 12))
        self.assertIn(b'ws2_32.dll', imports(13, 32, 4))
        with running(exe, '1', '4000') as url:
            self.assertEqual(exchange(url, target='/ping')[:2], (200, b'GET /ping - '))

    def test_parallel_serve_finishes_another_request_during_a_partial_upload(self):
        exe = self.build('''
            import std.server;
            struct Config { prefix: String; suffix: Bytes; }
            func handle(r: Request, config: Config) -> Reply {
                let label = get_or(r.headers, "x-label", "-");
                let data = encode_utf8(config.prefix + std.server.path(r) + label) + r.body + config.suffix;
                return Reply {status: 201, content_type: "application/octet-stream", body: slice(data, 1, len(data))};
            }
            func main() {
                let s = std.server.listen(0);
                defer std.server.close(s);
                let config = Config {prefix: copy_text("!чай"), suffix: bytes_from([0,255])};
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let result = parallel_serve(s, 2, 65536, 10000, 3, config, handle);
                assert(result.ok && result.accepted == 3 && result.replied == 3, result.error);
                assert(config.prefix == "!чай" && len(config.suffix) == 2, "caller heap");
                let last = std.server.receive(s, 0, 5000);
                assert(last.ok && std.server.text(last, 200, config.prefix, 1000).ok, "reuse listener");
            }
        ''')
        with running(exe) as url, connect(url) as slow:
            slow.sendall(b'POST /one HTTP/1.0\r\nContent-Length: 4\r\nX-Label: 1\r\n\r\n\x00\x7f')
            # The fast client has to finish first. Timing a small speedup would
            # also pass for a server that just timed out the first request.
            prefix = 'чай'.encode()
            status, body, headers = exchange(url, target='/two?a', headers={'X-Label': '2'})
            self.assertEqual((status, body, headers['Content-Type']),
                             (201, prefix + b'/two2\0\xff', 'application/octet-stream'))
            self.assertEqual(exchange(url, 'HEAD', '/three')[:2], (201, b''))
            slow.sendall(b'ab')
            with HTTPResponse(slow) as r:
                r.begin()
                self.assertEqual((r.status, r.read()), (201, prefix + b'/one1\x00\x7fab\0\xff'))
            self.assertEqual(exchange(url)[:2], (200, b'!' + prefix))

    def test_parallel_serve_bounds_handlers_and_does_not_serialize_them(self):
        exe = self.build('''
            import std.http;
            import std.server;
            func handle(r: Request, url: String) -> Reply {
                let got = std.http.get(url + r.target, 80, 5000);
                return Reply {status: got.status, content_type: "text/plain", body: got.body};
            }
            func main() {
                let s = std.server.listen(0);
                print("http://127.0.0.1:" + str(s.port)); flush_stdout();
                let report = parallel_serve(s, 2, 0, 5000, 8, arg_at(0), handle);
                assert(report.ok && report.replied == 8, report.error);
                std.server.close(s);
            }
        ''')
        gate = threading.Barrier(2, timeout=3)
        lock = threading.Lock()
        active = peak = 0
        seen = []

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
                    gate.wait()
                    data = self.path.encode()
                except threading.BrokenBarrierError:
                    data = b'no overlap'
                finally:
                    with lock:
                        active -= 1
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(('127.0.0.1', 0), Peer) as peer:
            t = threading.Thread(target=peer.serve_forever, args=(0.05,), daemon=True)
            t.start()
            paths = [f'/p{i}' for i in range(8)]
            try:
                with running(exe, f'http://127.0.0.1:{peer.server_port}') as url, ThreadPoolExecutor(8) as pool:
                    jobs = [pool.submit(exchange, url, target=p) for p in paths]
                    for p, job in zip(paths, jobs):
                        self.assertEqual(job.result()[:2], (200, p.encode()))
            finally:
                peer.shutdown()
                t.join(5)
        self.assertEqual(peak, 2)
        self.assertCountEqual(seen, paths)

    def test_parallel_serve_counts_rejected_connections_and_invalid_replies(self):
        exe = self.build('''
            import std.server;
            func handle(r: Request) -> Reply {
                if r.target == "/invalid" { return std.server.reply_text(204, "forbidden"); }
                return std.server.reply_json(404, "null");
            }
            func main() {
                let s = std.server.listen(0);
                print("http://127.0.0.1:" + str(s.port)); flush_stdout();
                let result = parallel_serve(s, 2, 3, 600, 4, handle);
                assert(result.ok && result.accepted == 4 && result.replied == 1, result.error);
                assert(result.rejected == 2 && result.failed == 1, "rejections vs failures");
                assert(std.server.close(s).ok, "close");
            }
        ''')
        with running(exe) as url:
            self.assertEqual(exchange(url, 'POST', body=b'1234')[:2], (413, b''))
            with connect(url) as conn:
                conn.sendall(b'POST / HTTP/1.0\r\nContent-Length: 2\r\n\r\na')
                with HTTPResponse(conn) as r:
                    r.begin()
                    self.assertEqual((r.status, r.read()), (408, b''))
            self.assertEqual(exchange(url, target='/invalid')[:2], (500, b''))
            status, data, headers = exchange(url)
            self.assertEqual((status, data, headers['Content-Type']), (404, b'null', 'application/json; charset=utf-8'))

    def test_parallel_serve_rejects_invalid_options_and_pending_or_closed_listener(self):
        exe = self.build('''
            import std.server;
            func handle(r: Request) -> Reply { return std.server.reply_text(200, "wrong"); }
            func main() {
                let s = std.server.listen(0);
                for n in [0, 65, 4294967297] { assert(!parallel_serve(s, n, 0, 50, 1, handle).ok, "workers"); }
                for n in [-1, 16777217] { assert(!parallel_serve(s, 2, n, 50, 1, handle).ok, "limit"); }
                for n in [0, 2147483648] { assert(!parallel_serve(s, 2, 0, n, 1, handle).ok, "time"); }
                assert(!parallel_serve(s, 2, 0, 50, -1, handle).ok, "count");
                print("http://127.0.0.1:" + str(s.port)); flush_stdout();
                let r = std.server.receive(s, 0, 4000);
                assert(r.ok && !parallel_serve(s, 2, 0, 50, 1, handle).ok, "pending");
                assert(std.server.text(r, 200, "kept", 1000).ok, "answer");
                std.server.close(s);
                assert(!parallel_serve(s, 1, 0, 50, 1, handle).ok, "closed");
            }
        ''')
        with running(exe) as url:
            self.assertEqual(exchange(url)[:2], (200, b'kept'))

    def test_partial_pool_start_leaves_all_connections_for_the_caller(self):
        exe = self.build('''
            import std.server;
            func handle(r: Request) -> Reply { return std.server.reply_text(200, "wrong"); }
            func main() {
                let s = std.server.listen(0);
                print("http://127.0.0.1:" + str(s.port)); flush_stdout();
                let failed = parallel_serve(s, 3, 0, 1000, 0, handle);
                assert(!failed.ok && failed.error != "" && failed.accepted == 0, "partial startup");
                let r = std.server.receive(s, 0, 4000);
                assert(r.ok && std.server.text(r, 200, "fallback", 1000).ok, "fallback");
                std.server.close(s);
            }
        ''', fail_launch=True)
        with running(exe) as url:
            self.assertEqual(exchange(url)[:2], (200, b'fallback'))

    def test_parallel_handlers_own_their_read_windows_and_can_reply_with_a_view(self):
        path = self.root / 'file.txt'
        path.write_bytes('first\nпоследняя строка\nend'.encode())
        exe = self.build('''
            import std.fs;
            import std.server;
            func handle(r: Request, path: String) -> Reply {
                let opened = std.fs.open(path);
                assert(opened.ok, opened.error);
                assert(std.fs.line(opened.value, 64).value == "first", "head");
                for i in 0..4 { assert(len(str(i)) == 1, "gc"); }
                return std.server.reply_text(200, std.fs.line(opened.value, 64).value);
            }
            func main() {
                let own = std.fs.open(arg_at(0)).value;
                assert(std.fs.line(own, 64).value == "first", "caller");
                let s = std.server.listen(0);
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let result = parallel_serve(s, 4, 1024, 5000, 24, arg_at(0), handle);
                assert(result.ok && result.replied == 24, result.error);
                assert(std.fs.line(own, 64).value == "последняя строка", "caller cursor");
                assert(std.fs.close(own).ok && std.server.close(s).ok, "close");
            }
        ''')
        with running(exe, path) as url, ThreadPoolExecutor(max_workers=6) as pool:
            for response in pool.map(exchange, [url] * 24):
                self.assertEqual(response[:2], (200, 'последняя строка'.encode()))

    def test_handlers_release_unclosed_transactions_without_closing_the_callers_database(self):
        exe = self.build('''
            import std.server;
            import std.sqlite;
            func handle(r: Request, path: String) -> Reply {
                let db = std.sqlite.open_existing(path, 0).value;
                assert(std.sqlite.begin(db).ok, "previous handler still owns the writer lock");
                let rows = std.sqlite.query(db, "SELECT count(*) FROM t", [], 1).rows;
                let stmt = std.sqlite.prepare_exec(db, "INSERT INTO t VALUES(?)");
                assert(stmt.ok && std.sqlite.execute(stmt.value, [std.sqlite.integer(1)]).ok, "insert");
                // Deliberately leave the transaction and statement in this worker.
                return std.server.reply_text(200, str(rows[0][0].i));
            }
            func main() {
                let db = std.sqlite.open(arg_at(0)).value;
                assert(std.sqlite.exec(db, "CREATE TABLE t(x)", []).ok, "schema");
                let s = std.server.listen(0);
                print("http://127.0.0.1:" + str(s.port)); flush_stdout();
                let report = parallel_serve(s, 1, 0, 3000, 3, arg_at(0), handle);
                assert(report.ok && report.replied == 3, report.error);
                assert(std.sqlite.begin(db).ok, "caller connection lost or still locked");
                assert(std.sqlite.query(db, "SELECT count(*) FROM t", [], 1).rows[0][0].i == 0, "commit");
                assert(std.sqlite.close(db).ok && std.server.close(s).ok, "close");
            }
        ''')
        with running(exe, self.root / 'transactions.db') as url:
            for _ in range(3):
                self.assertEqual(exchange(url)[:2], (200, b'0'))

    def test_json_api_selects_values_and_remains_available_during_an_upload(self):
        exe = build_executable(compile_source_file(ROOT / 'examples/json_api.sak'), self.root / 'json-api.exe')
        for args in [('65536',), ('0', '-1'), ('0', '0'), ('0', '2', '0'), ('0', '2', '65'), ('oops',)]:
            with self.subTest(args=args):
                p = subprocess.run([exe, *args], capture_output=True, timeout=5)
                self.assertEqual((p.returncode, p.stdout), (2, b''))
        cases = [('/select?path=', b' [1, false] ', 200, b'[1,false]'),
                 ('/select?path=%2Fa~1b%2F1', b'{"a/b":[null,1.2300e12]}', 200, b'1.2300e12'),
                 ('/select?path=%2Fname', '{"name":"чай"}'.encode(), 200, '"чай"'.encode()),
                 ('/select?path=/x', b'{"x":null}', 200, b'null'),
                 ('/select?path=/x', b'{}', 422, b'{"error":"pointer"}'),
                 ('/select?path=/a&path=/b', b'{}', 400, b'{"error":"path"}'),
                 ('/select', b'{}', 400, b'{"error":"path"}'),
                 ('/select?path=', b'\xff', 400, b'{"error":"utf8"}'),
                 ('/select?path=', b'{"a":1,"a":2}', 400, b'{"error":"json"}'),
                 ('/other', b'{}', 404, b'{"error":"route"}')]
        with running(exe, '0', str(len(cases) + 2), '2') as url, connect(url) as slow:
            slow.sendall(b'POST /select?path=/0 HTTP/1.0\r\nContent-Length: 3\r\n\r\n[1')
            self.assertEqual(exchange(url, target='/health')[:2], (200, b'{"ok":true}'))
            slow.sendall(b']')
            with HTTPResponse(slow) as response:
                response.begin()
                self.assertEqual((response.status, response.read()), (200, b'1'))
            for path, data, status, body in cases:
                with self.subTest(path=path, data=data):
                    got, payload, headers = exchange(url, 'POST', path, data)
                    self.assertEqual((got, payload, headers['Content-Type']),
                                     (status, body, 'application/json; charset=utf-8'))

    def test_parallel_map_does_not_inherit_sqlite_permission_from_a_server_handler(self):
        with self.assertRaisesRegex(CompileError, 'parallel_map.*sqlite'):
            self.compile('''
                import std.server;
                import std.sqlite;
                func helper(n: Int) -> Bool { return std.sqlite.open(":memory:").ok; }
                func handle(r: Request) -> Reply { return std.server.reply_text(200, str(helper(1))); }
                func main() {
                    let s = std.server.listen(0);
                    parallel_serve(s, 3, 100, 500, 1, handle);
                    parallel_map([1], 1, helper);
                }
            ''')

    def test_server_handler_signature_and_effects_are_checked_transitively(self):
        good = 'func f(r: Request) -> Reply {return std.server.reply_text(200, r.method);}'
        for declaration, args, reason in [
            (good, 'f()', 'function name'), (good, 'true, f', 'expects 1 argument'),
            ('func f(x: Int) -> Int {return x;}', 'f', 'std.server.Request'),
            ('func f(r: Request) -> Int {return 0;}', 'f', 'std.server.Reply'),
            ('func f(r: Request) -> Reply {defer hidden(); return std.server.reply_text(200, "");}'
             'func hidden(){print(1);}', 'f', 'print'),
            ('func f(r: Request) -> Reply {std.server.discard(r); return std.server.reply_text(200, "");}',
             'f', 'std.server.discard'),
            ('extern func foreign(); func f(r: Request) -> Reply {foreign(); return std.server.reply_text(200, "");}',
             'f', 'foreign'),
            ('func f(r: Request) -> Reply {parallel_map([2], 1, id); return std.server.reply_text(200, "");}'
             'func id(i: Int) -> Int {return i;}', 'f', 'nested'),
            ('struct Box<T>{v:T;} func f(r: Request, b: Box<Array<Int>>) -> Reply {return std.server.reply_text(200, "");}',
             'Box<Array<Int>> {v:[1]}, f', 'cannot share Array'),
            ('import std.fs; func f(r: Request, file: std.fs.Reader) -> Reply {return std.server.reply_text(200, "");}',
             'std.fs.open("path").value, f', 'cannot share std.fs.Reader'),
            ('import std.fs; func f(r: Request) -> Reply {std.fs.stage("x"); return std.server.reply_text(200, "");}',
             'f', 'cannot call extern .*std.fs.stage'),
            ('import std.sqlite; func f(r: Request, db: std.sqlite.Database) -> Reply {return std.server.reply_text(200, "");}',
             'std.sqlite.open(":memory:").value, f', 'cannot share std.sqlite.Database'),
            ('import std.sqlite; func f(r: Request, stmt: std.sqlite.Statement) -> Reply {return std.server.reply_text(200, "");}',
             'std.sqlite.prepare_exec(std.sqlite.open_temporary().value, "BEGIN").value, f',
             'cannot share std.sqlite.Statement'),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(CompileError, reason):
                self.compile('import std.server; ' + declaration + ' func main() {let s = std.server.listen(0);'
                             'parallel_serve(s, 2, 0, 50, 1, ' + args + ');}')
        with self.assertRaisesRegex(CompileError, 'import std.server'):
            self.compile('func main(){parallel_serve(1,2,3,4,5,f);}')

    def test_binary_body_and_query_views_survive_collection(self):
        data = bytes(range(256)) * 256
        with running(self.build(), '4', '4000') as url:
            status, body, headers = exchange(url, 'POST', '/save', data, {'Content-Type': 'application/x-test'})
            self.assertEqual((status, body, headers['Content-Type']), (201, data, 'application/x-test'))
            self.assertEqual((headers['Content-Length'], headers['Connection']), ('65536', 'close'))
            status, body, headers = exchange(url, target='/stock?a=0&sh%6Fp=%D1%87+%2B%26%3D=z', headers={'X-LaBel': 'north'})
            self.assertEqual((status, body), (200, 'GET /stock north ч +&==z'.encode()))
            self.assertEqual(int(headers['Content-Length']), len(body))
            self.assertEqual(exchange(url, 'POST', body=b'')[:2], (201, b''))
            status, body, headers = exchange(url, 'HEAD')
            self.assertEqual((status, body, int(headers['Content-Length'])), (200, b'', len(b'HEAD / - ')))

    def test_serve_file_publishes_only_the_selected_bytes_once(self):
        exe = build_executable(compile_source_file(ROOT / 'examples/serve_file.sak'), self.root / 'serve.exe')
        path = self.root / 'данные 1.bin'
        data = bytes(range(256)) * 4097
        path.write_bytes(data)
        with running(exe, path, '0') as url:
            self.assertEqual(exchange(url, target='/other')[:2], (404, b'not found'))
            self.assertEqual(exchange(url, 'HEAD', '/file')[:2], (200, b''))
            status, body, headers = exchange(url, target='/file')
            self.assertEqual((status, headers['Content-Type']), (200, 'application/octet-stream'))
            self.assertTrue(body == data)
        for args, code in [([], 2), ([path, '65536'], 2), ([self.root / 'missing'], 1)]:
            run = subprocess.run([exe, *args], capture_output=True, timeout=5)
            self.assertEqual((run.returncode, run.stdout), (code, b''))

    def test_header_boundary_fragmentation_and_recovery_after_rejection(self):
        bad = [
            (b'GET / HTTP/1.1\r\n', 400),
            (b'GET / HTTP/1.1\r\nHost: localhost\r\nHost: localhost\r\n', 400),
            (b'GET / HTTP/1.1\r\nHost: localhost\r\nBroken Header: x\r\n', 400),
            (b'GET / HTTP/1.1\r\nHost: localhost\r\nX: x\x00b\r\n', 400),
            (b'POST / HTTP/1.0\r\nContent-Length: -1\r\n', 400),
            (b'POST / HTTP/1.0\r\nContent-Length: 1\r\ncontent-length: 1\r\n', 400),
            (b'POST / HTTP/1.0\r\n', 411),
            (b'POST / HTTP/1.0\r\nContent-Length: 65537\r\n', 413),
            (b'POST / HTTP/1.0\r\nContent-Length: ' + b'9' * 512 + b'\r\n', 413),
            (b'POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n', 501),
            (b'POST / HTTP/1.0\r\nExpect: 100-continue\r\n', 417),
            (b'GET / HTTP/1.0\r\nX: ' + b'a' * 16384 + b'\r\n', 431),
        ]
        with running(self.build(), str(len(bad) + 3), '4000') as url:
            for head, expected in bad:
                with self.subTest(head=head[:64]), connect(url) as conn:
                    conn.sendall(head + b'\r\n')
                    with HTTPResponse(conn) as r:
                        r.begin()
                        self.assertEqual(r.status, expected)
                        r.read()
            with connect(url) as conn:
                for piece in (b'POST / HTTP/1.0\r', b'\nContent-Length: 4\r\n\r', b'\n\x00\xff', b'ab'):
                    conn.sendall(piece)
                with HTTPResponse(conn) as r:
                    r.begin()
                    self.assertEqual((r.status, r.read()), (201, b'\x00\xffab'))
            with connect(url) as conn:
                conn.sendall(b'POST / HTTP/1.0\r\nContent-Length: 4\r\n\r\nab')
                conn.shutdown(socket.SHUT_WR)
                with HTTPResponse(conn) as r:
                    r.begin()
                    self.assertEqual(r.status, 400)
            self.assertEqual(exchange(url)[:2], (200, b'GET / - '))

    def test_rejection_delivers_status_and_eof_before_client_finishes_writing(self):
        # Both requests have a tail beyond the 16 KiB header buffer. Closing
        # with unread bytes can turn the final response into a TCP reset.
        requests = [(b'GET / HTTP/1.0\r\nX: ' + b'a' * 49152 + b'\r\n\r\n', 431),
                    (b'POST / HTTP/1.0\r\nContent-Length: 65537\r\n\r\n' + b'b' * 49152, 413)]
        with running(self.build(), '3', '4000') as url:
            for data, expected in requests:
                with self.subTest(status=expected), connect(url) as conn:
                    conn.sendall(data)
                    with HTTPResponse(conn) as r:
                        r.begin()
                        self.assertEqual((r.status, r.read()), (expected, b''))
                    self.assertEqual(conn.recv(1), b'')
                    # Keep the write side open. A drain waiting for EOF forever
                    # would prevent the server from handling the next request.
                    if expected == 413:
                        self.assertEqual(exchange(url)[:2], (200, b'GET / - '))

    def test_slow_request_has_one_deadline_and_releases_the_listener(self):
        with running(self.build(), '2', '750') as url, connect(url) as conn:
            start = time.monotonic()
            conn.sendall(b'POST / HTTP/1.0\r\nContent-Length: 2\r\n')
            time.sleep(0.45)
            conn.sendall(b'\r\na')
            with HTTPResponse(conn) as r:
                r.begin()
                self.assertEqual(r.status, 408)
                self.assertLess(time.monotonic() - start, 1.1)
            self.assertEqual(exchange(url)[:2], (200, b'GET / - '))

    def test_stalled_reader_cannot_block_the_next_response(self):
        exe = self.build('''
            import std.server;
            func main() {
                var data = "x";
                for i in 0..24 { data = data + data; }
                let s = std.server.listen(0);
                assert(s.ok, s.error);
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let first = std.server.receive(s, 0, 5000);
                assert(first.ok && !std.server.text(first, 200, data, 200).ok, "expected write timeout");
                let next = std.server.receive(s, 0, 5000);
                assert(next.ok && std.server.text(next, 200, "ready", 1000).ok, "next request");
                assert(std.server.close(s).ok, "close");
            }
        ''')
        with running(exe) as url, socket.socket() as stalled:
            stalled.settimeout(5)
            stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            stalled.connect(('127.0.0.1', int(url.rsplit(':', 1)[1])))
            stalled.sendall(b'GET / HTTP/1.0\r\n\r\n')
            # Observe the first response start, then stop draining it entirely.
            self.assertEqual(stalled.recv(1), b'H')
            self.assertEqual(exchange(url)[:2], (200, b'ready'))

    def test_stale_request_cannot_answer_a_later_connection(self):
        exe = self.build(r'''
            import std.server;
            func main() {
                let s = std.server.listen(0);
                assert(s.ok && !std.server.listen(s.port).ok, "exclusive port");
                let idle = std.server.receive(s, 0, 10);
                assert(!idle.ok && idle.idle, "idle");
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let first = std.server.receive(s, 0, 5000);
                assert(first.ok && !std.server.receive(s, 0, 10).ok, "outstanding");
                assert(!std.server.param(first, "shop").ok, "duplicate key");
                assert(std.server.text(first, 200, "first", 1000).ok, "first reply");
                let second = std.server.receive(s, 0, 5000);
                assert(second.ok && !std.server.text(first, 200, "stale", 1000).ok, "alias reused");
                assert(std.server.text(second, 200, first.target, 1000).ok, "saved target");
                let third = std.server.receive(s, 0, 5000);
                assert(!std.server.respond(third, 200, "text/plain\r\nOther: x", third.body, 1000).ok, "bad type");
                assert(std.server.close(s).ok && !std.server.close(s).ok, "double close");
                assert(!std.server.receive(s, 1, 10).ok, "closed listener");
            }
        ''')
        with running(exe) as url:
            target = '/?shop=one&sh%6Fp=two'
            self.assertEqual(exchange(url, target=target)[:2], (200, b'first'))
            self.assertEqual(exchange(url)[:2], (200, target.encode()))
            with connect(url) as conn:
                conn.sendall(b'GET / HTTP/1.0\r\n\r\n')
                self.assertEqual(conn.recv(512), b'')

    def test_discard_and_bodyless_replies_release_the_slot(self):
        exe = self.build('''
            import std.server;
            func main() {
                let s = std.server.listen(0);
                assert(s.ok, s.error);
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let drop = std.server.receive(s, 0, 5000);
                assert(std.server.discard(drop).ok && !std.server.discard(drop).ok, "discard");
                for code in [204, 205, 304] {
                    let r = std.server.receive(s, 0, 5000);
                    assert(std.server.text(r, code, "", 1000).ok, "empty response");
                }
                let last = std.server.receive(s, 0, 5000);
                assert(last.ok && std.server.close(s).ok, "close pending");
                assert(!std.server.text(last, 200, "late", 1000).ok, "response after close");
            }
        ''')
        with running(exe) as url:
            for action in ('discard', 204, 205, 304, 'close'):
                if isinstance(action, int):
                    code, body, headers = exchange(url)
                    self.assertEqual((code, body), (action, b''))
                    self.assertEqual(headers.get('Content-Length'), '0' if action == 205 else None)
                else:
                    with connect(url) as conn:
                        conn.sendall(b'GET / HTTP/1.0\r\n\r\n')
                        self.assertEqual(conn.recv(1), b'')

    def test_one_process_can_import_client_server_and_parallel_workers(self):
        exe = self.build('''
            import std.http;
            import std.server;
            func twice(i: Int) -> Int { return 2 * i; }
            func main() {
                let s = std.server.listen(0);
                assert(s.ok, s.error);
                print("http://127.0.0.1:" + str(s.port));
                flush_stdout();
                let r = std.server.receive(s, 0, 5000);
                let items = parallel_map([1, 2, 3], 2, twice);
                assert(std.server.json(r, 200, str(items[2]), 1000).ok, "json");
                assert(std.server.close(s).ok, "close");
                assert(!std.http.get("bad", 0, 100).ok, "client");
            }
        ''')
        with running(exe) as url:
            self.assertEqual(exchange(url)[:2], (200, b'6'))

    def test_limits_closed_handles_and_worker_isolation(self):
        exe = self.build('''
            import std.server;
            func main() {
                for port in [-1, 65536, 4294967297] { assert(!std.server.listen(port).ok, "port"); }
                let s = std.server.listen(0);
                assert(s.ok, s.error);
                for n in [-1, 16777217, 4294967296] { assert(!std.server.receive(s, n, 5).ok, "bytes"); }
                for n in [0, -1, 2147483648] { assert(!std.server.receive(s, 0, n).ok, "timeout"); }
                assert(std.server.close(s).ok, "close");
            }
        ''')
        subprocess.run([exe], check=True, timeout=5)
        for body in [
            'func f(n: Int) -> Bool {return std.server.listen(n).ok;} func main(){ parallel_map([0],1,f); }',
            'func f(s: Listener) -> Int {return s.port;} func main(){ parallel_map([std.server.listen(0)],1,f); }',
            'func f(n: Int) -> Int {flush_stdout(); return n;} func main(){parallel_map([1],1,f);}',
        ]:
            with self.assertRaisesRegex(CompileError, 'parallel_map'):
                self.compile('import std.server; ' + body)
        with self.assertRaisesRegex(NativeCompilerError, 'std.server'):
            build_executable(self.compile(ECHO), self.root / 'server.wasm', 'wasm32-wasi')

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')), 'requires Zig')
    def test_forced_ffi_header_keeps_clock_declarations_visible_on_glibc(self):
        compilation = self.compile('''
            import std.server;
            extern func pick() -> Int;
            func main() { let s = std.server.listen(pick()); std.server.close(s); }
        ''')
        (self.root / 'server.c').write_text(compilation.emit_c(), encoding='ascii')
        (self.root / 'abi.h').write_text(compilation.emit_header(), encoding='ascii')
        result = subprocess.run([os.environ.get('SAKUST_ZIG', 'zig'), 'cc', '-target', 'x86_64-linux-gnu',
                                 '-std=c11', '-Wno-parentheses-equality', '-include', 'abi.h', '-c', 'server.c'],
                                cwd=self.root, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')), 'requires Zig')
    def test_linux_static_server_has_no_external_library_dependency(self):
        for target in ['linux-x64', 'linux-arm64']:
            build_executable(self.compile(ECHO), self.root / target, target)
