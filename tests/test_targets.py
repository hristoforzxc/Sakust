import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TargetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / 'main.sak'
        self.source.write_text('func main() { print("hello"); }', encoding='utf-8')

    def cli(self, *args, code=0, env=None):
        result = subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT,
                                env=env, capture_output=True, timeout=180)
        self.assertEqual(result.returncode, code, result.stderr.decode(errors='replace'))
        return result

    def test_emit_c_can_be_compiled_without_the_project(self):
        from sakust.native import compile_c_file
        out = self.root / 'program.c'
        exe = self.root / 'program.exe'
        self.cli('emit-c', self.source, '-o', out)
        self.assertEqual(out.read_bytes(), self.cli('emit-c', self.source).stdout)
        compile_c_file(out, exe)
        self.assertEqual(subprocess.check_output([exe]), b'hello\n')

    def test_structs_can_embed_later_and_imported_types_by_value(self):
        (self.root / 'lib.sak').write_text('pub struct Item { value: Int; }', encoding='utf-8')
        self.source.write_text('''
            import lib;
            struct Envelope { payload: Payload; }
            struct Payload { item: lib.Item; }
            func main() {
                let x = Envelope {payload: Payload {item: lib.Item {value: 42}}};
                print(x.payload.item.value);
            }
        ''', encoding='utf-8')
        self.assertEqual(self.cli('run', self.source).stdout, b'42\n')

    def test_target_without_compiler_has_actionable_error(self):
        missing = str(self.root / 'missing-zig')
        result = self.cli('build', self.source, '--target', 'linux-x64', code=1,
                          env={**os.environ, 'SAKUST_ZIG': missing})
        self.assertIn(b'SAKUST_ZIG', result.stderr)
        self.assertFalse(self.source.with_suffix('').exists())

    def test_output_cannot_replace_source_or_import(self):
        lib = self.root / 'lib.sak'
        lib.write_text('pub func hello() {}', encoding='utf-8')
        self.source.write_text('import lib; func main() { lib.hello(); }', encoding='utf-8')
        for command, path in [('emit-c', self.source), ('build', lib)]:
            data = path.read_bytes()
            result = self.cli(command, self.source, '-o', path, code=1)
            self.assertIn(b'source', result.stderr)
            self.assertEqual(path.read_bytes(), data)
