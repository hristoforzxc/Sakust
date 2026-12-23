"""Run a finite Sakust server that announces its OS-assigned loopback port."""

from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse
import re
import socket
import subprocess
import threading


def overlap(url, upload, data, expected, probe, ready):
    """Release the final byte only after the other client receives its reply."""
    body = data.encode()
    if len(body) < 2:
        raise ValueError('an overlap case needs two nonempty body fragments')
    with socket.create_connection(('127.0.0.1', int(url.rsplit(':', 1)[1])), timeout=5) as slow:
        head = f'POST {upload} HTTP/1.0\r\nContent-Length: {len(body)}\r\n\r\n'.encode('ascii')
        slow.sendall(head + body[:-1])
        fast = HTTPConnection(url.removeprefix('http://'), timeout=5)
        try:
            fast.request('GET', probe)
            with fast.getresponse() as response:
                result = response.read()
                if (response.status, result) != (200, ready.encode()):
                    raise ValueError((probe, response.status, result[:80]))
        finally:
            fast.close()
        slow.sendall(body[-1:])
        with HTTPResponse(slow) as response:
            response.begin()
            result = response.read()
            if (response.status, result) != (200, expected.encode()):
                raise ValueError((upload, response.status, result[:80]))


@contextmanager
def running(*command, cwd=None):
    with subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as server:
        # readline on a pipe has no portable timeout. End the child on failure
        # so a missing flush cannot hang the suite on either platform.
        ready = []
        reader = threading.Thread(target=lambda: ready.append(server.stdout.readline(128)), daemon=True)
        reader.start()
        try:
            reader.join(10)
            if not ready or not re.fullmatch(rb'http://127\.0\.0\.1:[1-9][0-9]{0,4}\n', ready[0]):
                server.kill()
                reader.join(2)
                raise RuntimeError(('missing server URL', ready, server.stderr.read(1024)))
            yield ready[0].decode('ascii').rstrip()
            out, err = server.communicate(timeout=10)
            if server.returncode or out or err:
                raise RuntimeError(('server failed', server.returncode, out[:512], err[:1024]))
        finally:
            if server.poll() is None:
                server.kill()
                server.wait(timeout=5)
