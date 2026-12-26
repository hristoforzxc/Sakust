"""Synchronous client for a local Sakust worker. No third-party dependencies."""

from concurrent.futures import ThreadPoolExecutor
import math
import os
from pathlib import Path
import struct
import subprocess
from threading import Lock


DEFAULT = Path(__file__).resolve().parent / ('worker.exe' if os.name == 'nt' else 'worker')
HEADER = struct.Struct('<II')
COUNT = struct.Struct('<I')
CHAT = struct.Struct('<H')
EVENT = struct.Struct('<IIII')
MAX_BODY = 16 * 1024 * 1024


class Rejected(ValueError):
    """The worker rejected a complete request and kept the previous state."""


class Client:
    """One worker per client. Requests are serialized, including shutdown."""

    def __init__(self, chats, executable=DEFAULT, *, timeout=10):
        if type(chats) is not int or not 1 <= chats <= 32768:
            raise ValueError('expected 1..32768 chats')
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('expected a positive timeout')
        self._chats = chats
        self._timeout = timeout
        self._lock = Lock()
        # One deadline covers writing a large request as well as reading the reply.
        self._io = ThreadPoolExecutor(max_workers=1)
        self._process = subprocess.Popen([executable, str(chats)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._closed = False

    def _exchange(self, command, data, expected):
        child = self._process
        child.stdin.write(HEADER.pack(command, len(data)))
        child.stdin.write(data)
        child.stdin.flush()
        header = child.stdout.read(HEADER.size)
        if len(header) != HEADER.size:
            raise EOFError('missing worker reply')
        status, size = HEADER.unpack(header)
        if not (status == 0 and size == expected or status == 1 and 0 < size <= 4096):
            raise OSError('invalid worker reply')
        body = child.stdout.read(size)
        if len(body) != size:
            raise EOFError('truncated worker reply')
        if status:
            raise Rejected(body.decode('utf-8'))
        return body

    def _finish(self):
        self._closed = True
        child = self._process
        if child.poll() is None:
            child.kill()
        child.wait()
        self._io.shutdown(wait=True)
        child.stdout.close()
        try:
            child.stdin.close()
        except BrokenPipeError:
            pass

    def _call(self, command, data=b'', expected=0):
        if not isinstance(data, bytes):
            raise TypeError('expected bytes')
        if len(data) > MAX_BODY:
            raise ValueError('request exceeds 16 MiB')
        with self._lock:
            if self._closed:
                raise RuntimeError('worker closed')
            try:
                return self._io.submit(self._exchange, command, data, expected).result(self._timeout)
            except Rejected:
                raise
            except BaseException:
                # After a transport failure the reply boundary is unknown.
                self._finish()
                raise

    def apply(self, events, *, contiguous=True):
        if type(contiguous) is not bool:
            raise TypeError('expected a boolean')
        return COUNT.unpack(self._call(1 if contiguous else 2, events, COUNT.size))[0]

    def pending(self, chat):
        if type(chat) is not int or not 0 <= chat < self._chats:
            raise ValueError('chat out of range')
        return COUNT.unpack(self._call(3, CHAT.pack(chat), COUNT.size))[0]

    def snapshot(self):
        return self._call(4, expected=8 * self._chats)

    def restore(self, snapshot):
        self._call(5, snapshot)

    def close(self):
        with self._lock:
            if self._closed:
                return
            try:
                self._io.submit(self._exchange, 0, b'', 0).result(self._timeout)
                self._process.wait(timeout=self._timeout)
                if self._process.returncode:
                    raise OSError(f'worker exited with code {self._process.returncode}')
            finally:
                self._finish()

    def __enter__(self):
        return self

    def __exit__(self, kind, error, traceback):
        if kind is None:
            self.close()
        elif not self._closed:
            with self._lock:
                self._finish()


def main():
    first = EVENT.pack(0, 1, 0, 120)
    second = EVENT.pack(1, 1, 0, 8)
    with Client(2) as client:
        print('accepted', client.apply(first + second + first))
        before = client.snapshot()
        try:
            client.apply(EVENT.pack(0, 2, 2, 0) + EVENT.pack(1, 3, 0, 42))
        except Rejected as error:
            print(error)
        print('after rollback', client.pending(0), client.pending(1))
    with Client(2) as client:
        client.restore(before)
        client.apply(EVENT.pack(0, 2, 2, 0))
        print('after restart', client.pending(0), client.pending(1))


if __name__ == '__main__':
    main()
