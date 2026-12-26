"""C adapter contract, with real translation units and an independent C compiler."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='sakust ffi ')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.src = self.root / 'main.sak'
        self.c = self.root / 'read bytes.c'
        self.other = self.root / 'math.c'
        self.output = self.root / 'sample.exe'
        self.links = ['--link-c', self.c, '--link-c', self.other]
        self.src.write_text('''
            import codec;
            extern func scale(x: Float, ok: Bool) -> Float;
            extern func reset();
            extern func calls() -> Int;
            func check() -> Bool {
                reset();
                let b = bytes_from([22, 0, 255, 7]);
                return codec.match(slice("aёж!", 1, 5), slice(b, 1, 3), -4000000000);
            }
            func test_contract() { assert(check() && calls() == 1, "external view or order"); }
            func main() {
                print(scale(12.25, check()));
                print(calls());
                print(arg_at(0));
            }
        ''', encoding='utf-8')
        (self.root / 'codec.sak').write_text(
            'pub extern func match(label: String, data: Bytes, n: Int) -> Bool;', encoding='utf-8')
        self.c.write_text('''
            static int64_t count;
            void sakust_ffi_reset(void) { count = 0; }
            int64_t sakust_ffi_calls(void) { return count; }
            bool sakust_ffi_match(const char *s, size_t n, const uint8_t *p, size_t m, int64_t x) {
                ++count;
                return x == -4000000000LL && n == 4 && (unsigned char)s[3] == 0xb6 &&
                       m == 2 && p[0] == 0 && p[1] == 255;
            }
        ''', encoding='ascii')
        self.other.write_text('double sakust_ffi_scale(double x, bool ok) { return ok ? x * 2 : 0; }',
                              encoding='ascii')

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, '-m', 'sakust', *args], cwd=ROOT,
                                capture_output=True, timeout=180)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        return result

    def test_linked_calls_use_byte_lengths_slices_and_scalar_abi(self):
        self.cli('check', self.src)
        run = self.cli('run', *self.links, self.src, '--', '--link-c')
        self.assertEqual((run.stdout, run.stderr), (b'24.5\n1\n--link-c\n', b''))
        self.assertIn(b'1 passed, 0 failed', self.cli('test', self.src, *self.links).stdout)
        self.cli('build', self.src, *self.links, '-o', self.output)
        self.assertEqual(subprocess.check_output([self.output, 'hi'], timeout=10), b'24.5\n1\nhi\n')

    def test_fixed_width_c_arguments_and_results_check_signedness(self):
        self.src.write_text('''
            extern func packet(a: U8, b: I8, c: U16, d: I16, e: U32, f: I32) -> U32;
            extern func delta(x: U32) -> I16;
            func main() {
                let n = packet(255, -128, 65535, -32768, 4294967295, -2147483648);
                print(n); print(delta(n));
            }
        ''', encoding='ascii')
        source = '''
            uint32_t sakust_ffi_packet(uint8_t a, int8_t b, uint16_t c, int16_t d, uint32_t e, int32_t f) {
                return a == UINT8_MAX && b == INT8_MIN && c == UINT16_MAX && d == INT16_MIN &&
                       f == INT32_MIN ? e : 0;
            }
            int16_t sakust_ffi_delta(uint32_t x) { return x == UINT32_MAX ? INT16_MIN : 0; }
        '''
        self.c.write_text(source, encoding='ascii')
        self.assertEqual(self.cli('run', '--link-c', self.c, self.src).stdout, b'4294967295\n-32768\n')
        self.c.write_text(source.replace('uint8_t a', 'int8_t a'), encoding='ascii')
        refusal = self.cli('build', self.src, '--link-c', self.c, '-o', self.output, code=1)
        self.assertIn(self.c.name.encode('ascii'), refusal.stderr)
        self.assertFalse(self.output.exists())

    def test_generated_header_rejects_mismatched_c_definition(self):
        header = self.cli('emit-c', '--header', self.src).stdout
        self.assertIn(b'sakust_ffi_match', header)
        for definition in ['int64_t sakust_ffi_scale(double x, bool ok)',
                           'double sakust_ffi_scale(int64_t x, bool ok)', 'double sakust_ffi_scale(double x)']:
            with self.subTest(definition=definition):
                self.other.write_text(definition + ' { return 0; }', encoding='ascii')
                run = self.cli('build', self.src, *self.links, '-o', self.output, code=1)
                self.assertIn(b'math.c', run.stderr)
                self.assertFalse(self.output.exists())

    def test_rejects_unrepresentable_types_and_conflicting_module_symbols(self):
        for decl, word in [('extern func main();', 'main'), ('extern func f<T>(x: T);', 'generic'),
                           ('extern func f(x: Array<Int>);', 'Array'), ('extern func f() -> Bytes;', 'Bytes'),
                           ('extern func f(x: Int, x: Int);', 'x'),
                           ('import codec; extern func match(n: Int);', 'conflicting')]:
            with self.subTest(decl=decl):
                self.src.write_text(decl + ('' if 'main' in decl else ' func main() {}'), encoding='ascii')
                result = json.loads(self.cli('check', self.src, '--json', code=1).stdout)
                self.assertIn(word, result['diagnostics'][0]['message'])

    def test_link_inputs_are_explicit_and_protected(self):
        self.assertIn(b'--link-c', self.cli('build', self.src, code=1).stderr)
        self.assertIn(b'.c', self.cli('build', self.src, '--link-c', self.src, code=1).stderr)
        alias = self.root / 'alias.exe'
        os.link(self.other, alias)
        before = self.other.read_bytes()
        for path in (self.other, alias):
            result = self.cli('build', self.src, *self.links, '-o', path, code=1)
            self.assertIn(b'overwrite', result.stderr)
            self.assertEqual(before, self.other.read_bytes())

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'),
                         'requires Zig and Node.js')
    def test_wasi_size_t_tracks_target(self):
        wasm = self.root / 'app.wasm'
        self.cli('build', self.src, *self.links, '-o', wasm, '--target', 'wasm32-wasi')
        output = subprocess.check_output(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, 'wasm'],
                                         cwd=self.root, timeout=20)
        self.assertEqual(output, b'24.5\n1\nwasm\n')
