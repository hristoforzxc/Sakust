"""Check selective reads against parse + pointer, including invalid skipped data."""

import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
CHECK = '''
    import std.json;
    func compare(s: String, path: String) {
        let raw = std.json.extract(s, path);
        let part = std.json.extract_compact(s, path);
        let doc = std.json.parse(s);
        var expected = doc;
        if doc.ok { expected = std.json.pointer(doc.value, path); }
        for found in [raw, part] {
            assert(found.ok == expected.ok, "success");
            if !found.ok {
                assert(found.value == "", "partial result");
                assert(found.in_pointer == doc.ok, "error origin");
                assert(found.offset == expected.offset, "error location");
                assert(found.error == expected.error, "wrong error");
            } else {
                assert(!found.in_pointer && found.error == "", "unexpected diagnostic");
                assert(found.offset == raw.offset, "selected location");
            }
        }
        if raw.ok {
            assert(slice(s, raw.offset, raw.offset + len(raw.value)) == raw.value, "source spelling");
            let selected = std.json.parse(raw.value);
            assert(selected.ok && std.json.stringify(selected.value) == part.value, "raw selection");
            assert(part.value == std.json.stringify(expected.value), "compact selection");
            print(f"{raw.offset} {raw.value}");
        } else { print(f"{raw.offset} {raw.error}"); }
    }
    func main() {
        while true {
            let path = try_read_line();
            if path.done { break; }
            let doc = try_read_line();
            assert(path.ok && doc.ok && !doc.done, "invalid input pair");
            compare(doc.value, path.value);
        }
    }
'''


class ExtractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='extract json ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / 'extract.sak'
        cls.source.write_text(CHECK, 'utf-8')
        cls.app = compile_source_file(cls.source)
        cls.exe = build_executable(cls.app, cls.root / 'extract.exe')

    def compare(self, pairs, cmd=None):
        wire = ''.join(f'{path}\n{doc}\n' for path, doc in pairs).encode()
        r = subprocess.run(cmd or [self.exe], cwd=self.root, input=wire, capture_output=True, timeout=60)
        n = r.stdout.count(b'\n')
        self.assertEqual((r.returncode, r.stderr), (0, b''), (n, pairs[n:n+1], r.stderr))
        self.assertEqual(n, len(pairs))
        return r.stdout.decode().split('\n')[:-1]

    def test_raw_spelling_empty_keys_nested_arrays_and_pointer_order(self):
        prefix = ' {"ёж" :true,"": {"a/b": [ '
        raw = r'{ "~0" : "\uD83D\uDE3A" , "~1":-0.0300E+42 }'
        doc = prefix + raw + ' ] }}  '
        cases = [('//a~1b/0', doc), ('//a~1b/0/~00', doc), ('//a~1b/0/~01', doc),
                 ('', '   true  '), ('/01', '{"01":1e400}'), ('/1', '[null,false]'),
                 ('/1', '[null,true] extra'), ('/no/~', '{}'), ('/~2', 'null')]
        self.assertEqual(self.compare(cases), [f'{len(prefix.encode())} {raw}',
            str(doc.encode().index(b'"\\u')) + r' "\uD83D\uDE3A"',
            str(doc.encode().index(b'-0')) + ' -0.0300E+42', '3 true', '6 1e400', '6 false',
            '12 trailing input', '1 pointer target not found', '1 invalid pointer escape'])

    def test_late_json_failures_take_priority_and_duplicate_names_use_decoded_bytes(self):
        pairs = []
        for k in [1, 7, 8, 9, 24, 2000]:
            fields = ','.join(f'"k{i}":{{"k0":[]}}' for i in range(k))
            for field in [0, k - 1]:
                obj = '{' + fields + r',"\u006b' + str(field) + '":1}'
                pairs.extend((path, '{"key":1,"extra":' + obj + '}') for path in ['/key', '/bad~', '/extra'])
        for tail in ['1e+', '01', '1.', 'tru', '...', '"a\tb"', r'"\u0000"', r'"\ud800"', r'"\uD800\uFFFF"',
                     '[1,]', '[true false]', '{"a":1,}', '{"a"}', '{"a":1', '[}', '"abc', ',', '']:
            pairs.extend((path, '{"key":1,"extra":' + tail + '}') for path in ['/key', 'bad', '/missing', '/extra'])
        for line in self.compare(pairs):
            self.assertNotIn('pointer', line)
        for n in [63, 64, 65, 1500]:
            doc = '[' * n + '0' + ']' * n
            self.compare([(path, doc) for path in ['', '/0' * n, '/-1', '/01', '/+0', '/9223372036854775808']])

    def test_repeated_shapes_check_exact_keys_order_errors_and_boundaries(self):
        pairs = []
        for width in range(10):
            key = 'a' * width
            fields = {key: 0, 'part': True, 'вид': '☕'}
            # The first objects have no escaped keys. Later rows change the
            # layout, introduce escapes or invalidate an earlier selection.
            first = json.dumps(fields, separators=(',', ':'), ensure_ascii=False)
            for last in [first, '{}', 'null', '{ "part" : null }', json.dumps(fields, ensure_ascii=True),
                         json.dumps(dict(reversed(list(fields.items())))), first[:-1] + ',"part":0}',
                         first[:-1] + r',"p\u0061rt":1}', first.replace('true', 'tr\u0443e'),
                         first.replace('true', '123.0e-31'), first.replace('true', '{"b":5}'),
                         first.replace('true', '[0]'), first.replace('true', 'false'),
                         first.replace('true', r'"\uD801\uDE00"'), first.replace('true', r'"\uD800"'),
                         first.replace('true', '"\\n"'), first.replace('true', 'false '),
                         first.replace('true', '1e'), first.replace('"part"', '"port"')]:
                text = f'[{first},{first},{last},{first}]'
                pairs.extend((path, text) for path in ['', '/2/part', '/0/part', '/9', '/~'])
            pairs.extend(('', '[' + first + ',' + first[:end]) for end in range(len(first) + 1))
        for n in [8, 9, 32]:
            obj = json.dumps({str(i): i for i in range(n)}, separators=(',', ':'))
            pairs += [('', f'[{obj},{obj}]'), ('/0', f'[{obj},{obj[:-1]},"0":0}}]')]
        self.compare(pairs)

    def test_cached_document_validates_every_scalar_key_path_and_suffix(self):
        # Consecutive documents share delimiters, including a member name
        # encoded with an escape, but never rely on constant scalar types.
        def line(a, b, c):
            return (r' { "\u0061/b": [ ' + a + ', {"~":' + b + '} ], "tail":' + c + ' } ')

        path = '/a~1b/1/~0'
        values = ['0', '1e400', '-0.00e+2', 'false', 'true', 'null', '""', '"🥝"',
                  r'"a\u002fb"', r'"\\\""', r'"\uD83D\uDE03"', r'"a\/b"', r'"\b\f\t\n\r"']
        pairs = [(path, line(a, b, a)) for a in values for b in values]
        seed = line('22', '"data"', 'null')
        wrong = ['-', '1.', '00', '-2e', '1e+', 'trux', 'fals', 'nul', '"', '"\t"',
                 r'"\h"', r'"\u0000"', r'"\ud801"', r'"\ud801\u000f"', '{]', '[}', '']
        # The first extraction of each mutation must follow a successful
        # replay, even after the previous case triggered a retry cooldown.
        mutations = [seed[:i] for i in range(len(seed))]
        mutations += [seed[:i] + '?' + seed[i+1:] for i in range(len(seed))]
        mutations += [seed + 'x', seed + '0', seed.replace('tail', 'a/b'),
                      seed.replace('tail', r'\u0061\/b'), seed.replace('tail', 'tall'),
                      seed.replace('"~"', '"/"'), seed.replace('"data"', '[1,2]'),
                      seed.replace('"data"', '{ "k": true }'),
                      '{"tail":1,"a/b":[true,{"~":"order"}]}']
        for value in wrong:
            mutations.extend((line(value, '0', '0'), line('0', value, '0'), line('0', '0', value)))
        for doc in mutations:
            pairs.extend([(path, seed)] * 2 + [(path, doc)])
        for other in ['/tail', '/a~1b/0', '/a~1b/1/~1', '/a~1b/1/~2', '/a~1b/1', '/', '', 'bad']:
            pairs.extend([(path, seed), (other, seed), (other, seed + '!')])
        expected = self.compare(pairs)
        # The uncached native selector is an independent reference for exact
        # success offsets. The Sakust tree parser above checks error priority.
        c, exe = self.root / 'uncached.c', self.root / 'uncached.exe'
        c.write_text('#define SK_JSON_NO_SHAPE 1\n' + self.app.emit_c(), 'ascii')
        self.app.link(c, exe, 'native', ())
        self.assertEqual(self.compare(pairs, [exe]), expected)

    def test_layout_limits_and_reused_storage(self):
        pairs = []
        for size in (1, 2, 3, 4, 7, 8, 15, 16, 17, 191, 192, 193, 1535, 1536, 1537):
            key = 'k' * size
            for count in (1, 95, 96, 97):
                doc = '{"' + key + '":[' + ','.join(['1'] * count) + ']}'
                path = '/' + key + '/0'
                pairs += [(path, doc), (path, doc.replace('1', '2')),
                          (path, doc.replace('k', 'q', 1)), (path, doc[:-1])]
        # Force input block reuse. Both pointer and value must belong to
        # this call even after crossing a GC safe point and a refill.
        pairs += [('/v', '{"v":' + str(i) + ',"comment":"' + 'x' * (i % 250) + '"}') for i in range(4200)]
        self.assertEqual(self.compare(pairs)[-1], '5 4199')

    def test_scalar_projection_in_workers_and_after_reordered_or_invalid_rows(self):
        exe = build_executable(compile_source_file(ROOT / 'examples/jsonl_select.sak'), self.root / 'multi.exe')
        records, expected = [], []
        for i in range(3081):
            value = [False, None, '🙂 / ' + str(i), i][i % 4]
            row = {'seq': i, 'v': value, 'tail': True}
            if i % 523 == 0:
                row = dict(reversed(list(row.items())))
            records.append(json.dumps(row, ensure_ascii=True, separators=(',', ':')))
            expected.append(json.dumps(value, ensure_ascii=False))
        wire = ('\n'.join(records) + '\n').encode()
        want = ('\n'.join(expected) + '\n').encode()
        for count in ('1', '2', '4', '16'):
            for tail in [b'', b'{"seq":7,"v":false,"tail":1e+}\n{"v":3}\n']:
                result = subprocess.run([exe, count, '/v'], input=wire + tail, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, int(bool(tail)), result.stderr)
                self.assertEqual(result.stdout, want)
                error = b'line 3082: JSON byte 29: expected exponent digits\n' if tail else b''
                self.assertEqual(result.stderr, error)

    def test_compact_spelling_of_all_escapes_and_original_whitespace(self):
        text = ''.join(chr(i) for i in range(1, 256)) + ' ☃ Привет 🦁 '
        value = {text: [text, True, -1.25, {}, [], 'a  b  c']}
        doc = json.dumps(value, ensure_ascii=True).replace('/', r'\/')
        raw = ' { "part" : ' + doc + r', "tail": "\uD801\uDE00" } '
        self.compare([('/part', raw), ('', raw), ('/tail', raw), ('', doc)])

    def test_random_documents_mutations_views_and_forced_collection(self):
        rng = random.Random(307)
        pairs = []
        names = ['', '/', '~', '/a', '~1', '0', '00', 'ёж', 'a"b', 'x\\', '🌱', '12', 'a~0~1']
        for i in range(900):
            name = rng.choice(names)
            value = rng.choice([None, True, False, '🐈\n\t☕', '\x01', i * 10**30, -1.25e-18, {'': [i, name]}])
            text = json.dumps({name: [i, value], 'noise': {key: i for key in names}}, ensure_ascii=i % 2 == 0)
            path = '/' + name.replace('~', '~0').replace('/', '~1') + '/1'
            pairs.append((path, text))
            pos = rng.randrange(len(text))
            changed = text[:pos] + rng.choice(['', ',', '~', '"', '\\', '\t', '☕', '}', 'true', '0']) + text[pos + 1:]
            pairs.append((rng.choice([path, '/noise/00', '/noise/~01', '/bad/~2', '', '~', path + '/x']), changed))
        ref = self.compare(pairs)
        c, exe = self.root / 'stress.c', self.root / 'stress.exe'
        c.write_text('#define SK_JSON_SCALAR 1\n#define SK_GC_STRESS 1\n' + self.app.emit_c(), 'ascii')
        self.app.link(c, exe, 'native', ())
        self.assertEqual(self.compare(pairs, [exe]), ref)

    def test_scratch_memory_depends_on_open_objects_and_survives_arbitrary_input(self):
        src = self.root / 'meter.sak'
        src.write_text('''
            import std.json;
            func main() {
                let source = read_stdin();
                let part = std.json.extract(source, "/0/k1");
                assert(part.ok, part.error);
                print(part.value);
            }
        ''', 'utf-8')
        app = compile_source_file(src)
        c, exe = self.root / 'meter.c', self.root / 'meter.exe'
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        c.write_text('#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + app.emit_c(), 'ascii')
        app.link(c, exe, 'native', ())
        entry = '{' + ','.join(r'"\u006b' + str(i) + r'":"\u0410"' for i in range(16)) + '}'
        data = ('[' + ','.join([entry] * 2500) + ']').encode()
        r = subprocess.run([exe], input=data, capture_output=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout), (0, b'"\\u0410"\n'), r.stderr)
        self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')
        self.assertLess(int(re.search(rb'peak=(\d+)', r.stderr)[1]), 2 * 1024**2)

    def test_ordered_jsonl_matches_tree_even_when_late_input_is_corrupt(self):
        programs = [build_executable(compile_source_file(ROOT / 'examples' / (name + '.sak')), self.root / (name + '.exe'))
                    for name in ['jsonl_get', 'jsonl_select']]
        data = ('{"a": ["👋", {"~1":"слово"}]}\r\n' * 1031).encode()
        for workers in ['1', '4', '64']:
            for extra in [b'', b'{}', b'{', b'1' * 65537, b'\xff', b'{"a":[1,2],"k":[1,]}', b'{\n\xff']:
                results = [subprocess.run([p, workers, '/a/1'], input=data + extra, capture_output=True, timeout=30)
                           for p in programs]
                self.assertEqual(results[0].returncode, int(bool(extra)), results[0].stderr)
                self.assertEqual(results[0].stdout, ('{"~1":"слово"}\n' * 1031).encode())
                self.assertEqual(*(tuple((r.returncode, r.stdout, r.stderr)) for r in results))

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_borrowed_views_and_skipped_errors_in_wasi(self):
        module = build_executable(self.app, self.root / 'extract.wasm', target='wasm32-wasi')
        pairs = [('/a/2', '{"a":[1,2,"🐈"]}'), ('/a/2', '{"a":[false,"x",0]}'),
                 ('/a/2', '{"a":[false,"x",true],"a":0}'), ('/no', '[1]'), ('bad', '[1,]'),
                 ('/0' * 64, '[' * 64 + 'false' + ']' * 64), ('/a', r'{"a":1,"b":"\ud800"}')]
        self.assertEqual(self.compare(pairs, ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', module]),
                         self.compare(pairs))
