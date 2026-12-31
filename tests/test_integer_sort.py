"""Stable integer ordering, including aliases, duplicate keys and uncommon widths."""

import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.integers import NARROW
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
LIMITS = {'Int': (-(1 << 63), (1 << 63) - 1), **NARROW}


def operations(kind):
    read = 'std.binary.i64le(data, start + 8 * i)'
    if kind != 'Int':
        read = f'to_{kind.lower()}({read})'

    def value(name):
        return name if kind == 'Int' else f'to_int({name})'

    return f'''
        func check_{kind}(data: Bytes, start: Int, n: Int) {{
            var keys: Array<{kind}> = [];
            reserve(keys, n);
            for i in 0..n {{ push(keys, {read}); }}
            let alias = keys;
            let index = std.sort.indices(keys);
            var copy = std.sort.sorted(keys);
            assert(len(copy) == n && len(index) == n, "length");
            var output: Array<U8> = array_filled(32 * n, 0);
            for i in 0..n {{
                std.binary.put_i64le(output, 32 * i, {value('keys[i]')});
                std.binary.put_i64le(output, 32 * i + 8, index[i]);
                std.binary.put_i64le(output, 32 * i + 16, {value('copy[i]')});
            }}
            clear(copy);
            assert(len(alias) == n, "sorted must allocate independently");
            std.sort.sort(keys);
            for i in 0..n {{
                std.binary.put_i64le(output, 32 * i + 24, {value('alias[i]')});
            }}
            write_stdout_bytes(take_bytes(output));
        }}
    '''


def source():
    text = 'import std.binary; import std.sort;'
    for kind in LIMITS:
        text += operations(kind)
    text += '''
        func main() {
            let data = read_stdin_bytes();
            var at = 0;
            while at < len(data) {
                let tag = byte_at(data, at);
                let n = std.binary.u32le(data, at + 1);
                at += 5;
    '''
    for i, kind in enumerate(LIMITS):
        text += f'if tag == {i} {{ check_{kind}(data, at, n); }}'
    return text + 'at += 8 * n; } }'


def stress_inputs(rng, lo, hi):
    # Crossing each dispatch threshold also exercises odd array lengths.
    for n in (4095, 4096, 8191, 8192, 8193):
        yield [rng.randint(lo, hi) for _ in range(n)]
    if hi - lo < 65535:
        return
    # Three displacements share a tail. Ties on either side retain the
    # source order. The next two streams exceed the sparse-path allowance.
    n = 4099
    ordered = [lo + (i // 3) * 13 for i in range(n)]
    for edits in (((0, hi), (1, lo), (2048, hi), (2049, lo), (2050, lo + 1),
                   (2051, lo + 8880), (4098, lo)), ((n // 2, lo),), ((100, hi), (300, hi))):
        seq = ordered.copy()
        for at, v in edits:
            seq[at] = v
        yield seq
    yield ordered[:n // 2] + ordered[:n - n // 2]
    yield [lo + (i % 129) * 257 for i in range(n)]
    for offset in (1, 2, 777, 4096, 4097):
        # Rotate a strict list and a list of duplicate groups.
        seq = [lo + i * 7 for i in range(n)]
        yield seq[offset:] + seq[:offset]
        yield ordered[offset:] + ordered[:offset]
    yield [lo, hi] + [rng.choice([lo + 1, hi - 1, 0, 1, 2, 3]) for _ in range(9997)]
    if hi - lo < 1 << 30:
        return
    # The high prefix leaves more inversions than the linear repair budget.
    # Skipping unused middle bits must still preserve low-bit tie breakers.
    for scale in (1 << 22, 1 << 29):
        yield [lo + rng.randrange(2) * scale + rng.randrange(1 << 20) for _ in range(2761)]
        yield [lo + rng.randrange(3) * scale + rng.randrange(1 << 16) for _ in range(19661)]
    yield [lo, hi] + [lo + rng.randrange(1500) for _ in range(12331)]
    if hi > (1 << 32):
        # Force recursion through long constant prefixes, including a
        # one-element bucket, at the boundary between four and six bits.
        yield [lo, hi] + [lo + rng.randrange(1 << 24) for _ in range(65537)]
        yield [rng.randrange(-200, 200) * (1 << 50) + rng.randrange(1 << 18) for _ in range(16387)]
        yield [hi, 0, 1] + [lo + rng.randrange(1 << 11) for _ in range(9017)]
        yield [rng.randrange(1 << 18) << 36 for _ in range(10087)]
        # A packed first pass carries the second digit in the high bits of
        # the original index. Exercise both exact and provisional prefixes.
        for size in (16383, 16384, 16385):
            yield [rng.randrange(1 << 22) - (1 << 21) for _ in range(size)]
            yield [rng.randint(lo, hi) for _ in range(size)]
        # Both digits look uniformly distributed in isolation. They are
        # identical, so repair must give up and rebuild from the original.
        yield [lo + (i % 2048) * ((1 << 53) + (1 << 42)) + (65549 - i) for i in range(65549)]
        yield [rng.randrange(2048) * (1 << 48) + rng.randrange(2048) for _ in range(17123)]
        # 64-bit values can become 32-bit differences, or share a nonzero
        # internal gap. Test both signs and every boundary of the packed form.
        for size in (8191, 8192, 8193):
            for start in (lo, -(1 << 31), hi - (1 << 32) + 1):
                yield [start, start + (1 << 32) - 1] + [start + rng.getrandbits(32) for _ in range(size - 2)]
            yield [rng.randrange(-128, 128) * (1 << 48) + (571 << 25) + rng.getrandbits(24)
                   for _ in range(size)]
        for bits in (11, 12, 21, 22, 23, 31, 32, 33):
            yield [rng.getrandbits(bits) - (1 << (bits - 1)) for _ in range(16411)]
        # The varying field starts above a constant suffix. The low 31 bits
        # can also vary below a 32-bit gap ending immediately at the sign bit.
        yield [(rng.getrandbits(27) << 36) + 5 for _ in range(8303)]
        yield [rng.choice((lo, 0)) + (11 << 31) + rng.getrandbits(31) for _ in range(16411)]
        # Correlated high and middle digits pass a marginal frequency check
        # but leave dense descending runs. The repair must yield to full radix.
        yield [(i % 2048) * ((1 << 21) + (1 << 10)) + (1023 - i // 2048) - (1 << 31)
               for i in range(65547)]
        # A very skewed prefix needs the third pass immediately.
        yield [hi - rng.getrandbits(32 if i % 101 == 0 else 17) for i in range(32819)]


def varied_masks(rng, lo, hi, rounds):
    # Independent of the benchmark generator. Spread a random set of varying
    # bits around one or more fixed fields, including a possible sign change.
    width = (hi - lo).bit_length()
    for i in range(rounds):
        n = rng.choice((33, 255, 256, 4097, 8191, 8192, 8193, 16383, 16384, 16385, 22001))
        bits = rng.sample(range(width), rng.randrange(1, width + 1))
        mask = sum(1 << k for k in bits)
        base = rng.getrandbits(width) & ~mask
        values = [lo + (base | (rng.getrandbits(width) & mask)) for _ in range(n)]
        if i % 4 == 1:
            # Force two fields to carry the same information.
            half = width // 2
            values = [lo + ((x - lo) & ((1 << half) - 1)) * ((1 << half) + 1) for x in values]
        if i % 4 == 2:
            # Most keys share a prefix, interrupted by records at both extremes.
            values = [lo if j % 89 == 0 else hi if j % 313 == 0 else x for j, x in enumerate(values)]
        if i % 4 == 3:
            values.sort()
            for _ in range(1 + n // 401):
                a, b = rng.sample(range(n), 2)
                values[a], values[b] = values[b], values[a]
        yield values


def batches():
    rng = random.Random(3029)
    data, expected = bytearray(), bytearray()
    for tag, (lo, hi) in enumerate(LIMITS.values()):
        def add(keys):
            n = len(keys)
            order = sorted(range(n), key=keys.__getitem__)
            data.extend(struct.pack('<BI', tag, n))
            data.extend(struct.pack(f'<{n}q', *keys))
            for key, i in zip(keys, order):
                expected.extend(struct.pack('<4q', key, i, keys[i], keys[i]))

        for n in (0, 1, 2, 3, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 255, 256, 257, 529, 4099):
            add([rng.randint(lo, hi) for _ in range(n)])
            add([rng.choice((lo, hi, 0, 0, lo + 1, hi - 1)) for _ in range(n)])
            add([rng.randint(max(-6, lo), 7) for _ in range(n)])
        for seq in stress_inputs(rng, lo, hi):
            add(seq)
        for seq in varied_masks(random.Random(9173 + tag), lo, hi, 8 if (hi - lo).bit_length() < 64 else 20):
            add(seq)
        add([hi] * 171)
        add([lo] * 53 + [0] * 25 + [hi] * 17)
        add([hi] * 25 + [0] * 12 + [lo] * 36)
        for width in (255, 256, 257, 65535, 65536, 65537, 1 << 24, 1 << 48, 1 << 62):
            if hi - lo >= width:
                add([hi - width, hi, hi - 1, hi - width + 1, hi] * 47)
                add([lo + rng.randint(0, width) for _ in range(79)])
        if hi > 65536:
            add([lo + rng.randrange(1 << 12) * 65536 for _ in range(813)])
    return bytes(data), bytes(expected)


class IntegerSortTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'orders.sak'
        path.write_text(source(), encoding='utf-8')
        cls.program = compile_source_file(path)
        cls.data, cls.expected = batches()

    def check_output(self, command):
        result = subprocess.run(command, input=self.data, capture_output=True, timeout=60, check=True)
        self.assertEqual(result.stderr, b'')
        if result.stdout != self.expected:
            index = next((i for i, (a, b) in enumerate(zip(result.stdout, self.expected)) if a != b),
                         min(len(result.stdout), len(self.expected)))
            self.fail(f'byte {index}, got {result.stdout[index:index + 32]!r}, '
                      f'expected {self.expected[index:index + 32]!r}')

    def test_integer_specializations_and_portable_merge_match_stable_oracle(self):
        emitted = self.program.emit_c()
        for kind in LIMITS:
            self.assertEqual(emitted.count(f'static sk_array *sk_ord_{kind}_run('), 1)
        for name, flag in [('specialized', ''), ('generic', '#define SK_SORT_GENERIC 1' + chr(10))]:
            with self.subTest(name=name):
                unit = self.root / (name + '.c')
                unit.write_text(flag + emitted, encoding='ascii')
                exe = self.root / (name + '.exe')
                compile_c_file(unit, exe)
                self.check_output([exe])

    @unittest.skipUnless(ZIG and NODE, 'needs Zig and Node for WASI')
    def test_wasm32_uses_the_same_signed_order_and_permutations(self):
        wasm = build_executable(self.program, self.root / 'orders.wasm', 'wasm32-wasi')
        self.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])

    def test_gc_stress_with_full_size_integer_buckets(self):
        unit = self.root / 'stress.c'
        unit.write_text('#define SK_GC_STRESS 1\n' + self.program.emit_c(), encoding='ascii')
        exe = self.root / 'stress.exe'
        compile_c_file(unit, exe)
        self.check_output([exe])

    def test_temporary_allocation_failure_preserves_order_and_stable_ties(self):
        # Deny only allocations inside the sort specialization. Input and
        # result handles still use the real allocator and GC.
        emitted = self.program.emit_c()
        marker = '// Specialize for each requested integer type.'
        self.assertEqual(emitted.count(marker), len(LIMITS))
        for kind in LIMITS:
            start = emitted.index(f'static bool sk_ord_{kind}_count(')
            end = emitted.index(f'static sk_array *sk_ord_{kind}_run(', start)
            block = emitted[start:end]
            self.assertEqual(block.count('malloc('), 3)
            self.assertEqual(block.count('calloc('), 1)
            emitted = (emitted[:start] + '#define malloc(n) NULL\n#define calloc(n, s) NULL\n'
                       + block + '#undef malloc\n#undef calloc\n' + emitted[end:])
        unit, exe = self.root / 'lean.c', self.root / 'lean.exe'
        unit.write_text(emitted, encoding='ascii')
        compile_c_file(unit, exe)
        self.check_output([exe])

    def test_index_pack_limit_and_large_three_pass_order(self):
        # Multiplication by 65537 permutes all three sizes. Every sorted key
        # is thus known without allocating a second multi-million-row oracle.
        path = self.root / 'large.sak'
        path.write_text('''
            import std.sort;
            func key(rank: Int) -> Int { return (rank / 3) * 1231 - 400000000; }
            func main() {
                let n = parse_int(arg_at(0));
                var data: Array<Int> = [];
                reserve(data, n);
                for i in 0..n { push(data, key((65537 * i) % n)); }
                let order = std.sort.indices(data);
                assert(len(order) == n, "index count");
                for i in 0..n {
                    let src = order[i];
                    assert(data[src] == key(i), "key at source position");
                    assert(data[src] == key((65537 * src) % n), "input changed");
                    if i % 3 != 0 { assert(order[i - 1] < src, "unstable ties"); }
                }
                std.sort.sort(data);
                for i in 0..n { assert(data[i] == key(i), "wrong value"); }
            }
        ''', encoding='ascii')
        exe = build_executable(compile_source_file(path), self.root / 'large.exe')
        for n in ((1 << 21) - 1, 1 << 21, (1 << 21) + 1):
            with self.subTest(n=n):
                run = subprocess.run([exe, str(n)], capture_output=True, timeout=45)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'', b''))

    def test_unrelated_generics_and_noninteger_sorts_do_not_emit_integer_helpers(self):
        path = self.root / 'other.sak'
        path.write_text('''
            import std.sort;
            func sorted<T>(items: Array<T>) -> Array<T> { return items; }
            func main() {
                print(sorted([2, 1])[0]);
                print(std.sort.sorted(["b", "a"])[0]);
                print(std.sort.indices([0.0, -1.0])[0]);
            }
        ''', encoding='utf-8')
        self.assertNotIn('sk_ord_', compile_source_file(path).emit_c())
