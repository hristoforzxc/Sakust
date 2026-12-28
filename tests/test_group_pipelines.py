"""Eager array semantics when the compiler can stream immutable views."""

from contextlib import ExitStack
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import build_executable, compile_source_file


HERE = Path(__file__).resolve().parent
METER = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + (HERE / 'heap_meter.h').read_text('ascii') + '\n'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')


PIPELINES = r'''
    import std.binary;
    func nonempty(s: String) -> Bool { return len(s) > 0; }
    func first(s: Bytes) -> Int { return byte_at(s, 0); }
    func decorate(s: String) -> String { return copy_text("[" + s + "]"); }
    func reduce(s: String, seed: Int) -> Int {
        let rows = lines(s);
        return array_fold(rows, seed, (total, row) => total + len(row));
    }
    func mapped(s: String, seed: Int) -> Int {
        let xs = words(s);
        let widths = array_map(xs, x => len(x));
        return array_fold(widths, seed, (sum, n) => sum - n);
    }
    func stop(s: String) -> Bool { return array_any(split(s, ","), nonempty); }
    func main() {
        let raw = read_stdin_bytes();
        let s = decode_utf8(raw);
        print(reduce(s, -11)); print(mapped(s, 9));
        print(array_fold(split(s, "🐝"), -1, (a, x) => len(x) + a));
        print(array_fold(split(s, ","), 4, (a, x) => a + 1));
        print(array_fold(words(s), 1, (a, x) => a + len(x) % 3));
        print(array_all(lines(s), x => x != "bad"));
        print(stop(s));
        print(array_any(words(s), x => x == "🐝"));
        print(len(array_filter(split(s, ","), x => len(x) > 0)));
        print(len(array_map(lines(s), x => len(x))));
        print(join(array_map(lines(s), decorate), "::"));
        print(join(array_filter(split(s, ","), nonempty), "|"));
        let pieces = words(s);
        let selected = array_filter(pieces, x => len(x) >= 2);
        let lengths = array_map(selected, x => len(x));
        print(array_fold(lengths, 0, (a, x) => a + x));
        let data = slice(raw, 0, len(raw) - len(raw) % 3);
        print(array_fold(std.binary.records(data, 3), 15, (a, x) => a - len(x)));
        write_stdout_bytes(bytes_from(array_map(std.binary.records(data, 3), first)));
        write_stdout_bytes(std.binary.join(array_map(std.binary.records(data, 3), x => slice(x, 1, 3)), encode_utf8("!")));
    }
'''


def expected(raw):
    bee = '🐝'.encode()
    rows, words, fields = raw.splitlines(), raw.split(), raw.split(b',')
    parts = [sum(map(len, rows)) - 11, 9 - sum(map(len, words)), sum(map(len, raw.split(bee))) - 1,
             len(fields) + 4, 1 + sum(len(x) % 3 for x in words), b'bad' not in rows, any(fields), bee in words,
             sum(bool(f) for f in fields), len(rows)]
    out = [str(n).lower().encode() for n in parts]
    out += [b'::'.join(b'[' + s + b']' for s in rows), b'|'.join(filter(bool, fields)),
            str(sum(len(w) for w in words if len(w) >= 2)).encode()]
    data = raw[:len(raw) // 3 * 3]
    out.append(str(15 - len(data)).encode())
    return b'\n'.join(out) + b'\n' + data[::3] + b'!'.join(data[i + 1:i + 3] for i in range(0, len(data), 3))


EFFECTS = r'''
    import std.binary;
    func source(s: String) -> String { print("source"); return copy_text(s); }
    func sep(s: String) -> String { print("sep"); return copy_text(s); }
    func seed() -> Int { print("seed"); return 2; }
    func width(n: Int) -> Int { print("width"); return n; }
    func log(s: String) -> String { print(s); return copy_text(s); }
    func keep(s: String) -> Bool { return log(s) == "YES"; }
    func digit(s: String) -> Int { print(s); return if s == "!" { 256 } else { len(s) }; }
    func remember(xs: Array<String>, s: String) -> Bool { push(xs, s); return len(copy_text(s)) >= 2; }
    func main() {
        let mode = arg_at(0);
        if mode == "empty" { print(array_fold(split(source("x"), sep("")), seed(), (a,x) => a + len(x))); }
        if mode == "short" {
            print(array_fold(std.binary.records(encode_utf8(source("a")), width(2)), seed(), (a,x) => a + len(x)));
        }
        if mode == "zero" { print(array_any(std.binary.records(encode_utf8(source("")), width(0)), x => true)); }
        if mode == "add" { print(array_fold(lines(source("\nx\ny")), 9223372036854775806, (a,x) => a + len(x))); }
        if mode == "sub" { print(array_fold(split(source("aa"), ","), -9223372036854775807, (a,x) => a - len(x))); }
        if mode == "bytes" { write_stdout_bytes(bytes_from(array_map(lines(source("!\nend")), digit))); }
        if mode == "eager" { print(array_any(array_map(lines(source("a\n\n")), x => 1 / len(x)), y => y == 1)); }
        if mode == "ok" {
            let start = "before";
            defer array_map(lines(source("later\nlast")), x => log(start + x));
            print(array_fold(split(source("a,,b"), sep(",")), seed(), (a, x) => a + len(log(x))));
            print(array_any(lines(source("YES\nhidden")), keep));
            print(array_all(words(source("NO hidden")), keep));
            var saved: Array<String> = [];
            let parts = array_filter(split(source("a,bc,,de"), sep(",")), x => remember(saved, x));
            print(join(parts, sep("|"))); print(join(saved, sep(":")));
            print(join(array_map(words(source("go b")), x => log(x)), sep("+")));
            print(array_fold(lines(source("x,y\nz")), 0, (a, x) => a + array_fold(split(x, ","), len(x), (b, x) => b + len(x))));
            print(array_fold(lines(source("x\ny")), -9223372036854775808, (a, x) => a + len(x)));
            print(array_fold(words(source("")), 9223372036854775807, (a, x) => a + 1));
            print(array_all(std.binary.records(encode_utf8(""), 4294967296), x => false));
        }
    }
'''


RENDER = r'''
    import std.binary;
    func bracket(x: String) -> String { return "[" + x + "]"; }
    func backwards(s: String, x: String) -> String { return x + "<>" + s; }
    func keep_log(s: String) -> String { print("step"); return s; }
    func change(a: Array<String>) -> String { clear(a); return "!"; }
    func mark(a: Array<String>) -> String { push(a, "new"); return "@"; }
    func show(s: String, p: String, q: String) {
        let a = lines(s);
        let items = array_map(a, bracket);
        let combined = join(items, p);
        print(len(combined));
        print(join(array_map(lines(s), bracket), p));
        print(array_fold(lines(s), q, backwards));
        print(array_fold(words(s), q, (a, w) => w + p + a + q + w));
        print(array_fold(split(s, ","), p, (a, w) => f"({w}){a}[{w}]"));
        print(join(array_map(split(s, "🐝"), x => p + trim(x) + q + x + trim(x)), p));
        print(len(join(array_map(split(s, "🐝"), x => p + trim(x) + q + x + trim(x)), p)));
        print(join(array_map(lines(s), x => trim(x)), "|"));
        print(join(array_map(words(s), x => p), q));
        print(join(array_map(split(s, "aa"), x => x), q));
        let b = encode_utf8(s);
        let data = slice(b, 0, len(b) - len(b) % 2);
        let head = bytes_from([0,255]);
        write_stdout_bytes(std.binary.join(array_map(std.binary.records(data, 2), x => head + x), encode_utf8("+")));
        write_stdout_bytes(array_fold(std.binary.records(data, 2), head, (a, x) => x + a + x + head));
        var rows = lines(s);
        print(join(array_map(rows, x => trim(x)), q));
        print(array_fold(rows, mark(rows), (a, x) => x + a + q));
        print(join(array_map(rows, x => x + "?"), change(rows)));
        print(len(rows));
        print(join(array_map([p, q], x => array_fold(lines(s), x, (a, y) => x + y + a)), p));
    }
    func main() {
        show(decode_utf8(read_stdin_bytes()), copy_text("🌲"), copy_text("!"));
        print(array_fold(["a", "b"], "-", (a, x) => a + keep_log(x)));
        print(array_fold(["a", "b"], "x", (a, x) => a + x + a));
        print(join(array_map(["a", "b"], x => keep_log(x)), ";"));
        defer array_fold(lines("a\nb"), "z", (a, x) => x + a);
    }
'''


def rendered(data):
    p, q, head = '🌲'.encode(), b'!', bytes([0, 255])
    rows, words, fields = data.splitlines(), data.split(), data.split(b',')
    combined = p.join(b'[' + x + b']' for x in rows)
    bee = p.join(p + x.strip() + q + x + x.strip() for x in data.split('🐝'.encode()))
    text = [str(len(combined)).encode(), combined, b''.join(x + b'<>' for x in reversed(rows)) + q,
            b''.join(w + p for w in reversed(words)) + q + b''.join(q + w for w in words),
            b''.join(b'(' + x + b')' for x in reversed(fields)) + p + b''.join(b'[' + x + b']' for x in fields),
            bee, str(len(bee)).encode(), b'|'.join(x.strip() for x in rows), q.join([p] * len(words)),
            data.replace(b'aa', q)]
    chunks = [data[i:i + 2] for i in range(0, len(data) - 1, 2)]
    binary = b'+'.join(head + x for x in chunks) + b''.join(reversed(chunks)) + head + b''.join(x + head for x in chunks)
    saved = rows + [b'new']
    last = [q.join(x.strip() for x in rows), b''.join(reversed(saved)) + b'@' + q * len(saved),
            b'!'.join(x + b'?' for x in saved), b'0',
            p.join(b''.join(x + y for y in reversed(rows)) + x for x in [p, q]),
            b'step', b'step', b'-ab', b'xaxbxax', b'step', b'step', b'a;b']
    return b'\n'.join(text) + b'\n' + binary + b'\n'.join(last) + b'\n'


class GroupPipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust group pipelines ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def unit(self, code):
        path = self.root / 'main.sak'
        path.write_text(code, 'utf-8')
        return compile_source_file(path)

    def build(self, code, *, eager=False, prefix=METER):
        unit = self.unit(code)
        with ExitStack() as stack:
            if eager:
                stack.enter_context(patch('sakust.codegen.pipeline', return_value=None))
                stack.enter_context(patch('sakust.codegen.text_mapper', return_value=None))
                stack.enter_context(patch('sakust.codegen.text_fold', return_value=None))
                stack.enter_context(patch('sakust.codegen.join_bindings', side_effect=lambda fn: fn))
            src = unit.emit_c()
        c = self.root / ('eager.c' if eager else 'group.c')
        c.write_text(prefix + src, 'ascii')
        exe = c.with_suffix('.exe')
        unit.link(c, exe, 'native', ())
        return exe

    def test_generated_loops_and_checked_reductions(self):
        src = self.unit(PIPELINES).emit_c()
        for name in ('reduce', 'mapped', 'stop', 'main'):
            body = src.split(f'sk_fn_{len(name)}_{name}(', 2)[2].split('\n}')[0]
            for fn in ('sk_split', 'sk_lines', 'sk_words', 'sk_binary_records'):
                self.assertNotIn(f'= {fn}(', body, name)
            if name in ('reduce', 'mapped'):
                self.assertIn('sk_measure_groups(', body)
                self.assertNotIn('sk_gc_poll(', body)
                self.assertNotIn('for (', body)
            if name == 'stop':
                self.assertIn('sk_next_field(', body)
                self.assertNotIn('sk_measure_fields(', body)
            if name == 'main':
                self.assertIn('sk_packed_map(', body)
                self.assertIn('sk_join_begin(', body)

    def test_bytes_match_eager_and_python(self):
        rng = random.Random(378)
        samples = [b'', b'bad', b'\n\r\n', b',,,', b'z' * 14000, b'\n' * 127,
                   '🐝 x,東,,\r\nbad\rz,𐐀\n'.encode(), b'\t\v\f \r\n']
        for n in (*range(34), 50, 63, 64, 127, 255, 512, 1000):
            samples.append(''.join(rng.choices(['a', 'z', 'bad', '🐝', ',', '東', '\t', ' ', '\r', '\n', '\r\n'], k=n)).encode())
        for exe in (self.build(PIPELINES), self.build(PIPELINES, eager=True)):
            for raw in samples:
                p = subprocess.run([exe], input=raw, capture_output=True, timeout=20)
                self.assertEqual(p.returncode, 0, (raw[:40], p.stderr))
                self.assertEqual(p.stdout, expected(raw), raw[:40])
                self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_callback_order_short_circuit_and_errors(self):
        opt, ref = (self.build(EFFECTS, eager=mode, prefix='#define SK_GC_STRESS 1\n') for mode in (False, True))
        for case in ('ok', 'empty', 'short', 'zero', 'bytes', 'add', 'sub', 'eager'):
            out = []
            for exe in (opt, ref):
                r = subprocess.run([exe, case], capture_output=True, timeout=20)
                self.assertEqual(r.returncode, 0 if case == 'ok' else 70, (case, r.stderr))
                out.append((r.stdout, r.stderr))
            self.assertEqual(*out, case)
            if case == 'ok':
                self.assertNotIn(b'hidden', out[0][0])
                self.assertIn(b'source\nsep\nseed\na\n\nb\n4\n', out[0][0])
                self.assertTrue(out[0][0].endswith(b'beforelater\nbeforelast\n'))
            elif case == 'bytes':
                self.assertEqual(out[0][0], b'source\n!\nend\n')
            else:
                self.assertNotIn(b'seed', out[0][0])

    def test_rendering_maps_and_folds_uses_one_checked_result(self):
        code = self.unit(RENDER).emit_c().split('sk_fn_4_show(', 2)[2].split('\n}')[0]
        self.assertGreaterEqual(code.count('sk_text_destination('), 10)
        self.assertIn('sk_take_previous_line(', code)
        self.assertEqual(code.count('sk_join_begin('), 2)  # mutating separator and effectful map
        rng = random.Random(321)
        data = [b'', b' ', b'\n', b'\r\n', b'\r', b'aa', b'a,,a,', b' \t a\r\n \t  \n', '🐝東京, \n\n🐝'.encode()]
        data.extend(''.join(rng.choices(['a', 'aa', 'b', '東京', '🐝', '\r', '\n', '\t', ' ', ',', 'z' * 17], k=n)).encode()
                    for n in (3, 8, 15, 16, 17, 31, 32, 33, 112, 183, 514))
        commands = [[self.build(RENDER)], [self.build(RENDER, eager=True)]]
        if NODE and ZIG:
            wasm = build_executable(self.unit(RENDER), self.root / 'render.wasm', 'wasm32-wasi')
            commands.append([NODE, '--no-warnings', HERE / 'wasi.cjs', wasm])
        for command in commands:
            for raw in data:
                run = subprocess.run(command, input=raw, capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, (raw[:50], run.stderr))
                self.assertEqual(run.stdout, rendered(raw), (raw[:50], command))
                if len(command) == 1:
                    self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')
                else:
                    self.assertEqual(run.stderr, b'')

    def test_large_fold_and_map_join_have_no_intermediate_strings(self):
        src = r'''
            func main() {
                let s = read_text(arg_at(0));
                let p = copy_text("[");
                let a = array_fold(lines(s), "!", (r, x) => r + p + x + "]");
                let b = join(array_map(lines(s), x => p + x + "]"), "");
                print(len(a)); print(len(b));
                print(slice(a, 1, len(a)) == b);
                print(len(join(array_map(lines(s), x => p + x + "]"), s)));
            }
        '''
        totals = (HERE.parent / 'benchmarks' / 'buffers' / 'totals.h').read_text('ascii')
        exe = self.build(src, prefix=METER + totals + '\n')
        n = 65536
        path = self.root / 'rows.txt'
        path.write_bytes(b'hi\n' * n)
        r = subprocess.run([exe, path], capture_output=True, timeout=25)
        wanted = f'{4*n+1}\n{4*n}\ntrue\n{4*n+3*n*(n-1)}\n'.encode()
        self.assertEqual((r.returncode, r.stdout), (0, wanted), r.stderr)
        m = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', r.stderr)
        self.assertIsNotNone(m, r.stderr)
        self.assertLess(int(m[1]), 20, r.stderr)
        # One exact file read and two 4*n byte results, with room for handles.
        self.assertLess(int(m[2]), 11 * n + 32768, r.stderr)
        self.assertLess(int(m[3]), 900000, r.stderr)

    def test_no_source_array_or_per_item_allocations(self):
        src = r'''
            import std.binary;
            func main() {
                let s = decode_utf8(read_stdin_bytes());
                print(array_any(words(s), x => x == "hi"));
                print(array_all(lines(s), x => x != "bad"));
                print(array_fold(lines(s), -2, (n, x) => n + len(x)));
                print(len(array_filter(split(s, "\n"), x => len(x) == 2)));
                print(array_fold(std.binary.records(encode_utf8(s), 3), 0, (n, x) => n + byte_at(x, 0)));
                print(len(bytes_from(array_map(lines(s), x => len(x)))));
            }
        '''
        exe = self.build(src)
        r = subprocess.run([exe], input=b'hi\n' * 131072, capture_output=True, timeout=25)
        self.assertEqual((r.returncode, r.stdout), (0, b'true\ntrue\n262142\n131072\n13631488\n131072\n'), r.stderr)
        m = re.fullmatch(rb'heap peak=(\d+) live=0\s*', r.stderr)
        self.assertIsNotNone(m, r.stderr)
        self.assertLess(int(m[1]), 900000)

    @unittest.skipUnless(NODE and ZIG, 'WASI')
    def test_wasi(self):
        for src, name in [(PIPELINES, 'p'), (EFFECTS, 'e')]:
            wasm = build_executable(self.unit(src), self.root / (name + '.wasm'), 'wasm32-wasi')
            for arg in (['ok', 'short', 'add', 'bytes'] if name == 'e' else ['ok']):
                data = 'bad\r\n𐐀,🐝\n,猫,\nz,\r'.encode() * 19
                r = subprocess.run([NODE, '--no-warnings', HERE / 'wasi.cjs', wasm, arg], input=data,
                                   capture_output=True, timeout=30)
                self.assertEqual(r.returncode, 0 if arg == 'ok' else 70, (name, arg, r.stderr))
                if name == 'p':
                    self.assertEqual(r.stdout, expected(data))
                elif arg == 'ok':
                    self.assertTrue(r.stdout.endswith(b'true\nbeforelater\nbeforelast\n'))
                elif arg == 'bytes':
                    self.assertEqual(r.stdout, b'source\n!\nend\n')
