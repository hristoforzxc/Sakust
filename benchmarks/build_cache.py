"""Check native cache behavior. Use --output for timing or --verify to audit a saved report."""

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


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'
PACKAGE = EXAMPLES / 'order_release'
SOURCES = ('word_count', 'latency_report', 'order_release')
RUNS, WARMUPS = 7, 1
TESTS = b'PASS test_duplicate_extra_column\nPASS test_reordered_source_and_leading_zeroes\n2 passed, 0 failed\n'
INPUTS = {
    'words.txt': ('orange apple apple лимон\n' * 20000).encode(),
    'latency.csv': b'status,ms\n' + b'200,1\n201,9\n404,25\n200,15\n' * 5000,
    'orders.csv': b'id,sku,qty,note\n' + b'002,tea,02,"ok,ok"\n' * 5000,
    'candidate.csv': b'sku,id,qty,note\n' + b'tea,002,02,"ok,ok"\n' * 5000,
}
ARGS = {'word_count': ('words.txt',), 'latency_report': ('latency.csv',),
        'order_release': ('orders.csv', 'candidate.csv', 'report.csv')}


def expected(name, factor=1):
    return {'word_count': 'orange\t20000\napple\t40000\nлимон\t20000\n'.encode(),
            'latency_report': b'{"requests":20000,"ok":15000,"p50_ms":9,"p95_ms":15}\n',
            'order_release': b'{"rows":5000,"units":%d}\n' % (10000 * factor)}[name]


def edited(factor):
    data = (PACKAGE / 'src/lib.sak').read_bytes()
    old = b'::Ok(units + qty.value)'
    if data.count(old) != 1 or factor not in range(1, 10):
        raise ValueError('review the single-digit multiplier against order_release.verify')
    return data.replace(old, b'::Ok(units + qty.value * %d)' % factor)


def provenance():
    paths = [Path(__file__).resolve(), EXAMPLES / 'word_count.sak', EXAMPLES / 'latency_report.sak',
             PACKAGE / 'sakust.toml', PACKAGE / 'src/main.sak', PACKAGE / 'src/lib.sak']
    compiler = sha256()
    for path in sorted((ROOT / 'sakust').rglob('*')):
        if path.is_file() and path.suffix in ('.py', '.h', '.sak'):
            compiler.update(path.relative_to(ROOT).as_posix().encode() + b'\0' + sha256(path.read_bytes()).digest())
    return dict(compiler_sha256=compiler.hexdigest(),
                sources={p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in paths},
                inputs={name: sha256(data).hexdigest() for name, data in INPUTS.items()},
                stdout={**{name: expected(name).decode() for name in SOURCES}, 'test': TESTS.decode()},
                output_csv_sha256=sha256(INPUTS['candidate.csv']).hexdigest())


def environment():
    if os.name == 'nt':
        sys.path.insert(0, str(ROOT))
        from sakust.native import _compiler_environment
        binary = shutil.which('cl.exe', path=_compiler_environment()['PATH'])
        compiler = 'MSVC ' + Path(binary).parents[3].name
    else:
        compiler = subprocess.check_output([os.getenv('CC', 'cc'), '--version'], text=True, timeout=30).splitlines()[0]
    return dict(platform=platform.platform(), arch=platform.machine(), compiler=compiler,
                python=platform.python_version(), logical_cpus=os.cpu_count())


def invoke(command, stdout):
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    start = perf_counter_ns()
    p = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    elapsed = (perf_counter_ns() - start) / 1e6
    if p.returncode or p.stderr or p.stdout.replace(b'\r\n', b'\n') != stdout:
        raise ValueError((command, p.returncode, p.stdout[:240], p.stderr[:480], stdout[:240]))
    return round(elapsed, 3)


def inventory(cache):
    return {p.relative_to(cache): (p.stat().st_mtime_ns, sha256(p.read_bytes()).digest())
            for p in cache.rglob('*.sakbuild')}


def sample(work, name, action, mode, factor=1):
    cache = work / 'cache'
    before = inventory(cache)
    args = [work / s for s in ARGS[name]]
    target = work / (name + ('.exe' if os.name == 'nt' else '.bin'))
    source = work / name if name == 'order_release' else EXAMPLES / (name + '.sak')
    command = [sys.executable, '-m', 'sakust', action]
    if mode != 'uncached':
        command.extend(['--cache-dir', cache])
    command.append(source)
    dest = work / 'report.csv'
    dest.unlink(missing_ok=True)
    if action == 'build':
        target.unlink(missing_ok=True)
        elapsed = invoke([*command, '-o', target], f'built {target.resolve()}\n'.encode())
        invoke([target, *args], expected(name, factor))  # outside the build measurement
    elif action == 'run':
        elapsed = invoke([*command, '--', *args], expected(name, factor))
    else:
        elapsed = invoke(command, TESTS)
    if name == 'order_release' and action != 'test':
        if dest.read_bytes() != INPUTS['candidate.csv']:
            raise ValueError('unexpected published CSV')
    if any((work / filename).read_bytes() != data for filename, data in INPUTS.items()):
        raise ValueError('program changed its input')
    after = inventory(cache)
    if mode == 'miss':
        added = after.keys() - before.keys()
        if len(added) != 1 or not before.items() <= after.items():
            raise ValueError('expected exactly one new native cache entry')
    elif before != after:
        raise ValueError(f'{name} {action} {mode} changed the cache')
    return elapsed


def stats(values):
    return dict(samples_ms=values, min_ms=min(values), median_ms=median(values), max_ms=max(values),
                stdev_ms=round(pstdev(values), 3))


def experiment(work, timed):
    for name, data in INPUTS.items():
        (work / name).write_bytes(data)
    project = work / 'order_release'
    (project / 'src').mkdir(parents=True)
    for name in ('sakust.toml', 'src/main.sak', 'src/lib.sak'):
        shutil.copyfile(PACKAGE / name, project / name)
    cases = [(name, action) for name in SOURCES for action in ('build', 'run')]
    cases.append(('order_release', 'test'))
    runs, warmups = (RUNS, WARMUPS) if timed else (1, 0)
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), runs=runs, warmups=warmups,
                  provenance=provenance(), workloads={}, edits=[])
    if timed:
        result['environment'] = environment()
    for index, (name, action) in enumerate(cases):
        if action != 'run':
            sample(work, name, action, 'miss')
        samples = {'uncached': [], 'hit': []}
        for turn in range(-warmups, runs):
            for mode in (reversed(samples) if (index + turn) % 2 else samples):
                elapsed = sample(work, name, action, mode)
                if turn >= 0:
                    samples[mode].append(elapsed)
        result['workloads'][name + '.' + action] = {k: stats(v) for k, v in samples.items()}
        print('PASS', name, action, 'exact output and unchanged warm cache', flush=True)

    # Seed a fixed-width multiplier. Every subsequent update is new to the cache.
    lib = project / 'src/lib.sak'
    lib.write_bytes(edited(1))
    stamp = lib.stat()
    sample(work, 'order_release', 'run', 'miss')
    samples = {'uncached': [], 'miss': [], 'hit': []}
    for turn in range(-warmups, runs):
        factor = turn + WARMUPS + 2
        data = edited(factor)
        lib.write_bytes(data)
        os.utime(lib, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        if lib.stat().st_mtime_ns != stamp.st_mtime_ns or lib.stat().st_size != stamp.st_size:
            raise ValueError('could not preserve timestamp and size')
        order = ('miss', 'uncached') if turn % 2 else ('uncached', 'miss')
        for mode in (*order, 'hit'):
            elapsed = sample(work, 'order_release', 'run', mode, factor)
            if turn >= 0:
                samples[mode].append(elapsed)
        if turn >= 0:
            result['edits'].append(dict(factor=factor, bytes=len(data), sha256=sha256(data).hexdigest(),
                                         units=10000 * factor, mtime_ns=stamp.st_mtime_ns))
    result['workloads']['order_release.changed_import'] = {k: stats(v) for k, v in samples.items()}
    print('PASS order_release import changed at fixed size and mtime, fresh build and repeated run')
    return result


def verify(report):
    if (report['runs'], report['warmups'], report['provenance']) != (RUNS, WARMUPS, provenance()):
        raise ValueError('different source, inputs or run counts')
    if not datetime.fromisoformat(report['generated_at_utc']).tzinfo or not report['environment']['compiler']:
        raise ValueError('missing time zone or compiler')
    labels = {f'{name}.{cmd}' for name in SOURCES for cmd in ('build', 'run')}
    labels.update(('order_release.test', 'order_release.changed_import'))
    if set(report['workloads']) != labels:
        raise ValueError('incomplete workloads')
    for label, modes in report['workloads'].items():
        if set(modes) != ({'uncached', 'hit', 'miss'} if label.endswith('.changed_import') else {'uncached', 'hit'}):
            raise ValueError((label, 'unexpected modes'))
        for mode, series in modes.items():
            xs = series['samples_ms']
            if (len(xs) != RUNS or any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in xs)
                    or stats(xs) != series):
                raise ValueError((label, mode, 'invalid samples or statistics'))
    edits = report['edits']
    if len(edits) != RUNS or len({v['mtime_ns'] for v in edits}) != 1:
        raise ValueError('unexpected import timestamps')
    for factor, edit in enumerate(edits, WARMUPS + 2):
        data = edited(factor)
        if (edit['factor'], edit['bytes'], edit['sha256'], edit['units']) != (
                factor, len(data), sha256(data).hexdigest(), factor * 10000):
            raise ValueError('unexpected import or total')
    print('PASS source and input hashes, fixed-size edits, CLI expectations and all timing summaries')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--output', type=Path, help='time repeated CLI calls and save the checked samples')
    mode.add_argument('--verify', type=Path, help='verify a report against the current sources without compiling')
    args = parser.parse_args()
    if args.verify:
        verify(json.loads(args.verify.read_text('utf-8')))
    else:
        with tempfile.TemporaryDirectory(prefix='sakust cache ') as tmp:
            result = experiment(Path(tmp).resolve(), args.output is not None)
        if args.output:
            verify(result)
            args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
