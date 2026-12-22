"""A separate, deliberately simple model for the course's inventory journal."""

import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


PROJECT = Path(__file__).resolve().parents[1] / 'examples/ledger'


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = build_executable(compile_source_file(PROJECT), Path(tmp.name) / 'ledger.exe')

    def invoke(self, data, *args):
        return subprocess.run([self.exe, *args], input=data, capture_output=True, timeout=15)

    def test_replay_matches_an_independent_model_and_is_idempotent(self):
        rng = random.Random(118)
        balances = {}
        events = []
        for i in range(3000):
            item = rng.choice(['чай', 'a', 'z', 'A', 'a"b', '🙂', 'a\nb'])
            delta = rng.randint(-min(5, balances.get(item, 0)), 9) or 1
            balances[item] = balances.get(item, 0) + delta
            events.append(dict(id=str(i), item=item, delta=delta))
        duplicate = events.copy()
        rng.shuffle(duplicate)
        wire = [json.dumps(e, ensure_ascii=False) for e in events] + [json.dumps(e, sort_keys=True) for e in duplicate]
        run = self.invoke('\r\n'.join(wire).encode())
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        self.assertEqual([json.loads(s) for s in run.stdout.splitlines()],
                         [dict(item=k, stock=v) for k, v in sorted(balances.items())])

    def test_errors_do_not_publish_partial_totals(self):
        start = b'{"id":"1","item":"a","delta":1}\n'
        for record, reason in [
            (b'{"id":"1","item":"b","delta":1}', b'conflict'),
            (b'{"id":"1","item":"a","delta":2}', b'conflict'),
            (b'{"id":"2","item":"a","delta":-2}', b'insufficient'),
            (b'{"id":"2","item":"a","delta":-9223372036854775808}', b'insufficient'),
            (b'{"id":"2","item":"a","delta":9223372036854775807}', b'overflow'),
            (b'{"id":"2","item":"a","delta":1.0}', b'Int'),
            (b'{"id":"2","item":"a","delta":0}', b'zero'),
            (b'{"id":"","item":"a","delta":1}', b'id'),
            (b'{"id":"2","item":true,"delta":1}', b'item'),
            (b'{}', b'id'), (b'\xff', b'UTF-8'), (b'a' * 65537, b'limit'), (b'{', b'JSON'),
        ]:
            with self.subTest(reason=reason):
                run = self.invoke(start + record)
                self.assertEqual((run.returncode, run.stdout), (1, b''), run.stderr)
                self.assertIn(b'line 2:', run.stderr)
                self.assertIn(reason, run.stderr)

    def test_distinct_budget_includes_only_accepted_ids_and_zero_stock_is_preserved(self):
        a = b'{"id":"a","item":"x","delta":9223372036854775807}\n'
        b = b'{"id":"b","item":"x","delta":-9223372036854775807}\n'
        run = self.invoke(a + a + b + b, '2')
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'{"item":"x","stock":0}\n', b''))
        run = self.invoke(a + b, '1')
        self.assertEqual((run.returncode, run.stdout), (1, b''))
        self.assertIn(b'limit', run.stderr)
        self.assertEqual(self.invoke(b'', '0').returncode, 2)
        self.assertEqual(self.invoke(b'', '1', '2').returncode, 2)
        empty = self.invoke(b'')
        self.assertEqual((empty.returncode, empty.stdout, empty.stderr), (0, b'', b''))
