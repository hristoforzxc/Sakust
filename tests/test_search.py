"""Compare streamed literal matches and file rewrites with Python's bytes operations."""

from itertools import product
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/replace_file.sak'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))


class SearchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust search ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.src = self.root / 'вход 🐈'
        self.dst = self.root / 'результат'
        self.exe = self.root / 'app.exe'

    def build(self, source=None, *, stress=False):
        path = APP
        if source:
            path = self.root / 'probe.sak'
            path.write_text(source, 'utf-8')
        try:
            program = compile_source_file(path)
        except CompileError as e:
            self.fail(e.format())
        if stress:
            c = self.root / 'probe.c'
            c.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), 'ascii')
            program.link(c, self.exe, 'native', ())
        else:
            build_executable(program, self.exe)

    def invoke(self, *args, data=b'', code=0, error=b''):
        p = subprocess.run([self.exe, *args], cwd=self.root, input=data, capture_output=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (code, error), p.stderr)
        if code:
            self.assertEqual(p.stdout, b'')
        return p.stdout

    def test_match_offsets_across_byte_splits_and_reused_output(self):
        self.build('''
            import std.search; import std.result;
            func scan(data: Bytes, p: std.search.Pattern, size: Int, overlap: Bool) {
                var state = std.search.start(p, overlap);
                var hits = [999];
                var result: Array<String> = [];
                var pos = 0;
                while pos < len(data) {
                    let end = min(pos + size, len(data));
                    state = std.search.feed(state, slice(data, pos, end), hits);
                    for n in hits { push(result, str(n)); }
                    assert(std.search.position(state) == end, "offset");
                    state = std.search.feed(state, encode_utf8(""), hits);
                    assert(len(hits) == 0, "stale hits");
                    pos = end;
                }
                print(join(result, ","));
            }
            func main() {
                for row in lines(read_stdin()) {
                    let fields = split(row, "|");
                    let data = encode_utf8(fields[0]);
                    print(std.search.find(fields[0], fields[1]));
                    print(std.search.contains(fields[0], fields[1]));
                    match std.search.compile(encode_utf8(fields[1])) {
                        Err(e) { print(e); }
                        Ok(p) {
                            print(std.search.first(p, data));
                            for size in 1..(len(data) + 2) {
                                scan(data, p, size, true);
                                scan(data, p, size, false);
                            }
                        }
                    }
                }
            }
        ''')

        def strings(n):
            return [''.join(chars) for k in range(n + 1) for chars in product('ab', repeat=k)]

        rows = list(product(strings(6), strings(4)))
        rows += [('😀🐈😀🐈😀', '😀🐈😀'), ('чaй чай', 'чай'), ('е\u0308ж', 'ёж'),
                 ('abacababcabababacaba', 'ababacaba'), ('a.b', '.')]
        expected = []
        for text, pattern in rows:
            data, needle = text.encode(), pattern.encode()
            expected += [str(data.find(needle)), str(needle in data).lower()]
            if not needle:
                expected.append('empty search pattern')
                continue
            expected.append(str(data.find(needle)))
            matches = []
            for step in [1, len(needle)]:
                pos, offsets = 0, []
                while (hit := data.find(needle, pos)) != -1:
                    offsets.append(str(hit))
                    pos = hit + step
                matches.append(','.join(offsets))
            expected.extend(matches * (len(data) + 1))
        stdin = ''.join(f'{s}|{p}\n' for s, p in rows).encode()
        self.assertEqual(self.invoke(data=stdin).decode().splitlines(), expected)

    def test_find_bytes_at_offsets_matches_python_on_binary_and_repetitions(self):
        self.build("""
            import std.search;
            func main() {
                let all = read_stdin_bytes();
                var pos = 0;
                while pos < len(all) {
                    let n = byte_at(all, pos) * 256 + byte_at(all, pos + 1);
                    let m = byte_at(all, pos + 2) * 256 + byte_at(all, pos + 3);
                    let offset = byte_at(all, pos + 4) - 1;
                    pos = pos + 5;
                    let hay = slice(all, pos, pos + n);
                    pos = pos + n;
                    let needle = slice(all, pos, pos + m);
                    pos = pos + m;
                    print(std.search.find_bytes(hay, needle, offset));
                }
                assert(std.search.find_bytes(all, all, 4294967296) == -1, "large start");
                assert(std.search.find_bytes(all, all, -1) == -1, "negative start");
            }
        """, stress=True)
        rng = random.Random(1207)
        wire = bytearray()
        expected = []

        def add(data, needle, start):
            wire.extend(len(data).to_bytes(2, 'big') + len(needle).to_bytes(2, 'big') + bytes([start + 1]))
            wire.extend(data + needle)
            expected.append(-1 if start < 0 else data.find(needle, start))

        # All offsets when there are fewer than 16 candidates, even if the
        # data fills both overlapping vector loads. Include false end pairs.
        for n in range(2, 33):
            needle = b'a' + b'X' * (n - 2) + b'b'
            for count in range(1, 17):
                for at in range(count):
                    add(b'@' + b'a' * at + needle + b'b' * (count - at - 1), needle, 1)
                add(b'a' * count + b'b' * (n - 1), needle, 0)
                # Zero-filled SIMD lanes must never allow a candidate
                # beyond the view. Test both ends and each internal byte.
                binary = b'\x00' + b'\xff' * (n - 2) + b'\x00'
                add(b'\x00' * (count - 1) + binary, binary, 0)
                add(binary[:-1] + b'\xff' * count, binary, 0)
                if 8 <= n <= 16:
                    for j in range(1, n - 1):
                        add(binary[:j] + b'\x01' + binary[j + 1:] + b'\0' * (count - 1), binary, 0)
        for n in (0, 1, 2, 3, 7, 15, 16, 17, 31, 32, 33, 34, 63, 64, 65, 100, 257):
            for k in range(90):
                pattern = rng.choice([b'a', b'ab', b'aba', b'\0\xff', rng.randbytes(13)])
                needle = (pattern * (n + 1))[:n]
                prefix = (pattern * 130)[:k]
                if k % 3:
                    needle = needle[:n // 2] + b'\xf7' + needle[n // 2 + 1:]
                add(prefix + needle + prefix, needle, k % 41 - 1)
                add(prefix + needle, needle, 0)
                add(prefix + needle, needle + b'x', 0)
        for _ in range(6000):
            alphabet = rng.choice((2, 3, 9, 256))
            hay = bytes(rng.randrange(alphabet) for _ in range(rng.randrange(500)))
            start = rng.randrange(-1, 95)
            offset = rng.randrange(len(hay) + 1)
            needle = hay[offset:offset + rng.randrange(180)]
            add(hay, needle, start)
            add(hay, needle + b'\x01', start)
        add(b'a' * 65000, b'a' * 32000 + b'b', 0)
        add(b'ab' * 32000 + b'abc', b'ab' * 10000 + b'abc', 1)
        self.assertEqual([int(line) for line in self.invoke(data=wire).splitlines()], expected)

    def test_cursor_branches_and_compiled_binary_pattern_survive_collection(self):
        self.build('''
            import std.search; import std.result;
            func main() {
                match std.search.compile(slice(read_stdin_bytes(), 1, 4)) {
                    Err(e) { assert(false, e); }
                    Ok(p) {
                        var hits: Array<Int> = [];
                        let start = std.search.start(p, true);
                        let saved = std.search.feed(start, bytes_from([7,0,255]), hits);
                        let left = std.search.feed(saved, bytes_from([0,255,0]), hits);
                        assert(len(hits) == 2 && hits[0] == 1 && hits[1] == 3, "left branch");
                        let right = std.search.feed(saved, bytes_from([1]), hits);
                        assert(len(hits) == 0, "right branch");
                        for c in [start, saved, left, right] {
                            print(str(std.search.position(c)) + ":" + str(std.search.pending(c)));
                        }
                    }
                }
            }
        ''', stress=True)
        self.assertEqual(self.invoke(data=b'X\x00\xff\x00!'), b'0:0\n3:2\n6:1\n4:0\n')

    def test_byte_search_respects_slice_and_start_in_workers(self):
        self.build('''
            import std.search;
            func find(data: Bytes) -> Array<Int> {
                var positions: Array<Int> = [];
                for n in [-1, 0, 1, 2, 3, 4, 5, 9223372036854775807] {
                    push(positions, std.search.byte(data, 255, n));
                }
                for b in [-1, 0, 256, 511] {
                    push(positions, std.search.byte(data, b, 0));
                }
                return positions;
            }
            func main() {
                let data = slice(read_stdin_bytes(), 1, 5);
                for row in parallel_map([data, encode_utf8("")], 2, find) {
                    for n in row { print(n); }
                }
            }
        ''', stress=True)
        out = self.invoke(data=b'\xff\xff\x00\xff!\xff')
        self.assertEqual(out, b'-1\n0\n2\n2\n-1\n-1\n-1\n-1\n-1\n1\n-1\n-1\n' + b'-1\n' * 12)

    def test_long_mismatch_after_split_prefix_keeps_the_next_match(self):
        self.build('''
            import std.search; import std.result;
            func main() {
                match std.search.compile(encode_utf8("aba")) {
                    Err(e) { assert(false, e); }
                    Ok(p) {
                        var hits = [99];
                        let saved = std.search.feed(std.search.start(p, true), encode_utf8("ab"), hits);
                        let bytes = read_stdin_bytes();
                        print(std.search.first(p, bytes));
                        let end = std.search.feed(saved, bytes, hits);
                        print(std.search.position(end));
                        print(std.search.pending(end));
                        for n in hits { print(n); }
                    }
                }
            }
        ''', stress=True)
        self.assertEqual(self.invoke(data=b'\xff' * 8192 + b'ababa' + b'\x00' * 65536),
                         b'8192\n73735\n0\n8194\n8196\n')
        self.assertEqual(self.invoke(data=b'a' + b'\xff' * 32767 + b'ab'), b'-1\n32772\n2\n0\n')

    def test_in_place_matches_python_including_split_scalars_overlap_and_final_prefix(self):
        self.build()
        cases = [(b'', 'n', ''), (b'aaaaa', 'aa', 'aaa'), (b'abcabc', 'abc', ''),
                 (b'\xef\xbb\xbf\x00\xffa\r\n\r\n', '\r\n', '\n'),
                 (b'a' * 65537, 'a', 'z'), (b'yababa', 'aba', 'aba')]
        for old in ['🐈чай', 'aaaaab', 'ababac', 'a.b']:
            needle = old.encode()
            for split in range(1, len(needle)):
                data = b'\xff' * (16384 - split) + needle * 3 + b'\0' + needle[:-1]
                cases.append((data, old, '☕'))
        rng = random.Random(391)
        for _ in range(10):
            cases.append((rng.randbytes(16380) + bytes(rng.choices(b'ab', k=50000)), 'abab', 'baa'))
        for data, old, new in cases:
            with self.subTest(pattern=old, size=len(data)):
                self.src.write_bytes(data)
                want = data.replace(old.encode(), new.encode())
                out = self.invoke(self.src, self.src, old, new, str(len(want)))
                self.assertEqual(out, b'%d\n' % data.count(old.encode()))
                self.assertTrue(self.src.read_bytes() == want)

    def test_binary_rewrite_handles_pattern_larger_than_two_blocks_and_fallback(self):
        self.build('''
            import std.rewrite; import std.result;
            func main() {
                match std.rewrite.file("src", "out", read_bytes("needle"), bytes_from([0,255]), 1000000) {
                    Ok(n) { print(n); }
                    Err(e) { assert(false, e); }
                }
            }
        ''')
        needle = b'\xff\x00' * 21000 + b'!'
        (self.root / 'needle').write_bytes(needle)
        for data in [needle[:-1], needle * 2, b'\xff\x00' * 50000 + b'!' + needle[:-1],
                     needle[:-3] + b'?' + needle + b'\xff', needle[:-1] + b'\xff\xff\x00']:
            (self.root / 'src').write_bytes(data)
            self.assertEqual(self.invoke(), b'%d\n' % data.count(needle))
            self.assertTrue((self.root / 'out').read_bytes() == data.replace(needle, b'\0\xff'))

    def test_failed_budget_open_and_rename_preserve_files_and_remove_scratch(self):
        self.build(stress=True)
        self.dst.write_bytes(b'old report')
        folder = self.root / 'folder'
        folder.mkdir()
        before = set(self.root.iterdir())
        for tail in [b'aba', b'ab', b'q']:
            data = b'x' * 100000 + tail
            self.src.write_bytes(data)
            for target in [self.src, self.dst]:
                self.invoke(self.src, target, 'aba', 'чай', '100000', code=1, error=b'output limit exceeded\n')
                self.assertTrue(self.src.read_bytes() == data)
                self.assertEqual(self.dst.read_bytes(), b'old report')
        self.invoke('absent', self.dst, 'a', 'b', '10', code=1, error=b'could not open file for reading\n')
        self.invoke(self.src, 'absent/file', 'a', 'b', '10', code=1,
                    error=b'could not create temporary file beside destination\n')
        self.invoke(self.src, folder, 'a', 'b', '200000', code=1, error=b'could not replace destination file\n')
        for args in [[], ['', 'x', '1'], ['a', '', '-1'], ['a', 'b', '9223372036854775808']]:
            self.invoke(self.src, self.dst, *args, code=2, error=b'usage: replace_file INPUT OUTPUT OLD NEW MAX_BYTES\n')
        self.assertEqual(set(self.root.iterdir()), before | {self.src})
        self.assertEqual(self.dst.read_bytes(), b'old report')
        self.assertTrue(folder.is_dir())

    def test_invalid_parameters_do_not_require_existing_files_and_empty_result_fits_zero(self):
        self.build('''
            import std.rewrite; import std.result;
            func change(old: String, limit: Int) {
                match std.rewrite.file("src", "out", encode_utf8(old), encode_utf8(""), limit) {
                    Ok(n) { print(n); }
                    Err(e) { print(e); }
                }
            }
            func main() {
                change("x", -1);
                change("", 0);
                change("x", 0);
            }
        ''')
        bad = b'negative output limit\nempty search pattern\n'
        self.assertEqual(self.invoke(), bad + b'could not open file for reading\n')
        self.assertFalse((self.root / 'out').exists())
        (self.root / 'src').write_bytes(b'xxx')
        self.assertEqual(self.invoke(), bad + b'3\n')
        self.assertEqual((self.root / 'out').read_bytes(), b'')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_offset_above_32_bits_cannot_wrap_to_the_first_byte(self):
        source = self.root / 'wide.sak'
        source.write_text('''import std.search;
            func main() {
                let data = bytes_from([255, 0, 255]);
                for offset in [0, 1, 2, 3, 4294967296, 4294967297, 9223372036854775807] {
                    print(std.search.byte(data, 255, offset));
                }
            }''', 'utf-8')
        wasm = build_executable(compile_source_file(source), self.root / 'wide.wasm', 'wasm32-wasi')
        p = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], cwd=self.root,
                           capture_output=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'0\n2\n2\n-1\n-1\n-1\n-1\n', b''))

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_rewrite_in_preopened_directory(self):
        wasm = build_executable(compile_source_file(APP), self.root / 'app.wasm', 'wasm32-wasi')
        path = self.root / 'src'
        data = b'\x00' * 16383 + '猫猫'.encode() + b'\xff'
        path.write_bytes(data)
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/src', '/data/src', '猫', 'tea']
        for limit, code in [('16389', 1), ('16390', 0)]:
            p = subprocess.run([*cmd, limit], cwd=self.root, capture_output=True, timeout=20)
            self.assertEqual((p.returncode, p.stdout), (code, b'' if code else b'2\n'), p.stderr)
            self.assertTrue(path.read_bytes() == (data if code else data.replace('猫'.encode(), b'tea')))
