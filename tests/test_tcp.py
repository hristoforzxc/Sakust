"""Real loopback sockets, including timeouts and thread-local lifetimes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from sakust.library import build_library
from sakust.native import NativeCompilerError


@contextmanager
def process(*args):
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            yield child
            out, err = child.communicate(timeout=15)
            if child.returncode or out or err:
                raise AssertionError((child.returncode, out[:512], err[:1024]))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def line(child):
    data = []
    thread = threading.Thread(target=lambda: data.append(child.stdout.readline(128)), daemon=True)
    thread.start()
    thread.join(10)
    if not data or not data[0].endswith(b'\n'):
        child.kill()
        thread.join(2)
        raise RuntimeError(('missing child output', data, child.stderr.read(1024)))
    return data[0].rstrip()


def recv_exact(peer, count):
    data = bytearray()
    while len(data) < count:
        chunk = peer.recv(count - len(data))
        if not chunk:
            raise AssertionError(('short stream', len(data), count))
        data.extend(chunk)
    return data


class TcpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust tcp ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'main.sak'

    def compile(self, body):
        self.source.write_text('import std.tcp;\n' + body, encoding='utf-8')
        return compile_source_file(self.source)

    def build(self, body, *, header='#define SK_GC_STRESS 1\n'):
        try:
            app = self.compile(body)
        except CompileError as exc:
            self.fail(exc.format())
        code = app.emit_c()
        src = self.root / 'probe.c'
        src.write_text(header + code, 'ascii')
        exe = self.root / 'main.exe'
        app.link(src, exe, 'native', ())
        return exe

    def test_forever_reads_and_writes_restore_deadlines_across_aliases(self):
        exe = self.build('''
            func main() {
                let f = std.tcp.forever();
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                defer std.tcp.stop(l.value);
                let c = std.tcp.connect("127.0.0.1", l.port, f);
                assert(c.ok, c.error);
                let p = std.tcp.accept(l.value, f);
                assert(p.ok, p.error);
                let s = p.value;
                let alias = s;
                let data: Array<U8> = [99, 0, 254, 1, 2, 80];
                var dest: Array<U8> = array_filled(9, 55);
                for i in 0..8 {
                    let sent = std.tcp.write_from(c.value, data, 1, 4, f);
                    assert(sent.ok && sent.written == 4, sent.error);
                    let events = std.tcp.wait([std.tcp.watch(s, true, false)], f);
                    assert(events.ok && len(events.items) == 1 && events.items[0].readable, "wait");
                    let first = std.tcp.read_into(s, dest, 1, 1, f);
                    assert(first.ok && !first.done && first.count == 1 && dest[1] == 0, "first");
                    let rest = std.tcp.read_exact_into(s, dest, 2, 3, f);
                    assert(rest.ok && rest.count == 3 && dest[0] == 55 && dest[2] == 254 && dest[5] == 55, rest.error);
                    assert(std.tcp.read(alias, 1, 0).timeout, "nonblocking after forever");
                    let parts = array_filled(30, bytes_from([0, 1, 2]));
                    assert(std.tcp.writev(alias, parts, 1, f).written == 89, "gather");
                    assert(std.tcp.read_more(s, bytes_from([255]), 2, 2).timeout, "deadline after gather");
                    let r = std.tcp.read_exact(c.value, 89, f);
                    assert(r.ok && byte_at(r.value, 0) == 1 && byte_at(r.value, 88) == 2, r.error);
                    assert(std.tcp.write(c.value, bytes_from([3]), 0).ok, "probe after read");
                    let got = std.tcp.read_more(s, bytes_from([1, 2]), 10, f);
                    assert(got.ok && got.value == bytes_from([1, 2, 3]), got.error);
                    assert(std.tcp.read_exact_into(alias, dest, 0, 1, 3).timeout, "timeout after read_more");
                    assert(std.tcp.writev(s, [got.value], 1, f).written == 2, "scatter");
                    assert(std.tcp.read_into(alias, dest, 0, 1, 0).timeout, "probe after scatter");
                    assert(std.tcp.read_exact(c.value, 2, 3000).value == bytes_from([2, 3]), "echo");
                }
                assert(std.tcp.shutdown_write(c.value).ok, "half-close");
                let end = std.tcp.read(s, 1, f);
                assert(end.ok && end.done && !end.timeout, end.error);
                assert(std.tcp.close(alias).ok && !std.tcp.read(s, 1, f).ok, "stale read");
                assert(std.tcp.close(c.value).ok, "close");
            }
        ''')
        with process(exe):
            pass

    def test_forever_accept_wait_fragmented_read_and_early_eof(self):
        exe = self.build('''
            func serve(c: std.tcp.Connection) -> Int {
                let f = std.tcp.forever();
                let s = c.value;
                var events: Array<std.tcp.Event> = [];
                let ready = std.tcp.wait_into([std.tcp.watch(s, true, false)], events, f);
                assert(ready.ok && len(events) == 1, ready.error);
                let r = std.tcp.read_exact(s, 5, f);
                assert(!r.ok && r.done && !r.timeout && r.value == encode_utf8("abc"), r.error);
                assert(std.tcp.write(s, r.value, f).ok, "reply");
                return len(r.value);
            }
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                print(l.port);
                flush_stdout();
                let count = parallel_accept(l.value, 2, std.tcp.forever(), 2, serve);
                assert(count.ok && count.accepted == 2 && count.failed == 0 && count.total == 6, count.error);
                assert(std.tcp.accept(l.value, 0).timeout, "listener still nonblocking");
                assert(std.tcp.stop(l.value).ok, "stop");
            }
        ''')
        with process(exe) as child:
            address = ('127.0.0.1', int(line(child)))
            with socket.create_connection(address, timeout=5) as a, socket.create_connection(address, timeout=5) as b:
                for peer in (a, b):
                    peer.sendall(b'a')
                for peer in (b, a):
                    peer.sendall(b'bc')
                    peer.shutdown(socket.SHUT_WR)
                    self.assertEqual(recv_exact(peer, 3), b'abc')
                    self.assertEqual(peer.recv(1), b'')

    def test_numeric_endpoints_dns_slices_limits_and_stale_handles(self):
        exe = self.build('''
            func main() {
                let ips = std.tcp.resolve(slice(".127.0.0.1!", 1, 10));
                assert(ips.ok && len(ips.values) == 1 && ips.values[0] == "127.0.0.1", ips.error);
                assert(!std.tcp.resolve("").ok && !std.tcp.resolve(join(array_filled(256, "x"), "")).ok, "host length");
                for addr in ["", "localhost", "127.0.0.1:1", "::1%", "::1%4294967296", "::1%a"] {
                    assert(!std.tcp.listen(addr, 0).ok, "invalid address");
                    assert(!std.tcp.connect(addr, 1, 0).ok, "only numeric endpoints");
                }
                let addr = ips.values[0];
                assert(!std.tcp.listen(addr, -1).ok && !std.tcp.listen(addr, 65536).ok, "port");
                assert(!std.tcp.connect(addr, 0, 0).ok && !std.tcp.connect(addr, 1, -1).ok, "connect");
                let first = std.tcp.listen(addr, 0);
                assert(first.ok && first.port > 0, first.error);
                assert(!std.tcp.listen(addr, first.port).ok, "duplicate bind");
                let old = first.value;
                let no_client = std.tcp.accept(old, 0);
                assert(!no_client.ok && no_client.timeout && no_client.error != "", "nonblocking accept");
                assert(std.tcp.accept(old, 10).timeout, "timed accept");
                assert(!std.tcp.accept(old, 2147483648).timeout, "invalid deadline");
                assert(std.tcp.stop(first.value).ok, "stop");
                let l = std.tcp.listen(addr, 0);
                assert(l.ok && !std.tcp.stop(old).ok && !std.tcp.accept(old, 1).ok, "new listener");
                assert(!std.tcp.wait([std.tcp.watch_listener(old)], 0).ok, "old watch");
                let watch = std.tcp.watch_listener(l.value);
                assert(!std.tcp.wait([watch, watch], 0).ok, "duplicate watch");
                assert(!std.tcp.wait([], 0).ok && !std.tcp.wait([watch], -1).ok, "invalid waits");
                let idle = std.tcp.wait([watch], 4);
                assert(idle.ok && len(idle.items) == 0, idle.error);
                let a = std.tcp.connect(addr, l.port, 3000);
                assert(a.ok && !a.timeout && a.port == l.port && a.address == addr, a.error);
                let pending = std.tcp.wait([watch], 3000);
                assert(pending.ok && len(pending.items) == 1 && pending.items[0].readable, pending.error);
                let b = std.tcp.accept(l.value, 0);
                assert(b.ok && b.address == addr && b.port > 0, b.error);
                assert(std.tcp.no_delay(b.value, true).ok && std.tcp.no_delay(b.value, false).ok, "nodelay");
                assert(std.tcp.read_exact(a.value, 0, 0).ok && !std.tcp.read(a.value, 0, 0).ok, "zero");
                assert(!std.tcp.read_exact(a.value, -1, 3).ok && !std.tcp.read(a.value, 16777217, 2).ok, "read limit");
                assert(std.tcp.read(a.value, 16, 0).timeout, "nothing sent");
                assert(!std.tcp.read(a.value, 1, -1).ok && !std.tcp.write(a.value, encode_utf8("x"), -1).ok, "deadline");
                assert(std.tcp.write(a.value, encode_utf8(""), 0).ok, "empty write");
                assert(!std.tcp.wait([std.tcp.watch(a.value, false, false)], 0).ok, "no interests");
                assert(std.tcp.close(a.value).ok, "close client");
                let next = std.tcp.connect(addr, l.port, 3000);
                assert(next.ok && !std.tcp.close(a.value).ok, "stale handle");
                assert(!std.tcp.write(a.value, encode_utf8("!"), 0).ok && !std.tcp.no_delay(a.value, true).ok, "stale writes");
                assert(!std.tcp.read(a.value, 1, 0).ok && !std.tcp.shutdown_write(a.value).ok, "stale read");
                let d = std.tcp.accept(l.value, 3000);
                assert(d.ok && std.tcp.stop(l.value).ok, d.error);
                assert(std.tcp.write(next.value, encode_utf8("new"), 0).written == 3, "new socket");
                assert(std.tcp.read_exact(d.value, 3, 3000).value == encode_utf8("new"), "wrong socket");
                assert(std.tcp.close(b.value).ok && std.tcp.close(d.value).ok && std.tcp.close(next.value).ok, "close");
            }
        ''')
        with process(exe):
            pass

    def test_fragmented_exact_reads_partial_timeout_and_half_close(self):
        exe = self.build('''
            func main() {
                let l = std.tcp.listen(arg_at(0), 0);
                assert(l.ok, l.error);
                print(l.port);
                flush_stdout();
                let peer = std.tcp.accept(l.value, 5000);
                assert(peer.ok && peer.address == arg_at(0), peer.error);
                defer std.tcp.close(peer.value);
                let s = peer.value;
                let ready = std.tcp.wait([std.tcp.watch(s, true, false)], 5000);
                assert(ready.ok && len(ready.items) == 1, ready.error);
                let short = std.tcp.read_exact(s, 10, 80);
                assert(!short.ok && !short.done && short.timeout && short.value == encode_utf8("abc"), short.error);
                assert(std.tcp.write(s, short.value, 3000).ok, "return partial");
                let body = std.tcp.read_exact(s, parse_int(arg_at(1)), 5000);
                assert(body.ok && !body.done && !body.timeout, body.error);
                let truncated = std.tcp.read_exact(s, 8, 5000);
                assert(!truncated.ok && truncated.done && !truncated.timeout, truncated.error);
                assert(truncated.value == bytes_from([0,255,1]), "truncated frame");
                let done = std.tcp.read(s, 16777216, 1000);
                assert(done.ok && done.done && len(done.value) == 0, done.error);
                let reply = std.tcp.write(s, body.value, 5000);
                assert(reply.ok && reply.written == len(body.value), reply.error);
                assert(std.tcp.shutdown_write(s).ok && std.tcp.shutdown_write(s).ok, "half-close");
                assert(!std.tcp.write(s, encode_utf8("!"), 0).ok, "write after shutdown");
                assert(!std.tcp.wait([std.tcp.watch(s, false, true)], 0).ok, "shutdown watch");
            }
        ''')
        data = ('чай 🍵'.encode() + bytes(range(256))) * 9001
        addrs = ['127.0.0.1']
        if socket.has_ipv6:
            try:
                with socket.socket(socket.AF_INET6) as check:
                    check.bind(('::1', 0))
            except OSError:
                pass
            else:
                addrs.append('::1')
        for addr in addrs:
            with self.subTest(address=addr), process(exe, addr, str(len(data))) as child:
                with socket.create_connection((addr, int(line(child))), timeout=10) as peer:
                    peer.sendall(b'abc')
                    self.assertEqual(recv_exact(peer, 3), b'abc')
                    for i in range(0, len(data), 7919):
                        peer.sendall(data[i:i + 7919])
                    peer.sendall(b'\0\xff\x01')
                    peer.shutdown(socket.SHUT_WR)
                    self.assertEqual(recv_exact(peer, len(data)), data)
                    self.assertEqual(peer.recv(1), b'')

    def test_many_connections_order_interests_aliases_and_peer_eof(self):
        exe = self.build('''
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                var clients: Array<Stream> = [];
                var peers: Array<Stream> = [];
                var watches: Array<Watch> = [];
                for i in 0..48 {
                    let client = std.tcp.connect("127.0.0.1", l.port, 3000);
                    assert(client.ok, client.error);
                    let peer = std.tcp.accept(l.value, 3000);
                    assert(peer.ok, peer.error);
                    push(clients, client.value);
                    push(peers, peer.value);
                    push(watches, std.tcp.watch(peer.value, true, i % 3 == 1));
                }
                let events = std.tcp.wait(watches, 3000);
                assert(events.ok && len(events.items) == 16, events.error);
                for i, item in events.items {
                    assert(item.index == 3 * i + 1 && item.writable && !item.readable && !item.failed, "event order");
                }
                push(watches, std.tcp.watch(peers[0], false, true));
                assert(!std.tcp.wait(watches, 0).ok, "same stream listed twice");
                clear(watches);
                for peer in peers { push(watches, std.tcp.watch(peer, true, false)); }
                push(watches, std.tcp.watch_listener(l.value));
                assert(std.tcp.write(clients[39], encode_utf8("q"), 3000).ok, "send");
                let data = std.tcp.wait(watches, 3000);
                assert(data.ok && len(data.items) == 1 && data.items[0].index == 39 && data.items[0].readable, data.error);
                let ready = std.tcp.read(peers[39], 32, 0);
                assert(ready.ok && ready.value == encode_utf8("q"), ready.error);
                assert(std.tcp.shutdown_write(clients[0]).ok, "close tx");
                let fin = std.tcp.wait(watches, 3000);
                assert(fin.ok && len(fin.items) == 1 && fin.items[0].index == 0, fin.error);
                assert(fin.items[0].readable || fin.items[0].hangup, "no EOF event");
                assert(std.tcp.read(peers[0], 1, 0).done, "lost EOF");
                for s in clients { assert(std.tcp.close(s).ok, "client close"); }
                for s in peers { assert(std.tcp.close(s).ok, "peer close"); }
                assert(!std.tcp.wait(watches, 0).ok, "stale watches");
            }
        ''')
        with process(exe):
            pass

    def test_full_send_buffer_reports_exact_progress_and_can_resume(self):
        exe = self.build('''
            func main() {
                let conn = std.tcp.connect("127.0.0.1", parse_int(arg_at(0)), 5000);
                assert(conn.ok, conn.error);
                defer std.tcp.close(conn.value);
                let a: Array<U8> = array_filled(8388608, 223);
                let data = bytes_from(a) + encode_utf8("tail");
                let partial = std.tcp.write(conn.value, data, 30);
                assert(!partial.ok && partial.timeout && partial.written > 0 && partial.written < len(data), partial.error);
                print(partial.written);
                flush_stdout();
                let go = std.tcp.read_exact(conn.value, 2, 5000);
                assert(go.ok && go.value == encode_utf8("ok"), go.error);
                let rest = std.tcp.write(conn.value, slice(data, partial.written, len(data)), 10000);
                assert(rest.ok && rest.written == len(data) - partial.written, rest.error);
            }
        ''')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
            listener.settimeout(10)
            listener.listen()
            with process(exe, str(listener.getsockname()[1])) as child, listener.accept()[0] as peer:
                peer.settimeout(10)
                amount = int(line(child))
                self.assertEqual(recv_exact(peer, amount), b'\xdf' * amount)
                peer.sendall(b'ok')
                self.assertEqual(recv_exact(peer, 8388612 - amount), b'\xdf' * (8388608 - amount) + b'tail')
                self.assertEqual(peer.recv(1), b'')

    def test_writev_offsets_across_slices_empty_parts_and_multiple_batches(self):
        exe = self.build('''
            func main() {
                let conn = std.tcp.connect("127.0.0.1", parse_int(arg_at(0)), 5000);
                assert(conn.ok, conn.error);
                let socket = conn.value;
                let empty = encode_utf8("");
                let source = encode_utf8(".мир!🍵?");
                var parts = [empty, slice(source, 1, len(source) - 1), empty];
                var total = len(source) - 2;
                for i in 0..40 {
                    push(parts, bytes_from([i, 0, 255 - i]));
                    push(parts, empty);
                    total = total + 3;
                }
                let nothing = std.tcp.writev(socket, [], 0, 0);
                assert(nothing.ok && nothing.written == 0 && !nothing.timeout, nothing.error);
                assert(std.tcp.writev(socket, [empty, empty], 0, 0).ok, "only empty parts");
                for offset in [-1, total + 1, 9223372036854775807] {
                    let invalid = std.tcp.writev(socket, parts, offset, 1000);
                    assert(!invalid.ok && !invalid.timeout && invalid.written == 0 && invalid.error != "", "invalid offset");
                }
                assert(!std.tcp.writev(socket, parts, 0, -1).ok, "negative timeout");
                assert(!std.tcp.writev(socket, parts, 0, 2147483648).ok, "oversized timeout");
                for pos in 0..total + 1 {
                    let result = std.tcp.writev(socket, parts, pos, 5000);
                    assert(result.ok && !result.timeout && result.written == total - pos, result.error);
                }
                assert(std.tcp.shutdown_write(socket).ok, "shutdown");
                assert(!std.tcp.writev(socket, parts, 0, 0).ok, "write after shutdown");
                assert(std.tcp.close(socket).ok, "close");
                assert(!std.tcp.writev(socket, [], 0, 0).ok, "closed socket");
            }
        ''')
        payload = 'мир!🍵'.encode() + b''.join(bytes([i, 0, 255 - i]) for i in range(40))
        expected = b''.join(payload[pos:] for pos in range(len(payload) + 1))
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.settimeout(10)
            listener.listen()
            with process(exe, str(listener.getsockname()[1])), listener.accept()[0] as peer:
                peer.settimeout(10)
                self.assertEqual(recv_exact(peer, len(expected)), expected)
                self.assertEqual(peer.recv(1), b'')

    def test_writev_partial_progress_resumes_at_absolute_byte_offset(self):
        exe = self.build('''
            func main() {
                let conn = std.tcp.connect("127.0.0.1", parse_int(arg_at(0)), 5000);
                assert(conn.ok, conn.error);
                defer std.tcp.close(conn.value);
                let empty = encode_utf8("");
                var parts = [encode_utf8("skip-header"), empty];
                var total = 11;
                for i in 0..8 {
                    var block: Array<U8> = array_filled(1048583, to_u8(i + 192));
                    push(parts, bytes_from([i, 0, 255]));
                    push(parts, take_bytes(block));
                    push(parts, empty);
                    total = total + 1048586;
                }
                push(parts, encode_utf8("tail"));
                total = total + 4;
                let partial = std.tcp.writev(conn.value, parts, 5, 40);
                assert(!partial.ok && partial.timeout && partial.written > 0 && partial.written < total - 5, partial.error);
                print(partial.written);
                flush_stdout();
                let go = std.tcp.read_exact(conn.value, 2, 5000);
                assert(go.ok && go.value == encode_utf8("ok"), go.error);
                let resume = partial.written + 5;
                let rest = std.tcp.writev(conn.value, parts, resume, 10000);
                assert(rest.ok && rest.written == total - resume, rest.error);
            }
        ''')
        payload = (b'header' + b''.join(bytes([i, 0, 255]) + bytes([i + 192]) * 1048583
                                      for i in range(8)) + b'tail')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
            listener.settimeout(10)
            listener.listen()
            with process(exe, str(listener.getsockname()[1])) as child, listener.accept()[0] as peer:
                peer.settimeout(12)
                amount = int(line(child))
                self.assertTrue(0 < amount < len(payload))
                self.assertEqual(recv_exact(peer, amount), payload[:amount])
                peer.sendall(b'ok')
                self.assertEqual(recv_exact(peer, len(payload) - amount), payload[amount:])
                self.assertEqual(peer.recv(1), b'')

    def test_writev_does_not_allocate_per_call(self):
        source = '''
            func main() {
                let listener = std.tcp.listen("127.0.0.1", 0);
                assert(listener.ok, listener.error);
                let client = std.tcp.connect("127.0.0.1", listener.port, 5000);
                let peer = std.tcp.accept(listener.value, 5000);
                assert(client.ok && peer.ok && std.tcp.no_delay(client.value, true).ok, "open");
                let repeat = parse_int(arg_at(0));
                let parts = [encode_utf8("abc"), encode_utf8(""), bytes_from([0, 255]), encode_utf8("end")];
                var dest: Array<U8> = array_filled(6, 0);
                for i in 0..repeat {
                    let sent = std.tcp.writev(client.value, parts, 2, 5000);
                    assert(sent.ok && sent.written == 6, sent.error);
                    let got = std.tcp.read_exact_into(peer.value, dest, 0, 6, 5000);
                    assert(got.ok && got.count == 6 && dest[0] == 99 && dest[2] == 255 && dest[5] == 100, got.error);
                }
            }
        '''
        here = Path(__file__).resolve().parent
        header = ('#define _POSIX_C_SOURCE 200809L\n' + (here / 'heap_meter.h').read_text('ascii')
                  + '\n' + (here.parent / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
        exe = self.build(source, header=header)
        counts = []
        for repeat in (1, 4096):
            run = subprocess.run([exe, str(repeat)], capture_output=True, timeout=30)
            self.assertEqual((run.returncode, run.stdout), (0, b''), run.stderr)
            usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', run.stderr)
            self.assertIsNotNone(usage, run.stderr)
            counts.append(int(usage[1]))
        self.assertEqual(counts[0], counts[1])

    def test_refused_connect_and_client_roundtrip(self):
        exe = self.build('''
            func main() {
                let port = parse_int(arg_at(0));
                let refused = std.tcp.connect("127.0.0.1", parse_int(arg_at(1)), 5000);
                assert(!refused.ok && !refused.timeout && refused.error != "", "refused");
                let s = std.tcp.connect("127.0.0.1", port, 3000);
                assert(s.ok && s.address == "127.0.0.1" && s.port == port, s.error);
                defer std.tcp.close(s.value);
                let payload = encode_utf8(".чай 🍵!");
                let wrote = std.tcp.write(s.value, slice(payload, 1, len(payload) - 1), 3000);
                assert(wrote.ok && wrote.written == len(payload) - 2, wrote.error);
                assert(std.tcp.shutdown_write(s.value).ok, "end request");
                let data = std.tcp.read_exact(s.value, 6, 3000);
                assert(data.ok && data.value == bytes_from([0,255,1,2,3,4]), data.error);
            }
        ''')
        with socket.socket() as listener, socket.socket() as unused:
            listener.bind(('127.0.0.1', 0))
            unused.bind(('127.0.0.1', 0))
            listener.settimeout(12)
            listener.listen()
            with process(exe, str(listener.getsockname()[1]), str(unused.getsockname()[1])), listener.accept()[0] as peer:
                peer.settimeout(10)
                request = 'чай 🍵'.encode()
                self.assertEqual(recv_exact(peer, len(request)), request)
                self.assertEqual(peer.recv(1), b'')
                peer.sendall(b'\0\xff\1\2\3\4')

    def test_tasks_and_map_release_forgotten_sockets_and_preserve_caller(self):
        exe = self.build('''
            import std.task;
            import std.result;
            func local(port: Int) -> Int {
                let l = std.tcp.listen("127.0.0.1", port);
                assert(l.ok, l.error);
                return l.port;
            }
            func reopen(port: Int) {
                let other = std.tcp.listen("127.0.0.1", port);
                assert(other.ok && std.tcp.stop(other.value).ok, "leaked listener");
            }
            func check() -> Result<Int, String> {
                let main = std.tcp.listen("127.0.0.1", 0);
                assert(main.ok, main.error);
                let job = task_start(0, local)?;
                let ports = parallel_map(array_filled(8, 0), 4, local);
                for port in ports { reopen(port); }
                let first = std.task.join(job)?;
                reopen(first);
                for i in 0..4 {
                    let repeats = parallel_map([first, first, first], 1, local);
                    assert(repeats[2] == first, "callback cleanup");
                }
                let a = std.tcp.connect("127.0.0.1", main.port, 3000);
                let b = std.tcp.accept(main.value, 3000);
                assert(a.ok && b.ok && std.tcp.stop(main.value).ok, "lost caller socket");
                return ::Ok(len(ports));
            }
            func main() {
                match check() { Ok(n) { assert(n == 8, "jobs"); } Err(error) { assert(false, error); } }
            }
        ''')
        with process(exe):
            pass

    def test_worker_handles_are_private_even_inside_generic_containers(self):
        for decl, expr, reason in [
            ('func f(v: Stream) -> Int {return 0;}', 'task_start(std.tcp.connect("127.0.0.1", 1, 0).value,f)',
             'cannot share std.tcp.Stream'),
            ('func f(v: ListenResult) -> Int {return 0;}', 'parallel_map([std.tcp.listen("::1",0)],1,f)',
             'cannot share std.tcp.Listener'),
            ('func f(v: Int) -> Array<Watch> {return [];}', 'task_start(0,f)', 'cannot return std.tcp.Watch'),
            ('enum E { Empty; S(Map<Int,Array<Connection>>); } func f(v: Int) -> E {return ::Empty;}',
             'parallel_map([0],1,f)', 'cannot return std.tcp.Stream'),
            ('func f(v: Stream) -> Int {return v.token.slot;}', '', 'private'),
        ]:
            with self.subTest(source=decl), self.assertRaisesRegex(CompileError, reason):
                self.compile('import std.task; import std.result; ' + decl + ' func main() {' + (expr + ';' if expr else '') + '}')

    def test_http_workers_return_tcp_bytes_and_close_forgotten_peers(self):
        exe = self.build('''
            import std.server;
            func proxy(r: Request, port: Int) -> Reply {
                let peer = std.tcp.connect("127.0.0.1", port, 5000);
                assert(peer.ok, peer.error);
                let sent = std.tcp.write(peer.value, r.body, 5000);
                assert(sent.ok, sent.error);
                let reply = std.tcp.read_exact(peer.value, len(r.body) + 2, 5000);
                assert(reply.ok, reply.error);
                return Reply { status: 200, content_type: "application/octet-stream",
                               body: slice(reply.value, 1, len(reply.value) - 1) };
            }
            func main() {
                let main_peer = std.tcp.listen("127.0.0.1", 0);
                assert(main_peer.ok, main_peer.error);
                let server = std.server.listen(0);
                assert(server.ok, server.error);
                print(server.port);
                flush_stdout();
                let result = parallel_serve(server, 2, 65536, 10000, 8, parse_int(arg_at(0)), proxy);
                assert(result.ok && result.replied == 8, result.error);
                assert(std.server.close(server).ok && std.tcp.stop(main_peer.value).ok, "main listeners");
            }
        ''')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.settimeout(10)
            listener.listen()
            with process(exe, str(listener.getsockname()[1])) as child:
                port = int(line(child))
                with ThreadPoolExecutor(max_workers=2) as pool:
                    for batch in range(4):
                        def post(data):
                            connection = HTTPConnection('127.0.0.1', port, timeout=10)
                            try:
                                connection.request('POST', '/', body=data)
                                with connection.getresponse() as reply:
                                    return reply.status, reply.read()
                            finally:
                                connection.close()

                        messages = [bytes([batch, i]) + bytes(range(256)) * 17 for i in (0, 1)]
                        futures = [pool.submit(post, message) for message in messages]
                        with listener.accept()[0] as a, listener.accept()[0] as b:
                            for peer in (b, a):
                                peer.settimeout(10)
                                data = recv_exact(peer, len(messages[0]))
                                peer.sendall(b'!' + data[::-1] + b'!')
                                # The worker must drop this peer before handling
                                # another request, not just on process exit.
                                self.assertEqual(peer.recv(1), b'')
                        for pending, expected in zip(futures, messages):
                            self.assertEqual(pending.result(timeout=10), (200, expected[::-1]))

    def test_exact_read_deadline_covers_all_packets_and_preserves_tail(self):
        exe = self.build('''
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                print(l.port);
                flush_stdout();
                let peer = std.tcp.accept(l.value, 5000);
                assert(peer.ok, peer.error);
                let s = peer.value;
                let ready = std.tcp.wait([std.tcp.watch(s, true, false)], 5000);
                assert(ready.ok && len(ready.items) == 1, ready.error);
                let now = std.tcp.read_exact(s, 10, 0);
                assert(now.timeout && !now.done && !now.ok && now.value == encode_utf8("!"), now.error);
                assert(std.tcp.write(s, now.value, 5000).ok, "sync");
                let partial = std.tcp.read_exact(s, 32, 360);
                assert(partial.timeout && !partial.ok && !partial.done && len(partial.value) < 32, "deadline reset");
                let rest = std.tcp.read_exact(s, 32 - len(partial.value), 5000);
                assert(rest.ok && std.tcp.write(s, partial.value + rest.value, 5000).ok, rest.error);
                assert(std.tcp.close(s).ok && std.tcp.stop(l.value).ok, "close");
            }
        ''')
        with process(exe) as child, socket.create_connection(('127.0.0.1', int(line(child))), timeout=10) as peer:
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            peer.sendall(b'!')
            self.assertEqual(peer.recv(1), b'!')
            for i in range(32):
                peer.sendall(bytes([i]))
                time.sleep(0.03)
            self.assertEqual(recv_exact(peer, 32), bytes(range(32)))

    def test_zero_connect_and_repeated_close_do_not_reactivate_aliases(self):
        exe = self.build('''
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let immediate = std.tcp.connect("127.0.0.1", l.port, 0);
                assert(immediate.ok || immediate.timeout, immediate.error);
                if immediate.ok { assert(std.tcp.close(immediate.value).ok, "close immediate"); }
                assert(std.tcp.stop(l.value).ok, "stop");
                let next = std.tcp.listen("127.0.0.1", 0);
                assert(next.ok, next.error);
                for i in 0..128 {
                    let client = std.tcp.connect("127.0.0.1", next.port, 5000);
                    assert(client.ok, client.error);
                    let peer = std.tcp.accept(next.value, 5000);
                    assert(peer.ok && !std.tcp.close(immediate.value).ok, "old alias");
                    assert(std.tcp.write(client.value, bytes_from([42]), 5000).ok, "send");
                    assert(std.tcp.read_exact(peer.value, 1, 5000).value == bytes_from([42]), "content");
                    assert(std.tcp.close(peer.value).ok && std.tcp.close(client.value).ok, "close");
                }
            }
        ''')
        with process(exe):
            pass

    def test_array_ranges_short_reads_poll_into_and_readiness_reuse(self):
        exe = self.build('''
            func main() {
                let listener = std.tcp.listen("127.0.0.1", 0);
                assert(listener.ok, listener.error);
                let c = std.tcp.connect("127.0.0.1", listener.port, 5000);
                let p = std.tcp.accept(listener.value, 5000);
                assert(c.ok && p.ok, "open");
                var data: Array<U8> = [255, 33, 0, 1, 255, 10, 254];
                var dest: Array<U8> = array_filled(10, 100);
                let watches = [std.tcp.watch(p.value, true, false)];
                var events: Array<Event> = [];
                let alias = events;
                assert(std.tcp.wait_into(watches, events, 0).ok && len(alias) == 0, "idle");
                for offset in [-1, 8, 9223372036854775807] {
                    assert(!std.tcp.write_from(c.value, data, offset, 4, 0).ok, "write range");
                    assert(!std.tcp.read_into(p.value, dest, offset, 4, 0).ok, "read range");
                }
                for size in [-1, 11, 9223372036854775807] {
                    assert(!std.tcp.write_from(c.value, data, 1, size, 0).ok, "write count");
                    assert(!std.tcp.read_exact_into(p.value, dest, 1, size, 0).ok, "read count");
                }
                assert(!std.tcp.read_into(p.value, dest, 0, 0, 1).ok, "zero limit");
                assert(std.tcp.read_exact_into(p.value, dest, len(dest), 0, 0).ok, "zero at end");
                assert(std.tcp.read_exact_into(p.value, [], 0, 0, 0).ok, "empty array");
                assert(std.tcp.write_from(c.value, [], 0, 0, 1).ok, "empty write");
                assert(!std.tcp.write_from(c.value, data, 0, 1, -1).ok, "invalid time");
                let sent = std.tcp.write_from(c.value, data, 1, 5, 1000);
                assert(sent.ok && sent.written == 5, sent.error);
                clear(data);
                assert(std.tcp.wait_into(watches, events, 3000).ok, "wait");
                assert(len(alias) == 1 && alias[0].readable && alias[0].index == 0, "ready");
                let pending = std.tcp.read_exact_into(p.value, dest, 2, 7, 50);
                assert(!pending.ok && pending.timeout && !pending.done && pending.count == 5, pending.error);
                assert(bytes_from(dest) == bytes_from([100,100,33,0,1,255,10,100,100,100]), "changed guards");
                assert(!std.tcp.wait_into([watches[0], watches[0]], alias, 0).ok && len(events) == 0, "stale result");
                assert(std.tcp.write_from(c.value, dest, 4, 3, 1000).written == 3, "write from read");
                assert(std.tcp.shutdown_write(c.value).ok, "end");
                let rest = std.tcp.read_exact_into(p.value, dest, 7, 3, 3000);
                assert(rest.ok && rest.count == 3 && !rest.done, rest.error);
                assert(bytes_from(dest) == bytes_from([100,100,33,0,1,255,10,1,255,10]), "read tail");
                let eof = std.tcp.read_into(p.value, dest, 0, 9, 3000);
                assert(eof.ok && eof.done && eof.count == 0, eof.error);
                let short = std.tcp.read_exact_into(p.value, dest, 0, 9, 3000);
                assert(!short.ok && short.done && short.count == 0 && !short.timeout, short.error);
                assert(std.tcp.close(p.value).ok, "close");
                assert(!std.tcp.read_into(p.value, dest, 0, 1, 0).ok, "stale stream");
            }
        ''')
        with process(exe):
            pass

    def test_shared_receive_tail_keeps_interleaved_sockets_and_snapshots_disjoint(self):
        # Interleave two independent streams. An intervening packet must
        # prevent an append to an older suffix, even within the same page.
        body = '''
            func read_all(s: std.tcp.Stream, prefix: Bytes, amount: Int) -> Bytes {
                var value = prefix;
                while len(value) < len(prefix) + amount {
                    let r = std.tcp.read_more(s, value, 65536, 5000);
                    assert(r.ok && !r.done && len(r.value) > len(value), r.error);
                    value = r.value;
                }
                assert(len(value) == len(prefix) + amount, "length");
                return value;
            }
            func main() {
                let ls = std.tcp.listen("127.0.0.1", 0);
                let a = std.tcp.connect("127.0.0.1", ls.port, 5000);
                let p = std.tcp.accept(ls.value, 5000);
                let b = std.tcp.connect("127.0.0.1", ls.port, 5000);
                let q = std.tcp.accept(ls.value, 5000);
                assert(ls.ok && a.ok && p.ok && b.ok && q.ok, "connections");
                let empty = encode_utf8("");
                var x: Array<U8> = array_filled(3072, 170);
                var y: Array<U8> = array_filled(4096, 85);
                var saved: Array<Bytes> = [];
                for i in 0..256 {
                    x[0] = to_u8(i);
                    y[4095] = to_u8(255 - i);
                    assert(std.tcp.write_from(a.value, x, 0, len(x), 5000).ok, "write a");
                    let ax = read_all(p.value, empty, len(x));
                    assert(std.tcp.read_more(q.value, empty, 65536, 0).timeout, "empty peer");
                    assert(std.tcp.write_from(b.value, y, 0, len(y), 5000).ok, "write b");
                    let by = read_all(q.value, empty, len(y));
                    if i % 8 == 0 {
                        assert(std.tcp.write_from(a.value, x, 0, 9, 5000).ok, "branch");
                        let more = read_all(p.value, ax, 9);
                        assert(slice(more, 0, len(ax)) == ax && slice(more, len(ax), len(more)) == slice(ax, 0, 9), "tail");
                        push(saved, slice(ax, 0, 2));
                        push(saved, slice(by, len(by) - 2, len(by)));
                    }
                    assert(len(ax) == 3072 && byte_at(ax, 0) == i && byte_at(ax, 3071) == 170, "a changed");
                    assert(len(by) == 4096 && byte_at(by, 0) == 85 && byte_at(by, 4095) == 255 - i, "b changed");
                }
                for i in 0..32 {
                    let left = saved[i * 2];
                    let right = saved[i * 2 + 1];
                    assert(byte_at(left, 0) == i * 8 && byte_at(left, 1) == 170, "old a");
                    assert(byte_at(right, 0) == 85 && byte_at(right, 1) == 255 - i * 8, "old b");
                }
            }
        '''
        here = Path(__file__).resolve().parent
        header = ('#define _POSIX_C_SOURCE 200809L\n' + (here / 'heap_meter.h').read_text('ascii')
                  + '\n' + (here.parent / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
        for stress in (False, True):
            with self.subTest(stress=stress):
                exe = self.build(body, header=('#define SK_GC_STRESS 1\n' if stress else '') + header)
                result = subprocess.run([exe], capture_output=True, timeout=30)
                self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
                usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', result.stderr)
                self.assertIsNotNone(usage, result.stderr)
                self.assertLess(int(usage[3]), 2 * 1024 * 1024)
                if not stress:
                    # A separate 64 KiB window for all 512 packets would
                    # request over 32 MiB. Allow split receives and retries.
                    self.assertLess(int(usage[2]), 8 * 1024 * 1024, result.stderr)

    def test_read_more_snapshots_branches_timeouts_eof_and_limits(self):
        exe = self.build('''
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let c = std.tcp.connect("127.0.0.1", l.port, 5000);
                let peer = std.tcp.accept(l.value, 5000);
                assert(c.ok && peer.ok && std.tcp.no_delay(c.value, true).ok, "open");
                let s = peer.value;
                let first = encode_utf8(join(array_filled(8192, "X"), ""));
                for count in [-1, 0, 16777217, 9223372036854775807] {
                    let r = std.tcp.read_more(s, first, count, 0);
                    assert(!r.ok && !r.done && !r.timeout && r.value == first && r.error != "", "size");
                }
                for ms in [-1, 2147483648] {
                    let r = std.tcp.read_more(s, first, 1, ms);
                    assert(!r.ok && !r.done && !r.timeout && r.value == first && r.error != "", "time");
                }
                assert(std.tcp.write(c.value, bytes_from([0]), 5000).ok, "send");
                let a = std.tcp.read_more(s, first, 16777216, 5000);
                assert(a.ok && !a.done && !a.timeout && a.value == first + bytes_from([0]), a.error);
                for ms in [0, 6] {
                    let r = std.tcp.read_more(s, a.value, 4096, ms);
                    assert(!r.ok && !r.done && r.timeout && r.value == a.value && r.error != "", "timeout");
                }
                assert(std.tcp.write(c.value, bytes_from([251, 252, 253, 254, 255]), 5000).ok, "send more");
                let suffix = slice(a.value, 12, len(a.value));
                let b = std.tcp.read_more(s, suffix, 1, 5000);
                let branch = std.tcp.read_more(s, a.value, 1, 5000);
                let later = std.tcp.read_more(s, b.value, 1, 5000);
                let before = slice(later.value, 0, 3000);
                let interior = std.tcp.read_more(s, before, 1, 5000);
                let small = std.tcp.read_more(s, bytes_from([0]), 1, 5000);
                assert(small.ok && small.value == bytes_from([0, 255]), small.error);
                assert(a.value == first + bytes_from([0]) && len(suffix) == 8181, "old prefix");
                assert(b.ok && b.value == suffix + bytes_from([251]), b.error);
                assert(branch.ok && branch.value == a.value + bytes_from([252]), branch.error);
                assert(later.ok && later.value == suffix + bytes_from([251, 253]), later.error);
                assert(interior.ok && interior.value == before + bytes_from([254]), interior.error);
                assert(std.tcp.shutdown_write(c.value).ok, "shutdown");
                let end = std.tcp.read_more(s, later.value, 1, 5000);
                assert(end.ok && end.done && !end.timeout && end.value == later.value && end.error == "", "EOF");
                assert(std.tcp.close(s).ok, "close");
                let bad = std.tcp.read_more(s, b.value, 2000, 0);
                assert(!bad.ok && !bad.timeout && !bad.done && bad.value == b.value && bad.error != "", "stale");
            }
        ''')
        with process(exe):
            pass

    def test_read_more_tail_reuse_and_failed_allocation_leave_input_intact(self):
        # The second window allocation is deliberately rejected. With an
        # exclusive tail, all 1024 appends must fit the first allocation.
        header = ('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' +
                  Path(__file__).with_name('heap_meter.h').read_text('ascii') + r'''
#undef malloc
static void *allow_window(size_t n, const char *caller) {
    static int windows;
    if (!strcmp(caller, "sk_tcp_window") && ++windows == 2) return NULL;
    return meter_resize(NULL, n);
}
#define malloc(n) allow_window(n, __func__)
''')
        exe = self.build('''
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let c = std.tcp.connect("127.0.0.1", l.port, 5000);
                let p = std.tcp.accept(l.value, 5000);
                assert(c.ok && p.ok, "open");
                let first = encode_utf8(join(array_filled(8192, "-"), ""));
                var data: Array<U8> = array_filled(1026, 0);
                for i in 0..len(data) { data[i] = to_u8(i % 251); }
                assert(std.tcp.write_from(c.value, data, 0, len(data), 5000).ok, "send");
                let a = std.tcp.read_more(p.value, first, 1, 5000);
                assert(a.ok && a.value == first + bytes_from([0]), a.error);
                var latest = a.value;
                for i in 1..1025 {
                    let next = std.tcp.read_more(p.value, latest, 1, 5000);
                    assert(next.ok && len(next.value) == len(latest) + 1, next.error);
                    latest = next.value;
                }
                let branch = std.tcp.read_more(p.value, a.value, 1, 5000);
                assert(!branch.ok && !branch.done && !branch.timeout && branch.value == a.value, "unavailable");
                let retry = std.tcp.read_more(p.value, a.value, 1, 5000);
                assert(retry.ok && retry.value == a.value + bytes_from([1025 % 251]), retry.error);
                assert(latest == first + slice(bytes_from(data), 0, 1025), "retained tail");
                assert(a.value == first + bytes_from([0]), "overwritten snapshot");
            }
        ''', header=header)
        run = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (0, b''), run.stderr)
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_read_more_borrowed_prefix_is_private_and_joined_output_can_grow(self):
        exe = self.build('''
            import std.task;
            import std.result;
            struct Input { prefix: Bytes; mark: Int; }
            func append(input: Input) -> Bytes {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let c = std.tcp.connect("127.0.0.1", l.port, 5000);
                let p = std.tcp.accept(l.value, 5000);
                assert(c.ok && p.ok, "open");
                assert(std.tcp.write(c.value, bytes_from([input.mark]), 5000).ok, "send");
                let answer = std.tcp.read_more(p.value, input.prefix, 65536, 5000);
                assert(answer.ok, answer.error);
                return answer.value;
            }
            func run() -> Result<Int, String> {
                let first = encode_utf8(join(array_filled(16384, "x"), ""));
                let base = append(Input { prefix: first, mark: 255 });
                var inputs: Array<Input> = [];
                for i in 0..24 { push(inputs, Input { prefix: base, mark: i }); }
                let job = task_start(Input { prefix: base, mark: 24 }, append)?;
                let items = parallel_map(inputs, 4, append);
                let other = append(Input { prefix: base, mark: 25 });
                let joined = std.task.join(job)?;
                let more = append(Input { prefix: joined, mark: 26 });
                for i, item in items { assert(item == base + bytes_from([i]), "worker"); }
                assert(base == first + bytes_from([255]), "main input");
                assert(other == base + bytes_from([25]), "main branch");
                assert(joined == base + bytes_from([24]), "joined");
                assert(more == base + bytes_from([24, 26]), "adopted");
                return ::Ok(len(items));
            }
            func main() {
                match run() { Ok(n) { assert(n == 24, "count"); } Err(error) { assert(false, error); } }
            }
        ''')
        with process(exe):
            pass

    def test_default_pages_and_direct_io_bound_heap_traffic(self):
        source = '''
            func main() {
                let listener = std.tcp.listen("127.0.0.1", 0);
                assert(listener.ok, listener.error);
                let c = std.tcp.connect("127.0.0.1", listener.port, 5000);
                let p = std.tcp.accept(listener.value, 5000);
                assert(c.ok && p.ok && std.tcp.no_delay(c.value, true).ok, "open");
                let watches = [std.tcp.watch(p.value, true, false)];
                var events: Array<Event> = [];
                var data: Array<U8> = array_filled(16, 17);
                var dest: Array<U8> = array_filled(16, 0);
                var saved: Array<Bytes> = [];
                for i in 0..4096 {
                    if arg_at(0) == "direct" {
                        assert(std.tcp.wait_into(watches, events, 0).ok && len(events) == 0, "old event");
                        data[0] = to_u8(i % 251);
                        assert(std.tcp.write_from(c.value, data, 0, 16, 5000).written == 16, "send");
                        assert(std.tcp.wait_into(watches, events, 5000).ok && len(events) == 1, "wait");
                        let got = std.tcp.read_exact_into(p.value, dest, 0, 16, 5000);
                        assert(got.ok && got.count == 16 && dest[0] == data[0] && dest[15] == 17, got.error);
                    } else {
                        assert(std.tcp.read(p.value, 65536, 0).timeout, "empty");
                        assert(std.tcp.write_from(c.value, data, 0, 1, 5000).written == 1, "send");
                        let value = std.tcp.read(p.value, 65536, 5000);
                        assert(value.ok && len(value.value) == 1, value.error);
                        if i % 256 == 0 { push(saved, value.value); }
                        data[0] = to_u8(i % 251);
                    }
                }
                for i, fragment in saved {
                    if i == 0 { assert(byte_at(fragment, 0) == 17, "first byte"); }
                    else { assert(byte_at(fragment, 0) == (i * 256 - 1) % 251, "overwritten bytes"); }
                }
                // Leave every descriptor open to exercise automatic teardown.
            }
        '''
        here = Path(__file__).resolve().parent
        header = ('#define _POSIX_C_SOURCE 200809L\n' + (here / 'heap_meter.h').read_text('ascii')
                  + '\n' + (here.parent / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
        exe = self.build(source, header=header)
        for mode, limit in [('direct', 24), ('pages', 32)]:
            with self.subTest(mode=mode):
                run = subprocess.run([exe, mode], capture_output=True, timeout=30)
                self.assertEqual((run.returncode, run.stdout), (0, b''), run.stderr)
                usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', run.stderr)
                self.assertIsNotNone(usage, run.stderr)
                self.assertLess(int(usage[1]), limit, run.stderr)
                self.assertLess(int(usage[2]), 96 * 1024, run.stderr)

    def test_poll_table_and_socket_storage_recover_after_rejected_allocations(self):
        # Exercise both realloc(NULL, ...) and the growth of a live table.
        # The first registry allocation and the first large receive fail too.
        header = ('#define _POSIX_C_SOURCE 200809L\n' +
                  Path(__file__).with_name('heap_meter.h').read_text('ascii') + r'''
#undef realloc
#undef malloc
static void *controlled_resize(void *p, size_t n, const char *caller) {
    static unsigned registry, polls, windows;
    if (!strcmp(caller, "sk_tcp_keep") && !registry++) return NULL;
    if (!strcmp(caller, "sk_tcp_wait_for")) {
        ++polls;
        if (polls == 1 || polls == 3 || polls > 4) return NULL;
    }
    if (!strcmp(caller, "sk_resize_buffer") && n >= 65536 && !windows++) return NULL;
    return meter_resize(p, n);
}
#define realloc(p, n) controlled_resize(p, n, __func__)
#define malloc(n) controlled_resize(NULL, n, __func__)
''')
        exe = self.build('''
            func main() {
                let bind = "127.0.0.1";
                assert(!std.tcp.listen(bind, 0).ok, "registry failure");
                let l = std.tcp.listen(bind, 0);
                assert(l.ok, l.error);
                var clients: Array<Stream> = [];
                var peers: Array<Stream> = [];
                var watches: Array<Watch> = [];
                var events: Array<Event> = [];
                var first: Array<Watch> = [];
                for i in 0..65 {
                    let c = std.tcp.connect(bind, l.port, 5000);
                    let s = std.tcp.accept(l.value, 5000);
                    assert(c.ok && s.ok, "loopback");
                    push(clients, c.value);
                    push(peers, s.value);
                    let watch = std.tcp.watch(s.value, true, true);
                    push(watches, watch);
                    if i < 48 { push(first, watch); }
                }
                let a = std.tcp.wait_into(first, events, 0);
                assert(!a.ok && a.error == "cannot allocate poll table" && len(events) == 0, "first failure");
                assert(std.tcp.wait_into(first, events, 5000).ok && len(events) == 48, "retry");
                let b = std.tcp.wait_into(watches, events, 0);
                assert(!b.ok && b.error == a.error && len(events) == 0, "growth failure");
                assert(std.tcp.wait_into(first, events, 5000).ok && len(events) == 48, "kept table");
                for run in 0..64 {
                    assert(std.tcp.wait_into(watches, events, 5000).ok && len(events) == 65, "reallocated");
                    for i, e in events { assert(e.index == i && e.writable && !e.failed, "order"); }
                }
                let saved = watches[64];
                watches[64] = watches[4];
                assert(!std.tcp.wait_into(watches, events, 0).ok && len(events) == 0, "stale events");
                watches[64] = saved;
                assert(std.tcp.wait_into(watches, events, 5000).ok && len(events) == 65, "valid again");
                assert(std.tcp.write(clients[63], encode_utf8("x"), 5000).ok, "send");
                let rejected = std.tcp.read(peers[63], 65536, 5000);
                assert(!rejected.ok && !rejected.timeout && !rejected.done && len(rejected.value) == 0, "unavailable");
                let retry = std.tcp.read(peers[63], 65536, 5000);
                assert(retry.ok && retry.value == encode_utf8("x"), "failed read consumed data");
                for s in peers { assert(std.tcp.close(s).ok, "close"); }
                assert(!std.tcp.wait_into(watches, events, 0).ok && len(events) == 0, "closed");
                for c in clients { assert(std.tcp.close(c).ok, "close"); }
                assert(std.tcp.stop(l.value).ok, "stop");
            }
        ''', header=header)
        proc = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual((proc.returncode, proc.stdout), (0, b''), proc.stderr)
        self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_shared_pages_survive_tcp_frames_json_rollbacks_and_stream_refills(self):
        rows = [{'name': f'№{i}\t', 'body': ['x\n', {'text': f'привет {i} 🍵'}], 'ok': True}
                for i in range(240)]
        stream = self.root / 'rows.json'
        stream.write_text(json.dumps([{**row, 'pad': '.' * (470 + i % 227)}
                                      for i, row in enumerate(rows)]), encoding='utf-8')
        source = r'''
            import std.json_record;
            import std.result;
            import std.frame;
            import std.json_stream;
            import std.fs;
            struct Part { text: String; }
            struct Message { name: String; body: Joined<Part>; ok: Bool; }

            func collect(stream: std.json_stream.Reader, client: Stream, peer: Stream) -> Result<Int, String> {
                let start = std.json_stream.next(stream)?;
                let decoder = std.frame.start(1024);
                let padding = join(array_filled(18000, " "), "");
                var fragments: Array<Bytes> = [];
                var saved: Array<Message> = [];
                var decoded: Array<Message> = [];
                for i in 0..240 {
                    let payload = bytes_from([i, 0, 255]) + encode_utf8(f"🍵{i}");
                    let packet = std.frame.encode(payload);
                    let sent = std.tcp.write(client, packet, 5000);
                    assert(sent.ok && sent.written == len(packet), "send");
                    let bytes = std.tcp.read_exact(peer, len(packet), 5000);
                    assert(bytes.ok && std.frame.feed(decoder, bytes.value, fragments).ok, "frame");
                    let input = std.json_stream.read_record<Message>(stream)?;
                    match input.part {
                        Value(row) { push(saved, row); }
                        Other(alt) { return ::Err(alt.reason); }
                        Done { return ::Err("early EOF"); }
                        EndArray { return ::Err("early end"); }
                        EndObject { return ::Err("unexpected object"); }
                    }
                    let prefix = "{\"name\":\"id\\t" + f"{i}" + "\",\"body\":[\"x\\n\",{\"text\":\"y\\u003f\"}],\"ok\":";
                    let good = std.json_record.decode<Message>(prefix + "true}" + padding)?;
                    push(decoded, good);
                    match std.json_record.decode<Message>(prefix + "null}" + padding) {
                        Ok(unexpected) { return ::Err("expected rollback"); }
                        Err(detail) { assert(detail != "", "diagnostic"); }
                    }
                }
                let last = std.json_stream.next(stream)?;
                let end = std.json_stream.next(stream)?;
                for i in 0..240 {
                    assert(saved[i].name == f"№{i}\t" && saved[i].body.value == f"x\nпривет {i} 🍵", "stream page");
                    assert(decoded[i].name == f"id\t{i}" && decoded[i].body.value == "x\ny?", "typed page");
                    assert(fragments[i] == bytes_from([i, 0, 255]) + encode_utf8(f"🍵{i}"), "TCP page");
                }
                return ::Ok(len(fragments));
            }
            func main() {
                let input = std.fs.open(arg_at(0));
                assert(input.ok, input.error);
                defer std.fs.close(input.value);
                let listener = std.tcp.listen("127.0.0.1", 0);
                assert(listener.ok, listener.error);
                let c = std.tcp.connect("127.0.0.1", listener.port, 5000);
                let peer = std.tcp.accept(listener.value, 5000);
                assert(c.ok && peer.ok && std.tcp.no_delay(c.value, true).ok, "open");
                match collect(std.json_stream.from_file(input.value, 4096), c.value, peer.value) {
                    Ok(n) { assert(n == 240, "count"); }
                    Err(error) { assert(false, error); }
                }
            }
        '''
        meter = Path(__file__).with_name('heap_meter.h').read_text('ascii')
        header = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + meter + '\n'
        exe = self.build(source, header=header)
        proc = subprocess.run([exe, stream], capture_output=True, timeout=45)
        self.assertEqual((proc.returncode, proc.stdout), (0, b''), proc.stderr)
        self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_parallel_accept_isolates_clients_and_leaves_the_listener_usable(self):
        exe = self.build('''
            struct Config { prefix: Bytes; weight: Int; }
            func handle(c: Connection, cfg: Config) -> Int {
                assert(c.ok && !c.timeout && c.port > 0 && c.address == "127.0.0.1", "peer");
                let first = std.tcp.read_exact(c.value, 2, 10000);
                if !first.ok { return -1; }
                let payload = cfg.prefix + first.value;
                assert(std.tcp.write(c.value, payload, 5000).ok, "send");
                if byte_at(first.value, 0) == 0 {
                    assert(std.tcp.close(c.value).ok, "explicit close");
                    return -5;
                }
                // Leave this client and a second descriptor to worker cleanup.
                let listener = std.tcp.listen("127.0.0.1", 0);
                assert(listener.ok, listener.error);
                return cfg.weight + byte_at(first.value, 0);
            }
            func finish(c: Connection) -> Int {
                assert(std.tcp.write(c.value, encode_utf8("last"), 5000).ok, "last");
                return 10;
            }
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let prefix = encode_utf8(join(array_filled(256, "xy"), ""));
                let cfg = Config { prefix: prefix, weight: 20 };
                print(l.port);
                flush_stdout();
                let first = parallel_accept(l.value, 2, 10000, 6, cfg, handle);
                assert(first.ok && !first.timeout && first.accepted == 6 && first.failed == 1, first.error);
                assert(first.total == 115 && first.error == "", "sum");
                let second = parallel_accept(l.value, 64, 5000, 1, finish);
                assert(second.ok && second.accepted == 1 && second.total == 10 && second.failed == 0, second.error);
                assert(std.tcp.stop(l.value).ok, "listener");
            }
        ''')
        with process(exe) as child:
            port = int(line(child))
            with socket.create_connection(('127.0.0.1', port), timeout=10) as slow:
                slow.sendall(b'\x05')
                for i in range(5):
                    with socket.create_connection(('127.0.0.1', port), timeout=6) as peer:
                        data = bytes([i, 255])
                        peer.sendall(data)
                        self.assertEqual(recv_exact(peer, 514), b'xy' * 256 + data)
                        self.assertEqual(peer.recv(1), b'')
                with socket.create_connection(('127.0.0.1', port), timeout=6) as queued:
                    slow.sendall(b'\x80')
                    self.assertEqual(recv_exact(slow, 514), b'xy' * 256 + b'\x05\x80')
                    self.assertEqual(slow.recv(1), b'')
                    self.assertEqual(recv_exact(queued, 4), b'last')
                    self.assertEqual(queued.recv(1), b'')

    def test_parallel_accept_timeouts_limits_overflow_and_partial_start(self):
        app = self.compile('''
            func huge(c: Connection) -> Int { return 9223372036854775807; }
            func handle(c: Connection) -> Int { return 2; }
            func main() {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                for workers in [0, 65, 9223372036854775807] {
                    assert(!parallel_accept(l.value, workers, 0, 1, handle).ok, "worker count");
                }
                for ms in [-1, 2147483648] {
                    assert(!parallel_accept(l.value, 1, ms, 0, handle).ok, "deadline");
                }
                assert(!parallel_accept(l.value, 1, 0, -1, handle).ok, "negative limit");
                let a = std.tcp.connect("127.0.0.1", l.port, 5000);
                let b = std.tcp.connect("127.0.0.1", l.port, 5000);
                assert(a.ok && b.ok, "clients");
                let failed = parallel_accept(l.value, 3, 3000, 0, handle);
                assert(!failed.ok && !failed.timeout && failed.accepted == 0 && failed.error != "", "partial pool");
                let full = parallel_accept(l.value, 2, 5000, 2, huge);
                assert(!full.ok && !full.timeout && full.total == 0 && full.error != "", "overflow");
                assert(full.accepted == 2 && full.failed == 0, "admitted");
                assert(std.tcp.read(a.value, 1, 5000).done && std.tcp.read(b.value, 1, 5000).done, "EOF");
                let c = std.tcp.connect("127.0.0.1", l.port, 5000);
                assert(c.ok, c.error);
                let timed = parallel_accept(l.value, 2, 60, 0, handle);
                assert(!timed.ok && timed.timeout && timed.accepted == 1 && timed.total == 2, "timeout with progress");
                let empty = parallel_accept(l.value, 1, 0, 1, handle);
                assert(!empty.ok && empty.timeout && empty.accepted == 0 && empty.total == 0, "zero timeout");
                assert(std.tcp.stop(l.value).ok, "stop");
                let closed = parallel_accept(l.value, 2, 5000, 2, handle);
                assert(!closed.ok && !closed.timeout && closed.accepted == 0 && closed.error != "", "closed listener");
            }
        ''')
        code = app.emit_c()
        launch = 'sk_thread_launch(&threads[started], run, slot)'
        self.assertEqual(code.count(launch), 1)
        unit = self.root / 'start.c'
        unit.write_text(code.replace(launch, '(count != 3 || started != 1) && ' + launch), 'ascii')
        exe = self.root / 'start.exe'
        app.link(unit, exe, 'native', ())
        with process(exe):
            pass

    def test_parallel_accept_drops_worker_resources_and_coexists_with_http(self):
        exe = self.build('''
            import std.server;
            import std.sqlite;
            import std.fs;
            func http(r: std.server.Request) -> std.server.Reply { return std.server.reply_text(200, "ok"); }
            func handle(c: Connection, path: String) -> Int {
                let db = std.sqlite.open_existing(path, 0).value;
                assert(std.sqlite.begin(db).ok, "previous handler still owns the writer lock");
                let stmt = std.sqlite.prepare_exec(db, "INSERT INTO t VALUES(?)");
                assert(stmt.ok && std.sqlite.execute(stmt.value, [std.sqlite.integer(1)]).ok, "insert");
                let f = std.fs.open(path);
                assert(f.ok && std.fs.read(f.value, 1).ok, "reader");
                return 1;
            }
            func main() {
                let path = arg_at(0);
                let db = std.sqlite.open(path).value;
                assert(std.sqlite.exec(db, "CREATE TABLE t(x)", []).ok, "schema");
                let web = std.server.listen(0);
                assert(web.ok && !parallel_serve(web, 0, 100, 200, 1, http).ok, "http");
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                for i in 0..3 { assert(std.tcp.connect("127.0.0.1", l.port, 5000).ok, "connect"); }
                let result = parallel_accept(l.value, 1, 5000, 3, path, handle);
                assert(result.ok && result.total == 3 && result.failed == 0, result.error);
                assert(std.sqlite.begin(db).ok, "caller connection lost or still locked");
                assert(std.sqlite.query(db, "SELECT count(*) FROM t", [], 1).rows[0][0].i == 0, "commit");
                assert(std.sqlite.close(db).ok && std.server.close(web).ok && std.tcp.stop(l.value).ok, "close");
            }
        ''')
        with process(exe, self.root / 'clients.db'):
            pass

    def test_parallel_accept_checks_callback_context_and_transitive_effects(self):
        for decl, args, error in [
            ('func f(c: Connection, v: Stream) -> Int { return 1; }',
             'std.tcp.connect("127.0.0.1", 1, 0).value, f', 'cannot share std.tcp.Stream'),
            ('struct A {x: Array<Int>;} func f(c: Connection, v: A) -> Int {return 1;}',
             'A { x: [1] }, f', 'cannot share Array'),
            ('func bad() {print(1);} func f(c: Connection) -> Int {bad();return 0;}', 'f', "cannot call 'print'"),
            ('func g(n:Int)->Int{return n;} func f(c: Connection) -> Int {parallel_map([1],1,g);return 1;}',
             'f', 'nested parallel_map'),
            ('func f(c: Connection) -> String { return "bad"; }', 'f', 'expected Int'),
            ('func f(c: Stream) -> Int { return 0; }', 'f', 'expected .*Stream'),
        ]:
            with self.subTest(decl=decl), self.assertRaisesRegex(CompileError, error):
                self.compile(decl + 'func main() {let l=std.tcp.listen("127.0.0.1",0);'
                             'parallel_accept(l.value, 2, 1000, 1, ' + args + ');}')

    def test_unsupported_native_hosts(self):
        app = self.compile('func main() { std.tcp.listen("127.0.0.1", 0); }')
        with self.assertRaisesRegex(NativeCompilerError, 'std.tcp'):
            build_executable(app, self.root / 'app.wasm', 'wasm32-wasi')
        self.source.write_text('import std.tcp; pub func f() {}', 'ascii')
        with self.assertRaisesRegex(NativeCompilerError, 'std.tcp'):
            build_library(self.source, ('f',))
