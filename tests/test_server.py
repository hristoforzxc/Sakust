"""Use real clients and compiled Sakust servers on OS-assigned loopback ports."""

from http.client import HTTPConnection, HTTPResponse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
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

    def build(self, source=ECHO):
        compilation = self.compile(source)
        c = self.root / 'test.c'
        c.write_text('#define SK_GC_STRESS 1\n' + compilation.emit_c(), encoding='ascii')
        exe = self.root / 'test.exe'
        compilation.link(c, exe, 'native', ())
        return exe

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
