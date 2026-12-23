"""One ledger shared by a Sakust HTTP service, its CLI and independent readers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection, HTTPResponse
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import unittest
from urllib.parse import quote_plus

from sakust.compiler import build_executable, compile_source_file
from tools.local_server import running


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def request(url, path, body=None, media='application/json'):
    client = HTTPConnection(url.removeprefix('http://'), timeout=8)
    try:
        if body is None:
            client.request('GET', path)
        else:
            if isinstance(body, dict):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            client.request('POST', path, body=body, headers={'Content-Type': media})
        with client.getresponse() as r:
            if r.getheader('Content-Type') != 'application/json; charset=utf-8':
                raise ValueError((r.status, r.getheaders()))
            return r.status, json.loads(r.read())
    finally:
        client.close()


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust inventory ')
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.exe = build_executable(compile_source_file(EXAMPLES / 'inventory_api'), root / 'api.exe')
        cls.cli = build_executable(compile_source_file(EXAMPLES / 'ledger_db'), root / 'ledger.exe')
        cls.get = build_executable(compile_source_file(EXAMPLES / 'fetch_json.sak'), root / 'get.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'склад 1.db'

    def api(self, count):
        return running(self.exe, self.db, '0', str(count))

    def test_partial_upload_cannot_hold_up_a_sale_or_its_concurrent_retries(self):
        sale = {'id': 'sale', 'item': 'tea', 'delta': -2}
        data = json.dumps(sale).encode()
        with self.api(11) as url:
            self.assertEqual(request(url, '/events', dict(sale, id='in', delta=7))[0], 200)
            with socket.create_connection(('127.0.0.1', int(url.rsplit(':', 1)[1])), timeout=6) as slow:
                slow.sendall(b'POST /events HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: '
                             + str(len(data)).encode() + b'\r\n\r\n' + data[:-1])
                with ThreadPoolExecutor(8) as pool:
                    attempts = [pool.submit(request, url, '/events', sale) for _ in range(8)]
                    for attempt in attempts:
                        self.assertEqual(attempt.result(), (200, {'item': 'tea', 'stock': 5}))
                slow.sendall(data[-1:])
                with HTTPResponse(slow) as r:
                    r.begin()
                    self.assertEqual((r.status, r.read()), (200, b'{"item":"tea","stock":5}'))
            self.assertEqual(request(url, '/stock?item=tea'), (200, {'item': 'tea', 'stock': 5}))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select id, delta from events order by id').fetchall(), [('in', 7), ('sale', -2)])
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', 5)])

    def test_restart_retry_and_shared_cli_snapshot(self):
        item = 'чай + кофе & "сок" = 5%'
        path = '/stock?item=' + quote_plus(item)
        sale = {'id': 's', 'item': item, 'delta': -2}
        with self.api(5) as url:
            self.assertEqual(request(url, path), (404, {'error': 'not found'}))
            self.assertEqual(request(url, '/events', sale)[0], 409)
            self.assertEqual(request(url, '/events', dict(sale, id='in', delta=7)), (200, {'item': item, 'stock': 7}))
            self.assertEqual(request(url, '/events', sale), (200, {'item': item, 'stock': 5}))
            got = subprocess.run([self.get, url + path, '/stock'], capture_output=True, timeout=10)
            self.assertEqual((got.returncode, got.stdout, got.stderr), (0, b'5\n', b''))
        line = json.dumps(dict(sale, id='next', delta=1)).encode()
        self.assertEqual(json.loads(subprocess.check_output([self.cli, self.db], input=line, timeout=8)),
                         {'item': item, 'stock': 6})
        with self.api(5) as url:
            # A repeated operation reports today's stock, not a cached old reply.
            self.assertEqual(request(url, '/events', dict(sale, retry=True)), (200, {'item': item, 'stock': 6}))
            self.assertEqual(request(url, '/events', dict(sale, delta=-3))[0], 409)
            self.assertEqual(request(url, '/events', dict(sale, item='new'))[0], 409)
            self.assertEqual(request(url, '/events', dict(sale, id='end', delta=-6))[0], 200)
            self.assertEqual(request(url, path), (200, {'item': item, 'stock': 0}))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select count(*) from events').fetchone(), (4,))
            self.assertEqual(db.execute('pragma integrity_check').fetchone(), ('ok',))

    def test_reopening_a_missing_or_unrelated_ledger_neither_creates_nor_changes_it(self):
        event = {'id': 'sale', 'item': 'tea', 'delta': 7}
        original = self.db.with_suffix('.old')
        with self.api(5) as url:
            self.db.rename(original)
            self.assertEqual(request(url, '/events', event)[0], 500)
            self.assertFalse(self.db.exists())
            with closing(sqlite3.connect(self.db)) as db:
                db.executescript('''
                    create table balances(item text primary key, stock integer);
                    create table events(id text primary key, item text, delta integer);
                    insert into balances values('tea', 20);
                ''')
                self.assertEqual(request(url, '/stock?item=tea')[0], 500)
                self.assertEqual(request(url, '/events', event)[0], 500)
                self.assertEqual(db.execute('select stock from balances').fetchall(), [(20,)])
                self.assertEqual(db.execute('select * from events').fetchall(), [])
                db.executescript('PRAGMA application_id=1396788044; PRAGMA user_version=2;')
                self.assertEqual(request(url, '/events', event)[0], 500)
                self.assertEqual(db.execute('select stock from balances').fetchall(), [(20,)])
            original.replace(self.db)
            self.assertEqual(request(url, '/events', event), (200, {'item': 'tea', 'stock': 7}))

    def test_two_servers_commit_one_copy_of_each_id(self):
        events = [{'id': str(i), 'item': 'tea', 'delta': 1} for i in range(10)]
        busy = (503, {'error': 'database busy'})
        acknowledged = []
        pending = []
        with self.api(10) as a, self.api(10) as b, ThreadPoolExecutor(max_workers=4) as pool:
            # Force both clients through the retry path without depending on
            # disk latency. Under load later writers may hit the same timeout.
            with closing(sqlite3.connect(self.db)) as db:
                db.execute('BEGIN IMMEDIATE')
                blocked = [pool.submit(request, url, '/events', events[0]) for url in (a, b)]
                for job in blocked:
                    self.assertEqual(job.result(), busy)
                    pending.append(events[0])
                db.rollback()
            jobs = [(event, pool.submit(request, url, '/events', event)) for event in events[1:] for url in (a, b)]
            for event, job in jobs:
                reply = job.result()
                if reply == busy:
                    pending.append(event)
                    continue
                self.assertEqual(reply[0], 200, (event, reply))
                self.assertEqual(reply[1]['item'], 'tea')
                self.assertIn(reply[1]['stock'], range(1, len(events)))
                acknowledged.append(event['id'])

        # A 503 is not an acknowledgement. Before retry, every committed ID
        # must have at least one successful caller, and vice versa.
        committed = set(acknowledged)
        self.assertTrue(committed)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select id from events order by id').fetchall(),
                             [(i,) for i in sorted(committed)])
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', len(committed))])
        # Retry each refused request once, unchanged, after both writers exit.
        with self.api(len(pending)) as url:
            for event in pending:
                committed.add(event['id'])
                self.assertEqual(request(url, '/events', event), (200, {'item': 'tea', 'stock': len(committed)}))
                acknowledged.append(event['id'])
        self.assertCountEqual(acknowledged, [str(i) for i in range(10)] * 2)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select id, item, delta from events order by id').fetchall(),
                             [(str(i), 'tea', 1) for i in range(10)])
        self.assertEqual(subprocess.check_output([self.cli, self.db], input=b'', timeout=8),
                         b'{"item":"tea","stock":10}\n')

    def test_simultaneous_sales_cannot_both_buy_the_last_item(self):
        with self.api(4) as url, ThreadPoolExecutor(2) as pool:
            self.assertEqual(request(url, '/events', {'id': 'in', 'item': 'tea', 'delta': 1})[0], 200)
            jobs = [pool.submit(request, url, '/events', {'id': name, 'item': 'tea', 'delta': -1})
                    for name in ('left', 'right')]
            self.assertCountEqual([job.result() for job in jobs],
                                  [(200, {'item': 'tea', 'stock': 0}), (409, {'error': 'insufficient stock'})])
            self.assertEqual(request(url, '/stock?item=tea'), (200, {'item': 'tea', 'stock': 0}))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select count(*),sum(delta) from events').fetchone(), (2, 0))

    def test_read_uses_a_snapshot_while_another_writer_holds_the_lock(self):
        with self.api(2) as url, closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(request(url, '/events', {'id': 'in', 'item': 'tea', 'delta': 3})[0], 200)
            db.execute('BEGIN IMMEDIATE')
            db.execute('update balances set stock = 100')
            self.assertEqual(request(url, '/stock?item=tea'), (200, {'item': 'tea', 'stock': 3}))
            db.rollback()

    def test_retry_after_an_unread_reply_and_server_restart(self):
        event = {'id': '1', 'item': 'tea', 'delta': 7}
        with self.api(1) as url:
            client = HTTPConnection(url.removeprefix('http://'), timeout=5)
            self.addCleanup(client.close)
            client.request('POST', '/events', body=json.dumps(event), headers={'Content-Type': 'application/json'})
        # The server has exited. Discard the buffered reply without reading a status.
        client.close()
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT item, stock FROM balances').fetchall(), [('tea', 7)])
        with self.api(2) as url:
            self.assertEqual(request(url, '/events', event), (200, {'item': 'tea', 'stock': 7}))
            self.assertEqual(request(url, '/stock?item=tea'), (200, {'item': 'tea', 'stock': 7}))

    def test_failed_commit_returns_no_success_and_id_remains_available(self):
        event = {'id': '1', 'item': 'tea', 'delta': 3}
        with self.api(4) as url, closing(sqlite3.connect(self.db)) as db:
            db.executescript('''
                CREATE TABLE pending(id TEXT REFERENCES events(id) DEFERRABLE INITIALLY DEFERRED);
                CREATE TRIGGER reject AFTER INSERT ON events BEGIN
                    INSERT INTO pending VALUES('not an event');
                END;
            ''')
            self.assertEqual(request(url, '/events', event), (500, {'error': 'database error'}))
            self.assertEqual(request(url, '/events/receipt', event), (500, {'error': 'database error'}))
            self.assertEqual(db.execute('select count(*) from events').fetchone(), (0,))
            self.assertEqual(request(url, '/stock?item=tea')[0], 404)
            db.execute('drop trigger reject')
            self.assertEqual(request(url, '/events', event), (200, {'item': 'tea', 'stock': 3}))

    def test_receipt_identifies_the_event_even_after_another_sale(self):
        delivery = {'id': 'in', 'item': 'tea', 'delta': 7}
        sale = {'id': 'out', 'item': 'tea', 'delta': -2}
        with self.api(5) as url:
            self.assertEqual(request(url, '/events/receipt', delivery), (200, dict(delivery, committed=True)))
            self.assertEqual(request(url, '/events', sale), (200, {'item': 'tea', 'stock': 5}))
            self.assertEqual(request(url, '/events/receipt', delivery), (200, dict(delivery, committed=True)))
            self.assertEqual(request(url, '/events/receipt', dict(sale, delta=-3)),
                             (409, {'error': 'event id conflict'}))
            self.assertEqual(request(url, '/stock?item=tea'), (200, {'item': 'tea', 'stock': 5}))

    def test_bad_requests_do_not_change_stock_or_stop_service(self):
        cases = [('/stock', None, 400), ('/stock?item=', None, 400), ('/stock?item=a&item=b', None, 400),
                 ('/stock?item=%ff', None, 400), ('/stock?item=%', None, 400), ('/missing', None, 404),
                 ('/events', b'{', 400), ('/events', b'\xff', 400), ('/events', b'{"id":"x"}', 400),
                 ('/events', b'{"id":"x","item":"tea","delta":1.0}', 400),
                 ('/events', b'{"id":"x","item":"tea","delta":0}', 400),
                 ('/events', b'{"id":"x","item":"tea","delta":1,"delta":2}', 400)]
        with self.api(len(cases) + 4) as url:
            for path, body, code in cases:
                self.assertEqual(request(url, path, body)[0], code, path)
            self.assertEqual(request(url, '/events', b'{}', 'text/plain')[0], 415)
            self.assertEqual(request(url, '/echo', b'{'), (400, {'error': 'invalid JSON'}))
            self.assertEqual(request(url, '/echo', b'{"x":null}', 'Application/JSON; charset=utf-8'), (200, {'x': None}))
            self.assertEqual(request(url, '/stock?item=tea')[0], 404)

    def test_rejected_write_and_busy_writer_release_the_id_for_retry(self):
        event = {'id': 's', 'item': 'tea', 'delta': 7}
        with self.api(6) as url, closing(sqlite3.connect(self.db)) as db:
            db.execute('BEGIN IMMEDIATE')
            self.assertEqual(request(url, '/events', event), (503, {'error': 'database busy'}))
            db.rollback()
            for action in ["raise(abort, '')", 'raise(ignore)']:
                db.execute('CREATE TRIGGER refuse BEFORE INSERT ON events BEGIN SELECT ' + action + '; END')
                self.assertEqual(request(url, '/events', event), (500, {'error': 'database error'}))
                self.assertEqual(request(url, '/stock?item=tea')[0], 404)
                db.execute('DROP TRIGGER refuse')
            self.assertEqual(request(url, '/events', event), (200, {'item': 'tea', 'stock': 7}))

    def test_invalid_settings_or_unrelated_database_do_not_announce_readiness(self):
        for args in [[], [':memory:'], [self.db, '-1'], [self.db, '0', '0'], [self.db, 'bad'], [self.db, '0', 'foo']]:
            run = subprocess.run([self.exe, *args], timeout=5, capture_output=True)
            self.assertEqual((run.returncode, run.stdout), (2, b''))
        self.assertFalse(self.db.exists())
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('create table personal(x)')
            run = subprocess.run([self.exe, self.db], timeout=5, capture_output=True)
            self.assertEqual((run.returncode, run.stdout), (1, b''))
            self.assertEqual(db.execute('select name from sqlite_master').fetchall(), [('personal',)])
            db.executescript('PRAGMA application_id=1396788044; PRAGMA user_version=1;')
            run = subprocess.run([self.exe, self.db], timeout=5, capture_output=True)
            self.assertEqual((run.returncode, run.stdout), (1, b''))
