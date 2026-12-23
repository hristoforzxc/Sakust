"""Python peer for the benchmark's valid ASCII input with two columns."""

from contextlib import closing
import csv
import os
from pathlib import Path
import sqlite3
import sys
import tempfile


def group(source, target):
    report = tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=target.parent, delete=False)
    pending = Path(report.name)
    try:
        with report, closing(sqlite3.connect('')) as db:
            db.execute("CREATE TABLE totals(seq INTEGER PRIMARY KEY, name TEXT UNIQUE, amount CHECK(typeof(amount)='integer'))")
            with source.open(encoding='utf-8-sig', newline='') as stream, db:
                rows = csv.reader(stream, strict=True)
                if next(rows) != ['group', 'amount']:
                    raise ValueError('invalid header')
                db.execute('BEGIN IMMEDIATE')
                sql = 'INSERT INTO totals VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET amount=amount+excluded.amount'
                for seq, (name, delta) in enumerate(rows, 2):
                    db.execute(sql, (seq, name, int(delta)))
            writer = csv.writer(report, lineterminator='\n')
            writer.writerow(['group', 'amount'])
            after = 0
            while True:
                page = db.execute('SELECT seq,name,amount FROM totals WHERE seq>? ORDER BY seq LIMIT 32',
                                  (after,)).fetchall()
                if not page:
                    break
                for after, name, amount in page:
                    writer.writerow((name, amount))
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == '__main__':
    group(Path(sys.argv[1]), Path(sys.argv[2]))
