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

elif sys.platform == 'linux':
    import select

    def measure(child, start, timeout):
        # Wait for exit, then reap this particular child exactly once with wait4.
        fd = os.pidfd_open(child.pid)
        try:
            if not select.select([fd], [], [], timeout)[0]:
                raise subprocess.TimeoutExpired(child.args, timeout)
        finally:
            os.close(fd)
        _, status, usage = os.wait4(child.pid, 0)
        child.returncode = os.waitstatus_to_exitcode(status)
        return Sample(perf_counter_ns() - start, round((usage.ru_stime + usage.ru_utime) * 1e9),
                      usage.ru_maxrss * 1024 or None, None)


def sample(command: list[Path | str], expected: bytes, *, timeout=120) -> Sample:
    if sys.platform not in ('win32', 'linux'):
        raise RuntimeError('peak memory measurement requires Windows or Linux with pidfd_open')
    if sys.platform == 'linux' and not os.path.isabs(command[0]):
        raise ValueError('use the absolute path of the executable')
    # File capture avoids a pipe filling before wait4. Spawn directly on Linux to
    # avoid inheriting a copy of the Python harness heap in a forked process.
    with TemporaryFile() as out, TemporaryFile() as err:
        start = perf_counter_ns()
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                              close_fds=sys.platform == 'win32') as child:
            try:
                metrics = measure(child, start, timeout)
            except BaseException:
                child.kill()
                child.wait()
                raise
        out.seek(0)
        err.seek(0)
        actual, error = out.read(len(expected) + 1), err.read(512)
        if child.returncode or error or actual != expected:
            raise RuntimeError((Path(command[0]).name, child.returncode, error, actual[:120], expected[:120]))
    return metrics
