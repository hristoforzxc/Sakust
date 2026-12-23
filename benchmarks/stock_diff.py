"""Check whether overlapping two snapshot loads pays for native task startup."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

from run_benchmarks import PROJECT_ROOT, _stats
from csv_sqlite import benchmark_c
from sakust.compiler import compile_source_file


PROGRAM = PROJECT_ROOT / 'examples/stock_diff.sak'
PEER = Path(__file__).with_name('stock_peer.py')
SOURCES = [PROGRAM, PEER, Path(__file__)]
NAMES = ('serial', 'task', 'python')


def corpora():
    # Compute the expected report directly from the row index. Each block
    # removes an item with zero stock, changes another to zero and adds one.
    for label, rows in [('tiny', 16), ('daily', 32768)]:
        old, new, edits, additions = [], [], [], []
        for i in range(rows):
            name = f'чай-{i:05d}'
            value = i % 16
            old.append(f'{{"item":"{name}","stock":{value}}}\n')
            if value == 0:
                new.append(f'{{"item":"new-{i}","stock":1}}\n')
                edits.append(f'{{"item":"{name}","before":0,"after":null}}\n')
                additions.append(f'{{"item":"new-{i}","before":null,"after":1}}\n')
            else:
                new.append(f'{{"item":"{name}","stock":{value if value != 1 else 0}}}\n')
                if value == 1:
                    edits.append(f'{{"item":"{name}","before":1,"after":0}}\n')
        yield label, ''.join(old).encode(), ''.join(reversed(new)).encode(), ''.join(edits + additions[::-1]).encode()


def inputs(old, new, want):
    return {name: dict(rows=data.count(b'\n'), bytes=len(data), sha256=sha256(data).hexdigest())
            for name, data in [('before', old), ('after', new), ('changes', want)]}


def variants(work):
    source = PROGRAM.read_text('utf-8')
    launch = '    let job = task_start(previous, load)?;\n    defer std.task.discard(job);\n'
    wait = 'std.task.join(job)??'
    if source.count(launch) != 1 or source.count(wait) != 1:
        raise ValueError('review serial stock_diff against the current task version')
    # Keep std.task.cancelled(), both validation paths, GC and formatting.
    baseline = work / 'serial.sak'
    baseline.write_text(source.replace(launch, '').replace(wait, 'load(previous)?'), 'utf-8', newline='\n')
    return {'serial': compile_source_file(baseline), 'task': compile_source_file(PROGRAM)}


def measure(work, commands, old, new, want):
    (work / 'old').write_bytes(old)
    (work / 'new').write_bytes(new)
    samples = {name: [] for name in NAMES}
    for turn in range(-2, 9):
        for i in range(len(NAMES)):
            name = NAMES[(turn + i) % len(NAMES)]
            start = perf_counter()
            p = subprocess.run([*commands[name], 'old', 'new'], capture_output=True, cwd=work, timeout=60)
            elapsed = 1000 * (perf_counter() - start)
            if p.returncode or p.stderr or p.stdout != want:
                raise ValueError((name, p.returncode, p.stderr[:160], p.stdout[:160]))
            if turn >= 0:
                samples[name].append(elapsed)
    return dict(data=inputs(old, new, want), runtime={k: _stats(v) for k, v in samples.items()})


def environment():
    if os.name == 'nt':
        import winreg
        from sakust.native import _compiler_environment
        cc = 'MSVC ' + Path(shutil.which('cl.exe', path=_compiler_environment()['PATH'])).parents[3].name
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            cpu = winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()
    else:
        cc = subprocess.check_output([os.environ.get('CC', 'cc'), '--version'], text=True).splitlines()[0]
        cpu = platform.processor() or platform.machine()
    return dict(platform=platform.platform(), cpu=cpu, logical_cpus=os.cpu_count(), compiler=cc,
                python=platform.python_version())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=environment(),
                  runs=9, warmups=2, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256={}, workloads={})
    with tempfile.TemporaryDirectory(prefix='stock diff ') as tmp:
        work = Path(tmp)
        commands = {'python': [sys.executable, '-I', PEER.resolve()]}
        for name, program in variants(work).items():
            c = benchmark_c(program)
            result['emitted_c_sha256'][name] = sha256(c.encode()).hexdigest()
            path, exe = work / (name + '.c'), work / (name + '.exe')
            path.write_text(c, 'ascii', newline='\n')
            program.link(path, exe, 'native', ())
            commands[name] = [exe]
        for label, old, new, want in corpora():
            row = measure(work, commands, old, new, want)
            result['workloads'][label] = row
            print(label, row, flush=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', 'utf-8', newline='\n')
