"""An independent database and JSONL oracle for the Inbox v1 archive protocol."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from history_scan import digest
from inbox_import import expected


SCHEMA = '''
    PRAGMA foreign_keys=ON;
    CREATE TABLE chats(id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, title TEXT NOT NULL);
    CREATE TABLE messages(
        seq INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, chat TEXT NOT NULL REFERENCES chats(key),
        who TEXT NOT NULL, body TEXT NOT NULL, stamp INTEGER NOT NULL,
        mine INTEGER NOT NULL CHECK(mine IN (0,1)),
        unread INTEGER NOT NULL CHECK(unread IN (0,1) AND mine + unread <= 1));
    CREATE INDEX history ON messages(chat,seq);
    CREATE INDEX unread_messages ON messages(chat,seq) WHERE unread=1;
    PRAGMA application_id=1396785737;
    PRAGMA user_version=1;
'''


def chat_row(c):
    return (c + 1, f'tg_chat_{10000+c}', f'Беседа {c}')


def message_row(c, i, per_chat):
    key, chat, author, text, stamp, mine, _ = expected(c, i)
    unread = int(not mine and i % 5 in (0, 2))
    # Cover escaping and string lengths that cross the file window boundary.
    if i % 97 == 0:
        text += '«Пример»\t"quoted" \\ ✓'
    if i % 997 == 0:
        text += '猫' * 2499
    return (c * per_chat + i, key, chat, author, text, stamp, mine, unread)


def chat_record(row):
    return dict(kind='chat', key=row[1], title=row[2])


def message_record(row):
    return dict(kind='message', key=row[1], chat=row[2], who=row[3], text=row[4], at=row[5],
                mine=bool(row[6]), unread=bool(row[7]))


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def rows(per_chat, chats, *, unread=True, make_row=message_row):
    for c in range(chats):
        for i in range(1, per_chat + 1):
            row = make_row(c, i, per_chat)
            yield row if unread else (*row[:-1], 0)


def generate(path, per_chat, chats):
    # The reference is generated without either native executable. The logical
    # DB fingerprint includes primary keys, order and integer storage classes.
    db_hash = sha256()
    with path.open('wb') as f:
        for c in range(chats):
            row = chat_row(c)
            f.write(encoded(chat_record(row)))
            db_hash.update(encoded(row))
        for row in rows(per_chat, chats):
            f.write(encoded(message_record(row)))
            db_hash.update(encoded(row))
    return dict(rows=per_chat * chats, chats=chats, records=chats * (per_chat + 1),
                bytes=path.stat().st_size, sha256=digest(path), logical_db_sha256=db_hash.hexdigest())


def database(path, per_chat, chats, *, make_row=message_row):
    if path.exists():
        raise ValueError('database must be new')
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.executemany('INSERT INTO chats VALUES(?,?,?)', (chat_row(c) for c in range(chats)))
        db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)', rows(per_chat, chats, make_row=make_row))
        db.commit()


def inspect_indexes(db):
    """Require the lookup paths used by history, read receipts and conflict checks."""
    for table in ('chats', 'messages'):
        indexes = {name: (unique, origin, partial) for _, name, unique, origin, partial in
                   db.execute(f'PRAGMA index_list({table})')}
        if table == 'messages':
            message_indexes = indexes
        keys = [name for name, flags in indexes.items() if flags == (1, 'u', 0)]
        if not any([r[2] for r in db.execute('SELECT * FROM pragma_index_info(?)', (name,))] == ['key']
                   for name in keys):
            raise ValueError(f'missing unique {table} key')
    links = [(r[2], r[3], r[4]) for r in db.execute('PRAGMA foreign_key_list(messages)')]
    if links != [('chats', 'chat', 'key')]:
        raise ValueError('missing message-to-chat foreign key')
    for name, partial in [('history', 0), ('unread_messages', 1)]:
        if message_indexes.get(name) != (0, 'c', partial):
            raise ValueError(f'missing or invalid {name} index')
        columns = [(col, desc, coll) for _, _, col, desc, coll, key in db.execute(f'PRAGMA index_xinfo({name})') if key]
        if columns != [('chat', 0, 'BINARY'), ('seq', 0, 'BINARY')]:
            raise ValueError(f'wrong columns in {name} index')
        if partial:
            sql, = db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (name,)).fetchone()
            if ''.join(sql.lower().split()) != 'createindexunread_messagesonmessages(chat,seq)whereunread=1':
                raise ValueError('wrong unread_messages filter')


def inspect_db(path, per_chat, chats, *, unread=True, make_row=message_row):
    # Never count this verification as part of the timed operation. Rows are
    # streamed, including the final row, with no sample or LIMIT clause.
    logical = sha256()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        if (db.execute('PRAGMA application_id').fetchone() != (1396785737,) or
                db.execute('PRAGMA user_version').fetchone() != (1,) or
                db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or
                db.execute('PRAGMA foreign_key_check').fetchone() is not None):
            raise ValueError('database metadata, integrity or foreign keys')
        inspect_indexes(db)
        tables = [
            ('SELECT id,key,title FROM chats ORDER BY id', (chat_row(c) for c in range(chats))),
            ('SELECT seq,key,chat,who,body,stamp,mine,unread FROM messages ORDER BY seq',
             rows(per_chat, chats, unread=unread, make_row=make_row)),
        ]
        for sql, records in tables:
            for observed, want in zip(db.execute(sql), records, strict=True):
                if observed != want or any(type(a) is not type(b) for a, b in zip(observed, want, strict=True)):
                    raise ValueError(('wrong database row', sql, want[0]))
                logical.update(encoded(observed))
    return logical.hexdigest()


def preflight(exe, parent, *, atomic_schema=True):
    """Exercise failure and recovery on scratch data before collecting samples."""
    with TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp).resolve()
        db, path = folder / 'test.db', folder / 'sample.jsonl'
        def run(op, count=None):
            p = subprocess.run([exe, db, op, path], cwd=folder, capture_output=True, timeout=45)
            if count is None:
                if p.returncode == 0 or p.stdout or not p.stderr:
                    raise ValueError((exe, op, 'expected error', p.stdout))
            elif p.returncode or p.stderr or p.stdout != f'{count} records\n'.encode():
                raise ValueError((exe, op, count, p.stderr, p.stdout))

        first = chat_record(chat_row(0))
        a, b = (message_record(message_row(0, i, 2)) for i in (1, 2))
        docs = [first, a, b]
        def archive(records):
            path.write_bytes(b''.join(map(encoded, records)))

        # A late failure on the first import must leave no application
        # state. Older controls committed an empty schema separately.
        archive([*docs, dict(b, text='conflicting duplicate')])
        run('import')
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
            meta = tuple(conn.execute('PRAGMA ' + p).fetchone()[0] for p in ('application_id', 'user_version'))
            if atomic_schema:
                if meta != (0, 0) or conn.execute('SELECT * FROM sqlite_master').fetchone():
                    raise ValueError('failed import left a new schema or application metadata')
            elif (meta != (1396785737, 1) or conn.execute('SELECT * FROM chats').fetchone() or
                  conn.execute('SELECT * FROM messages').fetchone()):
                raise ValueError('historical control left application data or unexpected schema')
        archive([*docs, first, b])
        run('import', 5)
        inspect_db(db, 2, 1)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute('UPDATE messages SET unread=0 WHERE seq=2')
            conn.commit()
        initial = digest(db)
        for records in (docs, [first, b, a, b], [first, dict(reversed(list(a.items()))), b]):
            archive(records)
            run('import', len(records))
            if digest(db) != initial:
                raise ValueError('replay changed the database or restored an old read marker')
        new = message_record(message_row(0, 3, 3))
        for last in (dict(a, text='different'), dict(first, title='different'),
                     dict(new, key='extra', chat='absent'), dict(b, mine=True, unread=True),
                     dict(a, at=-1), dict(b, text='a\0b'), dict(b, text='x' * 8193)):
            archive([*docs, new, last])
            run('import')
            if digest(db) != initial:
                raise ValueError('failed import left a partial transaction')
        for bad in (b'{', b'{"kind":"chat","kind":"chat","key":"x","title":"two"}', b'\xff', b' ' * 65537):
            archive([*docs, new])
            with path.open('ab') as f:
                f.write(bad + b'\n')
            run('import')
            if digest(db) != initial:
                raise ValueError('malformed tail left a partial transaction')
        archive([])
        run('import')
        run('export')
        if path.read_bytes() or digest(db) != initial:
            raise ValueError('overwrote existing archive or changed database')
        path.unlink()
        run('export', 3)
        if path.read_bytes() != b''.join(map(encoded, (first, a, dict(b, unread=False)))):
            raise ValueError('wrong archive after rollback and local read')
