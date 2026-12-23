"""Streaming Python comparison for the ordered, bounded benchmark fixtures."""

import csv
from decimal import Decimal
from itertools import groupby
import json
from operator import itemgetter
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile


NUMBER = re.compile(r'[+-]?[0-9]+(?:\.[0-9]{1,2})?')
LOW, HIGH = Decimal('-92233720368547758.08'), Decimal('92233720368547758.07')


def checked(n):
    if not LOW <= n <= HIGH:
        raise ValueError('amount overflow')
    return n


def parse(s):
    if not NUMBER.fullmatch(s):
        raise ValueError('invalid amount')
    return checked(Decimal(s))


def groups(stream, settled):
    reader = csv.reader(stream, strict=True)
    header = ['id', 'amount', 'fee', 'net'] if settled else ['id', 'net']
    if next(reader, None) != header:
        raise ValueError('invalid header')
    previous = ''
    n = 1
    for key, rows in groupby(reader, itemgetter(0)):
        if not key or key < previous:
            side = 'settled' if settled else 'bank'
            raise ValueError(f'{side} record {n + 1}: id out of order')
        previous = key
        total = Decimal(0)
        for fields in rows:
            n += 1
            if len(fields) != len(header):
                raise ValueError('invalid fields')
            net = parse(fields[-1])
            if settled and parse(fields[1]) != checked(parse(fields[2]) + net):
                raise ValueError('amount does not equal fee + net')
            total = checked(total + net)
        yield key, total


def show(n):
    return f'{n:.2f}' if n else '0.00'


def merge(left, right, writer):
    counts = dict(matched=0, missing=0, unexpected=0, different=0)
    writer.writerow(['id', 'expected', 'actual', 'status'])
    a, b = next(left, None), next(right, None)
    while a or b:
        if not b or (a and a[0] < b[0]):
            writer.writerow([a[0], show(a[1]), '', 'missing'])
            counts['missing'] += 1
            a = next(left, None)
        elif not a or b[0] < a[0]:
            writer.writerow([b[0], '', show(b[1]), 'unexpected'])
            counts['unexpected'] += 1
            b = next(right, None)
        else:
            if a[1] == b[1]:
                counts['matched'] += 1
            else:
                writer.writerow([a[0], show(a[1]), show(b[1]), 'different'])
                counts['different'] += 1
            a, b = next(left, None), next(right, None)
    return counts


def main(settled, bank, path):
    dest = Path(path)
    temp = NamedTemporaryFile('w', encoding='utf-8', newline='', dir=dest.parent, delete=False)
    try:
        with (temp, open(settled, encoding='utf-8-sig', newline='') as a,
              open(bank, encoding='utf-8-sig', newline='') as b):
            counts = merge(groups(a, True), groups(b, False), csv.writer(temp, lineterminator='\n'))
        Path(temp.name).replace(dest)
    except (OSError, ValueError, csv.Error) as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(json.dumps(counts, separators=(',', ':')))
    return 3 if sum(counts.values()) != counts['matched'] else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
