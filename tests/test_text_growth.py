"""Immutable snapshots while building text and binary data in loops."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


HERE = Path(__file__).resolve().parent
STRESS = '#define SK_GC_STRESS 1\n'
METER = ('#define _POSIX_C_SOURCE 200809L\n' + STRESS + (HERE / 'heap_meter.h').read_text('ascii')
         + '\n' + (HERE.parent / 'benchmarks/buffers/totals.h').read_text('ascii') + '\n')
PROGRAM = '''
    import std.fs;
    import std.result;
    func extend(s: String) -> String {
        var fork = s;
        for i in 0..4 { fork = fork + "🐝"; }
        return fork;
    }
    func order(n: Int) -> Result<String, String> {
        print(n);
        if n < 0 { return ::Err("stop"); }
        return ::Ok(str(n));
    }
    func attempt() -> Result<String, String> {
        var s = "x";
        for i in 0..3 {
            defer print(s);
            s = order(i)? + (s + order(1 - i)?) + order(7)?;
        }
        return ::Ok(s);
    }
    func main() {
        var a = "λ";
        var b = "🚲";
        var raw = bytes_from([0, 255]);
        let pair = bytes_from([254, 0]);
        var words: Array<String> = [];
        var table: Map<Int, Bytes> = {};
        var keys: Map<String, Int> = {};
        var frames: Array<Bytes> = [];
        for i in 0..130 {
            push(words, a);
            keys[a] = i;
            table[i] = raw;
            push(frames, slice(raw, 1, len(raw)));
            a = f"{a}";
            if i % 2 == 0 {
                a = a + "α";
                raw = raw + pair;
            } else {
                a = f"🧊{a}{i}" + "";
                raw = pair + raw + slice(raw, 0, 2);
            }
            b = "界" + b;
            b = "" + (b + "");
        }
        for i in 0..130 {
            assert(keys[words[i]] == i, "key changed");
            print(words[i]);
            write_stdout_bytes(table[i]);
            write_stdout_bytes(frames[i]);
        }
        print(a);
        print(b);
        write_stdout_bytes(raw);
        var s = "-";
        for i in 0..4 { s = s + "c"; }
        defer print(s);
        let old = s;
        for i in 0..2 { s = s + extend(s); }
        print(s);
        print(extend(old));
        var fork = slice(s, 0, 5);
        for i in 0..4 { fork = fork + "+"; }
        print(fork);
        for i in 0..3 { s = s + s; }
        print(s);
        match attempt() { Ok(msg) { print(msg); } Err(reason) { print(reason); } }
    }
'''


def expected():
    a, b, data, pair = 'λ', '🚲', b'\0\xff', b'\xfe\0'
    result = bytearray()
    for i in range(130):
        result.extend((a + '\n').encode() + data + data[1:])
        if i % 2 == 0:
            a += 'α'
            data += pair
        else:
            a = f'🧊{a}{i}'
            data = pair + data + data[:2]
        b = '界' + b
    result.extend(f'{a}\n{b}\n'.encode() + data)
    s = old = '-cccc'
    for _ in range(2):
        s += s + '🐝' * 4
    result.extend(f'{s}\n{old}🐝🐝🐝🐝\n{old}++++\n{s * 8}\n'.encode())
    result.extend(b'0\n1\n7\nx\n1\n0\n7\n0x17\n2\n-1\n10x1707\nstop\n-cccc\n')
    return bytes(result)


FOLD = '''
    func bound(i: Int) -> Int { print(i); return i; }
    func rows() -> Array<String> { print("rows"); return ["🇬🇷", "", "text", "茶"]; }
    func render(low: Int, high: Int, marker: String) -> String {
        var text = marker;
        for i in bound(low)..bound(high) {
            text = str(i) + "λ" + str(text) + f"/{i}{marker}:{i}";
        }
        return text;
    }
    func main() {
        RANGES
        var x = "seed";
        for n, line in rows() { x = f"<{n}{line}>{x}{line}!{n}{line}"; }
        print(x);
        let empty: Array<String> = [];
        for item in empty { x = x + item + "!"; }
        let mark = "🪴";
        for i in -4..8 { x = mark + ".." + x + "<" + mark + ">"; }
        print(x);
        let a = bytes_from([0,255,3]);
        let b = bytes_from([128,0]);
        var y = a;
        for value in [b, a, encode_utf8(""), b] { y = value + b + y + a + value; }
        for i in 3..70 { y = a + b + y + a; }
        write_stdout_bytes(y);
        var zero = "";
        for i in 0..12 { zero = zero + ""; }
        print(zero);
    }
'''
RANGES = ((-101, 103), (25, 25), (22, -5), (-1000, -997), (-11, 0), (0, 11),
          (9999998, 10000003), (-(2 ** 63), -(2 ** 63) + 5), (2 ** 63 - 5, 2 ** 63 - 1))
FOLD = FOLD.replace('RANGES', ''.join(f'print(render({lo}, {hi}, "@"));' for lo, hi in RANGES))


def fold_expected():
    out = ''
    for lo, hi in RANGES:
        s = '@'
        for i in range(lo, hi):
            s = f'{i}λ{s}/{i}@:{i}'
        out += f'{lo}\n{hi}\n{s}\n'
    x = 'seed'
    for i, row in enumerate(['🇬🇷', '', 'text', '茶']):
        x = f'<{i}{row}>{x}{row}!{i}{row}'
    out += f'rows\n{x}\n' + '🪴..' * 12 + x + '<🪴>' * 12 + '\n'
    a, b = b'\x00\xff\x03', b'\x80\x00'
    y = a
    for value in [b, a, b'', b]:
        y = value + b + y + a + value
    return out.encode() + (a + b) * 67 + y + a * 67 + b'\n'


class TextGrowthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust text growth ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, program):
        src = self.root / 'main.sak'
        src.write_text(program, encoding='utf-8')
        return compile_source_file(src)

    def run_program(self, program, flags=STRESS, status=0):
        unit = self.compile(program)
        src = self.root / 'grow.c'
        src.write_text(flags + unit.emit_c(), 'ascii')
        exe = src.with_suffix('.exe')
        unit.link(src, exe, 'native', ())
        run = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual(run.returncode, status, run.stderr)
        return run.stdout, run.stderr

    def test_ranges_and_arrays_match_incremental_and_copying_loops(self):
        src = self.compile(FOLD).emit_c()
        self.assertIn('= sk_decimal_range(', src)
        self.assertIn('= sk_item_bytes(', src)
        for flags in ('', '#define SK_NO_TEXT_LOOPS 1\n', '#define SK_NO_TEXT_GROWTH 1\n'):
            self.assertEqual(self.run_program(FOLD, STRESS + flags), (fold_expected(), b''))

    def test_overflow_and_empty_fragments_across_extreme_ranges(self):
        src = '''
            func repeat(s: String) -> String {
                var t = "ok";
                for i in -9223372036854775808..9223372036854775807 { t = t + s; }
                return t;
            }
            func main() { print(repeat("")); print(repeat("a")); }
        '''
        self.assertIn('= sk_text_product(sk_count', self.compile(src).emit_c())
        out, err = self.run_program(src, status=70)
        self.assertEqual(out, b'ok\n')
        self.assertIn(b'String is too long', err)
        src = src.replace('t + s;', 'f"{t}{i}";')
        out, err = self.run_program(src, status=70)
        self.assertEqual(out, b'')
        self.assertIn(b'String is too long', err)

    def test_precomputed_size_requires_one_destination_per_loop(self):
        src = '''
            func main() {
                var s = "*";
                for i in -5000..5000 { s = f"[{i}]{s}{i}"; }
                print(s);
                var text = "_";
                for i in 0..100000 { text = text + "z"; }
                print(text);
            }
        '''
        out, err = self.run_program(src, METER)
        first = ''.join(f'[{i}]' for i in range(4999, -5001, -1)) + '*' + ''.join(map(str, range(-5000, 5000)))
        self.assertEqual(out, first.encode() + b'\n_' + b'z' * 100000 + b'\n')
        usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', err)
        self.assertIsNotNone(usage, err)
        self.assertEqual(int(usage[1]), 2)
        self.assertLess(int(usage[2]), len(out) + 256)

    def test_direct_line_word_and_record_iterators(self):
        program = r'''
            import std.binary;
            func mark(s: String) -> String { print("arg"); return s; }
            func render(input: String) {
                var a = "";
                for i, line in lines(mark(input)) { a = a + f"{i}:{line}|"; }
                print(a);
                var b = "#";
                for word in words(input) { b = word + ";" + b + "[" + word + "]"; }
                print(b);
                var s = input;
                for line in lines(s) { s = s + "!"; }
                write_stdout_bytes(encode_utf8(s));
                print("~");
            }
            func main() {
                INPUTS
                let raw = bytes_from([0, 128, 254, 0, 7, 7, 3, 4]);
                let b = bytes_from([255, 0]);
                var result = b;
                for record in std.binary.records(raw, 2) { result = record + result + b + record; }
                write_stdout_bytes(result);
            }
        '''
        inputs = ['', ' ', '\n', '\r', '\r\n', '\r\r\n\t\n', 'abc\tЖ  🙂\r\nx\ry\n',
                  *('語' + 'x' * i + '\t y\r\n' + ' ' * i + '!\n' for i in range(78))]
        def call(s):
            escaped = s.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
            return f'render("{escaped}");'
        program = program.replace('INPUTS', '\n'.join(map(call, inputs)))
        want = bytearray()
        for s in inputs:
            a, b = '', '#'
            for i, line in enumerate(s.splitlines()):
                a += f'{i}:{line}|'
            for word in s.split():
                b = f'{word};{b}[{word}]'
            want.extend(f'arg\n{a}\n{b}\n{s}'.encode() + b'!' * len(s.splitlines()) + b'~\n')
        data = pair = b'\xff\0'
        for record in (b'\0\x80', b'\xfe\0', b'\7\7', b'\3\4'):
            data = record + data + pair + record
        want.extend(data)
        code = self.compile(program).emit_c()
        self.assertEqual(code.count('sk_group_sizes sk_groups = sk_measure_groups('), 3)
        self.assertIn('= sk_subview(', code)
        for flags in ('', '#define SK_NO_TEXT_LOOPS 1\n', '#define SK_FS_SCALAR 1\n'):
            self.assertEqual(self.run_program(program, STRESS + flags), (bytes(want), b''))

    def test_line_batches_in_both_directions_and_across_crlf_boundaries(self):
        program = r'''
            func main() {
                let text = read_text(arg_at(0));
                var a = "!";
                for i, line in lines(text) { a = f"{a}{i}[{line}]"; }
                var b = "?";
                for i, line in lines(text) { b = f"{i}({line}){b}."; }
                var c = "@";
                for line in lines(text) { c = line + ":" + c + "/" + line; }
                print(a);
                print(b);
                print(c);
            }
        '''
        unit = self.compile(program)
        code = unit.emit_c()
        self.assertIn('= sk_take_previous_line(', code)
        self.assertIn('= sk_take_line(', code)
        # Include CRLF at every alignment, runs of delimiters longer than
        # a counting chunk, multibyte scalars and unterminated last lines.
        import random
        rng = random.Random(1729)
        raw = b''.join(b'q' * n + b'\r\n' + b'\n' * (98 - n) for n in range(96))
        noisy = ''.join(rng.choices(['\n', '\r', '🐝', '\r\n', 'a', ' ', '\t', '語', 'x' * 72], k=4200)).encode()
        inputs = [b'', b'\r\n', b'\r\r\n\r', b'\n' * 8192, b'\r\n' * 4097, b'x' * 65537,
                  raw, raw[::-1], noisy, noisy + b'\n', noisy + b'\r\n', noisy + b'\r', noisy + b'a',
                  *(b'x' * n + b'\r\n\n' + b'r' * n for n in (14, 15, 16, 29, 30, 31, 32, 33, 63, 64, 2047))]
        path = self.root / 'in.txt'
        c = self.root / 'line.c'
        exe = self.root / 'line.exe'
        for flags in ('', '#define SK_FS_SCALAR 1\n', '#define SK_NO_LINE_BATCH 1\n'):
            c.write_text(STRESS + flags + code, 'ascii')
            unit.link(c, exe, 'native', ())
            for data in inputs:
                path.write_bytes(data)
                result = subprocess.run([exe, path], capture_output=True, timeout=25)
                self.assertEqual((result.returncode, result.stderr), (0, b''))
                rows = list(enumerate(data.splitlines()))
                a = b'!' + b''.join(str(i).encode() + b'[' + s + b']' for i, s in rows)
                b = b''.join(str(i).encode() + b'(' + s + b')' for i, s in reversed(rows)) + b'?' + b'.' * len(rows)
                both = b''.join(s + b':' for _, s in reversed(rows)) + b'@' + b''.join(b'/' + s for _, s in rows)
                self.assertEqual(result.stdout, a + b'\n' + b + b'\n' + both + b'\n')

    def test_observable_updates_keep_their_evaluation_points(self):
        src = '''
            func add(i: Int) -> String { print(i); return str(i); }
            func main() {
                var s = "x";
                for i in 0..3 { s = s + add(i); }
                for i in 0..3 { s = s + s; }
                for i in 0..3 { if i == 1 { break; } s = s + "!"; }
                print(s);
            }
        '''
        self.assertNotIn('sk_text_product(', self.compile(src).emit_c())
        self.assertEqual(self.run_program(src), (b'0\n1\n2\n' + b'x012' * 8 + b'!\n', b''))

    def test_snapshots_slices_keys_branches_and_evaluation_order(self):
        for flags in (STRESS, STRESS + '#define SK_NO_TEXT_GROWTH 1\n', ''):
            self.assertEqual(self.run_program(PROGRAM, flags), (expected(), b''))

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi(self):
        for code, result in ((PROGRAM, expected()), (FOLD, fold_expected())):
            wasm = build_executable(self.compile(code), self.root / 'growth.wasm', 'wasm32-wasi')
            run = subprocess.run(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], capture_output=True, timeout=30)
            self.assertEqual((run.returncode, run.stdout, run.stderr), (0, result, b''))

    def test_workers_share_published_bytes_and_build_independent_extensions(self):
        program = '''
            import std.task;
            import std.fs;
            import std.result;
            func fork(s: String) -> String {
                var b = s;
                for i in 0..3000 {
                    b = b + "y";
                    assert(byte_at(s, i % len(s)) == 120, "worker observed a write");
                }
                return b;
            }
            func work() -> Result<Bool, String> {
                var a = "";
                for i in 0..18000 { a = a + "x"; }
                let copy = a;
                let task = task_start(a, fork)?;
                for i in 0..3000 { a = a + "z"; }
                let child = std.task.join(task)?;
                let children = parallel_map([copy, copy, copy, copy], 3, fork);
                for c in children { assert(c == child, "sibling"); }
                var adopted = child;
                for i in 0..100 { adopted = adopted + "!"; }
                print(copy);
                print(a);
                print(child);
                print(adopted);
                return ::Ok(true);
            }
            func main() {
                match work() { Ok(done) {} Err(e) { assert(false, e); } }
            }
        '''
        base = b'x' * 18000
        child = base + b'y' * 3000
        want = b'\n'.join([base, base + b'z' * 3000, child, child + b'!' * 100, b''])
        for flags in (STRESS, STRESS + '#define SK_NO_TEXT_LOOPS 1\n'):
            self.assertEqual(self.run_program(program, flags), (want, b''))

    def test_growth_does_not_copy_the_prefix_at_each_iteration(self):
        program = '''
            func main() {
                var t = "";
                var d = bytes_from([0, 255]);
                let part = bytes_from([0, 3]);
                for i in 0..50000 {
                    if i % 2 == 0 { t = t + "a"; } else { t = "b" + t; }
                    d = part + d + part;
                }
                print(t);
                write_stdout_bytes(d);
            }
        '''
        data = b'\x00\x03' * 50000
        out, err = self.run_program(program, METER)
        self.assertEqual(out, b'b' * 25000 + b'a' * 25000 + b'\n' + data + b'\x00\xff' + data)
        usage = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', err)
        self.assertIsNotNone(usage, err)
        calls, requested, peak = map(int, usage.groups())
        self.assertLess(calls, 70)
        self.assertLess(requested, 6 * len(out))
        self.assertLess(peak, 3 * len(out))

    def test_compaction_keeps_escaped_slices(self):
        program = '''
            import std.fs;
            func make(k: Int) -> String {
                var s = f"@{k}@";
                for i in 0..64 { s = s + "BLOCK"; }
                return slice(s, 1, len(str(k)) + 1);
            }
            func main() {
                var kept: Array<String> = [];
                for k in 0..100 { push(kept, make(k)); }
                for s in kept { print(s); }
            }
        '''.replace('BLOCK', 'g' * 1024)
        out, err = self.run_program(program, METER + '#define SK_NO_TEXT_LOOPS 1\n')
        self.assertEqual(out, b''.join(f'{k}\n'.encode() for k in range(100)))
        usage = re.fullmatch(rb'calls=\d+ requested=\d+ heap peak=(\d+) live=0\s*', err)
        self.assertIsNotNone(usage, err)
        self.assertLess(int(usage[1]), 512 * 1024)

    def test_finished_result_can_take_a_short_header_and_trailer_without_copying(self):
        program = '''
            func decorate(s: String) -> String {
                let a = "[" + s;
                let b = a + "]";
                return slice(s, 0, 2) + b + "/" + slice(s, 2, 4);
            }
            func main() {
                var s = "";
                for i in 0..32768 { s = s + "abcd"; }
                let snap = s;
                let part = slice(s, 1, 6);
                let decorated = decorate(s);
                print(snap);
                print(part);
                print(decorated);
            }
        '''
        body = b'abcd' * 32768
        want = body + b'\nbcdab\nab[' + body + b']/cd\n'
        out, err = self.run_program(program, '#define HEAP_LIMIT 132000\n' + METER)
        self.assertEqual(out, want)
        self.assertRegex(err, rb'^calls=1 requested=\d+ heap peak=\d+ live=0\s*$')
        branch = program.replace('print(part);', '''
            print(part);
            let fork = snap + "!";
            print(fork);
            print("@" + snap);
            print(slice(decorated, 1, len(decorated)) + "?");
        ''')
        tail = b'ab[' + body + b']/cd'
        self.assertEqual(self.run_program(branch), (body + b'\nbcdab\n' + body + b'!\n@' + body + b'\n'
                                                      + tail[1:] + b'?\n' + tail + b'\n', b''))

    def test_optional_margin_falls_back_to_exact_storage(self):
        program = '''
            func main() {
                var s = "";
                for i in 0..4096 { s = s + "y"; }
                print(s);
            }
        '''
        out, err = self.run_program(program, '#define HEAP_LIMIT 4160\n' + METER)
        self.assertEqual(out, b'y' * 4096 + b'\n')
        self.assertRegex(err, rb'^calls=1 requested=\d+ heap peak=\d+ live=0\s*$')
        out, err = self.run_program(program, '#define HEAP_LIMIT 4096\n' + METER, status=70)
        self.assertEqual(out, b'')
        self.assertIn(b'out of memory', err)

    def test_spare_space_is_optional(self):
        program = '''
            func main() {
                var s = "";
                for i in 0..12 {
                    if i == 5 { s = s + "x"; } else { s = s + "y"; }
                }
                print(s);
            }
        '''
        # This limit excludes a single initial reserve but fits two exact
        # allocations. GC stress discards the previous owner between updates.
        out, err = self.run_program(program, '#define HEAP_LIMIT 128\n' + METER)
        self.assertEqual(out, b'yyyyyxyyyyyy\n')
        self.assertRegex(err, rb'heap peak=\d+ live=0')
        out, err = self.run_program(program, '#define HEAP_LIMIT 8\n' + METER, status=70)
        self.assertEqual(out, b'')
        self.assertIn(b'out of memory', err)
