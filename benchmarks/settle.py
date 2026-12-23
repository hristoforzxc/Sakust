"""Compare streamed fees and refunds with Decimal and an independent integer oracle."""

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


APP = PROJECT_ROOT / 'examples/settle_csv.sak'
PEER = Path(__file__).with_name('settle_peer.py')
SOURCES = [APP, PEER, METER, Path(__file__), PROJECT_ROOT / 'sakust/std/money.sak']
RATE = 125


def money(n):
    return ('-' if n < 0 else '') + f'{abs(n) // 100}.{abs(n) % 100:02}'


def corpora():
    # At 1.25%, exact fees are n / 80 cents. Include ties with both parities,
    # duplicates, refunds and a quoted UTF-8 id. The data has no embedded LF.
    for rows in (512, 65536):
        source, report = ['id,amount\n'], ['id,amount,fee,net\n']
        gross = fees = 0
        for i in range(rows):
            key = '"касса,7"' if i % 11 == 0 else f'{i % 2048:04}'
            n = (i * 113) % 50000 + 1
            if i % 8 < 2:
                n = (i % 8) * 80 + 40
            if i % 5 == 0:
                n = -n
            q, rem = divmod(abs(n), 80)
            fee = (q + int(rem > 40 or (rem == 40 and q % 2 == 1))) * (-1 if n < 0 else 1)
            gross += n
            fees += fee
            source.append(f'{key},{money(n)}\n')
            report.append(f'{key},{money(n)},{money(fee)},{money(n-fee)}\n')
        totals = dict(rows=rows, amount=money(gross), fee=money(fees), net=money(gross-fees))
        summary = json.dumps(totals, separators=(',', ':')).encode() + b'\n'
        yield str(rows), ''.join(source).encode(), ''.join(report).encode(), summary


def describe(source, report, summary):
    return dict(input_bytes=len(source), output_bytes=len(report), totals=json.loads(summary),
                input_sha256=sha256(source).hexdigest(), output_sha256=sha256(report).hexdigest())


def measure(work, cmd, want, summary, *, error=b'', meter=False):
    target = work / 'report'
    target.write_bytes(b'yesterday')
    start = perf_counter()
    run = subprocess.run([*cmd, 'input', 'report', str(RATE)], cwd=work, capture_output=True, timeout=90)
    elapsed = 1000 * (perf_counter() - start)
    err = run.stderr.replace(b'\r\n', b'\n')
    if (run.returncode != int(bool(error)) or run.stdout.replace(b'\r\n', b'\n') != (b'' if error else summary)
            or target.read_bytes() != (b'yesterday' if error else want) or not err.startswith(error)):
        raise ValueError((cmd, run.returncode, run.stdout[:120], err[:120]))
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
    commands = {'sakust': build(work, program, c, 'settle'), 'python': [sys.executable, '-I', PEER.resolve()]}
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=10, warmups=2, rate_bps=RATE, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256=sha256(c.encode()).hexdigest(), workloads={})
    path = work / 'input'
    for label, source, report, summary in corpora():
        row = dict(data=describe(source, report, summary))
        result['workloads'][label] = row
        path.write_bytes(source + b'late,1.001\n')
        error = f'record {int(label)+2}: invalid amount\n'.encode()
        row['rejected_peak_bytes'] = measure(work, meter, report, summary, error=error, meter=True)
        for cmd in commands.values():
            measure(work, cmd, report, summary, error=error)
        path.write_bytes(source)
        row['peak_bytes'] = measure(work, meter, report, summary, meter=True)
        samples = {key: [] for key in commands}
        for turn in (range(-2, 10) if timed else range(1)):
            for key in (reversed(commands) if turn % 2 else commands):
                elapsed = measure(work, commands[key], report, summary)
                if turn >= 0:
                    samples[key].append(elapsed)
        if timed:
            row['runtime'] = {key: _stats(values) for key, values in samples.items()}
        if path.read_bytes() != source:
            raise ValueError('modified input')
        print('PASS', label, 'rows, integer and Decimal references, rollback, live=0', row, flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='time both commands and save the measured samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='settle csv ') as tmp:
        result = experiment(Path(tmp), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')
