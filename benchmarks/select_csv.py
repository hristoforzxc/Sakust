"""Compare a capturing lambda with an explicit loop and a streaming Python CSV reader."""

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


APP = PROJECT_ROOT / 'examples/select_csv.sak'
PEER = Path(__file__).with_name('select_csv_peer.py')
SOURCES = [APP, PEER, METER, Path(__file__)]
NAMES = ('lambda', 'loop', 'python')
RUNS, WARMUPS = 9, 2
BAD_ROW = b'bad,record\r\n'
OLD = b'previous report\n'


def variants(work):
    source = APP.read_text('utf-8')
    # Preserve parsing, validation, CSV escaping, file staging, array capacity
    # and the number of result arrays. Only replace the projection itself.
    original = '''func project(indices: Array<Int>, fields: Array<String>) -> Array<String> {
    return array_map(indices, i => fields[i]);
}'''
    loop = '''func project(indices: Array<Int>, fields: Array<String>) -> Array<String> {
    var selected: Array<String> = [];
    reserve(selected, len(indices));
    for i in indices {
        push(selected, fields[i]);
    }
    return selected;
}'''
    if source.count(original) != 1:
        raise ValueError('review the explicit loop against select_csv.project')
    path = work / 'loop.sak'
    path.write_text(source.replace(original, loop), 'utf-8', newline='\n')
    return {'lambda': compile_source_file(APP), 'loop': compile_source_file(path)}


def corpora():
    # Construct expected bytes from the row number without parsing CSV or
    # looking up columns. Both large projections use exactly the same source.
    names = ['note', 'id', 'точка,код']
    reverse = ['zone', 'flag', 'note', 'amount', 'qty', 'точка,код', 'sku', 'id']
    for n in (257, 65536):
        data = bytearray('\ufeffid,sku,"точка,код",qty,amount,note,flag,zone\r\n'.encode())
        subset = bytearray('note,id,"точка,код"\n'.encode())
        full = bytearray('zone,flag,note,amount,qty,"точка,код",sku,id\n'.encode())
        for i in range(n):
            key, sku, desk = f'{i:07}', f'A-{i % 257:03}', f'"касса,{i % 256:03}"'
            qty, amount, flag, zone = i % 19, f'{i % 10001}.{i % 100:02}', i % 2, f'Z{i % 9}'
            note = f'"строка {i}\r\n""повтор"""' if i % 11 == 0 else 'обычный' if i % 13 else ''
            data.extend(f'"{key}",{sku},{desk},{qty},"{amount}",{note},{flag},{zone}\r\n'.encode())
            subset.extend(f'{note},{key},{desk}\n'.encode())
            full.extend(f'{zone},{flag},{note},{amount},{qty},{desk},{sku},{key}\n'.encode())
        yield f'{n}x3', n, names, bytes(data), bytes(subset)
        if n == 65536:
            yield f'{n}x8', n, reverse, bytes(data), bytes(full)


def describe(n, columns, data, want):
    return dict(report=dict(rows=n, columns=len(columns)), columns=columns,
                input_bytes=len(data), output_bytes=len(want), input_sha256=sha256(data).hexdigest(),
                rejected_input_sha256=sha256(data + BAD_ROW).hexdigest(), output_sha256=sha256(want).hexdigest())


def run(folder, command, n, columns, data, want, *, reject=False, meter=False, timed=False):
    source, dest = folder / 'input.csv', folder / 'output.csv'
    dest.write_bytes(OLD)
    args = [*command, source.name, dest.name, *columns]
    if timed:
        start = perf_counter()
    p = subprocess.run(args, cwd=folder, capture_output=True, timeout=90)
    elapsed = 1000 * (perf_counter() - start) if timed else None
    message = f'record {n+2}: expected 8 fields, got 2\n'.encode() if reject else b''
    summary = b'' if reject else b'{"rows":%d,"columns":%d}\n' % (n, len(columns))
    err = p.stderr.replace(b'\r\n', b'\n')
    if p.returncode != int(reject) or p.stdout != summary or not err.startswith(message):
        raise ValueError((command, p.returncode, p.stdout[:120], err[:160]))
    if set(folder.iterdir()) != {source, dest} or source.read_bytes() != data:
        raise ValueError((command, 'input changed or temporary files left behind'))
    if dest.read_bytes() != (OLD if reject else want):
        raise ValueError((command, 'lost previous file' if reject else 'incorrect projection'))
    if meter:
        report = re.fullmatch(rb'heap peak=(\d+) live=(\d+)\n', err[len(message):])
        if not report or not 0 < int(report[1]) <= 2**21 or int(report[2]) != 0:
            raise ValueError((command, err))
        return dict(peak_bytes=int(report[1]), live_bytes=int(report[2]))
    if err != message:
        raise ValueError((command, err))
    return elapsed


def experiment(work, timed):
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=RUNS if timed else 1, warmups=WARMUPS if timed else 0,
                  sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256={}, workloads={})
    commands = {'python': [sys.executable, '-I', PEER.resolve()]}
    meters = {}
    prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n' + METER.read_text('ascii') + '\n'
    for name, program in variants(work).items():
        c = benchmark_c(program)
        result['emitted_c_sha256'][name] = sha256(c.encode()).hexdigest()
        commands[name] = build(work, program, c, name)
        meters[name] = build(work, program, prefix + c, name + '_meter')
    folder = work / 'files'
    folder.mkdir()
    path = folder / 'input.csv'
    for label, n, columns, data, want in corpora():
        row = dict(data=describe(n, columns, data, want))
        result['workloads'][label] = row
        invalid = data + BAD_ROW
        path.write_bytes(invalid)
        for cmd in commands.values():
            run(folder, cmd, n, columns, invalid, want, reject=True)
        row['rejected_heap'] = {k: run(folder, m, n, columns, invalid, want, reject=True, meter=True)
                                for k, m in meters.items()}
        path.write_bytes(data)
        row['heap'] = {k: run(folder, m, n, columns, data, want, meter=True) for k, m in meters.items()}
        samples = {key: [] for key in NAMES}
        for turn in range(-result['warmups'], result['runs']):
            for i in range(len(NAMES)):
                name = NAMES[(i + turn) % len(NAMES)]
                elapsed = run(folder, commands[name], n, columns, data, want, timed=timed and turn >= 0)
                if elapsed is not None:
                    samples[name].append(elapsed)
        if timed:
            row['runtime'] = {key: _stats(values) for key, values in samples.items()}
        print('PASS', label, 'exact CSV, summary, rollback and cleanup', row['heap'], flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='time all three commands and save the samples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='select csv ') as tmp:
        result = experiment(Path(tmp), args.output is not None)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')
