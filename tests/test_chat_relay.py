"""End-to-end protocol, persistence and recovery tests for the local relay."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import random
import socket
import sqlite3
import struct
import subprocess
import tempfile
import threading
import unittest

from sakust.compiler import build_executable, compile_source_file
from test_tcp import line, process, recv_exact


APP = Path(__file__).resolve().parents[1] / 'examples/chat_sync'
SPEC = spec_from_file_location('relay_client', APP / 'relay_client.py')
relay = module_from_spec(SPEC)
SPEC.loader.exec_module(relay)
Client, Event, Rejected = relay.Client, relay.Event, relay.Rejected
SIZE = struct.Struct('>I')
ENTRY = struct.Struct('<IIII')
LIMIT = 1 << 20


def wire(body):
    return SIZE.pack(len(body)) + body


def exchange(sock, request):
    sock.sendall(wire(request))
    size, = SIZE.unpack(recv_exact(sock, 4))
    if not 1 <= size <= LIMIT:
        raise AssertionError(size)
    return bytes(recv_exact(sock, size))


def packet(event):
    # Independent layout for comparing the bytes stored and returned.
    text = event.text.encode('utf8')
    body = b'' if event.kind == 2 else struct.pack('<I', len(text)) + text + event.attachment
    return ENTRY.pack(event.chat, event.seq, event.kind, len(body)) + body


class RelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust relay binary ')
        cls.addClassCleanup(tmp.cleanup)
        app = compile_source_file(APP / 'relay.sak')
        cls.exe = build_executable(app, Path(tmp.name) / 'relay.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust relay db ')
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'history.sqlite'

    @contextmanager
    def serve(self, chats=3):
        with process(self.exe, 'serve', self.db, str(chats), '0', '500') as child:
            port = int(line(child))
            with Client(port):  # Keep the service alive between client generations.
                yield port

    def verify(self, rows, chats=3):
        result = subprocess.run([self.exe, 'verify', self.db, str(chats)], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f'verified {rows} events in {chats} chats'.encode())
        self.assertEqual(result.stderr, b'')

    def reject(self, *args):
        result = subprocess.run([self.exe, *map(str, args)], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1, (args, result.stdout, result.stderr))
        self.assertEqual(result.stdout, b'')
        self.assertTrue(result.stderr)
        return result.stderr

    def test_delivery_replay_and_rollback_between_connections(self):
        first = Event(0, 1, 0, 'Привет, мир 🌍', b'\x00\xff\x00')
        second = Event(1, 1, 1, '', bytes(range(256)))
        third = Event(0, 2, 0, '中\n日本語')
        with self.serve() as port, Client(port) as phone, Client(port) as tablet:
            self.assertEqual(phone.snapshot(), [(0, 0)] * 3)
            self.assertEqual(phone.append([first, first, second]), 2)
            self.assertEqual(tablet.append([second, first]), 0)
            self.assertEqual(tablet.pull(0), [first])
            self.assertEqual(phone.pull(1), [second])
            for bad, reason in [(Event(1, 3, 0, 'gap'), 'gap'),
                                (first._replace(attachment=b'different'), 'conflicting'),
                                (third._replace(text='new'), 'conflicting'),
                                (Event(3, 1, 2), 'invalid event')]:
                with self.assertRaisesRegex(Rejected, reason):
                    phone.append([third, bad])
                self.assertEqual(tablet.pull(0, 1), [])
                self.assertEqual(phone.snapshot(), [(1, 1), (1, 0), (0, 0)])
            self.assertEqual(tablet.append([third, first, third]), 1)
            self.assertEqual(phone.snapshot()[0], (2, 2))
            self.assertEqual(phone.append([Event(0, 3, 2)]), 1)
            self.assertEqual(tablet.snapshot(), [(3, 0), (1, 0), (0, 0)])
        self.verify(4)

    def test_model_random_pages_and_exact_log_bytes_after_restart(self):
        rng = random.Random(60403)
        chats = 11
        history = [[] for _ in range(chats)]
        unread = [0] * chats
        for _ in range(2):
            with self.serve(chats) as port, Client(port) as client:
                for turn in range(24):
                    batch = []
                    accepted = 0
                    for _ in range(rng.randint(1, 58)):
                        chat = rng.randrange(chats)
                        rows = history[chat]
                        if rows and rng.randrange(5) == 0:
                            batch.append(rng.choice(rows))
                            continue
                        seq, kind = len(rows) + 1, rng.choice((0, 0, 0, 1, 2))
                        item = Event(chat, seq, kind)
                        if kind != 2:
                            item = item._replace(text=f'{chat}/{seq} 👋', attachment=rng.randbytes(rng.randrange(100)))
                        if kind == 0:
                            unread[chat] += 1
                        if kind == 2:
                            unread[chat] = 0
                        rows.append(item)
                        batch.append(item)
                        accepted += 1
                    self.assertEqual(client.append(batch), accepted)
                    if turn % 4 == 0:
                        self.assertEqual(client.append(batch), 0)
                    self.assertEqual(client.snapshot(), [(len(items), unread[i]) for i, items in enumerate(history)])
                for chat, items in enumerate(history):
                    page = []
                    while len(page) < len(items):
                        limit = rng.randint(1, 40)
                        chunk = client.pull(chat, len(page), limit)
                        self.assertEqual(chunk, items[len(page):len(page) + limit])
                        page.extend(chunk)
                    self.assertEqual(client.pull(chat, len(items)), [])
                    self.assertEqual(client.pull(chat, 0xffffffff), [])
            self.verify(sum(map(len, history)), chats)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                observed = db.execute('SELECT packet FROM events ORDER BY chat,seq').fetchall()
                self.assertEqual(observed, [(packet(event),) for rows in history for event in rows])

    def test_exact_one_mebibyte_and_page_cut_before_large_event(self):
        big = Event(0, 1, 0, '🌍', random.Random(16).randbytes(LIMIT - 25))
        other = Event(0, 2, 2)
        self.assertEqual(1 + len(packet(big)), LIMIT)
        with self.serve() as port, Client(port) as client:
            with self.assertRaises(ValueError):
                client.append([big._replace(attachment=big.attachment + b'x')])
            with self.assertRaises(ValueError):
                client.append([big, other])
            self.assertEqual(client.append([big]), 1)
            self.assertEqual(client.append([big]), 0)
            self.assertEqual(client.append([other]), 1)
            self.assertEqual(client.pull(0), [big])
            self.assertEqual(client.pull(0, 1), [other])
            rows = [Event(2, i + 1, 2) for i in range(256)]
            self.assertEqual(client.append(rows), 256)
            self.assertEqual(client.pull(2), rows)
            with self.assertRaises(ValueError):
                client.append(rows + rows[:1])
        self.verify(258)

    def test_malformed_commands_are_atomic_and_do_not_desynchronize_the_socket(self):
        valid = packet(Event(0, 1, 2))
        bad = [b'', b'\xff', b'\x01', b'\x02', b'\x03a', b'\x01' + valid * 257]
        bad.extend(b'\x02' + struct.pack('<III', *fields) for fields in [(3, 0, 1), (0, 0, 0), (0, 0, 257)])
        for tail in [b'\x00', ENTRY.pack(0, 2, 2, 1) + b'x', ENTRY.pack(0, 0, 2, 0),
                     ENTRY.pack(0, 2, 3, 0), ENTRY.pack(0, 2, 0, 0xffffffff),
                     ENTRY.pack(0, 2, 1, 4) + bytes(4), ENTRY.pack(0, 2, 0, 5) + struct.pack('<I', 3) + b'x',
                     ENTRY.pack(0, 2, 0, 5) + struct.pack('<I', 1) + b'\xff',
                     ENTRY.pack(0, 2, 0, 5) + struct.pack('<I', 1) + b'\x00']:
            bad.append(b'\x01' + valid + tail)
        with self.serve() as port:
            with socket.create_connection(('127.0.0.1', port), timeout=10) as sock:
                for command in bad:
                    answer = exchange(sock, command)
                    self.assertEqual(answer[0], 1, (command[:42], answer[:42]))
                    self.assertTrue(answer[1:].decode('utf8'))
                    self.assertEqual(exchange(sock, b'\x03'), bytes(25))
                self.assertEqual(exchange(sock, b'\x01' + valid), b'\x00\x01\x00\x00\x00')
            for incomplete in (SIZE.pack(LIMIT + 1), b'\x00', wire(b'\x01' + valid)[:-1]):
                with socket.create_connection(('127.0.0.1', port), timeout=10) as sock:
                    sock.sendall(incomplete)
                    sock.shutdown(socket.SHUT_WR)
                    self.assertEqual(sock.recv(1), b'')
            with Client(port) as other:
                self.assertEqual(other.pull(0), [Event(0, 1, 2)])
        self.verify(1)

    def test_concurrent_delivery_busy_database_and_retry(self):
        count = 16
        batch = [Event(i % 3, i // 3 + 1, 0, f'item {i}') for i in range(72)]
        barrier = threading.Barrier(count, timeout=15)
        with self.serve() as port, Client(port) as observer:
            with closing(sqlite3.connect(self.db)) as locked:
                locked.execute('BEGIN IMMEDIATE')
                with self.assertRaises(Rejected):
                    observer.append(batch)
                locked.rollback()
            self.assertEqual(observer.snapshot(), [(0, 0)] * 3)

            def send(_):
                with Client(port, timeout=25) as client:
                    barrier.wait()
                    return client.append(batch)

            with ThreadPoolExecutor(count) as pool:
                results = list(pool.map(send, range(count)))
            self.assertEqual(sorted(results), [0] * (count - 1) + [len(batch)])
            self.assertEqual(observer.snapshot(), [(24, 24)] * 3)
            self.assertEqual(observer.pull(1), batch[1::3])
        self.verify(72)

    def test_acknowledged_write_survives_forced_stop_and_partial_next_frame(self):
        item = Event(1, 1, 0, 'committed', b'\x00\xff')
        with subprocess.Popen([self.exe, 'serve', self.db, '3'],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                port = int(line(child))
                with Client(port) as client, socket.create_connection(('127.0.0.1', port), timeout=10) as peer:
                    self.assertEqual(client.append([item]), 1)
                    peer.sendall(wire(b'\x01' + packet(Event(1, 2, 2)))[:-1])
                    self.assertEqual(client.pull(1), [item])
                    child.kill()
                    child.wait(timeout=10)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
        self.verify(1)
        with self.serve() as port, Client(port) as client:
            self.assertEqual(client.append([item]), 0)
            self.assertEqual(client.append([Event(1, 2, 2)]), 1)
            self.assertEqual(client.snapshot(), [(0, 0), (2, 0), (0, 0)])
        self.verify(2)

    def test_unrelated_files_mismatched_counts_and_corrupt_rows(self):
        self.reject('verify', self.db, 3)
        self.assertFalse(self.db.exists())
        for args in [('serve', self.db, 0), ('serve', self.db, 32769), ('serve', self.db, 1, 65536),
                     ('serve', self.db, 1, 0, -1), ('verify', self.db, 3, 0), ('other', self.db, 3)]:
            self.reject(*args)
        self.assertFalse(self.db.exists())
        foreign = self.db.with_name('other.sqlite')
        with closing(sqlite3.connect(foreign)) as db:
            db.execute('CREATE TABLE other(value TEXT)')
            db.execute("INSERT INTO other VALUES ('keep')")
            db.commit()
        original = foreign.read_bytes()
        self.reject('serve', foreign, 3, 0, 100)
        self.reject('verify', foreign, 3)
        self.assertEqual(foreign.read_bytes(), original)
        original_event = Event(0, 1, 0, 'ok')
        with self.serve() as port, Client(port) as client:
            client.append([original_event, Event(0, 2, 2)])
        self.reject('serve', self.db, 4, 0, 100)
        self.reject('verify', self.db, 2)
        original = self.db.read_bytes()
        for sql, args in [
            ('UPDATE state SET snapshot=?', (bytes(24),)),
            ('UPDATE state SET snapshot=?', (struct.pack('<II', 2, 3) + bytes(16),)),
            ('UPDATE state SET snapshot=?', (bytes(4),)),
            ('DELETE FROM events WHERE seq=1', ()),
            ('UPDATE events SET packet=? WHERE seq=1', (packet(original_event._replace(chat=1)),)),
            ('UPDATE events SET packet=? WHERE seq=1', (packet(original_event)[:-1] + b'\xff',)),
            ('PRAGMA user_version=2', ()),
            ('PRAGMA application_id=0', ()),
        ]:
            with self.subTest(sql=sql):
                self.db.write_bytes(original)
                with closing(sqlite3.connect(self.db)) as db:
                    db.execute(sql, args)
                    db.commit()
                before = self.db.read_bytes()
                self.reject('verify', self.db, 3)
                self.assertEqual(self.db.read_bytes(), before)
        self.db.write_bytes(original)
        self.verify(2)

    def test_client_input_and_malformed_page_validation(self):
        for item in [Event(-1, 1, 2), Event(32768, 1, 2), Event(0, 0, 2), Event(0, True, 2),
                     Event(0, 2, 3), Event(0, 1, 0), Event(0, 1, 2, 'oops'), Event(1, 1, 0, 'a\0b'),
                     Event(0, 1, 1, 'text', 'not bytes')]:
            with self.assertRaises(ValueError):
                item.encode()
        valid = packet(Event(0, 1, 2))
        for data in [b'?', valid + valid, valid[:-1], packet(Event(1, 1, 2)), packet(Event(0, 2, 2)),
                     ENTRY.pack(0, 1, 1, 6) + b'\x03\x00\x00\x00ab', ENTRY.pack(0, 1, 3, 0)]:
            with self.assertRaises(OSError):
                relay.decode_page(data, 0, 0, 1)
