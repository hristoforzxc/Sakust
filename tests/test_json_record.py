"""Typed JSON uses the same grammar, limits and ownership rules as std.json."""

from pathlib import Path
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
IMPORTS = 'import std.json_record; import std.result; import std.option;\n'
ROWS = '''
    struct Row { id: Int; text: String; flag: Bool; price: Float; tiny: I8; wide: U32; }
    func main() {
        var kept: Array<Row> = [];
        var i = 0;
        while true {
            let next = try_read_line();
            if next.done { break; }
            assert(next.ok, next.error);
            match std.json_record.decode<Row>(next.value) {
                Ok(r) {
                    if i % 177 == 0 { push(kept, r); }
                    match std.json_record.encode(r) {
                        Ok(s) { print(s); }
                        Err(e) { print("bad encode " + e); }
                    }
                }
                Err(e) { print("error " + e); }
            }
            i = i + 1;
        }
        for item in kept {
            match std.json_record.encode(item) {
                Ok(s) { print(s); }
                Err(e) { print(e); }
            }
        }
    }
'''


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


class JsonRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='typed json ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.rows = cls.unit('rows', ROWS)
        cls.native = cls.build(cls.rows, 'direct')
        cls.fallback = cls.build(cls.rows, 'fallback', '#define SK_JSON_RECORD_NO_FAST 1\n#define SK_JSON_NO_SHAPE 1\n')

    @classmethod
    def unit(cls, name, body):
        path = cls.root / (name + '.sak')
        path.write_text(IMPORTS + body, 'utf-8')
        return compile_source_file(path)

    @classmethod
    def build(cls, unit, name, prefix=''):
        c = cls.root / (name + '.c')
        c.write_text(prefix + '#define SK_GC_STRESS 1\n' + unit.emit_c(), 'ascii')
        exe = c.with_suffix('.exe')
        unit.link(c, exe, 'native', ())
        return exe

    def run_app(self, cmd, docs=()):
        r = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=45,
                           input=''.join(row + '\n' for row in docs).encode())
        self.assertEqual((r.returncode, r.stderr), (0, b''), r.stderr)
        return r.stdout.decode().split('\n')[:-1]

    def test_json_names_priorities_nulls_and_escaped_unicode(self):
        unit = self.unit('aliases', r'''
            import std.json;
            struct Wire<T> {
                json: T json("display-name", "legacy", "older");
                valid: Bool json("class");
                comment: std.option.Option<String> json("\"Заметка\"\n", "note");
                items: Array<Int> json("", "[]");
            }
            func main() {
                var saved: Array<Wire<String>> = [];
                while true {
                    let line = try_read_line();
                    if line.done { break; }
                    match std.json_record.inspect<Wire<String>>(line.value) {
                        Decoded(r) {
                            push(saved, r);
                            match std.json_record.encode(r) {
                                Ok(s) { print(s); }
                                Err(e) { assert(false, e); }
                            }
                        }
                        Invalid(doc) { print("invalid"); }
                        Other(other) { print("other"); }
                    }
                }
                for row in saved { print(row.json); }
            }
        ''')
        def doc(**fields):
            return compact({'class': True, **fields})
        extras = {'': [10, 11]}
        primary = {'display-name': 'current'}
        new = '"Заметка"\n'
        rows = [
            doc(**primary, legacy='old', older='oldest', **extras),
            doc(older='oldest', legacy='old', **primary, **extras),
            doc(older='oldest', legacy='old', note='yes', **extras),
            doc(legacy='old', older='oldest', **{new: None, 'note': 'ignored'}, **extras),
            doc(older='oldest', **{'[]': [1], '': [10, 11]}),
            doc(legacy=None, **primary, **extras),
            doc(**primary, legacy={'unused': [None, 'ok']}, **extras),
            doc(legacy='old', **{'display-name': None}, **extras),
            doc(json='local', **extras), doc(older='ok'),
            doc(legacy='old', **extras)[:-1] + r',"leg\u0061cy":"again"}',
            doc(**primary, **extras)[:-1] + ',"older":{"x":1,"x":2}}',
            doc(**primary, **extras)[:-1] + ',"legacy":1,"legacy":2}',
            doc(**primary, **extras) + '!'
        ]
        values = ['current', 'current', 'old', 'old', 'oldest', 'current', 'current']
        expected = [compact({'display-name': value, 'class': True, new: 'yes' if i == 2 else None, **extras})
                    for i, value in enumerate(values)] + ['other'] * 3 + ['invalid'] * 4 + values
        for mode, flags in [('normal', ''), ('general', '#define SK_JSON_RECORD_NO_FAST 1\n')]:
            with self.subTest(mode=mode):
                exe = self.build(unit, 'aliases-' + mode, flags)
                self.assertEqual(self.run_app([exe], rows), expected)

    def test_aliased_records_keep_ordered_and_wide_readers_in_sync(self):
        for n in (2, 63, 64):
            names = ','.join(f'"key-{i}"' for i in range(n))
            unit = self.unit(f'alias{n}', '''
                struct Row { id: Int json(''' + names + '''); json: String json("return"); }
                func main() {
                    while true {
                        let line = try_read_line();
                        if line.done { break; }
                        match std.json_record.decode<Row>(line.value) {
                            Ok(r) { match std.json_record.encode(r) { Ok(s) { print(s); } Err(e) { print(e); } } }
                            Err(e) { print("error"); }
                        }
                    }
                }
            ''')
            docs = [compact({'key-0': 1, 'return': 'ok'}), compact({'return': 'ok', f'key-{n-1}': 1}),
                    compact({f'key-{n-1}': 2, 'key-0': 1, 'return': 'ok'}), '{"return":"ok"}',
                    '{"key-0":1,"key-0":2,"return":"ok"}']
            self.assertEqual(self.run_app([self.build(unit, f'alias{n}')], docs), [docs[0]] * 3 + ['error'] * 2)

    def test_json_mapping_is_contextual_and_rejects_ambiguous_names(self):
        from sakust.formatter import format_source
        from sakust.source import SourceFile
        raw = 'struct Wire{json:Array<Int>json("id-num","number");}func main(){let json=1;print(json);}'
        pretty = format_source(SourceFile('example.sak', raw))
        self.assertIn('json: Array<Int> json("id-num", "number");', pretty)
        self.assertEqual(format_source(SourceFile('example.sak', pretty)), pretty)
        self.unit('contextual', pretty)
        for spec, reason in [
            ('a: Int json("b"); b: Int;', 'duplicate JSON field name'),
            ('a: Int; b: Int json("bb", "a");', 'duplicate JSON field name'),
            ('a: Int json("x", "x");', 'duplicate JSON field name'),
            ('a: Int json();', 'expected a JSON field name string'),
            ('a: Int json(1);', 'expected a JSON field name string'),
            ('a: Int json(f"a");', 'expected a JSON field name string'),
        ]:
            with self.subTest(spec=spec), self.assertRaisesRegex(CompileError, reason):
                self.unit('bad_wire', 'struct Wire<T> { ' + spec + ' } func main() {}')

    def test_exact_number_roundtrip_and_constructor_validation(self):
        unit = self.unit('numbers', '''
            struct Sample {
                amount: std.json_record.Number;
                id: std.json_record.Either<String, std.json_record.Number>;
                scale: std.option.Option<std.json_record.Number>;
            }
            func main() {
                var saved: Array<Sample> = [];
                while true {
                    let line = try_read_line();
                    if line.done { break; }
                    assert(line.ok, line.error);
                    match std.json_record.decode<Sample>(line.value) {
                        Ok(s) { push(saved, s); }
                        Err(e) { print(e); }
                    }
                }
                for item in saved {
                    match std.json_record.encode(item) { Ok(s) { print(s); } Err(e) { print(e); } }
                    match std.json_record.decode<std.json_record.Number>(item.amount.raw) {
                        Ok(n) { print(n.raw); }
                        Err(e) { print(e); }
                    }
                }
                for raw in ["", " 1", "1 ", "01", "-01", ".5", "3.", "2e", "+3", "1,2", "null", "1]", "NaN", "∞"] {
                    let n = std.json_record.Number { raw: raw };
                    match std.json_record.encode([n]) { Ok(s) { print(s); } Err(e) { print(e); } }
                }
            }
        ''')
        numbers = ['0', '-0', '42.00000', '1E-003', '-3.14e+20000', '9' * 6000]
        docs = ['{"amount":' + n + ',"id":' + ('"0005"' if i % 2 else n) + ',"scale":-0.0}'
                for i, n in enumerate(numbers)]
        expected = ['field "amount": expected number, got string', 'field "amount": expected number, got object']
        expected.extend(x for pair in zip(docs, numbers) for x in pair)
        expected.extend(['index 0: invalid JSON number'] * 14)
        docs += ['{"amount":"9","id":1}', '{"amount":{"raw":"2"},"id":1}']
        for flags in ('', '#define SK_JSON_RECORD_NO_FAST 1\n'):
            exe = self.build(unit, 'raw-numbers' + str(len(flags)), flags)
            self.assertEqual(self.run_app([exe], docs), expected)
        with self.assertRaisesRegex(CompileError, 'both accept number'):
            self.unit('ambiguous', '''
                func main() {
                    let n = std.json_record.decode<std.json_record.Either<std.json_record.Number, Int>>("1");
                }
            ''')

    def test_numerics_unicode_escapes_and_views_retained_across_collections(self):
        rng = random.Random(2026)
        docs, values = [], []
        for i in range(1500):
            entry = dict(id=[-2**63, 2**63-1, i][i % 3], text='猫' * (i % 127) + ('\\\n"🍵' if i % 2 else 'yes'),
                         flag=bool(i % 2), price=rng.uniform(-1, 1) * (2.0 ** rng.randrange(-1022, 1024)),
                         tiny=rng.randrange(-128, 128), wide=rng.randrange(2**32))
            values.append(entry)
            if i % 19 == 7:
                entry = dict(reversed(list(entry.items())), extra={'ignored': [1, False, '🍵']})
            docs.append(json.dumps(entry, ensure_ascii=True) if i % 11 == 3 else compact(entry))
        actual = self.run_app([self.native], docs)
        self.assertEqual(actual, self.run_app([self.fallback], docs))
        self.assertEqual([json.loads(line) for line in actual], values + values[::177])
        self.assertEqual(list(json.loads(actual[7])), list(values[7]))

    def test_mutations_invalid_tails_duplicate_keys_and_exact_integer_ranges(self):
        valid = dict(id=5, text='\\"\n☕', flag=False, price=-1.75e23, tiny=-128, wide=2**32-1)
        base = compact(valid)
        invalid = [compact(dict(valid, **{field: value})) for field, value in [
            ('id', -2**63-1), ('id', 2**63), ('id', 1.0), ('id', True), ('flag', 0), ('flag', 'true'),
            ('text', None), ('text', '\0'), ('price', 'x'), ('tiny', -129), ('tiny', 128),
            ('wide', -1), ('wide', 2**32)]]
        for key in valid:
            invalid.append(compact({k: v for k, v in valid.items() if k != key}))
        invalid += [base + 'null', base[:-1] + r',"\u0069d":4}', base[:-1] + ',"other":{"x":1,"x":2}}',
                    base[:-1] + ',"other":' + '[' * 64 + '0' + ']' * 64 + '}', 'null', '[]', '{}', '',
                    base.replace('"id":5', '"id":05'), base.replace('"id":5', '"id":-05'),
                    base.replace('"id":5', '"id":1e2'), base.replace('"id":5', '"id":+1'),
                    base.replace('☕', r'\uDE00'), base.replace('☕', r'\uD800'),
                    base.replace('"price":-1.75e+23', '"price":1e9999'),
                    base.replace('"price":-1.75e+23', '"price":1e-9000')]
        bad = self.run_app([self.native], invalid)
        self.assertEqual(len(bad), len(invalid))
        for doc, result in zip(invalid, bad, strict=True):
            self.assertTrue(result.startswith('error '), (doc, result))
        docs = invalid + [base, ' ' + base, base.replace('id', r'\u0069d'), base + '\t']
        for i in range(len(base)):
            docs.extend([base[:i], *(base[:i] + c + base[i+1:] for c in ['?', '0', '"', '\\', '', ' '])])
        self.assertEqual(self.run_app([self.native], docs), self.run_app([self.fallback], docs))

    def test_arrays_options_generic_structs_recursive_children_and_cycles(self):
        unit = self.unit('nodes', '''
            struct Box<T> { data: T; }
            struct Tree { label: String; children: Array<Tree>; note: std.option.Option<String>; }
            struct Empty {}
            func echo<T>(s: String, witness: Array<T>) -> std.result.Result<String, String> {
                let doc = std.json_record.decode<T>(s)?;
                return std.json_record.encode(doc);
            }
            func main() {
                for s in lines(read_stdin()) {
                    match echo<Box<Array<std.option.Option<Tree>>>>(s, []) {
                        Ok(out) { print(out); }
                        Err(e) { print(e); }
                    }
                }
                var children: Array<Tree> = [];
                let loop = Tree { label: "cycle", children: children, note: ::None };
                push(children, loop);
                match std.json_record.encode(loop) {
                    Ok(x) { print("unexpected cycle"); }
                    Err(e) { print(e); }
                }
                match echo<Array<Array<Int>>>("[[1],[],[2,3]]", []) { Ok(x) { print(x); } Err(e) { print(e); } }
                match echo<Empty>("{}", []) { Ok(x) { print(x); } Err(e) { print(e); } }
            }
        ''')
        child = dict(label='☕\n😅', children=[], note='ok')
        value = dict(label='root', children=[child, child])
        valid = [dict(data=[None, child, value]), dict(data=[dict(value, note=None)])]
        docs = [*map(compact, valid), compact(dict(data=[dict(value, children=[dict(child, label=4)])]))]
        result = self.run_app([self.build(unit, 'tree')], docs)
        self.assertEqual(result[:2], [compact(dict(data=[None, child, dict(value, note=None)])), docs[1]])
        self.assertEqual(result[2], 'field "data": index 0: field "children": index 0: field "label": expected string, got number')
        self.assertIn('maximum nesting depth', result[3])
        self.assertEqual(result[4:], ['[[1],[],[2,3]]', '{}'])

    def test_unsupported_types_report_at_call_site_and_cannot_create_handles(self):
        for kind in ('Bytes', 'std.fs.Writer', 'Array<Bad>', 'Map<String, Int>', 'LineResult',
                     'std.option.Option<std.option.Option<Int>>', 'Choice'):
            with self.subTest(kind=kind), self.assertRaisesRegex(CompileError, 'std.json_record'):
                self.unit('reject', '''import std.fs;
                    struct Bad { bytes: Bytes; }
                    enum Choice { A; B; }
                    func main() { let parsed = std.json_record.decode<''' + kind + '''>("{}"); }
                ''')

    def test_scalar_values_empty_array_and_non_finite_encoding(self):
        unit = self.unit('scalar', '''
            func main() {
                for s in lines(read_stdin()) {
                    match std.json_record.decode<std.option.Option<String>>(s) {
                        Ok(value) {
                            match std.json_record.encode(value) { Ok(x) { print(x); } Err(e) { print(e); } }
                        }
                        Err(e) { print(e); }
                    }
                }
                let n = parse_float("1e300");
                match std.json_record.encode(n * n) { Ok(x) { print(x); } Err(e) { print(e); } }
                match std.json_record.encode<Array<Bool>>([]) { Ok(x) { print(x); } Err(e) { print(e); } }
            }
        ''')
        self.assertEqual(self.run_app([self.build(unit, 'scalar')], ['null', '"abc"', '1']),
                         ['null', '"abc"', 'expected string, got number', 'non-finite or invalid JSON number', '[]'])

    def test_masks_at_64_and_fallback_at_65(self):
        for count in (64, 65):
            with self.subTest(count=count):
                fields = {f'x{i}': i for i in range(count)}
                declaration = ''.join(f'{key}: Int; ' for key in fields)
                unit = self.unit('wide', 'struct Wide { ' + declaration + ''' }
                    func main() {
                        for s in lines(read_stdin()) {
                            match std.json_record.decode<Wide>(s) {
                                Ok(w) {
                                    match std.json_record.encode(w) { Ok(t) {print(t);} Err(e) {print(e);} }
                                }
                                Err(e) {print(e);}
                            }
                        }
                    }
                ''')
                valid = compact(fields)
                shuffled = compact(dict(reversed(list(fields.items()))))
                docs = [valid, ' ' + shuffled + ' ', compact(dict(fields, other=[None, 4])),
                        compact({k: v for k, v in fields.items() if k != 'x63'}),
                        shuffled[:-1] + r',"x\u0036\u0033":63}']
                out = self.run_app([self.build(unit, 'wide')], docs)
                self.assertEqual(out[:3], [valid] * 3)
                self.assertEqual(out[3], 'field "x63": missing')
                self.assertIn('duplicate', out[4])

    def test_wide_writers_share_helpers_for_scalars_arrays_and_nested_errors(self):
        fields = {f'i{i}': i for i in range(17)}
        decl = ''.join(f'{name}: Int; ' for name in fields)
        unit = self.unit('wide_writer', 'struct Wide { ' + decl + '''
                text: String; codes: Array<U8>; entries: Array<Entry>; marker: std.option.Option<Bool>;
            }
            struct Entry { ratio: Float; }
            func main() {
                match std.json_record.decode<Wide>(read_stdin()) {
                    Err(e) { print(e); }
                    Ok(doc) {
                        match std.json_record.encode(doc) { Ok(s) { print(s); } Err(e) { print(e); } }
                        let x = parse_float("1e300");
                        var entries = doc.entries;
                        push(entries, Entry { ratio: x * x });
                        match std.json_record.encode(doc) { Ok(s) { print(s); } Err(e) { print(e); } }
                    }
                }
            }
        ''')
        doc = compact(dict(fields, text='📎\n"', codes=[0, 1, 255], entries=[{'ratio': 2.5}], marker=True))
        expected = 'field "entries": index 1: field "ratio": non-finite or invalid JSON number'
        self.assertEqual(self.run_app([self.build(unit, 'wide_writer')], [doc]), [doc, expected])

    def test_nested_unknown_keys_duplicates_and_depth_boundary(self):
        unit = self.unit('depth', '''
            struct Tree { name: String; nodes: Array<Tree>; tip: Option<Bool>; }
            func main() {
                for s in lines(read_stdin()) {
                    match std.json_record.decode<Tree>(s) {
                        Ok(w) { match std.json_record.encode(w) { Ok(t) {print(t);} Err(e) {print(e);} } }
                        Err(e) {print(e);}
                    }
                }
            }
        ''')
        def nested(depth):
            node = dict(nodes=[], name='last', tip=None)
            for i in range(depth - 1):
                node = dict(nodes=[node], tip=i%2 == 0, name='node "' + str(i))
            return node
        doc = compact(nested(32))
        child = r'{"name":"a\n","nodes":[],"tip":null}'
        variants = [child, child.replace('name', r'na\u006de'),
                    child[:-1] + ',"other":{"nested":[1]}}',
                    child[:-1] + r',"\u006eame":"two"}',
                    child[:-1] + ',"other":{"x":1,"x":2}}',
                    child[:-1] + ',"other":[null,]}', child[:-1] + ',"tip":false}']
        docs = [doc, compact(nested(33))] + ['{"nodes":[' + v + '],"name":"p"}' for v in variants]
        actual = self.run_app([self.build(unit, 'depth')], docs)
        self.assertEqual(actual, self.run_app([self.build(unit, 'normal_depth', '#define SK_JSON_RECORD_NO_FAST 1\n')], docs))
        self.assertEqual(json.loads(actual[0]), nested(32))
        self.assertIn('maximum nesting depth', actual[1])
        self.assertEqual(actual[2:5], [compact(dict(name='p', nodes=[json.loads(child)], tip=None))] * 3)
        for why in actual[5:]:
            self.assertIn('invalid JSON at byte', why)

    def test_hidden_fields_cannot_cross_module_boundaries(self):
        (self.root / 'private_data.sak').write_text('''
            struct Internal { text: String; }
            pub struct Envelope { data: Array<Internal>; }
            pub func get() -> Envelope {return Envelope { data: [Internal {text: "x"}] };}
        ''', 'utf-8')
        for call in ('std.json_record.decode<private_data.Envelope>("{}")',
                     'std.json_record.encode(private_data.get())', 'indirect(private_data.get())'):
            with self.subTest(call=call), self.assertRaisesRegex(CompileError, "'Internal' is private"):
                self.unit('access', '''import private_data;
                    func indirect<T>(x:T) -> Result<String,String> {return std.json_record.encode(x);}
                    func main() {let v = ''' + call + ''';}
                ''')
        (self.root / 'published.sak').write_text('pub struct Row {key: Int; msg: String;}', 'utf-8')
        unit = self.unit('public_data', '''import published;
            func main() {
                match std.json_record.decode<published.Row>(read_stdin()) {
                    Ok(r) {print(r.msg);} Err(e) {print(e);}
                }
            }
        ''')
        self.assertEqual(self.run_app([self.build(unit, 'public_data')], ['{"key":1,"msg":"☕"}']), ['☕'])

    def test_parallel_workers_keep_views_and_discard_failed_attempts(self):
        unit = self.unit('parallel', '''
            struct Entry { value: String; count: Int; }
            func decode(s: String) -> Array<Entry> {
                match std.json_record.decode<Array<Entry>>(s) {
                    Ok(a) { return a; } Err(e) { return []; }
                }
            }
            func main() {
                let values = parallel_map(lines(read_stdin()), 4, decode);
                for a in values {
                    match std.json_record.encode(a) { Ok(s) { print(s); } Err(e) {print(e);} }
                }
            }
        ''')
        docs, results = [], []
        for i in range(512):
            row = dict(value='café ' + str(i) + ('\t🧊' if i % 2 else ''), count=i)
            raw = dict(row, meta=[i]) if i % 3 else dict(reversed(list(row.items())))
            docs.append(compact([row, raw]) + ('!' if i % 5 == 0 else ''))
            results.append(compact([] if i % 5 == 0 else [row, row]))
        self.assertEqual(self.run_app([self.build(unit, 'parallel')], docs), results)

    def test_allocation_counts_for_borrowed_strings_escapes_arrays_and_encoding(self):
        unit = self.unit('meter', r'''
            struct Pair { key: Int; text: String; }
            func main() {
                let n = parse_int(arg_at(0));
                let mode = arg_at(1);
                let plain = "{\"key\":1,\"text\":\"abc\"}";
                let escaped = "{\"key\":1,\"text\":\"a\\nb\"}";
                for i in 0..n {
                    if mode == "arrays" {
                        match std.json_record.decode<Array<Array<Int>>>("[[1],[2]]") {
                            Ok(a) { assert(a[1][0] == 2, "array"); } Err(e) {assert(false,e);}
                        }
                    } else if mode == "encode" {
                        match std.json_record.encode(Pair {key: 1, text: "a\nb"}) {
                            Ok(s) { assert(s == escaped, s); } Err(e) {assert(false,e);}
                        }
                    } else {
                        var data = plain;
                        if mode == "escaped" { data = escaped; }
                        if mode == "reversed" { data = " { \"text\" : \"abc\", \"key\" : 1 } "; }
                        match std.json_record.decode<Pair>(data) {
                            Ok(p) { assert(p.key == 1 && len(p.text) == 3, "pair"); } Err(e) {assert(false,e);}
                        }
                    }
                }
            }
        ''')
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        exe = self.build(unit, 'meter', '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n')
        def calls(n, mode):
            p = subprocess.run([exe, str(n), mode], capture_output=True, cwd=self.root, timeout=15)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn(b'live=0', p.stderr)
            return int(p.stderr.split(b'calls=')[1].split()[0])
        for mode, expected in [('plain', 0), ('reversed', 0), ('escaped', 1), ('encode', 1), ('arrays', 3)]:
            with self.subTest(mode=mode):
                self.assertEqual(calls(501, mode) - calls(1, mode), 500 * expected)

    def test_file_pages_live_across_refills_and_roll_back_before_fallback(self):
        unit = self.unit('pages', '''
            import std.fs;
            struct Event { text: String; n: Int; }
            func main() {
                let f = std.fs.open(arg_at(0));
                assert(f.ok, f.error);
                var saved: Array<String> = [];
                var i = 0;
                while true {
                    let line = std.fs.line(f.value, 4096);
                    assert(line.ok, line.error);
                    if line.done {break;}
                    match std.json_record.decode<Event>(line.value) {
                        Ok(event) {
                            assert(event.n == i && i % 701 != 700, "unexpected record");
                            if i % 997 == 0 {push(saved, event.text);}
                        }
                        Err(e) {assert(i % 701 == 700, e);}
                    }
                    i = i + 1;
                }
                assert(std.fs.close(f.value).ok, "close");
                print(i);
                for text in saved {print(text);}
            }
        ''')
        path = self.root / 'pages.jsonl'
        rows, kept = 15000, []
        with path.open('wb') as output:
            for i in range(rows):
                value = '«' + str(i) + '\t"\\☕' + 'ü' * (i % 53)
                row = dict(text=value, n=i)
                if i % 997 == 0 and i % 701 != 700:
                    kept.append(value)
                if i % 613 == 17:
                    row['extra'] = [True, 'ignored']
                if i % 463 == 15:
                    row = dict(reversed(list(row.items())))
                doc = compact(row)
                if i % 701 == 700:
                    doc = doc[:-1] + (r',"\u006e":1}' if i % 2 else ',"invalid":[1,]}')
                output.write((doc + '\n').encode())
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        header = '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n'
        calls = []
        for name, flags in [('packed', ''), ('unpacked', '#define SK_JSON_RECORD_NO_PAGES 1\n'),
                            ('stress_pages', '#define SK_GC_STRESS 1\n')]:
            src = self.root / (name + '.c')
            src.write_text(header + flags + unit.emit_c(), 'ascii')
            exe = src.with_suffix('.exe')
            unit.link(src, exe, 'native', ())
            run = subprocess.run([exe, path], capture_output=True, cwd=self.root, timeout=40)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.decode().splitlines(), [str(rows), *kept])
            self.assertIn(b'live=0', run.stderr)
            calls.append(int(run.stderr.split(b'calls=')[1].split()[0]))
        self.assertLess(calls[0] * 5, calls[1])

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_matches_native(self):
        wasm = build_executable(self.rows, self.root / 'rows.wasm', target='wasm32-wasi')
        record = dict(id=-2**63, text='こんにちは\n', flag=True, price=1.25, tiny=127, wide=2**32-1)
        docs = [compact(record), compact(dict(record, extra=None)), '{}', compact(record) + '!', compact(dict(record, id=2**64))]
        self.assertEqual(self.run_app(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], docs),
                         self.run_app([self.native], docs))
