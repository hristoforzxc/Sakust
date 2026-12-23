"""Read a process's environment without confusing empty and missing values."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust env ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.probe = self.root / 'main.sak'
        self.probe.write_bytes((ROOT / 'tests/env_probe.sak').read_bytes())

    def build_probe(self):
        program = compile_source_file(self.probe)
        c, exe = self.root / 'probe.c', self.root / 'probe.exe'
        c.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), encoding='ascii')
        program.link(c, exe, 'native', ())
        return exe

    def invoke(self, command, env=None, *, code=0, output='', error=''):
        run = subprocess.run(command, cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=30)
        self.assertEqual((run.returncode, run.stdout), (code, output.encode()), run.stderr)
        if error:
            self.assertIn(error.encode(), run.stderr)
        else:
            self.assertEqual(run.stderr, b'')

    def test_native_missing_empty_unicode_long_sliced_name_and_invalid_name(self):
        exe = self.build_probe()
        env = {**os.environ, 'SAKUST_ENV_EMPTY_TEST': '', 'Имя_🐈': 'чай 🐈\nnext=1',
               'SAKUST_ENV_LONG_TEST': 'é' * 2048}
        for name, expected in [
            ('SAKUST_ENV_UNSET_TEST', 'missing'), ('SAKUST_ENV_EMPTY_TEST', 'present:'),
            ('Имя_🐈', 'present:чай 🐈\nnext=1'), ('SAKUST_ENV_LONG_TEST', 'present:' + 'é' * 2048),
            ('SAKUST_ENV=INVALID', 'error:invalid environment variable name'),
        ]:
            with self.subTest(name=name):
                env.pop('SAKUST_ENV_UNSET_TEST', None)
                self.invoke([exe, name], env, output=expected + '\n')
        empty = self.probe.read_text('utf-8').replace('arg_at(0)', '""')
        self.probe.write_text(empty, 'utf-8')
        self.invoke([self.build_probe()], env, output='error:invalid environment variable name\n')

    @unittest.skipUnless(os.name == 'posix', 'raw POSIX environment bytes')
    def test_non_utf8_value_is_a_recoverable_error(self):
        exe = self.build_probe()
        self.invoke([exe, 'BAD'], {**os.environb, b'BAD': b'bad\xff'},
                    output='error:environment value is not valid UTF-8\n')

    @unittest.skipUnless(NODE and ZIG, 'requires Node.js WASI and Zig')
    def test_wasi_receives_only_environment_explicitly_passed_to_the_guest(self):
        wasm = build_executable(compile_source_file(self.probe), self.root / 'probe.wasm', 'wasm32-wasi')
        host = '''
            const [file, name, vars] = process.argv.slice(1);
            const { WASI } = require('node:wasi');
            const wasi = new WASI({ version: 'preview1', args: [file, name], env: JSON.parse(vars) });
            const moduleBytes = new WebAssembly.Module(require('node:fs').readFileSync(file));
            process.exitCode = wasi.start(new WebAssembly.Instance(moduleBytes, wasi.getImportObject()));
        '''
        env = {**os.environ, 'SAKUST_ENV_HOST_ONLY_TEST': 'host'}
        for key, values, expected in [('SAKUST_ENV_HOST_ONLY_TEST', {}, 'missing'),
                                      ('GUEST', {'GUEST': ''}, 'present:'),
                                      ('GUEST', {'GUEST': 'кот 🐈'}, 'present:кот 🐈')]:
            self.invoke([NODE, '--no-warnings', '-e', host, wasm, key, json.dumps(values)], env,
                        output=expected + '\n')

    def test_environment_reads_stay_on_the_calling_thread(self):
        self.probe.write_text('''import std.env;
            func worker(name: String) -> Bool { std.env.get(name); return true; }
            func main() { parallel_map(["HOME"], 2, worker); }
        ''', 'utf-8')
        with self.assertRaisesRegex(CompileError, r"parallel_map worker cannot call extern 'std.env.get'"):
            compile_source_file(self.probe)

    def test_jsonl_dir_accepts_environment_configuration_without_changing_argument_mode(self):
        exe = build_executable(compile_source_file(ROOT / 'examples/jsonl_dir.sak'), self.root / 'batch.exe')
        source, dest = self.root / 'выгрузки 🐈', self.root / 'итог.ndjson'
        source.mkdir()
        first, second = source / '01.jsonl', source / '02.jsonl'
        first.write_bytes(b'{"id":"007"}\n')
        second.write_bytes(b'{"id":"008"}\n')
        names = ('SAKUST_JSONL_INPUT', 'SAKUST_JSONL_OUTPUT', 'SAKUST_JSONL_POINTER')
        clean = {k: v for k, v in os.environ.items() if k.upper() not in names}
        config = {**clean, names[0]: str(source), names[1]: str(dest), names[2]: '/id'}
        self.invoke([exe, '--env'], clean, code=2, error=names[0])
        self.invoke([exe, '--env'], {**config, names[1]: ''}, code=2, error=names[1])
        self.invoke([exe, '--env'], {**config, names[1]: str(first)}, code=2, error='.ndjson')
        self.assertFalse(dest.exists())
        self.invoke([exe, '--env'], config)
        self.assertEqual(dest.read_bytes(), b'"007"\n"008"\n')
        second.write_bytes(b'{}\n')
        self.invoke([exe, '--env'], config, code=1, error='"02.jsonl": line 1: pointer')
        self.assertEqual(dest.read_bytes(), b'"007"\n"008"\n')
        self.assertEqual(set(source.iterdir()), {first, second})
        self.assertEqual(set(self.root.glob('*ndjson*')), {dest})
        self.invoke([exe, source, dest], {**config, names[0]: ''})
        expected = b'{"id":"007"}\n{}\n'
        self.assertEqual(dest.read_bytes(), expected)
        for optional in ({k: v for k, v in config.items() if k != names[2]}, {**config, names[2]: ''}):
            self.invoke([exe, '--env'], optional)
            self.assertEqual(dest.read_bytes(), expected)
