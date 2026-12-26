"""Apply a replayable event file and atomically store the new unread counters."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import struct
import sys

# The generated module and its native library live beside one another.
sys.path.insert(0, str(Path(__file__).resolve().parent / 'build'))
import sync


BLOCK = 1024 * 1024  # 65,536 complete events


def apply_file(database: Path, source: Path, chats: int, *, contiguous=True) -> bytes:
    if not 1 <= chats <= 32768:
        raise ValueError('expected 1..32768 chats')
    if database.exists() and database.samefile(source):
        raise ValueError('input and database must be separate files')
    with source.open('rb') as events, closing(sqlite3.connect(database)) as db, db:
        # Serialize read/modify/write. Readers see a complete old or new BLOB.
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS chat_sync ('
                   'id INTEGER PRIMARY KEY CHECK(id=1), snapshot BLOB NOT NULL)')
        row = db.execute('SELECT snapshot FROM chat_sync WHERE id=1').fetchone()
        snapshot = bytes(8 * chats) if row is None else row[0]
        if not isinstance(snapshot, bytes):
            raise ValueError('expected a binary snapshot')
        block = events.read(BLOCK)
        start = 0
        while True:
            # Also validate a saved snapshot when the input file is empty.
            try:
                snapshot = sync.apply_batch(snapshot, block, chats, contiguous)
            except sync.SakustError as error:
                raise ValueError(f'block at byte {start}: {error}') from error
            if len(block) < BLOCK:
                break
            start += len(block)
            block = events.read(BLOCK)
            if not block:
                break
        db.execute('INSERT INTO chat_sync(id, snapshot) VALUES(1, ?) '
                   'ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot', (snapshot,))
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('events', type=Path)
    parser.add_argument('chats', type=int)
    parser.add_argument('--allow-gaps', action='store_true', help='for increasing global sequence numbers')
    args = parser.parse_args()
    try:
        result = apply_file(args.database, args.events, args.chats, contiguous=not args.allow_gaps)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'sync: {error}\n')
    total = sum(count for _, count in struct.iter_unpack('<II', result))
    print(json.dumps({'chats': args.chats, 'unread': total, 'first': sync.unread(result, 0)}))


if __name__ == '__main__':
    main()
