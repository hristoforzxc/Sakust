"""Dedicated framed streams on real loopback sockets, with and without GC stress."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import random
import socket
import struct
import tempfile
import threading
import time
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from test_framed import connect, frame
from test_tcp import line, process, recv_exact


SERVER = '''
import std.framed;
import std.tcp;

struct Config { mode: String; ms: Int; limit: Int; }

func handle(c: std.tcp.Connection, cfg: Config) -> Int {
    assert(std.tcp.no_delay(c.value, true).ok, "nodelay");
    let io = std.framed.channel(c.value, cfg.limit, cfg.limit, cfg.ms);
    let alias = io;
    defer std.framed.close_channel(io);
    let peer = std.framed.writer(alias);
    var saved: Array<Bytes> = [];
    var count = 0;
    while true {
        let item = std.framed.read(io);
        if !item.ready {
            let second = std.framed.read(alias);
            assert(!second.ready && second.error == item.error, "lost end status");
            assert(!std.framed.send(peer, encode_utf8("")), "send after end");
            assert(std.framed.pending(peer) == 0, "pending after end");
            let status = std.framed.drain(io);
            assert(status.error == item.error && status.ok == (item.error == ""), "drain status");
            if cfg.mode == "retain" {
                for i, tail in saved { assert(byte_at(tail, 0) == i % 251, "lost view"); }
            }
            if cfg.mode == "timeout" {
                assert(item.error == "read timeout" || item.error == "channel timeout", item.error);
                return count;
            }
            if cfg.mode == "header" { assert(item.error == "incomplete frame header", item.error); }
            else if cfg.mode == "body" { assert(item.error == "incomplete frame payload", item.error); }
            else if cfg.mode == "large" { assert(item.error == "frame exceeds the configured limit", item.error); }
            else { assert(item.error == "", item.error); }
            return count;
        }
        count += 1;
        let data = item.value;
        if cfg.mode == "blocked" {
            if data == encode_utf8("ping") {
                assert(std.framed.send(peer, data) && std.framed.drain(alias).ok, "fast reply");
                return count;
            }
            let chunk = encode_utf8(join(array_filled(65536, "0123456789abcdef"), ""));
            for i in 0..64 {
                assert(std.framed.send(peer, chunk), "queue");
                let result = std.framed.drain(alias);
                if !result.ok {
                    assert(result.error == "write timeout" || result.error == "channel timeout", result.error);
                    assert(!std.framed.send(peer, data) && std.framed.pending(peer) == 0, "stale queue");
                    assert(std.framed.read(io).error == result.error, "lost write error");
                    return count;
                }
            }
            assert(false, "reader never blocked");
        }
        if cfg.mode == "retain" { push(saved, slice(data, len(data) - 1, len(data))); }
        if cfg.mode == "slots" {
            for i in 0..256 { assert(std.framed.send(peer, data), "slot"); }
            assert(!std.framed.send(peer, data), "full");
            assert(std.framed.pending(peer) == (len(data) + 4) * 256, "slot count");
        } else {
            assert(std.framed.send(peer, data), "send");
        }
        if cfg.mode == "abort" {
            std.framed.close_channel(alias);
            std.framed.close_channel(io);
            assert(!std.framed.send(peer, data) && std.framed.pending(peer) == 0, "closed writer");
            assert(std.framed.read(io).error == "closed channel", "closed reader");
            assert(!std.framed.drain(alias).ok, "lost data reported as sent");
            return count;
        }
        if cfg.mode == "finish" {
            std.framed.finish(peer);
            std.framed.finish(peer);
            assert(!std.framed.send(peer, data), "finished writer");
            assert(std.framed.drain(alias).ok && std.framed.drain(io).ok, "drain");
            assert(std.framed.pending(peer) == 0, "pending");
        }
    }
    return -1;
}

func main() {
    let listener = std.tcp.listen("127.0.0.1", 0);
    assert(listener.ok, listener.error);
    defer std.tcp.stop(listener.value);
    print(listener.port);
    flush_stdout();
    let ms = parse_int(arg_at(1));
    let cfg = Config { mode: arg_at(0), ms: if ms < 0 { std.tcp.forever() } else { ms }, limit: parse_int(arg_at(2)) };
    let n = parse_int(arg_at(3));
    let workers = parse_int(arg_at(4));
    if workers > 0 {
        let report = parallel_accept(listener.value, workers, 10000, n, cfg, handle);
        assert(report.ok && report.failed == 0 && report.accepted == n, report.error);
        print(report.total);
    } else {
        var count = 0;
        for i in 0..n {
            let peer = std.tcp.accept(listener.value, 10000);
            assert(peer.ok, peer.error);
            count += handle(peer, cfg);
            assert(!std.tcp.close(peer.value).ok, "channel did not close its stream");
        }
        print(count);
    }
    flush_stdout();
}
'''


class ChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust channel ')
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = root / 'main.sak'
        source.write_text(SERVER, 'utf-8')
        app = compile_source_file(source)
        code = app.emit_c()
        cls.normal = root / 'server.exe'
        cls.stress = root / 'stress.exe'
        for exe, header in [(cls.normal, ''), (cls.stress, '#define SK_GC_STRESS 1\n')]:
            src = exe.with_suffix('.c')
            src.write_text(header + code, 'ascii')
            app.link(src, exe, 'native', ())

    @contextmanager
    def server(self, mode, count, *, ms=10000, limit=1048576, n=1, workers=0, stress=False):
        with process(self.stress if stress else self.normal, mode, str(ms), str(limit), str(n), str(workers)) as child:
            yield int(line(child))
            self.assertEqual(int(line(child)), count)

    def test_receipts_example(self):
        source = Path(__file__).resolve().parents[1] / 'examples/receipts.sak'
        exe = build_executable(compile_source_file(source), self.normal.with_name('receipts.exe'), 'native')
        with process(exe) as child:
            self.assertEqual([line(child), line(child)], [b'1 5', b'2 8'])

    def test_header_payload_empty_and_mixed_batch(self):
        rng = random.Random(91)
        sizes = [0, 1, 4096, 4097, 512, 262144, 1048576, 0, 90]
        for ms in (10000, -1):
            with self.subTest(ms=ms), self.server('echo', len(sizes) * 2, ms=ms, n=2) as port:
                for _ in range(2):
                    with connect(port) as peer:
                        for batch in (sizes[:5], sizes[5:6], sizes[6:]):
                            wire = b''.join(frame(rng.randbytes(n)) for n in batch)
                            for i in range(10):
                                peer.sendall(wire[i:i + 1])
                            peer.sendall(wire[10:])
                            self.assertEqual(recv_exact(peer, len(wire)), wire)
                        peer.shutdown(socket.SHUT_WR)
                        self.assertEqual(peer.recv(1), b'')

    def test_partial_eof_and_limit_keep_prior_replies(self):
        for kind, tail in (('header', b'\0\0'), ('body', frame(b'a')[:-1]), ('large', struct.pack('>I', 129))):
            with (self.subTest(kind=kind), self.server(kind, 1, limit=128) as port, connect(port) as peer):
                first = frame(b'previous')
                peer.sendall(first + tail)
                peer.shutdown(socket.SHUT_WR)
                self.assertEqual(recv_exact(peer, len(first)), first)
                self.assertEqual(peer.recv(1), b'')

    def test_finish_drain_abort_and_slot_pressure(self):
        for mode, copies, count in [('finish', 1, 1), ('abort', 0, 1), ('slots', 512, 2)]:
            with (self.subTest(mode=mode), self.server(mode, count, limit=0, stress=True) as port,
                  connect(port) as peer):
                wire = frame(b'')
                peer.sendall(wire * (2 if mode == 'slots' else 1))
                self.assertEqual(recv_exact(peer, copies * len(wire)), wire * copies)
                if mode == 'slots':
                    peer.shutdown(socket.SHUT_WR)
                self.assertEqual(peer.recv(1), b'')

    def test_parallel_reuse_and_stable_views_under_collection(self):
        def run(client):
            with connect(port) as peer:
                for i in range(24):
                    value = bytes([client]) * (65540 + i) + bytes([i])
                    wire = frame(value)
                    peer.sendall(wire)
                    self.assertEqual(recv_exact(peer, len(wire)), wire)
                peer.shutdown(socket.SHUT_WR)
                self.assertEqual(peer.recv(1), b'')

        with self.server('retain', 24 * 12, n=12, workers=4, stress=True) as port, ThreadPoolExecutor(6) as pool:
            list(pool.map(run, range(12)))

    def test_deadline_covers_all_fragments(self):
        with self.server('timeout', 0, ms=600) as port, connect(port) as peer:
            # A deadline restarted on each byte would wait several seconds.
            stopped = threading.Event()

            def drip():
                for part in frame(b'x' * 32)[:-1]:
                    try:
                        peer.sendall(bytes([part]))
                    except OSError:
                        break
                    if stopped.wait(0.12):
                        break

            start = time.monotonic()
            with ThreadPoolExecutor(1) as pool:
                task = pool.submit(drip)
                try:
                    self.assertEqual(peer.recv(1), b'')
                except ConnectionResetError:
                    pass
                finally:
                    stopped.set()
                task.result(timeout=2)
            self.assertTrue(0.38 < time.monotonic() - start < 2.8)

    def test_blocked_write_is_terminal_and_does_not_block_another_worker(self):
        with process(self.normal, 'blocked', '700', '1048576', '2', '2') as child:
            port = int(line(child))
            with connect(port, small=True) as slow:
                slow.sendall(frame(b'a'))
                self.assertEqual(recv_exact(slow, 5), struct.pack('>I', 1048576) + b'0')
                with connect(port) as fast:
                    ping = frame(b'ping')
                    fast.sendall(ping)
                    self.assertEqual(recv_exact(fast, len(ping)), ping)
                    self.assertEqual(fast.recv(1), b'')
                # Wait for the server to observe a write timeout while the
                # slow socket is still connected, without relying on a sleep.
                self.assertEqual(line(child), b'2')

    def test_private_progress_cannot_be_forged(self):
        with tempfile.TemporaryDirectory(prefix='sakust private channel ') as tmp:
            source = Path(tmp) / 'app.sak'
            for body in ('let t = io.transfer;', 'var copy = io; copy.transfer.timeout_ms = -1;',
                         'let c = std.framed.Channel { transfer: 0 };'):
                with self.subTest(body=body), self.assertRaisesRegex(CompileError, 'private'):
                    source.write_text('import std.framed; func probe(io: std.framed.Channel) { ' + body +
                                      ' } func main() {}', 'utf-8')
                    compile_source_file(source)
