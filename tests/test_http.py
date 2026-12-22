"""Exercise compiled clients against a local HTTP peer, without Internet access."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import quote

from sakust.compiler import compile_source_file


ROOT = Path(__file__).resolve().parents[1]
DATA = bytes(range(256)) * 257


class Peer(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def end_headers(self):
        # One request per client process. Do not wait for another request on
        # a socket that WinHTTP releases as soon as the response is consumed.
        self.send_header('Connection', 'close')
        super().end_headers()

    def reply(self, code, body, media='application/octet-stream', **headers):
        self.send_response(code)
        self.send_header('Content-Type', media)
        self.send_header('Content-Length', str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/binary':
            self.reply(200, DATA)
        elif self.path == '/chunks':
            self.send_response(200)
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'2\r\na\x00\r\n3\r\nb\xffc\r\n0\r\n\r\n')
        elif self.path == '/short':
            self.send_response(200)
            self.send_header('Content-Length', '100')
            self.end_headers()
            self.wfile.write(b'unfinished')
            self.close_connection = True
        elif self.path == '/stall':
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'x')
            self.server.release.wait(timeout=8)
            self.close_connection = True
        elif self.path == '/no-headers':
            self.server.release.wait(timeout=8)
            self.close_connection = True
        elif self.path == '/empty':
            self.reply(204, b'')
        elif self.path == '/long-type':
            self.reply(200, b'payload', 'text/plain; note=' + 'a' * 1024)
        elif self.path == '/non-ascii-type':
            self.reply(200, b'payload', 'text/plain; note=\xc3\xa9')
        elif self.path == '/cached':
            self.send_response(304)
            self.send_header('Content-Length', '65537')
            self.end_headers()
        elif self.path == '/items':
            self.reply(200, '{"a/b":[{"name":"Чай","n":1.2300e9}]}'.encode(), 'application/json')
        elif self.path == '/bad-json':
            self.reply(200, b'{"x":1,}', 'application/json')
        elif self.path == '/bad-utf8':
            self.reply(200, b'"\xff"', 'application/json')
        elif self.path == '/redirect':
            self.reply(302, b'moved', Location='/binary')
        elif self.path == '/missing':
            self.reply(404, 'нет'.encode(), 'text/plain; charset=utf-8')
        else:
            self.reply(200, self.path.encode(), 'text/plain')

    def do_POST(self):
        size = int(self.headers['Content-Length'])
        self.reply(201, self.rfile.read(size), self.headers['Content-Type'])


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust web ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.exe = cls.root / 'client.exe'
        cls.source = cls.root / 'client.sak'
        cls.source.write_text(r'''
            import std.http;
            import std.url;

            func request() -> std.http.Response {
                let mode = arg_at(0);
                let limit = parse_int(arg_at(2));
                let timeout = parse_int(arg_at(3));
                let longer = "!" + arg_at(1) + "ignore";
                let url = slice(longer, 1, len(longer) - 6);
                if mode == "post" {
                    let data = read_stdin_bytes();
                    return std.http.post(url, arg_at(4), slice(data, 1, len(data) - 1), limit, timeout);
                }
                if mode == "json" { return std.http.post_json(url, read_stdin(), limit, timeout); }
                if mode == "search" {
                    return std.http.get(url + "?q=" + std.url.encode_component(arg_at(4)), limit, timeout);
                }
                return std.http.get(url, limit, timeout);
            }

            func main() -> Int {
                let r = request();
                for i in 0..20 { let s = copy_text(str(i)); }
                if !r.ok {
                    assert(r.status == 0 && len(r.body) == 0 && r.content_type == "", "partial response");
                    eprint(r.error);
                    return 1;
                }
                assert(r.error == "", "unexpected diagnostic");
                print(r.status);
                print(std.http.success(r));
                print(r.content_type);
                write_stdout_bytes(r.body);
                return 0;
            }
        ''', encoding='utf-8')
        check = subprocess.run([sys.executable, '-m', 'sakust', 'check', cls.source], cwd=ROOT,
                               capture_output=True, timeout=20)
        if check.returncode:
            raise AssertionError(check.stderr.decode(errors='replace'))
        compilation = compile_source_file(cls.source)
        c = cls.root / 'client.c'
        c.write_text('#define SK_GC_STRESS 1\n' + compilation.emit_c(), encoding='ascii')
        compilation.link(c, cls.exe, 'native', ())
        server = ThreadingHTTPServer(('127.0.0.1', 0), Peer)
        cls.addClassCleanup(server.server_close)
        server.release = threading.Event()
        cls.base = f'http://127.0.0.1:{server.server_port}'
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(server.shutdown)
        cls.addClassCleanup(server.release.set)

    def invoke(self, path, *, mode='get', data=b'', extra='', limit=100000, timeout=3000, error=None):
        url = self.base + path if path.startswith('/') else path
        p = subprocess.run([self.exe, mode, url, str(limit), str(timeout), extra], input=data,
                           capture_output=True, cwd=self.root, timeout=10)
        if error is not None:
            self.assertEqual((p.returncode, p.stdout), (1, b''), p.stderr)
            self.assertIn(error, p.stderr)
        else:
            self.assertEqual((p.returncode, p.stderr), (0, b''))
        return p.stdout

    def test_binary_chunked_and_no_content_at_exact_limits(self):
        self.assertEqual(self.invoke('/binary', limit=len(DATA)), b'200\ntrue\napplication/octet-stream\n' + DATA)
        self.assertEqual(self.invoke('/chunks', limit=5), b'200\ntrue\n\na\x00b\xffc')
        self.assertEqual(self.invoke('/empty', limit=0), b'204\ntrue\napplication/octet-stream\n')

    def test_completed_error_response_and_redirect_preserve_body_and_status(self):
        self.assertEqual(self.invoke('/missing'), '404\nfalse\ntext/plain; charset=utf-8\nнет'.encode())
        self.assertEqual(self.invoke('/redirect'), b'302\nfalse\napplication/octet-stream\nmoved')
        self.assertEqual(self.invoke('/cached', limit=0), b'304\nfalse\n\n')

    def test_unusable_content_type_does_not_discard_a_complete_body(self):
        for path in ['/long-type', '/non-ascii-type']:
            with self.subTest(path=path):
                self.assertEqual(self.invoke(path), b'200\ntrue\n\npayload')

    def test_fetch_json_selects_only_complete_successful_documents(self):
        exe = self.root / 'fetch.exe'
        build = subprocess.run([sys.executable, '-m', 'sakust', 'build', 'examples/fetch_json.sak', '-o', exe],
                               cwd=ROOT, capture_output=True, timeout=45)
        self.assertEqual(build.returncode, 0, build.stderr)
        for path, pointer, expected in [('/items', '/a~1b/0/name', '"Чай"'), ('/items', '/a~1b/0/n', '1.2300e9')]:
            out = subprocess.check_output([exe, self.base + path, pointer], timeout=10)
            self.assertEqual(out, (expected + '\n').encode())
        for path, reason in [('/missing', b'HTTP 404'), ('/redirect', b'HTTP 302'), ('/short', b'HTTP'),
                             ('/items', b'pointer'), ('/bad-json', b'JSON byte'), ('/bad-utf8', b'UTF-8')]:
            with self.subTest(path=path):
                run = subprocess.run([exe, self.base + path, '/not-found'], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (1, b''), run.stderr)
                self.assertIn(reason, run.stderr)

    def test_post_sends_the_exact_slice_and_distinguishes_json_from_binary(self):
        for payload in (b'', b'\0\xfftea\0', DATA):
            got = self.invoke('/echo', mode='post', data=b'!' + payload + b'!', extra='application/octet-stream')
            self.assertEqual(got, b'201\ntrue\napplication/octet-stream\n' + payload)
        data = '{"город":"Орёл"}'.encode()
        self.assertEqual(self.invoke('/echo', mode='json', data=data), b'201\ntrue\napplication/json\n' + data)

    def test_query_encoding_is_byte_exact_and_does_not_escape_twice(self):
        q = 'ёж /?&=+%#🙂~_-.'
        expected = b'200\ntrue\ntext/plain\n'
        self.assertEqual(self.invoke('/find', mode='search', extra=q),
                         expected + ('/find?q=' + quote(q, safe='')).encode())
        self.assertEqual(self.invoke(self.base + '?x=%2F&y=+'), expected + b'/?x=%2F&y=+')
        self.assertEqual(self.invoke(self.base), expected + b'/')

    def test_abandoned_and_oversize_transfers_expose_no_prefix(self):
        for path, limit in [('/binary', len(DATA) - 1), ('/chunks', 4), ('/chunks', 0)]:
            with self.subTest(path=path, limit=limit):
                self.invoke(path, limit=limit, error=b'byte limit')
        self.invoke('/short', error=b'HTTP')

    def test_deadline_covers_header_and_body_waits(self):
        for path in ['/stall', '/no-headers']:
            with self.subTest(path=path):
                start = time.monotonic()
                self.invoke(path, timeout=300, error=b'timeout')
                # Allow for slow CI process creation, but catch WinHTTP's
                # multi-second synchronous read timeout on a silent peer.
                self.assertLess(time.monotonic() - start, 2.5)

    def test_bad_arguments_are_rejected_before_transfer(self):
        for url in ['', 'file:///a', 'http://', 'https:///missing', 'http://name@host/',
                    'http://host:0/', 'http://host:65536/', 'http://host:/', 'http://host:+1',
                    '/raw space', '/raw\nline', '/bad%Q0', '/x#frag', '/сырой', '/a\\b']:
            with self.subTest(url=url):
                self.invoke(url, error=b'URL')
        for timeout, limit in [(0, 10), (-1, 1), (2**31, 5), (200, -1)]:
            self.invoke('/', timeout=timeout, limit=limit, error=b'invalid')
        for media in ['', 'application/json\nsecond', 'text/чай']:
            self.invoke('/', mode='post', extra=media, data=b'!!', error=b'Content-Type')

    def test_cross_builder_diagnoses_native_dependency(self):
        result = subprocess.run([sys.executable, '-m', 'sakust', 'build', self.source, '--target', 'wasm32-wasi'],
                                capture_output=True, cwd=ROOT, timeout=20)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'std.http requires a native build', result.stderr)
