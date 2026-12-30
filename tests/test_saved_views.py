"""Retained array and map views must survive collection, reuse and aliasing."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
METER = (ROOT / 'tests/heap_meter.h').read_text('ascii')
SAMPLE = '''
import std.fs;
enum Snapshot { Empty; Value(Bytes); }
struct Row { tag: String; tail: Snapshot; }
func main() {
    let f = std.fs.open(arg_at(0));
    assert(f.ok, f.error);
    var labels: Map<String, Int> = {};
    var selected: Array<Row> = [];
    let alias = selected;
    while true {
        let block = std.fs.read(f.value, 65536);
        assert(block.ok, block.error);
        if block.done { break; }
        let tag = decode_utf8(slice(block.value, 0, 6));
        labels[tag] = len(selected);
        push(selected, Row {tag: tag, tail: ::Value(slice(block.value, 4, 10))});
    }
    assert(std.fs.close(f.value).ok, "close");
    for i, row in alias {
        let key = copy_text(row.tag);
        assert(labels[key] == i, "key changed");
        print(key);
        match row.tail {
            Empty { assert(false, "empty tail"); }
            Value(v) { write_stdout_bytes(v); }
        }
    }
}
'''


class SavedViewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust snapshots ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'sample.sak'
        self.path = self.root / 'in.bin'

    def program(self, code):
        self.source.write_text(code, 'utf-8')
        return compile_source_file(self.source)

    def build(self, code, flags='', *, no_memory=False, count=True):
        unit = self.program(code)
        c, exe = self.root / 'read.c', self.root / 'read.exe'
        source = unit.emit_c()
        if no_memory:
            call = 'page = (sk_view_page *)malloc(sizeof(*page) + capacity);'
            self.assertEqual(source.count(call), 1)
            source = source.replace(call, 'page = NULL;')
        c.write_text('#define _POSIX_C_SOURCE 200809L\n' + flags + (METER if count else '') + '\n' + source, 'ascii')
        unit.link(c, exe, 'native', ())
        return [exe, self.path]

    def check_output(self, command, expected, *, count=True):
        p = subprocess.run(command, timeout=45, capture_output=True, cwd=self.root)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, expected)
        if count:
            match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', p.stderr)
            self.assertIsNotNone(match, p.stderr)
            return int(match[1])
        self.assertEqual(p.stderr, b'')

    def data(self, n):
        expected = bytearray()
        with self.path.open('wb') as f:
            for i in range(n):
                tag = ('%06d' % i).encode()
                payload = bytes([i % 256, 0, 254, 255])
                f.write(tag + payload + b'_' * 65526)
                expected.extend(tag + b'\n' + tag[4:] + payload)
        return expected

    def test_first_read_recycles_windows_alongside_a_large_plain_table(self):
        self.data(48)
        code = '''
            import std.fs;
            struct State { seen: U32; unread: U32; }
            func main() {
                let f = std.fs.open(arg_at(0)).value;
                var table = array_filled(32768, State {seen: 9, unread: 4});
                let alias = table;
                var saved: Array<Bytes> = [];
                var count = 0;
                while true {
                    let block = std.fs.read(f, 65536);
                    assert(block.ok, block.error);
                    if block.done { break; }
                    if count == 0 || count == 31 { push(saved, slice(block.value, 2, 6)); }
                    count = count + 1;
                }
                assert(std.fs.close(f).ok, "close");
                assert(count == 48 && to_int(alias[len(alias) - 1].seen) == 9, "table");
                for value in saved { write_stdout_bytes(value); }
            }
        '''
        # One 256 KiB table, one 64 KiB window and room for headers and
        # packed slices. The first block must be reclaimed before the second.
        for program in (code, code.replace('32768,', '1,').replace('let alias', 'reserve(table, 32768); let alias')):
            peak = self.check_output(self.build(program), b'00000031')
            self.assertLess(peak, 352 * 1024)

    def test_transient_burst_does_not_disable_window_reuse(self):
        self.path.write_bytes(b'x' * (16384 * 48))
        program = '''
            import std.fs;
            func transient(data: Bytes) -> Int {
                let text = decode_utf8(data);
                let expanded = text + text + text + text + text + text;
                return len(expanded);
            }
            func main() {
                let file = std.fs.open(arg_at(0)).value;
                var total = 0;
                while true {
                    let chunk = std.fs.read(file, 16384);
                    assert(chunk.ok, chunk.error);
                    if chunk.done { break; }
                    total = total + transient(chunk.value);
                }
                assert(std.fs.close(file).ok, "close");
                print(total);
            }
        '''
        # The sixfold expansion outlives no iteration. A full-size block
        # plus temporary text fits well below the default 512 KiB threshold.
        peak = self.check_output(self.build(program), b'4718592\n')
        self.assertLess(peak, 256 * 1024)

    def test_worker_payloads_and_json_rollback_balance_at_every_safe_point(self):
        unit = self.program('''
            import std.fs;
            import std.json_record;
            import std.task;
            import std.result;
            struct Data { nums: Array<Int>; good: Bool; }
            func bytes(n: Int) -> Bytes {
                var buf: Array<U8> = array_filled(n, 65);
                return take_bytes(buf);
            }
            func test() -> Result<Int, String> {
                let task = task_start(32768, bytes)?;
                let values = parallel_map([4096, 16384, 65536], 2, bytes);
                let from_task = std.task.join(task)?;
                var scratch: Array<U8> = [];
                for i in 0..8 {
                    reserve(scratch, 100000);
                    push(scratch, 100);
                    let short = take_bytes(scratch);
                    assert(byte_at(short, 0) == 100, "small result");
                    match std.json_record.decode<Data>("{\\"nums\\":[1,2,3,4,5],\\"good\\":3}") {
                        Err(reason) { assert(len(reason) > 0, "missing error"); }
                        Ok(data) { assert(false, "bad input accepted"); }
                    }
                }
                return ::Ok(len(from_task) + len(values[0]) + len(values[1]) + len(values[2]));
            }
            func main() {
                match test() {
                    Err(reason) { assert(false, reason); }
                    Ok(n) { print(n); }
                }
            }
        ''')
        # Recompute independently, including ephemeral arrays allocated since
        # the last mark, as well as heaps handed to the main thread on join.
        verify = '''
            size_t all = 0, plain = 0;
            for (sk_header *h = sk_gc.objects; h; h = h->next) {
                all += h->bytes;
                if ((h->kind == SK_ARRAY || h->kind == SK_SHORT_ARRAY || h->kind == SK_BYTE_STORE) &&
                        !((sk_array *)h)->trace)
                    plain += h->bytes - sizeof(sk_array);
                if (h->kind == SK_VIEW_PAGE) plain += h->bytes - sizeof(sk_view_page);
                if (h->kind == SK_TEXT_RUN) plain += h->bytes - sizeof(sk_text_run);
            }
            if (all != sk_gc.live || plain != sk_gc.untraced) abort();
        '''
        code = unit.emit_c()
        for marker in ('static void sk_collect_heap(const sk_root *roots) {',
                       'SK_INLINE void sk_gc_poll(const sk_root *roots) {',
                       '    sk_free_program_arguments();'):
            self.assertEqual(code.count(marker), 1)
            code = code.replace(marker, marker + '\n    {\n' + verify + '\n    }')
        c = self.root / 'checked.c'
        exe = self.root / 'checked.exe'
        for flag in ('', '#define SK_GC_STRESS 1\n'):
            c.write_text(flag + code, 'ascii')
            unit.link(c, exe, 'native', ())
            self.check_output([exe], b'118784\n', count=False)

    def test_several_short_references_per_window_keep_only_their_bytes(self):
        expected = self.data(256)
        keep = self.build(SAMPLE, '#define SK_KEEP_WINDOWS 1\n#define HEAP_LIMIT (32 * 1024 * 1024)\n')
        full = self.check_output(keep, expected)
        for flags in ('', '#define SK_GC_STRESS 1\n'):
            small = self.check_output(self.build(SAMPLE, flags), expected)
            self.assertLess(small, 512 * 1024)
            self.assertLess(small * 30, full)

    def test_allocation_failure_preserves_all_slots_and_original_owner(self):
        expected = self.data(12)
        self.check_output(self.build(SAMPLE, '#define SK_GC_STRESS 1\n', no_memory=True), expected)

    def test_pinned_input_dense_references_and_duplicate_slices(self):
        self.data(6)
        program = '''
            import std.fs;
            func inspect(items: Array<Bytes>, raw: Bytes) {
                for i in 0..8 {
                    let trigger = str(i);
                    assert(items[i] == slice(raw, 0, 6), "mutated argument");
                }
            }
            func saved(data: Bytes, n: Int, size: Int) -> Array<Bytes> {
                var out: Array<Bytes> = [];
                for i in 0..n { push(out, slice(data, 0, size)); }
                return out;
            }
            func main() {
                let file = std.fs.open(arg_at(0)).value;
                let many = saved(std.fs.read(file, 65536).value, 257, 6);
                let dense = saved(std.fs.read(file, 65536).value, 12, 1024);
                let large = saved(std.fs.read(file, 65536).value, 1, 32768);
                let local = std.fs.read(file, 65536).value;
                let few = saved(local, 8, 6);
                inspect(few, local);
                for i in 0..2 { let refill = std.fs.read(file, 65536); }
                assert(std.fs.close(file).ok, "close");
                for row in many { assert(decode_utf8(row) == "000000", "lost alias"); }
                for row in dense { assert(decode_utf8(slice(row, 0, 6)) == "000001", "dense block"); }
                print(decode_utf8(slice(large[0], 0, 6)));
                print(decode_utf8(slice(local, 0, 6)));
                print(decode_utf8(few[5]));
            }
        '''
        self.check_output(self.build(program, '#define SK_GC_STRESS 1\n'), b'000002\n000003\n000003\n')

    def test_thousands_of_saved_views_do_not_pin_source_blocks(self):
        # Every block contributes more than 128 independent references.
        # Retain enough blocks to force both page sharing and GC threshold growth.
        expected = bytearray()
        with self.path.open('wb') as f:
            for block in range(256):
                data = bytes((i * 19 + block) % 251 for i in range(256)) * 256
                f.write(data)
                for j in range(192):
                    start = (j * 349) % 65531
                    expected.extend(data[start:start + 5])
        program = '''
            import std.fs;
            func retain(block: Bytes, saved: Array<Bytes>) {
                var alias = saved;
                for j in 0..192 {
                    let start = j * 349 % 65531;
                    push(alias, slice(block, start, start + 5));
                }
            }
            func main() {
                let file = std.fs.open(arg_at(0)).value;
                var saved: Array<Bytes> = [];
                reserve(saved, 256 * 192);
                while true {
                    let chunk = std.fs.read(file, 65536);
                    assert(chunk.ok, chunk.error);
                    if chunk.done { break; }
                    retain(chunk.value, saved);
                }
                assert(std.fs.close(file).ok, "close");
                for v in saved { write_stdout_bytes(v); }
            }
        '''
        limit = '#define HEAP_LIMIT (32 * 1024 * 1024)\n'
        normal = self.check_output(self.build(program, limit), expected)
        pinned = self.check_output(self.build(program, limit + '#define SK_KEEP_WINDOWS 1\n'), expected)
        self.assertLess(normal * 3, pinned)
        self.assertLess(normal, 5 * 1024 * 1024)
        self.check_output(self.build(program, limit, no_memory=True), expected)

    def test_overlapping_views_share_a_span_and_distant_ranges_stay_separate(self):
        # The overlapping references add up to more than a whole block.
        # The two distant references in the next block omit its middle.
        expected = bytearray()
        with self.path.open('wb') as f:
            for i in range(160):
                block = bytes((j + i * 7) % 256 for j in range(256)) * 256
                f.write(block)
                starts = [k * 173 for k in range(16)] if i % 2 == 0 else [0, 60416]
                for start in starts:
                    expected.extend(block[start:start + 7] + block[start + 5115:start + 5120])
        program = '''
            import std.fs;
            func keep(bytes: Bytes, index: Int, items: Array<Bytes>) {
                var dest = items;
                if index % 2 == 0 {
                    for i in 0..16 { push(dest, slice(bytes, i * 173, i * 173 + 5120)); }
                } else {
                    push(dest, slice(bytes, 0, 5120));
                    push(dest, slice(bytes, 60416, 65536));
                }
            }
            func main() {
                let f = std.fs.open(arg_at(0)).value;
                var views: Array<Bytes> = [];
                for i in 0..160 {
                    let b = std.fs.read(f, 65536);
                    assert(b.ok && len(b.value) == 65536, "read");
                    keep(b.value, i, views);
                }
                assert(std.fs.close(f).ok, "close");
                for view in views {
                    write_stdout_bytes(slice(view, 0, 7));
                    write_stdout_bytes(slice(view, 5115, 5120));
                }
            }
        '''
        limit = '#define HEAP_LIMIT (16 * 1024 * 1024)\n'
        pinned = self.check_output(self.build(program, limit, no_memory=True), expected)
        for flag in ('', '#define SK_GC_STRESS 1\n'):
            peak = self.check_output(self.build(program, limit + flag), expected)
            self.assertLess(peak, 2400 * 1024)
            self.assertLess(peak * 4, pinned)

    def test_dense_views_return_unused_prefix_and_suffix_after_close(self):
        size = 65536
        rows = 192
        expected = []
        with self.path.open('wb') as f:
            for i in range(rows):
                block = bytes((i + 17 * j) % 251 for j in range(256)) * 256
                f.write(block)
                expected.append(block[13 * i:13 * i + 49152])
        program = '''
            import std.fs;
            func main() {
                let f = std.fs.open(arg_at(0)).value;
                var views: Array<Bytes> = [];
                for i in 0..192 {
                    let b = std.fs.read(f, 65536);
                    assert(b.ok && len(b.value) == 65536, "read");
                    push(views, slice(b.value, 13 * i, 13 * i + 49152));
                }
                assert(std.fs.close(f).ok, "close");
                while len(views) > 0 { write_stdout_bytes(pop(views)); }
            }
        '''
        flags = '#define HEAP_LIMIT (16 * 1024 * 1024)\n'
        output = b''.join(reversed(expected))
        before = self.check_output(self.build(program, flags + '#define SK_KEEP_WINDOWS 1\n'), output)
        self.assertGreaterEqual(before, rows * size)
        after = self.check_output(self.build(program, flags), output)
        self.assertLess(after, len(output) + 640 * 1024)

    def test_pinning_after_short_views_restores_aliases_on_every_collection(self):
        self.data(4)
        program = '''
            import std.fs;
            func keep(data: Bytes, count: Int, last: Int) -> Array<Bytes> {
                var result: Array<Bytes> = [];
                for i in 0..count { push(result, slice(data, 0, 6)); }
                push(result, slice(data, 0, last));
                return result;
            }
            func inspect(all: Array<Bytes>, tag: String) {
                for value in all { assert(decode_utf8(slice(value, 0, 6)) == tag, "lost view"); }
            }
            func main() {
                let file = std.fs.open(arg_at(0)).value;
                let sparse = keep(std.fs.read(file, 65536).value, 140, 16);
                let pinned = keep(std.fs.read(file, 65536).value, 140, 63488);
                let dense = keep(std.fs.read(file, 65536).value, 140, 8000);
                let tail = std.fs.read(file, 65536).value;
                assert(std.fs.close(file).ok, "close");
                for i in 0..5 {
                    let copy = copy_bytes(tail);
                    inspect(sparse, "000000");
                    inspect(pinned, "000001");
                    inspect(dense, "000002");
                }
                print(decode_utf8(slice(tail, 0, 6)));
            }
        '''
        self.check_output(self.build(program, '#define SK_GC_STRESS 1\n'), b'000003\n')

    def test_worker_cannot_repoint_caller_views_and_task_input_pins_owner(self):
        self.data(5)
        program = '''
            import std.fs; import std.task; import std.result;
            func hold(value: Bytes) -> Array<Bytes> {
                let keep = [slice(value, 0, 6)];
                for i in 0..40 { let t = copy_bytes(value); }
                return keep;
            }
            func start(file: std.fs.Reader, saved: Array<Bytes>) -> Result<Task<Array<Bytes>>, String> {
                let block = std.fs.read(file, 65536).value;
                var alias = saved;
                push(alias, slice(block, 0, 6));
                return task_start(block, hold);
            }
            func work() -> Result<Bool, String> {
                let file = std.fs.open(arg_at(0)).value;
                defer std.fs.close(file);
                var saved: Array<Bytes> = [];
                let job = start(file, saved)?;
                for i in 0..4 { let next = std.fs.read(file, 65536); }
                let result = std.task.join(job)?;
                let parallel = parallel_map([saved[0], result[0]], 2, hold);
                for row in parallel { print(decode_utf8(row[0])); }
                return ::Ok(true);
            }
            func main() {
                match work() { Ok(done) {} Err(reason) { assert(false, reason); } }
            }
        '''
        self.check_output(self.build(program, '#define SK_GC_STRESS 1\n', count=False),
                          b'000000\n000000\n', count=False)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_byte_and_text_views(self):
        expected = self.data(64)
        wasm = build_executable(self.program(SAMPLE), self.root / 'sample.wasm', 'wasm32-wasi')
        self.check_output(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '/data/in.bin'],
                          expected, count=False)
