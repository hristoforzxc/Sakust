"""Check full-table archive validation and reject damaged native benchmark evidence."""

from argparse import Namespace
from contextlib import closing, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'benchmarks'), *sys.path]):
    import inbox_measure as bench
    import inbox_oracle as oracle


class InboxBenchmarkTests(unittest.TestCase):
    def test_secondary_indexes_and_replay_constraints_are_mandatory(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp).resolve() / 'data.db'
            oracle.database(db, 3, 1)
            original = db.read_bytes()
            for sql in [
                'DROP INDEX history',
                'DROP INDEX unread_messages',
                'DROP INDEX history; CREATE INDEX history ON messages(seq,chat)',
                'DROP INDEX history; CREATE INDEX history ON messages(chat,seq DESC)',
                'DROP INDEX history; CREATE INDEX history ON messages(chat COLLATE NOCASE,seq)',
                'DROP INDEX unread_messages; CREATE INDEX unread_messages ON messages(chat,seq)',
                'DROP INDEX unread_messages; CREATE INDEX unread_messages ON messages(chat,seq) WHERE unread=0',
            ]:
                db.write_bytes(original)
                with closing(sqlite3.connect(db)) as conn:
                    conn.executescript(sql)
                with self.subTest(sql=sql), self.assertRaisesRegex(ValueError, 'history|unread_messages'):
                    oracle.inspect_db(db, 3, 1)
            for clause in [' REFERENCES chats(key)', ' UNIQUE']:
                with closing(sqlite3.connect(':memory:')) as conn:
                    conn.executescript(oracle.SCHEMA.replace(clause, ''))
                    with self.subTest(clause=clause), self.assertRaisesRegex(ValueError, 'key'):
                        oracle.inspect_indexes(conn)

    def test_independent_archive_and_every_database_row(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            db = folder / 'данные #1.db'
            doc = folder / 'backup.jsonl'
            info = oracle.generate(doc, 997, 2)
            raw = doc.read_bytes()
            self.assertEqual(info['bytes'], len(raw))
            self.assertEqual(info['sha256'], sha256(raw).hexdigest())
            self.assertEqual(info['records'], 1996)
            self.assertEqual(info['rows'], 1994)
            self.assertEqual(info['chats'], 2)
            records = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(records), info['records'])
            self.assertEqual(records[1], {'kind': 'chat', 'key': 'tg_chat_10001', 'title': 'Беседа 1'})
            self.assertEqual(records[-1]['key'], 'tg_chat_10001_997')
            self.assertTrue(records[-1]['text'].endswith('猫' * 2499))
            self.assertIn('«Пример»\t"quoted" \\ ✓', records[98]['text'])
            self.assertIs(records[3]['unread'], True)
            self.assertEqual(oracle.generate(doc, 997, 2), info)
            oracle.database(db, 997, 2)
            self.assertEqual(oracle.inspect_db(db, 997, 2), info['logical_db_sha256'])
            with self.assertRaises(ValueError):
                oracle.database(db, 997, 2)
            original = db.read_bytes()
            for sql in ("UPDATE chats SET title='wrong' WHERE id=2",
                        'UPDATE messages SET unread=0 WHERE seq=2',
                        "UPDATE messages SET body='tail' WHERE seq=1994",
                        "UPDATE messages SET chat='orphan' WHERE seq=1994",
                        'UPDATE messages SET seq=9999 WHERE seq=1994',
                        'DELETE FROM messages WHERE seq=1994',
                        "INSERT INTO chats VALUES(3,'extra','extra')",
                        'PRAGMA user_version=2', 'PRAGMA application_id=0'):
                with self.subTest(sql=sql):
                    db.write_bytes(original)
                    with closing(sqlite3.connect(db)) as conn:
                        conn.execute('PRAGMA foreign_keys=OFF')
                        conn.execute(sql)
                        conn.commit()
                    with self.assertRaises(ValueError):
                        oracle.inspect_db(db, 997, 2)

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc') and shutil.which('cargo'), 'requires Rust and x86-64 counters')
    def test_real_archive_round_trip_and_invalid_evidence(self):
        cached = subprocess.run(['cargo', 'metadata', '--offline', '--locked', '--format-version=1'],
                                cwd=bench.PEER, capture_output=True, timeout=60)
        if cached.returncode and b'offline' in cached.stderr:
            self.skipTest('run cargo fetch --locked --manifest-path benchmarks/inbox/Cargo.toml first')
        self.assertEqual(cached.returncode, 0, cached.stderr)
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(chats=2, per_chat=100, cycles=1, output=folder / 'report.json', baseline=None)
            bench.measure(folder, args)
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), ('backup', 'restore', 'replay'))
            self.assertEqual(tuple(report['builds']), ('Sakust', 'Rust release'))
            self.assertEqual(report['runs'], 4)
            for case in report['cases'].values():
                self.assertEqual(case['input']['records'], 202)
                self.assertEqual(case['results']['Sakust']['heap']['live_bytes'], 0)
                self.assertNotIn('heap', case['results']['Rust release'])
            build = ('builds', 'Sakust')
            result = ('cases', 'replay', 'results', 'Sakust')
            edits = [('schema', 'history/1'), ('order', []), ('warmups', []), ('per_chat', 0), ('runs', 3),
                     ('baseline', bench.REVISION), ('source_db_sha256', ''), ('source_db_bytes', 0),
                     ('sources', 'benchmarks/inbox_oracle.py', ''), ('sources', 'benchmarks/inbox/src/main.rs', ''),
                     ('builds', 'Rust release', 'sqlite', '3.0'), ('builds', 'Rust release', 'lto', 'off'),
                     (*build, 'cache_kib', 128), (*build, 'flags', []), (*build, 'app_sha256', 'a' * 64),
                     (*build, 'emitted_c_sha256', 'b' * 64), (*build, 'metered_c_sha256', 'c' * 64),
                     ('cases', 'backup', 'input', 'sha256', 'd' * 64),
                     ('cases', 'restore', 'input', 'logical_db_sha256', 'e' * 64),
                     (*result, 'samples', 1, 'wall_ns', 0), (*result, 'samples', 2, 'peak_rss_bytes', 0),
                     (*result, 'samples', 3, 'slot', 9), (*result, 'samples', 0, 'round', False),
                     (*result, 'samples', 2, 'output_sha256', 'f' * 64), (*result, 'summary', 'p95_ms', 0),
                     (*result, 'summary', 'median_ms', 0), (*result, 'summary', 'median_peak_rss_bytes', 0),
                     (*result, 'heap', 'calls', 0), (*result, 'heap', 'requested_bytes', 1),
                     (*result, 'heap', 'live_bytes', 5), (*result, 'heap', 'peak_bytes', -1)]
            # Reuse the actual C file from measure() instead of recompiling it for every mutation.
            with patch.object(bench, 'emitted', return_value=bench.digest(folder / 'current.c')):
                bench.verify(report, folder)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(path=keys), self.assertRaises(ValueError):
                        bench.verify(damaged, folder)
