"""Compare Sakust, checked Rust and Python on the same UTF-8 word-count files."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import shutil
from statistics import median, pstdev
import subprocess
import sys
import tempfile
from time import perf_counter_ns

from run_benchmarks import PROJECT_ROOT, _find_rustc, _report_environment, _stats
from word_count import SAKUST, SOURCES, corpora, reference

sys.path.insert(0, str(PROJECT_ROOT))
from sakust.compiler import build_executable, compile_source_file


NAMES = ('Sakust', 'Rust', 'Python')
RUST_FLAGS = ('--edition=2021', '-C', 'opt-level=3', '-C', 'overflow-checks=on')
INPUTS = (SAKUST, SOURCES / 'count.rs', SOURCES / 'count.py',
          SOURCES.parent / 'word_count.py', SOURCES.parent / 'run_benchmarks.py', Path(__file__))
# Every block puts each command in each position twice and uses all six orders.
ORDERS = ('012', '120', '201', '210', '102', '021')


def schedule(count):
    return [[NAMES[int(i)] for i in ORDERS[n % len(ORDERS)]] for n in range(count)]


def source_hashes():
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in INPUTS}


def describe(data, expected):
    counts = [int(row.rsplit(b'\t', 1)[1]) for row in expected.splitlines()]
    return {'bytes': len(data), 'tokens': sum(counts), 'unique': len(counts),
            'output_bytes': len(expected), 'input_sha256': sha256(data).hexdigest(),
            'output_sha256': sha256(expected).hexdigest()}


def prepare(work, compilation):
    rustc, version = _find_rustc()
    rust = work / 'words-rust.exe'
    subprocess.run([rustc, *RUST_FLAGS, SOURCES / 'count.rs', '-o', rust],
                   cwd=work, check=True, timeout=180)
    sak = build_executable(compilation, work / 'words-sakust.exe')
    environment = _report_environment(version)
    environment['python_implementation'] = platform.python_implementation()
    if os.name == 'nt':
        from sakust.native import _compiler_environment
        cl = shutil.which('cl.exe', path=_compiler_environment()['PATH'])
        environment['msvc'] = Path(cl).parents[3].name
    return {'Sakust': [sak], 'Rust': [rust], 'Python': [sys.executable, SOURCES / 'count.py']}, environment


def measure(commands, path, data, expected, warmups, rounds):
    path.write_bytes(data)
    samples = {name: [] for name in NAMES}
    for index, order in enumerate(warmups + rounds):
        for name in order:
            command = [*commands[name], path]
            start = perf_counter_ns()
            result = subprocess.run(command, cwd=path.parent, capture_output=True, timeout=120)
            elapsed = (perf_counter_ns() - start) / 1_000_000
            if result.returncode or result.stderr or result.stdout != expected:
                raise RuntimeError((name, path.name, index, result.returncode, result.stderr[:256],
                                    sha256(result.stdout).hexdigest(), sha256(expected).hexdigest()))
            if path.read_bytes() != data:
                raise RuntimeError(f'{name} modified {path.name}')
            if index >= len(warmups):
                samples[name].append(elapsed)
    return {**describe(data, expected), 'runtime': {k: _stats(v) for k, v in samples.items()}}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(report, *, signatures=None):
    runs, warmups = report['runs'], report['warmups']
    require(type(runs) is int and runs >= 12 and runs % 6 == 0, 'unbalanced run count')
    require(type(warmups) is int and warmups >= 3 and warmups % 3 == 0, 'unbalanced warmups')
    require(report['warmup_order'] == schedule(warmups) and report['order'] == schedule(runs), 'order')
    require(report['rust_flags'] == list(RUST_FLAGS), 'rustc flags')
    sources = source_hashes()
    generated = sha256(compile_source_file(SAKUST).emit_c().encode('ascii')).hexdigest()
    if signatures is not None:
        for driver in ('word_count_three.py', 'run_benchmarks.py'):
            sources[driver] = signatures.measured(driver, sources[driver])
        generated = signatures.measured('word_count', generated)
    require(report['sources'] == sources, 'source hashes')
    require(report['emitted_c_sha256'] == generated, 'Sakust C source')
    workloads = report['workloads']
    require(list(workloads) == [name for name, _ in corpora()], 'corpus list')
    for name, data in corpora():
        row = workloads[name]
        for field, value in describe(data, reference(data)).items():
            require(row[field] == value, (name, field))
        require(set(row['runtime']) == set(NAMES), (name, 'implementations'))
        for language, stats in row['runtime'].items():
            values = stats['samples_ms']
            require(len(values) == runs and all(math.isfinite(v) and v > 0 for v in values), (name, language))
            for key, fn in [('min_ms', min), ('max_ms', max), ('median_ms', median), ('stdev_ms', pstdev)]:
                # Raw observations and summaries are both rounded to 0.001 ms.
                require(abs(fn(values) - stats[key]) <= 0.001001, (name, language, key))
    print(f'PASS {len(workloads)} corpora, {len(NAMES)} implementations, {runs} samples per series')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path, help='measure and save a new JSON report')
    mode.add_argument('--verify', type=Path, help='check a saved report without running the programs')
    parser.add_argument('--runs', type=int, default=12)
    parser.add_argument('--warmups', type=int, default=3)
    args = parser.parse_args()
    if args.verify:
        from provenance import Signatures, archived
        report = json.loads(args.verify.read_bytes())
        # New measurements always have to match this checkout. Only the exact
        # archived report can opt into the known release signatures.
        release = report == archived('sakust-0.3.0-words.json')
        verify(report, signatures=Signatures() if release else None)
        return
    if args.runs < 12 or args.runs % 6 or args.warmups < 3 or args.warmups % 3:
        parser.error('use a multiple of 6 runs (at least 12) and a positive multiple of 3 warmups')
    inputs = [(name, data, reference(data)) for name, data in corpora()]
    compilation = compile_source_file(SAKUST)
    with tempfile.TemporaryDirectory(prefix='sakust-words-three-') as directory:
        work = Path(directory)
        commands, environment = prepare(work, compilation)
        report = {
            'generated_at_utc': datetime.now(timezone.utc).isoformat(), 'environment': environment,
            'rust_flags': list(RUST_FLAGS), 'sources': source_hashes(),
            'emitted_c_sha256': sha256(compilation.emit_c().encode('ascii')).hexdigest(),
            'runs': args.runs, 'warmups': args.warmups, 'warmup_order': schedule(args.warmups),
            'order': schedule(args.runs), 'workloads': {},
        }
        print(environment, flush=True)
        for name, data, expected in inputs:
            row = measure(commands, work / (name + '.txt'), data, expected,
                          report['warmup_order'], report['order'])
            report['workloads'][name] = row
            print(name, row['tokens'], {k: s['median_ms'] for k, s in row['runtime'].items()}, flush=True)
    verify(report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
