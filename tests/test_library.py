"""Exercise an exported library in independent C, C++, Rust, Java and Python hosts."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sakust.library import SUFFIX, build_library
from sakust.native import NativeCompilerError, _compiler_environment
from sakust.project import ProjectError


ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''
    import std.fs;
    import std.result;
    import std.sqlite;
    import std.search;
    pub func add(a: Int, b: Int) -> Int { return a + b; }
    pub func enabled() -> Bool { return true; }
    pub func ping() {}
    pub func ratio(a: Float, b: Int) -> Float {
        assert(b != 0, "деление на ноль");
        return a / to_float(b);
    }
    pub func raw(data: Bytes) -> Bytes { return slice(data, 1, len(data)); }
    pub func message(text: String, use_prefix: Bool) -> std.result.Result<String, String> {
        if len(text) == 0 { return ::Err("пустая строка"); }
        if use_prefix { return ::Ok(f"Привет, {text}!"); }
        return ::Ok(text);
    }
    pub func surround(text: String, count: Int) -> String {
        var result = text;
        for i in 0..count { result = "<" + result + ">"; }
        return result;
    }
    pub func fail(message: String) -> std.result.Result<Int, String> { return ::Err(message); }
    pub func find(data: Bytes, needle: Bytes) -> Int { return std.search.find_bytes(data, needle, 0); }
    pub func abandoned(path: String, crash: Bool) -> String {
        let db = std.sqlite.open("data.sqlite");
        assert(db.ok, db.error);
        assert(std.sqlite.begin(db.value).ok, "transaction");
        let opened = std.fs.open(path);
        assert(opened.ok, opened.error);
        let row = std.fs.line(opened.value, 65536);
        let stage = std.fs.stage("pending");
        assert(stage.ok, stage.error);
        assert(std.fs.text(stage.value, "uncommitted").ok, "temporary write");
        assert(!crash, "cancelled");
        return row.value;
    }
    pub func hidden() -> Int {return 0;}
    func private() -> Int {return 0;}
    pub func echo_u8(x: U8) -> U8 {
        return x;
    }

    pub func echo_i8(x: I8) -> I8 {
        return x;
    }

    pub func echo_u16(x: U16) -> U16 {
        return x;
    }

    pub func echo_i16(x: I16) -> I16 {
        return x;
    }

    pub func echo_u32(x: U32) -> U32 {
        return x;
    }

    pub func echo_i32(x: I32) -> I32 {
        return x;
    }

    pub func adjust(seq: U32, delta: I16, accept: Bool) -> std.result.Result<U32, String> {
        if !accept {
            return ::Err("rejected");
        }
        return ::Ok(to_u32(to_int(seq) + to_int(delta)));
    }
'''
PUBLIC = ('add', 'enabled', 'ping', 'ratio', 'raw', 'message', 'surround', 'fail', 'find', 'abandoned',
          'echo_u8', 'echo_i8', 'echo_u16', 'echo_i16', 'echo_u32', 'echo_i32', 'adjust')


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust library ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.src = cls.folder / 'messages.sak'
        cls.src.write_text(SOURCE, 'utf-8')
        cls.binary = cls.folder / (('' if os.name == 'nt' else 'lib') + 'messages' + SUFFIX)
        args = [a for name in PUBLIC for a in ['--export', name]]
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'lib', cls.src, *args, '--python', '--rust', '--java',
                        '-o', cls.binary], cwd=ROOT, check=True, timeout=120)
        cls.env = (dict(_compiler_environment()) if os.name == 'nt' else dict(os.environ))
        cls.env.update(PYTHONUTF8='1', LD_LIBRARY_PATH=str(cls.folder), DYLD_LIBRARY_PATH=str(cls.folder))

    def host(self, *args, expected=b''):
        r = subprocess.run(args, cwd=self.folder, env=self.env, capture_output=True, timeout=90)
        self.assertEqual((r.returncode, r.stdout.replace(b'\r\n', b'\n'), r.stderr), (0, expected, b''))

    def python(self, script):
        # Do not keep a loaded DLL open in the unittest process on Windows.
        self.host(sys.executable, '-B', '-c', 'import messages as m\n' + script)

    def test_python_data_errors_thread_isolation_and_recovery(self):
        self.python(r'''
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
import threading
assert m.add(-(2**63), 1) == -(2**63) + 1
assert m.enabled() is True and m.ping() is None and m.ratio(6.5, 2) == 3.25
assert m.raw(b'\xff\x00\x01') == b'\x00\x01'
assert m.raw(b'A') == b'' and m.find(b'\xff\0a', b'\0') == 1
assert m.message('привет 🍵', True) == 'Привет, привет 🍵!'
assert m.surround('ёж', 5000) == '<' * 5000 + 'ёж' + '>' * 5000
for fn, args, status, reason in [
    (m.add, (2**63 - 1, 1), 2, 'overflow'),
    (m.message, ('\0', False), 1, 'UTF-8'),
    (m.raw, (b'',), 2, 'out of bounds'),
    (m.ratio, (3.0, 0), 2, 'деление на ноль'),
    (m.message, ('', False), 3, 'пустая строка'),
    (m.fail, ('🚃' * 1024,), 3, '🚃' * 255),
]:
    try: fn(*args)
    except m.SakustError as e: assert e.status == status and reason in str(e), e
    else: raise AssertionError('missing failure')
    assert m.add(21, 21) == 42 and m._error() == b''
for fn, args, error in [(m.add, (2**63, 0), OverflowError), (m.add, (True, 1), TypeError),
                        (m.message, ('text', 1), TypeError), (m.raw, ('text',), TypeError)]:
    try: fn(*args)
    except error: pass
    else: raise AssertionError('missing argument error')
assert not hasattr(m._lib, 'sakust_messages_hidden')
assert not hasattr(m._lib, 'sakust_messages_private')
barrier = threading.Barrier(8, timeout=20)
def run(i):
    for j in range(120):
        value = f'{i} 🚲 {j}'
        try: m.fail(value)
        except m.SakustError as e: assert str(e) == value
        barrier.wait()
        assert m._error() == value.encode()
        assert m.message(value, True) == 'Привет, ' + value + '!'
        assert m._error() == b''
with ThreadPoolExecutor(max_workers=8) as pool:
    list(pool.map(run, range(8)))
''')

    def test_python_fixed_width_limits_before_ctypes_and_fallible_widening(self):
        self.python(r'''
for signed in (False, True):
    for bits in (8, 16, 32):
        echo = getattr(m, 'echo_' + ('i' if signed else 'u') + str(bits))
        low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
        for n in (low, 0, 1, high):
            result = echo(n)
            assert type(result) is int and result == n
        for value, failure in [(low - 1, OverflowError), (high + 1, OverflowError), (2**120, OverflowError),
                               (True, TypeError), (1.0, TypeError), ('1', TypeError)]:
            try: echo(value)
            except failure: pass
            else: raise AssertionError((echo, value, failure))
for args, status in [((1, 0, False), 3), ((0, -1, True), 2), ((4294967295, 1, True), 2)]:
    try: m.adjust(*args)
    except m.SakustError as e: assert e.status == status
    else: raise AssertionError(('expected error', args))
    assert m.adjust(4294967295, -1, True) == 4294967294
''')

    def test_cleanup_after_return_and_assertion(self):
        self.python(r'''
from pathlib import Path
import sqlite3
path = Path('вход 🐈.txt')
path.write_bytes('сохранить 🐈\r\n'.encode() + b'abc\n' * 20000)
for _ in range(20):
    try: m.abandoned(str(path), True)
    except m.SakustError as e: assert 'cancelled' in str(e)
    else: raise AssertionError('runtime assertion lost')
    assert m.abandoned(str(path), False) == 'сохранить 🐈'
    assert not list(Path('.').glob('pending*'))
    db = sqlite3.connect('data.sqlite', timeout=0)
    db.execute('BEGIN IMMEDIATE')
    db.close()
path.unlink()
Path('data.sqlite').unlink()
''')

    def test_cpp_abi_slices_bounds_and_buffer_lifetime(self):
        header = self.binary.with_suffix('.h').name
        code = f'#include "{header}"\n#include "{header}"\n' + r'''
#include <cassert>
#include <cstring>
int main() {
    int64_t n = 99;
    uint32_t id = 0;
    int8_t delta = 0;
    assert(sakust_messages_echo_i8(INT8_MIN, &delta) == SAKUST_OK && delta == INT8_MIN);
    assert(sakust_messages_adjust(UINT32_MAX, -1, 1, &id) == SAKUST_OK && id == UINT32_MAX - 1);
    assert(sakust_messages_adjust(UINT32_MAX, 1, 1, &id) == SAKUST_RUNTIME_ERROR && !id);
    assert(sakust_messages_adjust(1, 1, 0, &id) == SAKUST_ERR && !id);
    assert(sakust_messages_add(1, 3, nullptr) == SAKUST_BAD_ARGUMENT);
    assert(sakust_messages_add(INT64_MAX, 1, &n) == SAKUST_RUNTIME_ERROR && !n);
    assert(strstr(sakust_messages_last_error(), "overflow"));
    assert(sakust_messages_find(nullptr, 0, nullptr, 0, &n) == SAKUST_OK && n == 0);
    assert(sakust_messages_find(nullptr, 1, nullptr, 0, &n) == SAKUST_BAD_ARGUMENT);
    const uint8_t b[] = {0xff, 0x00, 0x61, 0xff};
    assert(sakust_messages_find(b, SIZE_MAX, b, 0, &n) == SAKUST_BAD_ARGUMENT);
    sakust_buffer reply = {};
    assert(sakust_messages_message("\xc0\x80", 2, 0, &reply) == SAKUST_BAD_ARGUMENT);
    assert(sakust_messages_message("x", 1, 2, &reply) == SAKUST_BAD_ARGUMENT);
    char text[] = {'x', 'a', 'b', 'c', 'd'};
    assert(sakust_messages_message(text + 1, 3, 0, &reply) == SAKUST_OK);
    memset(text, 0, sizeof(text));
    assert(sakust_messages_ping() == SAKUST_OK);
    assert(reply.length == 3 && !memcmp(reply.data, "abc\0", 4));
    sakust_messages_buffer_free(&reply);
    assert(!reply.data && !reply.length);
    sakust_messages_buffer_free(&reply);
    sakust_messages_buffer_free(nullptr);
    assert(sakust_messages_surround("abc", 3, 10, &reply) == SAKUST_OK);
    assert(sakust_messages_ping() == SAKUST_OK);
    assert(reply.length == 23 && !memcmp(reply.data, "<<<<<<<<<<abc>>>>>>>>>>\0", 24));
    sakust_messages_buffer_free(&reply);
    assert(sakust_messages_raw(b, sizeof(b), &reply) == SAKUST_OK);
    assert(reply.length == 3 && !memcmp(reply.data, b + 1, 3));
    sakust_messages_buffer_free(&reply);
}
'''
        (self.folder / 'host.cpp').write_text(code, 'ascii')
        if os.name == 'nt':
            cmd = [shutil.which('cl.exe', path=self.env['PATH']), '/nologo', '/std:c++17', '/EHsc',
                   'host.cpp', 'messages.lib', '/Fe:host.exe']
        else:
            cmd = [os.environ.get('CXX', 'c++'), '-std=c++17', 'host.cpp', '-L.', '-lmessages', '-o', 'host.exe']
        subprocess.run(cmd, cwd=self.folder, env=self.env, timeout=90, check=True)
        self.host(self.folder / 'host.exe')

    @unittest.skipUnless(shutil.which('rustc'), 'requires rustc')
    def test_rust_checked_bindings(self):
        (self.folder / 'client.rs').write_text('#[path="messages.rs"]\n' + r'''
#[allow(dead_code)] mod chat;
fn main() {
    assert_eq!(chat::message("мир", true).unwrap(), "Привет, мир!");
    assert_eq!(chat::message("", false).unwrap_err(), "пустая строка");
    assert_eq!(chat::raw(b"\xff\x00ab").unwrap(), b"\x00ab");
    assert!(chat::raw(b"").is_err());
    assert_eq!(chat::ratio(9.0, 2).unwrap(), 4.5);
    assert!(chat::ratio(3.5, 0).unwrap_err().contains("деление на ноль"));
    assert_eq!(chat::add(i64::MAX, 1).unwrap_err(), "Int addition overflow");
    assert_eq!(chat::add(4, 7).unwrap(), 11);
    assert!(chat::enabled().unwrap());
    assert_eq!(chat::ping(), Ok(()));
    assert_eq!(chat::echo_u8(u8::MAX), Ok(u8::MAX));
    assert_eq!(chat::echo_i8(i8::MIN), Ok(i8::MIN));
    assert_eq!(chat::echo_u16(u16::MAX), Ok(u16::MAX));
    assert_eq!(chat::echo_i16(i16::MIN), Ok(i16::MIN));
    assert_eq!(chat::echo_u32(u32::MAX), Ok(u32::MAX));
    assert_eq!(chat::echo_i32(i32::MIN), Ok(i32::MIN));
    assert_eq!(chat::adjust(u32::MAX, -1, true), Ok(u32::MAX - 1));
    assert!(chat::adjust(0, -1, true).is_err());
    assert_eq!(chat::adjust(0, 1, false).unwrap_err(), "rejected");
    assert_eq!(chat::find(b"ABC", b"AB").unwrap(), 0);
}
''', 'utf-8')
        subprocess.run([shutil.which('rustc'), '--edition=2021', 'client.rs', '-L', 'native=.', '-l',
                        'dylib=messages', '-o', 'client.exe'], cwd=self.folder, env=self.env, check=True, timeout=120)
        self.host(self.folder / 'client.exe')

    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'), 'requires 64-bit JDK 22+')
    def test_java_ffm_typed_calls_virtual_threads_and_close(self):
        version = subprocess.check_output(['javac', '-version'], stderr=subprocess.STDOUT, text=True)
        major = re.search(r'javac (\d+)', version)
        if not major or int(major[1]) < 22:
            self.skipTest('requires JDK 22+')
        self.host(shutil.which('javac'), '--release', '22', '-encoding', 'UTF-8', '-d', '.',
                  'SakustMessages.java', ROOT / 'tests/java/Host.java')
        self.host(shutil.which('java'), '--enable-native-access=ALL-UNNAMED', '-cp', '.', 'Host', self.binary)

    def test_java_package_and_name_diagnostics_do_not_change_host_files(self):
        path = self.folder / 'single.sak'
        path.write_text('pub func show() {} pub func close() {} pub func class() {}', 'utf-8')
        for kw, reason in [({'java_package': 'demo'}, '--java'), ({'java': True, 'emit_c': True}, '--emit-c'),
                           *[({'java': True, 'java_package': x}, 'package')
                             for x in ['java.system', 'my..demo', 'demo.42', 'bad.package', 'x/y', '']]]:
            with self.subTest(kw=kw), self.assertRaisesRegex(NativeCompilerError, reason):
                build_library(path, ('show',), **kw)
        for name in ('close', 'class'):
            with self.assertRaisesRegex(NativeCompilerError, 'reserved Java binding'):
                build_library(path, (name,), java=True)
        results = build_library(path, ('show',), name='my_tools', java=True, java_package='test.demo')
        self.assertEqual(results[-1].name, 'SakustMyTools.java')
        self.assertIn('package test.demo;', results[-1].read_text('utf-8'))

    def test_java_checks_public_and_native_argument_slot_limits(self):
        path = self.folder / 'wide.sak'
        for kind, count in [('U32', 128), ('String', 85)]:
            args = ', '.join(f'x{i}: {kind}' for i in range(count))
            path.write_text(f'pub func many({args}) {{}}', 'ascii')
            with self.subTest(kind=kind), self.assertRaisesRegex(NativeCompilerError, 'too many Java'):
                build_library(path, ('many',), java=True)

    def test_package_and_bounded_transcript(self):
        path = self.folder / (('' if os.name == 'nt' else 'lib') + 'chat_search' + SUFFIX)
        build_library(ROOT / 'examples/chat_search', ('first', 'recent'), path, python=True)
        self.host(sys.executable, '-B', '-c', r'''
import chat_search as s, json
from pathlib import Path
assert s.first('📩: ABC', 'ABC') == 6
p = Path('messages.log')
texts = [f'item {i}: "🐈"\t{chr(65+i%20)}' for i in range(45000)]
p.write_bytes('\r\n'.join(texts).encode())
assert json.loads(s.recent(str(p), 'item', 7)) == texts[-7:][::-1]
assert json.loads(s.recent(str(p), 'not here', 1)) == []
p.write_bytes(b'first\n\xff')
for count, expected in [(1, 'line 2'), (0, 'limit'), (101, 'limit')]:
    try: s.recent(str(p), '', count)
    except s.SakustError as e: assert e.status == 3 and expected in str(e)
    else: raise AssertionError('missing diagnostic')
''')

    def test_errored_calls_release_all_allocations_in_c_host(self):
        path = self.folder / 'memory.sak'
        path.write_text('''pub func convert(x: Int) -> Bytes {return bytes_from([1, 3, x]);}''', 'ascii')
        c, header = build_library(path, ('convert',), path.with_suffix('.c'), emit_c=True)
        self.assertNotIn('int main(', c.read_text('ascii'))
        self.assertIn('sakust_memory_convert', header.read_text('ascii'))
        # The C host links the emitted translation unit directly, with a live
        # allocation meter. Both runtime errors and successful calls must clean up.
        unit = self.folder / 'measured.c'
        unit.write_text((ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + c.read_text('ascii') + r'''
int main(void) {
    for (int i = 0; i < 50000; ++i) {
        sakust_buffer out = {0};
        if (sakust_memory_convert(256, &out) != SAKUST_RUNTIME_ERROR || out.data || meter_live) return 1;
        if (sakust_memory_convert(255, &out) || out.length != 3 || out.data[2] != 255) return 2;
        sakust_memory_buffer_free(&out);
        if (meter_live) return 3;
    }
    return 0;
}
''', 'ascii')
        from sakust.native import compile_c_file
        exe = self.folder / 'meter.exe'
        compile_c_file(unit, exe)
        p = subprocess.run([exe], capture_output=True, cwd=self.folder, timeout=20)
        self.assertEqual((p.returncode, p.stdout), (0, b''), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_explicit_selection_and_unsupported_signatures(self):
        path = self.folder / 'invalid.sak'
        for source, exports, message in [
            ('func f() {}', ('f',), 'public'), ('pub func f() {}', (), 'select'),
            ('pub func f() {}', ('f', 'f'), 'duplicate'),
            ('pub func f<T>(x: T) -> T {return x;}', ('f',), 'concrete'),
            ('pub func f(data: Array<Int>) {}', ('f',), 'parameter'),
            ('pub func f() -> Array<Int> {return [];}', ('f',), 'return'),
            ('import std.http; pub func f() {}', ('f',), 'std.http'),
            ('pub func last_error() {}', ('last_error',), 'reserved'),
            ('import std.result; pub func f() -> Result<Int, Int> {return ::Ok(0);}', ('f',), 'return'),
        ]:
            path.write_text(source, 'ascii')
            with self.subTest(source=source), self.assertRaisesRegex(NativeCompilerError, message):
                build_library(path, exports)
        with self.assertRaisesRegex(NativeCompilerError, '--name'):
            build_library(self.src, ('ping',), name='bad-name')
        with self.assertRaisesRegex(ProjectError, 'src/lib.sak'):
            build_library(ROOT / 'examples/inbox', ('main',))

    def test_failed_build_does_not_replace_source_or_previous_outputs(self):
        old = {f: f.read_bytes() for f in self.folder.glob(self.binary.stem + '.*')}
        with patch('sakust.compiler.compile_c_file', side_effect=NativeCompilerError('link failed')):
            with self.assertRaisesRegex(NativeCompilerError, 'link failed'):
                build_library(self.src, ('add',), self.binary)
        self.assertEqual({f: f.read_bytes() for f in old}, old)
        with self.assertRaisesRegex(NativeCompilerError, 'expected a'):
            build_library(self.src, ('add',), self.src)
        self.assertEqual(self.src.read_text('utf-8'), SOURCE)
        self.assertEqual(list(self.folder.glob('.sakust-lib-*')), [])
