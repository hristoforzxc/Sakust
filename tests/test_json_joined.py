"""Projection of fragmented JSON strings is typed, bounded and independently checked."""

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
HEADERS = '''
import std.fs;
import std.json;
import std.json_record;
import std.json_stream;
import std.option;
import std.result;
struct Run { string: String json("insert", "legacy"); }
'''
PROGRAM = HEADERS + '''
struct Entry {
    body: Joined<Run> json("body", "runs");
    tags: Option<Joined<String>>;
    id: Int;
}
func read(input: std.json_stream.Reader) -> std.result.Result<Int, String> {
    let first = std.json_stream.next(input)?;
    var saved: Array<Entry> = [];
    var n = 0;
    while true {
        let item = std.json_stream.read_record<Entry>(input)?;
        match item.part {
            EndArray { break; }
            EndObject { return ::Err("object"); }
            Done { return ::Err("end"); }
            Value(entry) {
                if arg_at(1) == "all" || n % 251 == 0 { push(saved, entry); }
            }
            Other(other) { print(other.reason); }
        }
        n = n + 1;
    }
    let end = std.json_stream.next(input)?;
    for e in saved {
        let text = std.json_record.decode<Joined<Run>>(std.json.quote(e.body.value))?;
        assert(text.value == e.body.value, "normalized value changed");
        print(std.json_record.encode(e)?);
    }
    return ::Ok(n);
}
func main() {
    let f = std.fs.open(arg_at(0));
    assert(f.ok, f.error);
    defer std.fs.close(f.value);
    match read(std.json_stream.from_file(f.value, 1048576)) {
        Ok(n) { print(n); }
        Err(err) { print("error " + err); }
    }
}
'''


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


class JoinedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='joined text ')
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name).resolve()
        cls.path = cls.folder / 'sample.sak'
        cls.path.write_text(PROGRAM, 'utf-8')
        cls.unit = compile_source_file(cls.path)
        cls.fast = cls.build('direct', '#define SK_GC_STRESS 1\n')
        cls.tree = cls.build('tree', '#define SK_JSON_RECORD_NO_FAST 1\n#define SK_GC_STRESS 1\n')

    @classmethod
    def build(cls, name, flags):
        src = cls.folder / (name + '.c')
        src.write_text(flags + cls.unit.emit_c(), 'ascii')
        exe = src.with_suffix('.exe')
        cls.unit.link(src, exe, 'native', ())
        return exe

    def run_json(self, raw, exe, mode='all', meter=False):
        path = self.folder / 'input.json'
        path.write_bytes(raw.encode() if isinstance(raw, str) else raw)
        cmd = [*exe, '/data/input.json'] if isinstance(exe, list) else [exe, path]
        p = subprocess.run([*cmd, mode], cwd=self.folder, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[:500])
        lines = p.stdout.decode().split('\n')[:-1]
        if not meter:
            self.assertEqual(p.stderr, b'')
            return lines
        counters = {k: int(v) for k, v in (x.split('=') for x in p.stderr.decode().split() if '=' in x)}
        self.assertEqual(counters['live'], 0)
        return lines, counters

    def test_string_array_aliases_spills_and_normalized_encoding(self):
        rng = random.Random(710)
        rows, expected = [], []
        for i in range(240):
            parts = [rng.choice(['', 'abc', '\r\n\t', '👋', '\\"', 'Σ', '猫' * 30])
                     for _ in range(i % 19)]
            mixed = [p if j % 3 == 0 else dict(legacy='wrong', insert=p, meta=[1, {'α': True}])
                     if j % 3 == 1 else dict(legacy=p) for j, p in enumerate(parts)]
            row = dict(runs=mixed, tags=parts[::-1], id=i)
            if i % 5 == 0:
                row['body'] = ''.join(parts)
                row['runs'] = ['wrong']
            rows.append(row)
            expected.append(wire(dict(body=''.join(parts), tags=''.join(parts[::-1]), id=i)))
        for n in (0, 1, 4, 5, 6, 16, 65, 255, 1022, 1023, 1024, 4096, 65535, 66000):
            rows.append(dict(body=['x' * n, {'insert': '\n'}, ''], id=n))
            expected.append(wire(dict(body='x' * n + '\n', tags=None, id=n)))
        rows.append(dict(body=['q'] * 12000, id=-1))
        expected.append(wire(dict(body='q' * 12000, tags=None, id=-1)))
        for exe in (self.fast, self.tree):
            self.assertEqual(self.run_json(wire(rows), exe), [*expected, str(len(rows))])

    def test_errors_roll_back_pages_and_keep_earlier_values(self):
        rows = [dict(body=['a\tb', dict(insert='x\n')], id=0), dict(body=None, runs='unused', id=1),
                dict(body=['a'] * 10 + [dict(legacy='ignored', insert=None)], id=2),
                dict(body=[dict(wrong=True)], id=3), dict(body=[False], id=4),
                dict(body=[], tags=[dict(insert='x')], id=5), dict(body='a', id=6),
                dict(runs='ok', body=['\n', 'B'], id=7)]
        expected = ['field "body": expected string or array, got null',
                    'field "body": index 10: field "string": expected string, got null',
                    'field "body": index 0: field "string": missing',
                    'field "body": index 0: expected string or object, got bool',
                    'field "tags": index 0: expected string, got object',
                    wire(dict(body='a\tbx\n', tags=None, id=0)), wire(dict(body='a', tags=None, id=6)),
                    wire(dict(body='\nB', tags=None, id=7)), '8']
        raw = '[' + ' ' * 20000 + wire(rows)[1:]
        for exe in (self.fast, self.tree):
            self.assertEqual(self.run_json(raw, exe), expected)
        for item in [b'"\\u0000"', b'"\\uD840"', b'"\xff"', b'"\xf0\x90"', b'"x",',
                     b'{"insert":"a","insert":"b"}', b'{"insert":"x","extra":{"a":1,"a":2}}']:
            raw = b'[{"id":99,"body":["start\\n",' + item + b']}]'
            result = self.run_json(raw, self.fast)
            self.assertEqual(result, self.run_json(raw, self.tree))
            self.assertTrue(result[0].startswith('error JSON byte '))

    def test_no_per_record_allocation_for_short_runs(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        flags = '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n'
        compact = self.build('compact', flags)
        separate = self.build('separate', flags + '#define SK_JSON_RECORD_NO_PAGES 1\n')
        rows = [dict(id=i, body=['Δ', dict(insert='line\n'), 'end']) for i in range(5000)]
        expected = [wire(dict(body='Δline\nend', tags=None, id=i)) for i in range(0, len(rows), 251)]
        a, x = self.run_json(wire(rows), compact, 'few', meter=True)
        b, y = self.run_json(wire(rows), separate, 'few', meter=True)
        self.assertEqual(a, b)
        self.assertEqual(a, [*expected, str(len(rows))])
        self.assertLess(x['calls'] * 8, y['calls'])
        self.assertLess(x['peak'], 1024 * 1024)

    def test_long_run_storage_scales_with_output_bytes(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        flags = '#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 1500000\n' + meter + '\n'
        compact = self.build('long', flags)
        # Storing 70,000 independent string descriptors alone would exceed
        # this budget on 64-bit hosts. Include refills, output and cleanup.
        for chunk in ('q', '\n'):
            raw = wire([dict(id=11, body=[chunk] * 70000)])
            actual, counts = self.run_json(raw, compact, meter=True)
            self.assertEqual(actual, [wire(dict(body=chunk * 70000, tags=None, id=11)), '1'])
            self.assertLess(counts['peak'], 1500000)

    def test_spill_boundaries_and_late_failures_match_the_tree(self):
        rows = []
        for n in (15, 16, 17, 18, 31, 32, 61, 62, 63, 64, 65, 127, 128, 129, 1023, 1024, 1025):
            run = ['x'] * n + ['\n', '🎉', '\t\\', dict(insert='Б', legacy='old'), '🐈' * 80, '']
            rows.append(dict(id=n, body=run, tags=['a'] * n + ['x' * n + '\n']))
        rows.append(dict(body=['abc'] * 17 + [dict(legacy='wrong', insert=4)], id=-1))
        rows.append(dict(body=['escape\n'] * 29 + ['valid'], id=99))
        raw = json.dumps(rows, separators=(',', ':'))
        expected = self.run_json(raw, self.tree)
        self.assertIn('index 17', expected[0])
        self.assertEqual(json.loads(expected[-2])['body'], 'escape\n' * 29 + 'valid')
        self.assertEqual(self.run_json(raw, self.fast), expected)
        prefix = b'[{"id":1,"body":[' + b'"x",' * 61
        for bad in [b'"\\u0000"', b'"\\ud800"', b'"\\udf01"', b'"\\q"', b'"a\\nb\x00"',
                    b'"\\ud840\\udc10', b'"\\t\\n"   ,', b'"foo\\n\\t\xff"']:
            data = prefix + bad + b']}]'
            with self.subTest(bad=bad):
                actual = self.run_json(data, self.fast)
                self.assertTrue(actual[0].startswith('error JSON byte '), actual)
                self.assertEqual(actual, self.run_json(data, self.tree))

    def test_invalid_projection_and_ambiguous_alternatives_are_compile_errors(self):
        invalid = ['Int', 'Many', 'Bad', 'Option<String>', 'Joined<Run>', 'std.json_record.Number', 'std.fs.Reader']
        cases = [(f'Joined<{t}>', 'single String field') for t in invalid]
        cases += [('Either<Joined<String>, String>', 'both accept string'),
                  ('Either<Array<Int>, Joined<Run>>', 'both accept array')]
        for t, reason in cases:
            with self.subTest(t=t), self.assertRaisesRegex(CompileError, reason):
                path = self.folder / 'invalid.sak'
                path.write_text(HEADERS + '''
                    struct Many { a: String; b: String; }
                    struct Bad { count: Int; }
                    func main() { let item = std.json_record.decode<''' + t + '''>("[]"); }
                ''', 'utf-8')
                compile_source_file(path)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_matches_native(self):
        wasm = build_executable(self.unit, self.folder / 'text.wasm', target='wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]
        raw = wire([dict(body=['👋', dict(insert='\n'), 'ok'], id=i) for i in range(1100)])
        self.assertEqual(self.run_json(raw, cmd, 'few'), self.run_json(raw, self.fast, 'few'))
