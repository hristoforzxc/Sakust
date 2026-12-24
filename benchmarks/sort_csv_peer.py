"""Stable sort for the three-column benchmark, in memory or using temporary SQLite."""

from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile


def records(reader, width):
    for n, row in enumerate(reader, 2):
        if len(row) != width:
            raise ValueError(f'record {n}: expected {width} fields, got {len(row)}')
        yield row


def external(rows, index, writer):
    with closing(sqlite3.connect('')) as db:
        db.execute('CREATE TABLE records(k TEXT COLLATE BINARY, seq INTEGER, body TEXT, PRIMARY KEY(k,seq)) WITHOUT ROWID')
        db.execute('BEGIN IMMEDIATE')
        # Fixtures have exactly three fields; let csv.writer serialize the row
        # into a reusable buffer to store it in the same format as Sakust.
        from io import StringIO
        buf = StringIO(newline='')
        encode = csv.writer(buf, lineterminator='\n')
        largest = 1
        for n, row in enumerate(rows, 2):
            buf.seek(0)
            buf.truncate()
            encode.writerow(row)
            body = buf.getvalue()[:-1]
            k = row[index]
            largest = max(largest, len(k.encode()) + len(body.encode()))
            db.execute('INSERT INTO records VALUES(?,?,?)', (k, n, body))
        db.commit()
        limit = min(64, 262144 // largest)
        sql = 'SELECT k,seq,body FROM records WHERE (k,seq)>(?,?) ORDER BY k,seq LIMIT ?'
        key, seq, count = '', 0, 0
        while True:
            page = db.execute(sql, (key, seq, limit)).fetchall()
            for key, seq, body in page:
                writer.write(body + '\n')
            count += len(page)
            if len(page) < limit:
                return count


def main(mode, src, dest, column):
    temp = NamedTemporaryFile('w', encoding='utf-8', newline='', dir=Path(dest).parent, delete=False)
    try:
        with temp, open(src, encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader)
            if not all(header) or len(set(header)) != len(header):
                raise ValueError('invalid header')
            index = header.index(column)
            output = csv.writer(temp, lineterminator='\n')
            output.writerow(header)
            rows = records(reader, len(header))
            if mode == 'memory':
                ordered = sorted(rows, key=lambda row: row[index])
                output.writerows(ordered)
                count = len(ordered)
            elif mode == 'sqlite':
                count = external(rows, index, temp)
            else:
                raise ValueError('expected sqlite or memory')
        Path(temp.name).replace(dest)
    except (OSError, ValueError, sqlite3.Error, csv.Error) as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(json.dumps({'rows': count}, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
