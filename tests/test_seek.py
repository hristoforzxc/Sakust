"""Random access shares the stream cursor and preserves already returned views."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
PROGRAM = '''
import std.fs;
func offset(f: std.fs.Reader) -> Int {
    let result = std.fs.tell(f);
    assert(result.ok, result.error);
    return result.value;
}
func main() {
    let opened = std.fs.open(arg_at(0));
    assert(opened.ok, opened.error);
    let f = opened.value;
    let alias = f;
    if arg_count() > 1 {
        assert(!std.fs.tell(f).ok && !std.fs.seek(alias, 0).ok, "non-seekable");
        print(std.fs.line(f, 9).value);
        assert(std.fs.close(f).ok, "close");
        return;
    }
    let independent = std.fs.open(arg_at(0)).value;
    defer std.fs.close(independent);
    assert(offset(f) == 0, "start");
    let saved = std.fs.line(f, 65535);
    assert(saved.ok && len(saved.value) == 65535, saved.error);
    assert(offset(alias) == 65537 && offset(f) == 65537, "split CRLF");
    let raw = std.fs.read(alias, 4).value;
    assert(offset(f) == 65541 && decode_utf8(raw) == "😀", "raw");
    assert(!std.fs.seek(alias, -1).ok && offset(f) == 65541, "invalid");
    assert(std.fs.line(f, 0).value == "" && offset(f) == 65542, "bare CR");
    assert(std.fs.line(alias, 4).value == "tail" && offset(f) == 65547, "LF");
    assert(std.fs.line(alias, 4).done, "EOF");
    assert(std.fs.seek(f, 65537).ok, "position");
    assert(std.fs.line(f, 8).value == "😀", "reread");
    assert(std.fs.seek(alias, 65538).ok, "inside scalar");
    assert(!std.fs.line(f, 4).ok && offset(f) == 65542, "validate after seek");
    assert(std.fs.seek(f, 65536).ok, "on LF");
    assert(std.fs.line(alias, 0).ok && offset(f) == 65537, "exact byte");
    assert(std.fs.seek(alias, 65534).ok && offset(f) == 65534, "back");
    assert(std.fs.line(f, 1).value == "z", "last z");
    assert(std.fs.seek(f, 4).ok && std.fs.read(alias, 1).ok && offset(f) == 5, "raw 2");
    assert(std.fs.seek(f, 4294967327).ok && offset(f) == 4294967327, "wide offset");
    assert(std.fs.read(f, 1).done && offset(f) == 4294967327, "beyond EOF");
    assert(std.fs.seek(f, 0).ok && offset(f) == 0, "reset");
    assert(std.fs.line(f, 4).error == "line exceeds byte limit", "too long");
    assert(offset(f) == 65537 && offset(independent) == 0, "independent cursor");
    assert(std.fs.close(f).ok, "close");
    assert(!std.fs.tell(alias).ok && !std.fs.seek(alias, 0).ok, "stale token");
    print(slice(saved.value, 65531, 65535));
    print(decode_utf8(raw));
}
'''


class SeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust positions ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.data = cls.root / 'data.bin'
        cls.data.write_bytes(b'z' * 65535 + '\r\n😀\rtail\n'.encode())
        cls.src = cls.root / 'positions.sak'
        cls.src.write_text(PROGRAM, 'utf-8')
        cls.app = compile_source_file(cls.src)
        c = cls.root / 'positions.c'
        c.write_text('#define SK_GC_STRESS 1\n' + cls.app.emit_c(), 'ascii')
        cls.exe = c.with_suffix('.exe')
        cls.app.link(c, cls.exe, 'native', ())

    def check_program(self, command, expected='zzzz\n😀\n', raw=b''):
        result = subprocess.run(command, cwd=self.root, input=raw, capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr, result.stdout), (0, b'', expected.encode()))

    def test_random_access_buffered_reads_aliases_and_64_bit_offsets(self):
        self.check_program([self.exe, self.data])

    @unittest.skipUnless(os.name == 'posix' and Path('/proc/self/fd/0').exists(), 'procfs')
    def test_pipe_rejection_does_not_consume_input(self):
        self.check_program([self.exe, '/proc/self/fd/0', 'pipe'], 'row\n', b'row\n')

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_wasi_regular_file(self):
        wasm = build_executable(self.app, self.root / 'positions.wasm', 'wasm32-wasi')
        self.check_program(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/data.bin'])

    def test_worker_uses_its_own_position(self):
        self.src.write_text('''
            import std.fs;
            func sample(path: String) -> String {
                let file = std.fs.open(path).value;
                defer std.fs.close(file);
                assert(std.fs.seek(file, 65542).ok, "seek");
                assert(std.fs.tell(file).value == 65542, "tell");
                return std.fs.line(file, 4).value;
            }
            func main() {
                let paths = [arg_at(0), arg_at(0), arg_at(0)];
                print(join(parallel_map(paths, 2, sample), " "));
            }
        ''', 'utf-8')
        exe = build_executable(compile_source_file(self.src), self.root / 'worker.exe')
        self.check_program([exe, self.data], 'tail tail tail\n')
