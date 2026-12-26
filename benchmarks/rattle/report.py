"""Publish the run summary and reproducible samples alongside its Actions artifact."""

from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import zlib


def rows(data):
    yield f"{data['cpu']}, {data['platform']}"
    yield f"{data['runs']} measured runs per case. Rattle uses the Rust dialect with --unproved -O3."
    yield ''
    yield '| Input | Program | Median ms | p95 ms | CPU ms | Median peak RSS KiB |'
    yield '| --- | --- | ---: | ---: | ---: | ---: |'
    for key, case in data['cases'].items():
        for program, result in case['results'].items():
            s = result['summary']
            peak = s['median_peak_rss_bytes']
            rss = 'n/a' if peak is None else f'{peak/1024:g}'
            yield f"| {key} | {program} | {s['median_ms']} | {s['p95_ms']} | {s['median_cpu_ms']} | {rss} |"


def main():
    raw = Path(sys.argv[1]).read_bytes()
    data = json.loads(raw)
    summary = '\n'.join(rows(data))
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
        print(summary, file=f)
    print('::notice title=History results::' + summary.replace('%', '%25').replace('\n', '%0A'))
    # Public check annotations also allow verification without signing in to download artifacts.
    packed = b64encode(zlib.compress(raw, 9)).decode('ascii')
    print(f'::notice title=History data::history.json sha256={sha256(raw).hexdigest()}')
    for i in range(0, len(packed), 16000):
        print(f'::notice title=Sample data::history.json zlib/base64 {i:06d} {packed[i:i+16000]}')


if __name__ == '__main__':
    main()
