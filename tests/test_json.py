import json
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]


class JsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.exe = build_executable(compile_source_file(ROOT / 'examples/json_get.sak'), cls.root / 'get.exe')

    def run_get(self, data, *args, code=0):
        if isinstance(data, str):
            data = data.encode()
        result = subprocess.run([self.exe, *args], input=data, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, (data[:100], args, result.stdout[:150], result.stderr))
        if code:
            self.assertEqual(result.stdout, b'')
            return result.stderr.decode()
        self.assertEqual(result.stderr, b'')
        return result.stdout.decode()

    def test_roundtrip_against_independent_json_with_escaped_and_raw_unicode(self):
        rng = random.Random(731)
        chars = '"/\\\r\n\té😀中ё ~β\u2028' + ''.join(map(chr, range(1, 32)))

        def text():
            return ''.join(rng.choices(chars, k=rng.randrange(16)))

        def value(depth):
            choice = rng.randrange(7 if depth else 5)
            if choice == 0:
                return None
            if choice == 1:
                return rng.choice([True, False])
            if choice == 2:
                return rng.randrange(-10**30, 10**30)
            if choice == 3:
                return rng.uniform(-1e85, 1e85)
            if choice == 4:
                return text()
            if choice == 5:
                return [value(depth - 1) for _ in range(rng.randrange(7))]
            return {text(): value(depth - 1) for _ in range(rng.randrange(7))}

        values = [value(5) for _ in range(800)] + [chars, '\U0010ffff', '\ue000', '\ud7ff', '\U00010000']
        for escaped in (False, True):
            source = json.dumps(values, ensure_ascii=escaped, indent=1)
            result = self.run_get(source)
            self.assertEqual(json.loads(result), values)
            self.assertEqual(result.count('\n'), 1)
            self.assertEqual(self.run_get(result), result)

    def test_pointer_exact_names_arrays_and_number_spelling(self):
        source = r'{"":0,"a/b":[true,null,{"~1":"\ud83d\ude3a"}],"~":-0.0300E+42,"01":1e400,"ё":"\u0436"}'
        for path, expected in [('/', '0'), ('/a~1b/0', 'true'), ('/a~1b/1', 'null'),
                               ('/a~1b/2/~01', '"😺"'), ('/~0', '-0.0300E+42'),
                               ('/01', '1e400'), ('/ё', '"ж"'), ('/a~1b', '[true,null,{"~1":"😺"}]')]:
            with self.subTest(path=path):
                self.assertEqual(self.run_get(source, path), expected + '\n')
        for path in ['#/a', 'foo', '/a~1b/-', '/a~1b/+1', '/a~1b/01', '/a~1b/-0', '/a~1b/',
                     '/a~1b/3', '/a~1b/1/0', '/a~1b/9223372036854775808', '/~', '/~2', '/missing']:
            with self.subTest(path=path):
                self.assertIn('pointer', self.run_get(source, path, code=1))
        self.assertIn('usage', self.run_get(source, '/a', '/b', code=2))
        self.assertEqual(self.run_get(' \n\t -0 \r', ''), '-0\n')
        self.assertEqual(self.run_get(r'"a\/b\u00e9"'), '"a/bé"\n')

    def test_invalid_documents_return_single_diagnostic_and_byte_offset(self):
        for bad in ['', ' ', '\f0', '0\v', 'null null', '01', '+1', '1.', '--2', '-.1', '-01', '1e', '1e-',
                    'NaN', 'Infinity', 'TRUE', 'nul', '"a\nb"', '"\\', r'"\q"', r'"\u12"', r'"\u2x34"',
                    r'"\uD800"', r'"\ud800\u00ff"', r'"\udc00"', r'"\u0000"', '[]x', '[,]', '[1,]',
                    '[true false]', '[1', '{', '{1:0}', '{"x" 0}', '{"x":}', '{"x":1,}', '{"x":true',
                    '{"x":0 "y":2}', r'{"a":1,"\u0061":2}', '[0,ёж]', '"ёж"ß']:
            with self.subTest(source=bad):
                error = self.run_get(bad, code=1)
                self.assertRegex(error, r'^JSON byte \d+: .+\n$')
        self.assertIn('byte 6:', self.run_get('["ё",]', code=1))
        self.assertIn('UTF-8', self.run_get(b'"\xff"', code=1))
        self.assertIn('NUL', self.run_get(b'\0', code=1))

    def test_depth_and_wide_collections(self):
        limit = '[' * 64 + '0' + ']' * 64
        self.assertEqual(self.run_get(limit), limit + '\n')
        self.assertIn('depth', self.run_get('[' * 10000 + ']' * 10000, code=1))
        source = json.dumps([{'name': 'item' + str(i)} for i in range(12000)])
        self.assertEqual(self.run_get(source, '/11999/name'), '"item11999"\n')

    def test_sibling_names_stay_unique_across_small_and_large_objects(self):
        # The same name in a child or in the next object is independent.
        for count in (1, 7, 8, 9, 17, 1500):
            with self.subTest(count=count):
                fields = [f'"k{i}":[{{"k0":"ёж"}}]' for i in range(count)]
                prefix = '{' + ','.join(fields) + ','
                valid = prefix + '"extra":true}'
                self.assertEqual(self.run_get('[' + valid + ',' + valid + ']', '/1/extra'), 'true\n')
                for duplicate in {0, count - 1}:
                    bad = prefix + '"\\u006b' + str(duplicate) + '":null}'
                    self.assertIn(f'byte {len(prefix.encode())}: duplicate member name', self.run_get(bad, code=1))

    def test_library_traversal_keeps_string_views_and_distinguishes_missing_from_null(self):
        path = self.root / 'reader.sak'
        path.write_text('''
            import std.json;
            func main() {
                let parsed = std.json.parse(read_stdin());
                let rows = std.json.get(parsed.value, "rows");
                for row in std.json.elements(rows.value) {
                    let id = std.json.get(row, "id");
                    if !id.ok { print("missing"); continue; }
                    print(std.json.kind(id.value) + ":" + std.json.text(id.value));
                }
                print(std.json.at(rows.value, -1).ok);
                print(std.json.quote(utf8_char(128512)));
            }
        ''', encoding='utf-8')
        c = self.root / 'reader.c'
        c.write_text('#define SK_GC_STRESS 1\n' + compile_source_file(path).emit_c(), encoding='ascii')
        exe = self.root / 'reader.exe'
        compile_c_file(c, exe)
        source = r'{"rows":[{"id":"\u0416"},{"id":null},{},{"id":42}]}'.encode()
        self.assertEqual(subprocess.check_output([exe], input=source, timeout=15),
                         'string:Ж\nnull:null\nmissing\nnumber:42\nfalse\n"😀"\n'.encode())

    def test_string_boundaries_offsets_and_bounded_escape_memory(self):
        source = self.root / 'tokens.sak'
        source.write_text('''
            import std.json;
            func main() {
                while true {
                    let line = try_read_line();
                    assert(line.ok, line.error);
                    if line.done { break; }
                    let doc = std.json.parse(line.value);
                    if !doc.ok { print(f"{doc.offset}: {doc.error}"); continue; }
                    print(std.json.stringify(doc.value));
                }
            }
        ''', 'utf-8')
        rows, outputs = [], []
        rng = random.Random(303)
        for size in range(65):
            prefix = '"' + 'x' * size + 'ёж👋'
            i = len(prefix.encode())
            # Positions are bytes in the original source, not decoded characters.
            for bad, offset, message in [
                ('\\', i, 'invalid escape sequence'), ('\\x"', i, 'invalid escape sequence'),
                ('\\u0f"', i, 'invalid Unicode escape'), ('\\ud800', i, 'unpaired UTF-16 surrogate'),
                ('\\ud800\\u12ff"', i + 6, 'expected low UTF-16 surrogate'),
                ('\\u0000"', i, 'NUL cannot be represented in a Sakust string'),
                ('\\t\x1f"', i + 2, 'unescaped control character'), ('\\"', i + 2, 'unterminated string'),
            ]:
                rows.append(prefix + bad)
                outputs.append(f'{offset}: {message}')
            for escaped in (False, True):
                text = prefix[1:] + ''.join(rng.choices('🫖\x01\t\b\fЁ/\\"\n\r\x1f', k=60))
                rows.append(json.dumps(text, ensure_ascii=escaped))
                outputs.append(json.dumps(text, ensure_ascii=False))
        rows.extend(['"' + r'\uD83D\uDE03' * 12000 + '"', '"' + r'\n' * 80000 + '"'])
        outputs.extend(['"' + '😃' * 12000 + '"', '"' + r'\n' * 80000 + '"'])
        data = ('\n'.join(rows) + '\n').encode()
        expected = ('\n'.join(outputs) + '\n').encode()
        c = self.root / 'tokens.c'
        exe = self.root / 'tokens.exe'
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        flags += (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
        code = compile_source_file(source).emit_c()
        for mode in ('', '#define SK_JSON_SCALAR 1\n'):
            with self.subTest(mode=mode):
                c.write_text(flags + mode + code, 'ascii')
                compile_c_file(c, exe)
                result = subprocess.run([exe], input=data, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stderr, rb'^heap peak=\d+ live=0\n$')
                self.assertEqual(result.stdout, expected)
