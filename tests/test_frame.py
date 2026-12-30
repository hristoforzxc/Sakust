"""Independent wire fixtures, arbitrary packet boundaries and decoder lifetimes."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
METER = ('#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii')
         + '\n' + (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
STRESS = '#define SK_GC_STRESS 1\n'

# Wrap each simulated read in a separate, big-endian envelope, decoded here
# without std.frame. Retain the results after dropping the input chunks.
DRIVER = '''
    import std.frame;
    import std.binary;
    func consume(d: Decoder, packet: Bytes, saved: Array<Bytes>, step: Bool) {
        var items = saved;
        if !step {
            let r = std.frame.feed(d, packet, items);
            assert(r.ok, r.error);
            return;
        }
        var pos = 0;
        while pos < len(packet) {
            let item = std.frame.next(d, packet, pos);
            assert(item.ok && item.next > pos && item.next <= len(packet), item.error);
            if item.ready { push(items, item.value); }
            else { assert(item.next == len(packet), "stopped mid-read"); }
            pos = item.next;
        }
        let last = std.frame.next(d, packet, pos);
        assert(last.ok && !last.ready && last.next == pos, "end offset");
    }
    func decode(wire: Bytes, d: Decoder, step: Bool) -> Array<Bytes> {
        var result: Array<Bytes> = [];
        var i = 0;
        while i < len(wire) {
            let n = std.binary.u32be(wire, i);
            let part = copy_bytes(slice(wire, i + 4, i + 4 + n));
            consume(d, part, result, step);
            i = i + 4 + n;
        }
        let end = std.frame.finish(d);
        assert(end.ok && std.frame.buffered(d) == 0, end.error);
        std.frame.reset(d);
        return result;
    }
    func main() {
        let le = arg_at(0) == "little";
        var d = std.frame.start(200000);
        if le { d = std.frame.start_le(200000); }
        let items = decode(read_stdin_bytes(), d, arg_at(1) == "step");
        let pressure = copy_text("fresh allocation");
        for payload in items {
            if le { write_stdout_bytes(std.frame.encode_le(payload)); }
            else { write_stdout_bytes(std.frame.encode(payload)); }
        }
    }
'''


def frame(data, order='big'):
    return len(data).to_bytes(4, order) + data


def packets(chunks):
    return b''.join(frame(part) for part in chunks)


class FrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust frame ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.driver = cls.build('driver', DRIVER, STRESS + METER)

    @classmethod
    def compile(cls, name, source):
        path = cls.root / (name + '.sak')
        path.write_text(source, encoding='utf-8')
        try:
            return compile_source_file(path)
        except CompileError as exc:
            raise AssertionError(exc.format()) from exc

    @classmethod
    def build(cls, name, source, prefix=''):
        app = cls.compile(name, source)
        unit, exe = cls.root / (name + '.c'), cls.root / (name + '.exe')
        unit.write_text(prefix + app.emit_c(), encoding='ascii')
        app.link(unit, exe, 'native', ())
        return [exe]

    def invoke(self, command, data=b'', *, meter=True, code=0):
        proc = subprocess.run(command, cwd=self.root, input=data, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, code, (command, proc.stderr[:1024]))
        if code:
            self.assertIn(b'expected a frame limit', proc.stderr)
        elif meter:
            self.assertRegex(proc.stderr, rb'^calls=\d+ requested=\d+ heap peak=\d+ live=0\s*$')
        else:
            self.assertEqual(proc.stderr, b'')
        return proc.stdout, proc.stderr

    def test_peek_offsets_truncation_limits_and_adjacent_views(self):
        app = self.build('peek', '''
            import std.frame;
            func main() {
                let data = read_stdin_bytes();
                for offset in [-1, len(data) + 1, 9223372036854775807] {
                    let result = std.frame.peek(data, offset, 32);
                    assert(!result.ok && !result.ready && result.next == offset && len(result.value) == 0, "offset");
                }
                for limit in [-1, 2147483648] {
                    let result = std.frame.peek(data, 0, limit);
                    assert(!result.ok && !result.ready && result.next == 0 && result.error != "", "limit");
                }
                let empty = std.frame.peek(data, 1, 0);
                assert(empty.ok && empty.ready && len(empty.value) == 0 && empty.next == 5, "empty frame");
                let pos = empty.next;
                for n in pos..14 {
                    let item = std.frame.peek(slice(data, 0, n), pos, 5);
                    assert(item.ok && !item.ready && item.next == pos && len(item.value) == 0, "truncated");
                }
                let bad = std.frame.peek(slice(data, 0, pos + 4), pos, 4);
                assert(!bad.ok && !bad.ready && bad.next == pos && bad.error != "", "oversize");
                let value = std.frame.peek(data, pos, 5);
                assert(value.ok && value.ready && value.next == 14, value.error);
                let big = std.frame.peek(data, value.next, 2147483647);
                assert(!big.ok && !big.ready && big.error != "" && big.next == value.next, "unsigned length");
                let wait = std.frame.peek(data, 18, 2147483647);
                assert(wait.ok && !wait.ready && wait.next == 18 && len(wait.value) == 0, "largest header");
                let tail = std.frame.peek(data, len(data), 0);
                assert(tail.ok && !tail.ready && tail.next == len(data), "end position");
                let pressure = copy_text("allocate");
                write_stdout_bytes(value.value);
            }
        ''', STRESS + METER)
        payload = b'\0\xff\x80x\x1a'
        data = b'!' + frame(b'') + frame(payload) + b'\xff' * 4 + b'\x7f\xff\xff\xff'
        self.assertEqual(self.invoke(app, data)[0], payload)

    def check_wire(self, command, *, meter=True):
        for order in ('big', 'little'):
            rng = random.Random(871)
            messages = [b'', b'\0', 'чат 🍵'.encode(), b'\xff\0', bytes(range(24)), b'']
            sample = b''.join(frame(m, order) for m in messages)
            chunks = [part for i in range(len(sample) + 1) for part in (sample[:i], b'', sample[i:])]
            chunks.extend(bytes([v]) for v in sample)
            stream = b''.join(frame(rng.randbytes(n), order)
                              for n in [0, 65537, 65, 63, 256, 0, 4097, 512, 1] + [rng.randrange(32) for _ in range(90)])
            offset = 0
            while offset < len(stream):
                n = rng.randrange(1, 2065)
                chunks.append(stream[offset:offset + n])
                offset += n
            encoded = packets(chunks)
            for mode in ('step', 'batch'):
                with self.subTest(order=order, mode=mode):
                    actual, _ = self.invoke([*command, order, mode], encoded, meter=meter)
                    self.assertEqual(actual, sample * (len(sample) + 2) + stream)

    def test_every_split_random_fragments_and_retained_messages(self):
        self.check_wire(self.driver)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasm32_wasi(self):
        path = build_executable(self.compile('wasi', DRIVER), self.root / 'frame.wasm', 'wasm32-wasi')
        self.check_wire(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', path], meter=False)

    def test_partial_eof_error_positions_limits_and_reset(self):
        exe = self.build('status', '''
            import std.frame;
            func main() {
                if arg_count() > 0 {
                    print(std.frame.buffered(std.frame.start(parse_int(arg_at(0)))));
                    return;
                }
                let bytes = std.frame.encode(encode_utf8("body"));
                var items: Array<Bytes> = [encode_utf8("prior")];
                let d = std.frame.start(4);
                let alias = d;
                for end in 1..len(bytes) {
                    assert(std.frame.feed(d, slice(bytes, 0, end), items).ok, "partial");
                    let check = std.frame.finish(alias);
                    assert(!check.ok && std.frame.buffered(alias) == end, "partial size");
                    if end < 4 { assert(check.error == "incomplete frame header", check.error); }
                    else { assert(check.error == "incomplete frame payload", check.error); }
                    for pos in [-1, len(bytes) + 1, 9223372036854775807] {
                        let bad = std.frame.next(d, bytes, pos);
                        assert(!bad.ok && bad.next == pos && !bad.ready && bad.error == "invalid frame offset", "offset");
                    }
                    assert(std.frame.buffered(d) == end, "offset changed state");
                    let result = std.frame.next(alias, bytes, end);
                    assert(result.ready && result.ok && result.next == len(bytes), "resume");
                    assert(result.value == encode_utf8("body") && std.frame.finish(d).ok, "payload");
                    assert(std.frame.feed(d, slice(bytes, 0, end), items).ok, "break");
                    std.frame.reset(alias);
                    assert(std.frame.buffered(d) == 0 && std.frame.finish(d).ok, "reset");
                }
                let empty = encode_utf8("");
                let zero = std.frame.start_le(0);
                let payload = std.frame.encode_le(empty) + std.frame.encode_le(encode_utf8("x"));
                let bad = std.frame.feed(zero, payload, items);
                assert(!bad.ok && len(items) == 2 && items[0] == encode_utf8("prior") && items[1] == empty, "prefix");
                assert(!std.frame.feed(zero, empty, items).ok, "empty input forgot error");
                assert(std.frame.finish(zero).error == bad.error, "sticky error");
                let retry = std.frame.next(zero, payload, 1);
                assert(!retry.ok && retry.next == 1 && retry.error == bad.error, "retry");
                std.frame.reset(zero);
                assert(std.frame.next(zero, payload, 0).ready, "reset failed");
                for limit in [std.frame.start(2147483647), std.frame.start_le(2147483647)] {
                    for cut in 0..5 {
                        let large = bytes_from([255, 255, 255, 255, 0]);
                        let a = std.frame.next(limit, slice(large, 0, cut), 0);
                        if cut == 4 { assert(!a.ok && a.next == 4, "complete oversize"); }
                        else {
                            assert(a.ok && !a.ready, "partial header");
                            let b = std.frame.next(limit, large, cut);
                            assert(!b.ok && b.next == 4 && b.error == "frame exceeds the configured limit", "oversize");
                        }
                        std.frame.reset(limit);
                    }
                }
                let huge = std.frame.start(2147483647);
                let r = std.frame.next(huge, bytes_from([127, 255, 255, 255, 42]), 0);
                assert(r.ok && !r.ready && std.frame.buffered(huge) == 5, "eager allocation");
            }
        ''', STRESS + '#define HEAP_LIMIT 65536\n' + METER)
        self.assertEqual(self.invoke(exe)[0], b'')
        for limit in ('-1', '2147483648'):
            self.invoke([*exe, limit], code=70)

    def test_complete_packets_have_constant_allocation_count(self):
        exe = self.build('meter', '''
            import std.frame;
            func main() {
                let raw = read_stdin_bytes();
                let d = std.frame.start(32);
                let repeat = parse_int(arg_at(0));
                var sum = 0;
                for run in 0..repeat {
                    var i = 0;
                    while i < len(raw) {
                        let next = std.frame.next(d, raw, i);
                        assert(next.ok && next.ready && next.next > i, next.error);
                        i = next.next;
                        sum = sum + byte_at(next.value, 0) + len(next.value);
                    }
                }
                print(sum);
            }
        ''', METER)
        raw = b''.join(frame(bytes([n % 251]) * 16) for n in range(8192))
        expected = sum(n % 251 + 16 for n in range(8192))
        counts = []
        for repeat in (1, 32):
            out, err = self.invoke([*exe, str(repeat)], raw)
            self.assertEqual(out, f'{repeat * expected}\n'.encode())
            counts.append(int(re.search(rb'calls=(\d+)', err)[1]))
        self.assertLess(counts[0], 64)
        self.assertEqual(counts[0], counts[1])

    def test_bounded_outbox_matches_random_partial_writes_and_refills(self):
        source = '''
            import std.binary;
            import std.outbox;
            func main() {
                let raw = read_stdin_bytes();
                let q = std.outbox.start(13, 107);
                let alias = q;
                var pos = 0;
                var retained: Array<Bytes> = [];
                var batch = [encode_utf8("stale")];
                while pos < len(raw) {
                    let command = byte_at(raw, pos);
                    let n = byte_at(raw, pos + 1);
                    pos = pos + 2;
                    var ok = true;
                    if command == 0 {
                        ok = std.outbox.offer(alias, copy_bytes(slice(raw, pos, pos + n)));
                        pos = pos + n;
                    } else if command == 1 {
                        ok = std.outbox.consume(q, n - 1);
                    } else if command == 2 {
                        let item = std.outbox.front(alias, n);
                        write_stdout_bytes(std.binary.pack_u16le(len(item)));
                        write_stdout_bytes(item);
                        if n % 7 == 0 { push(retained, item); }
                    } else if command == 4 {
                        let count = byte_at(raw, pos);
                        pos = pos + 1;
                        let total = std.outbox.batch_into(alias, batch, count, n);
                        write_stdout_bytes(bytes_from([total, len(batch)]));
                        for piece in batch {
                            write_stdout_bytes(bytes_from([len(piece)]));
                            write_stdout_bytes(piece);
                            if n % 5 == 0 { push(retained, piece); }
                        }
                    } else {
                        std.outbox.clear_all(q);
                    }
                    var result = 0;
                    if ok { result = 1; }
                    write_stdout_bytes(bytes_from([result, std.outbox.pending(q), std.outbox.count(alias)]));
                }
                std.outbox.clear_all(alias);
                for saved in retained { write_stdout_bytes(saved); }
            }
        '''
        rng = random.Random(911)
        data, expected, saved = bytearray(), bytearray(), bytearray()
        queue = []
        commands = [(0, 1)] * 4 + [(1, 4)] + [(0, 1)] * 15 + [(0, 0), (0, 100), (2, 14), (1, 14)]
        commands += [(0, 107), (2, 35), (0, 1), (1, 0), (1, 109), (1, 71), (2, 49), (1, 38)]
        commands += [(0, 2)] * 12 + [(1, 17)] + [(0, 6)] * 8 + [(4, n) for n in range(110)]
        commands += [(rng.choices([0, 1, 2, 3, 4], [48, 24, 13, 1, 14])[0], rng.randrange(35)) for _ in range(3800)]
        for op, n in commands:
            data.extend([op, n])
            total = sum(map(len, queue))
            ok = True
            if not op:
                value = rng.randbytes(n)
                data.extend(value)
                ok = not n or (total + n <= 107 and len(queue) < 13)
                if ok and n:
                    queue.append(value)
            elif op == 1:
                left = n - 1
                ok = 0 <= left <= total
                while ok and left:
                    item = queue.pop(0)
                    if left < len(item):
                        queue.insert(0, item[left:])
                    left -= min(left, len(item))
            elif op == 2:
                front = queue[0][:n] if queue else b''
                expected.extend(len(front).to_bytes(2, 'little') + front)
                if n % 7 == 0:
                    saved.extend(front)
            elif op == 4:
                limit = rng.randrange(17)
                data.append(limit)
                parts, left = [], n
                for chunk in queue[:limit]:
                    if not left:
                        break
                    parts.append(chunk[:left])
                    left -= len(parts[-1])
                expected.extend([n - left, len(parts)])
                for part in parts:
                    expected.append(len(part))
                    expected.extend(part)
                    if n % 5 == 0:
                        saved.extend(part)
            else:
                queue.clear()
            expected.extend([int(ok), sum(map(len, queue)), len(queue)])
        exe = self.build('queue', source, STRESS + METER)
        self.assertEqual(self.invoke(exe, data)[0], expected + saved)
        if ZIG and shutil.which('node'):
            path = build_executable(self.compile('queue', source), self.root / 'queue.wasm', 'wasm32-wasi')
            command = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', path]
            self.assertEqual(self.invoke(command, data, meter=False)[0], expected + saved)

    def test_outbox_reuses_slots_and_releases_consumed_payloads(self):
        source = '''
            import std.outbox;
            func main() {
                let q = std.outbox.start(1, 65536);
                let no_bytes = std.outbox.start(2000000000, 0);
                let empty = encode_utf8("");
                let raw = read_stdin_bytes();
                assert(std.outbox.offer(no_bytes, empty) && !std.outbox.offer(no_bytes, raw), "zero budget");
                assert(std.outbox.front(q, 12) == empty && std.outbox.consume(q, 0), "empty");
                let copies = arg_at(0) == "copy";
                var batch: Array<Bytes> = [];
                for i in 0..4096 {
                    var payload = raw;
                    if copies { payload = copy_bytes(raw); }
                    assert(std.outbox.offer(q, payload) && !std.outbox.offer(q, payload), "limit");
                    assert(std.outbox.front(q, 0) == empty, "zero");
                    let n = std.outbox.batch_into(q, batch, 9223372036854775807, 9223372036854775807);
                    assert(n == len(payload) && len(batch) == 1 && batch[0] == payload, "one range");
                    assert(std.outbox.consume(q, 15) && std.outbox.count(q) == 1, "partial");
                    assert(std.outbox.front(q, 65536) == slice(raw, 15, len(raw)), "range");
                    std.outbox.clear_all(q);
                    assert(std.outbox.batch_into(q, batch, 16, 65536) == 0 && len(batch) == 0, "stale batch");
                    assert(std.outbox.count(q) == 0 && std.outbox.pending(q) == 0, "clear");
                }
            }
        '''
        exe = self.build('reuse', source, '#define HEAP_LIMIT 550000\n' + METER)
        raw = bytes(range(64)) * 128
        _, err = self.invoke([*exe, 'reuse'], raw)
        self.assertLess(int(re.search(rb'calls=(\d+)', err)[1]), 30)
        self.assertEqual(self.invoke([*exe, 'copy'], raw)[0], b'')
