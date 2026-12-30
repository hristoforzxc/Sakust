"""Small standard-library client and two-connection demo for relay.sak."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import math
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
from threading import Lock
import time
from typing import NamedTuple


DEFAULT = Path(__file__).resolve().parent / ('relay.exe' if os.name == 'nt' else 'relay')
SIZE = struct.Struct('>I')
EVENT = struct.Struct('<IIII')
NUMBER = struct.Struct('<I')
ROW = struct.Struct('<II')
LIMIT = 1 << 20


class Rejected(ValueError):
    """A complete application error. The next request can use the same socket."""


def uint(value, lo=0, hi=0xffffffff):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f'expected {lo}..{hi}')
    return value


class Event(NamedTuple):
    chat: int
    seq: int
    kind: int  # 0 incoming, 1 outgoing, 2 read receipt
    text: str = ''
    attachment: bytes = b''

    def encode(self):
        uint(self.chat, 0, 32767)
        uint(self.seq, 1)
        uint(self.kind, 0, 2)
        if not isinstance(self.text, str) or '\x00' in self.text or not isinstance(self.attachment, bytes):
            raise ValueError('expected text without NUL and a bytes attachment')
        if self.kind == 2:
            if self.text or self.attachment:
                raise ValueError('read receipts have no body')
            body = b''
        else:
            if not self.text and not self.attachment:
                raise ValueError('expected text or an attachment')
            if len(self.text) + len(self.attachment) > LIMIT - 21:
                raise ValueError('event too large')
            text = self.text.encode('utf-8')
            if len(text) + len(self.attachment) > LIMIT - 21:
                raise ValueError('event too large')
            body = NUMBER.pack(len(text)) + text + self.attachment
        return EVENT.pack(self.chat, self.seq, self.kind, len(body)) + body


def decode_page(body, chat, after, limit):
    pos, rows = 0, []
    while pos < len(body):
        if len(rows) == limit or len(body) - pos < EVENT.size:
            raise OSError('invalid event page')
        owner, seq, kind, size = EVENT.unpack_from(body, pos)
        pos += EVENT.size
        if owner != chat or seq != after + len(rows) + 1 or size > len(body) - pos:
            raise OSError('invalid sequence or size')
        if kind == 2 and size == 0:
            item = Event(owner, seq, kind)
        elif kind in (0, 1) and size > NUMBER.size:
            n, = NUMBER.unpack_from(body, pos)
            if n > size - NUMBER.size:
                raise OSError('invalid text length')
            cut = pos + NUMBER.size + n
            text = body[pos + NUMBER.size:cut].decode('utf-8')
            if '\x00' in text:
                raise OSError('unexpected NUL')
            item = Event(owner, seq, kind, text, body[cut:pos + size])
        else:
            raise OSError('invalid event type or body')
        rows.append(item)
        pos += size
    return rows


class Client:
    """One connection. Requests share a lock and use one deadline per exchange."""

    def __init__(self, port, *, timeout=10):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('expected a positive timeout')
        self._lock = Lock()
        self._timeout = timeout
        self._socket = socket.create_connection(('127.0.0.1', uint(port, 1, 65535)), timeout)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self._lock:
            self._socket.close()

    def _receive(self, size, deadline):
        data = bytearray(size)
        at = 0
        while at < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('relay reply timeout')
            self._socket.settimeout(remaining)
            count = self._socket.recv_into(memoryview(data)[at:])
            if not count:
                raise EOFError('truncated relay reply')
            at += count
        return bytes(data)

    def _exchange(self, data, decode):
        if not 1 <= len(data) <= LIMIT:
            raise ValueError('invalid request size')
        with self._lock:
            deadline = time.monotonic() + self._timeout
            try:
                self._socket.settimeout(self._timeout)
                self._socket.sendall(SIZE.pack(len(data)) + data)
                size, = SIZE.unpack(self._receive(SIZE.size, deadline))
                if not 1 <= size <= LIMIT:
                    raise OSError('invalid reply size')
                response = self._receive(size, deadline)
                if response[0] == 1:
                    raise Rejected(response[1:].decode('utf-8'))
                if response[0] != 0:
                    raise OSError('unexpected reply code')
                return decode(response[1:])
            except Rejected:
                raise
            except BaseException:
                # A broken stream can have a committed but unacknowledged write.
                # The caller can reconnect and replay the exact same batch.
                self._socket.close()
                raise

    def append(self, events):
        data, count = bytearray([1]), 0
        for event in events:
            if count >= 256 or not isinstance(event, Event):
                raise ValueError('expected 1..256 events')
            packet = event.encode()
            if len(packet) > LIMIT - len(data):
                raise ValueError('batch too large')
            data.extend(packet)
            count += 1
        if not count:
            raise ValueError('empty batch')

        def decode(body):
            if len(body) != NUMBER.size or NUMBER.unpack(body)[0] > count:
                raise OSError('invalid accepted count')
            return NUMBER.unpack(body)[0]

        return self._exchange(data, decode)

    def pull(self, chat, after=0, limit=256):
        data = struct.pack('<BIII', 2, uint(chat, 0, 32767), uint(after), uint(limit, 1, 256))
        return self._exchange(data, lambda body: decode_page(body, chat, after, limit))

    def snapshot(self):
        def decode(body):
            if not 1 <= len(body) // ROW.size <= 32768 or len(body) % ROW.size:
                raise OSError('invalid snapshot size')
            pairs = list(ROW.iter_unpack(body))
            if any(unread > last for last, unread in pairs):
                raise OSError('invalid unread count')
            return pairs

        return self._exchange(b'\x03', decode)


def demo(executable):
    with tempfile.TemporaryDirectory(prefix='sakust relay ') as tmp:
        db = Path(tmp) / 'history.sqlite'
        with subprocess.Popen([executable, 'serve', db, '2', '0', '1000'], stdout=subprocess.PIPE) as child:
            try:
                with ThreadPoolExecutor(1) as reader:
                    port_line = reader.submit(child.stdout.readline, 32)
                    try:
                        port = int(port_line.result(10))
                    except BaseException:
                        child.kill()
                        raise
                with Client(port) as phone, Client(port) as laptop:
                    batch = [Event(0, 1, 0, 'Привет 🌍', b'\x00\xff'), Event(1, 1, 1, 'sent')]
                    print('accepted', phone.append(batch))
                    print('replayed', laptop.append(batch))
                    try:
                        phone.append([Event(0, 2, 2), Event(1, 3, 0, 'gap')])
                    except Rejected as exc:
                        print(exc)
                    print('after rollback', laptop.snapshot())
                    item, = laptop.pull(0)
                    print(item.text, item.attachment.hex())
                    print('receipt', laptop.append([Event(0, 2, 2)]))
                    print('after receipt', phone.snapshot())
                if child.wait(timeout=10):
                    raise RuntimeError('relay failed')
            finally:
                if child.poll() is None:
                    child.kill()
        subprocess.run([executable, 'verify', db, '2'], check=True, timeout=10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=DEFAULT)
    demo(parser.parse_args().exe.resolve())
