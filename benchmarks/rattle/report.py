"""Publish the run summary and reproducible samples alongside its Actions artifact."""

from base64 import b64decode, b64encode
from hashlib import sha256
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
    if data['schema'] == 'compose/1':
        yield ''
        yield 'Each process builds a complete result, including the last partial binary record.'
        yield 'Sakust incremental disables loop sizing. Allocation counters come from separate runs.'
    if data['schema'] == 'views/1':
        yield ''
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
    if data['schema'] in ('buffers/1', 'telemetry/1', 'transform/1', 'inbox/1', 'views/1', 'telegram/1', 'compose/1'):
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
          'inbox', 'views', 'telegram', 'compose')
CHUNK = 4000
PER_STEP = 9
STEPS = 5


def label(data):
    if data['schema'] == 'buffers/1':
        return data['suite']
    return {'telemetry/1': 'telemetry', 'transform/1': 'transform', 'events/1': 'events',
            'jsonl/1': 'jsonl', 'jsonl/2': 'jsonl', 'inbox/1': 'inbox', 'telegram/1': 'telegram',
            'views/1': 'views', 'compose/1': 'compose', 2: 'history'}[data['schema']]


def bundle(folder, host):
    """Keep original JSON bytes and names together under the public check budget."""
    system = {'linux': 'linux', 'windows': 'win32'}[host]
    files = {}
    for suite in SUITES:
        path = folder / f'{suite}-{host}.json'
        raw = path.read_bytes()
        data = json.loads(raw)
        if label(data) != suite or data['system'] != system:
            raise ValueError(f'wrong report for {path.name}')
        files[path.name] = raw.decode('utf-8')
    return json.dumps(files, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def notices(raw, section):
    # Keep at most ten notices per step, including the hash in section zero.
    # Compress all reports together so field names, sources and host metadata
    # can be shared. The individual JSON artifacts are still downloadable.
    if not 0 <= section < STEPS:
        raise ValueError('invalid report section')
    packed = b64encode(lzma.compress(raw)).decode('ascii')
    size = CHUNK * PER_STEP
    if len(packed) > size * STEPS:
        raise ValueError('compressed reports exceed the public annotation budget')
    if section == 0:
        yield f'::notice title=Reports::reports.json sha256={sha256(raw).hexdigest()}'
    for i in range(section * size, min(len(packed), (section + 1) * size), CHUNK):
        yield f'::notice title=Sample data::reports.json xz/base64 {i:06d} {packed[i:i+CHUNK]}'


def recover(annotations, host):
    """Recover exact JSON bytes from one job's check annotations in any order."""
    system = {'linux': 'linux', 'windows': 'win32'}[host]
    chunks, hashes = [], []
    for annotation in annotations:
        message = annotation['message']
        if not message.startswith('reports.json '):
            continue
        digest = re.fullmatch(r'reports\.json sha256=([0-9a-f]{64})', message)
        if digest:
            hashes.append(digest[1])
            continue
        part = re.fullmatch(r'reports\.json xz/base64 (\d{6}) (\S+)', message)
        if not part or len(part[2]) > CHUNK or len(chunks) >= STEPS * PER_STEP:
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
    raw = stream.decompress(b64decode(payload, validate=True), max_length=32 << 20)
    if not stream.eof or stream.unused_data or sha256(raw).hexdigest() != hashes[0]:
        raise ValueError('invalid report bundle or SHA-256 mismatch')
    files = json.loads(raw)
    if list(files) != [f'{suite}-{host}.json' for suite in SUITES]:
        raise ValueError('wrong report set or platform')
    output = {}
    for suite, (name, contents) in zip(SUITES, files.items()):
        data = json.loads(contents)
        if label(data) != suite or data['system'] != system:
            raise ValueError(f'wrong report for {name}')
        output[name] = contents.encode('utf-8')
    return output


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
        for line in notices(bundle(Path.cwd(), sys.argv[2]), int(sys.argv[3])):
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
