"""Measure CSV totals with a fixed group count, then with more key bytes than the heap budget."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.compiler import compile_source_file


def distinct(root, meter):
    keys = [f'{n:05d}'.encode() + b'x' * 256 for n in range(8193)]
    header = b'group,amount\n'
    data = header + b''.join(k + b',1\n' for k in keys) + keys[0] + b',-2\n' + keys[-1] + b',4'
    want = header + keys[0] + b',-1\n' + b''.join(k + b',1\n' for k in keys[1:-1]) + keys[-1] + b',5\n'
    print('groups', len(keys), 'key_bytes', sum(map(len, keys)), 'input_bytes', len(data))
    for name in ('csv_totals', 'csv_totals_db'):
        program = compile_source_file(ROOT / 'examples' / (name + '.sak'))
        source, exe = root / (name + '.c'), root / (name + '.exe')
        flags = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        source.write_text(flags + meter + '\n' + program.emit_c(), encoding='ascii')
        program.link(source, exe, 'native', ())
        args = [] if name == 'csv_totals' else ['-', 'out.csv']
        run = subprocess.run([exe, *args], input=data, cwd=root, capture_output=True, timeout=90)
        print(name, 'exit', run.returncode, run.stderr.decode().strip())
        if args:
            if (run.returncode or run.stdout or not re.fullmatch(rb'heap peak=\d+ live=0\s*', run.stderr)
                    or (root / 'out.csv').read_bytes() != want):
                raise ValueError('wrong paged CSV report or heap balance')
        elif run.returncode != 70 or run.stdout or b'out of memory' not in run.stderr:
            raise ValueError('expected the in-memory map to exhaust the budget before printing')


def main():
    program = compile_source_file(ROOT / 'examples/csv_totals.sak')
    meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
    padded = b'group,amount\r\n' + b''.join(f'g{i},'.encode() + b' ' * 65536 + b'1\r\n' for i in range(64))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, exe = root / 'totals.c', root / 'totals.exe'
        print('gc source repeats input_bytes peak_bytes final_bytes')
        for mode in ('normal', 'stress'):
            flags = '#define _POSIX_C_SOURCE 200809L\n'
            if mode == 'stress':
                flags += '#define SK_GC_STRESS 1\n'
            source.write_text(flags + meter + '\n' + program.emit_c(), encoding='ascii')
            program.link(source, exe, 'native', ())
            for n in (20000, 500000):
                data = padded + b'g0,2\n' * n
                (root / 'x.csv').write_bytes(data)
                want = f'group,amount\ng0,{1 + 2*n}\n'.encode() + b''.join(f'g{i},1\n'.encode() for i in range(1, 64))
                for name, args, stdin in [('stdin', [], data), ('file', ['x.csv'], b'')]:
                    run = subprocess.run([exe, *args], input=stdin, cwd=root, capture_output=True, timeout=90)
                    match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', run.stderr)
                    if run.returncode or run.stdout != want or not match or not 0 < int(match[1]) <= 2**21:
                        raise ValueError((mode, name, n, run.returncode, run.stdout[:100], run.stderr[:200]))
                    print(mode, name, n, len(data), int(match[1]), 0, flush=True)
        distinct(root, meter)


if __name__ == '__main__':
    main()
