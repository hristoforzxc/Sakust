"""Serial comparison for the benchmark's valid UTF-8, LF-delimited snapshots."""

import json
import sys


def load(path):
    result = {}
    with open(path, 'rb') as source:
        for line in source:
            if len(line.removesuffix(b'\n')) > 65536:
                raise ValueError('long row')
            obj = json.loads(line.decode('utf-8'))
            name, stock = obj['item'], obj['stock']
            if type(name) is not str or not name or name in result:
                raise ValueError('invalid or duplicate item')
            if type(stock) is not int or not 0 <= stock < 2**63:
                raise ValueError('invalid stock')
            result[name] = stock
    return result


def change(item, before, after):
    row = dict(item=item, before=before, after=after)
    sys.stdout.buffer.write(json.dumps(row, separators=(',', ':'), ensure_ascii=False).encode() + b'\n')


if __name__ == '__main__':
    after = load(sys.argv[2])
    before = load(sys.argv[1])
    for key, old in before.items():
        if old != after.get(key):
            change(key, old, after.get(key))
    for key, current in after.items():
        if key not in before:
            change(key, None, current)
