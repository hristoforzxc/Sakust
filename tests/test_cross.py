"""Enable the optional cross-target tests with SAKUST_ZIG or zig on PATH."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from sakust.bundle import Bundle, pack
from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')


class CrossTargetTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_windows_gnu_parallel_heap_and_sockets_use_real_thread_local_storage(self):
        source = self.root / 'streams.sak'
        source.write_text('''
            import std.tcp;
            func listen_once(index: Int) -> Int {
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok, l.error);
                let copy = array_filled(1024, index);
                assert(std.tcp.stop(l.value).ok, "worker lost its own listener");
                return copy[512];
            }
            func main() {
                let output = parallel_map([1, 2, 3, 4, 5, 6, 7, 8], 4, listen_once);
                for i, item in output { assert(item == i + 1, "worker result"); }
                print(len(output));
            }
        ''', encoding='utf-8')
        c = self.root / 'parallel.c'
        c.write_text(compile_source_file(source).emit_c(), encoding='ascii')
        target = self.root / 'parallel.exe'
        command = [ZIG, 'cc', '-std=c11', '-target', 'x86_64-windows-gnu', '-Werror=unknown-attributes',
                   '-Wno-parentheses-equality', '-O2', c]
        if os.name == 'nt':
            subprocess.run([*command, '-s', '-municode', '-lws2_32', '-o', target], check=True, timeout=240)
            self.assertEqual(subprocess.check_output([target], timeout=30), b'8\n')
        # Zig 0.14.1 can report FileNotFound after a successful -fsyntax-only
        # pass because there is no output to cache. Compile to a real artifact
        # and check all three thread-local declarations on either host. Disable
        # optimization here so globals are not split or internalized away.
        ir = self.root / 'parallel.ll'
        subprocess.run([*command, '-O0', '-S', '-emit-llvm', '-o', ir], check=True, timeout=120)
        module = ir.read_bytes()
        for symbol in (b'sk_gc', b'sk_in_worker', b'sk_tcp_state'):
            with self.subTest(symbol=symbol):
                self.assertRegex(module, rb'(?m)^@' + symbol + rb' = [^\n]*\bthread_local\b')

    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_linux_binaries_have_static_elf_layout_for_selected_cpu(self):
        program = compile_source_file(ROOT / 'examples/word_count.sak')
        for target, cpu in [('linux-x64', 62), ('linux-arm64', 183)]:
            with self.subTest(target=target):
                data = build_executable(program, self.root / target, target).read_bytes()
                self.assertEqual(data[:6], b'\x7fELF\x02\x01')
                self.assertEqual(struct.unpack_from('<H', data, 18)[0], cpu)
                offset, = struct.unpack_from('<Q', data, 32)
                stride, count = struct.unpack_from('<HH', data, 54)
                headers = [struct.unpack_from('<I', data, offset + i * stride)[0] for i in range(count)]
                self.assertIn(1, headers)      # PT_LOAD
                self.assertNotIn(3, headers)   # no PT_INTERP dependency

    @unittest.skipUnless(NODE, 'Node.js with WASI Preview 1 required')
    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_wasi_validates_text_and_checks_width_before_narrowing(self):
        self.check_runtime('wasm32-wasi')

    @unittest.skipUnless(NODE and ZIG, 'requires Zig and Node.js WASI')
    def test_wasi_lines_run_with_browser_streams_without_file_metadata(self):
        path = self.root / 'lines.sak'
        path.write_text('''func main() {
            let first = try_read_line_limit(6);
            assert(first.ok && !first.done, first.error);
            print(first.value);
            print(try_read_line_limit(2).error);
            write_stdout_bytes(read_stdin_bytes());
        }''', encoding='utf-8')
        module = build_executable(compile_source_file(path), self.root / 'lines.wasm', 'wasm32-wasi')
        # Use the actual course worker as the only provider of WASI imports.
        host = '''
            const fs = require('node:fs');
            global.self = {postMessage: data => process.stdout.write(JSON.stringify(data))};
            require(process.argv[1]);
            self.onmessage({data: {binary: fs.readFileSync(process.argv[2]).toString('base64'),
                maxOutput: 8192, input: new Uint8Array(fs.readFileSync(0))}});
        '''
        run = subprocess.run([NODE, '-e', host, ROOT / 'site/lab/worker.js', module], cwd=self.root,
                             input='чай\r\nbig\r\ntail\n'.encode(), capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        import json
        self.assertEqual(json.loads(run.stdout), dict(code=0, stdout='чай\nline exceeds byte limit\ntail\n', stderr=''))

    @unittest.skipUnless(NODE and ZIG, 'requires Zig and Node.js WASI')
    def test_wasi_indexed_loop_distinguishes_bytes_from_words(self):
        path = self.root / 'index.sak'
        path.write_text('''func main() {
            for n, word in words(read_stdin()) {
                for i, byte in word { print(str(n) + ":" + str(i) + "=" + str(byte)); }
            }
        }''', encoding='utf-8')
        module = build_executable(compile_source_file(path), self.root / 'index.wasm', 'wasm32-wasi')
        run = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module], cwd=self.root,
                             input='é Z'.encode(), capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'0:0=195\n0:1=169\n1:0=90\n', b''))

    @unittest.skipUnless(NODE, 'Node.js with WASI Preview 1 required')
    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_wasi_json_depth_pointer_and_recoverable_validation(self):
        module = build_executable(compile_source_file(ROOT / 'examples/json_get.sak'),
                                  self.root / 'get.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module]
        for depth in (1, 64, 65):
            data = b'{"a/b":' * depth + b'"\\uD83D\\uDC31"' + b'}' * depth
            result = subprocess.run([*command, '/a~1b' * depth], cwd=self.root,
                                    input=data, capture_output=True, timeout=20)
            if depth > 64:
                self.assertEqual((result.returncode, result.stdout), (1, b''), result.stderr)
                self.assertIn(b'depth', result.stderr)
            else:
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '"🐱"\n'.encode(), b''))
        data = b'[' * 64 + b'1E500' + b']' * 64
        result = subprocess.run(command, cwd=self.root, input=data, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, data + b'\n', b''))

    @unittest.skipUnless(NODE, 'Node.js with WASI Preview 1 required')
    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_wasi_streaming_queue_and_line_errors(self):
        module = build_executable(compile_source_file(ROOT / 'examples/tail_lines.sak'),
                                  self.root / 'tail.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module, '3']
        for data, code, out, error in [
            (b'old\r\n' * 25000 + 'x\r\n\nёж'.encode(), 0, 'x\n\nёж\n'.encode(), b''),
            (b'bad\x00', 1, b'', b'NUL'), (b'ok\n\xff\n', 1, b'', b'UTF-8'),
        ]:
            result = subprocess.run(command, input=data, cwd=self.root, capture_output=True, timeout=30)
            self.assertEqual((result.returncode, result.stdout), (code, out), result.stderr)
            self.assertIn(error, result.stderr)

    @unittest.skipUnless(NODE, 'Node.js with WASI Preview 1 required')
    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_wasi_metrics_project_stream_and_numbers(self):
        archive, digest = pack(ROOT / 'examples/metrics', self.root / 'stats.sakpkg')
        Bundle.read(archive, digest).restore(self.root / 'stats')
        module = build_executable(compile_source_file(self.root / 'stats'),
                                  self.root / 'metrics.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module]
        rows = ('{"group":"ёж","value":-2.5e1}\n{"group":"a","value":1}\r\n'
                '{"group":"ёж","value":35.5}\n').encode()
        want = ('{"group":"a","count":1500,"min":1,"max":1,"mean":1}\n'
                '{"group":"ёж","count":3000,"min":-25,"max":35.5,"mean":5.25}\n').encode()
        run = subprocess.run(command, cwd=self.root, input=rows * 1500, capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, want, b''))
        run = subprocess.run(command, cwd=self.root, input=rows + b'{"group":"a","value":1e400}',
                             capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout), (1, b''))
        self.assertIn(b'line 4: Float parsing overflow', run.stderr)

    @unittest.skipUnless(NODE, 'Node.js with WASI Preview 1 required')
    @unittest.skipUnless(ZIG, 'set SAKUST_ZIG to test cross builds')
    def test_wasi_csv_totals_file_pipe_and_failure_status(self):
        module = build_executable(compile_source_file(ROOT / 'examples/csv_totals.sak'),
                                  self.root / 'csv.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module]
        path = self.root / 'цены 1.csv'
        data = '\ufeffgroup,amount\r\n"x,y",+42\nёж,3\n"x,y",-11\n"a\nb",7'.encode()
        path.write_bytes(data)
        want = 'group,amount\n"x,y",31\nёж,3\n"a\nb",7\n'.encode()
        for args, stdin in [([], data), (['-'], data), (['/data/' + path.name], b'')]:
            with self.subTest(args=args):
                result = subprocess.run([*command, *args], input=stdin, cwd=self.root,
                                        capture_output=True, timeout=20)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, want, b''))
        for args, stdin, code, diagnostic in [
            ([], b'group,amount\na,42\n"unfinished', 1, b'record 3'),
            ([], b'group,amount\nq,9223372036854775808', 1, b'overflow'),
            ([], b'group,amount\na,9223372036854775807\na,1', 70, b'addition overflow'),
            ([], b'\xff', 1, b'UTF-8'), (['/data/no.csv'], b'', 1, b'open'),
            (['a', 'b'], b'', 2, b'usage'),
        ]:
            with self.subTest(args=args, stdin=stdin):
                result = subprocess.run([*command, *args], input=stdin, cwd=self.root,
                                        capture_output=True, timeout=20)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stdout, b'')
                self.assertIn(diagnostic, result.stderr)

    @unittest.skipUnless(NODE and ZIG, 'Node.js and Zig required')
    def test_wasi_csv_to_jsonl_preserves_strings_and_rolls_back_a_late_error(self):
        module = build_executable(compile_source_file(ROOT / 'examples/csv_to_jsonl.sak'),
                                  self.root / 'convert.wasm', 'wasm32-wasi')
        cmd = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module]
        data = '\ufeff"id",note\r\n007,"чай\r\n100 г"\r\n008,null'.encode()
        expected = '{"id":"007","note":"чай\\r\\n100 г"}\n{"id":"008","note":"null"}\n'.encode()
        (self.root / 'x.csv').write_bytes(data)
        target = self.root / 'rows.jsonl'
        for src, stdin, code in [('/data/x.csv', b'', 0), ('-', data + b'\n009', 1), ('-', data, 0)]:
            result = subprocess.run([*cmd, src, '/data/rows.jsonl'], input=stdin, cwd=self.root,
                                    capture_output=True, timeout=20)
            self.assertEqual((result.returncode, result.stdout), (code, b''), result.stderr)
            self.assertEqual(result.stderr, b'record 4: expected 2 fields, got 1\n' if code else b'')
            self.assertEqual(target.read_bytes(), expected)

    def test_native_validates_text_bounds_and_arithmetic(self):
        self.check_runtime('native')

    @unittest.skipUnless(NODE and ZIG, 'Node.js and Zig required')
    def test_wasi_arbitrary_bytes_and_large_slice_offsets(self):
        path = self.root / 'blob.sak'
        path.write_text('''
            func main() {
                let line = try_read_line_limit(2);
                assert(!line.ok, "long line accepted");
                let data = read_stdin_bytes();
                write_bytes("/data/out.bin", data);
                let saved = read_bytes("/data/out.bin");
                assert(!try_decode_utf8(saved).ok, "NUL decoded");
                write_stdout_bytes(slice(saved, 0, parse_int(arg_at(0))));
            }
        ''', encoding='utf-8')
        module = build_executable(compile_source_file(path), self.root / 'blob.wasm', 'wasm32-wasi')
        data = bytes(range(256)) * 56
        for end, code in [(len(data), 0), (2**32 + 1, 70)]:
            result = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module, str(end)],
                                    cwd=self.root, input=b'abc\r\n' + data, capture_output=True, timeout=20)
            self.assertEqual((result.returncode, result.stdout), (code, b'' if code else data), result.stderr)
            self.assertEqual((self.root / 'out.bin').read_bytes(), data)
            if code:
                self.assertIn(b'bounds', result.stderr)

    def check_runtime(self, target):
        source = self.root / 'guest.sak'
        source.write_text('''
            func main() -> Int {
                let mode = arg_at(0);
                if mode == "read" {
                    let path = trim(" " + arg_at(1) + " ");
                    let result = try_read_text(path);
                    if !result.ok { print(result.error); return 1; }
                    write_text(arg_at(2), result.value);
                    print(join(words(result.value), "|"));
                    return 0;
                }
                let big = 4294967296;
                var xs = [42];
                if mode == "reserve" { reserve(xs, big); }
                if mode == "index" { print(xs[big]); }
                if mode == "byte" { print(byte_at("x", big)); }
                if mode == "scalar" { print(utf8_char(parse_int(arg_at(1)))); }
                if mode == "slice" { print(slice("x", 0, big)); }
                if mode == "add" { print(9223372036854775807 + arg_count()); }
                if mode == "sub" { print(-9223372036854775808 - arg_count()); }
                if mode == "mul" { print(4611686018427387904 * (arg_count() + 1)); }
                return 0;
            }
        ''', encoding='utf-8')
        wasm = target == 'wasm32-wasi'
        module = build_executable(compile_source_file(source), self.root / ('guest.wasm' if wasm else 'guest.exe'), target)
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', module] if wasm else [module]

        def run(*args):
            return subprocess.run([*command, *args], cwd=self.root, capture_output=True, timeout=20)

        path = self.root / 'тест 1.txt'
        text = 'ёж\t🙂\r\nкит'.encode()
        path.write_bytes(text)
        base = '/data/' if wasm else ''
        args = ('read', base + path.name, base + 'out.txt')
        result = run(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'ёж|🙂|кит\n'.encode())
        self.assertEqual((self.root / 'out.txt').read_bytes(), text)
        for n in (1, 127, 128, 2047, 2048, 55295, 57344, 65535, 65536, 1114111):
            result = run('scalar', str(n))
            self.assertEqual((result.returncode, result.stdout), (0, chr(n).encode() + b'\n'))
        for n in (-1, 0, 55296, 57343, 1114112, 4294967361):
            result = run('scalar', str(n))
            self.assertEqual(result.returncode, 70)
            self.assertIn(b'Unicode scalar', result.stderr)
        for bad in [b'\0', b'\x80', b'\xc0\x80', b'\xe0\x9f\x80', b'\xed\xa0\x80',
                    b'\xf0\x80\x80\x80', b'\xf4\x90\x80\x80', b'\xe2\x82', b'\xc2A']:
            with self.subTest(bad=bad):
                path.write_bytes(b'x' * 4095 + bad)
                result = run(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(b'NUL' if bad == b'\0' else b'UTF-8', result.stdout)
                self.assertEqual((self.root / 'out.txt').read_bytes(), text)
        # 2**32 elements is representable on a 64-bit host; do not allocate 32 GiB.
        width_cases = [('reserve', b'capacity')] if wasm else []
        for mode, diagnostic in [*width_cases, ('index', b'out of bounds'),
                                 ('byte', b'out of bounds'), ('slice', b'out of bounds'),
                                 ('add', b'addition overflow'), ('sub', b'subtraction overflow'),
                                 ('mul', b'multiplication overflow')]:
            with self.subTest(mode=mode):
                result = run(mode)
                self.assertEqual(result.returncode, 70, result.stderr)
                self.assertIn(diagnostic, result.stderr)
