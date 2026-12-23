"""Directory names, file kinds, and publication of a complete batch."""

from importlib.util import find_spec
import json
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
APP = ROOT / 'examples/jsonl_dir.sak'
LIST = '''
import std.dir;

func main() -> Int {
    let wrapped = "!" + arg_at(0) + "!";
    let path = slice(wrapped, 1, len(wrapped) - 1);
    let result = std.dir.list(path, parse_int(arg_at(1)));
    if !result.ok {
        assert(len(result.entries) == 0 && result.error != "", "partial listing");
        eprint(result.error);
        return 1;
    }
    assert(result.error == "", "unexpected error");
    for item in result.entries {
        match item.kind {
            File { print("file " + item.name + "=" + read_text(std.dir.child(path, item))); }
            Directory { print("dir " + item.name); }
            Link { print("link " + item.name); }
            Other { print("other " + item.name); }
        }
    }
    return 0;
}
'''


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust dir ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'отдел 🐈'
        self.folder.mkdir()
        self.exe = self.root / 'app.exe'

    def build(self, text=None, *, wasi=False, meter=False):
        src = APP
        if text is not None:
            src = self.root / 'list.sak'
            src.write_text(text, encoding='utf-8')
        self.assertTrue(src.is_file(), f'missing program: {src.name}')
        try:
            program = compile_source_file(src)
        except CompileError as error:
            self.fail(error.format())
        self.command = [self.exe]
        if wasi:
            wasm = build_executable(program, self.root / 'app.wasm', 'wasm32-wasi')
            self.command = [sys.executable, ROOT / 'tests/wasi_host.py', wasm]
        else:
            flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
            if meter:
                flags += (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii') + '\n'
            c = self.root / 'test.c'
            c.write_text(flags + program.emit_c(), encoding='ascii')
            program.link(c, self.exe, 'native', ())

    def invoke(self, *args, code=0, out='', error='', env=None, cwd=None):
        r = subprocess.run([*self.command, *args], cwd=cwd or self.root, env=env, input=b'', capture_output=True, timeout=25)
        self.assertEqual((r.returncode, r.stdout), (code, out.encode()), r.stderr)
        if error:
            self.assertIn(error.encode(), r.stderr)
        else:
            self.assertEqual(r.stderr, b'')
        return r.stderr

    def test_utf8_order_hidden_entries_direct_children_and_sliced_paths(self):
        self.build(LIST)
        for name, value in [('🐈', 'cat'), ('ёж.txt', 'чай'), ('z', '3'), ('A', '1'), ('.hidden', '0')]:
            (self.folder / name).write_bytes(value.encode())
        (self.folder / 'ab').mkdir()
        (self.folder / 'ab/skip').touch()
        want = 'file .hidden=0\nfile A=1\ndir ab\nfile z=3\nfile ёж.txt=чай\nfile 🐈=cat\n'
        for name in (self.folder, self.folder.name + '/', str(self.folder) + os.sep):
            self.invoke(name, '6', out=want)

    def test_limit_counts_directories_and_errors_never_return_a_prefix(self):
        self.build(LIST)
        self.invoke(self.folder, '0')
        for limit in ('-1', '65537', '9223372036854775807'):
            self.invoke(self.folder, limit, code=1, error='0..65536')
        (self.folder / 'part').touch()
        (self.folder / '.cache').mkdir()
        for limit in ('0', '1'):
            self.invoke(self.folder, limit, code=1, error='entry limit')
        self.invoke(self.folder, '65536', out='dir .cache\nfile part=\n')
        for name in ('', 'missing', self.folder / 'part'):
            self.invoke(name, '5', code=1, error='directory')
        self.assertFalse((self.root / 'missing').exists())

    @unittest.skipUnless(os.name == 'posix', 'requires raw POSIX names and a FIFO')
    def test_posix_nofollow_dangling_link_fifo_and_invalid_utf8(self):
        self.build(LIST)
        (self.folder / 'a').symlink_to('missing')
        (self.folder / 'b').symlink_to('file')
        (self.folder / 'd').symlink_to('.')
        (self.folder / 'file').write_bytes(b'ok')
        os.mkfifo(self.folder / 'pipe')
        self.invoke(self.folder, '5', out='link a\nlink b\nlink d\nfile file=ok\nother pipe\n')
        with open(os.fsencode(self.folder) + b'/bad-\xff', 'wb'):
            pass
        self.invoke(self.folder, '6', code=1, error='UTF-8')

    @unittest.skipUnless(os.name == 'nt', 'requires a Windows junction')
    def test_windows_junction_is_never_a_regular_directory(self):
        import _winapi
        self.build(LIST)
        dest = self.root / 'other'
        dest.mkdir()
        _winapi.CreateJunction(str(dest), str(self.folder / 'linked'))
        self.invoke(self.folder, '1', out='link linked\n')
        self.invoke(self.folder / '*', '1', code=1, error='directory')

    def test_worker_listings_survive_collection_and_close_handles_on_failure(self):
        self.build('''
            import std.dir;
            func scan(path: String) -> std.dir.Listing { return std.dir.list(path, 500); }
            func main() {
                let first = parallel_map([arg_at(0), "absent", arg_at(0)], 3, scan);
                for i in 0..600 {
                    let short = std.dir.list(arg_at(0), 50);
                    assert(!short.ok && len(short.entries) == 0, "prefix");
                }
                assert(!first[1].ok, "missing");
                print(first[0].entries[0].name);
                print(first[2].entries[99].name);
            }
        ''')
        for i in range(100):
            (self.folder / f'{i:03}-чай').touch()
        self.invoke(self.folder, out='000-чай\n099-чай\n')
        self.folder.rename(self.root / 'moved')

    def test_batch_replays_in_order_and_ignores_non_inputs(self):
        self.build()
        target = self.folder / 'итог.ndjson'
        self.invoke(self.folder, target, code=1, error='no .jsonl files')
        self.assertFalse(target.exists())
        (self.folder / 'b.jsonl').mkdir()
        (self.folder / 'b.jsonl/inner.jsonl').write_bytes(b'!')
        (self.folder / 'bad.JSONL').write_bytes(b'!')
        (self.folder / '🐈xxx').write_bytes(b'!')  # suffix starts inside a UTF-8 scalar
        if os.name == 'posix':
            (self.folder / 'link.jsonl').symlink_to('bad.JSONL')
            os.mkfifo(self.folder / 'pipe.jsonl')
        (self.folder / 'ёж.jsonl').write_bytes('{"a/b":["чай"]}'.encode())
        src = self.folder / '01.jsonl'
        data = b'{"a/b":[1.000]}\r\n{"a/b":[null]}\r{"a/b":[false]}'
        src.write_bytes(data)
        (self.folder / '.part.jsonl').write_bytes(b'{"a/b":[0]}')
        for _ in range(2):
            self.invoke(self.folder, target, '/a~1b/0')
            self.assertEqual(target.read_bytes(), '0\n1.000\nnull\nfalse\n"чай"\n'.encode())
        self.invoke(self.folder, src, code=2, error='usage:')
        self.invoke(self.folder, code=2, error='usage:')
        self.assertEqual(src.read_bytes(), data)

    def test_batch_late_error_discards_stage_and_preserves_all_inputs(self):
        self.build()
        (self.folder / '01.jsonl').write_bytes(b'{"v":1}\n' * 1025)
        target = self.folder / 'last.ndjson'
        target.write_bytes(b'previous\x00\r\n')
        last = self.folder / 'ёж.jsonl'
        for tail, kind in [(b'{}', 'pointer'), (b'{', 'JSON'), (b'\xff', 'UTF-8'), (b'x' * 65537, 'limit')]:
            last.write_bytes(b'{"v":2}\n' + tail)
            before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
            message = self.invoke(self.folder, target, '/v', code=1, error='"ёж.jsonl": line 2:')
            self.assertIn(kind.encode(), message)
            self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, before)
        last.write_bytes(b'{"v":2}')
        self.invoke(self.folder, target, '/v')
        self.assertEqual(target.read_bytes(), b'1\n' * 1025 + b'2\n')

    def test_batch_matches_python_scandir_and_json_on_a_shared_subset(self):
        self.build()
        # Deliberately omit floats and duplicate keys: the decoders have
        # different contracts for number spelling and object member names.
        names = ['10', '2', '.first', 'A', 'е\u0308ж', '猫', '\ue000', '🍵']
        for i, name in enumerate(reversed(names)):
            values = [None, True, False, 'чай "\\\n', [i, -i], {'x': i}]
            rows = [{'payload': {'a/b': [j, values[(i + j) % len(values)]]}} for j in range(256)]
            (self.folder / (name + '.jsonl')).write_bytes(b'\r\n'.join(json.dumps(r).encode() for r in rows))
        (self.folder / 'extra.jsonl').mkdir()
        (self.folder / 'extra.csv').write_bytes(b'ignored')
        with os.scandir(self.folder) as files:
            inputs = [Path(f.path) for f in files if f.is_file(follow_symlinks=False) and f.name.endswith('.jsonl')]
        expected = bytearray()
        for path in sorted(inputs, key=lambda p: p.name.encode()):
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    value = json.loads(line)['payload']['a/b'][1]
                    expected.extend(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode() + b'\n')
        self.assertEqual(expected.count(b'\n'), 2048)
        target = self.folder / 'combined.ndjson'
        self.invoke(self.folder, target, '/payload/a~1b/1')
        self.assertEqual(target.read_bytes(), bytes(expected))
        config = dict(os.environ, SAKUST_JSONL_INPUT=str(self.folder),
                      SAKUST_JSONL_OUTPUT=str(target), SAKUST_JSONL_POINTER='/payload/a~1b/1')
        for cwd in (self.root, self.folder):
            target.write_bytes(b'previous')
            self.invoke('--env', env=config, cwd=cwd)
            self.assertEqual(target.read_bytes(), bytes(expected))
        self.invoke('--env', env={**config, 'SAKUST_JSONL_INPUT': ''}, code=2, error='SAKUST_JSONL_INPUT')
        self.assertEqual(target.read_bytes(), bytes(expected))

    def test_failed_replace_keeps_existing_directory_and_removes_temporary_file(self):
        self.build()
        target = self.folder / 'existing.ndjson'
        target.mkdir()
        (target / 'keep').write_bytes(b'keep me')
        (self.folder / 'a.jsonl').write_bytes(b'1')
        before = set(self.folder.iterdir())
        self.invoke(self.folder, target, code=1, error='replace')
        self.assertEqual(set(self.folder.iterdir()), before)
        self.assertEqual((target / 'keep').read_bytes(), b'keep me')

    def test_batch_streams_beyond_the_heap_budget_and_accepts_empty_files(self):
        self.build(meter=True)
        target = self.folder / 'out.ndjson'
        chunk = b'"' + b'x' * 65534 + b'"'
        for name in ('a.jsonl', 'b.jsonl'):
            (self.folder / name).write_bytes((chunk + b'\r\n') * 32)
        for expected in ((chunk + b'\n') * 64, b''):
            err = self.invoke(self.folder, target, error='heap peak=')
            self.assertRegex(err, rb'^heap peak=\d+ live=0\s*$')
            self.assertTrue(target.read_bytes() == expected)
            for p in self.folder.glob('*.jsonl'):
                p.write_bytes(b'')

    @unittest.skipUnless(ZIG and find_spec('wasmtime'), 'requires Zig and the wasmtime Python package')
    def test_wasi_batch_stays_in_the_preopen_and_handles_more_than_one_buffer(self):
        self.build(wasi=True)
        for i in reversed(range(180)):
            (self.folder / f'{i:03} чай.jsonl').write_bytes(b'{"v":%d}' % i)
        (self.folder / 'sub.jsonl').mkdir()
        path = '/data/' + self.folder.name
        self.invoke(path, '/data/merged.ndjson', '/v')
        target = self.root / 'merged.ndjson'
        want = b''.join(b'%d\n' % i for i in range(180))
        self.assertEqual(target.read_bytes(), want)
        self.invoke('/outside', '/data/merged.ndjson', code=1, error='directory')
        self.assertEqual(target.read_bytes(), want)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js')
    def test_node_wasi_preserves_report_if_fd_readdir_is_unavailable(self):
        self.build(wasi=True)
        (self.folder / 'a.jsonl').write_bytes(b'{"v":3}')
        target = self.root / 'report.ndjson'
        target.write_bytes(b'previous')
        r = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', self.root / 'app.wasm',
                            '/data/' + self.folder.name, '/data/report.ndjson', '/v'],
                           cwd=self.root, capture_output=True, timeout=25)
        self.assertEqual(r.stdout, b'')
        if os.name == 'nt' and r.returncode == 1:
            self.assertIn(b'fd_readdir', r.stderr)
            self.assertEqual(target.read_bytes(), b'previous')
        else:
            self.assertEqual((r.returncode, r.stderr, target.read_bytes()), (0, b'', b'3\n'))
