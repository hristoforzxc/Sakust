"""Use the same native Inbox binary for HTTP requests and command-line backups."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from urllib.parse import urlencode

from sakust.compiler import build_executable, compile_source_file
from tools.local_server import running


APP = Path(__file__).resolve().parents[1] / 'examples/inbox'
SAMPLE = APP / 'sample.jsonl'
TELEGRAM = APP / 'telegram-example.json'
CHAT = {'kind': 'chat', 'key': 'a', 'title': 'Заметки 📬'}
MESSAGE = {'kind': 'message', 'key': 'm1', 'chat': 'a', 'who': 'Аня', 'text': 'Чай?\nВ 10:30.',
           'at': 4123, 'mine': False, 'unread': True}


def lines(*records):
    return b''.join((json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n').encode() for r in records)


def fetch(url, path, body=None, method=None, **headers):
    client = HTTPConnection(url.removeprefix('http://'), timeout=15)
    if body is not None:
        headers.setdefault('Content-Type', 'application/x-ndjson')
        headers.setdefault('X-Inbox', '1')
        if isinstance(body, dict):
            body = lines(body)
    try:
        client.request(method or ('GET' if body is None else 'POST'), path, body=body, headers=headers)
        with client.getresponse() as response:
            data = response.read()
            media = response.getheader('Content-Type', '').split(';')[0]
            if media == 'application/json' and method != 'HEAD':
                data = json.loads(data)
            return response.status, data, media
    finally:
        client.close()


class InboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust inbox ')
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = build_executable(compile_source_file(APP), Path(tmp.name) / 'inbox.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='inbox data ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / 'Беседы 1.db'
        self.backup = self.folder / 'Копия 📬.jsonl'

    def run_app(self, *args, code=0):
        p = subprocess.run([self.exe, self.db, *args], cwd=self.folder, capture_output=True,
                           timeout=35, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertEqual(bool(p.stderr), code != 0, p.stderr)
        if code:
            self.assertFalse(p.stdout)
        return p.stderr if code else p.stdout

    def api(self, count):
        return running(self.exe, self.db, '0', str(count), cwd=self.folder)

    def test_telegram_single_chat_formatted_fragments_and_explicit_owner(self):
        source = self.folder / 'Тестовый экспорт.json'
        text = 'Встреча 📎\nу {дома} "А", [1]'
        first = {'id': 7, 'type': 'message', 'from': 'Ира', 'from_id': 'user84',
                 'text': ['Встр', {'text': 'еча 📎', 'type': 'bold'}, '\nу {дома} ',
                          {'type': 'text_link', 'text': '"А"', 'href': 'https://example.invalid/'}, ', [1]'],
                 'text_entities': [{'text': 'duplicate', 'type': 'plain'}], 'date_unixtime': '1504234789'}
        second = {'id': 8, 'type': 'message', 'from': None, 'from_id': 'user42', 'date_unixtime': 1,
                  'text_entities': [{'type': 'italic', 'text': 'Я на месте'}]}
        data = {'messages': [{'id': 1, 'type': 'service'}, first, {'type': 'unsupported'},
                             dict(first, id=5, text='', photo='../../file-does-not-exist'), second,
                             {'type': 'message', 'rich_message': {'blocks': []}}],
                'name': 'Встречи', 'id': 84, 'type': 'personal_chat'}
        wire = b'\xef\xbb\xbf' + json.dumps(data, indent=2, ensure_ascii=False).encode()
        source.write_bytes(wire)
        for _ in range(2):
            self.assertEqual(self.run_app('import-telegram', source, '42'), b'1 chats, 2 messages, 4 skipped\n')
        self.assertEqual(source.read_bytes(), wire)
        self.run_app('export', self.backup)
        chat = {'kind': 'chat', 'key': 'tg_user_84', 'title': 'Встречи'}
        a = dict(MESSAGE, key='tg_user_84_7', chat=chat['key'], who='Ира', text=text, at=1504234789000, unread=False)
        b = dict(a, key='tg_user_84_8', who='user42', text='Я на месте', at=1000, mine=True)
        self.assertEqual(self.backup.read_bytes(), lines(chat, a, b))
        with self.api(2) as url:
            q = urlencode(dict(chat=chat['key'], before=0, unread=0, q='у {дома}'))
            self.assertEqual(fetch(url, '/api/messages?' + q)[1]['items'][0]['text'], text)
            self.assertEqual(fetch(url, '/api/archive?chat=' + chat['key'])[1], self.backup.read_bytes())

    def test_telegram_full_export_late_account_id_distinct_namespaces_and_left_chats(self):
        source = self.folder / 'result.json'
        msg = {'type': 'message', 'id': 1, 'date_unixtime': '0', 'text': 'ok', 'from_id': 'user6789'}
        row = {'id': 75, 'messages': [msg], 'name': None, 'type': 'private_group'}
        other = dict(row, type='public_supergroup', name='📌', messages=[dict(msg, from_id='channel75', author='Саша')])
        data = {'chats': {'about': 'archive', 'list': [row, other]},
                'contacts': {'list': [{'user_id': i, 'unknown': ['a', ['x', None]]} for i in range(1600)]},
                'left_chats': {'list': [dict(row, type='personal_chat', messages=[dict(msg, id=-1)])]},
                'personal_information': {'user_id': 6789}}
        source.write_bytes(lines(data))
        self.assertEqual(self.run_app('import-telegram', source), b'3 chats, 3 messages, 0 skipped\n')
        self.assertEqual(self.run_app('import-telegram', source, '6789'), b'3 chats, 3 messages, 0 skipped\n')
        self.assertIn(b'account ID', self.run_app('import-telegram', source, '777', code=1))
        self.run_app('export', self.backup)
        records = [json.loads(x) for x in self.backup.read_bytes().splitlines()]
        self.assertEqual([r['key'] for r in records], ['tg_chat_75', 'tg_channel_75', 'tg_user_75',
                                                      'tg_chat_75_1', 'tg_channel_75_1', 'tg_user_75_-1'])
        self.assertEqual([r['mine'] for r in records[3:]], [True, False, True])
        self.assertEqual([r['who'] for r in records[3:]], ['user6789', 'Саша', 'user6789'])
        self.assertEqual(records[0]['title'], 'Telegram 75')
        self.db = self.folder / 'restored.db'
        self.run_app('import', self.backup)
        copy = self.folder / 'copy.jsonl'
        self.run_app('export', copy)
        self.assertEqual(copy.read_bytes(), self.backup.read_bytes())

    def test_telegram_missing_owner_saved_messages_and_cli_contract(self):
        source = self.folder / 'result.json'
        for args in [(source, '0'), (source, '-1'), (source, '004'), (source, '34x'),
                     (self.backup,), (), (source, '42', 'more')]:
            self.run_app('import-telegram', *args, code=2)
        self.assertFalse(self.db.exists())
        message = dict(type='message', id=9, date_unixtime='9876', text='заметка', from_id='user42')
        source.write_bytes(lines(dict(type='saved_messages', id=42, messages=[message])))
        self.run_app('import-telegram', source)
        source.write_bytes(lines(dict(type='personal_chat', id=7, messages=[message])))
        self.run_app('import-telegram', source)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT title FROM chats ORDER BY id').fetchall(), [('Избранное',), ('Telegram 7',)])
            self.assertEqual(db.execute('SELECT mine FROM messages ORDER BY seq').fetchall(), [(1,), (0,)])

    def test_telegram_late_errors_and_conflicts_roll_back_every_row(self):
        path = self.folder / 'result.json'
        msg = dict(type='message', id=1, date_unixtime='343', text='test', from_id='user5')
        row = dict(type='personal_chat', id=84, name='Ира', messages=[msg])
        path.write_bytes(lines(row))
        self.run_app('import-telegram', path)
        other = dict(row, id=101, name='Новая беседа')
        wrong = [dict(row, name='Новое имя'), dict(row, messages=[dict(msg, text='changed')]),
                 dict(row, messages={}), dict(row, messages=[msg, msg], id=444),
                 dict(row, name='Я' * 91), dict(row, id=0), dict(row, id=1.2), dict(row, type='x')]
        for args in [dict(id=0), dict(date_unixtime='253402300800'), dict(date_unixtime=-1),
                     dict(text=['x', 7]), dict(text=[{'type': 'bold'}]), dict(text=None),
                     dict(text='x' * 8193), dict(type='???'), {'from': 14}]:
            wrong.append(dict(row, messages=[dict(msg, **args)]))
        cases = [lines({'chats': {'list': [other, bad]}}) for bad in wrong]
        cases += [b'', b'{}', b'[{}]', b'{"chats":{"list":[]}}', b'{"chats":{}}',
                  lines(other) + b'{}', lines(other)[:-3], lines(other)[:-2], lines(other)[:-2] + b',"bad":"\xff"}',
                  lines(other)[:-2] + b',"extra":{"a":1,"a":2}}', lines(dict(other, messages=[dict(msg, text='x' * 1048576)]))]
        for raw in cases:
            path.write_bytes(raw)
            with self.subTest(raw=raw[:200]):
                self.run_app('import-telegram', path, code=1)
                with closing(sqlite3.connect(self.db)) as db:
                    self.assertEqual(db.execute('SELECT key FROM chats').fetchall(), [('tg_user_84',)])
                    self.assertEqual(db.execute('SELECT key,body FROM messages').fetchall(), [('tg_user_84_1', 'test')])
                self.assertEqual(path.read_bytes(), raw)

    def test_browser_and_cli_accept_the_same_telegram_file_and_reject_a_bad_tail(self):
        data = TELEGRAM.read_bytes()
        original = json.loads(data)
        header = {'Content-Type': 'application/json', 'X-Inbox-Owner': '42'}
        expected = {'chats': 1, 'messages': 3, 'skipped': 1, 'first': 'tg_chat_718'}
        other = dict(original, id=719)
        changed = dict(original, messages=[dict(original['messages'][1], text='changed')])
        bad = [(data, {'X-Inbox': '0'}, 403), (data, {'Content-Type': 'application/x-ndjson'}, 415),
               (data, {'X-Inbox-Owner': '0042'}, 400), (data, {'X-Inbox-Owner': '7'}, 409),
               (lines(other)[:-2], {}, 400), (lines(other) + b'{}', {}, 400), (b'\xff', {}, 400),
               (lines({'chats': {'list': [other, changed]}}), {}, 409)]
        with self.api(len(bad) + 4) as url:
            for wire in [data, b'\xef\xbb\xbf' + data]:
                self.assertEqual(fetch(url, '/api/telegram', wire, **header), (200, expected, 'application/json'))
            for wire, overrides, status in bad:
                with self.subTest(wire=wire[:80], headers=overrides):
                    self.assertEqual(fetch(url, '/api/telegram', wire, **(header | overrides))[0], status)
            self.assertEqual([v['key'] for v in fetch(url, '/api/chats?after=0')[1]['items']], [expected['first']])
            saved = fetch(url, '/api/archive?chat=tg_chat_718')[1]
        self.db = self.folder / 'cli.db'
        self.run_app('import-telegram', TELEGRAM, '42')
        self.run_app('export', self.backup)
        self.assertEqual(self.backup.read_bytes(), saved)
        self.assertEqual([json.loads(v)['mine'] for v in saved.splitlines()[1:]], [False, True, False])

    def test_telegram_rollback_includes_new_schema_after_thousands_of_valid_messages(self):
        data = json.loads(TELEGRAM.read_bytes())
        msg = data['messages'][1]
        data['messages'] = [dict(msg, id=i + 1) for i in range(4096)]
        path = self.folder / 'result.json'
        path.write_bytes(lines(data) + b'x')
        self.assertIn(b'trailing input', self.run_app('import-telegram', path, code=1))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('PRAGMA application_id').fetchone(), (0,))
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT * FROM sqlite_master').fetchall(), [])
        path.write_bytes(lines(data))
        self.assertEqual(self.run_app('import-telegram', path), b'1 chats, 4096 messages, 0 skipped\n')

    def test_assets_are_embedded_and_head_has_no_body(self):
        with self.api(7) as url:
            for path, media in [('/', 'text/html'), ('/inbox.css', 'text/css'), ('/inbox.js', 'text/javascript'),
                                ('/mark.svg', 'image/svg+xml'), ('/sample.jsonl', 'application/x-ndjson')]:
                status, body, actual = fetch(url, path)
                self.assertEqual((status, actual), (200, media))
                self.assertTrue(body.decode())
                if path == '/sample.jsonl':
                    self.assertEqual(body, SAMPLE.read_bytes().replace(b'\r\n', b'\n'))
            self.assertEqual(fetch(url, '/', method='HEAD'), (200, b'', 'text/html'))
            self.assertEqual(fetch(url, '/other')[0], 404)

    def test_export_does_not_create_or_overwrite_a_database_or_existing_backup(self):
        self.run_app('export', self.backup, code=1)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.run_app('import', SAMPLE), b'22 records\n')
        before = self.db.read_bytes()
        for suffix in ('', '-wal', '-shm', '-journal'):
            self.run_app('export', str(self.db) + suffix, code=2)
        self.assertEqual(self.run_app('export', self.backup), b'22 records\n')
        self.assertEqual(self.backup.read_bytes(), SAMPLE.read_bytes().replace(b'\r\n', b'\n'))
        self.backup.write_bytes(b'keep this backup')
        self.run_app('export', self.backup, code=1)
        self.assertEqual(self.backup.read_bytes(), b'keep this backup')
        self.assertEqual(self.db.read_bytes(), before)
        self.assertCountEqual(self.folder.iterdir(), [self.db, self.backup])

    def test_unrelated_database_is_untouched(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('create table unrelated(x)')
        before = self.db.read_bytes()
        self.run_app('import', SAMPLE, code=1)
        self.run_app('import-telegram', TELEGRAM, code=1)
        self.run_app('export', self.backup, code=1)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertFalse(self.backup.exists())

    def test_cli_and_browser_roll_back_a_whole_batch_on_failure(self):
        seed = lines(CHAT, MESSAGE)
        tails = [(lines(dict(MESSAGE, text='изменено')), 409), (lines(dict(MESSAGE, chat='absent', key='m2')), 409),
                 (lines(dict(MESSAGE, mine=True)), 400), (lines(dict(CHAT, key='!')), 400),
                 (b'{"kind": "chat"', 400), (b'\xff', 400), (b'\n', 400), (b'x' * 65537, 400),
                 (lines(dict(MESSAGE, text='😊' * 2049)), 400), (lines(dict(MESSAGE, at=253402300800000)), 400)]
        for tail, _ in tails:
            self.backup.write_bytes(seed + tail)
            self.assertIn(b'line 3:', self.run_app('import', self.backup, code=1))
        with self.api(len(tails) + 1) as url:
            for tail, status in tails:
                self.assertEqual(fetch(url, '/api/records', seed + tail)[0], status, tail[:64])
            self.assertEqual(fetch(url, '/api/chats?after=0')[:2], (200, {'items': [], 'more': False}))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone(), (0,))

    def test_first_archive_duplicates_and_conflicts_keep_the_initial_read_state(self):
        other = dict(MESSAGE, key='m2', text='Добавлено')
        same = dict(MESSAGE, unread=False)
        for bad in (dict(same, who='Игорь'), dict(same, text='изменено'), dict(same, at=99),
                    dict(same, mine=True), dict(same, chat='b'), dict(other, chat='absent')):
            self.backup.write_bytes(lines(CHAT, dict(CHAT, key='b'), MESSAGE, same, bad))
            self.assertIn(b'line 5: conflicting key or missing chat', self.run_app('import', self.backup, code=1))
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone(), (0,))
                self.assertEqual(db.execute('SELECT count(*) FROM chats').fetchone(), (0,))
        self.backup.write_bytes(lines(CHAT, MESSAGE, same, other, MESSAGE))
        for _ in range(2):
            self.assertEqual(self.run_app('import', self.backup), b'5 records\n')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT key,unread FROM messages ORDER BY seq').fetchall(),
                             [('m1', 1), ('m2', 1)])

    def test_failed_trigger_never_retries_a_write_outside_the_transaction(self):
        self.backup.write_bytes(lines(CHAT))
        self.run_app('import', self.backup)
        self.backup.write_bytes(lines(MESSAGE, dict(MESSAGE, key='m2'), dict(MESSAGE, key='m3')))
        with closing(sqlite3.connect(self.db)) as db:
            for mode in ('ROLLBACK', 'FAIL', 'ABORT'):
                with self.subTest(mode=mode):
                    db.execute(f"""CREATE TRIGGER cancel AFTER INSERT ON messages
                        WHEN NEW.key='m2' AND EXISTS (SELECT 1 FROM messages WHERE key='m1')
                        BEGIN SELECT RAISE({mode},'reject'); END""")
                    db.commit()
                    self.assertIn(b'line 2:', self.run_app('import', self.backup, code=1))
                    self.assertEqual(db.execute('SELECT key FROM messages').fetchall(), [])
                    self.assertEqual(db.execute('SELECT key FROM chats').fetchall(), [('a',)])
                    db.execute('DROP TRIGGER cancel')
                    db.commit()
        self.assertEqual(self.run_app('import', self.backup), b'3 records\n')

    def test_first_telegram_merge_rejects_conflicting_keys_and_rolls_back(self):
        msg = dict(type='message', id=7, date_unixtime='343', text='история', from_id='user5')
        row = dict(type='personal_chat', id=84, name='Ира', messages=[msg, dict(msg, text='other')])
        path = self.folder / 'telegram.json'
        path.write_bytes(lines(row))
        self.assertIn(b'conflicting Telegram record', self.run_app('import-telegram', path, code=1))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sqlite_master').fetchone(), (0,))
        path.write_bytes(lines(dict(row, messages=[msg])))
        self.run_app('import-telegram', path)
        path.write_bytes(lines(dict(row, messages=[msg, dict(msg, id=8)])))
        self.run_app('import-telegram', path)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT key FROM messages ORDER BY seq').fetchall(),
                             [('tg_user_84_7',), ('tg_user_84_8',)])

    def test_ordered_replay_switches_to_key_lookup_before_first_change(self):
        batch = [dict(MESSAGE, key=f'm{i}', at=1000+i, text=f'hello {i}') for i in range(101)]
        self.backup.write_bytes(lines(CHAT, *batch))
        self.run_app('import', self.backup)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('UPDATE messages SET unread=0 WHERE seq<=98')
            db.commit()
        new = dict(MESSAGE, key='tail')
        for change in [dict(at=1), dict(who='Elena'), dict(text='edit'), dict(chat='other'),
                       dict(mine=True, unread=False)]:
            self.backup.write_bytes(lines(CHAT, *batch[:-1], dict(batch[-1], **change)))
            self.assertIn(b'line 102:', self.run_app('import', self.backup, code=1))
        self.backup.write_bytes(lines(CHAT, *batch, new, dict(batch[0], text='late conflict')))
        self.assertIn(b'line 104:', self.run_app('import', self.backup, code=1))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT count(*),sum(unread) FROM messages').fetchone(), (101, 3))
        self.backup.write_bytes(lines(*batch[:79], new, *reversed(batch[79:]), new, batch[0]))
        self.run_app('import', self.backup)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT count(*),sum(unread) FROM messages').fetchone(), (102, 4))
            self.assertEqual(db.execute('SELECT key FROM messages ORDER BY seq DESC LIMIT 1').fetchone(), ('tail',))

    def test_read_marker_only_advances_until_the_seen_message_and_survives_replay(self):
        other = dict(MESSAGE, key='m2', text='Принесу хлеб')
        path = '/api/messages?chat=a&before=0&unread=1&q='
        with self.api(10) as url:
            self.assertEqual(fetch(url, '/api/records', lines(CHAT, MESSAGE).replace(b'\n', b'\r\n'))[0], 200)
            seq = fetch(url, path)[1]['items'][0]['seq']
            self.assertEqual(fetch(url, '/api/records', other)[0], 200)
            self.assertEqual(fetch(url, '/api/read', {'chat': 'wrong', 'through': seq})[0], 400)
            self.assertEqual(fetch(url, '/api/read', {'chat': 'a', 'through': seq})[0], 200)
            self.assertEqual(fetch(url, '/api/records', lines(CHAT, MESSAGE, other).rstrip())[0], 200)
            self.assertEqual(fetch(url, '/api/chats?after=0')[1]['items'][0]['unread'], 1)
            self.assertEqual([r['key'] for r in fetch(url, path)[1]['items']], ['m2'])
            self.assertEqual(fetch(url, path + 'no-match')[1]['items'], [])
            archive = fetch(url, '/api/archive?chat=a')[1]
        self.assertEqual(archive, lines(CHAT, dict(MESSAGE, unread=False), other))
        self.run_app('export', self.backup)
        self.assertEqual(self.backup.read_bytes(), archive)

    def test_keyset_pagination_does_not_repeat_rows_as_new_messages_arrive(self):
        chats = [dict(CHAT, key='c' + str(i)) for i in range(64)]
        text = '100% A+B & _ «Привет» = \t\n'
        batch = [dict(MESSAGE, key=f'x{i}', text=text + str(i), unread=bool(i % 2)) for i in range(81)]
        self.backup.write_bytes(lines(CHAT, *chats, *batch))
        self.run_app('import', self.backup)
        path = '/api/messages?chat=a&unread=0&' + urlencode({'q': text}) + '&before='
        with self.api(7) as url:
            page = fetch(url, '/api/chats?after=0')[1]
            self.assertEqual((page['more'], len(page['items'])), (True, 64))
            tail = fetch(url, '/api/chats?after=' + str(page['items'][-1]['id']))[1]
            self.assertEqual((tail['more'], [c['key'] for c in tail['items']]), (False, ['c63']))
            result = []
            for i in range(3):
                data = fetch(url, path + str(result[-1]['seq'] if result else 0))[1]
                self.assertEqual(data['more'], i != 2)
                result.extend(data['items'])
                if i == 0:
                    self.assertEqual(fetch(url, '/api/records', dict(MESSAGE, text=text))[0], 200)
            self.assertEqual([v['key'] for v in result], [v['key'] for v in reversed(batch)])
            self.assertEqual(len(fetch(url, '/api/messages?chat=a&unread=0&before=0&' +
                                       urlencode({'q': 'Аня'}))[1]['items']), 40)

    def test_parallel_identical_imports_create_one_copy(self):
        batch = lines(CHAT, MESSAGE)
        with self.api(12) as url, ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: fetch(url, '/api/records', batch)[:2], range(12)))
        self.assertEqual(results, [(200, {'records': 2})] * 12)
        self.run_app('export', self.backup)
        self.assertEqual(self.backup.read_bytes(), batch)

    def test_browser_archive_limit_and_large_cli_round_trip(self):
        batch = lines(CHAT, *(dict(MESSAGE, key=f'm{i}', text='📬' * 2048) for i in range(261)))
        path = self.folder / 'input.ndjson'
        path.write_bytes(batch)
        self.assertGreater(len(batch), 2097152)
        self.assertEqual(self.run_app('import', path), b'262 records\n')
        with self.api(1) as url:
            self.assertEqual(fetch(url, '/api/archive?chat=a')[0], 413)
        self.assertEqual(self.run_app('export', self.backup), b'262 records\n')
        self.assertEqual(self.backup.read_bytes(), batch)

    def test_local_origin_header_and_parameter_contract(self):
        with self.api(10) as url:
            for headers in [{'Origin': 'https://other.example'}, {'Host': 'other.example'},
                            {'Sec-Fetch-Site': 'cross-site'}, {'X-Inbox': '0'}]:
                self.assertEqual(fetch(url, '/api/records', CHAT, **headers)[0], 403)
            self.assertEqual(fetch(url, '/api/records', CHAT, **{'Content-Type': 'text/plain'})[0], 415)
            for arg in ('-1', '1&after=2', '9007199254740992'):
                self.assertEqual(fetch(url, '/api/chats?after=' + arg)[0], 400)
            self.assertEqual(fetch(url, '/api/archive?chat=a')[0], 404)
            self.assertEqual(fetch(url, '/api/records', CHAT, Origin=url)[0], 200)
