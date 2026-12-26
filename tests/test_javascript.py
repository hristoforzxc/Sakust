"""Portable export selection and the JS and TypeScript host interfaces."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sakust.library import build_library
from sakust.native import NativeCompilerError


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests/js_bridge.sak'
EXPORTS = ('add', 'ratio', 'negate', 'ping', 'sub', 'label', 'fail', 'field', 'locate', 'pick', 'combine', 'repeat', 'depth',
           'echo_u8', 'echo_i8', 'echo_u16', 'echo_i16', 'echo_u32', 'echo_i32', 'adjust')
NODE = shutil.which('node')
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
TSC = os.environ.get('SAKUST_TSC')


class JavascriptSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust js ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'host.sak'

    def test_native_flags_and_output_extension(self):
        self.src.write_text('pub func f() {}', 'ascii')
        for arg in ('--python', '--java', '--rust', '--emit-c', '--java-package=app', '--link-c=host.c'):
            with self.subTest(arg=arg):
                p = subprocess.run([sys.executable, '-B', '-m', 'sakust', 'lib', self.src, '--export', 'f', '--js', arg],
                                   cwd=ROOT, capture_output=True, timeout=30)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b'--js builds a separate', p.stderr)
        with self.assertRaisesRegex(NativeCompilerError, 'expected a .wasm'):
            build_library(self.src, ('f',), self.root / 'api.mjs', js=True)
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_unavailable_calls_rejected_before_link(self):
        for code, reason in [
            ('pub func then() {}', 'reserved JavaScript'),
            ('pub func f() { print(1); }', 'print'),
            ('func a() -> Int { return arg_count(); } pub func f() -> Int {return a();}', 'arg_count'),
            ('pub func f() -> String {return read_text("a");}', 'read_text'),
            ('pub func f() -> String {return try_read_stdin().value;}', 'try_read_stdin'),
            ('import std.http; pub func f() -> Int {return std.http.get("",1,1).status;}', 'std.http'),
            ('extern func tick() -> Int; pub func f() -> Int {return tick();}', 'tick'),
            ('func g(x: Int) -> Int {return x;} pub func f() { parallel_map([2],1,g); }', 'threads'),
            ('import std.time; func g(x: Int) -> Int {return std.time.unix_ms();}'
             'pub func f() -> Int {return array_map([1],g)[0];}', 'std.time'),
            ('pub func f() -> Int {return array_map([2], n => n + arg_count())[0];}', 'arg_count'),
            ('pub func f() {defer print("stop");}', 'print'),
        ]:
            self.src.write_text(code, 'ascii')
            with self.subTest(code=code), self.assertRaisesRegex(NativeCompilerError, reason):
                build_library(self.src, ('then' if 'func then' in code else 'f',), js=True)
        with self.assertRaisesRegex(NativeCompilerError, 'std.fs'):
            build_library(ROOT / 'examples/chat_search', ('recent',), self.root / 'file.wasm', js=True)
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_staging_failure_preserves_all_three_files(self):
        files = [self.root / ('api' + ext) for ext in ('.wasm', '.mjs', '.d.mts')]
        for path in files:
            path.write_bytes(path.name.encode())
        with patch('sakust.compiler.compile_c_file', side_effect=NativeCompilerError('link failed')):
            with self.assertRaisesRegex(NativeCompilerError, 'link failed'):
                build_library(SOURCE, EXPORTS, files[0], js=True)
        self.assertCountEqual(list(self.root.iterdir()), files)
        for path in files:
            self.assertEqual(path.read_bytes(), path.name.encode())
        files[2].unlink()
        files[2].mkdir()
        with self.assertRaisesRegex(NativeCompilerError, 'regular output'):
            build_library(SOURCE, EXPORTS, files[0], js=True)


@unittest.skipUnless(NODE and ZIG, 'requires Zig and Node.js')
class JavascriptHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust js ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.binary = cls.folder / 'messages.wasm'
        args = [a for name in EXPORTS for a in ['--export', name]]
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'lib', SOURCE, '--js', *args, '-o', cls.binary],
                       cwd=ROOT, check=True, timeout=180)
        for f in ('js_bridge.mjs', 'js_types.mts'):
            shutil.copyfile(ROOT / 'tests' / f, cls.folder / f)

    def node(self, code):
        p = subprocess.run([NODE, '--input-type=module', '-e', code], cwd=self.folder, capture_output=True, timeout=90)
        self.assertEqual((p.returncode, p.stdout.strip(), p.stderr), (0, b'PASS', b''))

    def test_node_data_errors_gc_and_recovery(self):
        self.node("""
            import {exercise} from './js_bridge.mjs';
            import {readFileSync} from 'node:fs';
            console.log(await exercise(readFileSync('messages.wasm')));
        """)

    def test_unused_native_code_unicode_filename_and_abi_mismatch(self):
        binary = self.folder / 'поиск #1% 🍵.wasm'
        outputs = build_library(ROOT / 'examples/chat_search', ('first',), binary, js=True)
        self.assertEqual(outputs, (binary, binary.with_suffix('.mjs'), binary.with_suffix('.d.mts')))
        self.node("""
            import {readFileSync} from 'node:fs';
            import {pathToFileURL} from 'node:url';
            import assert from 'node:assert/strict';
            const lib = await import(pathToFileURL('поиск #1% 🍵.mjs'));
            const api = await lib.loadSakust();
            assert.deepEqual(Object.keys(api), ['first']);
            assert.equal(api.first('кофе 🍵', '🍵'), 9n);
            assert.equal(api.first('чай', ''), 0n);
            assert.equal(api.first('чай', 'кофе'), -1n);
            assert.throws(() => lib.createSakust(readFileSync('messages.wasm')), /Mismatched/);
            console.log('PASS');
        """)

    @unittest.skipUnless(TSC, 'set SAKUST_TSC to typescript/bin/tsc for declaration checks')
    def test_typescript(self):
        subprocess.run([NODE, TSC, '--strict', '--noEmit', '--module', 'NodeNext', '--target', 'ES2022',
                        'js_types.mts'], check=True, timeout=90, cwd=self.folder)
