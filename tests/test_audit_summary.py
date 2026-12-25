from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]


def report(pending=(0, 1, 0), confirmed=(2, 0, 0), issue=None):
    def counts(row):
        return dict(zip(('recorded', 'missing', 'conflict'), row, strict=True))
    return dict(pending=counts(pending), confirmed=counts(confirmed), first_issue=issue)


class AuditSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.exe = build_executable(compile_source_file(ROOT / 'examples/audit_summary.sak'), cls.root / 'summary.exe')

    def invoke(self, doc, code, want, *args):
        raw = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        run = subprocess.run([self.exe, *args], input=raw, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        if code in (0, 3):
            self.assertEqual(run.stderr, b'')
            self.assertEqual(json.loads(run.stdout), want)
            self.assertEqual(run.stdout.count(b'\n'), 1)
        else:
            self.assertEqual(run.stdout, b'')
            self.assertIn(want.encode(), run.stderr)
            self.assertEqual(run.stderr.count(b'\n'), 1)

    def test_real_outbox_audit_with_pending_missing_then_two_issues(self):
        queue, ledger = self.root / 'q.db', self.root / 'l.db'
        outbox = build_executable(compile_source_file(ROOT / 'examples/outbox'), self.root / 'outbox.exe')
        store = build_executable(compile_source_file(ROOT / 'examples/ledger_db'), self.root / 'store.exe')
        first = '"\nчай🍵'

        def event(name, n):
            return (json.dumps(dict(id=name, item='tea', delta=n)) + '\n').encode()

        subprocess.run([outbox, 'enqueue', queue], input=event(first, 1) + event('second', 1), check=True,
                       capture_output=True, timeout=10)
        subprocess.run([store, ledger], input=b'', check=True, capture_output=True, timeout=10)
        audit = subprocess.run([outbox, 'audit', queue, ledger], check=True, capture_output=True, timeout=10)
        self.invoke(audit.stdout, 0, dict(pending=2, confirmed=0, issues=0, first_id=None))
        subprocess.run([store, ledger], input=event(first, 2), check=True, capture_output=True, timeout=10)
        with closing(sqlite3.connect(queue)) as db, db:
            db.execute('UPDATE outbox SET confirmed_ms=0 WHERE seq=2')
        audit = subprocess.run([outbox, 'audit', queue, ledger], capture_output=True, timeout=10)
        self.assertEqual((audit.returncode, audit.stderr), (3, b''))
        self.invoke(audit.stdout, 3, dict(pending=1, confirmed=1, issues=2, first_id=first))

    def test_valid_reports_and_boundaries(self):
        self.invoke(report(), 0, dict(pending=1, confirmed=2, issues=0, first_id=None))
        text_null = dict(id='null', state='conflict', confirmed=False)
        self.invoke(report((0, 0, 1), issue=text_null), 3,
                    dict(pending=1, confirmed=2, issues=1, first_id='null'))
        for state in ['missing', 'conflict']:
            issue = dict(id='a' * 128, state=state, confirmed=True)
            self.invoke(report((1, 2, 0), (3, 4, 5), issue), 3,
                        dict(pending=3, confirmed=12, issues=9, first_id=issue['id']))
        top = 2**63 - 1
        self.invoke(report((0, top, 0), (0, 0, 0)), 0, dict(pending=top, confirmed=0, issues=0, first_id=None))

    def test_bad_shape_or_unrepresentable_count_produces_no_partial_output(self):
        self.invoke(report(), 2, 'usage:', 'extra')
        self.invoke(b'\xff', 1, 'UTF-8')
        self.invoke(b'{', 1, 'JSON byte')
        self.invoke(b'{"x":0,"x":1}', 1, 'duplicate member name')
        self.invoke([], 1, 'expected object as parent, got array')
        self.invoke({}, 1, 'field "pending": missing')
        self.invoke(dict(report(), confirmed=None), 1, 'field "confirmed": expected object, got null')
        self.invoke(dict(report(), pending={}), 1, 'pending: field "recorded": missing')
        for value, problem in [(None, 'got null'), ('1', 'got string'), (False, 'got bool'),
                               (1.5, 'invalid decimal Int'), (-1, 'negative count'), (2**63, 'Int parsing overflow')]:
            with self.subTest(value=value):
                self.invoke(report(confirmed=(1, value, 0)), 1, problem)
        self.invoke(report((2**63 - 1, 1, 0)), 1, 'pending: count overflow')
        self.invoke(report((0, 0, 2**63 - 1), (0, 1, 0)), 1, 'count overflow')

    def test_first_issue_is_required_nullable_and_must_agree_with_counts(self):
        doc = report()
        del doc['first_issue']
        self.invoke(doc, 1, 'field "first_issue": missing')
        self.invoke(report(issue=[]), 1, 'expected object or null, got array')
        self.invoke(report((0, 0, 1)), 1, 'first_issue: expected an issue')
        good = dict(id='x', state='conflict', confirmed=False)
        self.invoke(report(issue=good), 1, 'first_issue: expected null')
        for issue, problem in [({}, 'first_issue: field "id": missing'),
                               (dict(good, id=''), 'invalid id'), (dict(good, id='я' * 65), 'invalid id'),
                               (dict(good, confirmed='false'), 'expected bool, got string'),
                               (dict(good, state='missing'), 'inconsistent state'),
                               (dict(good, state='other'), 'inconsistent state'),
                               (dict(good, confirmed=True), 'inconsistent state')]:
            self.invoke(report((0, 1, 1), issue=issue), 1, problem)
