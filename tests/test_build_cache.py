import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from sakust import native
from sakust.build_cache import _key
from sakust.compiler import build_executable, compile_source_file, run_executable
from sakust.project import Project, ProjectError
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]


class BuildCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / 'кэш builds'
        self.source = self.root / 'main.sak'
        self.source.write_text('import util; func main() -> Int { return util.value() + arg_count(); }')
        self.lib = self.root / 'util.sak'
        self.lib.write_text('pub func value() -> Int { return 21; }')
        self.out = self.root / 'app.exe'

    def build(self, output=None):
        return build_executable(compile_source_file(self.source), output or self.out, cache_dir=self.cache)

    def exit(self, program):
        return subprocess.run([program], capture_output=True, timeout=20).returncode

    def test_changed_import_with_same_size_and_timestamp_and_restored_contents(self):
        original = self.lib.read_bytes()
        stat = self.lib.stat()
        with patch.object(native, '_invoke', wraps=native._invoke) as invoke:
            self.assertEqual(self.exit(self.build()), 21)
            self.out.write_bytes(b'damaged output')
            self.assertEqual(self.exit(self.build()), 21)
            self.assertEqual(self.exit(self.build(self.root / 'other.exe')), 21)
            program = compile_source_file(self.source)
            self.assertEqual(run_executable(program, ['a', 'b'], cache_dir=self.cache), 23)
            self.assertEqual(invoke.call_count, 1)
            self.lib.write_bytes(original.replace(b'21', b'42'))
            os.utime(self.lib, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertEqual(self.exit(self.build()), 42)
            self.lib.write_bytes(original)
            self.assertEqual(self.exit(self.build()), 21)
            self.assertEqual(invoke.call_count, 2)
            with self.assertRaisesRegex(native.NativeCompilerError, 'overwrite'):
                self.build(self.lib)
            self.assertEqual(self.lib.read_bytes(), original)
            self.lib.write_bytes(original.replace(b'21', b'true'))
            with self.assertRaises(CompileError):
                self.build()
            self.assertEqual(invoke.call_count, 2)

    def test_hit_still_checks_dependency_lock(self):
        for name in ('util', 'demo'):
            folder = self.root / name
            (folder / 'src').mkdir(parents=True)
            (folder / 'sakust.toml').write_text(
                f'[package]\nname="{name}"\nversion="1.0.0"\n[dependencies]\n' +
                ('util={path="../util"}\n' if name == 'demo' else ''))
        lib = self.root / 'util/src/lib.sak'
        lib.write_bytes(self.lib.read_bytes())
        (folder / 'src/main.sak').write_bytes(self.source.read_bytes())
        Project(folder).write_lock()
        self.source = folder
        self.assertEqual(self.exit(self.build()), 21)
        lib.write_bytes(lib.read_bytes().replace(b'21', b'42'))
        with self.assertRaisesRegex(ProjectError, 'stale'):
            self.build()
        self.assertEqual(self.exit(self.out), 21)
        Project(folder).write_lock()
        self.assertEqual(self.exit(self.build()), 42)

    def test_corruption_failed_build_and_unusable_cache(self):
        self.assertEqual(self.exit(self.build()), 21)
        (blob,) = self.cache.glob('*.sakbuild')
        saved = blob.read_bytes()
        blob.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        with patch.object(native, '_invoke', side_effect=native.NativeCompilerError('failed to link')):
            with self.assertRaisesRegex(native.NativeCompilerError, 'failed to link'):
                self.build()
        self.assertEqual(self.exit(self.out), 21)
        with patch.object(native, '_invoke', wraps=native._invoke) as invoke:
            self.assertEqual(self.exit(self.build()), 21)
            self.assertEqual(self.exit(self.build()), 21)
            self.assertEqual(invoke.call_count, 1)
        self.cache = self.root / 'file'
        self.cache.write_bytes(b'leave me alone')
        self.assertEqual(self.exit(self.build()), 21)
        self.assertEqual(self.cache.read_bytes(), b'leave me alone')

    def test_compiler_options_environment_and_embedded_runtime_affect_key(self):
        compiler = self.root / 'compiler'
        compiler.write_bytes(b'tool')
        generated = self.root / 'generated.c'
        generated.write_bytes(b'int main(void) { return 1; }')
        args = [str(compiler), '-O2', str(generated), '-o', str(self.out)]
        key = _key(generated, self.out, args, {})
        self.assertNotEqual(key, _key(generated, self.out, [*args, '-pthread'], {}))
        self.assertNotEqual(key, _key(generated, self.out, args, {'INCLUDE': 'sdk2'}))
        generated.write_bytes(b'int main(void) { return 2; }')
        self.assertNotEqual(key, _key(generated, self.out, args, {}))
        generated.write_bytes(b'int main(void) { return 1; }')
        compiler.write_bytes(b'new tool')
        self.assertNotEqual(key, _key(generated, self.out, args, {}))

    def test_cli_reuses_across_processes_and_passes_arguments(self):
        def cli(*args):
            return subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT,
                                  capture_output=True, timeout=90)
        first = cli('build', self.source, '-o', self.out, '--cache-dir', self.cache)
        self.assertEqual(first.returncode, 0, first.stderr)
        (entry,) = self.cache.glob('*.sakbuild')
        before = entry.stat().st_mtime_ns
        run = cli('run', '--cache-dir', self.cache, self.source, '--', '--cache-dir', 'value')
        self.assertEqual((run.returncode, run.stdout, run.stderr), (23, b'', b''))
        self.assertEqual(list(self.cache.iterdir()), [entry])
        self.assertEqual(before, entry.stat().st_mtime_ns)
        self.assertEqual(self.exit(self.out), 21)

    def test_adapters_are_always_recompiled(self):
        self.source.write_text('extern func value() -> Int; func main() -> Int { return value(); }')
        adapter = self.root / 'adapter.c'
        for value in (33, 34):
            adapter.write_text(f'int64_t sakust_ffi_value(void) {{ return {value}; }}')
            app = build_executable(compile_source_file(self.source), self.out,
                                   link_c=(adapter,), cache_dir=self.cache)
            self.assertEqual(self.exit(app), value)
        self.assertFalse(self.cache.exists())

    def test_parallel_writers_publish_complete_entries(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.build, [self.root / 'a.exe', self.root / 'b.exe']))
        self.assertEqual([self.exit(app) for app in results], [21, 21])
        with patch.object(native, '_invoke', side_effect=AssertionError('must hit')):
            self.assertEqual(self.exit(self.build()), 21)
        self.assertEqual(len(list(self.cache.iterdir())), 1)
