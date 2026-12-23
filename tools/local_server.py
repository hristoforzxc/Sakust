"""Run a finite Sakust server that announces its OS-assigned loopback port."""

from contextlib import contextmanager
import re
import subprocess
import threading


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
