"""Typed stream events share the reader's byte, depth, lifetime and error contracts."""

import json
import os
from pathlib import Path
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
'''
PROGRAM = HEADERS + '''
struct Piece { text: String; }
struct Row {
    id: Int;
    text: Either<String, Array<Either<String, Piece>>>;
    label: Option<Either<String, U8>>;
}
func read(input: std.json_stream.Reader, quiet: Bool) -> std.result.Result<Int, String> {
    let first = std.json_stream.next(input)?;
    var saved: Array<Row> = [];
    var other: Array<std.json.Value> = [];
    var n = 0;
    while true {
        let item = std.json_stream.read_record<Row>(input)?;
        match item.part {
            Value(row) {
                if !quiet { print(f"{item.offset} {std.json.quote(item.key)} {std.json_record.encode(row)?}"); }
                if n % 997 == 0 { push(saved, row); }
            }
            Other(alt) {
                if !quiet { print(f"{item.offset} {std.json.quote(item.key)} {alt.reason}"); }
                if len(other) < 3 { push(other, alt.value); }
            }
            EndObject { break; }
            EndArray { break; }
            Done { return ::Err("expected container"); }
        }
        n = n + 1;
    }
    let eof = std.json_stream.read_record<Row>(input)?;
    match eof.part {
        Done {}
        EndObject { return ::Err("unexpected object end"); }
        EndArray { return ::Err("unexpected array end"); }
        Other(bad) { return ::Err("unexpected value"); }
        Value(extra) { return ::Err("unexpected row"); }
    }
    let again = std.json_stream.next(input)?;
    assert(again.offset == eof.offset, "unstable EOF");
    for row in saved { print(std.json_record.encode(row)?); }
    for v in other { print(std.json.stringify(v)); }
    return ::Ok(n);
}
func main() {
    let path = arg_at(0);
    let f = std.fs.open(path);
    assert(f.ok, f.error);
    defer std.fs.close(f.value);
    let limit = parse_int(arg_at(1));
    var input = std.json_stream.from_file(f.value, limit);
    if arg_at(2) == "window" {
        let opened = std.json_stream.next(input);
        let at = std.fs.tell(f.value);
        assert(at.ok, at.error);
        print(at.value);
        return;
    }
    if arg_at(2) == "memory" {
        input = std.json_stream.from_bytes(read_bytes(path), limit);
    }
    let alias = input;
    match read(input, arg_at(3) == "quiet") {
        Ok(n) { print(n); }
        Err(reason) {
            match std.json_stream.next(alias) {
                Err(again) { assert(again == reason, "different error through alias"); }
                Ok(item) { assert(false, "accepted after failure"); }
            }
            match std.json_stream.read_record<Row>(input) {
                Err(again) { assert(again == reason, "different typed error"); }
                Ok(item) { assert(false, "resumed typed reader"); }
            }
            print("error " + reason);
        }
    }
}
'''


MIXED_READS = HEADERS + '''
struct Tag {
    value: Int json("abc", "abcd", "a", "", "дата", "this-is-a-very-long-key-to-exercise-ordinary-decoding");
}
func typed<T>(input: std.json_stream.Reader) -> std.result.Result<std.json_stream.Record<T>, String> {
    let item = std.json_stream.read_record<T>(input)?;
    match item.part {
        Value(v) { print(f"{item.offset} {std.json_record.encode(v)?}"); }
        Other(other) { print(f"{item.offset} other {std.json.stringify(other.value)}"); }
        EndArray { print(f"{item.offset} ]"); }
        EndObject { print(f"{item.offset} end-object"); }
        Done { print(f"{item.offset} done"); }
    }
    return ::Ok(item);
}
func walk(input: std.json_stream.Reader) -> std.result.Result<Bool, String> {
    let alias = input;
    for i in 0..len(arg_at(4)) {
        let c = byte_at(arg_at(4), i);
        if c == 115 { let a = typed<String>(input)?; }
        else if c == 97 { let a = typed<Array<String>>(alias)?; }
        else if c == 105 { let a = typed<Int>(input)?; }
        else if c == 116 { let a = typed<Tag>(alias)?; }
        else if c == 98 { let a = typed<Bool>(input)?; }
        else if c == 120 { let a = std.json_stream.skip_rest(input)?; }
        else {
            let item = if c == 114 { std.json_stream.read(alias)? } else { std.json_stream.next(input)? };
            print(item.offset);
        }
    }
    return ::Ok(true);
}
func main() {
    let path = arg_at(0);
    let f = std.fs.open(path);
    assert(f.ok, f.error);
    defer std.fs.close(f.value);
    let limit = parse_int(arg_at(1));
    var input = std.json_stream.from_file(f.value, limit);
    if arg_at(2) == "memory" { input = std.json_stream.from_bytes(read_bytes(path), limit); }
    match walk(input) {
        Ok(done) { print("ok"); }
        Err(reason) {
            match std.json_stream.read(input) {
                Err(again) { assert(again == reason, "error lost"); }
                Ok(item) { assert(false, "accepted invalid suffix"); }
            }
            print("error " + reason);
        }
    }
}
'''


DUAL_READERS = HEADERS + r'''
struct Piece { text: String; }
struct Row { id: Int; text: Joined<Piece>; }
func take(r: std.json_stream.Reader) -> std.result.Result<Row, String> {
    let it = std.json_stream.read_record<Row>(r)?;
    match it.part {
        Value(row) { return ::Ok(row); }
        Other(alt) { return ::Err(alt.reason); }
        EndArray { return ::Err("early close"); }
        EndObject { return ::Err("unexpected object"); }
        Done { return ::Err("unexpected EOF"); }
    }
}
func start(f: std.fs.Reader) -> std.result.Result<std.json_stream.Reader, String> {
    let r = std.json_stream.from_file(f, 1048576);
    let opened = std.json_stream.next(r)?;
    return ::Ok(r);
}
func finish(r: std.json_stream.Reader) -> std.result.Result<Int, String> {
    let closed = std.json_stream.next(r)?;
    let eof = std.json_stream.next(r)?;
    return ::Ok(eof.offset);
}
func read(a: std.fs.Reader, b: std.fs.Reader, n: Int) -> std.result.Result<Int, String> {
    let left = start(a)?;
    let right = start(b)?;
    var keep: Array<Row> = [];
    for i in 0..n {
        let one = take(left)?;
        let two = take(right)?;
        assert(one.id == i && two.id == i + n, "order");
        if i % 71 == 0 { push(keep, one); push(keep, two); }
    }
    let apos = finish(left)?;
    let bpos = finish(right)?;
    assert(apos == std.fs.tell(a).value && bpos == std.fs.tell(b).value, "prefix counted twice");
    assert(std.fs.close(a).ok, "close first file");
    assert(std.fs.seek(b, 0).ok, "rewind");
    let again = start(b)?;
    for i in 0..n {
        let row = take(again)?;
        assert(row.id == i + n, "order after rewind");
    }
    assert(finish(again)? == bpos, "offset after rewind");
    assert(std.fs.close(b).ok, "close second file");
    for row in keep { print(std.json_record.encode(row)?); }
    return ::Ok(apos + bpos);
}
func main() {
    let a = std.fs.open(arg_at(0));
    let b = std.fs.open(arg_at(1));
    assert(a.ok && b.ok, "open");
    match read(a.value, b.value, parse_int(arg_at(2))) {
        Err(reason) { assert(false, reason); }
        Ok(size) { print(size); }
    }
}
'''


def wire(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


class StreamRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust stream records ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.path = cls.root / 'records.sak'
        cls.path.write_text(PROGRAM, 'utf-8')
        cls.unit = compile_source_file(cls.path)
        cls.fast = cls.build('typed', '#define SK_GC_STRESS 1\n')
        # Measure read-ahead so split cases follow the actual file reader.
        probe = cls.root / 'window.json'
        probe.write_bytes(b'[' + b' ' * (1 << 20))
        cls.window = int(subprocess.check_output([cls.fast, probe, '1024', 'window', 'quiet'], cwd=cls.root, timeout=30))
        if not 1025 < cls.window < probe.stat().st_size:
            raise AssertionError(cls.window)
        cls.slow = cls.build('tree', '#define SK_GC_STRESS 1\n#define SK_JSON_RECORD_NO_FAST 1\n'
                                   '#define SK_JSON_NO_SHAPE 1\n')

    @classmethod
    def build(cls, name, flags):
        c = cls.root / (name + '.c')
        c.write_text(flags + cls.unit.emit_c(), 'ascii')
        exe = c.with_suffix('.exe')
        cls.unit.link(c, exe, 'native', ())
        return exe

    def run_data(self, data, *, limit=1 << 20, mode='file', quiet=False, exe=None, meter=False, ops=''):
        if isinstance(data, str):
            data = data.encode()
        path = self.root / 'input.json'
        path.write_bytes(data)
        bin = exe or self.fast
        cmd = [*bin, '/data/input.json'] if isinstance(bin, list) else [bin, path]
        p = subprocess.run([*cmd, str(limit), mode, 'quiet' if quiet else 'verbose', ops], cwd=self.root,
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, (data[:120], p.stderr[:300]))
        result = p.stdout.decode().split('\n')[:-1]
        if meter:
            self.assertIn(b'live=0', p.stderr)
            return result, {k: int(v) for k, v in (s.split('=') for s in p.stderr.decode().split() if '=' in s)}
        self.assertEqual(p.stderr, b'')
        return result

    def test_alternate_shapes_preserve_valid_trees_and_exact_offsets(self):
        raw = r'{"\u0061":{"id":1,"text":["a",{"type":"bold","text":"b"}]},"":42,"c":{"text":"✨","id":3,"label":8}}'
        expected = [f'{raw.index("{", 1)} "a" ' + wire(dict(id=1, text=['a', {'text': 'b'}], label=None)),
                    f'{raw.index("42")} "" expected object, got number',
                    f'{raw.index("{", raw.index("42"))} "c" ' + wire(dict(id=3, text='✨', label=8)),
                    wire(dict(id=1, text=['a', {'text': 'b'}], label=None)), '42', '3']
        for exe in (self.fast, self.slow):
            self.assertEqual(self.run_data(raw, exe=exe), expected)
        docs = [[], {}, None, {'text': 'x', 'id': 1, 'label': 256}, {'id': 9, 'text': [True]}]
        out = self.run_data(wire(docs))
        self.assertEqual(out, self.run_data(wire(docs), exe=self.slow))
        self.assertIn('outside U8 range', out[3])
        self.assertIn('index 0', out[4])
        self.assertEqual(out[-4:], ['[]', '{}', 'null', '5'])

    def test_reordered_fields_unknown_names_and_late_errors(self):
        rng = random.Random(2712)
        entries = []
        for i in range(300):
            row = dict(id=i, text=['a', dict(text='б\t"👋', other=i)] if i % 2 else 'text',
                       label=[None, 7, 'z'][i % 3])
            fields = list(row.items()) + [(f'u{j}', [{'a': [None, 1e-7, '☕\n']}]) for j in range(i % 16)]
            rng.shuffle(fields)
            entries.append(dict(fields))
        data = wire(entries)
        out = self.run_data(data)
        self.assertEqual(out, self.run_data(data, exe=self.slow))
        self.assertEqual(out[-1], '300')
        prefix = b'[' + wire(entries[0]).encode() + b','
        start = b'{"id":13,"text":"ok",' + b''.join(f'"k{n}":1,'.encode() for n in range(15))
        for bad in (br'"k\u0030":2', br'"\u0069d":2', br'"other":[{"x":1,"\u0078":0}]', br'"z":[1,]',
                    br'"u":"\u0000"', br'"c":"\uDC00"', b'"q":1e-', b'"rare":false!'):
            raw = prefix + start + bad + b'}]'
            out = self.run_data(raw)
            self.assertEqual(out, self.run_data(raw, exe=self.slow))
            self.assertTrue(out[-1].startswith('error JSON byte '), out)
        for bad in (b'[{},]', b'[] true', br'{"k":1,"\u006b":2}', b'[{"id":1,"text":"\xff"}]', b'[{"z":1'):
            self.assertTrue(self.run_data(bad)[-1].startswith('error JSON byte '))

    def test_limits_bom_depth_escapes_and_block_splits(self):
        token = wire({'id': 2, 'text': ['a\\', {'text': '📦\t"'}], 'unknown': [False, '🍵']}).encode()
        for i in [1, 7, token.index('📦'.encode()) + 1, token.index(b'\\') + 1, len(token) - 1, len(token)]:
            prefix = b'\xef\xbb\xbf[' + b' ' * (self.window - 4 - i)
            data = prefix + token + b']'
            out = self.run_data(data, limit=len(token))
            self.assertEqual(out, self.run_data(data, mode='memory', limit=len(token)))
            self.assertEqual(int(out[0].split(' ')[0]), len(prefix))
            self.assertIn('value exceeds byte limit', self.run_data(data, limit=len(token) - 1)[-1])
        for n in (62, 63):
            data = '[{"text":"x","id":1,"skip":' + '[' * n + 'null' + ']' * n + '}]'
            out = self.run_data(data)
            if n == 62:
                self.assertEqual(out[-1], '1')
            else:
                self.assertIn('maximum nesting depth is 64', out[-1])
        large = wire([dict(text='🧊' * 40000, id=1), 4])
        self.assertEqual(self.run_data(large), self.run_data(large, mode='memory'))
        self.assertEqual(self.run_data('[]'), ['0'])

    def test_direct_window_and_boundary_scanner_agree_on_bytes_limits_and_failures(self):
        reference = self.build('boundary', '#define SK_GC_STRESS 1\n#define SK_JSON_STREAM_NO_WINDOW 1\n')
        token = wire(dict(id=-2, text=['π\\', {'text': '🧊\t"'}], label='\n')).encode()
        # Leave retained values on both sides of the speculative read. Some
        # failures occur after the decoder has allocated arrays or strings.
        first = wire(dict(id=1, text='first\n')).encode()
        start = b'[' + first + b','
        tail = b',' + first + b']'
        cases = [(start + token + tail, len(token) + k) for k in (-1, 0, 1)]
        cases.extend((start + token + sep, 1000) for sep in (b'', b':1]', b' true]', b',]', b']x', b'\0]'))
        for n in (62, 63):
            nested = b'{"id":1,"text":"hi","skip":' + b'[' * n + b'0' + b']' * n + b'}'
            cases.append((start + nested + tail, 1000))
        for bad in (b'\0', b'\xc0\x80', b'\xed\xa0\x80', b'\xf4\x90\x80\x80', b'\xf0\x9f',
                    br'\u0000', br'\uD8ff', br'\uD800\u0041', br'\z'):
            for key in (b'text', b'ignore'):
                data = b'{"id":2,"' + key + br'":"line\n' + bad + b'"}'
                cases.append((start + data + tail, 1000))
        for split in (1, token.index('🧊'.encode()) + 2, token.index(b'\\') + 1, len(token) - 1, len(token)):
            data = start + b' ' * (self.window - len(start) - split) + token + tail
            cases.append((data, len(token)))
        for raw, limit in cases:
            with self.subTest(end=raw[-64:], limit=limit):
                expected = self.run_data(raw, exe=reference, limit=limit)
                for mode in ('memory', 'file'):
                    self.assertEqual(self.run_data(raw, mode=mode, limit=limit), expected)

    def test_consumed_file_windows_are_recycled_while_earlier_values_survive(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        exe = self.build('retired', '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n')
        row = dict(id=1, text='☕ saved', label='a\nb')
        other = {'mismatch': [17, 'keep me']}
        last = dict(id=-2, text='after', label=34)
        gap = b' ' * (4 << 20)
        data = b'[' + wire(row).encode() + b',' + gap + wire(other).encode() + b',' + gap + wire(last).encode() + b']'
        output, counts = self.run_data(data, exe=exe, meter=True, quiet=True)
        self.assertEqual(output, [wire(row), wire(other), '3'])
        self.assertLess(counts['peak'], 192 * 1024)
        self.assertLess(counts['requested'], 512 * 1024)

    def test_large_escaped_rows_reuse_only_dead_pages_across_refills(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        flags = '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n'
        cached = self.build('large', flags)
        uncached = self.build('cold', flags + '#define SK_JSON_STREAM_NO_CACHE 1\n')
        # Every 997th row escapes the loop. Vary the spelling so a stale
        # page reused by the next read corrupts output even at equal lengths.
        rows = []
        for i in range(2050):
            text = f'№{i}\t' + 'текст\n"a"\\' * (315 + i % 37) + f'/{i}'
            rows.append(dict(id=i, text=text, label=None))
        data = wire(rows).encode()
        expected = [wire(row) for row in rows[::997]] + [str(len(rows))]
        first, warm = self.run_data(data, exe=cached, quiet=True, meter=True)
        second, cold = self.run_data(data, exe=uncached, quiet=True, meter=True)
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)
        self.assertLess(warm['requested'] * 2, cold['requested'])
        self.assertLess(warm['peak'], 384 * 1024)
        # Split an escape at the end of a tentative read. Compare the
        # diagnostic and the last retained value with the document reader.
        start = b'[' + wire(rows[0]).encode() + b','
        part = b'{"id":2,"text":"before\\n' + b'y' * 6144 + b'\\'
        start += b' ' * (self.window - len(start) - len(part)) + part
        for suffix in (b'n"}]', br'uD83D\uDE80"}]', b'', b'q"}]', br'u0000"}]', br'uD83D"}]'):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.run_data(start + suffix), self.run_data(start + suffix, exe=self.slow))

    def test_alternating_files_rewind_cached_pages_and_allocation_failure(self):
        src = self.root / 'dual.sak'
        src.write_text(DUAL_READERS, 'ascii')
        unit = compile_source_file(src)
        raw = unit.emit_c()
        scratch = 'e->json = calloc(1, sizeof(*e->json));'
        self.assertEqual(raw.count(scratch), 1)
        grow = 'sk_json_scratch *more = realloc(e->json, sizeof(*more) + n);'
        self.assertEqual(raw.count(grow), 1)
        n = 1300
        paths, keep = [], []
        for k in range(2):
            rows = []
            for i in range(n):
                index = k * n + i
                text = ('левый' if k == 0 else '右') + str(index) + '\n' + 'z' * (i % 252)
                body = text if i % 3 == 0 else [text[:1], dict(text=text[1:])]
                rows.append(dict(id=index, text=body))
                if i % 71 == 0:
                    keep.append((i, k, wire(dict(id=index, text=text))))
            path = self.root / f'rows{k}.json'
            path.write_bytes(wire(rows).encode())
            paths.append(path)
        expected = [value for i, k, value in sorted(keep)] + [str(sum(p.stat().st_size for p in paths))]
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        for name, flags, source in [('both', '', raw), ('uncached', '#define SK_JSON_STREAM_NO_CACHE 1\n', raw),
                                    ('oom', '', raw.replace(scratch, 'e->json = NULL;')),
                                    ('prefix_oom', '', raw.replace(grow, 'sk_json_scratch *more = NULL;'))]:
            with self.subTest(mode=name):
                c = src.with_suffix('.c')
                c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + meter + '\n' + flags + source, 'ascii')
                exe = c.with_suffix('.exe')
                unit.link(c, exe, 'native', ())
                p = subprocess.run([exe, *paths, str(n)], cwd=self.root, capture_output=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')
                self.assertEqual(p.stdout.decode().splitlines(), expected)

    def test_read_error_mid_token_is_sticky_across_reader_aliases(self):
        source = self.root / 'closed.sak'
        source.write_text(HEADERS + '''
            func main() {
                let f = std.fs.open(arg_at(0));
                assert(f.ok, f.error);
                let r = std.json_stream.from_file(f.value, 1048576);
                let alias = r;
                let start = std.json_stream.next(r);
                match std.json_stream.read_record<String>(alias) {
                    Ok(item) {
                        std.fs.close(f.value);
                        match std.json_stream.read_record<String>(r) {
                            Err(why) {
                                match std.json_stream.next(alias) {
                                    Err(same) { assert(why == same, "lost file error"); print(why); }
                                    Ok(bad) { assert(false, "resumed a broken stream"); }
                                }
                            }
                            Ok(bad) { assert(false, "used closed file"); }
                        }
                        match item.part {
                            Value(saved) { print(saved); }
                            EndArray {} EndObject {} Done {} Other(mismatch) {}
                        }
                    }
                    Err(reason) { assert(false, reason); }
                }
            }
        ''', 'ascii')
        app = compile_source_file(source)
        c = source.with_suffix('.c')
        c.write_text('#define SK_GC_STRESS 1\n' + app.emit_c(), 'ascii')
        exe = c.with_suffix('.exe')
        app.link(c, exe, 'native', ())
        output = self.run_data(wire(['первый', 'z' * 180000]), exe=exe)
        self.assertRegex(output[0], r'^JSON byte [1-9][0-9]*: .*closed')
        self.assertEqual(output[1:], ['первый'])

    def test_interleaved_reader_aliases_root_kinds_and_compact_keys(self):
        src = self.root / 'interleaved.sak'
        src.write_text(MIXED_READS, 'utf-8')
        unit = compile_source_file(src)
        def build(name, flags):
            c = self.root / (name + '.c')
            c.write_text('#define SK_GC_STRESS 1\n' + flags + unit.emit_c(), 'ascii')
            exe = c.with_suffix('.exe')
            unit.link(c, exe, 'native', ())
            return exe
        direct = build('mixed', '')
        general = build('general', '#define SK_JSON_STREAM_NO_ARRAY 1\n#define SK_JSON_RECORD_NO_KEYS 1\n')
        tree = build('mixed_tree', '#define SK_JSON_RECORD_NO_FAST 1\n')
        cases = [
            ('["first",["second"],-3,true,{"abc":1},null,{},"end"]', 'nsaibtrnnsnn', True),
            ('[["first", "second"], ["third"],[],[1, 2],false]', 'nnssnnsnnnnxbnn', True),
            ('[["x",{},["a"]], [{"a":1,"abcd":2}]]', 'nnsranntsss', True),
            (' [\n "x" \t,\r\n [ "\u03c0" ] , { "abc" : 3 } ] ', 'nsatss', True),
            ('["x",42,[1,2],false]', 'niassss', True),
            ('true', 'bb', True), ('-2', 'ii', True), ('"alpha"', 'ss', True),
            ('["alice","bob"]', 'aa', True), ('{"":1}', 'tt', True),
            ('{"дата":-18}', 'tt', True), ('{"this-is-a-very-long-key-to-exercise-ordinary-decoding":5}', 'tt', True),
            (r'[{"\u0061bc":1,"abcd":3},{"abc":2,"\u0061bc":0}]', 'nttt', False),
            ('[{"abcd":1,"abc":2,"abc":3}]', 'ntt', False), ('[{1abc":1}]', 'ntt', False),
        ]
        for sep in ('', ' ', ':', ';', ',,', ',]', '] [', '\x00', ' ,\t', ' ,\n'):
            cases.append(('["ok"' + sep + '"next"]', 'nssss', sep in (' ,\t', ' ,\n')))
        for pad in range(self.window - 7, self.window + 1):
            cases.append(('[' + ' ' * pad + '"ok",{"abcd":9,"a":1}]', 'nstss', True))
        for raw, ops, ok in cases:
            with self.subTest(raw=raw[-72:], ops=ops):
                expected = self.run_data(raw, exe=tree, ops=ops)
                self.assertEqual(expected[-1] == 'ok', ok, expected)
                for exe in (direct, general):
                    for mode in ('file', 'memory'):
                        self.assertEqual(self.run_data(raw, exe=exe, mode=mode, ops=ops), expected)

    def test_escaped_page_can_survive_an_intervening_array_and_failed_read(self):
        parts = ['a\t', {'text': 'z\n👋'}]
        row = dict(id=1, text=parts, label='\\')
        other = dict(id=2, text=parts, label=256)
        rows = [other if i % 997 == 3 else dict(row, id=i) for i in range(3990)]
        raw = wire(rows)
        expected = [wire(rows[i]) for i in range(0, len(rows), 997)] + [wire(other)] * 3 + [str(len(rows))]
        for mode in ('file', 'memory'):
            self.assertEqual(self.run_data(raw, mode=mode, quiet=True), expected)
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        flags = '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n'
        with_pages = self.build('with_pages', flags)
        no_pages = self.build('no_pages', flags + '#define SK_JSON_RECORD_NO_PAGES 1\n')
        out, compact = self.run_data(raw, exe=with_pages, meter=True, quiet=True)
        ref, separate = self.run_data(raw, exe=no_pages, meter=True, quiet=True)
        self.assertEqual((out, ref), (expected, expected))
        self.assertLess(compact['calls'] * 2, separate['calls'])
        self.assertLess(compact['peak'], 1024 * 1024)

    def test_unknown_subtrees_do_not_allocate_trees_and_saved_views_survive(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        header = '#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + totals + '\n'
        exe = self.build('meter', header)
        slow = self.build('meter_tree', header + '#define SK_JSON_RECORD_NO_FAST 1\n')
        def case(n):
            row = dict(id=72, text='simple', ignore=[{'a': True, 'b': 'ignore\n', 'c': 23}] * 10)
            raw = '[' + ','.join([wire(row)] * n) + ']'
            want = [wire(dict(id=72, text='simple', label=None))] * ((n + 996) // 997) + [str(n)]
            out, counts = self.run_data(raw, exe=exe, meter=True, quiet=True)
            self.assertEqual(out, want)
            return raw, counts
        raw, small = case(1024)
        _, tree = self.run_data(raw, exe=slow, meter=True, quiet=True)
        self.assertLess(small['calls'] * 8, tree['calls'])
        _, large = case(20000)
        self.assertLess(large['peak'], 2 * 1024**2)
        self.assertLess(large['calls'], 2000)

    def test_disjoint_kinds_and_user_type_visibility_checked_at_call_site(self):
        (self.root / 'hidden.sak').write_text('struct Key {n: Int;} pub struct Info {key: Key;}', 'utf-8')
        for t, message in [('Either<Int, Float>', 'disjoint'), ('Either<Array<Int>, Array<String>>', 'disjoint'),
                           ('Either<Piece, Row>', 'disjoint'), ('Either<Option<Int>, Option<String>>', 'disjoint'),
                           ('Either<String, Either<Bool, String>>', 'disjoint'),
                           ('Option<Either<Option<String>, Bool>>', 'nested Option'),
                           ('Either<String, std.fs.Reader>', 'does not support'), ('hidden.Info', 'private')]:
            with self.subTest(t=t), self.assertRaisesRegex(CompileError, message):
                path = self.root / 'bad.sak'
                path.write_text(HEADERS + '''import hidden;
                    struct Piece { value: Int; } struct Row { value: String; }
                    func main() {
                        let rdr = std.json_stream.from_bytes(encode_utf8("{}"), 1024);
                        let item = std.json_stream.read_record<''' + t + '''>(rdr);
                    }
                ''', 'utf-8')
                compile_source_file(path)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_typed_and_general_branches_match_native(self):
        wasm = build_executable(self.unit, self.root / 'rows.wasm', target='wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]
        raw = wire([dict(text=['✍️', dict(text='результат\n')], id=-1, label='a'), None, dict(id=0, text='hi')])
        for data in [raw, raw + 'true', '[{"id":1,"text":"ok","z":{"a":1,"a":2}}]']:
            self.assertEqual(self.run_data(data), self.run_data(data, exe=cmd))
