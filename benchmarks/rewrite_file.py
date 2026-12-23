"""Compare a bounded file rewrite with Python bytes.replace; meter a separate build."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from time import perf_counter

from run_benchmarks import PROJECT_ROOT, _stats
from stock_diff import environment
from csv_sqlite import benchmark_c
from sakust.compiler import compile_source_file


PROGRAM = PROJECT_ROOT / 'examples/replace_file.sak'
PEER = Path(__file__).with_name('rewrite_peer.py')
METER = PROJECT_ROOT / 'tests/heap_meter.h'
SOURCES = [PROGRAM, PEER, METER, Path(__file__), PROJECT_ROOT / 'sakust/std/search.sak',
           PROJECT_ROOT / 'sakust/std/rewrite.sak']


def corpora():
    # The first byte of 猫 is the last byte of every other 16 KiB block.
    # The final incomplete scalar is ordinary data and must fit the budget.
    head, tail = b'\xff' * 16383, b'\x00' * 16382
    for n in (32, 256):
        data = (head + '猫'.encode() + tail) * n + b'\xe7\x8c'
        want = (head + b'coffee' + tail) * n + b'\xe7\x8c'
        yield f'sparse-{n}', data, '猫', 'coffee', n, want
    yield 'dense', b'ababa' * 209715 + b'a', 'aba', 'X', 209715, b'Xba' * 209715 + b'a'


def describe(data, old, new, n, want):
    if data.count(old.encode()) != n or data.replace(old.encode(), new.encode()) != want:
        raise ValueError('invalid byte fixture')
    return dict(input_bytes=len(data), output_bytes=len(want), count=n, old=old, new=new,
                input_sha256=sha256(data).hexdigest(), output_sha256=sha256(want).hexdigest())


def build(work, program, c, name):
    path, exe = work / (name + '.c'), work / (name + '.exe')
    path.write_text(c, 'ascii', newline='\n')
    program.link(path, exe, 'native', ())
    return [exe]


def check_run(work, command, old, new, n, want, *, meter=False, fail=False):
    dest = work / 'out'
    dest.write_bytes(b'previous')
    args = [*command, 'src', 'out', old, new, str(len(want) - int(fail))]
    start = perf_counter()
    p = subprocess.run(args, cwd=work, capture_output=True, timeout=90)
    elapsed = 1000 * (perf_counter() - start)
    message = b'output limit exceeded' if fail else b''
    err = p.stderr.replace(b'\r\n', b'\n')
    if message:
        message += b'\n'
    if (p.returncode != int(fail) or p.stdout.splitlines() != ([] if fail else [str(n).encode()]) or
            dest.read_bytes() != (b'previous' if fail else want) or not err.startswith(message)):
        raise ValueError((command, p.returncode, p.stdout[:120], err[:120]))
    if meter:
        match = re.fullmatch(rb'heap peak=(\d+) live=0\n', err[len(message):])
        if not match or not 0 < int(match[1]) <= 2**21:
            raise ValueError(err)
        return int(match[1])
    if err != message:
        raise ValueError(err)
    return elapsed


def experiment(work, timed):
    program = compile_source_file(PROGRAM)
    c = benchmark_c(program)
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=10, warmups=2, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256=sha256(c.encode()).hexdigest(), workloads={})
    prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n'
    meter = build(work, program, prefix + METER.read_text('ascii') + '\n' + c, 'meter')
    if timed:
        commands = {'sakust': build(work, program, c, 'rewrite'), 'python': [sys.executable, '-I', PEER.resolve()]}
    for label, data, old, new, n, want in corpora():
        source = work / 'src'
        source.write_bytes(data)
        row = dict(data=describe(data, old, new, n, want))
        result['workloads'][label] = row
        for fail, key in [(False, 'peak_bytes'), (True, 'rejected_peak_bytes')]:
            row[key] = check_run(work, meter, old, new, n, want, meter=True, fail=fail)
        print(label, len(data), 'bytes;', n, 'replacements;', row['peak_bytes'], row['rejected_peak_bytes'],
              'peak bytes (success, rejected), live=0', flush=True)
        if timed:
            samples = {key: [] for key in commands}
            for turn in range(-2, 10):
                for key in (reversed(commands) if turn % 2 else commands):
                    elapsed = check_run(work, commands[key], old, new, n, want)
                    if turn >= 0:
                        samples[key].append(elapsed)
            row['runtime'] = {key: _stats(v) for key, v in samples.items()}
            print(label, row['runtime'], flush=True)
        if source.read_bytes() != data:
            raise ValueError('source file changed')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='also time both implementations and save the samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rewrite files ') as tmp:
        report = experiment(Path(tmp), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + '\n', 'utf-8', newline='\n')
