"""Time end-to-end, ordered selection from two valid JSON Lines streams."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

from run_benchmarks import PROJECT_ROOT, _find_rustc, _report_environment, _stats


HERE = Path(__file__).resolve().parent
PEERS = HERE / 'jsonl'
PROGRAM = PROJECT_ROOT / 'examples/jsonl_get.sak'
SOURCES = [PROGRAM, PEERS / 'select_rows.py', PEERS / 'select_rows.mjs', PEERS / 'src/main.rs',
           PEERS / 'Cargo.toml', PEERS / 'Cargo.lock', Path(__file__)]
NAMES = ('Sakust 1', 'Rust 1', 'Python', 'Sakust 4', 'Rust 4', 'Node')


def corpora():
    # Expected lines come from the original field, before JSON serialization.
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode() + b'\n'

    for name, width in [('small', 0), ('wide', 24)]:
        records = bytearray()
        output = bytearray()
        for i in range(16384):
            label = ('чай', 'North "A"', 'A\nB', '🍵')[i % 4] + ':' + str(i)
            row = {'seq': i, 'payload': {'value': label}}
            if width:
                row['readings'] = [{'sensor': j, 'n': (i + j) % 997, 'ok': j % 3 != 0} for j in range(width)]
            records += encode(row)
            output += encode(label)
        yield name, bytes(records), bytes(output)


def prepare(work):
    sys.path.insert(0, str(PROJECT_ROOT))
    from sakust.compiler import build_executable, compile_source_file
    from sakust.native import _compiler_environment
    rustc, version = _find_rustc()
    env = _compiler_environment() if os.name == 'nt' else os.environ.copy()
    env['PATH'] = str(rustc.parent) + os.pathsep + env['PATH']
    cargo = shutil.which('cargo', path=env['PATH'])
    subprocess.run([cargo, 'build', '--release', '--offline', '--locked', '--target-dir', work],
                   cwd=PEERS, env=env, check=True, timeout=240)
    rust = work / 'release' / ('jsonl-select.exe' if os.name == 'nt' else 'jsonl-select')
    compilation = compile_source_file(PROGRAM)
    sak = build_executable(compilation, work / 'select.exe')
    environment = _report_environment(version)
    environment['node'] = subprocess.check_output(['node', '--version'], text=True).strip()
    if os.name == 'nt':
        environment['msvc'] = Path(shutil.which('cl.exe', path=env['PATH'])).parents[3].name
    commands = {
        'Sakust 1': [sak, '1', '/payload/value'], 'Sakust 4': [sak, '4', '/payload/value'],
        'Rust 1': [rust, '1'], 'Rust 4': [rust, '4'],
        'Python': [sys.executable, PEERS / 'select_rows.py'], 'Node': ['node', PEERS / 'select_rows.mjs'],
    }
    return commands, environment, sha256(compilation.emit_c().encode()).hexdigest()


def measure(commands, path, data, expected, args):
    path.write_bytes(data)
    samples = {name: [] for name in NAMES}
    for turn in range(-args.warmups, args.runs):
        for i in range(len(NAMES)):
            name = NAMES[(turn + i) % len(NAMES)]
            with path.open('rb') as stream:
                start = perf_counter()
                p = subprocess.run(commands[name], cwd=path.parent, stdin=stream, capture_output=True, timeout=90)
                ms = (perf_counter() - start) * 1000
            if p.returncode or p.stderr or p.stdout != expected:
                raise RuntimeError((name, p.returncode, p.stderr[:256], len(p.stdout), p.stdout[:96]))
            if turn >= 0:
                samples[name].append(ms)
    return {'bytes': len(data), 'rows': data.count(b'\n'), 'input_sha256': sha256(data).hexdigest(),
            'output_sha256': sha256(expected).hexdigest(), 'runtime': {k: _stats(v) for k, v in samples.items()}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=12)
    parser.add_argument('--warmups', type=int, default=2)
    args = parser.parse_args()
    if args.runs < 1 or args.warmups < 0:
        parser.error('expected runs >= 1 and warmups >= 0')
    with tempfile.TemporaryDirectory(prefix='sakust-jsonl-') as directory:
        work = Path(directory)
        commands, environment, generated = prepare(work)
        report = {'generated_at_utc': datetime.now(timezone.utc).isoformat(), 'environment': environment,
                  'sources': {p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  'emitted_c_sha256': generated, 'runs': args.runs, 'warmups': args.warmups, 'workloads': {}}
        print(environment, flush=True)
        for key, data, expected in corpora():
            row = measure(commands, work / 'input.jsonl', data, expected, args)
            report['workloads'][key] = row
            print(key, row['bytes'], {k: v['median_ms'] for k, v in row['runtime'].items()}, flush=True)
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
