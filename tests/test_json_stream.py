"""Pull events and bounded subtrees must describe the same complete JSON document."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = '''
import std.fs;
import std.json;
import std.json_stream;
import std.result;

func parse(input: std.json_stream.Reader, mode: String) -> std.result.Result<Int, String> {
    let alias = input;
    var depth = 0;
    var count = 0;
    var first = "";
    while true {
        let whole = mode == "whole" || (mode == "rows" || mode == "count") && depth == 1;
        var result = step(input, alias, whole);
        match result {
            Err(reason) {
                match std.json_stream.next(alias) {
                    Err(again) { assert(reason == again, "unstable error"); }
                    Ok(ignored) { assert(false, "resumed after error"); }
                }
                return ::Err(reason);
            }
            Ok(item) {
                var text = "";
                match item.part {
                    StartObject {
                        if mode == "skip" && item.key == "ignore" {
                            let ok = std.json_stream.skip_rest(alias)?;
                            text = "skipped";
                        } else {
                            depth = depth + 1;
                            text = "{";
                        }
                    }
                    StartArray { depth = depth + 1; text = "["; }
                    EndObject { depth = depth - 1; text = "}"; }
                    EndArray { depth = depth - 1; text = "]"; }
                    Value(v) {
                        count = count + 1;
                        if count == 1 { first = std.json.text(v); }
                        if mode != "count" { text = std.json.stringify(v); }
                    }
                    Done {
                        assert(depth == 0, "unclosed frame");
                        let again = std.json_stream.next(alias)?;
                        assert(again.offset == item.offset, "unstable EOF");
                        if mode == "count" { print(count); print(first); }
                        return ::Ok(count);
                    }
                }
                if mode != "count" { print(f"{item.offset} {std.json.quote(item.key)} {text}"); }
            }
        }
    }
    return ::Err("unreachable");
}

func step(a: std.json_stream.Reader, b: std.json_stream.Reader, whole: Bool) -> std.result.Result<std.json_stream.Item, String> {
    if whole { return std.json_stream.read(b); }
    return std.json_stream.next(a);
}

func main() -> Int {
    let f = std.fs.open(arg_at(2));
    if !f.ok { eprint(f.error); return 1; }
    let mode = arg_at(0);
    if mode == "closed" { std.fs.close(f.value); }
    defer std.fs.close(f.value);
    let limit = parse_int(arg_at(1));
    var input = std.json_stream.from_file(f.value, limit);
    if mode == "window" {
        let opened = std.json_stream.next(input);
        let at = std.fs.tell(f.value);
        assert(at.ok, at.error);
        print(at.value);
        return 0;
    }
    if arg_count() > 3 {
        let bytes = try_read_bytes(arg_at(2));
        if !bytes.ok { eprint(bytes.error); return 1; }
        input = std.json_stream.from_bytes(bytes.value, limit);
    }
    match parse(input, mode) {
        Ok(n) { return 0; }
        Err(reason) { eprint(reason); return 1; }
    }
}
'''


class JsonStreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust json stream ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / 'pull.sak'
        cls.source.write_text(PROGRAM, 'utf-8')
        cls.app = compile_source_file(cls.source)
        cls.exe = build_executable(cls.app, cls.root / 'pull.exe')
        # Measure read-ahead so split cases follow the actual file reader.
        probe = cls.root / 'window.json'
        probe.write_bytes(b'[' + b' ' * (1 << 20))
        cls.window = int(subprocess.check_output([cls.exe, 'window', '1024', probe], cwd=cls.root, timeout=30))
        if not 1025 < cls.window < probe.stat().st_size:
            raise AssertionError(cls.window)

    def run_data(self, data, mode='events', limit=1048576, *, bad=False, cmd=None, meter=False, memory=False):
        if isinstance(data, str):
            data = data.encode()
        (self.root / 'in.json').write_bytes(data)
        path = '/data/in.json' if cmd and cmd[0] == 'node' else 'in.json'
        r = subprocess.run([*(cmd or [self.exe]), mode, str(limit), path, *(['memory'] if memory else [])], cwd=self.root,
                           capture_output=True, timeout=45)
        self.assertEqual(r.returncode, int(bad), (mode, data[:100], r.stdout[:160], r.stderr[:180]))
        if meter:
            self.assertRegex(r.stderr, rb'^heap peak=\d+ live=0\s*$')
            return r.stdout, int(re.search(rb'peak=(\d+)', r.stderr)[1])
        self.assertEqual(bool(r.stderr), bad, r.stderr)
        return (r.stderr if bad else r.stdout).decode('utf-8')

    def test_event_order_offsets_escapes_and_empty_keys(self):
        raw = b'\xef\xbb\xbf { "a": [1,"x\\ny",{}], "":null, "\\u0062":true } \r\n'
        self.assertEqual(self.run_data(raw), ''.join(f'{i} {json.dumps(k)} {v}\n' for i, k, v in [
            (4, '', '{'), (11, 'a', '['), (12, '', '1'), (14, '', '"x\\ny"'), (21, '', '{'), (22, '', '}'),
            (23, '', ']'), (29, '', 'null'), (44, 'b', 'true'), (49, '', '}')]))
        self.assertEqual(self.run_data(' -0.4e+3', 'whole'), '1 "" -0.4e+3\n')
        self.assertEqual(self.run_data(' {"ignore":{"a":[1,{"b":2}]}, "c":4}', 'skip'),
                         '1 "" {\n11 "ignore" skipped\n34 "c" 4\n35 "" }\n')

    def test_buffered_skip_checks_the_same_tokens_and_preserves_nested_budgets(self):
        normal = self.root / 'skip.c'
        normal.write_text('#define SK_JSON_STREAM_NO_SKIP 1\n' + self.app.emit_c(), 'ascii')
        control = normal.with_suffix('.exe')
        self.app.link(normal, control, 'native', ())
        def check(middle, bad=False, limit=1048576, padding=0):
            raw = b'{"ignore":{"rows":[' + b' ' * padding + middle + b']},"after":7}'
            wanted = self.run_data(raw, 'skip', limit, bad=bad, cmd=[control])
            for memory in (True, False):
                self.assertEqual(self.run_data(raw, 'skip', limit, bad=bad, memory=memory), wanted)
        row = br'{"key":"a\n","runs":[{},null,true,"\ud83d\ude80"]}'
        for n in (0, 1, 2, 17, len(row) - 1, len(row)):
            check(row + b',' + row + b',-6.2e+1,"done"', padding=self.window - len(b'{"ignore":{"rows":[') - n)
        check(b','.join([row] * 1700), limit=32)
        check(b'{"aaaa":1,"bbbb":0,"cccc":2}', limit=17, bad=True)
        check(b'{"aaaa":1,"bbbb":0,"cccc":2}', limit=18)
        check(b'[' * 61 + b'1' + b']' * 61)
        check(b'[' * 62 + b'1' + b']' * 62, bad=True)
        for bad in (br'{"x":{"a":1,"\u0061":2}}', br'"\ud800"', br'"\u0000"', b'"\xff"', b'"\x00"',
                    b'"\xed\xa0\x80"', b'[1,]', b'{} {}', b'"x",', b'{"z":1e-}', b'"too short'):
            check(row + b',' + bad, bad=True)

    def test_skip_spanning_elements_matches_events_and_carries_the_delimiter(self):
        # Exercise splits in a multibyte character, escape and number.
        # Compare the precise first diagnostic and the following key offset.
        head = b'{"ignore":{"rows":[{},\n'
        tail = b']},"after":7}'
        def compare(data, split, *, bad=False, limit=1048576, ending=tail):
            raw = head + b' ' * (self.window - len(head) - split) + data + ending
            expected = self.run_data(raw, 'skip', limit, cmd=[control], bad=bad)
            self.assertEqual(self.run_data(raw, 'skip', limit, bad=bad), expected)
        c = self.root / 'events.c'
        c.write_text('#define SK_JSON_STREAM_NO_SKIP 1\n' + self.app.emit_c(), 'ascii')
        control = c.with_suffix('.exe')
        self.app.link(c, control, 'native', ())
        row = '{"a":"📦\\n\\u0041","bytes":[true,4.03e-2,false,null]}'.encode()
        for prefix in (b'', b'null,', b'1.0e+2,', b'true,false,'):
            for split in (1, 5, 8, 10, 14, len(row) - 2):
                compare(prefix + row + b',"valid",-12', split)
        for token in (b'-0.12003e+21', b'true', b'false', b'null'):
            for i in range(1, len(token) + 1):
                compare(token + b',0', i)
        for token in (b'truefalse', b'nullx', b'-1.4e+', b'[0,]', b'"\\u0000"',
                      b'{"aa":1,"\\u0061a":2}', b'{"x":"\xc2"}', b'00', b'.0', b'1/2'):
            compare(token, 1, bad=True)
        for split in (1, 5, 18):
            compare(row[:split], split, bad=True, ending=b'')
        compare(row, 9, limit=12, bad=True)
        compare(b'[' + b','.join([b'9999999'] * 10000) + b']', 9, limit=16)
        compare(b'{"s":"' + b'x' * (3 * self.window) + b'"}', 40)
        compare(b'{"s":"' + b'x' * self.window + b'"}', 40, bad=True, limit=90)

    def test_skipping_scalar_arrays_and_crossing_records_avoids_building_trees(self):
        # The successful path should allocate in proportion to windows,
        # independently of the number of individual keys or numeric values.
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        totals = (ROOT / 'benchmarks/buffers/totals.h').read_text('ascii')
        c = self.root / 'meter-skip.c'
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + meter + '\n' +
                     totals + '\n' + self.app.emit_c(), 'ascii')
        exe = c.with_suffix('.exe')
        self.app.link(c, exe, 'native', ())
        item = br'{"name":"a\"\u0041","rows":["value",{},null],"n":11}'
        raw = b'{"ignore":{"a":[' + b','.join([item] * 24000) + b'],"b":[' + b'4,true,false,null,' * 8000 + b'2]},"last":8}'
        file = self.root / 'many.json'
        file.write_bytes(raw)
        control = self.run_data(raw, 'skip', memory=True).encode()
        p = subprocess.run([exe, 'skip', '1048576', file], cwd=self.root, capture_output=True, timeout=45)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, control)
        stats = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', p.stderr)
        self.assertIsNotNone(stats, p.stderr)
        self.assertLess(int(stats[1]), 1800)
        self.assertLess(int(stats[3]), 320 * 1024)

    def test_memory_cursor_matches_files_including_bom_errors_and_limits(self):
        for raw, bad in [(b'', True), (b'\xef\xbb\xbf', True), (b'\xef\xbb\xbf["abc", 3]', False),
                         ('1', False), ('{"ignore":[1,2],"text":"📦"}', False), ('{"x":2,"x":0}', True),
                         ('[{"a":false}]' + ' ' * self.window, False), ('[0,2]0', True), (b'["\xff"]', True),
                         ('"' + 'x' * 64 + '"', True), ('[0,2', True)]:
            for mode in ('events', 'rows', 'whole', 'skip'):
                with self.subTest(data=raw[:20], mode=mode):
                    self.assertEqual(self.run_data(raw, mode, 64, bad=bad, memory=True),
                                     self.run_data(raw, mode, 64, bad=bad))

    def test_each_row_is_a_checked_subtree_crossing_arbitrary_block_boundaries(self):
        row = {'a': ['🍵', '\\', '\n', 5, False, {}, None], 'k': 'a"],{'}
        for ascii_only in (False, True):
            wire = json.dumps(row, ensure_ascii=ascii_only, separators=(',', ':')).encode()
            for i in [1, 3, 7, 8, 9, 10, 11, 12, 13, 14, 15, len(wire) - 1, len(wire)]:
                padding = b' ' * (self.window - i - 1)
                raw = b'[' + padding + wire + b', true, ["str"], 7 ]'
                out = self.run_data(raw, 'rows').splitlines()
                self.assertEqual([json.loads(x.split(' ', 2)[2]) for x in out[1:-1]], [row, True, ['str'], 7])
                self.assertEqual(int(out[1].split()[0]), self.window - i)
        value = 'Ю📚' * 40000
        raw = json.dumps([value], ensure_ascii=False)
        self.assertEqual(json.loads(self.run_data(raw, 'rows').splitlines()[1].split(' ', 2)[2]), value)

    def test_refill_preserves_slash_parity_unicode_and_exact_byte_limits(self):
        cases = [(b'123e+9', False), (b'true', False), (b'false', False), (b'null', False),
                 (b'"' + b'\\' * 5 + b'"x"', False), (b'"' + b'\\' * 6 + b'"', False),
                 (br'"\uD83D\uDE00"', False), (br'"\uD800\u0021"', True),
                 (b'{"a":["\xf0\x9f\x94\x86",[]]}', False), (b'{"a":"\xf0\x9f"}', True),
                 (b'"\\q"', True), (br'"a\"b\\"', False), (b'"\\', True)]
        # The file reader will refill in the middle of the token. In-memory
        # parsing sees the same byte offset in one contiguous window.
        for token, bad in cases:
            for i in sorted({1, len(token) // 2, len(token) - 1, len(token)}):
                prefix = b'[' + b' ' * (self.window - 1 - i)
                wire = prefix + token + b',0]'
                with self.subTest(token=token, first_bytes=i):
                    want = self.run_data(wire, 'rows', len(token), bad=bad, memory=True)
                    self.assertEqual(self.run_data(wire, 'rows', len(token), bad=bad), want)
                    if not bad:
                        row = want.splitlines()[1]
                        self.assertEqual(int(row.split(' ', 1)[0]), len(prefix))
                        self.assertEqual(json.loads(row.split(' ', 2)[2]), json.loads(token))
            if not bad:
                wire = b'[' + b' ' * (self.window - len(token)) + token + b']'
                self.assertIn('value exceeds byte limit', self.run_data(wire, 'rows', len(token) - 1, bad=True))

    def test_deep_cross_block_values_and_eof_at_the_boundary(self):
        for count in (63, 64):
            token = b'[' * count + b'"{}[]"' + b']' * count
            prefix = b'[' + b' ' * (self.window - 1 - 62)
            data = prefix + token + b']'
            for memory in (False, True):
                result = self.run_data(data, 'rows', len(token), bad=count > 63, memory=memory)
                if count > 63:
                    self.assertIn(f'JSON byte {len(prefix)+63}: maximum nesting depth is 64', result)
                else:
                    self.assertIn(token.decode(), result)
        for value in (b'false', b'"x"', b'1.2E3', b'{}'):
            wire = b' ' * (self.window - len(value)) + value
            self.assertEqual(self.run_data(wire, 'whole', len(value)),
                             f'{self.window - len(value)} "" {value.decode()}\n')

    def test_short_prefix_cutoff_exact_eof_and_multiple_refills(self):
        c = self.root / 'fragments.c'
        c.write_text('#define SK_JSON_STREAM_NO_PREFIX 1\n#define SK_GC_STRESS 1\n' + self.app.emit_c(), 'ascii')
        control = c.with_suffix('.exe')
        self.app.link(c, control, 'native', ())

        def check(raw, limit, bad=False):
            reference = self.run_data(raw, 'whole', limit, bad=bad, memory=True)
            with self.subTest(tail=raw[-32:], limit=limit, bad=bad):
                for exe in (self.exe, control):
                    self.assertEqual(self.run_data(raw, 'whole', limit, bad=bad, cmd=[exe]), reference)
            return reference

        for tail in (b'"unfinished', b'"x\\', b'42e-', b'tru', b'nu', b'[{"a":', b'{"x":1', b'[42,'):
            raw = b' ' * (self.window - len(tail)) + tail
            self.assertIn('JSON byte', check(raw, len(tail), bad=True))
        for split in (1023, 1024, 1025, 16383, 16384, 16385):
            padding = b' ' * (self.window - split)
            start = b'{"k":"' + b'a' * (split - 7)
            for suffix in [br'\uD83D\uDCE6"}', b'\xf0\x9f\x93\xa6"}', br'\"\\tail"}',
                           b'\\n' + b'x' * (2 * self.window) + b'"}']:
                token = start + suffix
                raw = padding + token
                result = check(raw, len(token))
                self.assertEqual(int(result.split(' ', 1)[0]), len(padding))
                self.assertEqual(json.loads(result.split(' ', 2)[2]), json.loads(token))
                self.assertIn(f'JSON byte {len(padding)}: value exceeds byte limit',
                              check(raw, len(token) - 1, bad=True))
            for suffix in (br'\uD83D\u0042"}', b'\xf0\x9f\x80"}', b'\\' + b'x' * self.window + b'"}'):
                token = start + suffix
                check(padding + token, len(token), bad=True)

    def test_malformed_documents_never_reach_done_even_in_ignored_values(self):
        for raw in ['', ' ', '[', '{', ']', 'x', '[1,]', '{"x":0,}', 'truefalse', 'true false',
                    '1 2', '[1 2]', '01', '[,]', '"a" "b"', '{"a":1,"\\u0061":2}', '[}', '{"a" 1}',
                    '[null', '{"ignore":{"x":1,"x":0}}', '{"ignore":{"x":[2,]}}', '{"x":true] ',
                    '[[[[[[]]]]]', '{"a":"\\ud800"}', b'["\xf0\x90"]', b'"\0"', b'"\xff"',
                    b'[1]\xef\xbb\xbf', b'"abc\\', b'["a\nb"]', b'\xef\xbb\xbf', '[[1,2}]]']:
            for mode in ('events', 'whole', 'rows', 'skip'):
                with self.subTest(raw=raw, mode=mode):
                    self.assertIn('JSON byte', self.run_data(raw, mode, bad=True))

    def test_depth_limit_has_one_budget_for_open_and_materialized_values(self):
        for mode in ('events', 'whole', 'rows'):
            self.run_data('[' * 64 + 'false' + ']' * 64, mode)
            self.assertIn('depth', self.run_data('[' * 65 + '0' + ']' * 65, mode, bad=True))
        self.run_data('["a", 123, [0]]', 'rows', 3)
        self.assertIn('byte limit', self.run_data('["ab"]', 'rows', 3, bad=True))
        self.assertIn('member names', self.run_data('{"a":0,"b":1}', 'events', 5, bad=True))
        self.assertIn('closed', self.run_data('{}', 'closed', bad=True))
        for limit in [0, -1, 16777217]:
            self.assertIn('limit', self.run_data('1', 'events', limit, bad=True))

    def test_heap_is_bounded_even_while_a_value_survives_refills(self):
        unit, exe = self.root / 'test.c', self.root / 'test.exe'
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        unit.write_text('#define _POSIX_C_SOURCE 200809L\n' + meter + '\n' + self.app.emit_c(), 'ascii')
        self.app.link(unit, exe, 'native', ())
        for n in [1024, 65536]:
            raw = b'["first"' + (b',{"id":5,"a":"' + b'a' * 240 + b'"}') * n + b']'
            output, peak = self.run_data(raw, 'count', 512, cmd=[exe], meter=True)
            self.assertEqual(output, f'{n+1}\nfirst\n'.encode())
            self.assertLess(peak, 2 * 1024**2)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_file_cursor_and_borrowed_values_work_on_wasi(self):
        wasm = build_executable(self.app, self.root / 'pull.wasm', target='wasm32-wasi')
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]
        raw = '["Ёж 🍂", {"x":0}, 2]'
        self.assertEqual(self.run_data(raw, 'rows', cmd=cmd), self.run_data(raw, 'rows'))
