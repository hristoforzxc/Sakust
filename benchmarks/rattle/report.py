"""Publish the run summary and reproducible samples alongside its Actions artifact."""

from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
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
    if data['schema'] == 'inbox/1':
        yield ''
        yield f"SQLite {data['builds']['Sakust']['sqlite'].split()[0]}, {data['per_chat'] * data['chats']:,} messages."
        yield 'Current Sakust and Rust request 256 KiB of page cache. Both old-app builds use the SQLite default.'
        yield 'Heap counters cover Sakust allocation requests in a separate run. SQLite and system memory are excluded.'
    if data['schema'] in ('buffers/1', 'telemetry/1', 'transform/1', 'inbox/1'):
        yield ''
        yield '| Input | Program | Requests | Total requested bytes | Peak heap bytes |'
        yield '| --- | --- | ---: | ---: | ---: |'
        for key, case in data['cases'].items():
            for program, result in case['results'].items():
                if 'heap' not in result:
                    continue
                h = result['heap']
                yield f"| {key} | {program} | {h['calls']} | {h['requested_bytes']} | {h['peak_bytes']} |"


def main():
    raw = Path(sys.argv[1]).read_bytes()
    data = json.loads(raw)
    if data['schema'] == 'buffers/1':
        label = data['suite']
    else:
        label = {'telemetry/1': 'telemetry', 'transform/1': 'transform', 'events/1': 'events',
                 'jsonl/1': 'jsonl', 'jsonl/2': 'jsonl', 'inbox/1': 'inbox', 2: 'history'}[data['schema']]
    if len(sys.argv) == 3:
        # One check annotation accepts up to 4096 characters. Keep each
        # section under the per-step limit, even on high sample counts.
        section = int(sys.argv[2])
        packed = b64encode(lzma.compress(raw)).decode('ascii')
        for i in range(section * 36000, min(len(packed), (section + 1) * 36000), 4000):
            print(f'::notice title=Sample data::{label}.json xz/base64 {i:06d} {packed[i:i+4000]}')
        return
    summary = '\n'.join(rows(data))
    if not os.environ.get('GITHUB_STEP_SUMMARY'):
        print(summary)
        return
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
        print(summary, file=f)
    # Keep the tables in the step summary. Reserve the per-job annotation budget for raw data.
    # Public check annotations also allow verification without signing in to download artifacts.
    print(f'::notice title={label} data::{label}.json sha256={sha256(raw).hexdigest()}')


if __name__ == '__main__':
    main()
