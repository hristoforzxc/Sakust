"""Opaque Sakust state in C, C++, Python, Rust, Java and WebAssembly hosts."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from sakust.library import SUFFIX, build_library
from sakust.native import NativeCompilerError, _compiler_environment, compile_c_file


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'
SOURCE = TESTS / 'handles.sak'
EXPORTS = ('create', 'try_create', 'label', 'fetch', 'replace_data', 'change', 'fail', 'crash', 'ping')
PREFIX = '' if os.name == 'nt' else 'lib'
NODE = shutil.which('node')
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
TSC = os.environ.get('SAKUST_TSC')


class HandleSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust handle ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.src = self.folder / 'sample.sak'

    def test_invalid_layout_arity_and_resource_lifetimes(self):
        value = 'pub struct Index { n: Int; } '
        ctor = 'pub func init() -> Index {return Index { n: 1 };} '
        get = 'pub func read(x: Index) -> Int { return x.n; } '
        for source, exports, message in [
            (value + get, ('read',), 'constructor'),
            (value + ctor, ('init',), 'first parameter'),
            (value + ctor + 'pub func read(x: Int, h: Index) {}', ('init', 'read'), 'first and only'),
            (value + ctor + 'pub func read(x: Index, y: Index) {}', ('init', 'read'), 'first and only'),
            (value + ctor + 'pub func read(x: Index) -> Index {return x;}', ('init', 'read'), 'borrow'),
            (value + ctor + 'pub func handle_free(x: Index) {}', ('init', 'handle_free'), 'reserved'),
            ('pub enum Index { On; Off; } pub func f() {}', ('f',), 'public concrete'),
            ('struct Index { n: Int; } pub func f() {}', ('f',), 'public concrete'),
            ('pub struct Index<T> { n: T; } pub func f() {}', ('f',), 'public concrete'),
            ('pub func f() {}', ('f',), 'public concrete'),
            ('import std.fs; pub struct Index { files: Array<std.fs.Reader>; } pub func f() {}',
             ('f',), 'call-scoped resource'),
            ('import std.sqlite; enum Box { Value(std.sqlite.Database); } '
             'pub struct Index { table: Map<Int, Array<Box>>; } pub func f() {}', ('f',), 'call-scoped resource'),
        ]:
            with self.subTest(source=source):
                self.src.write_text(source, 'ascii')
                with self.assertRaisesRegex(NativeCompilerError, message):
                    build_library(self.src, exports, handle='Index', emit_c=True)
                self.assertEqual(list(self.folder.iterdir()), [self.src])

    def test_scalar_root_in_package_and_conflicting_bindings(self):
        (self.folder / 'src').mkdir()
        (self.folder / 'sakust.toml').write_text('[package]\nname = "demo"\nversion = "0.1.0"\n', 'ascii')
        path = self.folder / 'src/lib.sak'
        path.write_text('''
            pub struct Index { n: Int; }
            pub func init(n: Int) -> Index { return Index { n: n }; }
            pub func read(x: Index) -> Int { return x.n; }
            pub func sk_release(x: Index) {}
            pub func SakustHandle(x: Index) {}
        ''', 'ascii')
        for fn, host in [('sk_release', 'rust'), ('SakustHandle', 'python')]:
            with self.assertRaisesRegex(NativeCompilerError, 'reserved'):
                build_library(self.folder, ('init', fn), handle='Index', **{host: True})
        lib = self.folder / (PREFIX + 'demo' + SUFFIX)
        build_library(self.folder, ('init', 'read'), lib, handle='Index', python=True)
        subprocess.run([sys.executable, '-B', '-c',
                        'import demo as d\nwith d.init(-101) as h: assert d.read(h) == -101'],
                       cwd=self.folder, check=True, timeout=30)

    def test_same_handle_is_exclusive_and_another_can_progress(self):
        self.src.write_text('''
            pub struct State { value: Int; }
            extern func gate(action: Int) -> Int;
            pub func start(value: Int) -> State { return State { value: value }; }
            pub func paused(h: State) -> Int { return h.value + gate(1); }
            pub func get(h: State) -> Int { return h.value; }
            pub func signal(n: Int) -> Int { return gate(n); }
        ''', 'ascii')
        lib = self.folder / (PREFIX + 'sample' + SUFFIX)
        build_library(self.src, ('start', 'paused', 'get', 'signal'), lib, handle='State', python=True,
                      link_c=(TESTS / 'handle_gate.c',))
        subprocess.run([sys.executable, '-B', '-c', '''
from concurrent.futures import ThreadPoolExecutor
import time
import sample as s
with s.start(10) as one, s.start(20) as two, ThreadPoolExecutor(1) as pool:
    pending = pool.submit(s.paused, one)
    try:
        stop = time.monotonic() + 10
        while s.signal(0) != 1:
            assert time.monotonic() < stop
            time.sleep(0.001)
        for call in (lambda: s.get(one), one.close):
            try: call()
            except s.SakustError as error: assert error.status == 4 and 'busy' in str(error)
            else: raise AssertionError('busy state accepted')
        assert not one.closed and s.get(two) == 20
        two.close()
    finally:
        s.signal(2)
    assert pending.result(timeout=5) == 12 and s.get(one) == 10
'''], cwd=self.folder, check=True, timeout=30)

    def test_reentrant_adapter_cannot_replace_active_heap_or_jump_target(self):
        self.src.write_text('''
            pub struct Session { values: Array<Int>; }
            extern func callback(n: Int) -> Int;
            pub func start(n: Int) -> Session { return Session { values: [n] }; }
            pub func get(s: Session) -> Int { return s.values[0]; }
            pub func work(s: Session, fail: Bool) -> Int {
                var state = s.values;
                state[0] = state[0] + callback(state[0]);
                assert(!fail, "outer trap");
                return state[0];
            }
        ''', 'ascii')
        c, _ = build_library(self.src, ('start', 'get', 'work'), self.folder / 'export.c',
                             handle='Session', emit_c=True)
        unit = self.folder / 'host.c'
        unit.write_text('#define SK_GC_STRESS 1\n' + (TESTS / 'heap_meter.h').read_text('ascii') +
                        '\n' + c.read_text('ascii') + r'''
static uint64_t active, other;
static int callbacks;
int64_t sakust_ffi_callback(int64_t n) {
    int64_t result = -8;
    uint64_t fresh = 7;
    if (sakust_sample_get(active, &result) != SAKUST_BUSY || result != -8) return -1;
    if (sakust_sample_get(other, &result) != SAKUST_BUSY || result != -8) return -1;
    if (sakust_sample_start(n, &fresh) != SAKUST_BUSY || fresh != 7) return -1;
    if (sakust_sample_handle_free(active) != SAKUST_BUSY) return -1;
    if (sakust_sample_handle_free(other) != SAKUST_BUSY) return -1;
    callbacks++;
    return n;
}
int main(void) {
    int64_t value = 0;
    if (sakust_sample_start(21, &active) || sakust_sample_start(37, &other)) return 1;
    size_t original = meter_live;
    if (sakust_sample_work(active, 0, &value) || value != 42 || callbacks != 1) return 2;
    if (sakust_sample_get(active, &value) || value != 42 || meter_live != original) return 3;
    if (sakust_sample_work(active, 1, &value) != SAKUST_RUNTIME_ERROR || callbacks != 2) return 4;
    if (!strstr(sakust_sample_last_error(), "outer trap") || value) return 5;
    if (sakust_sample_handle_free(active) != SAKUST_BAD_ARGUMENT) return 6;
    if (sakust_sample_get(other, &value) || value != 37) return 7;
    if (sakust_sample_handle_free(other) || meter_live) return 8;
    return 0;
}
''', 'ascii')
        exe = unit.with_suffix('.exe')
        compile_c_file(unit, exe)
        result = subprocess.run([exe], capture_output=True, cwd=self.folder, timeout=30)
        self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
        self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_call_scoped_files_and_databases_do_not_survive_in_live_state(self):
        self.src.write_text('''
            import std.fs;
            import std.sqlite;
            import std.result;
            pub struct Live { saved: Array<Bytes>; }
            pub func create() -> Live { return Live { saved: [encode_utf8("old")] }; }
            pub func fetch(state: Live) -> Bytes { return state.saved[0]; }
            pub func update(state: Live, mode: Int) -> std.result.Result<Int, String> {
                let reader = std.fs.open("original");
                let staged = std.fs.stage("next");
                let db = std.sqlite.open("test.sqlite");
                assert(reader.ok && staged.ok && db.ok, "open");
                assert(std.sqlite.begin(db.value).ok, "exclusive writer");
                let part = std.fs.read(reader.value, 65536);
                assert(part.ok && std.fs.write(staged.value, part.value).ok, "copy");
                var saved = state.saved;
                saved[0] = slice(part.value, 1, len(part.value));
                if mode == 1 { return ::Err("rejected"); }
                assert(mode == 0, "broken");
                return ::Ok(len(part.value));
            }
        ''', 'ascii')
        name = PREFIX + 'sample' + SUFFIX
        build_library(self.src, ('create', 'update', 'fetch'), self.folder / name, handle='Live', python=True)
        subprocess.run([sys.executable, '-B', '-c', '''
from contextlib import closing
from pathlib import Path
import sample as s, sqlite3
state = s.create()
with s.create() as second:
    for mode in (0, 1, 0, 1, 2):
        data = bytes([mode + 1]) * 65536
        source = Path('original')
        source.write_bytes(data)
        try:
            count = s.update(state, mode)
        except s.SakustError as exc:
            assert mode and exc.status == (3 if mode == 1 else 2), exc
        else:
            assert not mode and count == len(data)
        source.unlink()
        with closing(sqlite3.connect('test.sqlite', timeout=0)) as db:
            db.execute('BEGIN IMMEDIATE')
            db.rollback()
        assert not Path('next').exists() and not list(Path('.').glob('*next*'))
        assert state.closed == (mode == 2)
        if not state.closed:
            # Ordinary Err keeps the changes made by Sakust. Transactional
            # semantics are a property of the user function, not the ABI.
            assert s.fetch(state) == data[1:]
        assert s.fetch(second) == b'old'
state.close()
'''], cwd=self.folder, timeout=30, check=True)

    def test_native_snapshot_ownership_and_deferred_mutation(self):
        self.src.write_text('''
            import std.result;
            pub struct Table { rows: Array<U8>; }
            pub func create(n: Int) -> Table {
                let rows: Array<U8> = array_filled(n, 50);
                return Table { rows: rows };
            }
            func change(v: Table, fail: Bool) {
                var rows = v.rows;
                rows[0] = 7;
                let after = copy_text("later allocation");
                assert(!fail, after);
            }
            pub func saved(v: Table) -> Bytes { return bytes_from(v.rows); }
            pub func checked(v: Table, fail: Bool) -> Result<Bytes, String> {
                defer change(v, fail);
                return ::Ok(bytes_from(v.rows));
            }
            pub func internal(v: Table) -> Bytes {
                let old = saved(v);
                change(v, false);
                return slice(old, 0, 2);
            }
        ''', 'ascii')
        c, _ = build_library(self.src, ('create', 'saved', 'checked', 'internal'),
                             self.folder / 'export.c', handle='Table', emit_c=True)
        unit = self.folder / 'host.c'
        # Two 256 KiB images fit. A third full copy cannot fit.
        unit.write_text('#define SK_GC_STRESS 1\n#define HEAP_LIMIT 530000\n' +
                        (TESTS / 'heap_meter.h').read_text('ascii') + '\n' + c.read_text('ascii') + r'''
int main(void) {
    uint64_t id = 0;
    sakust_buffer out = {0};
    if (sakust_sample_create(262144, &id)) return 1;
    size_t original = meter_live;
    if (sakust_sample_checked(id, 0, &out) || out.length != 262144 || out.data[0] != 50) return 2;
    if (out.data[out.length] != 0 || out.data[262143] != 50) return 3;
    sakust_sample_buffer_free(&out);
    for (int i = 0; i < 128; i++) {
        if (sakust_sample_saved(id, &out) || out.data[0] != 7 || out.data[262143] != 50) return 4;
        out.data[0] = 0;
        out.data[262143] = 0;
        sakust_sample_buffer_free(&out);
        if (meter_live != original) return 5;
    }
    if (sakust_sample_checked(id, 1, &out) != SAKUST_RUNTIME_ERROR || out.data || meter_live) return 6;
    if (sakust_sample_create(262144, &id) || sakust_sample_internal(id, &out)) return 7;
    if (sakust_sample_handle_free(id) || out.length != 2 || memcmp(out.data, "22", 3)) return 8;
    sakust_sample_buffer_free(&out);
    return meter_live ? 9 : 0;
}
''', 'ascii')
        exe = unit.with_suffix('.exe')
        compile_c_file(unit, exe)
        result = subprocess.run([exe], capture_output=True, cwd=self.folder, timeout=30)
        self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
        self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_gc_stress_interior_views_cycles_oom_and_release(self):
        c, _ = build_library(SOURCE, EXPORTS, self.folder / 'cache.c', handle='Cache', emit_c=True)
        source = c.read_text('ascii')
        for stress in (False, True):
            with self.subTest(stress=stress):
                unit = self.folder / 'measured.c'
                unit.write_text(('\n#define SK_GC_STRESS 1\n' if stress else '') +
                                (TESTS / 'heap_meter.h').read_text('ascii') + r'''
static int block_resize;
#undef calloc
#define calloc(n, width) ((block_resize && (n) == 128 && (width) == sizeof(void *)) ? NULL : meter_zero(n, width))
''' + source + '\n' +
                                (TESTS / 'handle_meter.c').read_text('ascii'), 'ascii')
                exe = unit.with_suffix('.exe')
                compile_c_file(unit, exe)
                result = subprocess.run([exe], capture_output=True, cwd=self.folder, timeout=30)
                self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
                self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\s*$')


class NativeHandleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust handles ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.binary = cls.folder / (PREFIX + 'handles' + SUFFIX)
        args = [flag for name in EXPORTS for flag in ('--export', name)]
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'lib', SOURCE, '--handle', 'Cache', *args,
                        '--python', '--rust', '--java', '-o', cls.binary], cwd=ROOT, check=True, timeout=120)
        cls.env = dict(_compiler_environment()) if os.name == 'nt' else dict(os.environ)
        cls.env.update(PYTHONUTF8='1', LD_LIBRARY_PATH=str(cls.folder), DYLD_LIBRARY_PATH=str(cls.folder))

    def run_host(self, *cmd):
        result = subprocess.run(cmd, cwd=self.folder, env=self.env, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))

    def test_python_ownership_gc_and_threads(self):
        shutil.copyfile(TESTS / 'handle_host.py', self.folder / 'client.py')
        self.run_host(sys.executable, '-B', 'client.py')

    def test_cpp_threads(self):
        name = self.binary.with_suffix('.h').name
        (self.folder / 'host.cpp').write_text(f'#include "{name}"\n#include "{name}"\n' +
                                             (TESTS / 'handle_host.cpp').read_text('ascii'), 'ascii')
        if os.name == 'nt':
            self.run_host(shutil.which('cl.exe', path=self.env['PATH']), '/nologo', '/std:c++17', '/EHsc',
                          'host.cpp', 'handles.lib', '/Fe:host.exe')
        else:
            self.run_host(os.environ.get('CXX', 'c++'), '-std=c++17', '-pthread', 'host.cpp', '-L.',
                          '-lhandles', '-o', 'host.exe')
        self.run_host(self.folder / 'host.exe')

    @unittest.skipUnless(shutil.which('rustc'), 'requires Rust')
    def test_rust_unique_state(self):
        shutil.copyfile(TESTS / 'handle_host.rs', self.folder / 'host.rs')
        self.run_host(shutil.which('rustc'), '--edition=2021', 'host.rs', '-L', 'native=.', '-l',
                      'dylib=handles', '-o', 'rust_host.exe')
        self.run_host(self.folder / 'rust_host.exe')

    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'), 'requires 64-bit JDK 22+')
    def test_java_handle_scope_and_virtual_threads(self):
        version = subprocess.check_output(['javac', '-version'], stderr=subprocess.STDOUT, text=True)
        major = re.search(r'javac (\d+)', version)
        if not major or int(major[1]) < 22:
            self.skipTest('requires JDK 22+')
        self.run_host(shutil.which('javac'), '--release', '22', '-encoding', 'UTF-8', '-d', '.',
                      'SakustHandles.java', TESTS / 'java/HandleHost.java')
        self.run_host(shutil.which('java'), '--enable-native-access=ALL-UNNAMED', '-cp', '.', 'HandleHost', self.binary)


@unittest.skipUnless(NODE and ZIG, 'requires Node.js and Zig')
class WebHandleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust handle js ')
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        build_library(SOURCE, EXPORTS, cls.folder / 'handles.wasm', js=True, handle='Cache')

    def test_js_recovery_ownership_and_growing_memory(self):
        shutil.copyfile(TESTS / 'handle_host.mjs', self.folder / 'host.mjs')
        subprocess.run([NODE, 'host.mjs'], cwd=self.folder, timeout=90, check=True)

    @unittest.skipUnless(TSC, 'set SAKUST_TSC to typescript/bin/tsc')
    def test_typescript_handle_type(self):
        shutil.copyfile(TESTS / 'handles_types.mts', self.folder / 'types.mts')
        subprocess.run([NODE, TSC, '--strict', '--noEmit', '--module', 'NodeNext', '--target', 'ES2022',
                        'types.mts'], cwd=self.folder, timeout=90, check=True)
