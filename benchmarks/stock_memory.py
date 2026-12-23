"""Bound total live allocation requests across the two stock_diff threads."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.compiler import compile_source_file


# The original single-threaded meter also measures GC benchmark binaries.
# Keep it unchanged; serialize every entry, including realloc and free after
# ownership moves to the caller. meter_zero calls the unlocked resize itself.
LOCKED = r'''
#undef malloc
#undef calloc
#undef realloc
#undef free
#ifdef _WIN32
#include <windows.h>
static SRWLOCK guard = SRWLOCK_INIT;
static void enter(void) { AcquireSRWLockExclusive(&guard); }
static void leave(void) { ReleaseSRWLockExclusive(&guard); }
#else
#include <pthread.h>
static pthread_mutex_t guard = PTHREAD_MUTEX_INITIALIZER;
static void enter(void) { if (pthread_mutex_lock(&guard)) abort(); }
static void leave(void) { if (pthread_mutex_unlock(&guard)) abort(); }
#endif
static void *locked_resize(void *p, size_t n) {
    enter(); void *out = meter_resize(p, n); leave(); return out;
}
static void *locked_zero(size_t count, size_t size) {
    enter(); void *out = meter_zero(count, size); leave(); return out;
}
static void locked_free(void *p) { enter(); meter_free(p); leave(); }
#define malloc(n) locked_resize(NULL, n)
#define realloc locked_resize
#define calloc locked_zero
#define free locked_free
'''


def main():
    program = compile_source_file(ROOT / 'examples/stock_diff.sak')
    meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
    with tempfile.TemporaryDirectory(prefix='stock memory ') as temp:
        work = Path(temp)
        c, app = work / 'stock.c', work / 'stock.exe'
        for i, name in enumerate(('old', 'new')):
            with (work / name).open('wb') as stream:
                for key in range(128):
                    line = f'{{"item":"{key}","stock":{i if key == 127 else 0}}}'.encode()
                    stream.write(line.ljust(65536) + b'\n')
        (work / 'invalid').write_bytes(b'{}\n')
        print('bytes per snapshot:', (work / 'old').stat().st_size)
        for mode in ('normal', 'stress'):
            prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n'
            if mode == 'stress':
                prefix += '#define SK_GC_STRESS 1\n'
            c.write_text(prefix + meter + '\n' + LOCKED + program.emit_c(), 'ascii')
            program.link(c, app, 'native', ())
            for before, after, code in [('old', 'new', 0), ('old', 'invalid', 1), ('invalid', 'new', 1)]:
                run = subprocess.run([app, before, after], capture_output=True, cwd=work, timeout=60)
                error = b'"invalid": line 1: expected nonempty item string\n' if code else b''
                want = b'' if code else b'{"item":"127","before":0,"after":1}\n'
                match = re.fullmatch(re.escape(error) + rb'heap peak=(\d+) live=0\s*', run.stderr)
                if run.returncode != code or run.stdout != want or not match or not 0 < int(match[1]) <= 2**21:
                    raise ValueError((mode, before, after, run.returncode, run.stdout[:80], run.stderr[:180]))
                print(mode, before, after, run.stderr.splitlines()[-1].decode())


if __name__ == '__main__':
    main()
