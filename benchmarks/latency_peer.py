"""Streaming histogram for the status,ms benchmark fixtures."""

import csv
import json
import sys


def percentile(counts, n, p):
    if not n:
        return None
    rank = (n * p + 99) // 100
    for ms, count in enumerate(counts):
        rank -= count
        if rank <= 0:
            return ms
    raise ValueError('inconsistent histogram')


def main(path):
    counts = [0] * 60001
    total = ok = 0
    with open(path, encoding='utf-8-sig', newline='') as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows) != ['status', 'ms']:
            raise ValueError('unexpected header')
        for status, ms in rows:
            total += 1
            status, ms = int(status), int(ms)
            if not 100 <= status <= 599:
                raise ValueError('invalid status')
            if not 0 <= ms <= 60000:
                print(f'record {total+1}: expected ms 0..60000', file=sys.stderr)
                return 1
            if 200 <= status < 300:
                counts[ms] += 1
                ok += 1
    print(json.dumps(dict(requests=total, ok=ok, p50_ms=percentile(counts, ok, 50),
                          p95_ms=percentile(counts, ok, 95)), separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
