"""Materialized map results, including byte conversion and GC visibility."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file


SOURCE = '''
func invert(data: Bytes) -> Bytes {
    let input = byte_array(data);
    let transformed = array_map(input, x => 255 - to_int(x));
    return bytes_from(transformed);
}
func twice(data: Bytes) -> Bytes {
    let output: Array<U8> = array_map(byte_array(data), x => to_u8(to_int(x) / 2));
    return bytes_from(output);
}
func tagged(x: Int) -> String { return copy_text(f"item-{x}"); }
func logged(x: Int) -> Int { print(x); return parse_int(copy_text(str(x))); }
func invalidate(items: Array<Int>, x: Int) -> Int {
    if x == 3 { clear(items); }
    return x;
}
func pack(xs: Array<Int>) -> Bytes { return bytes_from(array_map(xs, logged)); }
func broken(xs: Array<Int>) -> Bytes { return bytes_from(array_map(xs, x => 1024 / x)); }
func retained(data: Bytes) -> Bytes {
    var mapped = array_map(byte_array(data), x => to_int(x) + 1);
    let result = bytes_from(mapped);
    mapped[0] = 0;
    print(mapped[0]);
    return result;
}
func main() {
    if arg_count() == 1 {
        let mode = arg_at(0);
        if mode == "low" { print(len(pack([-1, 10, 20]))); }
        if mode == "high" { print(len(pack([256, 30, 40]))); }
        if mode == "huge" { print(len(pack([-9223372036854775808, 9223372036854775807]))); }
        if mode == "trap" { print(len(broken([1, 2, 0]))); }
        if mode == "resize" {
            var xs = [3, 4, 5];
            print(len(bytes_from(array_map(xs, x => invalidate(xs, x)))));
        }
        return;
    }
    print(len(invert(encode_utf8(""))));
    var data: Array<U8> = [];
    for i in 0..513 { push(data, to_u8(i % 256)); }
    let source = take_bytes(data);
    let a = invert(slice(source, 1, 512));
    let b = twice(slice(source, 1, 512));
    let labels = array_map([7, 8, 9, 10], tagged);
    print(join(labels, "/"));
    let parts = array_map([0, 1, 2], n => [copy_text(str(n)), tagged(n)]);
    print(parts[0][0]); print(parts[1][1]); print(parts[2][0]);
    for i in 0..511 {
        assert(byte_at(a, i) == 255 - (i + 1) % 256, "inversion");
        assert(byte_at(b, i) == ((i + 1) % 256) / 2, "narrow result");
    }
    print(len(a)); print(len(b));
    print(byte_at(retained(encode_utf8("x")), 0));
    print(len(pack([0, 255])));
    let odds = array_filter(byte_array(source), x => to_int(x) % 2 == 1);
    let out = array_map(odds, x => to_int(x));
    let result = bytes_from(out);
    print(len(result)); print(byte_at(result, 255));
}
'''


class ArrayMaterializationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust materialization ')
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = root / 'main.sak'
        source.write_text(SOURCE, 'utf-8')
        program = compile_source_file(source)
        cls.code = program.emit_c()
        c = root / 'main.c'
        cls.exe = root / 'main.exe'
        c.write_text('#define SK_GC_STRESS 1\n' + cls.code, 'ascii')
        program.link(c, cls.exe, 'native', ())

    def body(self, name):
        return self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]

    def test_only_private_results_are_packed(self):
        for name in ('invert', 'twice', 'pack', 'broken'):
            body = self.body(name)
            self.assertEqual(body.count('sk_packed_map('), 1, name)
            self.assertNotIn('sk_array_push(', body)
            self.assertNotIn('sk_byte_array(', body)
            self.assertEqual('byte must be in 0..255' in body, name in ('pack', 'broken'))
        self.assertNotIn('sk_packed_map(', self.body('retained'))
        self.assertNotIn('sk_array_push(', self.body('retained'))
        self.assertIn('sk_bytes_from(', self.body('retained'))

    def test_checked_conversion_preserves_all_effects_and_prior_traps(self):
        for mode, output, message in [
            ('low', b'-1\n10\n20\n', b'byte must be in 0..255'),
            ('high', b'256\n30\n40\n', b'byte must be in 0..255'),
            ('huge', b'-9223372036854775808\n9223372036854775807\n', b'byte must be in 0..255'),
            ('trap', b'', b'division by zero'), ('resize', b'', b'Array index out of bounds'),
        ]:
            with self.subTest(mode=mode):
                p = subprocess.run([self.exe, mode], capture_output=True, timeout=20)
                self.assertEqual(p.returncode, 70, p)
                self.assertEqual(p.stdout, output)
                self.assertIn(message, p.stderr)

    def test_initialized_prefix_survives_stress_collection(self):
        p = subprocess.run([self.exe], capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p)
        self.assertEqual(p.stderr, b'')
        self.assertEqual(p.stdout, b'0\nitem-7/item-8/item-9/item-10\n0\nitem-1\n2\n511\n511\n0\n121\n0\n255\n2\n256\n255\n')
