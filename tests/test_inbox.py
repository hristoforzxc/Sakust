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
