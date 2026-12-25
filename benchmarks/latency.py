"""Compare typed array operations, a single Sakust loop and Python on the same CSV."""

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
from csv_sqlite import benchmark_c
from rewrite_file import METER, build
from stock_diff import environment
from sakust.compiler import compile_source_file


APP = PROJECT_ROOT / 'examples/latency_report.sak'
PEER = Path(__file__).with_name('latency_peer.py')
SOURCES = [APP, PEER, METER, Path(__file__)]
NAMES = ('arrays', 'loop', 'python')


def variants(work):
    text = APP.read_text('utf-8')
    pipeline = '''    let times = array_map(array_filter(batch, successful), duration);
    return array_fold(times, hist, record);'''
    loop = '''    var state = hist;
    for item in batch {
        if successful(item) { state = record(state, duration(item)); }
    }
    return state;'''
    if text.count(pipeline) != 1:
        raise ValueError('review the loop variant against the current array operations')
    path = work / 'loop.sak'
    path.write_text(text.replace(pipeline, loop), 'utf-8', newline='\n')
    return {'arrays': compile_source_file(APP), 'loop': compile_source_file(path)}


def corpora():
    for n in (257, 262147):
        records, times = [b'status,ms\n'], []
        for i in range(n):
            status = (200, 201, 404, 204, 500, 299, 302)[i % 7]
            ms = (i * 991) % 60001
            records.append((f'{status},"{ms}"\n' if i % 17 == 0 else f'{status},{ms}\n').encode())
            if 200 <= status < 300:
                times.append(ms)
        # Full sort instead of using the histogram; ranks from the upper end.
        times.sort()
        answer = dict(requests=n, ok=len(times), p50_ms=times[-1-len(times)//2],
                      p95_ms=times[-1-len(times)//20])
        yield str(n), b''.join(records), answer


def describe(data, answer):
    return dict(input_bytes=len(data), input_sha256=sha256(data).hexdigest(), report=answer)


def run(work, cmd, answer, *, reject=False, meter=False):
    start = perf_counter()
    p = subprocess.run([*cmd, 'input.csv'], cwd=work, capture_output=True, timeout=60)
    elapsed = 1000 * (perf_counter() - start)
    expected = b'' if reject else json.dumps(answer, separators=(',', ':')).encode() + b'\n'
    error = f"record {answer['requests']+2}: expected ms 0..60000\n".encode() if reject else b''
    stderr = p.stderr.replace(b'\r\n', b'\n')
    if p.returncode != int(reject) or p.stdout.replace(b'\r\n', b'\n') != expected or not stderr.startswith(error):
        raise ValueError((cmd, p.returncode, p.stdout[:120], stderr[:160]))
    if meter:
        match = re.fullmatch(rb'heap peak=(\d+) live=0\n', stderr[len(error):])
        if not match or not 0 < int(match[1]) <= 2**21:
            raise ValueError(stderr)
        return int(match[1])
    if stderr != error:
        raise ValueError(stderr)
    return elapsed


def experiment(work, timed):
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=9, warmups=2, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256={}, workloads={})
    commands = {'python': [sys.executable, '-I', PEER.resolve()]}
    meters = {}
    prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n' + METER.read_text('ascii') + '\n'
    for name, program in variants(work).items():
        c = benchmark_c(program)
        result['emitted_c_sha256'][name] = sha256(c.encode()).hexdigest()
        commands[name] = build(work, program, c, name)
        meters[name] = build(work, program, prefix + c, name + '_meter')
    path = work / 'input.csv'
    for label, data, answer in corpora():
        row = dict(data=describe(data, answer))
        result['workloads'][label] = row
        path.write_bytes(data + b'500,60001\n')
        for cmd in commands.values():
            run(work, cmd, answer, reject=True)
        row['rejected_peak_bytes'] = {k: run(work, m, answer, reject=True, meter=True) for k, m in meters.items()}
        path.write_bytes(data)
        row['peak_bytes'] = {k: run(work, m, answer, meter=True) for k, m in meters.items()}
        samples = {key: [] for key in NAMES}
        for turn in (range(-2, 9) if timed else range(1)):
            for i in range(len(NAMES)):
                name = NAMES[(i + turn) % len(NAMES)]
                elapsed = run(work, commands[name], answer)
                if turn >= 0:
                    samples[name].append(elapsed)
        if timed:
            row['runtime'] = {key: _stats(values) for key, values in samples.items()}
        print('PASS', answer, 'late rejection, live=0, peak', row['peak_bytes'], flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='measure all variants and save samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='sakust latency ') as folder:
        result = experiment(Path(folder), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')
