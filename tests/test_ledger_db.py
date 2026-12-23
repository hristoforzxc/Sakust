"""The process boundary and the on-disk database are both part of the contract."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'examples/ledger_db'


def event(key, item, delta):
    return (json.dumps(dict(id=key, item=item, delta=delta), ensure_ascii=False) + '\n').encode()


class DurableLedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.exe = Path(work.name) / 'ledger_db.exe'
        build = subprocess.run([sys.executable, '-m', 'sakust', 'build', PROJECT, '-o', cls.exe],
                               cwd=ROOT, capture_output=True, timeout=60)
        if build.returncode:
            raise AssertionError(build.stderr.decode(errors='replace'))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / 'склад 1.db'

    def invoke(self, data=b'', code=0, reason=b''):
        run = subprocess.run([self.exe, self.db], input=data, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        if code:
            self.assertEqual(run.stdout, b'')
            self.assertIn(reason, run.stderr)
        else:
            self.assertEqual(run.stderr, b'')
        return run.stdout

    def test_restart_replay_and_late_failure_leave_no_partial_ids(self):
        first = (ROOT / 'examples/ledger/events.jsonl').read_bytes()
        expected = (ROOT / 'examples/ledger/expected.jsonl').read_bytes()
        for data in [first, first, b'']:
            self.assertEqual(self.invoke(data), expected)
        staged = event('pending', 'tea', 1)
        for tail, reason in [(event('s1', 'tea', 8), b'conflict'), (event('s2', 'tea', 3), b'conflict'),
                             (event('x', 'tea', -2**63), b'insufficient'),
                             (event('y', 'tea', 2**63 - 1), b'overflow'), (b'{', b'JSON'),
                             (b'\xff', b'UTF-8'), (b' ' * 65537, b'limit'), (event('z', '', 3), b'item')]:
            with self.subTest(tail=tail[:50]):
                self.invoke(staged + tail, 1, reason)
                self.assertEqual(self.invoke(), expected)
        self.assertEqual(self.invoke(event('pending', 'tea', -5)), expected.replace(b':5}', b':0}'))

    def test_failure_between_balance_update_and_event_insert(self):
        initial = self.invoke(event('initial', 'a', 5))
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("""create trigger interrupt before insert on events when new.id='stop'
                          begin select raise(abort, 'simulated write failure'); end""")
            batch = event('first', 'a', 3) + event('stop', 'a', -2)
            self.invoke(batch, 1, b'line 2: simulated write failure')
            self.assertEqual(db.execute('select * from balances').fetchall(), [('a', 5)])
            self.assertEqual(db.execute('select id from events').fetchall(), [('initial',)])
            db.execute('drop trigger interrupt')
        self.assertEqual(self.invoke(), initial)
        self.assertEqual(self.invoke(batch), b'{"item":"a","stock":6}\n')

    def test_two_writers_cannot_count_a_shared_id_twice(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.invoke, event('shared', 'x', 7) + event(str(i), 'x', i)) for i in [1, 2]]
            results = sorted(json.loads(job.result())['stock'] for job in jobs)
        self.assertIn(results, ([8, 10], [9, 10]))
        self.assertEqual(self.invoke(), b'{"item":"x","stock":10}\n')

    def test_silent_trigger_cannot_commit_a_balance_without_an_event_or_vice_versa(self):
        initial = self.invoke(event('initial', 'a', 5))
        change = event('sale', 'a', -1)
        with closing(sqlite3.connect(self.db)) as db:
            for action, statement in [
                ('BEFORE INSERT ON events', "SELECT raise(abort, '')"),
                ('BEFORE INSERT ON events', 'SELECT raise(ignore)'),
                ('BEFORE UPDATE ON balances', 'SELECT raise(ignore)'),
                ('AFTER INSERT ON events', 'UPDATE events SET delta = 42 WHERE id = new.id'),
            ]:
                with self.subTest(action=action, statement=statement):
                    db.execute(f'CREATE TRIGGER refuse {action} BEGIN {statement}; END')
                    try:
                        self.invoke(change, 1, b'line 1:')
                        self.assertEqual(self.invoke(), initial)
                        self.assertEqual(db.execute('select id from events').fetchall(), [('initial',)])
                    finally:
                        db.execute('DROP TRIGGER refuse')
        for _ in range(2):
            self.assertEqual(self.invoke(change), b'{"item":"a","stock":4}\n')

    def test_deferred_constraint_at_commit_discards_snapshot_and_both_writes(self):
        self.invoke(event('initial', 'a', 5))
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript('''
                CREATE TABLE receipts(id TEXT REFERENCES events(id) DEFERRABLE INITIALLY DEFERRED);
                CREATE TRIGGER late AFTER INSERT ON events BEGIN
                    INSERT INTO receipts VALUES('missing');
                END;
            ''')
            self.invoke(event('new', 'a', 4), 1, b'FOREIGN KEY')
            self.assertEqual(db.execute('select * from balances').fetchall(), [('a', 5)])
            self.assertEqual(db.execute('select id from events').fetchall(), [('initial',)])
            self.assertEqual(db.execute('select * from receipts').fetchall(), [])

    def test_matches_independent_model_across_batches_and_retries(self):
        rng = random.Random(8473)
        names = ['Tea', 'чай', 'яблоко', "O'Brien", 'x?1', '🙂', 'a\nb', '"', 'x' * 256]
        totals, past = {}, []
        for _ in range(8):
            batch = rng.sample(past, min(len(past), 200))
            for _ in range(250):
                item = rng.choice(names)
                old = totals.get(item, 0)
                delta = rng.randint(-min(5, old), 6) or 1
                totals[item] = old + delta
                row = event("№'" + str(len(past)), item, delta)
                past.append(row)
                batch.extend([row, row])
            out = self.invoke(b''.join(batch))
            self.assertEqual([json.loads(line) for line in out.splitlines()],
                             [dict(item=k, stock=v) for k, v in sorted(totals.items())])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('select count(*) from events').fetchone(), (2000,))
            self.assertEqual(db.execute('pragma integrity_check').fetchone(), ('ok',))

    def test_rejects_foreign_schema_or_newer_version_without_writing(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('create table personal(x)')
            self.invoke(event('a', 'a', 1), 1, b'database')
            self.assertEqual(db.execute('select name from sqlite_master').fetchall(), [('personal',)])
            db.execute('drop table personal')
        self.invoke()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('pragma user_version = 2')
            self.invoke(event('a', 'a', 1), 1, b'version')
            self.assertEqual(db.execute('pragma user_version').fetchone(), (2,))
            self.assertEqual(db.execute('select count(*) from events').fetchone(), (0,))

    def test_batch_limit_is_checked_before_creating_database(self):
        self.invoke(event('a', 'x', 1) * 10001, 1, b'batch limit')
        self.assertFalse(self.db.exists())
        for args in [[], [':memory:'], [''], ['file::memory:'], ['file:stock?mode=memory'], [self.db, 'other']]:
            run = subprocess.run([self.exe, *args], input=b'', capture_output=True, timeout=10, cwd=self.db.parent)
            self.assertEqual((run.returncode, run.stdout), (2, b''))
