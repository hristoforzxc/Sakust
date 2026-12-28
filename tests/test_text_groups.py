"""Direct consumers of immutable text and binary field views."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


HERE = Path(__file__).resolve().parent
METER = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + (HERE / 'heap_meter.h').read_text('ascii') + '\n'
PROGRAM = r'''
    import std.binary;
    func main() {
        let raw = read_stdin_bytes();
        let t = decode_utf8(raw);
        let pieces = lines(t);
        print(len(pieces));
        print(join(lines(t), "::"));
        let tokens = words(t);
        print(join(tokens, "|"));
        print(len(words(t)));
        print(len(split(t, "🐝")));
        print(join(split(t, "🐝"), "<>"));
        print(len(split(t, "aa")));
        print(join(split(t, "aa"), "X"));
        var back = "";
        for i, part in split(t, "🐝") { back = f"[{i}:{part}]{back}"; }
        print(back);
        let fields = split(t, "aa");
        for i, value in fields {
            if i == 1 { continue; }
            print(f"{i} {value}");
        }
        let rows = lines(t);
        for i, row in rows { if i == 0 { continue; } print(f"{i}#[{row}]"); }
        let n = len(raw) - len(raw) % 3;
        let b = slice(raw, 0, n);
        print(len(std.binary.records(b, 3)));
        let chunks = std.binary.records(b, 3);
        write_stdout_bytes(std.binary.join(chunks, encode_utf8("-")));
        write_stdout_bytes(std.binary.join(std.binary.records(b, 3), encode_utf8("")));
    }
'''


def expected(raw):
    rows, words = raw.splitlines(), raw.split()
    parts, pairs = raw.split('🐝'.encode()), raw.split(b'aa')
    back = b''.join(b'[' + str(i).encode() + b':' + s + b']' for i, s in reversed(list(enumerate(parts))))
    out = [str(len(rows)).encode(), b'::'.join(rows), b'|'.join(words), str(len(words)).encode(),
           str(len(parts)).encode(), b'<>'.join(parts), str(len(pairs)).encode(), b'X'.join(pairs), back]
    out.extend(str(i).encode() + b' ' + p for i, p in enumerate(pairs) if i != 1)
    out.extend(str(i).encode() + b'#[' + p + b']' for i, p in enumerate(rows) if i)
    count = len(raw) // 3
    out.append(str(count).encode())
    return b'\n'.join(out) + b'\n' + b'-'.join(raw[i:i + 3] for i in range(0, count * 3, 3)) + raw[:3 * count]


class TextGroupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust immutable groups ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def unit(self, code):
        path = self.root / 'main.sak'
        path.write_text(code, 'utf-8')
        return compile_source_file(path)

    def build(self, code, prefix=METER):
        unit = self.unit(code)
        source = self.root / 'groups.c'
        source.write_text(prefix + unit.emit_c(), 'ascii')
        exe = self.root / 'groups.exe'
        unit.link(source, exe, 'native', ())
        return exe

    def test_fields_counts_joins_and_both_indexed_loops(self):
        src = self.unit(PROGRAM).emit_c()
        main = src.split('sk_fn_4_main(', 2)[-1]
        for name in ('sk_join_groups', 'sk_measure_fields', 'sk_next_field', 'sk_next_batch_line', 'sk_join_records'):
            self.assertIn(name + '(', main)
        for name in ('sk_lines', 'sk_words', 'sk_split', 'sk_binary_records'):
            self.assertNotIn('= ' + name + '(', main)
        rng = random.Random(556)
        data = [b'', b'a', b'aaa', b'aaaa', b'\n', b'\n\r\n\r', b' ' * 8192, b'z' * 15000,
                '🐝🐝a🐝🐝'.encode(), b'\r\n' * 1400, b'a\tb\v\fc\r\nd\ne', '東京\u2003λ　ok'.encode()]
        data += [''.join(rng.choices(['\r', '\n', '🐝', 'aa', 'a', '\t', '語', ' ', '!', '\r\n'], k=n)).encode()
                 for n in (*range(2, 40), 50, 99, 255, 512, 2021, 6721)]
        for defines in ('', '#define SK_FS_SCALAR 1\n', '#define SK_NO_TEXT_LOOPS 1\n'):
            exe = self.build(PROGRAM, defines + METER)
            for item in data:
                result = subprocess.run([exe], input=item, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, (item[:50], result.stderr))
                self.assertEqual(result.stdout, expected(item))
                self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_early_error_precedes_join_argument_and_loop_body(self):
        for expression, error in [('print(join(split(source(), delim()), sep()));', b'empty separator'),
                                  ('for s in split(source(), delim()) { print(s); }', b'empty separator'),
                                  ('print(len(split(source(), delim())));', b'empty separator'),
                                  ('write_stdout_bytes(std.binary.join(std.binary.records(encode_utf8(source()), width()), '
                                   'encode_utf8(sep())));', b'incomplete binary record')]:
            program = '''
                import std.binary;
                func source() -> String { print(1); return "abc"; }
                func delim() -> String { print(2); return ""; }
                func width() -> Int { print(2); return 2; }
                func sep() -> String { print(3); return ":"; }
                func main() { RUN }
            '''.replace('RUN', expression)
            run = subprocess.run([self.build(program)], capture_output=True, timeout=20)
            self.assertEqual((run.returncode, run.stdout), (70, b'1\n2\n'))
            self.assertIn(error, run.stderr)

    def test_large_field_counts_do_not_materialize_an_array(self):
        program = r'''
            import std.binary;
            func main() {
                var t = "";
                for i in 0..65536 { t = t + "a, \r\n"; }
                print(len(lines(t)));
                print(len(words(t)));
                print(len(split(t, ",")));
                print(len(std.binary.records(encode_utf8(t), 1)));
                print(len(join(words(t), ":")));
                print(len(join(lines(t), "")));
                print(len(join(split(t, ","), "")));
                print(len(std.binary.join(std.binary.records(encode_utf8(t), 5), encode_utf8("|"))));
            }
        '''
        run = subprocess.run([self.build(program)], capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, b'65536\n65536\n65537\n327680\n196607\n196608\n262144\n393215\n')
        match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', run.stderr)
        self.assertIsNotNone(match, run.stderr)
        self.assertLess(int(match[1]), 1500000)

    def test_join_length_validates_and_measures_without_allocating_the_result(self):
        # The conceptual result exceeds 4 GiB. An actual output buffer cannot
        # fit the meter's budget, while the operands easily fit together.
        src = r'''
            import std.binary;
            func main() {
                var text = "";
                for i in 0..131072 { text = text + "x\n"; }
                var sep = "";
                for i in 0..32768 { sep = sep + "!"; }
                let rows = lines(text);
                let result = join(rows, sep);
                print(len(result));
                let tokens = words(text);
                print(len(join(tokens, sep)));
                print(len(join(split(text, "\n"), sep)));
                let raw = encode_utf8(text);
                let records = std.binary.records(raw, 2);
                let packed = std.binary.join(records, encode_utf8(sep));
                print(len(packed));
                print(len(join([text, sep, text], sep)));
                let array = array_filled(131073, sep);
                print(len(join(array, "")));
            }
        '''
        program = self.unit(src).emit_c().split('sk_fn_4_main(', 2)[-1].split('\n}', 1)[0]
        self.assertEqual(program.count('sk_group_length('), 3)
        self.assertIn('sk_record_length(', program)
        self.assertEqual(program.count('sk_join_length('), 2)
        self.assertNotIn('sk_join_groups(', program)
        self.assertNotIn('sk_join_records(', program)
        self.assertNotIn('sk_replace(', program)
        self.assertNotIn('sk_join(', program)
        self.assertNotIn('sk_binary_records(', program)
        run = subprocess.run([self.build(src, '#define HEAP_LIMIT 16000000\n' + METER)],
                             capture_output=True, timeout=30)
        n, m = 131072, 32768
        expected = [n + (n - 1) * m, n + (n - 1) * m, n + n * m, 2 * n + (n - 1) * m,
                    4 * n + 3 * m, (n + 1) * m]
        self.assertEqual((run.returncode, run.stdout), (0, ''.join(f'{v}\n' for v in expected).encode()), run.stderr)
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_join_length_preserves_errors_effects_and_mutable_array_access(self):
        program = r'''
            import std.binary;
            func source() -> String { print("input"); return copy_text("a:b:"); }
            func separator(rows: Array<String>) -> String {
                print("sep");
                push(rows, "桃");
                return copy_text("🔔");
            }
            func main() {
                let rows = ["a", "bc"];
                let joined = join(rows, separator(rows));
                print(len(joined));
                print(len(rows));
                let fields = split(source(), ":");
                print(len(join(fields, separator(rows))));
                print(len(join(words(" \t"), separator(rows))));
                print(len(join(split("", ","), ",")));
                print(len(std.binary.join([], encode_utf8("x"))));
                print(len(std.binary.join(std.binary.records(encode_utf8(""), 4294967296), encode_utf8("x"))));
                print(len(join(split(source(), ""), separator(rows))));
            }
        '''
        run = subprocess.run([self.build(program)], capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout), (70, b'sep\n14\n3\ninput\nsep\n10\nsep\n0\n0\n0\n0\ninput\n'))
        self.assertIn(b'empty separator', run.stderr)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasm32_join_size_checks_before_narrowing(self):
        program = r'''
            func main() {
                var sep = "";
                for i in 0..65536 { sep = sep + ","; }
                print(len(join(split(slice(sep, 0, 65535), ","), sep)));
                print(len(join(split(sep, ","), sep)));
            }
        '''
        wasm = build_executable(self.unit(program), self.root / 'length.wasm', 'wasm32-wasi')
        run = subprocess.run(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (70, b'4294901760\n'), run.stderr)
        self.assertIn(b'String is too long', run.stderr)

    def test_field_views_and_replacements_match_nonoverlapping_python_bytes(self):
        code = r'''
            func main() {
                let sep = arg_at(0);
                let other = arg_at(1);
                let data = decode_utf8(read_stdin_bytes());
                let s = slice(data, 1, len(data) - 1);
                print(len(split(s, sep)));
                print(len(join(split(s, sep), other)));
                print(replace(s, sep, other));
                print(join(split(s, sep), other));
                for part in split(s, sep) { print(len(part)); }
                let a = split(copy_text(s), copy_text(sep));
                var alias = a;
                push(alias, copy_text("tail"));
                print(join(a, other));
                print(pop(alias));
                print(join(a, other));
                clear(alias);
                print(len(a));
            }
        '''
        rng = random.Random(257)
        samples = [('', ',', ''), (',,,,', ',', '🐝'), ('aaaaaa', 'aaa', 'aa'), ('abc', 'b', 'b'),
                   ('xy' * 7000 + 'x', 'xy' * 50 + 'x', '|'), ('a' * 32768, 'a' * 193 + 'b', 'fail'),
                   ('a' * 4099 + 'b', 'a' * 512 + 'b', ''), ('🐝🐝ab🐝🐝', '🐝', '🌲')]
        for n in (*range(33), 63, 64, 65, 127, 128, 255, 1023, 2047, 2048, 2049):
            samples.append(('z' * n + ',,' + 'ž,東京,' * (n % 21), ',', ('#', '', '🐝')[n % 3]))
            sep = rng.choice([',', 'z', '🐝', 'az', 'a' * 32, 'a' * 33, 'ab' * 55])
            parts = [rng.choice([',', 'a', 'é', '🐝', 'z', '\r\n', '\t', '東京', sep]) for _ in range(n % 173)]
            samples.append((''.join(parts), sep, rng.choice(['|', '', '🐝', sep, '++'])))

        def verify(command, cases):
            for s, sep, other in cases:
                raw, old, new = s.encode(), sep.encode(), other.encode()
                parts = raw.split(old)
                result = raw.replace(old, new)
                out = [str(len(parts)).encode(), str(len(result)).encode(), result, result]
                out.extend(str(len(x)).encode() for x in parts)
                out.extend([new.join([*parts, b'tail']), b'tail', result, b'0'])
                run = subprocess.run([*command, sep, other], input=b'!' + raw + b'!', capture_output=True, timeout=25)
                self.assertEqual(run.returncode, 0, (s[:50], sep, other, run.stderr))
                self.assertEqual(run.stdout, b'\n'.join(out) + b'\n', (s[:50], sep, other))
                if len(command) == 1:
                    self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')
                else:
                    self.assertEqual(run.stderr, b'')

        for features in ('', '#define SK_FS_SCALAR 1\n#define SK_NO_LINE_BATCH 1\n'):
            verify([self.build(code, features + METER)], samples)
        if shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'):
            wasm = build_executable(self.unit(code), self.root / 'fields.wasm', 'wasm32-wasi')
            verify(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], samples[:8] + samples[-6:])

    def test_saved_arrays_allocate_once_per_backing_store(self):
        program = r'''
            import std.binary;
            func main() {
                let s = decode_utf8(read_stdin_bytes());
                let a = lines(s);
                let b = words(s);
                var c = split(s, "\n");
                let d = std.binary.records(encode_utf8(s), 2);
                print(len(a)); print(len(b)); print(len(c)); print(len(d));
                print(a[4096]); print(b[4096]); print(c[4097]); print(len(d[4096]));
                var alias = b;
                alias[0] = copy_text("changed");
                print(b[0]);
                clear(c); push(c, "first"); print(pop(c));
                print(len(c));
            }
        '''
        totals = (HERE.parent / 'benchmarks' / 'buffers' / 'totals.h').read_text('ascii')
        exe = self.build(program, METER + totals + '\n')
        run = subprocess.run([exe], input=b'z\n' * 4097, capture_output=True, timeout=25)
        self.assertEqual((run.returncode, run.stdout), (0, b'4097\n4097\n4098\n4097\nz\nz\n\n2\nchanged\nfirst\n0\n'), run.stderr)
        m = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', run.stderr)
        self.assertIsNotNone(m, run.stderr)
        # One handle and one payload per array, plus input and the changed string.
        self.assertLessEqual(int(m[1]), 17, run.stderr)
        self.assertLess(int(m[2]), 490000, run.stderr)

    def test_join_measurement_in_returns_assignments_shadowed_and_deferred_code(self):
        code = r'''
            func roll(s: String) -> Int {
                let rows = lines(s);
                let joined = join(rows, "==");
                return len(joined);
            }
            func main() {
                var n = 0;
                let pieces = split("a,bc,", ",");
                n = len(join(pieces, "|"));
                print(n);
                { let text = join(words("a  b"), ":"); eprint(str(len(text))); }
                { let text = join(lines("a\nb\nc"), "=="); print(len(text)); }
                print(roll("a\nb\n"));
                let old = lines("ok\n");
                var saved = old;
                push(saved, "x");
                print(len(join(old, ",")));
                defer print(len(join(split("a..b", "."), "==")));
                defer lines("a\nb");
                defer words("a b");
                defer split("a,b", ",");
            }
        '''
        run = subprocess.run([self.build(code)], capture_output=True, timeout=25)
        self.assertEqual((run.returncode, run.stdout), (0, b'5\n7\n4\n4\n6\n'), run.stderr)
        self.assertRegex(run.stderr, rb'^3\nheap peak=\d+ live=0\s*$')

    def test_wasm32_expanding_replace_size_is_checked(self):
        if not (shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node')):
            self.skipTest('WASI')
        code = r'''
            func main() {
                var t = "";
                for i in 0..65536 { t = t + ":"; }
                print(len(replace(t, ":", t)));
            }
        '''
        wasm = build_executable(self.unit(code), self.root / 'expand.wasm', 'wasm32-wasi')
        run = subprocess.run(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (70, b''), run.stderr)
        self.assertIn(b'String is too long', run.stderr)

    def test_materialized_aliases_and_separator_callbacks_remain_live(self):
        program = '''
            func sep() -> String {
                var z = "";
                for i in 0..20000 { z = z + "="; }
                return slice(z, 33, 34);
            }
            func main() {
                let a = split("a/b/c", "/");
                var alias = a;
                push(alias, "d");
                print(join(a, "+"));
                print(join(words(copy_text("a b c")), sep()));
                print(join(split(copy_text("aa/bb/"), copy_text("/")), sep()));
                var input = "one/two/three/";
                var saved: Array<String> = [];
                for name in split(copy_text(input), copy_text("/")) {
                    push(saved, name);
                    input = "other";
                    if len(saved) == 3 { break; }
                }
                print(join(saved, "!"));
            }
        '''
        run = subprocess.run([self.build(program)], capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, b'a+b+c+d\na=b=c\naa=bb=\none!two!three\n')

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi(self):
        wasm = build_executable(self.unit(PROGRAM), self.root / 'groups.wasm', 'wasm32-wasi')
        data = 'a 🐝 🐝\r\naaaa\r🐝\n界\t'.encode() * 120
        run = subprocess.run(['node', '--no-warnings', HERE / 'wasi.cjs', wasm], input=data,
                             capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, expected(data), b''))
