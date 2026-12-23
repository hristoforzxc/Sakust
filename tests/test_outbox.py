"""Crash and replay a real checkout process against a separate inventory database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from sakust.compiler import build_executable, compile_source_file
from tools.local_server import running


ROOT = Path(__file__).resolve().parents[1]
SUPPLY = {'id': 'incoming', 'item': 'tea', 'delta': 7}
SALE = {'id': 's1', 'item': 'tea', 'delta': -2}


def encode(*events):
    return b''.join(json.dumps(e, ensure_ascii=False).encode() + b'\n' for e in events)


def send(url, data, path='/events/receipt'):
    with closing(HTTPConnection(url.removeprefix('http://'), timeout=6)) as client:
        client.request('POST', path, data, {'Content-Type': 'application/json'})
        with client.getresponse() as reply:
            return reply.status, reply.read()


@contextmanager
def peer(handler):
    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = self.rfile.read(int(self.headers['Content-Length']))
            calls.append((self.path, data, time.monotonic()))
            answer = handler(data)
            if answer is None:
                return
            code, body = answer
            try:
                self.send_response(code)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass  # The checkout may have timed out or been killed.

    calls = []
    with ThreadingHTTPServer(('127.0.0.1', 0), Proxy) as server:
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', calls
        finally:
            server.shutdown()
            thread.join(timeout=3)


class OutboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust checkout ')
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        cls.server = build_executable(compile_source_file(ROOT / 'examples/inventory_api'), work / 'server.exe')
        cls.exe = work / 'outbox.exe'
        build = subprocess.run([sys.executable, '-m', 'sakust', 'build', 'examples/outbox', '-o', cls.exe],
                               cwd=ROOT, capture_output=True, timeout=60)
        if build.returncode:
            raise AssertionError(build.stderr.decode(errors='replace'))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = Path(tmp.name) / 'касса A.db'
        self.ledger = Path(tmp.name) / 'warehouse.db'

    def invoke(self, verb, *args, data=b'', error=None, code=1):
        r = subprocess.run([self.exe, verb, self.queue, *args], input=data, capture_output=True, timeout=15)
        if error is None:
            self.assertEqual((r.returncode, r.stderr), (0, b''), r.stdout)
        else:
            self.assertEqual(r.returncode, code, (r.stdout, r.stderr))
            self.assertIn(error, r.stderr)
        return r.stdout

    def status(self, pending, confirmed, first=None):
        doc = json.loads(self.invoke('status'))
        self.assertEqual((doc['pending'], doc['confirmed'], doc['next']), (pending, confirmed, first))
        if pending:
            self.assertTrue(doc['queued_at'].endswith('Z'))
            self.assertIsNotNone(datetime.fromisoformat(doc['queued_at']).tzinfo)
        else:
            self.assertIsNone(doc['queued_at'])

    def audit(self, pending, confirmed, first=None):
        def counts(values):
            return dict(zip(('recorded', 'missing', 'conflict'), values, strict=True))
        before = [path.read_bytes() for path in (self.queue, self.ledger)]
        r = subprocess.run([self.exe, 'audit', self.queue, self.ledger], capture_output=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (3 if first else 0, b''), r.stderr)
        self.assertEqual(json.loads(r.stdout), {'pending': counts(pending), 'confirmed': counts(confirmed),
                                              'first_issue': first})
        self.assertEqual([path.read_bytes() for path in (self.queue, self.ledger)], before)

    def test_audit_uses_all_six_outcomes_and_the_first_problem_in_queue_order(self):
        odd = '"\nчай🍵'
        ids = ['ready', 'waiting', odd, 'ok', 'lost', 'changed']
        rows = [dict(SUPPLY, id=i) for i in ids]
        self.invoke('enqueue', data=encode(*rows))
        with running(self.server, self.ledger, '0', '4') as api:
            for event in [rows[0], dict(rows[2], delta=8), rows[3], dict(rows[5], item='coffee')]:
                self.assertEqual(send(api, encode(event))[0], 200)
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute('UPDATE outbox SET confirmed_ms=0 WHERE seq>=4')
        self.audit((1, 1, 1), (1, 1, 1), {'id': odd, 'confirmed': False, 'state': 'conflict'})
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute('DELETE FROM outbox WHERE seq=3')
        self.audit((1, 1, 0), (1, 1, 1), {'id': 'lost', 'confirmed': True, 'state': 'missing'})

    def test_audit_crosses_batch_limit_handles_gaps_and_discards_incomplete_report(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(send(api, encode(SUPPLY))[0], 200)
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.executemany('INSERT INTO outbox(seq,id,item,delta,queued_ms) VALUES(?,?,\'tea\',1,0)',
                           ((2 * i, str(i)) for i in range(1, 10002)))
            db.execute('UPDATE outbox SET seq=9223372036854775807 WHERE seq=20002')
        self.audit((1, 10001, 0), (0, 0, 0))
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute("UPDATE outbox SET confirmed_ms='oops' WHERE seq=9223372036854775807")
        self.assertEqual(self.invoke('audit', self.ledger, error=b'invalid queue row'), b'')

    def test_audit_refuses_missing_wrong_and_unsupported_files_without_creating_them(self):
        self.invoke('audit', code=2, error=b'usage')
        self.invoke('audit', self.ledger, error=b'queue open')
        self.assertFalse(self.queue.exists())
        self.invoke('enqueue', data=encode(SUPPLY))
        self.invoke('audit', self.ledger, error=b'ledger open')
        self.assertFalse(self.ledger.exists())
        self.invoke('audit', self.queue, error=b'not a ledger database')
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(send(api, encode(SUPPLY))[0], 200)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute('PRAGMA user_version=23')
        self.invoke('audit', self.ledger, error=b'unsupported database version')
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute('PRAGMA application_id=0')
        self.invoke('audit', self.ledger, error=b'not an outbox database')

    def test_paged_audit_retains_first_issue_under_collection_with_a_fixed_heap_budget(self):
        # Enough rows for sixteen full pages and a final singleton. Retaining
        # the earlier pages exceeds the 2 MiB meter; retaining only the first
        # problem must keep its ID alive past the first page's collection.
        source = self.queue.parent / 'meter.c'
        exe = source.with_suffix('.exe')
        program = compile_source_file(ROOT / 'examples/outbox')
        meter = (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
        # glibc decides which clock APIs to expose at the meter's first include.
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        source.write_text(flags + meter + '\n' + program.emit_c(), encoding='ascii')
        program.link(source, exe, 'native', ())
        self.invoke('enqueue', data=encode(dict(SUPPLY, id='order0')))
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(send(api, encode(dict(SUPPLY, id='order0', delta=8)))[0], 200)
        ids = [('order' + str(i),) for i in range(1, 4097)]
        with closing(sqlite3.connect(self.queue)) as q, q:
            q.executemany("INSERT INTO outbox(id,item,delta,queued_ms) VALUES(?,'tea',7,0)", ids)
            q.execute('UPDATE outbox SET confirmed_ms=0')
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.executemany("INSERT INTO events VALUES(?,'tea',7)", reversed(ids))
            db.execute("UPDATE balances SET stock=8+7*4096 WHERE item='tea'")
        run = subprocess.run([exe, 'audit', self.queue, self.ledger], capture_output=True, timeout=40)
        self.assertEqual(run.returncode, 3, run.stderr)
        self.assertEqual(json.loads(run.stdout), {
            'pending': {'recorded': 0, 'missing': 0, 'conflict': 0},
            'confirmed': {'recorded': 4096, 'missing': 0, 'conflict': 1},
            'first_issue': {'id': 'order0', 'confirmed': True, 'state': 'conflict'}})
        report = re.fullmatch(rb'heap peak=(\d+) live=0\s*', run.stderr)
        self.assertIsNotNone(report, run.stderr)
        self.assertLess(int(report[1]), 2 * 1024 * 1024)

    def test_commit_before_local_ack_survives_kill_and_two_restarts(self):
        self.invoke('enqueue', data=encode(SALE))
        accepted, release = threading.Event(), threading.Event()
        with running(self.server, self.ledger, '0', '2') as api:
            self.assertEqual(send(api, encode(SUPPLY), '/events')[0], 200)

            def forward(data):
                code, reply = send(api, data)
                if code == 200 and json.loads(reply) == dict(SALE, committed=True):
                    accepted.set()
                release.wait(8)
                return None

            with peer(forward) as (url, calls), subprocess.Popen(
                    [self.exe, 'flush', self.queue, url], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                try:
                    self.assertTrue(accepted.wait(6), calls)
                    self.status(1, 0, 's1')
                finally:
                    child.kill()
                    out, _ = child.communicate(timeout=5)
                    release.set()
                self.assertEqual(out, b'')
                self.assertEqual(calls[0][0], '/events/receipt')
        self.status(1, 0, 's1')
        self.audit((1, 0, 0), (0, 0, 0))
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(json.loads(self.invoke('flush', api)), dict(SALE, committed=True))
        self.invoke('enqueue', data=encode(SALE))
        self.status(0, 1)
        self.audit((0, 0, 0), (1, 0, 0))
        self.assertEqual(self.invoke('flush', api), b'')  # server already stopped
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', 5)])
            self.assertEqual(db.execute('select id,delta from events order by id').fetchall(),
                             [('incoming', 7), ('s1', -2)])

    def test_batch_is_atomic_and_same_id_requires_the_same_fields(self):
        unusual = {'id': '"\n1', 'item': 'чай 🍵', 'delta': 1}
        self.invoke('enqueue', data=encode(unusual, dict(unusual, extra=True), unusual))
        self.status(1, 0, unusual['id'])
        for bad, reason in [(encode(dict(unusual, item='coffee')), b'conflict'), (b'{}', b'line 2'),
                            (b'x' * 65537, b'byte limit'), (b'\xff', b'UTF-8')]:
            with self.subTest(reason=reason):
                self.assertEqual(self.invoke('enqueue', data=encode(SUPPLY) + bad, error=reason), b'')
                self.status(1, 0, unusual['id'])
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(json.loads(self.invoke('flush', api)), dict(unusual, committed=True))
        self.invoke('enqueue', data=encode(dict(unusual, delta=2)), error=b'conflict')
        self.status(0, 1)

    def test_refused_sale_is_not_retried_or_overtaken(self):
        self.invoke('enqueue', data=encode(SALE, SUPPLY))
        with running(self.server, self.ledger, '0', '1') as api:
            self.assertEqual(self.invoke('flush', api, error=b'HTTP 409: insufficient stock'), b'')
        self.status(2, 0, 's1')
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select * from events').fetchall(), [])

    def test_resume_after_restock_sends_only_unconfirmed_tail(self):
        first = dict(SUPPLY, delta=1)
        later = dict(SUPPLY, id='later')
        self.invoke('enqueue', data=encode(first, SALE, later))
        with running(self.server, self.ledger, '0', '5') as api:
            prefix = self.invoke('flush', api, error=b'pending "s1": HTTP 409: insufficient stock')
            self.assertEqual(json.loads(prefix), dict(first, committed=True))
            self.status(2, 1, 's1')
            self.assertEqual(send(api, encode(dict(SUPPLY, id='extra', delta=2)))[0], 200)
            with peer(lambda body: send(api, body)) as (url, calls):
                out = self.invoke('flush', url)
                self.assertEqual([json.loads(b) for _, b, _ in calls], [SALE, later])
                self.assertEqual([json.loads(line) for line in out.splitlines()],
                                 [dict(SALE, committed=True), dict(later, committed=True)])
        self.status(0, 3)
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', 8)])

    def test_conflict_is_not_reported_as_a_shortage(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with running(self.server, self.ledger, '0', '2') as api:
            self.assertEqual(send(api, encode(dict(SUPPLY, delta=4)))[0], 200)
            self.assertEqual(self.invoke('flush', api, error=b'HTTP 409: event id conflict'), b'')
        self.status(1, 0, 'incoming')

    def test_lost_response_is_retried_in_the_same_flush(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with running(self.server, self.ledger, '0', '2') as api:
            def lose_first(data):
                answer = send(api, data)
                return None if len(calls) == 1 else answer

            with peer(lose_first) as (url, calls):
                self.assertEqual(json.loads(self.invoke('flush', url)), dict(SUPPLY, committed=True))
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][:2], calls[1][:2])
        self.status(0, 1)
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', 7)])

    def test_503_retry_uses_identical_bytes_and_does_not_hold_local_transaction(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with running(self.server, self.ledger, '0', '1') as api:
            def transient(data):
                if len(calls) == 1:
                    self.invoke('enqueue', data=encode(SALE))
                    return 503, b'{"error":"database busy"}'
                return send(api, data)

            with peer(transient) as (url, calls):
                self.assertEqual(json.loads(self.invoke('flush', url)), dict(SUPPLY, committed=True))
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][:2], calls[1][:2])
                self.assertGreaterEqual(calls[1][2] - calls[0][2], .04)
        self.status(1, 1, 's1')  # only rows present when flush started

    def test_one_budget_and_a_separate_attempt_limit(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with peer(lambda data: (503, b'{}')) as (url, calls):
            self.invoke('flush', url, '5000', '2', error=b'HTTP 503')
            self.assertEqual(len(calls), 2)
        release = threading.Event()

        def wait(data):
            release.wait(5)
            return 503, b'{}'

        with peer(wait) as (url, calls):
            try:
                start = time.monotonic()
                self.invoke('flush', url, '250', '10', error=b'budget')
                self.assertLess(time.monotonic() - start, 3)
                self.assertEqual(len(calls), 1)
            finally:
                release.set()
        self.status(1, 0, 'incoming')

    def test_200_must_confirm_the_submitted_id_item_and_amount(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        good = dict(SUPPLY, committed=True)
        for body in [b'{}', encode(SUPPLY), encode(dict(good, id='other')), encode(dict(good, item='other')),
                     encode(dict(good, delta=1)), encode(dict(good, committed='true')), b'\xff', b'{']:
            with self.subTest(body=body), peer(lambda data: (200, body)) as (url, calls):
                self.assertEqual(self.invoke('flush', url, error=b'receipt'), b'')
                self.assertEqual(len(calls), 1)
                self.status(1, 0, 'incoming')

    def test_ack_failure_does_not_publish_or_lose_work(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        with closing(sqlite3.connect(self.queue)) as db, running(self.server, self.ledger, '0', '2') as api:
            db.executescript('CREATE TRIGGER block BEFORE UPDATE ON outbox BEGIN SELECT raise(ignore); END;')
            self.assertEqual(self.invoke('flush', api, error=b'confirmation'), b'')
            self.status(1, 0, 'incoming')
            db.execute('DROP TRIGGER block')
            self.assertEqual(json.loads(self.invoke('flush', api)), dict(SUPPLY, committed=True))
        self.status(0, 1)
        with closing(sqlite3.connect(self.ledger)) as db:
            self.assertEqual(db.execute('select * from balances').fetchall(), [('tea', 7)])

    def test_two_flushers_publish_only_one_local_transition(self):
        self.invoke('enqueue', data=encode(SUPPLY))
        barrier = threading.Barrier(2, timeout=5)
        with running(self.server, self.ledger, '0', '2') as api:
            def concurrent(data):
                barrier.wait()
                return send(api, data)

            with peer(concurrent) as (url, calls), ThreadPoolExecutor(2) as pool:
                jobs = [pool.submit(self.invoke, 'flush', url) for _ in range(2)]
                output = [j.result() for j in jobs]
                self.assertEqual(len(calls), 2)
                self.assertEqual(output.count(b''), 1)
                self.assertEqual(json.loads(b''.join(output)), dict(SUPPLY, committed=True))
        self.status(0, 1)

    def test_reject_invalid_configuration_missing_file_or_foreign_database(self):
        for args in [('bad',), ('http://127.0.0.1/echo',), ('http://127.0.0.1', '-1'),
                     ('http://127.0.0.1', '2147483648'), ('http://127.0.0.1', '500', '0')]:
            self.invoke('flush', *args, code=2, error=b'usage')
        self.invoke('status', error=b'open')
        self.invoke('flush', 'http://127.0.0.1', error=b'open')
        self.assertFalse(self.queue.exists())
        with closing(sqlite3.connect(self.queue)) as db:
            db.execute('CREATE TABLE other(id)')
            self.invoke('enqueue', data=encode(SALE), error=b'not an outbox')
            self.assertEqual(db.execute('select name from sqlite_master').fetchall(), [('other',)])
            self.assertEqual(db.execute('pragma application_id').fetchone(), (0,))
