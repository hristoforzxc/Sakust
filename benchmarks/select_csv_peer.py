"""Stream the column selection fixtures through Python's csv reader and writer."""

import csv
from operator import itemgetter
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


def project(src, dest, columns):
    if not all(columns) or len(set(columns)) != len(columns):
        raise ValueError('expected unique nonempty column names')
    temp = NamedTemporaryFile('w', encoding='utf-8', newline='', dir=dest.parent, delete=False)
    try:
        with temp, open(src, encoding='utf-8-sig', newline='') as source:
            rows = csv.reader(source, strict=True)
            header = next(rows, [])
            if not header or not all(header) or len(set(header)) != len(header):
                raise ValueError('invalid header')
            width = len(header)
            indices = [header.index(name) for name in columns]
            select = itemgetter(*indices)
            writer = csv.writer(temp, lineterminator='\n')
            writer.writerow(columns)
            count = 0
            for count, row in enumerate(rows, 1):
                if len(row) != width:
                    noun = 'field' if width == 1 else 'fields'
                    raise ValueError(f'record {count+1}: expected {width} {noun}, got {len(row)}')
                values = select(row)
                writer.writerow(values if len(indices) > 1 else (values,))
        Path(temp.name).replace(dest)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return count


def main(args):
    if len(args) < 3:
        print('usage: select_csv_peer.py INPUT OUTPUT COLUMN [COLUMN ...]', file=sys.stderr)
        return 2
    src, dest, *columns = args
    try:
        count = project(src, Path(dest), columns)
    except (OSError, ValueError, csv.Error) as error:
        sys.stderr.buffer.write((str(error) + '\n').encode())
        return 1
    sys.stdout.buffer.write(b'{"rows":%d,"columns":%d}\n' % (count, len(columns)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
