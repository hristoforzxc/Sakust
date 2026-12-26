"""Compare complete JSON Lines commands with time, CPU and OS peak memory counters."""

from argparse import ArgumentParser
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import jsonl_bench as legacy
from history_scan import ROOT, RELEASE, compiler, cpu_name, digest, emitted, schedule, summary
from process_sample import sample


BASE_C = '741804834c27ab929b4b6a41adf68b0bdc13eb5414748f7270c147d65f1528b4'
BASE = ('Sakust 0.3.0 1', 'Sakust 0.3.0 4')
SELECT = ROOT / 'examples/jsonl_select.sak'
TYPED = ROOT / 'benchmarks/jsonl_typed'
SELECTIVE = ('Sakust select 1', 'Rust typed 1', 'Sakust select 4', 'Rust typed 4')
NAMES = legacy.NAMES + SELECTIVE
SOURCES = (*legacy.SOURCES, SELECT, *(TYPED / name for name in ('Cargo.toml', 'Cargo.lock', 'src/main.rs')),
           Path(__file__).resolve(), *(ROOT / 'benchmarks' / name for name in
           ('history_scan.py', 'process_sample.py', 'process_sample.c', 'run_benchmarks.py')))


def sources():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def inputs():
    for key, data, expected in legacy.corpora():
        yield (key, dict(rows=data.count(b'\n'), bytes=len(data), sha256=sha256(data).hexdigest(),
                         output_sha256=sha256(expected).hexdigest()), data, expected)


def options(name, system):
    if name.startswith('Sakust'):
        return (['/std:c11', '/W4', '/MT', '/O2', '/GL', '/utf-8'] if system == 'win32' else
                ['-pthread', '-std=c11', '-O2', '-lm'])
    if name.startswith('Rust'):
        return ['--release', '--offline', '--locked']
    return []


def prepare(folder, baseline):
    commands, env, current = legacy.prepare(folder)
    commands['Node'][0] = shutil.which('node')
    cc_env, cc = compiler()[1:]
    rustc, version = legacy._find_rustc()
    if env['rust'] != version:
        raise ValueError('different Rust compilers')
    cc_env['PATH'] = str(rustc.parent) + os.pathsep + cc_env['PATH']
    cargo = shutil.which('cargo', path=cc_env['PATH'])
    subprocess.run([cargo, 'build', '--release', '--offline', '--locked',
                    '--target-dir', folder], cwd=TYPED, env=cc_env, check=True, timeout=240)
    typed = folder / 'release' / ('jsonl-typed.exe' if os.name == 'nt' else 'jsonl-typed')
    select_c = emitted(ROOT, folder / 'select.c', SELECT)
    select_exe = folder / 'selective.exe'
    subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', SELECT, '-o', select_exe],
                   cwd=ROOT, check=True, timeout=180)
    for name in SELECTIVE:
        commands[name] = ([select_exe, name[-1], '/payload/value'] if name.startswith('Sakust') else
                          [typed, name[-1]])
    if baseline:
        if subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=baseline, text=True).strip() != RELEASE or (
                subprocess.check_output(['git', 'status', '--porcelain', '--', 'sakust'], cwd=baseline)):
            raise ValueError('expected clean v0.3.0 compiler')
        if emitted(baseline, folder / 'baseline.c', legacy.PROGRAM) != BASE_C:
            raise ValueError('unexpected baseline C')
        exe = folder / 'baseline.exe'
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', legacy.PROGRAM, '-o', exe],
                       cwd=baseline, check=True, timeout=180)
        for name in BASE:
            commands[name] = [exe, name[-1], '/payload/value']
    builds = {}
    for name in [*NAMES, *(BASE if baseline else ())]:
        path = Path(commands[name][0])
        build = dict(executable_bytes=path.stat().st_size, executable_sha256=digest(path),
                     flags=options(name, sys.platform))
        if name.startswith('Sakust'):
            fingerprint = BASE_C if name in BASE else select_c if name in SELECTIVE else current
            build.update(version=cc, emitted_c_sha256=fingerprint)
        else:
            build['version'] = env[name.split()[0].lower()]
        builds[name] = build
    return commands, builds


def verify(report, folder):
    def require(value, reason):
        if not value:
            raise ValueError(reason)

    def positive(n):
        return type(n) is int and n > 0

    require(report['schema'] == 'jsonl/2' and report['sources'] == sources(), 'schema or sources')
    system = report['system']
    require(system in ('win32', 'linux') and positive(report['logical_cpus']) and report['cpu']
            and report['python'] and report['platform'], 'host')
    names = list(report['builds'])
    require(tuple(names) in (NAMES, NAMES + BASE), 'implementations')
    require(positive(report['cycles']), 'cycles')
    runs = 2 * len(names) * report['cycles']
    require(report['runs'] == runs and report['warmups'] == schedule(names, 2)
            and report['order'] == schedule(names, runs), 'launch order')
    current = emitted(ROOT, folder / 'current.c', legacy.PROGRAM)
    select_c = emitted(ROOT, folder / 'select.c', SELECT)
    for name, build in report['builds'].items():
        require(positive(build['executable_bytes']) and re.fullmatch('[0-9a-f]{64}', build['executable_sha256'])
                and build['version'] and build['flags'] == options(name, system), (name, 'build'))
        if name.endswith(' 4'):
            require(report['builds'][name[:-1] + '1'] == build, 'one executable for both worker counts')
        if name.startswith('Sakust'):
            expected = BASE_C if name in BASE else select_c if name in SELECTIVE else current
            require(build['emitted_c_sha256'] == expected, (name, 'compiler output'))
            require(build['version'] == report['builds']['Sakust 1']['version'], 'mixed C compilers')
        elif name.startswith('Rust'):
            require(build['version'] == report['builds']['Rust 1']['version'], 'mixed Rust compilers')
    require(list(report['cases']) == ['small', 'wide'], 'cases')
    for key, info, _, _ in inputs():
        case = report['cases'][key]
        require(case['input'] == info and list(case['results']) == names, (key, 'oracle'))
        for name, entry in case['results'].items():
            data = entry['samples']
            require(len(data) == runs, (key, name, 'sample count'))
            for i, row in enumerate(data):
                require(row['round'] == i and row['slot'] == report['order'][i].index(name)
                        and row['output_sha256'] == info['output_sha256'], (key, name, 'observation'))
                require(positive(row['wall_ns']) and type(row['cpu_ns']) is int and row['cpu_ns'] >= 0,
                        (key, name, 'time'))
                peak, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                require(positive(peak) and (positive(commit) if system == 'win32' else commit is None),
                        (key, name, 'memory'))
            require(entry['summary'] == summary(data, info['rows']), (key, name, 'summary'))
    print('PASS JSON Lines, source and compiler hashes, datasets, order, samples and summaries')


def measure(folder, args):
    commands, builds = prepare(folder, args.baseline)
    names = list(builds)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    report = dict(schema='jsonl/2', system=sys.platform, python=platform.python_version(),
                  cpu=cpu_name(), logical_cpus=os.cpu_count(), platform=platform.platform(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), cycles=args.cycles,
                  sources=sources(), builds=builds, runs=runs, order=order, warmups=warmups, cases={})
    path = folder / 'input.jsonl'
    for key, info, data, expected in inputs():
        path.write_bytes(data)
        results = {name: dict(samples=[]) for name in names}
        for i, seq in enumerate(warmups + order):
            for pos, name in enumerate(seq):
                with path.open('rb') as stream:
                    run = sample(commands[name], expected, stdin=stream)
                if digest(path) != info['sha256']:
                    raise ValueError('input changed')
                if i >= len(warmups):
                    results[name]['samples'].append(dict(round=i - len(warmups), slot=pos,
                                                         output_sha256=info['output_sha256'], **asdict(run)))
        for name, row in results.items():
            row['summary'] = summary(row['samples'], info['rows'])
            print(key, name, row['summary'], flush=True)
        report['cases'][key] = dict(input=info, results=results)
    verify(report, folder)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error('expected positive cycles')
    with TemporaryDirectory(prefix='jsonl-measure-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder)
        else:
            measure(folder, args)
