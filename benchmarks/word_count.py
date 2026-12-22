"""Compare complete UTF-8 word-count commands on identical input files."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from run_benchmarks import PROJECT_ROOT, _find_rustc, _report_environment, _stats


SOURCES = Path(__file__).resolve().parent / 'words'
SAKUST = PROJECT_ROOT / 'examples/word_count.sak'


def corpora():
    # Real source files and two different map workloads. Preserve first-seen order,
    # including numeric-looking keys. NBSP is deliberately not a separator.
    # Frozen before adapting the PE-only test to ELF. Test edits must not alter the input.
    yield 'source', (SOURCES.parent / 'source.txt').read_bytes()
    yield 'repeated', 'ёж\tSakust 42\n🐈\u00a0b ёж\v42\fSakust\r\nA a 0019 2  42 '.encode() * 131072
    distinct = ''.join(f'товар-{i}\t{i}\n' for i in range(50000)).encode()
    yield 'distinct', distinct + distinct


def reference(data):
    counts = {}
    for match in re.finditer(rb'[^\x09-\x0d ]+', data):
        key = match.group()
        counts[key] = counts.get(key, 0) + 1
    return b''.join(word + b'\t' + str(value).encode() + b'\n' for word, value in counts.items())


def prepare(directory, tools):
    versions = {}
    commands = {}

    def execute(*args, env=None):
        result = subprocess.run(args, env=env, cwd=directory, capture_output=True, timeout=240)
        if result.returncode:
            raise RuntimeError(f'{args}: {result.stdout!r} {result.stderr!r}')
        return (result.stdout or result.stderr).decode(errors='replace').strip().splitlines()

    sak = directory / 'words.exe'
    subprocess.run([sys.executable, '-m', 'sakust', 'build', SAKUST, '-o', sak],
                   cwd=PROJECT_ROOT, check=True, timeout=180)
    commands['Sakust'] = [sak]
    commands['Python'] = [sys.executable, SOURCES / 'count.py']

    try:
        rustc, versions['Rust'] = _find_rustc()
    except RuntimeError:
        versions['Rust'] = 'unavailable'
    else:
        exe = directory / 'rust.exe'
        execute(rustc, '--edition=2021', '-C', 'opt-level=3', '-C', 'overflow-checks=on',
                SOURCES / 'count.rs', '-o', exe)
        commands['Rust'] = [exe]

    if os.name == 'nt':
        sys.path.insert(0, str(PROJECT_ROOT))
        from sakust.native import _compiler_environment
        env = _compiler_environment()
        cl = shutil.which('cl.exe', path=env['PATH'])
        versions['MSVC'] = Path(cl).parents[3].name
        for name, ext, standard in [('C', 'c', 'c11'), ('C++', 'cpp', 'c++20')]:
            exe = directory / f'{ext}.exe'
            execute(cl, '/nologo', '/O2', '/GL', '/MT', '/utf-8', f'/std:{standard}',
                    *(['/EHsc'] if ext == 'cpp' else []), f'/Fe:{exe}', SOURCES / f'count.{ext}', env=env)
            commands[name] = [exe]
        csc = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        if csc.is_file():
            exe = directory / 'csharp.exe'
            versions['C#'] = execute(csc, '/help')[0]
            execute(csc, '/nologo', '/optimize+', '/platform:x64', f'/out:{exe}', SOURCES / 'Count.cs')
            commands['C#'] = [exe]
    if go := shutil.which(tools.go):
        exe = directory / 'go.exe'
        versions['Go'] = execute(go, 'version')[0]
        execute(go, 'build', '-o', exe, SOURCES / 'count.go')
        commands['Go'] = [exe]
    if node := shutil.which('node'):
        versions['Node'] = execute(node, '--version')[0]
        commands['JavaScript'] = [node, SOURCES / 'count.mjs']
    if bun := shutil.which(tools.bun):
        versions['Bun'] = execute(bun, '--version')[0]
        commands['TypeScript'] = [bun, SOURCES / 'count.ts']
    if (java := shutil.which('java')) and (javac := shutil.which('javac')):
        versions['Java'] = execute(java, '-version')[0]
        execute(javac, '-d', directory, SOURCES / 'Count.java')
        commands['Java'] = [java, '-cp', directory, 'Count']
    return commands, versions


def measure(commands, path, data, args):
    path.write_bytes(data)
    expected = reference(data)
    samples = {name: [] for name in commands}
    names = list(commands)
    for round_no in range(-args.warmups, args.runs):
        for offset in range(len(names)):
            name = names[(round_no + offset) % len(names)]
            command = [*commands[name], path]
            start = perf_counter()
            run = subprocess.run(command, capture_output=True, timeout=120, cwd=path.parent)
            elapsed = (perf_counter() - start) * 1000
            if run.returncode or run.stdout != expected:
                diff = next((i for i, (a, b) in enumerate(zip(run.stdout, expected)) if a != b),
                            min(len(run.stdout), len(expected)))
                raise RuntimeError(f'{name}: exit {run.returncode}, stdout differs at byte {diff}: '
                                   f'{run.stdout[diff:diff+60]!r} vs {expected[diff:diff+60]!r}; {run.stderr[:500]!r}')
            if round_no >= 0:
                samples[name].append(elapsed)
    return {
        'bytes': len(data), 'unique': expected.count(b'\n'),
        'input_sha256': hashlib.sha256(data).hexdigest(),
        'output_sha256': hashlib.sha256(expected).hexdigest(),
        'runtime': {name: _stats(times) for name, times in samples.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--go', default='go')
    parser.add_argument('--bun', default='bun.exe' if os.name == 'nt' else 'bun')
    parser.add_argument('--runs', type=int, default=8)
    parser.add_argument('--warmups', type=int, default=2)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        parser.error('expected runs >= 1 and warmups >= 0')
    with tempfile.TemporaryDirectory(prefix='sakust-words-') as work:
        directory = Path(work)
        commands, versions = prepare(directory, args)
        report = {
            'generated_at_utc': datetime.now(timezone.utc).isoformat(),
            'environment': {**_report_environment(versions.pop('Rust')), **versions},
            'runs': args.runs, 'warmups': args.warmups,
            'sources': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in [SAKUST, *sorted(SOURCES.iterdir())] if p.is_file()},
            'workloads': {},
        }
        print(report['environment'])
        for label, data in corpora():
            result = measure(commands, directory / 'input.txt', data, args)
            report['workloads'][label] = result
            print(label, result['bytes'], result['unique'],
                  {key: v['median_ms'] for key, v in result['runtime'].items()})
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
