"""Publish the run summary and reproducible samples alongside its Actions artifact."""

from base64 import b64decode, b64encode
from hashlib import sha256
from math import gcd
import json
import os
from pathlib import Path
import re
import sys
import lzma


def rows(data):
    yield f"{data['cpu']}, {data['platform']}"
    note = ' Rattle uses the Rust dialect with --unproved -O3.' if 'Rattle' in data['builds'] else ''
    yield f"{data['runs']} measured runs per case.{note}"
    yield ''
    yield '| Input | Program | Median ms | p95 ms | CPU ms | Median peak RSS KiB |'
    yield '| --- | --- | ---: | ---: | ---: | ---: |'
    for key, case in data['cases'].items():
        for program, result in case['results'].items():
            s = result['summary']
            peak = s['median_peak_rss_bytes']
            rss = 'n/a' if peak is None else f'{peak/1024:g}'
            yield f"| {key} | {program} | {s['median_ms']} | {s['p95_ms']} | {s['median_cpu_ms']} | {rss} |"
    if data['schema'] == 'roundtrip/1':
        yield ''
        yield 'Loopback TCP, from the client barrier to completion. Handshakes and startup are outside the timer.'
        yield 'The first warmup captures both directions. The client compares every reply in every run.'
        pair = data.get('single_peer_cpus')
        if pair:
            yield (f"Single peer on separate cores. Server CPU {pair['server'][0]}, client CPU {pair['client'][0]}. "
                   'Multiple peers use the OS scheduler.')
        else:
            yield 'The OS schedules the server and clients without explicit CPU placement.'
        yield 'Active time and batch percentiles exclude the delayed reader. Process counters cover only the server.'
        yield ''
        yield '| Case | Server | Active ms | Batch p50 us | Batch p95 us | Batch p99 us | Frames/s |'
        yield '| --- | --- | ---: | ---: | ---: | ---: | ---: |'
        for key, case in data['cases'].items():
            for program, result in case['results'].items():
                metrics = result['latency']
                speed = result['summary']['rows_per_second']
                yield (f"| {key} | {program} | {metrics['active_ms']} | {metrics['p50_us']} | "
                       f"{metrics['p95_us']} | {metrics['p99_us']} | {speed} |")
    if data['schema'] == 'subscribers/1':
        yield ''
        yield 'One server thread handles all subscribers. The timer excludes TCP setup and the first exchange.'
        yield 'Each sample times both phases. CPU and memory cover the server process, including setup.'
        yield 'A wave ends when every reply has arrived and passed the byte comparison.'
        yield ''
        yield '| Case | Server | Peers | Replies per wave | Phase | Median ms | p50 us | p95 us | p99 us |'
        yield '| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |'
        for key, case in data['cases'].items():
            for program, result in case['results'].items():
                for phase, metrics in result['latency'].items():
                    width = 1 if phase == 'single' else case['input']['width']
                    yield (f"| {key} | {program} | {case['input']['peers']} | {width} | {phase} | "
                           f"{metrics['median_ms']} | {metrics['p50_us']} | {metrics['p95_us']} | {metrics['p99_us']} |")
    if data['schema'] in ('filter/1', 'query/1'):
        yield ''
        if data['schema'] == 'query/1':
            yield 'Each run queries 64 KiB blocks. A Python reference checks the block count, total and weighted sum.'
        else:
            yield 'Each run compacts 64 KiB blocks. The driver compares every output byte with a Python reference.'
        yield 'The +avx2 builds enable compiler vectorization. The AVX2 builds use explicit intrinsics.'
    if data['schema'] == 'order/1':
        yield ''
        yield 'Each process reads signed little-endian 64-bit keys and writes values or stable source indices.'
        yield 'The reference checks every output byte. Startup, file input and output are timed.'
        yield 'Sakust merge keeps the same binary I/O and disables integer specialization.'
        yield 'Rust blocks and Rattle compile the same safe Rust source. Rust stable uses the stable library sort.'
        yield 'Sakust heap counters cover separate runs. Compare peak process memory across languages.'
    if data['schema'] == 'presence/1':
        yield ''
        yield 'Each process reads 64 KiB blocks of connection events and writes one ordered session snapshot.'
        yield 'An independent reference checks every ID, total and position, including reconnects and resets.'
        yield 'Heap counters come from separate Sakust runs. Peak RSS covers the whole process.'
    if data['schema'] == 'compose/1':
        yield ''
        yield 'Each process builds a complete result, including the last partial binary record.'
        yield 'Sakust incremental disables loop sizing. Allocation counters come from separate runs.'
    if data['schema'] == 'views/1':
        yield ''
        yield 'Sakust buffer uses one reusable array and copies the selected ranges into a single reservation.'
        yield 'The keep control pins whole blocks. The copy control explicitly copies each retained slice.'
        yield 'Heap counters cover separate Sakust runs. Compare peak process memory across languages.'
    if data['schema'] in ('inbox/1', 'telegram/1'):
        yield ''
        yield f"SQLite {data['builds']['Sakust']['sqlite'].split()[0]}, {data['per_chat'] * data['chats']:,} messages."
        if data['schema'] == 'telegram/1':
            yield 'The mixed, short and long synthetic Telegram JSON profiles use the same message IDs.'
            yield 'Every build requests a 256 KiB SQLite page cache.'
            yield 'Sakust and Rust release stream the input. Rust slice reads the entire file before parsing.'
        else:
            yield 'Current Sakust and Rust request 256 KiB of page cache. Both old-app builds use the SQLite default.'
        yield 'Heap counters cover Sakust allocation requests in a separate run. SQLite and system memory are excluded.'
    if data['schema'] in ('buffers/1', 'telemetry/1', 'transform/1', 'inbox/1', 'views/1', 'telegram/1', 'compose/1',
                          'filter/1', 'query/1', 'presence/1', 'order/1'):
        yield ''
        yield '| Input | Program | Requests | Total requested bytes | Peak heap bytes |'
        yield '| --- | --- | ---: | ---: | ---: |'
        for key, case in data['cases'].items():
            for program, result in case['results'].items():
                if 'heap' not in result:
                    continue
                h = result['heap']
                yield f"| {key} | {program} | {h['calls']} | {h['requested_bytes']} | {h['peak_bytes']} |"


SUITES = ('history', 'events', 'jsonl', 'sync', 'storage', 'session', 'host', 'telemetry', 'transform',
          'inbox', 'views', 'telegram', 'compose', 'roundtrip', 'filter', 'query', 'presence', 'subscribers', 'order')
TCP = ('roundtrip', 'subscribers')
OFFLINE = tuple(name for name in SUITES if name not in TCP)
CHUNK = 4000
PER_STEP = 10
STEPS = 5


def label(data):
    if data['schema'] == 'buffers/1':
        return data['suite']
    return {'telemetry/1': 'telemetry', 'transform/1': 'transform', 'events/1': 'events',
            'jsonl/1': 'jsonl', 'jsonl/2': 'jsonl', 'inbox/1': 'inbox', 'telegram/1': 'telegram',
            'views/1': 'views', 'compose/1': 'compose', 'roundtrip/1': 'roundtrip',
            'filter/1': 'filter', 'query/1': 'query', 'presence/1': 'presence',
            'subscribers/1': 'subscribers', 'order/1': 'order', 2: 'history'}[data['schema']]


def bundle(folder, host, suites=SUITES):
    """Keep original JSON bytes and names together under the public check budget."""
    system = {'linux': 'linux', 'windows': 'win32'}[host]
    files = {}
    for suite in suites:
        path = folder / f'{suite}-{host}.json'
        raw = path.read_bytes()
        data = json.loads(raw)
        if label(data) != suite or data['system'] != system:
            raise ValueError(f'wrong report for {path.name}')
        files[path.name] = raw.decode('utf-8')
    return json.dumps(files, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


# The public check has 49 data slots. Consecutive values of a given counter
# compress better than thousands of interleaved row dictionaries. Keep all
# values and key orders. The SHA-256 always covers the original bundle.
COLUMNS = b'sakust-samples/1\n'
LIMIT = 32 << 20


def _results(data):
    for case in data['cases'].values():
        yield from case['results'].values()


def _pretty(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n'


# Group equal-significance bytes so runs of similar counters compress
# together. This encoding is internal, never applied to the published JSON.
PLANES = b'sakust-planes/1\n'


def _planes(files, columns):
    layout = {}
    body = bytearray()
    for key, values in columns.items():
        if len(values) < 256 or not all(type(n) is int and 0 <= n < 1 << 64 for n in values):
            continue
        scale = gcd(*values) or 1
        width = max(1, ((max(values) // scale).bit_length() + 7) // 8)
        numbers = b''.join((n // scale).to_bytes(width, 'little') for n in values)
        for i in range(width):
            body.extend(numbers[i::width])
        layout[key] = [len(values), width, scale]
    rest = {key: values for key, values in columns.items() if key not in layout}
    head = json.dumps([files, rest, layout], separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return PLANES + head + b'\n' + body


def _read_planes(packed):
    head, sep, body = packed[len(PLANES):].partition(b'\n')
    if not sep:
        raise ValueError('missing counter layout')
    files, columns, layout = json.loads(head)
    offset = 0
    for key, fields in layout.items():
        if key in columns or len(fields) != 3 or not all(type(n) is int and n > 0 for n in fields):
            raise ValueError('invalid counter layout')
        count, width, scale = fields
        end = offset + width * count
        if width > 8 or scale >= 1 << 64 or end > len(body) or end > LIMIT // 2:
            raise ValueError('invalid counter size')
        planes = [body[i:i + count] for i in range(offset, end, count)]
        columns[key] = [int.from_bytes(part, 'little') * scale for part in zip(*planes)]
        offset = end
    if offset != len(body):
        raise ValueError('unused counter bytes')
    return files, columns


def _pack(raw):
    if len(raw) < 65536:
        return raw
    files = json.loads(raw)
    columns = {}
    for name, contents in files.items():
        data = json.loads(contents)
        # Non-standard formatting, including CRLF, is preserved verbatim.
        if 'cases' not in data or _pretty(data) != contents:
            continue
        for result in _results(data):
            rows = result['samples']
            if not rows or not rows[0] or any(list(row) != list(rows[0]) for row in rows):
                raise ValueError('inconsistent sample columns')
            keys = list(rows[0])
            for key in keys:
                columns.setdefault(key, []).extend(row[key] for row in rows)
            result['samples'] = [len(rows), keys]
        files[name] = data
    if not columns:
        return raw
    if len(raw) >= 1 << 20:
        return _planes(files, columns)
    return COLUMNS + json.dumps([files, columns], separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def _unpack(packed):
    if packed.startswith(PLANES):
        files, columns = _read_planes(packed)
    elif packed.startswith(COLUMNS):
        files, columns = json.loads(packed[len(COLUMNS):])
    else:
        return packed
    position = dict.fromkeys(columns, 0)
    for name, data in files.items():
        if isinstance(data, str):
            continue
        for result in _results(data):
            count, keys = result['samples']
            if type(count) is not int or count < 1 or not keys or len(set(keys)) != len(keys):
                raise ValueError('invalid sample layout')
            values = []
            for key in keys:
                start = position.get(key)
                if start is None or start + count > len(columns[key]):
                    raise ValueError('missing sample column values')
                values.append(columns[key][start:start + count])
                position[key] += count
            result['samples'] = [dict(zip(keys, row)) for row in zip(*values)]
        files[name] = _pretty(data)
    if any(position[k] != len(col) for k, col in columns.items()):
        raise ValueError('unused sample column values')
    return json.dumps(files, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def notices(raw, section, name='reports.json'):
    # Keep at most ten notices per step, including the hash in section zero.
    # Linux TCP runs have a separate replay job. Compress reports within
    # each job so that each batch fits in the public check annotations.
    if not 0 <= section < STEPS:
        raise ValueError('invalid report section')
    payload = _pack(raw)
    if len(raw) > LIMIT or len(payload) > LIMIT or _unpack(payload) != raw:
        raise ValueError('oversized or non-reversible report bundle')
    packed = b64encode(lzma.compress(payload, preset=6 | lzma.PRESET_EXTREME)).decode('ascii')
    # One of the first step's ten annotations carries the overall SHA-256.
    # All subsequent steps have ten slots for fragments.
    if len(packed) > CHUNK * (PER_STEP * STEPS - 1):
        raise ValueError('compressed reports exceed the public annotation budget')
    if section == 0:
        yield f'::notice title=Reports::{name} sha256={sha256(raw).hexdigest()}'
    start = max(0, section * PER_STEP - 1) * CHUNK
    stop = ((section + 1) * PER_STEP - 1) * CHUNK
    for i in range(start, min(len(packed), stop), CHUNK):
        yield f'::notice title=Sample data::{name} xz/base64 {i:06d} {packed[i:i+CHUNK]}'


def _recover(annotations, host, name, suites):
    prefix = name + ' '
    system = {'linux': 'linux', 'windows': 'win32'}[host]
    chunks, hashes = [], []
    for annotation in annotations:
        message = annotation['message']
        if not message.startswith(prefix):
            continue
        message = message[len(prefix):]
        digest = re.fullmatch(r'sha256=([0-9a-f]{64})', message)
        if digest:
            hashes.append(digest[1])
            continue
        part = re.fullmatch(r'xz/base64 (\d{6}) (\S+)', message)
        if not part or len(part[2]) > CHUNK or len(chunks) >= STEPS * PER_STEP - 1:
            raise ValueError('invalid report fragment')
        chunks.append((int(part[1]), part[2]))
    if len(hashes) != 1 or not chunks:
        raise ValueError('expected one digest and a complete report bundle')
    payload = ''
    for offset, part in sorted(chunks):
        if offset != len(payload):
            raise ValueError('missing or repeated report fragment')
        payload += part
    stream = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 << 20)
    packed = stream.decompress(b64decode(payload, validate=True), max_length=LIMIT + 1)
    if not stream.eof or stream.unused_data or len(packed) > LIMIT:
        raise ValueError('invalid compressed reports')
    raw = _unpack(packed)
    if len(raw) > LIMIT or sha256(raw).hexdigest() != hashes[0]:
        raise ValueError('invalid report bundle or SHA-256 mismatch')
    files = json.loads(raw)
    if list(files) != [f'{suite}-{host}.json' for suite in suites]:
        raise ValueError('wrong report set or platform')
    output = {}
    for suite, (name, contents) in zip(suites, files.items()):
        data = json.loads(contents)
        if label(data) != suite or data['system'] != system:
            raise ValueError(f'wrong report for {name}')
        output[name] = contents.encode('utf-8')
    return output


def recover(annotations, host):
    """Restore all reports from one host, including the Linux TCP replay job."""
    annotations = list(annotations)
    if not any(row['message'].startswith(('offline.json ', 'tcp.json ')) for row in annotations):
        return _recover(annotations, host, 'reports.json', SUITES)
    if host != 'linux' or any(row['message'].startswith('reports.json ') for row in annotations):
        raise ValueError('mixed report bundles')
    files = _recover(annotations, host, 'offline.json', OFFLINE)
    files.update(_recover(annotations, host, 'tcp.json', TCP))
    return {f'{name}-linux.json': files[f'{name}-linux.json'] for name in SUITES}


def unpack(annotations, host, folder):
    files = recover(annotations, host)
    folder.mkdir(exist_ok=True, parents=True)
    for name, raw in files.items():
        path = folder / name
        if path.exists() and path.read_bytes() != raw:
            raise ValueError(f'conflicting report at {path}')
    for name, raw in files.items():
        path = folder / name
        if not path.exists():
            with path.open('xb') as f:
                f.write(raw)


def main():
    if len(sys.argv) == 5 and sys.argv[1] == '--unpack':
        unpack(json.loads(Path(sys.argv[3]).read_bytes()), sys.argv[2], Path(sys.argv[4]))
        return
    if len(sys.argv) == 4 and sys.argv[1] == '--bundle':
        host, _, partition = sys.argv[2].partition('-')
        if partition and host != 'linux':
            raise ValueError('only Linux runs have a separate TCP replay job')
        name, suites = {'': ('reports.json', SUITES), 'offline': ('offline.json', OFFLINE),
                        'tcp': ('tcp.json', TCP)}[partition]
        for line in notices(bundle(Path.cwd(), host, suites), int(sys.argv[3]), name):
            print(line)
        return
    if len(sys.argv) != 2:
        raise SystemExit('expected REPORT.json, --bundle HOST SECTION or --unpack HOST ANNOTATIONS.json DIRECTORY')
    data = json.loads(Path(sys.argv[1]).read_bytes())
    summary = '\n'.join(rows(data))
    if not os.environ.get('GITHUB_STEP_SUMMARY'):
        print(summary)
        return
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
        print(summary, file=f)


if __name__ == '__main__':
    main()
