"""Check ordered settlement and bank reconciliation on wide and skewed inputs."""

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
from rewrite_file import build, METER
from sakust.compiler import compile_source_file


APP = PROJECT_ROOT / 'examples/reconcile_csv.sak'
PEER = Path(__file__).with_name('reconcile_peer.py')
SOURCES = [APP, PEER, METER, Path(__file__), PROJECT_ROOT / 'sakust/std/money.sak']


def corpora():
    # Independent oracle: write whole cycles of eight known cases directly.
    for n in (512, 65536):
        left, right, diff = ['id,amount,fee,net\n'], ['id,net\n'], ['id,expected,actual,status\n']
        for i in range(n):
            k = f'"касса,{i:06}"'
            if i % 8 != 1:
                left.append(f'{k},1.20,0.02,1.18\n{k},-0.40,0.00,-0.40\n')
            if i % 8 == 0:
                diff.append(f'{k},0.78,,missing\n')
            elif i % 8 == 1:
                right.append(f'{k},0.00\n')
                diff.append(f'{k},,0.00,unexpected\n')
            elif i % 8 == 2:
                right.append(f'{k},0.77\n')
                diff.append(f'{k},0.78,0.77,different\n')
            else:
                right.append(f'{k},0.71\n{k},0.07\n')
        counts = dict(matched=5*n//8, missing=n//8, unexpected=n//8, different=n//8)
        yield str(n), ''.join(left).encode(), ''.join(right).encode(), ''.join(diff).encode(), counts
    yield ('one', b'id,amount,fee,net\na,1310.72,0,1310.72\n', b'id,net\n' + b'a,0.01\n' * 131072,
           b'id,expected,actual,status\n', dict(matched=1, missing=0, unexpected=0, different=0))


def describe(left, right, diff, counts):
    def info(data):
        return dict(rows=data.count(b'\n')-1, bytes=len(data), sha256=sha256(data).hexdigest())
    return dict(settled=info(left), bank=info(right), report=info(diff), counts=counts)


def run(work, cmd, output, counts, *, meter=False, error=b''):
    dest = work / 'report'
    dest.write_bytes(b'yesterday')
    code = 1 if error else 3 if sum(counts.values()) > counts['matched'] else 0
    summary = b'' if error else json.dumps(counts, separators=(',', ':')).encode() + b'\n'
    start = perf_counter()
    p = subprocess.run([*cmd, 'settled', 'bank', 'report'], cwd=work, capture_output=True, timeout=90)
    elapsed = 1000 * (perf_counter() - start)
    err = p.stderr.replace(b'\r\n', b'\n')
    if (p.returncode != code or p.stdout.replace(b'\r\n', b'\n') != summary or not err.startswith(error)
            or dest.read_bytes() != (b'yesterday' if error else output)):
        raise ValueError((cmd, p.returncode, err[:160], p.stdout[:160]))
    if meter:
        match = re.fullmatch(rb'heap peak=(\d+) live=0\n', err[len(error):])
        if not match or not 0 < int(match[1]) <= 2**21:
            raise ValueError(err)
        return int(match[1])
    if err != error:
        raise ValueError(err)
    return elapsed


def experiment(work, timed):
    program = compile_source_file(APP)
    c = benchmark_c(program)
    prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n'
    meter = build(work, program, prefix + METER.read_text('ascii') + '\n' + c, 'meter')
    commands = {'sakust': build(work, program, c, 'reconcile'), 'python': [sys.executable, '-I', PEER.resolve()]}
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=10, warmups=2, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256=sha256(c.encode()).hexdigest(), workloads={})
    settled, bank = work / 'settled', work / 'bank'
    for label, left, right, diff, counts in corpora():
        row = dict(data=describe(left, right, diff, counts))
        result['workloads'][label] = row
        settled.write_bytes(left)
        bank.write_bytes(right + b'0,0\n')
        error = f"bank record {row['data']['bank']['rows']+2}: id out of order\n".encode()
        row['rejected_peak_bytes'] = run(work, meter, diff, counts, meter=True, error=error)
        for cmd in commands.values():
            run(work, cmd, diff, counts, error=error)
        bank.write_bytes(right)
        row['peak_bytes'] = run(work, meter, diff, counts, meter=True)
        samples = {name: [] for name in commands}
        for turn in (range(-2, 10) if timed else range(1)):
            for name in (reversed(commands) if turn % 2 else commands):
                elapsed = run(work, commands[name], diff, counts)
                if turn >= 0:
                    samples[name].append(elapsed)
        if timed:
            row['runtime'] = {name: _stats(values) for name, values in samples.items()}
        if settled.read_bytes() != left or bank.read_bytes() != right:
            raise ValueError('modified inputs')
        print('PASS', label, counts, 'rollback, live=0, peak', row['peak_bytes'], flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='run the timed comparison and save all samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='reconcile csv ') as tmp:
        result = experiment(Path(tmp), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')
