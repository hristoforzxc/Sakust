"""Check stable CSV order against an independent bucket oracle, then optionally time it."""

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
from csv_sqlite import benchmark_c, environment
from rewrite_file import build, METER
from sakust.compiler import compile_source_file


APP = PROJECT_ROOT / 'examples/sort_csv.sak'
PEER = Path(__file__).with_name('sort_csv_peer.py')
SOURCES = [APP, PEER, METER, Path(__file__), PROJECT_ROOT / 'sakust/std/csv_sort.sak']
NAMES = ('sakust', 'sqlite', 'memory')


def corpora():
    # The odd multiplier permutes the power-of-two key space. The expected
    # order follows directly from a bucket number and original insertion order.
    for name, groups in [('repeated', 128), ('distinct', 65536)]:
        header = b'seq,id,note\n'
        source = [header]
        buckets = [[] for _ in range(groups)]
        for n in range(65536):
            k = (n * 317 + 59) % groups
            note = '"first\nsecond"' if n % 17 == 0 else 'ok'
            row = f'{n},"касса,{k:05}",{note}\n'.encode()
            buckets[k].append(row)
            source.append(row)
        yield name, groups, len(source) - 1, b''.join(source), header + b''.join(map(b''.join, buckets))


def describe(groups, rows, data, want):
    return dict(groups=groups, rows=rows, input_bytes=len(data), output_bytes=len(want),
                input_sha256=sha256(data).hexdigest(), output_sha256=sha256(want).hexdigest())


def run(work, command, rows, expected, *, reject=False, meter=False):
    dest = work / 'output.csv'
    dest.write_bytes(b'previous')
    start = perf_counter()
    p = subprocess.run([*command, 'input.csv', 'output.csv', 'id'], cwd=work, capture_output=True, timeout=90)
    elapsed = 1000 * (perf_counter() - start)
    error = f'record {rows+2}: expected 3 fields, got 1\n'.encode() if reject else b''
    stderr = p.stderr.replace(b'\r\n', b'\n')
    summary = b'' if reject else b'{"rows":%d}\n' % rows
    if (p.returncode != int(reject) or p.stdout.replace(b'\r\n', b'\n') != summary or not stderr.startswith(error)
            or dest.read_bytes() != (b'previous' if reject else expected)):
        raise ValueError((command, p.returncode, p.stdout[:120], stderr[:160]))
    if meter:
        report = re.fullmatch(rb'heap peak=(\d+) live=0\n', stderr[len(error):])
        if not report or not 0 < int(report[1]) <= 2**21:
            raise ValueError(stderr)
        return int(report[1])
    if stderr != error:
        raise ValueError(stderr)
    return elapsed


def experiment(work, timed):
    program = compile_source_file(APP)
    c = benchmark_c(program)
    prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n'
    meter = build(work, program, prefix + METER.read_text('ascii') + '\n' + c, 'meter')
    commands = {'sakust': build(work, program, c, 'sort')}
    for mode in NAMES[1:]:
        commands[mode] = [sys.executable, '-I', PEER.resolve(), mode]
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(work),
                  runs=9, warmups=2, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256=sha256(c.encode()).hexdigest(), workloads={})
    path = work / 'input.csv'
    for label, groups, n, data, output in corpora():
        row = dict(data=describe(groups, n, data, output))
        result['workloads'][label] = row
        path.write_bytes(data + b'bad\n')
        row['rejected_peak_bytes'] = run(work, meter, n, output, reject=True, meter=True)
        for cmd in commands.values():
            run(work, cmd, n, output, reject=True)
        path.write_bytes(data)
        row['peak_bytes'] = run(work, meter, n, output, meter=True)
        samples = {name: [] for name in commands}
        for turn in (range(-2, 9) if timed else range(1)):
            for i in range(len(NAMES)):
                name = NAMES[(turn + i) % len(NAMES)]
                elapsed = run(work, commands[name], n, output)
                if turn >= 0:
                    samples[name].append(elapsed)
        if timed:
            row['runtime'] = {name: _stats(values) for name, values in samples.items()}
        if path.read_bytes() != data:
            raise ValueError('modified input')
        print('PASS', label, n, 'rows, stable bytes, rollback, live=0, peak', row['peak_bytes'], flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='time the three commands and save the samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='sort csv ') as tmp:
        result = experiment(Path(tmp), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')
