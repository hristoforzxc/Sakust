"""Keep Telegram JSON syntax, native programs, local read state and timings verifiable."""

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
    import inbox_oracle as archive
    import telegram_measure as bench
    import telegram_oracle as oracle


class TelegramBenchmarkTests(unittest.TestCase):
    def test_desktop_json_yields_both_database_states(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            path, db = folder / 'экспорт #1.json', folder / 'база.db'
            info = oracle.generate(path, 997, 2)
            raw = path.read_bytes()
            self.assertEqual(oracle.generate(path, 997, 2), info)
            self.assertEqual(list(info), ['import', 'replay'])
            for op, facts in info.items():
                self.assertEqual(facts['bytes'], len(raw))
                self.assertEqual(facts['sha256'], sha256(raw).hexdigest())
                self.assertEqual((facts['rows'], facts['chats'], facts['skipped']), (1994, 2, 2))
                self.assertIs(facts['local_unread'], op == 'replay')
            doc = json.loads(raw)
            self.assertEqual(list(doc), ['chats', 'personal_information'])
            self.assertEqual(doc['personal_information'], {'user_id': 72})
            chats = doc['chats']['list']
            self.assertEqual(len(chats), 2)
            first = chats[0]['messages']
            self.assertEqual(first[0], {'type': 'service', 'id': -1})
            self.assertIsInstance(first[1]['text'], str)
            self.assertNotIn('text', first[2])
            self.assertIsInstance(first[3]['date_unixtime'], int)
            self.assertEqual(first[4]['id'], '4')
            self.assertEqual(next(iter(first[4])), 'text_entities')
            archive.database(db, 997, 2)
            with closing(sqlite3.connect(db)) as conn:
                for c, chat in enumerate(chats):
                    self.assertEqual(list(chat), ['messages', 'type', 'id', 'name'])
                    self.assertEqual((chat['id'], chat['name']), (10000 + c, f'Беседа {c}'))
                    self.assertEqual(len(chat['messages']), 998)
                    key = f"tg_chat_{chat['id']}"
                    rows = conn.execute('SELECT * FROM messages WHERE chat=? ORDER BY seq', (key,))
                    for i, (message, row) in enumerate(zip(chat['messages'][1:], rows, strict=True), 1):
                        text = message.get('text', message['text_entities'])
                        if isinstance(text, list):
                            text = ''.join(p if isinstance(p, str) else p['text'] for p in text)
                        if i == 97:
                            self.assertIn('«Пример»\t"quoted" \\ ✓', text)
                        if i == 997:
                            self.assertTrue(text.endswith('猫' * 2499))
                        mine = message['from_id'] == 'user72'
                        self.assertEqual(row, (997 * c + i, f"{key}_{message['id']}", key, message['from'], text,
                                               int(message['date_unixtime']) * 1000, int(mine),
                                               int(not mine and i % 5 in (0, 2))))
                self.assertEqual(archive.inspect_db(db, 997, 2), info['replay']['output_sha256'])
                with self.assertRaises(ValueError):
                    archive.inspect_db(db, 997, 2, unread=False)
                conn.execute('UPDATE messages SET unread=0')
                conn.commit()
                self.assertEqual(archive.inspect_db(db, 997, 2, unread=False), info['import']['output_sha256'])
                with self.assertRaises(ValueError):
                    archive.inspect_db(db, 997, 2)
                conn.execute("UPDATE messages SET body='wrong' WHERE seq=1994")
                conn.commit()
                with self.assertRaises(ValueError):
                    archive.inspect_db(db, 997, 2, unread=False)

    def test_profile_rows_match_sqlite_and_reference_text_including_unicode(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            data = {}
            for profile in oracle.PROFILES:
                with self.subTest(profile=profile):
                    path = folder / (profile + '.json')
                    db = path.with_suffix('.db')
                    info = oracle.generate(path, 107, 2, profile)
                    self.assertEqual(info['import']['profile'], profile)
                    data[profile] = path.stat().st_size
                    make_row = oracle.row_factory(profile)
                    archive.database(db, 107, 2, make_row=make_row)
                    self.assertEqual(archive.inspect_db(db, 107, 2, make_row=make_row), info['replay']['output_sha256'])
                    with closing(sqlite3.connect(db)) as conn:
                        rows = conn.execute('SELECT body FROM messages ORDER BY seq')
                        messages = (m for chat in json.loads(path.read_bytes())['chats']['list'] for m in chat['messages'][1:])
                        for i, ((body,), m) in enumerate(zip(rows, messages, strict=True)):
                            parts = m.get('text', m['text_entities'])
                            if isinstance(parts, list):
                                parts = ''.join(p if isinstance(p, str) else p['text'] for p in parts)
                            self.assertEqual(body, parts)
                            if profile == 'short':
                                self.assertLess(len(body.encode()), 64)
                            if profile == 'long' and (i % 107 + 1) % 8 == 3:
                                self.assertIn('\n"«text»\\•\t', body)
                                self.assertTrue(4096 < len(body.encode()) <= 8192)
                            self.assertNotIn('\x00', body)
                    if profile != 'mixed':
                        with self.assertRaises(ValueError):
                            archive.inspect_db(db, 107, 2)
            self.assertLess(data['short'], data['mixed'])
            self.assertLess(data['mixed'], data['long'])
            with self.assertRaises(ValueError):
                oracle.row_factory('invalid')

    @unittest.skipUnless(sys.platform in ('win32', 'linux') and platform.machine().lower() in ('amd64', 'x86_64')
                         and shutil.which('rustc') and shutil.which('cargo'), 'requires Rust and x86-64 counters')
    def test_real_readers_and_damaged_measurements(self):
        cached = subprocess.run(['cargo', 'metadata', '--offline', '--locked', '--format-version=1'],
                                cwd=bench.archive.PEER, capture_output=True, timeout=60)
        if cached.returncode and b'offline' in cached.stderr:
            self.skipTest('run cargo fetch --locked --manifest-path benchmarks/inbox/Cargo.toml first')
        self.assertEqual(cached.returncode, 0, cached.stderr)
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            args = Namespace(chats=2, per_chat=100, cycles=1, output=folder / 'report.json')
            bench.measure(folder, args)
            report = json.loads(args.output.read_bytes())
            self.assertEqual(tuple(report['cases']), ('import', 'replay', 'short-import', 'short-replay',
                                                       'long-import', 'long-replay'))
            self.assertEqual(tuple(report['databases']), ('mixed', 'short', 'long'))
            self.assertEqual(tuple(report['builds']), ('Sakust', 'Rust release', 'Rust slice'))
            self.assertEqual(report['runs'], 6)
            self.assertEqual(report['builds']['Rust release'], report['builds']['Rust slice'])
            for case in report['cases'].values():
                self.assertEqual(case['input']['rows'], 200)
                self.assertEqual(case['results']['Sakust']['heap']['live_bytes'], 0)
                for name, result in case['results'].items():
                    self.assertEqual('heap' in result, name == 'Sakust')
                    self.assertEqual(sorted(r['slot'] for r in result['samples']), [0, 0, 1, 1, 2, 2])
            imported, replay = report['cases']['import'], report['cases']['replay']
            result = ('cases', 'replay', 'results', 'Sakust')
            edits = [('schema', 'inbox/1'), ('baseline', bench.archive.REVISION), ('runs', True), ('cycles', 0),
                     ('warmups', []), ('order', 1, report['order'][0]), ('chats', 1), ('per_chat', 0),
                     ('sources', 'benchmarks/inbox/src/telegram.rs', '0' * 64),
                     ('sources', 'benchmarks/telegram_oracle.py', '1' * 64), ('source_db_sha256', 'bad'),
                     ('commands', 'Rust slice', 'import-telegram'), ('commands', 'Sakust', 'import'),
                     ('databases', 'mixed', 'bytes', 1), ('databases', 'short', 'sha256', 'bad'),
                     ('databases', 'long', 'bytes', 0), ('cases', 'short-import', 'input', 'profile', 'long'),
                     ('cases', 'long-replay', 'results', 'Rust slice', 'samples', []),
                     ('builds', 'Rust slice', 'executable_sha256', 'a' * 64),
                     ('builds', 'Rust release', 'executable_bytes', 1), ('builds', 'Rust release', 'sqlite', '3'),
                     ('builds', 'Sakust', 'cache_kib', 512), ('builds', 'Sakust', 'metered_c_sha256', 'b' * 64),
                     ('cases', 'import', 'input', 'sha256', 'c' * 64), ('cases', 'import', 'input', 'skipped', 0),
                     ('cases', 'replay', 'input', 'local_unread', False),
                     ('cases', 'replay', 'input', 'output_sha256', imported['input']['output_sha256']),
                     ('cases', 'import', 'results', 'Rust slice', 'heap', replay['results']['Sakust']['heap']),
                     (*result, 'samples', 0, 'cpu_ns', -1), (*result, 'samples', 1, 'slot', False),
                     (*result, 'samples', 2, 'round', 4), (*result, 'samples', 3, 'wall_ns', 0),
                     (*result, 'samples', 4, 'peak_rss_bytes', 0), (*result, 'samples', 5, 'output_sha256', 'd' * 64),
                     (*result, 'samples', imported['results']['Sakust']['samples']),
                     (*result, 'summary', 'median_ms', 0), (*result, 'summary', 'p95_ms', 0),
                     (*result, 'heap', 'live_bytes', 1), (*result, 'heap', 'calls', 0),
                     (*result, 'heap', 'requested_bytes', 1), (*result, 'heap', 'peak_bytes', -1)]
            with patch.object(bench.archive, 'emitted', return_value=bench.digest(folder / 'current.c')):
                bench.verify(report, folder)
                for *keys, value in edits:
                    damaged = deepcopy(report)
                    obj = damaged
                    for key in keys[:-1]:
                        obj = obj[key]
                    obj[keys[-1]] = value
                    with self.subTest(keys=keys), self.assertRaises(ValueError):
                        bench.verify(damaged, folder)
