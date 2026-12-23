"""Compare the same CSV report using one-shot SQL, a prepared command and Python."""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from time import perf_counter

from run_benchmarks import PROJECT_ROOT, _stats

sys.path.insert(0, str(PROJECT_ROOT))
from sakust.compiler import compile_source_file
from sakust.codegen import CEmitter


PROGRAM = PROJECT_ROOT / 'examples/csv_totals_db.sak'
PEER = Path(__file__).with_name('csv_sqlite_peer.py')
SOURCES = [PROGRAM, PEER, Path(__file__)]
NAMES = ('exec', 'prepared', 'python')
ROWS = 65536


def corpora():
    header = b'group,amount\n'
    for label, groups in [('repeated', 512), ('distinct', ROWS)]:
        keys = [f'{i:04}'.encode() for i in range(groups)]
        data = header + b''.join(key + b',1\n' for key in keys) * (ROWS // groups)
        total = f',{ROWS // groups}\n'.encode()
        yield label, groups, data, header + b''.join(key + total for key in keys)


def variants(work):
    # Hold the compiler, runtime, SQL and publication path fixed. Only the
    # scope of preparation changes between the two Sakust executables.
    source = PROGRAM.read_text('utf-8')
    setup = ('    let insert = std.sqlite.prepare_exec(db, sql);\n'
             '    if !insert.ok { return insert.error; }\n'
             '    defer std.sqlite.finalize(insert.value);\n')
    call = 'std.sqlite.execute(insert.value, params)'
    if source.count(setup) != 1 or source.count(call) != 1:
        raise ValueError('review the one-shot benchmark variant against csv_totals_db')
    baseline = work / 'single.sak'
    baseline.write_text(source.replace(setup, '').replace(call, 'std.sqlite.exec(db, sql, params)'), 'utf-8', newline='\n')
    return {'exec': compile_source_file(baseline), 'prepared': compile_source_file(PROGRAM)}


def benchmark_c(program):
    # assert() embeds the source location in C. Use logical module names here
    # so relocating the checkout (or single.sak) leaves the measured C intact.
    emitter = CEmitter(program.checked)
    for module, source in emitter.sources.items():
        name = '/'.join(module) + '.sak' if module else Path(source.path).name
        emitter.sources[module] = replace(source, path=name)
    return emitter.emit()


def count_prepares(work, program, c, name):
    # Build a separate copy; the timed executables never touch this counter.
    site = 'int rc = sqlite3_prepare_v2('
    if c.count(site) != 1:
        raise ValueError('review the SQLite preparation counter')
    path, exe = work / 'counter.c', work / 'counter.exe'
    c = c.replace(site, 'fputc(\'p\', stderr); ' + site)
    path.write_text(c, 'ascii', newline='\n')
    program.link(path, exe, 'native', ())
    counts = {}
    for label, groups, data, want in corpora():
        (work / 'input.csv').write_bytes(data)
        out = work / 'report.csv'
        out.write_bytes(b'previous version\n')
        p = subprocess.run([exe, 'input.csv', 'report.csv'], cwd=work, capture_output=True, timeout=90)
        count = expected_calls(name, groups)
        if p.returncode or p.stdout or p.stderr != b'p' * count or out.read_bytes() != want:
            raise RuntimeError((name, label, p.returncode, len(p.stderr), p.stderr[-150:]))
        counts[label] = len(p.stderr)
    return counts


def expected_calls(name, groups):
    # CREATE, BEGIN, COMMIT, page queries (including the final empty one), UPSERT.
    return 3 + (groups + 31) // 32 + 1 + (ROWS if name == 'exec' else 1)


def corpus_info(groups, data, want):
    return dict(groups=groups, input_bytes=len(data), input_sha256=sha256(data).hexdigest(),
                output_bytes=len(want), output_sha256=sha256(want).hexdigest())


def measure(work, commands, groups, data, want):
    (work / 'input.csv').write_bytes(data)
    report = work / 'report.csv'
    samples = {name: [] for name in NAMES}
    for turn in range(-2, 9):
        for i in range(len(NAMES)):
            name = NAMES[(turn + i) % len(NAMES)]
            report.write_bytes(b'previous version\n')
            start = perf_counter()
            p = subprocess.run([*commands[name], 'input.csv', 'report.csv'], cwd=work,
                               capture_output=True, timeout=90)
            elapsed = 1000 * (perf_counter() - start)
            if p.returncode or p.stdout or p.stderr or report.read_bytes() != want:
                raise RuntimeError((name, p.returncode, p.stdout[:100], p.stderr[:300]))
            if turn >= 0:
                samples[name].append(elapsed)
    return {**corpus_info(groups, data, want), 'runtime': {k: _stats(v) for k, v in samples.items()}}


def environment(work):
    # Ask the linked library, which can differ from the Python module.
    src = work / 'version.sak'
    src.write_text('''import std.sqlite;
        func main() {
            let db = std.sqlite.open_temporary().value;
            defer std.sqlite.close(db);
            print(std.sqlite.query(db, "select sqlite_version()", [], 1).rows[0][0].text);
        }''', 'ascii')
    from sakust.compiler import build_executable
    exe = build_executable(compile_source_file(src), work / 'version.exe')
    version = subprocess.check_output([exe], text=True, timeout=20).strip()
    if os.name == 'nt':
        from sakust.native import _compiler_environment
        cc = 'MSVC ' + Path(shutil.which('cl.exe', path=_compiler_environment()['PATH'])).parents[3].name
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            cpu = winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()
    else:
        cc = subprocess.check_output([os.environ.get('CC', 'cc'), '--version'], text=True).splitlines()[0]
        cpu = platform.processor() or platform.machine()
    return dict(platform=platform.platform(), cpu=cpu, logical_cpus=os.cpu_count(), compiler=cc,
                python=platform.python_version(), python_sqlite=sqlite3.sqlite_version, sakust_sqlite=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='sakust csv bench ') as directory:
        work = Path(directory)
        result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(work),
                      runs=9, warmups=2, rows=ROWS, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                      emitted_c_sha256={}, prepare_calls={}, workloads={})
        commands = {'python': [sys.executable, '-I', PEER.resolve()]}
        for name, program in variants(work).items():
            c = benchmark_c(program)
            result['prepare_calls'][name] = count_prepares(work, program, c, name)
            result['emitted_c_sha256'][name] = sha256(c.encode()).hexdigest()
            path, exe = work / (name + '.c'), work / (name + '.exe')
            path.write_text(c, 'ascii', newline='\n')
            program.link(path, exe, 'native', ())
            commands[name] = [exe]
        print(result['environment'], flush=True)
        print(result['prepare_calls'], flush=True)
        for label, groups, data, want in corpora():
            row = measure(work, commands, groups, data, want)
            result['workloads'][label] = row
            print(label, row['runtime'], flush=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    main()
