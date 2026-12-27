"""Compare a checked byte pipeline with scalar and hand-vectorized native programs."""

from argparse import ArgumentParser
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256, shake_128
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from buffers import METER, TOTALS, meter
from history_scan import (DRIVER, RATTLE, RATTLE_SHA, ROOT, compiler, cpu_name, digest, emitted,
                          flags, schedule, summary)
from process_sample import sample
from run_benchmarks import _find_rustc


HERE = ROOT / 'benchmarks'
SAK = ROOT / 'examples/telemetry.sak'
RUST = HERE / 'telemetry/scan.rs'
SIMD = RUST.with_name('simd.rs')
CPP = RUST.with_suffix('.cpp')
PROBE = ROOT / 'sakust/runtime/cpu.h'
SOURCES = (SAK, RUST, SIMD, CPP, METER, TOTALS, DRIVER, PROBE, Path(__file__).resolve(),
           *(HERE / f for f in ('history_scan.py', 'buffers.py', 'process_sample.py', 'process_sample.c',
                                'run_benchmarks.py')))
PREVIOUS = 'Sakust 47baea2'
PREVIOUS_C = '63b5808516d64deb5f7aabb61ea8be30d26c1e65ca9048275ab9ab1c257a89fb'
PREVIOUS_METER = 'c41a74ad09ff1adf2331dae429ebc776b0759087f0d106e7ebb13aa2f8487f70'
SCALAR = '#define SK_FOLD_SCALAR 1\n'
CASES = {'middle': (64, 191), 'all': (0, 255), 'high': (249, 255)}
REQUIRED = ('Sakust', 'Sakust scalar', 'Sakust SSE2', 'Rust release', 'Rust checked', 'Rust SSE2', 'C++17', 'C++17 SSE2')
WIDE = ('Rust +avx2', 'C++17 +avx2', 'Rust AVX2', 'C++17 AVX2')
OPTIONAL = (PREVIOUS, 'Sakust clang', 'Rattle')
MAX_BYTES = 1 << 27


def sources():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def generate(path, size):
    # Generate a reproducible binary stream once, independent of the host PRNG.
    raw = shake_128(b'Sakust telemetry v1').digest(size)
    path.write_bytes(raw)
    return Counter(raw), sha256(raw).hexdigest()


def oracle(counts, signature, key):
    low, high = CASES[key]
    total = sum(value * counts[value] for value in range(low, high + 1))
    rows = counts.total()
    output = f'{rows}\t{total}\n'.encode('ascii')
    return (dict(rows=rows, bytes=rows, low=low, high=high, total=total, sha256=signature,
                 output_sha256=sha256(output).hexdigest()), output)


def check_inputs(commands, folder):
    path = folder / 'edge.bin'
    for raw, low, high in [(b'', 0, 255), (bytes(range(256)), 127, 128), (b'\xff' * 15, 255, 255),
                           (bytes(range(16)), 0, 0), (bytes(range(17)), 16, 255),
                           (bytes(range(159)), 12, 147), (bytes(range(193)), 0, 255),
                           (bytes(range(256)) * 256 + b'\xff\x01', 1, 254)]:
        path.write_bytes(raw)
        expected = f'{len(raw)}\t{sum(v for v in raw if low <= v <= high)}\n'.encode('ascii')
        for exe in commands.values():
            sample([exe, path, str(low), str(high)], expected)
            if path.read_bytes() != raw:
                raise ValueError('modified input')
    for args in [('25', '24'), ('-1', '5'), ('1', '256'), ('a', '7'), ('1',), ('1', '8', '1')]:
        for name, exe in commands.items():
            p = subprocess.run([exe, path, *args], cwd=folder, capture_output=True, timeout=15)
            if not p.returncode or p.stdout or path.read_bytes() != raw:
                raise ValueError((name, 'invalid bounds', args))


def supports_avx2(folder, cc, env):
    """Build the same feature probe with the same baseline ISA as the generated C."""
    source = folder / 'probe.c'
    binary = folder / 'probe.exe'
    source.write_text('#include <stdbool.h>\n#include <stddef.h>\n#define SK_LOCAL\n'
                      + PROBE.read_text('ascii') + '\nint main(void) { return sk_has_avx2() ? 0 : 1; }\n',
                      'ascii', newline='\n')
    opts = flags('Sakust', sys.platform)
    cmd = ([cc, '/nologo', *opts, source, '/Fe:' + str(binary)] if os.name == 'nt'
           else [cc, source, *opts, '-o', binary])
    subprocess.run(cmd, cwd=folder, env=env, check=True, timeout=90)
    status = subprocess.run([binary], cwd=folder, timeout=10).returncode
    if status not in (0, 1):
        raise RuntimeError(('feature detection failed', status))
    return status == 0


def options(name, system):
    if name in ('Rust +avx2', 'Rust AVX2'):
        manual = ['--cfg', 'band_avx2'] if name == 'Rust AVX2' else []
        return [*flags('Rust release', system), '-C', 'target-feature=+avx2', *manual]
    if name in ('C++17 +avx2', 'C++17 AVX2'):
        isa, define = ('/arch:AVX2', '/DBAND_AVX2') if system == 'win32' else ('-mavx2', '-DBAND_AVX2')
        return [*flags('C++17', system), isa, *([define] if name == 'C++17 AVX2' else [])]
    if name == 'C++17 SSE2':
        return [*flags('C++17', system), '/DBAND_SSE2' if system == 'win32' else '-DBAND_SSE2']
    return flags(name, system)


def metered(unit):
    return ('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT (96*1024*1024)\n'
            + METER.read_text('ascii') + '\n' + TOTALS.read_text('ascii') + '\n' + unit)


def units(folder, baseline):
    path = folder / 'generated.c'
    emitted(ROOT, path, SAK)
    current = path.read_text('ascii')
    body = current.split('sk_fn_8_band_sum(')[2].split('\n}')[0]
    if ' = sk_byte_fold(' not in body or 'sk_byte_array(' in body or 'sk_array_make(' in body:
        raise ValueError('expected a fused reduction of immutable bytes')
    result = {'Sakust': current, 'Sakust scalar': SCALAR + current, 'Sakust clang': current,
              'Sakust SSE2': '#define SK_NO_AVX2 1\n' + current}
    if baseline:
        if emitted(baseline.resolve(strict=True), path, SAK) != PREVIOUS_C:
            raise ValueError('expected C generated by Sakust 47baea2 on the same source')
        result[PREVIOUS] = path.read_text('ascii')
    return result


def prepare(folder, args):
    cc, env, c_version = compiler()
    wide = supports_avx2(folder, cc, env)
    names = [*REQUIRED, *(WIDE if wide else ())]
    if args.baseline:
        names.append(PREVIOUS)
    if args.clang:
        names.append('Sakust clang')
    if args.rattle:
        names.append('Rattle')
    binaries, counters, builds = {}, {}, {}
    cpp, cpp_env, cpp_version = compiler(cpp=True)
    rustc, rust_version = _find_rustc()
    code = units(folder, args.baseline)
    for index, name in enumerate(names):
        binary = folder / f'bench{index}.exe'
        opts = options(name, sys.platform)
        build = dict(flags=opts)
        if name in code:
            tool = cc
            build['version'] = c_version
            if name == 'Sakust clang':
                tool = shutil.which('clang')
                build['version'] = subprocess.check_output([tool, '--version'], text=True).splitlines()[0]
            instrumented = folder / f'bench{index}-heap.exe'
            for dest, text in ((binary, code[name]), (instrumented, metered(code[name]))):
                path = dest.with_suffix('.c')
                path.write_text(text, 'ascii', newline='\n')
                command = ([tool, '/nologo', *opts, path, '/Fe:' + str(dest)] if os.name == 'nt'
                           else [tool, path, *opts, '-o', dest])
                subprocess.run(command, cwd=folder, env=env, check=True, timeout=180)
            build.update(emitted_c_sha256=digest(binary.with_suffix('.c')),
                         metered_c_sha256=digest(instrumented.with_suffix('.c')),
                         metered_executable_sha256=digest(instrumented))
            counters[name] = instrumented
        elif name.startswith('Rust'):
            build['version'] = rust_version
            source = SIMD if name in ('Rust SSE2', 'Rust AVX2') else RUST
            subprocess.run([rustc, *opts, source, '-o', binary], cwd=folder, check=True, timeout=180)
        elif name.startswith('C++'):
            build['version'] = cpp_version
            out = ['/nologo', '/Fe:' + str(binary)] if os.name == 'nt' else ['-o', binary]
            subprocess.run([cpp, *opts, CPP, *out], cwd=folder, env=cpp_env, check=True, timeout=180)
        else:
            tool = args.rattle.resolve(strict=True)
            upstream = args.rattle_sources.resolve(strict=True)
            if digest(tool) != RATTLE_SHA or subprocess.check_output(
                    ['git', 'status', '--porcelain', '--', 'rattle/library'], cwd=upstream):
                raise ValueError('expected pinned Rattle compiler and unchanged library')
            subprocess.run(['bash', DRIVER, tool, upstream, RUST, binary], check=True, timeout=600)
            build.update(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
        build.update(executable_bytes=binary.stat().st_size, executable_sha256=digest(binary))
        binaries[name], builds[name] = binary, build
    check_inputs(binaries, folder)
    return binaries, counters, builds, wide


def verify(report, folder):
    def require(ok, why):
        if not ok:
            raise ValueError(why)

    def positive(n):
        return type(n) is int and n > 0

    def signature(s):
        return isinstance(s, str) and re.fullmatch('[0-9a-f]{64}', s)

    require(report['schema'] == 'telemetry/1' and report['sources'] == sources(), 'schema or source')
    system = report['system']
    require(system in ('win32', 'linux') and report['cpu'] and report['python'] and report['platform'] and
            report['machine'].lower() in ('amd64', 'x86_64') and positive(report['logical_cpus']), 'host')
    size = report['rows']
    require(positive(size) and size <= MAX_BYTES and positive(report['cycles']) and report['cycles'] <= 16, 'size')
    names = list(report['builds'])
    require(type(report['avx2']) is bool, 'missing ISA metadata')
    required = [*REQUIRED, *(WIDE if report['avx2'] else ())]
    require(names == [*required, *(n for n in OPTIONAL if n in names)], 'build set or order')
    runs = 2 * len(names) * report['cycles']
    require(report['runs'] == runs and report['order'] == schedule(names, runs) and
            report['warmups'] == schedule(names, 2), 'launch order')
    require(list(report['cases']) == list(CASES), 'cases')
    code = units(folder, None)
    for name, build in report['builds'].items():
        require(build['flags'] == options(name, system) and build['version'] and
                positive(build['executable_bytes']) and signature(build['executable_sha256']), (name, 'build'))
        if name == 'Rattle':
            require(system == 'linux' and build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA
                    and build['mode'] == 'Rust dialect, unproved', 'Rattle')
        if name.startswith('Sakust'):
            if name == PREVIOUS:
                expected, counter = PREVIOUS_C, PREVIOUS_METER
            else:
                expected = sha256(code[name].encode('ascii')).hexdigest()
                counter = sha256(metered(code[name]).encode('ascii')).hexdigest()
            require(build['emitted_c_sha256'] == expected and build['metered_c_sha256'] == counter and
                    signature(build['metered_executable_sha256']), (name, 'emitted C'))
            if name == 'Sakust clang':
                require(system == 'linux' and 'clang' in build['version'].lower(), 'Clang')
            else:
                require(build['version'] == report['builds']['Sakust']['version'], 'mixed C versions')
        for prefix, other in [('Rust', 'Rust release'), ('C++', 'C++17')]:
            if name.startswith(prefix):
                require(build['version'] == report['builds'][other]['version'], (prefix, 'mixed versions'))
    counts, digest_hex = generate(folder / 'verify.bin', size)
    for key, case in report['cases'].items():
        info, _ = oracle(counts, digest_hex, key)
        require(case['input'] == info and list(case['results']) == names, (key, 'oracle'))
        for name, result in case['results'].items():
            data = result['samples']
            require(len(data) == runs, (key, name, 'sample count'))
            for i, row in enumerate(data):
                require(row['round'] == i and row['slot'] == report['order'][i].index(name) and
                        row['output_sha256'] == info['output_sha256'], (key, name, 'observation'))
                require(positive(row['wall_ns']) and type(row['cpu_ns']) is int and row['cpu_ns'] >= 0,
                        (key, name, 'time'))
                peak, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                if system == 'win32':
                    require(positive(peak) and positive(commit), (key, name, 'memory'))
                else:
                    require(commit is None and (peak is None or positive(peak)), (key, name, 'memory'))
            require(result['summary'] == summary(data, size), (key, name, 'summary'))
            require(('heap' in result) == name.startswith('Sakust'), (key, name, 'meter coverage'))
            if 'heap' in result:
                h = result['heap']
                require(positive(h['calls']) and positive(h['peak_bytes']) and positive(h['requested_bytes']) and
                        h['requested_bytes'] >= h['peak_bytes'] and h['live_bytes'] == 0,
                        (key, name, 'allocation counters'))
                require(h['peak_bytes'] >= 65536, (key, name, 'missing input buffer'))
                if name != PREVIOUS:
                    # Reuse a single block, allowing for fixed overhead, the
                    # path, argument conversion and final decimal formatting.
                    require(h['calls'] <= 24 and h['requested_bytes'] < 98304,
                            (key, name, 'unbounded temporary storage'))
    print('PASS telemetry inputs, sums, builds, launch order, observations, allocation counters and summaries')


def measure(folder, args):
    commands, counters, builds, wide = prepare(folder, args)
    names = list(commands)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    report = dict(schema='telemetry/1', system=sys.platform, platform=platform.platform(), machine=platform.machine(),
                  python=platform.python_version(), cpu=cpu_name(), logical_cpus=os.cpu_count(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=sources(), rows=args.rows,
                  builds=builds, avx2=wide, cycles=args.cycles, runs=runs, order=order, warmups=warmups, cases={})
    path = folder / 'signal.bin'
    counts, signature = generate(path, args.rows)
    for key in CASES:
        info, expected = oracle(counts, signature, key)
        argv = [path, str(info['low']), str(info['high'])]
        results = {name: dict(samples=[]) for name in names}
        for i, seq in enumerate(warmups + order, -len(warmups)):
            for pos, name in enumerate(seq):
                run = sample([commands[name], *argv], expected)
                if digest(path) != signature:
                    raise ValueError((name, 'input changed'))
                if i >= 0:
                    results[name]['samples'].append(dict(round=i, slot=pos, output_sha256=info['output_sha256'],
                                                         **asdict(run)))
        for name, result in results.items():
            result['summary'] = summary(result['samples'], args.rows)
            if name in counters:
                cmd = [counters[name], *argv]
                h = meter(cmd, expected, subprocess.DEVNULL)
                if meter(cmd, expected, subprocess.DEVNULL) != h or digest(path) != signature:
                    raise ValueError((name, 'inconsistent meter or changed input'))
                result['heap'] = h
            print(key, name, result['summary'], result.get('heap', ''), flush=True)
        report['cases'][key] = dict(input=info, results=results)
    verify(report, folder)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


def main():
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--rows', type=int, default=16 * 1024 * 1024 + 29, help='input size in bytes')
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--baseline', type=Path, help='checkout or archive of Sakust 47baea2')
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--rattle-sources', type=Path)
    parser.add_argument('--clang', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.rows <= MAX_BYTES or not 1 <= args.cycles <= 16:
        parser.error(f'expected 1..{MAX_BYTES} bytes and 1..16 cycles')
    if bool(args.rattle) != bool(args.rattle_sources):
        parser.error('supply --rattle and --rattle-sources together')
    if not args.verify:
        if sys.platform not in ('linux', 'win32') or platform.machine().lower() not in ('x86_64', 'amd64'):
            parser.error('the explicit SSE2 controls require x86-64 Windows or Linux')
        if (args.rattle or args.clang) and sys.platform != 'linux':
            parser.error('Rattle and Clang measurements require Linux')
    with TemporaryDirectory(prefix='telemetry-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder)
        else:
            measure(folder, args)


if __name__ == '__main__':
    main()
