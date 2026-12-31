"""Loopback tests for the framed server, including blocked writers and EOF."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
import random
import re
import socket
import struct
import subprocess
import tempfile
import threading
import unittest

from sakust.compiler import compile_source_file
from sakust.errors import CompileError
from test_tcp import line, process, recv_exact


SERVER = '''
import std.tcp;
import std.framed;

func main() {
    let expected = parse_int(arg_at(0));
    let mode = arg_at(1);
    let idle = parse_int(arg_at(2));
    let clients = parse_int(arg_at(3));
    let listener = std.tcp.listen("127.0.0.1", 0);
    assert(listener.ok, listener.error);
    var parts = 32;
    var budget = 2097160;
    if mode == "single" { parts = 2; budget = 1048580; }
    let config = std.framed.Limits {
        clients: clients, request_bytes: 1048576, reply_bytes: 1048576,
        queued_bytes: budget, queued_parts: parts, idle_ms: idle
    };
    let server = std.framed.start(listener.value, config);
    var ready: Array<std.framed.Peer> = [];
    assert(!std.framed.poll_into(server, ready, -1).ok, "negative timeout");
    assert(!std.framed.poll_into(server, ready, 2147483648).ok, "timeout overflow");
    print(listener.port);
    flush_stdout();
    var accepted = 0;
    var closed = 0;
    var failed = 0;
    var expired = 0;
    var messages = 0;
    var saved: Array<std.framed.Peer> = [];
    var saved_bytes: Array<Bytes> = [];
    while closed < expected {
        let poll = std.framed.poll_into(server, ready, 5000);
        assert(poll.ok, poll.error);
        assert(poll.accepted <= 16, "accept limit");
        accepted = accepted + poll.accepted;
        closed = closed + poll.closed;
        failed = failed + poll.failed;
        expired = expired + poll.expired;
        let count = std.framed.count(server);
        assert(count == accepted - closed && count <= clients, "peer count");
        for peer in ready {
            for i in 0..12 {
                let item = std.framed.next(peer);
                if !item.ready { break; }
                messages = messages + 1;
                let before = std.framed.pending(peer);
                let data = item.value;
                var size = len(data);
                if mode == "single" {
                    let marker = bytes_from([0, 255]);
                    assert(before == 0, "backpressure");
                    if len(data) == 1048576 {
                        assert(!std.framed.send_prefixed(peer, marker, data), "too large");
                        assert(std.framed.pending(peer) == 0, "partial offer");
                        assert(std.framed.send_prefixed(peer, encode_utf8(""), data), "empty prefix");
                    } else {
                        assert(std.framed.send_prefixed(peer, marker, data), "prefix");
                        size = size + 2;
                    }
                    assert(!std.framed.send(peer, marker), "overfilled queue");
                    assert(!std.framed.next(peer).ready, "read past queue limit");
                } else if mode == "finish" {
                    assert(std.framed.send(peer, data), "last reply");
                    std.framed.finish(peer);
                    std.framed.finish(peer);
                    assert(!std.framed.send(peer, data), "write after finish");
                    assert(!std.framed.next(peer).ready, "read after finish");
                    push(saved, peer);
                } else if mode == "notify" {
                    if data == encode_utf8("save") {
                        for old in saved {
                            assert(!std.framed.send(old, data), "stale peer targeted new occupant");
                            std.framed.finish(old);
                        }
                        push(saved, peer);
                    } else {
                        let target = saved[len(saved) - 1];
                        if data == encode_utf8("close") {
                            std.framed.finish(target);
                        } else {
                            assert(std.framed.send(target, data), "notify saved peer");
                            if data == encode_utf8("last") { std.framed.finish(target); }
                        }
                    }
                    assert(std.framed.send(peer, data), "acknowledge");
                } else if mode == "retain" {
                    push(saved, peer);
                    push(saved_bytes, slice(data, len(data) - 1, len(data)));
                    size = 1;
                    assert(std.framed.send(peer, saved_bytes[len(saved_bytes) - 1]), "view");
                } else {
                    assert(std.framed.send(peer, data), "echo");
                }
                assert(std.framed.pending(peer) == before + size + 4, "queued bytes");
                assert(std.framed.pending(peer) <= budget, "budget");
            }
        }
    }
    std.framed.close(server);
    std.framed.close(server);
    assert(std.framed.count(server) == 0, "close");
    for peer in saved {
        assert(!std.framed.send(peer, encode_utf8("x")), "stale connection");
        assert(std.framed.pending(peer) == 0 && !std.framed.next(peer).ready, "stale data");
    }
    for i, data in saved_bytes { assert(byte_at(data, 0) == i % 251, "lost retained view"); }
    assert(!std.framed.poll_into(server, ready, 0).ok && len(ready) == 0, "closed listener");
    print(f"{accepted} {closed} {failed} {expired} {messages}");
}
'''


def frame(data):
    return struct.pack('>I', len(data)) + data


def connect(port, *, small=False):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(20)
        if small:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32768)
        sock.connect(('127.0.0.1', port))
        return sock
    except BaseException:
        sock.close()
        raise


class FramedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust framed ')
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = root / 'main.sak'
        source.write_text(SERVER, 'utf-8')
        app = compile_source_file(source)
        code = app.emit_c()
        cls.exe = root / 'echo.exe'
        cls.meter = root / 'stress.exe'
        header = ('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
                  '#define HEAP_LIMIT (6 * 1024 * 1024)\n' +
                  Path(__file__).with_name('heap_meter.h').read_text('ascii') + '\n')
        for exe, preamble in [(cls.exe, ''), (cls.meter, header)]:
            src = exe.with_suffix('.c')
            src.write_text(preamble + code, 'ascii')
            app.link(src, exe, 'native', ())

    @contextmanager
    def server(self, total, messages, mode='echo', *, failed=0, expired=0, idle=15000, clients=64):
        with process(self.exe, str(total), mode, str(idle), str(clients)) as child:
            port = int(line(child))
            yield port
            stats = tuple(map(int, line(child).split()))
            self.assertEqual(stats, (total, total, failed, expired, messages))

    def test_peer_progress_cannot_be_read_or_replaced_by_applications(self):
        with tempfile.TemporaryDirectory(prefix='sakust peer ') as tmp:
            source = Path(tmp) / 'app.sak'
            for body in ('let state = p.progress;', 'let item = p.progress[0];',
                         'var a = p; a.progress[0].draining = false;',
                         'let q = std.framed.Peer { progress: [] };'):
                with self.subTest(body=body), self.assertRaisesRegex(CompileError, 'private'):
                    source.write_text('import std.framed; func probe(p: std.framed.Peer) { ' + body +
                                      ' } func main() {}', 'utf-8')
                    compile_source_file(source)

    def test_fragmented_coalesced_and_malformed_frames_from_many_clients(self):
        count = 36
        barrier = threading.Barrier(count, timeout=15)
        with self.server(count + 3, count * 117 + 3, failed=3) as port:
            def run(i):
                with connect(port) as peer:
                    rng = random.Random(i)
                    sizes = [0, 1, 65538, 777, 0, 1025, 2048] + [i + 1] * 110
                    wire = b''.join(frame(rng.randbytes(n)) for n in sizes)
                    barrier.wait()
                    for start in range(7):
                        peer.sendall(wire[start:start + 1])
                    peer.sendall(wire[7:])
                    peer.shutdown(socket.SHUT_WR)
                    self.assertEqual(recv_exact(peer, len(wire)), wire)
                    self.assertEqual(peer.recv(1), b'')

            with ThreadPoolExecutor(count) as pool:
                list(pool.map(run, range(count)))
            for tail in (b'\x00\x00\x00', frame(b'hello')[:-1], struct.pack('>I', 1048577)):
                with connect(port) as peer:
                    good = frame(b'reply before error')
                    peer.sendall(good + tail)
                    peer.shutdown(socket.SHUT_WR)
                    self.assertEqual(recv_exact(peer, len(good)), good)
                    self.assertEqual(peer.recv(1), b'')

    def test_mixed_packed_and_segmented_replies_keep_order_after_refill(self):
        # Repeatedly cross both the 4 KiB packing cutoff and the part budget.
        rng = random.Random(1955)
        batches = []
        for i in range(8):
            sizes = [0, 1, 4096, 4097, 0, 7, 8192, 10, 23, 4095, 3] * 5 + [262144, 0, 129 + i]
            batches.append(b''.join(frame(rng.randbytes(n)) for n in sizes))
        with self.server(1, len(batches) * len(sizes)) as port, connect(port, small=True) as peer:
            for batch in batches:
                peer.sendall(batch)
                self.assertEqual(recv_exact(peer, len(batch)), batch)
            peer.shutdown(socket.SHUT_WR)
            self.assertEqual(peer.recv(1), b'')

    def test_short_write_then_append_at_logical_byte_limit(self):
        # A nonblocking send can consume a prefix of the packed buffer.
        # The next frame fits the logical quota but would end at byte 48
        # in a 40-byte allocation. Force short writes on both platforms.
        with tempfile.TemporaryDirectory(prefix='sakust short writes ') as tmp:
            source = Path(tmp) / 'app.sak'
            source.write_text('''
                import std.tcp;
                import std.frame;
                import std.framed;
                func main() {
                    let ls = std.tcp.listen("127.0.0.1", 0);
                    assert(ls.ok, ls.error);
                    let limits = std.framed.Limits { clients: 1, request_bytes: 12, reply_bytes: 12,
                        queued_bytes: 40, queued_parts: 6, idle_ms: 15000 };
                    let server = std.framed.start(ls.value, limits);
                    defer std.framed.close(server);
                    let client = std.tcp.connect("127.0.0.1", ls.port, 5000);
                    assert(client.ok, client.error);
                    defer std.tcp.close(client.value);
                    let a = encode_utf8("first-------");
                    let b = encode_utf8("second------");
                    let c = encode_utf8("third-------");
                    assert(std.tcp.write(client.value, std.frame.encode(a), 5000).ok, "write");
                    var ready: Array<std.framed.Peer> = [];
                    while len(ready) == 0 {
                        assert(std.framed.poll_into(server, ready, 2000).ok, "poll");
                    }
                    let peer = ready[0];
                    assert(std.framed.next(peer).value == a, "request");
                    assert(std.framed.send(peer, a) && std.framed.send(peer, b), "first replies");
                    assert(!std.framed.send(peer, c), "premature offer");
                    while std.framed.pending(peer) > 24 {
                        assert(std.framed.poll_into(server, ready, 1000).ok, "advance");
                    }
                    let left = std.framed.pending(peer);
                    assert(left > 0 && left <= 24, "short write");
                    assert(std.framed.send(peer, c), "retry");
                    assert(std.framed.pending(peer) == left + 16, "remaining budget");
                    assert(!std.framed.send(peer, a), "parts");
                    std.framed.finish(peer);
                    while std.framed.count(server) != 0 {
                        assert(std.framed.poll_into(server, ready, 1000).ok, "drain");
                    }
                    let reply = std.tcp.read_exact(client.value, 48, 5000);
                    assert(reply.ok && reply.value == std.frame.encode(a) + std.frame.encode(b) + std.frame.encode(c), "order");
                }
            ''', 'utf-8')
            app = compile_source_file(source)
            code = app.emit_c()
            call = 'return sk_tcp_write(stream, view, ms);'
            self.assertEqual(code.count(call), 1)
            limited = '''
                if (view.length > 4) {
                    view.length = 4;
                    sk_tcp_WriteResult r = sk_tcp_write(stream, view, ms);
                    if (r.sk_f_ok) { r.sk_f_ok = false; r.sk_f_timeout = true; }
                    return r;
                }
            '''
            unit = source.with_suffix('.c')
            unit.write_text('#define SK_GC_STRESS 1\n' + code.replace(call, limited + call), 'ascii')
            exe = source.with_suffix('.exe')
            app.link(unit, exe, 'native', ())
            with process(exe):
                pass

    def test_one_slot_prefix_and_exact_byte_limit(self):
        values = [b'', b'abc', bytes(range(256)) * 4096, b'\x00\xff', b'end']
        with self.server(1, len(values), 'single') as port, connect(port) as peer:
            peer.sendall(b''.join(map(frame, values)))
            peer.shutdown(socket.SHUT_WR)
            for data in values:
                expected = frame(data if len(data) == 1048576 else b'\x00\xff' + data)
                self.assertEqual(recv_exact(peer, len(expected)), expected)
            self.assertEqual(peer.recv(1), b'')

    def test_finish_drains_only_the_queued_reply_and_rejects_late_sends(self):
        wire = frame(b'last reply')
        with self.server(2, 2, 'finish') as port:
            for _ in range(2):
                with connect(port) as peer:
                    peer.sendall(wire)
                    self.assertEqual(recv_exact(peer, len(wire)), wire)
                    self.assertEqual(peer.recv(1), b'')

    def test_idle_expiry_frees_the_only_slot_for_a_waiting_client(self):
        with self.server(2, 1, expired=1, idle=600, clients=1) as port:
            with connect(port) as idle, connect(port) as queued:
                idle.sendall(b'\x00\x00')
                data = frame(b'next')
                queued.sendall(data)
                queued.shutdown(socket.SHUT_WR)
                self.assertEqual(idle.recv(1), b'')
                self.assertEqual(recv_exact(queued, len(data)), data)
                self.assertEqual(queued.recv(1), b'')

    def test_slow_reader_does_not_block_others_and_resumes_without_loss(self):
        n = 20
        with self.server(2, n + 1, clients=2) as port, connect(port, small=True) as slow:
            block = frame(random.Random(82).randbytes(512 * 1024))
            started = threading.Event()

            def write():
                slow.sendall(block)
                started.set()
                for _ in range(n - 1):
                    slow.sendall(block)
                slow.shutdown(socket.SHUT_WR)

            with ThreadPoolExecutor(1) as pool:
                sender = pool.submit(write)
                self.assertTrue(started.wait(10))
                with connect(port) as fast:
                    ping = frame(b'fast')
                    fast.sendall(ping)
                    fast.shutdown(socket.SHUT_WR)
                    self.assertEqual(recv_exact(fast, len(ping)), ping)
                    self.assertEqual(fast.recv(1), b'')
                for _ in range(n):
                    self.assertEqual(recv_exact(slow, len(block)), block)
                self.assertEqual(slow.recv(1), b'')
                sender.result(timeout=20)

    def test_saved_peer_between_polls_finish_and_slot_reuse(self):
        # The subscriber never writes after its handshake. A different
        # client wakes it through a saved handle after a quiet poll.
        rounds = 12
        with self.server(rounds + 1, rounds * 4, 'notify', clients=2) as port, connect(port) as publisher:
            for i in range(rounds):
                with connect(port) as subscriber:
                    wire = frame(b'save')
                    subscriber.sendall(wire)
                    self.assertEqual(recv_exact(subscriber, len(wire)), wire)
                    for body in (b'one', b'\x00' + bytes([i]) * 5000, b'last' if i % 2 else b'close'):
                        wire = frame(body)
                        publisher.sendall(wire)
                        self.assertEqual(recv_exact(publisher, len(wire)), wire)
                        if body != b'close':
                            self.assertEqual(recv_exact(subscriber, len(wire)), wire)
                    self.assertEqual(subscriber.recv(1), b'')
            publisher.shutdown(socket.SHUT_WR)
            self.assertEqual(publisher.recv(1), b'')

    def test_simultaneous_waves_and_batched_reconnects(self):
        # More than one Windows wait group. Rotate the first client, cross
        # the promotion boundary and recycle slots in a different order.
        clients, width, waves = 128, 32, 96
        with self.server(2 * clients, 2 * (clients + width * waves), clients=clients) as port:
            for generation in range(2):
                with ExitStack() as stack:
                    peers = [stack.enter_context(connect(port)) for _ in range(clients)]
                    for wave in range(-1, waves):
                        chosen = range(clients) if wave < 0 else [(wave * 19 + j * 67) % clients for j in range(width)]
                        sent = []
                        for i in chosen:
                            wire = frame(struct.pack('>III', generation, i, wave + 1) + bytes([i]) * 52)
                            peers[i].sendall(wire)
                            sent.append((i, wire))
                        for i, wire in reversed(sent):
                            self.assertEqual(recv_exact(peers[i], len(wire)), wire)
                    for i in range(clients):
                        peers[(i * 73) % clients].shutdown(socket.SHUT_WR)
                    for peer in peers:
                        self.assertEqual(peer.recv(1), b'')

    def test_blocked_writer_among_idle_connections(self):
        n, clients = 18, 144
        with (self.server(clients, n + clients - 1, clients=clients) as port,
              ExitStack() as stack, ThreadPoolExecutor(1) as pool):
            peers = [stack.enter_context(connect(port)) for _ in range(clients - 1)]
            slow = stack.enter_context(connect(port, small=True))
            block = frame(random.Random(938).randbytes(512 * 1024))
            started = threading.Event()

            def write():
                slow.sendall(block)
                started.set()
                for _ in range(n - 1):
                    slow.sendall(block)
                slow.shutdown(socket.SHUT_WR)

            sender = pool.submit(write)
            self.assertTrue(started.wait(10))
            for i, peer in enumerate(peers):
                ping = frame(struct.pack('>I', i))
                peer.sendall(ping)
                self.assertEqual(recv_exact(peer, len(ping)), ping)
            for _ in range(n):
                self.assertEqual(recv_exact(slow, len(block)), block)
            self.assertEqual(slow.recv(1), b'')
            sender.result(timeout=20)
            for peer in peers:
                peer.shutdown(socket.SHUT_WR)
                self.assertEqual(peer.recv(1), b'')

    def test_idle_alarm_rescheduled_by_input_and_removed_on_close(self):
        # Keep a connection alive across two idle periods using exchanges
        # while clients with partial headers time out and release slots.
        import time
        n = 72
        with (self.server(n + 2, 10, expired=n, clients=n + 1, idle=1200) as port,
              connect(port) as hot, ExitStack() as stack):
            sleeping = [stack.enter_context(connect(port)) for _ in range(n)]
            for peer in sleeping:
                peer.sendall(b'\0')
            for i in range(9):
                wire = frame(bytes([i]))
                hot.sendall(wire)
                self.assertEqual(recv_exact(hot, len(wire)), wire)
                time.sleep(0.30)
            for peer in sleeping:
                self.assertEqual(peer.recv(1), b'')
            with connect(port) as replacement:
                wire = frame(b'new')
                replacement.sendall(wire)
                self.assertEqual(recv_exact(replacement, len(wire)), wire)
                replacement.shutdown(socket.SHUT_WR)
                self.assertEqual(replacement.recv(1), b'')
            hot.shutdown(socket.SHUT_WR)
            self.assertEqual(hot.recv(1), b'')

    def test_gc_stress_stale_aliases_and_tiny_views_do_not_pin_whole_frames(self):
        size = 96
        with subprocess.Popen([self.meter, str(size), 'retain', '15000', '2'],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                port = int(line(child))
                for i in range(size):
                    with connect(port) as peer:
                        tail = bytes([i])
                        peer.sendall(frame(b'x' * 131071 + tail))
                        self.assertEqual(recv_exact(peer, 5), frame(tail))
                        # The inactive alias must release any partial body too.
                        peer.sendall(struct.pack('>I', 1048576) + b'p' * 65536)
                        peer.shutdown(socket.SHUT_WR)
                        self.assertEqual(peer.recv(1), b'')
                out, err = child.communicate(timeout=15)
                self.assertEqual(child.returncode, 0, err)
                self.assertEqual(list(map(int, out.split())), [size, size, size, 0, size])
                self.assertRegex(err, rb'^heap peak=\d+ live=0\s*$')
                self.assertLess(int(re.search(rb'peak=(\d+)', err)[1]), 6 * 1024 * 1024)
            except (OSError, AssertionError) as exc:
                if child.poll() is None:
                    child.kill()
                _, err = child.communicate(timeout=5)
                raise AssertionError((exc, err[:512])) from exc
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
