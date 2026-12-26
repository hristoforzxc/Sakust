"""Exercise Telegram Desktop import, idempotent replay, backup and restoration on synthetic data."""

from argparse import ArgumentParser
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from process_sample import sample

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.compiler import build_executable, compile_source_file


def expected(chat, i):
    key = f'tg_chat_{10000 + chat}'
    mine = i % 3 == 1
    label = 'Анна' if mine else 'Илья'
    text = f'Список к встрече №{i} 👋\n' + 'Check the address and time. ' * (1 + i % 5)
    return (f'{key}_{i}', key, label, text, 1000 * (1700000000 + i), int(mine), 0)


def generate(path, rows, chats):
    def encode(v):
        return json.dumps(v, ensure_ascii=False, separators=(',', ':')).encode()

    with path.open('wb') as f:
        f.write(b'{"chats":{"list":[')
        for chat in range(chats):
            if chat:
                f.write(b',')
            # Put both the peer and owner IDs after their messages. Include a
            # service action per chat and a formatted fragment per message.
            f.write(b'{"messages":[{"type":"service","id":-1}')
            for i in range(1, rows + 1):
                _, _, who, text, stamp, mine, _ = expected(chat, i)
                row = {'id': i, 'type': 'message', 'date_unixtime': str(stamp // 1000), 'from': who,
                       'from_id': 'user72' if mine else 'user33',
                       'text': [text[:4], {'type': 'bold', 'text': text[4:]}],
                       'text_entities': [{'type': 'plain', 'text': text}]}
                f.write(b',\n' + encode(row))
            f.write(b'],"type":"private_group","id":' + encode(chat + 10000) +
                    b',"name":' + encode('Беседа ' + str(chat)) + b'}')
        f.write(b']},"personal_information":{"user_id":72}}')


def verify(db, rows, chats):
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as con:
        if con.execute('PRAGMA integrity_check').fetchone() != ('ok',) or con.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('database integrity')
        if con.execute('SELECT count(*) FROM chats').fetchone()[0] != chats:
            raise ValueError('chat count')
        query = con.execute('SELECT key,chat,who,body,stamp,mine,unread FROM messages ORDER BY seq')
        for chat in range(chats):
            for i in range(1, rows + 1):
                if query.fetchone() != expected(chat, i):
                    raise ValueError(('wrong message', chat, i))
        if query.fetchone() is not None:
            raise ValueError('duplicate messages')


def exercise(exe, root, rows, chats):
    source, db = root / 'result.json', root / 'inbox.db'
    archive, restored = root / 'backup.jsonl', root / 'copy.db'
    generate(source, rows, chats)
    total = rows * chats
    report = dict(messages=total, chats=chats, input_bytes=source.stat().st_size)
    for key in ('import', 'replay'):
        want = f'{chats} chats, {total} messages, {chats} skipped\n'.encode()
        report[key] = asdict(sample([exe, db, 'import-telegram', source], want, timeout=600))
        verify(db, rows, chats)
    want = f'{total + chats} records\n'.encode()
    report['backup'] = asdict(sample([exe, db, 'export', archive], want, timeout=600))
    report['restore'] = asdict(sample([exe, restored, 'import', archive], want, timeout=600))
    verify(restored, rows, chats)
    with archive.open('rb') as f:
        digest = sha256()
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    report['backup_sha256'] = digest.hexdigest()
    return report


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--per-chat', type=int, default=10000)
    parser.add_argument('--chats', type=int, default=10)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.per_chat < 1 or args.chats < 1:
        parser.error('expected positive counts')
    with TemporaryDirectory(prefix='sakust-inbox-') as folder:
        root = Path(folder).resolve()
        exe = build_executable(compile_source_file(ROOT / 'examples/inbox'), root / 'inbox.exe')
        data = exercise(exe, root, args.per_chat, args.chats)
        result = json.dumps(data, indent=2)
        print(result)
        if args.output:
            args.output.write_text(result + '\n', encoding='utf-8', newline='\n')
