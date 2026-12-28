"""Exercise streaming handles and file publication across actual process exits."""

import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))


COPY = '''
import std.fs;

func copy(path: String, writer: std.fs.Writer) -> String {
    let opened = std.fs.open(path);
    if !opened.ok { return opened.error; }
    defer std.fs.close(opened.value);
    while true {
        let part = std.fs.read(opened.value, 32768);
        if !part.ok { return part.error; }
        if part.done { break; }
        assert(len(part.value) > 0 && len(part.value) <= 32768, "invalid chunk");
        let status = std.fs.write(writer, part.value);
        if !status.ok { return status.error; }
    }
    return "";
}

func main() -> Int {
    let staged = std.fs.stage(arg_at(1));
    if !staged.ok { eprint(staged.error); return 1; }
    defer std.fs.discard(staged.value);
    let issue = copy(arg_at(0), staged.value);
    if issue != "" { eprint(issue); return 1; }
    let committed = std.fs.commit(staged.value);
    if !committed.ok { eprint(committed.error); return 1; }
    return 0;
}
'''


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust files ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'main.sak'
        self.exe = self.root / 'app.exe'

    def compile(self, text):
        self.src.write_text(text, encoding='utf-8')
        return compile_source_file(self.src)

    def build(self, text, *, meter=False):
        try:
            program = self.compile(text)
        except CompileError as e:
            self.fail(e.format())
        # The meter includes stdio.h before the generated translation unit.
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        if meter:
            flags += (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii') + '\n'
        c = self.root / 'test.c'
        c.write_text(flags + program.emit_c(), encoding='ascii')
        program.link(c, self.exe, 'native', ())

    def invoke(self, *args, data=b'', code=0):
        r = subprocess.run([self.exe, *args], cwd=self.root, input=data, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, code, (r.stdout, r.stderr))
        return r

    def test_large_binary_copy_uses_bounded_heap_and_keeps_bytes_in_place(self):
        self.build(COPY, meter=True)
        src = self.root / 'копия 1.bin'
        dest = self.root / 'итог 🍵.bin'
        data = bytes(range(256)) * 32768 + b'\xff\x00\x1a\r\n'
        src.write_bytes(data)
        dest.write_bytes(b'previous')
        for source, target in ((src, dest), (src, src)):
            r = self.invoke(source, target)
            self.assertEqual(r.stdout, b'')
            self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')
            self.assertTrue(target.read_bytes() == data)
        src.write_bytes(b'')
        self.invoke(src, dest)
        self.assertEqual(dest.read_bytes(), b'')

    def test_independent_cr_cursors_invalid_utf8_limits_and_binary_tail(self):
        self.build('''
            import std.fs;
            func main() {
                let a = std.fs.open(slice("!a!", 1, 2)).value;
                let b = std.fs.open("b").value;
                defer std.fs.close(a);
                defer std.fs.close(b);
                assert(!std.fs.read(a, 0).ok && !std.fs.read(a, 16777217).ok, "chunk limits");
                assert(!std.fs.line(a, -1).ok && !std.fs.line(a, 16777217).ok, "line limits");
                print(std.fs.line(a, 1).value);
                print(try_read_line().value);
                print(std.fs.line(b, 0).value);
                let long = std.fs.line(a, 2);
                assert(!long.ok && !long.done && long.error != "", "long record");
                print(std.fs.line(b, 4).value);
                print(try_read_line().value);
                assert(!std.fs.line(a, 10).ok, "malformed UTF-8");
                assert(!std.fs.line(a, 10).ok, "NUL");
                let saved = std.fs.line(a, 4);
                assert(saved.ok && !saved.done, "UTF-8 boundary");
                let raw = std.fs.read(a, 2);
                assert(raw.ok && !raw.done && raw.value == bytes_from([0,255]), "binary after CRLF");
                assert(std.fs.read(a, 10).done && std.fs.line(a, 0).done, "EOF");
                print(saved.value);
                print(std.fs.line(b, 9).value);
                assert(std.fs.line(b, 9).done, "final record");
            }
        ''')
        (self.root / 'a').write_bytes(b'A\r\n' + b'y' * 3000000 + b'\r\n\xff\n\x00\r' + 'ёж'.encode() + b'\r\n\0\xff')
        (self.root / 'b').write_bytes(b'\nB\rend')
        r = self.invoke(data=b'stdin\r\nnext\n')
        self.assertEqual((r.stdout, r.stderr), ('A\nstdin\n\nB\nnext\nёж\nend\n'.encode(), b''))

    def test_commit_new_preserves_existing_destination_and_consumes_both_writers(self):
        self.build('''
            import std.fs;
            func main() {
                let a = std.fs.stage("new.txt");
                let b = std.fs.stage("new.txt");
                assert(a.ok && b.ok, "stage");
                assert(std.fs.text(a.value, "winner").ok && std.fs.text(b.value, "late").ok, "write");
                let first = std.fs.commit_new(a.value);
                assert(first.ok && !std.fs.commit_new(b.value).ok, first.error);
                assert(!std.fs.commit(b.value).ok && !std.fs.discard(a.value).ok, "stale");
                let old = std.fs.stage("old.txt").value;
                assert(std.fs.text(old, "overwrite").ok, "text");
                assert(!std.fs.commit_new(old).ok, "file already exists");
                print(read_text("new.txt"));
                print(read_text("old.txt"));
            }
        ''')
        (self.root / 'old.txt').write_bytes(b'original')
        before = set(self.root.iterdir())
        self.assertEqual(self.invoke().stdout, b'winner\noriginal\n')
        self.assertEqual(set(self.root.iterdir()) - before, {self.root / 'new.txt'})

    def test_old_contents_until_commit_and_stale_copies_cannot_publish(self):
        self.build('''
            import std.fs;
            func main() {
                let path = slice("!report!", 1, 7);
                let a = std.fs.stage(path).value;
                let alias = a;
                assert(std.fs.text(a, "first").ok, "write");
                assert(std.fs.write(a, bytes_from([0, 255])).ok, "binary");
                assert(read_text(path) == "old", "published early");
                let b = std.fs.stage(path).value;
                assert(std.fs.text(b, "second").ok, "write b");
                assert(std.fs.commit(alias).ok, "commit first");
                assert(!std.fs.text(a, "late").ok && !std.fs.commit(a).ok, "stale writer");
                assert(read_bytes(path) == encode_utf8("first") + bytes_from([0, 255]), "first snapshot");
                assert(std.fs.discard(b).ok && !std.fs.commit(b).ok, "discard");
                let r = std.fs.open(path).value;
                let other = r;
                let part = std.fs.read(r, 5);
                assert(std.fs.close(other).ok, "close");
                let fresh = std.fs.open(path).value;
                assert(!std.fs.read(r, 1).ok && !std.fs.close(r).ok && !std.fs.line(r, 1).ok, "stale reader");
                assert(std.fs.read(fresh, 5).value == part.value, "cursor");
                assert(std.fs.close(fresh).ok, "close fresh");
                print(decode_utf8(part.value));
            }
        ''')
        dest = self.root / 'report'
        dest.write_text('old')
        before = set(self.root.iterdir())
        r = self.invoke()
        self.assertEqual((r.stdout, r.stderr), (b'first\n', b''))
        self.assertEqual(dest.read_bytes(), b'first\0\xff')
        self.assertEqual(set(self.root.iterdir()), before)

    def test_held_reader_keeps_snapshot_or_blocks_replacement(self):
        self.build('''
            import std.fs;
            func main() {
                let initial = std.fs.replace_text("report", "old");
                assert(initial.ok, initial.error);
                let r = std.fs.open("report").value;
                let next = std.fs.replace_text("report", "new");
                print(next.ok);
                print(read_text("report"));
                print(std.fs.line(r, 3).value);
                assert(std.fs.close(r).ok, "reader close");
                let binary = std.fs.replace_bytes("report", bytes_from([0,255]));
                assert(binary.ok, binary.error);
            }
        ''')
        before = set(self.root.iterdir())
        r = self.invoke()
        expected = b'false\nold\nold\n' if os.name == 'nt' else b'true\nnew\nold\n'
        self.assertEqual((r.stdout, r.stderr), (expected, b''))
        target = self.root / 'report'
        self.assertEqual(target.read_bytes(), b'\x00\xff')
        self.assertEqual(set(self.root.iterdir()), before | {target})

    def test_failed_publication_and_normal_exit_remove_scratch_files(self):
        self.build('''
            import std.fs;
            func main() {
                assert(!std.fs.open("").ok && !std.fs.stage("").ok, "empty");
                assert(!std.fs.open("missing").ok && !std.fs.stage("missing/file").ok, "path");
                let blocked = std.fs.stage("folder");
                if blocked.ok {
                    assert(std.fs.text(blocked.value, "replace directory").ok, "staging");
                    assert(!std.fs.commit(blocked.value).ok, "replaced directory");
                    assert(!std.fs.write(blocked.value, encode_utf8("late")).ok, "failed writer still live");
                }
                let writer = std.fs.stage("old");
                assert(writer.ok && std.fs.text(writer.value, "incomplete").ok, "pending");
            }
        ''')
        (self.root / 'folder').mkdir()
        dest = self.root / 'old'
        dest.write_bytes(b'original')
        before = set(self.root.iterdir())
        self.assertEqual(self.invoke().stderr, b'')
        self.assertTrue((self.root / 'folder').is_dir())
        self.assertEqual(dest.read_bytes(), b'original')
        self.assertEqual(set(self.root.iterdir()), before)

    def test_abrupt_exit_after_writing_does_not_replace_the_destination(self):
        program = self.compile(r'''
            import std.fs;
            extern func stop_now();
            func main() {
                let w = std.fs.stage("report");
                assert(w.ok, w.error);
                defer std.fs.discard(w.value);
                for i in 0..4096 {
                    let s = std.fs.text(w.value, "unpublished data\n");
                    assert(s.ok, s.error);
                }
                stop_now();
                assert(std.fs.commit(w.value).ok, "commit");
            }
        ''')
        adapter = self.root / 'stop.c'
        adapter.write_text('#include <stdlib.h>\nvoid sakust_ffi_stop_now(void) { _Exit(42); }\n')
        build_executable(program, self.exe, link_c=(adapter,))
        target = self.root / 'report'
        target.write_bytes(b'last published report')
        before = set(self.root.iterdir())
        self.assertEqual(self.invoke(code=42).stderr, b'')
        self.assertEqual(target.read_bytes(), b'last published report')
        scratch, = set(self.root.iterdir()) - before
        self.assertTrue(scratch.read_bytes().startswith(b'unpublished data'))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux file size limits')
    def test_short_write_and_flush_failure_cannot_publish(self):
        self.build('''
            import std.fs;
            func main() {
                let w = std.fs.stage("report");
                assert(w.ok, w.error);
                let written = std.fs.write(w.value, read_stdin_bytes());
                if !written.ok { assert(!std.fs.text(w.value, "retry").ok, "failed writer reused"); }
                let finished = std.fs.commit(w.value);
                assert(!finished.ok && finished.error != "", "published partial file");
                assert(!std.fs.commit(w.value).ok, "writer survived failed commit");
            }
        ''')
        target = self.root / 'report'
        target.write_bytes(b'original')
        before = set(self.root.iterdir())
        script = '''import os, resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (256, 256))
os.execv(sys.argv[1], sys.argv[1:])'''
        for size in (512, 131072):
            with self.subTest(size=size):
                r = subprocess.run([sys.executable, '-c', script, self.exe], cwd=self.root,
                                   input=b'x' * size, capture_output=True, timeout=15)
                self.assertEqual((r.returncode, r.stderr), (0, b''))
                self.assertEqual(target.read_bytes(), b'original')
                self.assertEqual(set(self.root.iterdir()), before)

    def test_jsonl_file_replaces_only_complete_results_including_in_place(self):
        source = ROOT / 'examples/jsonl_file.sak'
        build_executable(compile_source_file(source), self.exe)
        src, dest = self.root / 'in.jsonl', self.root / 'отчёт.jsonl'
        dest.write_bytes(b'previous')
        prefix = b'{"a/b":[1.000]}\r\n' * 10000
        src.write_bytes(prefix)
        before = set(self.root.iterdir())
        for tail, kind in [(b'{', b'JSON'), (b'{}', b'pointer'), (b'\xff', b'UTF-8'),
                           (b'x' * 65537, b'limit'), (b'\n', b'JSON')]:
            with self.subTest(kind=kind):
                src.write_bytes(prefix + tail)
                r = self.invoke(src, dest, '/a~1b/0', code=1)
                self.assertIn(b'line 10001:', r.stderr)
                self.assertIn(kind, r.stderr)
                self.assertEqual(r.stdout, b'')
                self.assertEqual(dest.read_bytes(), b'previous')
                self.assertEqual(set(self.root.iterdir()), before)
        src.write_bytes(prefix + '{"a/b":["ёж"]}'.encode())
        self.assertEqual(self.invoke(src, dest, '/a~1b/0').stderr, b'')
        self.assertEqual(dest.read_bytes(), b'1.000\n' * 10000 + '"ёж"\n'.encode())
        src.write_bytes(b' { "x" : true }\r [2, null]')
        self.assertEqual(self.invoke(src, src).stdout, b'')
        self.assertEqual(src.read_bytes(), b'{"x":true}\n[2,null]\n')
        src.write_bytes(b'')
        self.invoke(src, dest)
        self.assertEqual(dest.read_bytes(), b'')
        self.invoke(src, code=2)
        self.invoke('missing', dest, code=1)
        self.assertEqual(set(self.root.iterdir()), before)

    def test_handles_are_distinct_types_and_cannot_cross_worker_boundary(self):
        for code, reason in [
            ('func main(){std.fs.commit(std.fs.open("f").value);}', 'type mismatch'),
            ('func main(){std.fs.line(std.fs.stage("f").value, 8);}', 'type mismatch'),
            ('func job(x: Int) -> std.fs.Reader { return std.fs.open("x").value; }'
             'func main(){parallel_map([1], 1, job);}', 'cannot return std.fs.Reader'),
            ('struct Box { file: std.fs.Reader; } func job(x: Box) -> Int {return 1;}'
             'func main(){parallel_map([Box {file: std.fs.open("x").value}], 1, job);}', 'cannot share'),
            ('func job(w: std.fs.Writer) -> Int {return 1;}'
             'func main(){parallel_map([std.fs.stage("x").value], 1, job);}', 'cannot share'),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(CompileError, reason):
                self.compile('import std.fs; ' + code)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_preopened_directory_copy_and_in_place_replacement(self):
        wasm = build_executable(self.compile(COPY), self.root / 'copy.wasm', 'wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]
        data = bytes(range(256)) * 257
        (self.root / 'src').write_bytes(data)
        for name in ('dest', 'dest', 'src'):
            r = subprocess.run([*cmd, '/data/src', '/data/' + name], cwd=self.root, capture_output=True, timeout=15)
            self.assertEqual((r.returncode, r.stderr), (0, b''))
            self.assertTrue((self.root / name).read_bytes() == data)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_commit_new_under_preopen_does_not_replace_an_existing_file(self):
        wasm = build_executable(self.compile(COPY.replace('std.fs.commit(', 'std.fs.commit_new(')),
                                self.root / 'commit-new.wasm', 'wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/src', '/data/dest']
        path = self.root / 'src'
        path.write_bytes(b'original')
        before = set(self.root.iterdir())
        for code in (0, 1):
            run = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=20)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual((self.root / 'dest').read_bytes(), b'original')
            self.assertEqual(set(self.root.iterdir()) - before, {self.root / 'dest'})
            path.write_bytes(b'changed')

    def test_line_views_across_reads_csv_gc_and_close(self):
        self.build(r"""
            import std.fs;
            import std.csv_stream;
            func main() {
                let f = std.fs.open("mixed").value;
                let saved = std.fs.line(f, 100).value;
                let csv = std.csv_stream.from_file(f);
                var fields: Array<String> = [];
                let row = std.csv_stream.next(csv, fields, 100);
                assert(row.ok && !row.done, row.error);
                assert(fields[0] == "a\r\nb" && fields[1] == "чай", "CSV after line");
                let raw = std.fs.read(f, 2);
                assert(raw.ok && raw.value == bytes_from([0,255]), "binary after CSV");
                var n = 0;
                while n < 32000 {
                    let r = std.fs.line(f, 7);
                    assert(r.ok && !r.done && r.value == "abcdefg", "bad view");
                    n = n + 1;
                }
                let tail = std.fs.read(f, 65536);
                assert(tail.ok && len(tail.value) == 65536, "read across refill");
                assert(std.fs.line(f, 3).value == "end", "line after bulk");
                assert(std.fs.line(f, 0).done && std.fs.close(f).ok, "EOF and close");
                let churn = split("a:b:c", ":");
                assert(saved == "first" && fields[1] == "чай" && len(churn) == 3, "lost owner");
                print(saved);
                write_stdout_bytes(tail.value);
            }
        """, meter=True)
        tail = bytes(range(256)) * 256
        (self.root / 'mixed').write_bytes('first\r\n"a\r\nb",чай\r\n'.encode() + b'\0\xff' +
                                         b'abcdefg\r\n' * 32000 + tail + b'end')
        r = self.invoke()
        self.assertEqual(r.stdout, b'first\n' + tail)
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_recycled_blocks_never_overwrite_escaped_views_or_leak_on_close(self):
        self.build('''
            import std.fs;
            struct Snap { rows: Array<String>; }
            func main() {
                var saved: Array<Snap> = [];
                for pass in 0..2 {
                    let r = std.fs.open("rows").value;
                    var count = 0;
                    while true {
                        let row = std.fs.line(r, 512);
                        assert(row.ok, row.error);
                        if row.done { break; }
                        if count % 8192 == 0 {
                            push(saved, Snap {rows: [slice(row.value, 1, len(row.value))]});
                        }
                        count = count + 1;
                    }
                    assert(count == 40000, "records");
                    assert(std.fs.close(r).ok, "close");
                }
                for snap in saved { print(snap.rows[0]); }
            }
        ''', meter=True)
        rows = [str(i).encode() + b'-' + bytes([65 + i % 26]) * (105 + i % 34) for i in range(40000)]
        (self.root / 'rows').write_bytes(b''.join(b'!' + row + b'\r\n' for row in rows))
        r = self.invoke()
        self.assertEqual(r.stdout.splitlines(), rows[::8192] * 2)
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_split_scalars_crlf_limit_and_recovery_at_block_edges(self):
        self.build("""
            import std.fs;
            func main() {
                let f = std.fs.open("data").value;
                let first = std.fs.line(f, parse_int(arg_at(0)));
                assert(first.ok && !first.done, first.error);
                assert(!std.fs.line(f, 1).ok, "did not discard huge line");
                let two = std.fs.line(f, 0);
                assert(two.ok && !two.done && two.value == "", "empty after CR");
                let nul = std.fs.line(f, 80000);
                assert(!nul.ok && nul.error == "input line contains a NUL byte", "NUL");
                let bad = std.fs.line(f, 80000);
                assert(!bad.ok && bad.error == "input line is not valid UTF-8", "invalid scalar");
                assert(std.fs.line(f, 0).error == "line exceeds byte limit", "zero limit");
                assert(std.fs.line(f, 2).value == "ok", "recover");
                assert(std.fs.line(f, 0).done, "EOF");
                assert(std.fs.close(f).ok, "close");
                print(first.value);
            }
        """, meter=True)
        for n in [4096, 8192, 16384, 32768, 65536]:
            for offset in range(-5, 2):
                with self.subTest(n=n, offset=offset):
                    first = b'x' * (n + offset) + '🍵'.encode()
                    (self.root / 'data').write_bytes(first + b'\r\n' + b'y' * 160000 + b'\r\r\n' +
                                                    b'\xff' + b'z' * 70000 + b'\x00\n' +
                                                    b'w' * 65534 + b'\xf0\x9f\x90\n!\rok')
                    r = self.invoke(str(len(first)))
                    self.assertEqual(r.stdout, first + b'\n')
                    self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_regular_file_reading_does_not_allocate_per_line(self):
        app = self.compile("""
            import std.fs;
            func main() {
                let f = std.fs.open("rows").value;
                var count = 0;
                while true {
                    let line = std.fs.line(f, 50);
                    assert(line.ok, line.error);
                    if line.done { break; }
                    assert(line.value == "12345", "contents");
                    count = count + 1;
                }
                assert(std.fs.close(f).ok, "close");
                print(count);
            }
        """)
        meter = (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
        meter = meter.replace('static size_t meter_live', 'static size_t calls, meter_live').replace(
            'meter_live = rest + n;', 'meter_live = rest + n; ++calls;')
        self.assertIn('++calls', meter)
        meter = meter.replace('static void meter_report(void) {',
                              'static void meter_report(void) { if (calls > 2000) fputs("too many allocations\\n", stderr);')
        c = self.root / 'meter.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + app.emit_c(), 'ascii')
        app.link(c, self.exe, 'native', ())
        (self.root / 'rows').write_bytes(b'12345\n' * 100000)
        r = self.invoke()
        self.assertEqual(r.stdout, b'100000\n')
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_block_validation_matches_strict_utf8_in_vector_and_scalar_builds(self):
        # Probe each window separately. A single malformed record elsewhere in
        # a file would otherwise push the entire block onto the fallback path.
        program = self.compile("""
            import std.fs;
            extern func probe(data: Bytes);
            func main() { probe(read_stdin_bytes()); }
        """)
        helper = r"""
            void sakust_ffi_probe(const uint8_t *p, size_t length) {
                while (length) {
                    size_t n = *p++;
                    if (n >= length) abort();
                    putchar(sk_fs_check_lines(sk_view((const char *)p, n)) ? 'y' : 'n');
                    putchar(sk_valid_text((const char *)p, n) ? 'y' : 'n');
                    p += n;
                    length -= n + 1;
                }
            }
        """
        rng = random.Random(2308)
        wire, expected = bytearray(), bytearray()

        def add(data):
            wire.append(len(data))
            wire.extend(data)
            complete = data[:max(data.rfind(b'\r'), data.rfind(b'\n')) + 1]
            for span in (complete, data):
                try:
                    valid = '\0' not in span.decode('utf-8')
                except UnicodeDecodeError:
                    valid = False
                expected.extend(b'y' if valid else b'n')

        edges = ('\x01\x7f\x80\u07ff\u0800\ud7ff\ue000\uffff\U00010000\U0010ffff').encode()
        for offset in range(32):
            pad = b'z' * offset
            for first in range(256):
                add(pad + bytes([first]) + b'\n' + edges + b'\r')
                for length in (1, 2, 3):
                    add(pad + bytes([first]) + b'\x80' * length + b'\n' + edges + b'\n')
            for lead, count in [(0xe0, 1), (0xed, 1), (0xf0, 2), (0xf4, 2)]:
                for second in range(256):
                    add(pad + bytes([lead, second]) + b'\xbf' * count + edges + b'\r')
            for i in range(len(edges) + 1):
                add(pad + edges[:i] + b'\n')
                add(pad + edges + b'\n' + edges[:i])
        for _ in range(12000):
            sample = bytearray(rng.choice([b'a' * 64, edges * 3, 'Речь 🫖 耳'.encode() * 5]))
            start = rng.randrange(len(sample))
            sample[start:start + rng.randrange(4)] = rng.randbytes(rng.randrange(5))
            add(bytes(sample) + rng.choice([b'', b'\r', b'\n', b'\r\n\xff']))
        self.assertEqual(len(expected), 2 * 79264)
        for flags in ('', '#define SK_FS_SCALAR 1\n'):
            c = self.root / 'validate.c'
            c.write_text(flags + program.emit_c() + helper, 'ascii')
            # The probe is part of the same translation unit to see static helpers.
            compile_c_file(c, self.exe, 'native', libraries=('bcrypt',) if os.name == 'nt' else ())
            self.assertEqual(self.invoke(data=wire).stdout, bytes(expected))

    def test_raw_and_failed_csv_reads_can_stop_inside_a_prevalidated_scalar(self):
        self.build("""
            import std.fs;
            import std.csv_stream;
            func main() {
                let f = std.fs.open("mixed").value;
                defer std.fs.close(f);
                let csv = std.csv_stream.from_file(f);
                var fields: Array<String> = [];
                assert(std.fs.line(f, 1).value == "a", "open");
                if arg_count() == 0 {
                    assert(std.fs.read(f, 1).ok, "read");
                } else {
                    let row = std.csv_stream.next(csv, fields, 0);
                    assert(!row.ok, "expected CSV limit");
                }
                let broken = std.fs.line(f, 40);
                assert(!broken.ok && broken.error == "input line is not valid UTF-8", "scalar");
                assert(std.fs.line(f, 8).value == "ok", "recover");
            }
        """)
        (self.root / 'mixed').write_bytes('a\r\n🍵 content\nok\n'.encode())
        self.invoke()
        self.invoke('csv')
