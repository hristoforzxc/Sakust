"""Measure one CLI invocation. Keep OS peak counters, never poll for a sampled peak."""

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile
from time import perf_counter_ns


@dataclass(frozen=True)
class Sample:
    wall_ns: int
    cpu_ns: int
    peak_rss_bytes: int | None
    peak_commit_bytes: int | None


if sys.platform == 'win32':
    import ctypes as ct
    from ctypes.wintypes import BOOL, DWORD, HANDLE, FILETIME

    class Memory(ct.Structure):
        _fields_ = [('cb', DWORD), ('faults', DWORD)] + [
            (k, ct.c_size_t) for k in ('peak_ws', 'ws', 'peak_paged', 'paged',
                                      'peak_nonpaged', 'nonpaged', 'commit', 'peak_commit')]

    counters = ct.WinDLL('psapi', use_last_error=True).GetProcessMemoryInfo
    counters.argtypes = [HANDLE, ct.POINTER(Memory), DWORD]
    counters.restype = BOOL
    times = ct.WinDLL('kernel32', use_last_error=True).GetProcessTimes
    times.argtypes = [HANDLE] + [ct.POINTER(FILETIME)] * 4
    times.restype = BOOL

    def ticks(stamp):
        return (stamp.dwHighDateTime << 32) | stamp.dwLowDateTime

    def measure(child, start, timeout):
        child.wait(timeout=timeout)
        wall = perf_counter_ns() - start
        # Windows keeps the peak (but not the current usage) on the retained handle.
        handle = int(child._handle)
        m = Memory(ct.sizeof(Memory))
        created, exited, kernel, user = (FILETIME() for _ in range(4))
        if not counters(handle, ct.byref(m), m.cb) or not times(
                handle, ct.byref(created), ct.byref(exited), ct.byref(kernel), ct.byref(user)):
            raise ct.WinError(ct.get_last_error())
        if not m.peak_ws or not m.peak_commit:
            raise RuntimeError('missing Windows memory counters')
        return Sample(wall, (ticks(kernel) + ticks(user)) * 100, m.peak_ws, m.peak_commit)

    def run(command, out, err, timeout, stdin, *, interact=None):
        start = perf_counter_ns()
        with subprocess.Popen(command, stdin=stdin, stdout=out, stderr=err) as child:
            try:
                if interact is not None:
                    interact(child)
                return measure(child, start, timeout), child.returncode
            except BaseException:
                child.kill()
                child.wait()
                raise

elif sys.platform == 'linux':
    import atexit
    from functools import cache
    import signal
    from tempfile import TemporaryDirectory

    @cache
    def launcher():
        work = TemporaryDirectory(prefix='sakust-sampler-')
        atexit.register(work.cleanup)
        binary = Path(work.name).resolve() / 'measure'
        subprocess.run([os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-O2',
                        Path(__file__).with_suffix('.c'), '-o', binary], check=True, timeout=60)
        return binary

    def run(command, out, err, timeout, stdin, *, interact=None):
        if not os.path.isabs(command[0]):
            raise ValueError('use the absolute path of the executable')
        with TemporaryFile() as counters:
            fd = counters.fileno()
            with subprocess.Popen([launcher(), str(fd), *command], stdin=stdin, stdout=out,
                                  stderr=err, pass_fds=(fd,), start_new_session=True) as child:
                try:
                    if interact is not None:
                        interact(child)
                    status = child.wait(timeout=timeout)
                except BaseException:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
                    raise
            counters.seek(0)
            result = counters.read(128).split()
            if len(result) != 3:
                err.seek(0)
                raise RuntimeError(('Linux measurement failed', status, err.read(512)))
            wall, cpu, rss_kib = map(int, result)
            return Sample(wall, cpu, rss_kib * 1024 or None, None), status


def sample(command: list[Path | str], expected: bytes, *, timeout=120, stdin=subprocess.DEVNULL) -> Sample:
    if sys.platform not in ('win32', 'linux'):
        raise RuntimeError('peak memory measurement requires Windows or Linux')
    # File capture prevents a blocked pipe from changing the child's timing.
    with TemporaryFile() as out, TemporaryFile() as err:
        metrics, status = run(command, out, err, timeout, stdin)
        out.seek(0)
        err.seek(0)
        actual, error = out.read(len(expected) + 1), err.read(512)
        if status or error or actual != expected:
            raise RuntimeError((Path(command[0]).name, status, error, actual[:120], expected[:120]))
    return metrics
