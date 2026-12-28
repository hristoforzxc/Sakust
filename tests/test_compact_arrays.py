"""An inline array must remain one stable GC object across a backing-store change."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


SOURCE = '''
import std.fs;
struct Node { label: String; children: Array<Node>; }
func graph(n: Int) -> Array<Node> {
    let end = Node { label: copy_text("none"), children: [] };
    var branch = [end];
    branch[0] = Node { label: copy_text(f"root:{n}"), children: branch };
    return branch;
}
func main() {
    for n in [0, 1, 15, 16, 17] {
        var xs = array_filled(n, 7);
        var alias = xs;
        reserve(alias, n);
        if n > 0 { xs[n - 1] = 11; }
        push(alias, 9);
        reserve(xs, 193);
        assert(len(alias) == n + 1 && pop(xs) == 9, "shared size");
        if n > 0 { assert(alias[n - 1] == 11, "spill"); }
        clear(alias);
        push(xs, 14);
        assert(alias[0] == 14 && len(alias) == 1, "reuse");
    }
    var saved = graph(0);
    var alias = saved;
    for i in 1..512 {
        let x = graph(i);
        if i == 3 { reserve(alias, 37); }
        if i == 4 { push(saved, x[0]); }
    }
    print(alias[0].children[1].label);
    print(alias[1].children[0].label);
    var rows = [copy_text("one"), copy_text("two"), copy_text("dead")];
    let last = pop(rows);
    reserve(rows, 100);
    print(join(rows, ","));
    print(last);
    var floats = [1.25, 5.5];
    var alias2 = floats;
    clear(floats);
    reserve(alias2, 99);
    push(floats, 2.5);
    print(alias2[0]);
    var bytes: Array<U8> = [65, 66, 67];
    let original = take_bytes(bytes);
    push(bytes, 90);
    print(decode_utf8(original));
    print(len(bytes));
}
'''
EXPECTED = b'root:4\nroot:4\none,two\ndead\n2.5\nABC\n1\n'

# Probe exact byte cutoffs, including a 3-byte element and the detachable
# storage for Array<U8>. No argument allocations are made before the probe.
PROBE = '''
    const size_t sizes[] = {8, 8, 8, 3, 1, 2};
    const size_t lengths[] = {0, 1, 16, 43, 128, 65};
    const size_t calls[] = {1, 1, 1, 2, 2, 2};
    for (int i = 0; i < 6; ++i) {
        uint64_t prior = requests;
        sk_array *array = sk_array_allocate(sizes[i], NULL, lengths[i]);
        if (requests - prior != calls[i]) return 101 + i;
        if (sk_gc.live != meter_live || sk_gc.live != array->header.bytes) return 108;
        if (sk_gc.untraced != sk_gc.live - sizeof(*array)) return 113;
        memset(array->data ? array->data : (unsigned char *)array, 1, sizes[i] * lengths[i]);
        sk_array_reserve(array, 300);
        if (sk_gc.live != meter_live || sk_gc.live != array->header.bytes) return 109;
        if (sk_gc.untraced != sk_gc.live - sizeof(*array)) return 114;
        sk_array_reserve(array, 1200);
        if (sk_gc.live != meter_live || sk_gc.live != array->header.bytes) return 110;
        if (sk_gc.untraced != sk_gc.live - sizeof(*array)) return 115;
        for (size_t j = 0; j < sizes[i] * lengths[i]; ++j) if (array->data[j] != 1) return 111;
        sk_collect_heap(NULL);
        if (sk_gc.live || sk_gc.untraced || meter_live || sk_gc.objects) return 112;
    }
'''


class CompactArrayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust short arrays ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        path = self.root / 'main.sak'
        path.write_text(SOURCE, encoding='utf-8')
        self.program = compile_source_file(path)

    def test_exact_sizes_first_spill_reallocation_cycles_and_release(self):
        c = self.root / 'meter.c'
        source = self.program.emit_c()
        meter = Path(__file__).with_name('heap_meter.h').read_text('ascii')
        totals = (Path(__file__).parents[1] / 'benchmarks/buffers/totals.h').read_text('ascii')
        entry = '    sk_program_argc = argc > 0'
        self.assertEqual(source.count(entry), 1)
        source = source.replace(entry, PROBE + entry)
        c.write_text('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + meter + '\n' + totals
                     + '\n' + source, 'ascii')
        exe = c.with_suffix('.exe')
        self.program.link(c, exe, 'native', ())
        result = subprocess.run([exe], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)
        self.assertIsNotNone(re.fullmatch(rb'calls=\d+ requested=\d+ heap peak=\d+ live=0\s*', result.stderr), result.stderr)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_aliases_and_alignment(self):
        wasm = build_executable(self.program, self.root / 'arrays.wasm', 'wasm32-wasi')
        result = subprocess.run(['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm],
                                capture_output=True, timeout=25)
        self.assertEqual((result.returncode, result.stderr, result.stdout), (0, b'', EXPECTED))
