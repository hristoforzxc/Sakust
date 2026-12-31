"""Order signed 64-bit values or their stable source indices, including binary I/O."""

from array import array
from hashlib import sha256, shake_128
from pathlib import Path
import subprocess
import sys

import byte_stream
from history_scan import ROOT, emitted
from process_sample import sample


SAK = ROOT / 'examples/binary_order.sak'
RUST = ROOT / 'benchmarks/order/scan.rs'
BLOCKS = RUST.with_name('blocks.rs')
CPP = RUST.with_suffix('.cpp')
REQUIRED = ('Sakust', 'Sakust merge', 'Rust release', 'Rust stable', 'Rust checked', 'Rust blocks', 'C++17')
SHAPES = ('random', 'time', 'groups', 'outliers', 'narrow', 'late', 'ordered', 'descending')
MODES = ('sort', 'indices')
CASES = tuple(f'{shape}-{mode}' for shape in SHAPES for mode in MODES)
MAX_ROWS = 4194304


def wire(values):
    data = array('q', values)
    if sys.byteorder != 'little':
        data.byteswap()
    return data.tobytes()


def generate(path, count, key):
    if key not in CASES or not 0 <= count <= MAX_ROWS:
        raise ValueError('bad case or row count')
    shape = key.partition('-')[0]
    stream = shake_128(b'Sakust binary ordering v1').digest(count * 8)
    numbers = array('q')
    numbers.frombytes(stream)
    if sys.byteorder != 'little':
        numbers.byteswap()
    if shape == 'random':
        raw = stream
    elif shape == 'time':
        raw = wire(1800000000000 + x % 86400000 for x in numbers)
    elif shape == 'groups':
        raw = wire(((x >> 24) % 421 - 210) * (1 << 51) + (x & 0x3ffff) for x in numbers)
    elif shape == 'outliers':
        raw = wire((-(1 << 63) if i == 0 else (1 << 63) - 1) if i < 2 else x % 29 - 14
                   for i, x in enumerate(numbers))
    elif shape == 'narrow':
        raw = wire(x % 4096 - 2048 for x in numbers)
    elif shape == 'late':
        raw = wire(i // 3 - (x % 10007 if i % 251 == 250 else 0) for i, x in enumerate(numbers))
    elif shape == 'ordered':
        raw = wire(i // 3 for i in range(count))
    else:
        raw = wire((count - i) // 3 for i in range(count))
    path.write_bytes(raw)
    return raw, sha256(raw).hexdigest()


def oracle(raw, signature, key):
    if key not in CASES or len(raw) % 8 or len(raw) > 8 * MAX_ROWS:
        raise ValueError('bad case or incomplete input')
    values = array('q')
    values.frombytes(raw)
    if sys.byteorder != 'little':
        values.byteswap()
    op = key.partition('-')[2]
    if op == 'indices':
        output = wire(sorted(range(len(values)), key=values.__getitem__))
    else:
        output = wire(sorted(values))
    return (dict(rows=len(values), bytes=len(raw), sha256=signature, operation=op,
                 output_bytes=len(output), output_sha256=sha256(output).hexdigest()), output)


def check_inputs(commands, folder):
    path = folder / 'edge.bin'
    lo, hi = -(1 << 63), (1 << 63) - 1
    for values in ([], [hi], [3, lo, 3, 1, hi, 1, lo, 0], [hi, hi, 8, 7, 7, lo] * 43,
                   list(range(96, 513)) + list(range(96)), [hi, 0, lo, -7, 0, 2, -7] * 1171):
        raw = wire(values)
        path.write_bytes(raw)
        for mode in MODES:
            _, expected = oracle(raw, sha256(raw).hexdigest(), 'random-' + mode)
            for name, exe in commands.items():
                sample([exe, path, mode, str(len(values))], expected)
                if path.read_bytes() != raw:
                    raise ValueError((name, 'input changed'))
    for payload, args in [(b'x', ('sort', '0')), (bytes(15), ('indices', '2')),
                          (bytes(16), ('indices', '1')), (bytes(8), ('sort', '2')),
                          (b'', ('unknown', '0')), (b'', ('sort', '-1')), (b'', ('sort', '0', '1'))]:
        path.write_bytes(payload)
        for name, exe in commands.items():
            run = subprocess.run([exe, path, *args], capture_output=True, timeout=20)
            if run.returncode <= 0 or run.stdout or path.read_bytes() != payload:
                raise ValueError((name, 'invalid input handling', len(payload), args))


def units(folder, baseline):
    source = folder / 'generated.c'
    emitted(ROOT, source, SAK)
    code = source.read_text('ascii')
    for token in ('sk_ord_Int_run(', 'sk_binary_unpack_read(', 'sk_binary_pack_array('):
        if code.count(token) < 2:
            raise ValueError(f'missing generated operation {token}')
    return {'Sakust': code, 'Sakust clang': code, 'Sakust merge': '#define SK_SORT_GENERIC 1\n' + code}


def check_heap(name, key, info, heap):
    size = info['bytes']
    if heap['peak_bytes'] < size:
        raise ValueError((name, key, 'missing input allocation'))
    if name != 'Sakust merge':
        # One input and, only for indices, one result. Allow room for bounded
        # counters, the radix workspace, argument strings and GC metadata.
        payload = size * (2 if info['operation'] == 'indices' else 1)
        if (not payload <= heap['peak_bytes'] <= payload + 288 * 1024 or
                heap['requested_bytes'] > payload + 512 * 1024 or heap['calls'] > 32):
            raise ValueError((name, key, 'unexpected temporary storage', heap))


def suite():
    return byte_stream.StreamSuite(
        schema='order/1', sources=(SAK, RUST, BLOCKS, CPP, Path(__file__).resolve()),
        required=REQUIRED, wide=(), previous=None, previous_c=None, previous_meter=None,
        cases=CASES, rust=RUST, rust_blocks=BLOCKS, cpp=CPP, units=units, generate=generate, oracle=oracle,
        arguments=lambda key, info: (info['operation'], str(info['rows'])), check_inputs=check_inputs,
        check_heap=check_heap, per_case=True, unit='integers', min_peak=1,
        # At the largest input, the generic merge control can own four 32 MiB arrays.
        default_rows=524291, max_bytes=MAX_ROWS, heap_limit_mib=144)


if __name__ == '__main__':
    byte_stream.main(suite(), __doc__)
