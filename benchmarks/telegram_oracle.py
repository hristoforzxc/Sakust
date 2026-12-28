"""Telegram Desktop fixtures. Derive every expected SQLite row before timing."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from history_scan import digest
from inbox_oracle import chat_row, encoded, inspect_db, message_row


PROFILES = ('mixed', 'short', 'long')
SHORT = ('Привет! Как ты?', 'Alles gut', '明日会いましょう 📅', 'OK!', 'я уже тут', 'Угу', '1/2')
LONG = 'Важное\n"«text»\\•\t' * 220


def row_factory(profile):
    if profile not in PROFILES:
        raise ValueError(f'unknown Telegram profile {profile}')
    if profile == 'mixed':
        return message_row

    def make_row(c, i, per_chat):
        row = message_row(c, i, per_chat)
        if profile == 'short':
            text = SHORT[i % len(SHORT)] + str(i)
        elif i % 8 == 3:
            text = LONG + str(i)
        else:
            return row
        return (*row[:4], text, *row[5:])

    return make_row


def message(c, i, row):
    _, _, _, who, text, stamp, mine, _ = row
    item = dict(id=i, type='message', date_unixtime=str(stamp // 1000),
                **{'from': who}, from_id='user72' if mine else 'user33',
                text=[text[:4], {'type': 'bold', 'text': text[4:]}],
                text_entities=[{'type': 'plain', 'text': text}])
    mode = (i + c) % 5
    if mode == 1:
        item['text'] = text
    elif mode == 2:
        del item['text']
    elif mode == 3:
        item['date_unixtime'] = stamp // 1000
    elif mode == 4:
        item = dict(reversed(list(item.items())))
        item['id'] = str(i)
    return item


def generate(path, per_chat, chats, profile='mixed'):
    make_row = row_factory(profile)
    # Metadata deliberately follows all rows that depend on it. Two digests
    # distinguish a fresh import from local unread flags preserved on replay.
    fresh, replay = sha256(), sha256()
    for c in range(chats):
        row = encoded(chat_row(c))
        fresh.update(row)
        replay.update(row)
    with path.open('wb') as f:
        f.write(b'{"chats":{"list":[')
        for c in range(chats):
            if c:
                f.write(b',')
            f.write(b'{"messages":[{"type":"service","id":-1}')
            for i in range(1, per_chat + 1):
                row = make_row(c, i, per_chat)
                replay.update(encoded(row))
                fresh.update(encoded((*row[:-1], 0)))
                f.write(b',\n' + encoded(message(c, i, row))[:-1])
            f.write(b'],"type":"private_group","id":' + str(10000 + c).encode() +
                    b',"name":' + encoded(chat_row(c)[2])[:-1] + b'}')
        f.write(b']},"personal_information":{"user_id":72}}')
    info = dict(profile=profile, rows=per_chat * chats, chats=chats, skipped=chats, bytes=path.stat().st_size,
                sha256=digest(path))
    return {key: dict(**info, output_sha256=h.hexdigest(), local_unread=key == 'replay')
            for key, h in [('import', fresh), ('replay', replay)]}


def preflight(exe, op, parent):
    """Reject a bad tail or conflict without committing even the new schema."""
    with TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp).resolve()
        db, path = folder / 'test.db', folder / 'тест #1.json'
        generate(path, 5, 2)
        raw = path.read_bytes()

        def check(data, *, accept=False):
            path.write_bytes(data)
            p = subprocess.run([exe, db, op, path], cwd=folder, capture_output=True, timeout=45)
            if path.read_bytes() != data:
                raise ValueError('modified JSON')
            if accept:
                if p.returncode or p.stderr or p.stdout != b'2 chats, 10 messages, 2 skipped\n':
                    raise ValueError((exe, op, 'expected ten messages', p.stderr, p.stdout))
            elif not p.returncode or p.stdout or not p.stderr:
                raise ValueError((exe, op, 'expected error', p.stdout, p.stderr))

        check(raw + b'!')
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
            meta = tuple(conn.execute('PRAGMA ' + p).fetchone()[0] for p in ('application_id', 'user_version'))
            if meta != (0, 0) or conn.execute('SELECT * FROM sqlite_master').fetchone():
                raise ValueError('invalid first archive created a schema')
        check(raw, accept=True)
        inspect_db(db, 5, 2, unread=False)
        with closing(sqlite3.connect(db)) as conn:
            if conn.execute('PRAGMA page_size').fetchone() != (8192,):
                raise ValueError('unexpected page size for a new Telegram import')
            conn.execute('UPDATE messages SET unread=1 WHERE seq=2')
            conn.commit()
        initial = digest(db)
        check(raw, accept=True)
        if digest(db) != initial:
            raise ValueError('replay modified the local database')
        # Give the fallback text a different value to check priority even
        # when the lower-priority key occurs earlier in the document.
        doc = json.loads(raw)
        doc['chats']['list'][0]['messages'][4]['text_entities'][0]['text'] = 'ignored'
        check(encoded(doc), accept=True)
        if digest(db) != initial:
            raise ValueError('text priority changed')
        check(raw[:-1])
        for key, value in (('id', '05'), ('text', 'changed'), ('date_unixtime', -1),
                           ('text', 'a\0b'), ('text', 'x' * 8193), ('from', 'changed')):
            doc = json.loads(raw)
            doc['chats']['list'][-1]['messages'][-1][key] = value
            check(encoded(doc))
            if digest(db) != initial:
                raise ValueError(('failed replay leaked updates', key))
        for old, new in [(b'"user_id":72', b'"user_id":33'), (encoded('Беседа 1')[:-1], b'"changed"')]:
            check(raw.replace(old, new))
            if digest(db) != initial:
                raise ValueError('late metadata changed the database')
