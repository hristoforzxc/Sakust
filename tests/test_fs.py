"""Exercise streaming handles and file publication across actual process exits."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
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
            ('func job(x: Int) -> Bool { return std.fs.open("x").ok; }'
             'func main(){parallel_map([1], 1, job);}', 'parallel_map'),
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
