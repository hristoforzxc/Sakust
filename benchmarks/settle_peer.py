"""Streaming Decimal implementation for the controlled settlement workloads."""

import csv
from decimal import Decimal, ROUND_HALF_EVEN
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile


AMOUNT = re.compile(r'[+-]?[0-9]+(?:\.[0-9]{1,2})?')
LOW = Decimal('-92233720368547758.08')
HIGH = Decimal('92233720368547758.07')
CENT = Decimal('0.01')


def show(value):
    return format(value, '.2f') if value else '0.00'


def main(source, dest, rate):
    if not 0 <= int(rate) <= 10000:
        return 2
    factor = Decimal(rate) / 10000
    rows = 0
    gross = fees = paid = Decimal(0)
    temp = NamedTemporaryFile('w', encoding='utf-8', newline='', dir=Path(dest).parent, delete=False)
    try:
        with temp, open(source, encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream, strict=True)
            if next(reader) != ['id', 'amount']:
                raise ValueError('expected CSV header: id,amount')
            writer = csv.writer(temp, lineterminator='\n')
            writer.writerow(['id', 'amount', 'fee', 'net'])
            for key, literal in reader:
                if not key or not AMOUNT.fullmatch(literal):
                    print(f'record {rows + 2}: invalid amount', file=sys.stderr)
                    return 1
                amount = Decimal(literal)
                fee = (amount * factor).quantize(CENT, rounding=ROUND_HALF_EVEN)
                net = amount - fee
                gross += amount
                fees += fee
                paid += net
                if not (LOW <= amount <= HIGH and LOW <= gross <= HIGH and LOW <= fees <= HIGH and LOW <= paid <= HIGH):
                    raise ValueError('amount overflow')
                writer.writerow([key, show(amount), show(fee), show(net)])
                rows += 1
        Path(temp.name).replace(dest)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(json.dumps(dict(rows=rows, amount=show(gross), fee=show(fees), net=show(paid)), separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
