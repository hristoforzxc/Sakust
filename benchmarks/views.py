"""Read variable slices of 64 KiB blocks, retain them until close and output them in reverse order."""

from hashlib import sha256, shake_128
from pathlib import Path
import subprocess

import byte_stream
from history_scan import ROOT, emitted
from process_sample import sample


SAK = ROOT / 'examples/saved_views.sak'
BUFFER = ROOT / 'examples/buffered_views.sak'
RUST = ROOT / 'benchmarks/views/scan.rs'
CPP = RUST.with_suffix('.cpp')
REQUIRED = ('Sakust', 'Sakust keep', 'Sakust copy', 'Sakust buffer', 'Rust release', 'Rust checked', 'C++17')
WIDTHS = {'none': 0, 'sparse': 24, 'page': 4096, 'dense': 61440}
BLOCK = 65536
MAX = 64 * 1024 * 1024


def generate(path, size):
    raw = shake_128(b'Sakust retained byte slices v1').digest(size)
    path.write_bytes(raw)
    return raw, sha256(raw).hexdigest()


def oracle(raw, signature, key):
    pieces = []
    check = 0
    for at in range(0, len(raw), BLOCK):
        block = raw[at:at + BLOCK]
        check += block[0] + block[-1]
        start = 1 + block[0] if len(block) > 256 else 0
        pieces.append(block[start:start + WIDTHS[key]])
    header = f'{len(raw)} {check}\n'.encode()
    result = header + b''.join(reversed(pieces))
    info = dict(rows=len(raw), bytes=len(raw), block_bytes=BLOCK, blocks=len(pieces), mode=key,
                saved_bytes=len(result) - len(header), sha256=signature, output_sha256=sha256(result).hexdigest())
    return info, result


def check_inputs(commands, folder):
    path = folder / 'edge.bin'
    # The highest initial byte offset leaves just one byte in a 257-byte block.
    data = b'\xff' + bytes(range(256)) * 513
    for n in (0, 1, 256, 257, BLOCK - 1, BLOCK, BLOCK + 17, 2 * BLOCK + 3):
        raw = data[:n]
        path.write_bytes(raw)
        for key in WIDTHS:
            _, expected = oracle(raw, sha256(raw).hexdigest(), key)
            for name, exe in commands.items():
                sample([exe, path, key, str(n)], expected)
                if path.read_bytes() != raw:
                    raise ValueError((name, 'modified input', n, key))
    missing = folder / 'missing.bin'
    for args, code in (([], 2), ([path, 'sparse'], 2), ([path, 'unknown', '1'], 2),
                       ([path, 'none', '1', 'extra'], 2), ([missing, 'page', '0'], 1),
                       ([path, 'dense', str(MAX + 1)], 2), ([path, 'sparse', 'bad'], 2),
                       ([path, 'sparse', str(n - 1)], 1), ([path, 'sparse', str(n + 1)], 1)):
        for name, exe in commands.items():
            p = subprocess.run([exe, *args], capture_output=True, cwd=folder, timeout=15)
            if p.returncode != code or p.stdout or path.read_bytes() != raw or missing.exists():
                raise ValueError((name, 'error handling', args, p.returncode, p.stderr[:160]))


def units(folder, baseline):
    path = folder / 'generated.c'
    emitted(ROOT, path, SAK)
    current = path.read_text('ascii')
    if '#define SK_TRIM_VIEWS 1' not in current or '#define SK_FS_WINDOWS 1' not in current:
        raise ValueError('expected view compaction on regular file input')
    source = SAK.read_text('utf-8')
    expression = 'push(saved, slice(data, start, stop));'
    if source.count(expression) != 1:
        raise ValueError('explicit copy must change only slice storage')
    copy = folder / 'copy.sak'
    copy.write_text(source.replace(expression, 'push(saved, copy_bytes(slice(data, start, stop)));'),
                    'utf-8', newline='\n')
    emitted(ROOT, path, copy)
    explicit = path.read_text('ascii')
    emitted(ROOT, path, BUFFER)
    return {'Sakust': current, 'Sakust clang': current, 'Sakust keep': '#define SK_KEEP_WINDOWS 1\n' + current,
            'Sakust copy': explicit, 'Sakust buffer': path.read_text('ascii')}


def check_heap(name, key, info, heap):
    blocks = info['blocks']
    peak = heap['peak_bytes']
    # The meter observes only requested blocks, including input buffering and
    # container storage. Do not use it to infer a competitor's memory usage.
    if peak < info['saved_bytes'] or heap['calls'] > 6 * blocks + 32:
        raise ValueError((name, key, 'retained bytes or allocation count'))
    if name in ('Sakust buffer', 'Sakust buffer musl'):
        # One input array plus one reservation for the selected bytes.
        # take_bytes may compact an unusually short final selection.
        reserved = blocks * WIDTHS[key]
        kept = info['saved_bytes']
        spare = reserved - kept
        snapshot = kept if spare > max(kept, 4096) else 0
        if heap['calls'] > 24 or peak > BLOCK + reserved + snapshot + 8192:
            raise ValueError((name, key, 'extra buffers or per-block allocations'))
    if key == 'none' and (peak > BLOCK * 3 or heap['calls'] > 24):
        raise ValueError((name, key, 'unexpected retention without a saved view'))
    if name == 'Sakust keep' and key != 'none' and peak < info['bytes']:
        raise ValueError((name, key, 'control must retain the source blocks'))
    if key == 'sparse' and name != 'Sakust keep' and peak > 8 * BLOCK + 256 * blocks:
        raise ValueError((name, key, 'sparse snapshots retained too many blocks'))


def suite():
    return byte_stream.StreamSuite(
        schema='views/1', sources=(SAK, BUFFER, RUST, CPP, Path(__file__).resolve()), required=REQUIRED, wide=(),
        previous=None, previous_c=None, previous_meter=None, cases=tuple(WIDTHS), rust=RUST, cpp=CPP,
        units=units, generate=generate, oracle=oracle, arguments=lambda key, info: (key, str(info['bytes'])),
        check_inputs=check_inputs, check_heap=check_heap, max_bytes=MAX)


if __name__ == '__main__':
    byte_stream.main(suite(), __doc__)
