"""Common build, sampling and replay checks for bounded binary streams."""

from argparse import ArgumentParser
from collections.abc import Callable
from dataclasses import asdict, dataclass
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

from buffers import METER, TOTALS, meter
from history_scan import (DRIVER, RATTLE, RATTLE_SHA, ROOT, compiler, cpu_name, digest,
                          flags, schedule, summary)
from process_sample import sample
from run_benchmarks import _find_rustc


HERE = ROOT / 'benchmarks'
PROBE = ROOT / 'sakust/runtime/cpu.h'
COMMON = (METER, TOTALS, DRIVER, PROBE, Path(__file__).resolve(),
          *(HERE / f for f in ('history_scan.py', 'buffers.py', 'process_sample.py', 'process_sample.c',
                               'run_benchmarks.py')))
MAX_BYTES = 1 << 27
STATIC = ('Sakust musl', 'Rust musl', 'C++17 static')
MUSL = {'Sakust musl': 'Sakust', 'Sakust buffer musl': 'Sakust buffer'}


def static_builds(required):
    return (*STATIC, *(name for name, base in MUSL.items() if name not in STATIC and base in required))


def add_musl_units(code):
    for name, base in MUSL.items():
        if base in code:
            code[name] = code[base]


def check_static(binary):
    elf = subprocess.check_output(['readelf', '-l', '-d', binary], env=dict(os.environ, LC_ALL='C'), timeout=30)
    if b'INTERP' in elf or b'NEEDED' in elf or b'LOAD' not in elf:
        raise ValueError(f'{binary.name}: expected a static ELF executable')


def check_set(names, required, previous, system):
    optional = (previous, 'Sakust clang', 'Rattle')
    expected = [*required, *(n for n in optional if n and n in names)]
    if set(static_builds(required)).intersection(names):
        if system != 'linux':
            raise ValueError('static comparisons require Linux')
        expected.extend(static_builds(required))
    if names != expected:
        raise ValueError('build set or order')


@dataclass(frozen=True)
class StreamSuite:
    schema: str
    sources: tuple[Path, ...]
    required: tuple[str, ...]
    wide: tuple[str, ...]
    previous: str | None
    previous_c: str | None
    previous_meter: str | None
    cases: tuple[str, ...]
    rust: Path
    cpp: Path
    units: Callable
    generate: Callable
    oracle: Callable
    arguments: Callable
    check_inputs: Callable
    simd: Path | None = None
    max_requested: int = 98304
    max_bytes: int = MAX_BYTES
    check_heap: Callable | None = None
    max_baseline: int = MAX_BYTES
    min_peak: int = 65536
    per_case: bool = False
    unit: str = 'bytes'
    default_rows: int = 16 * 1024 * 1024 + 29
    rust_blocks: Path | None = None
    heap_limit_mib: int = 96

    def inputs(self, path, size):
        # Most stream suites reuse one file. Event-log scenarios need distinct
        # data rather than a mode-specific branch inside the measured programs.
        if not self.per_case:
            payload, signature = self.generate(path, size)
        for key in self.cases:
            if self.per_case:
                payload, signature = self.generate(path, size, key)
            yield key, signature, self.oracle(payload, signature, key)

    def hashes(self):
        return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                for p in (*self.sources, *COMMON)}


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
    if name == 'Rust stable':
        return [*flags('Rust release', system), '--cfg', 'stable_order']
    if name in ('Rust +avx2', 'Rust AVX2'):
        manual = ['--cfg', 'band_avx2'] if name == 'Rust AVX2' else []
        return [*flags('Rust release', system), '-C', 'target-feature=+avx2', *manual]
    if name in ('C++17 +avx2', 'C++17 AVX2'):
        isa, define = ('/arch:AVX2', '/DBAND_AVX2') if system == 'win32' else ('-mavx2', '-DBAND_AVX2')
        return [*flags('C++17', system), isa, *([define] if name == 'C++17 AVX2' else [])]
    if name == 'C++17 SSE2':
        return [*flags('C++17', system), '/DBAND_SSE2' if system == 'win32' else '-DBAND_SSE2']
    return flags('Sakust musl' if name in MUSL else name, system)


def metered(unit, limit_mib=96):
    return (f'#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT ({limit_mib}*1024*1024)\n'
            + METER.read_text('ascii') + '\n' + TOTALS.read_text('ascii') + '\n' + unit)


def prepare(folder, args, suite):
    cc, env, c_version = compiler()
    wide = supports_avx2(folder, cc, env)
    names = [*suite.required, *(suite.wide if wide else ())]
    if args.baseline:
        if not suite.previous:
            raise ValueError('this suite uses a built-in control')
        names.append(suite.previous)
    if args.clang:
        names.append('Sakust clang')
    if args.rattle:
        names.append('Rattle')
    if args.static:
        names.extend(static_builds(suite.required))
    binaries, counters, builds = {}, {}, {}
    cpp, cpp_env, cpp_version = compiler(cpp=True)
    rustc, rust_version = _find_rustc()
    code = suite.units(folder, args.baseline)
    if args.static:
        add_musl_units(code)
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
            if name in MUSL:
                tool = os.environ.get('SAKUST_ZIG', 'zig')
                build['version'] = 'Zig ' + subprocess.check_output([tool, 'version'], text=True).strip()
            instrumented = folder / f'bench{index}-heap.exe'
            for dest, text in ((binary, code[name]), (instrumented, metered(code[name], suite.heap_limit_mib))):
                path = dest.with_suffix('.c')
                path.write_text(text, 'ascii', newline='\n')
                command = ([tool, '/nologo', *opts, path, '/Fe:' + str(dest)] if os.name == 'nt'
                           else [tool, *(['cc'] if name in MUSL else []), path, *opts, '-o', dest])
                subprocess.run(command, cwd=folder, env=env, check=True, timeout=300)
                if name in MUSL:
                    check_static(dest)
            build.update(emitted_c_sha256=digest(binary.with_suffix('.c')),
                         metered_c_sha256=digest(instrumented.with_suffix('.c')),
                         metered_executable_sha256=digest(instrumented))
            counters[name] = instrumented
        elif name.startswith('Rust'):
            build['version'] = rust_version
            source = suite.simd if name in ('Rust SSE2', 'Rust AVX2') else suite.rust
            if name == 'Rust blocks':
                source = suite.rust_blocks
            subprocess.run([rustc, *opts, source, '-o', binary], cwd=folder, check=True, timeout=180)
        elif name.startswith('C++'):
            build['version'] = cpp_version
            out = ['/nologo', '/Fe:' + str(binary)] if os.name == 'nt' else ['-o', binary]
            subprocess.run([cpp, *opts, suite.cpp, *out], cwd=folder, env=cpp_env, check=True, timeout=180)
        else:
            tool = args.rattle.resolve(strict=True)
            upstream = args.rattle_sources.resolve(strict=True)
            if digest(tool) != RATTLE_SHA or subprocess.check_output(
                    ['git', 'status', '--porcelain', '--', 'rattle/library'], cwd=upstream):
                raise ValueError('expected pinned Rattle compiler and unchanged library')
            subprocess.run(['bash', DRIVER, tool, upstream, suite.rust_blocks or suite.rust, binary], check=True, timeout=600)
            build.update(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
        if name in static_builds(suite.required) or name == 'Rattle':
            if name not in MUSL:
                check_static(binary)
            build['linkage'] = 'static'
        build.update(executable_bytes=binary.stat().st_size, executable_sha256=digest(binary))
        binaries[name], builds[name] = binary, build
    suite.check_inputs(binaries, folder)
    return binaries, counters, builds, wide


def verify(report, folder, suite):
    def require(ok, why):
        if not ok:
            raise ValueError(why)

    def positive(n):
        return type(n) is int and n > 0

    def signature(s):
        return isinstance(s, str) and re.fullmatch('[0-9a-f]{64}', s)

    require(report['schema'] == suite.schema and report['sources'] == suite.hashes(), 'schema or source')
    system = report['system']
    require(system in ('win32', 'linux') and report['cpu'] and report['python'] and report['platform'] and
            report['machine'].lower() in ('amd64', 'x86_64') and positive(report['logical_cpus']), 'host')
    size = report['rows']
    require(positive(size) and size <= suite.max_bytes and positive(report['cycles']) and report['cycles'] <= 16, 'size')
    names = list(report['builds'])
    require(type(report['avx2']) is bool, 'missing ISA metadata')
    require(suite.previous not in names or size <= suite.max_baseline, 'baseline input size')
    required = [*suite.required, *(suite.wide if report['avx2'] else ())]
    check_set(names, required, suite.previous, system)
    runs = 2 * len(names) * report['cycles']
    require(positive(report['runs']) and report['runs'] == runs and report['order'] == schedule(names, runs) and
            report['warmups'] == schedule(names, 2), 'launch order')
    require(list(report['cases']) == list(suite.cases), 'cases')
    code = suite.units(folder, None)
    add_musl_units(code)
    for name, build in report['builds'].items():
        require(build['flags'] == options(name, system) and build['version'] and
                positive(build['executable_bytes']) and signature(build['executable_sha256']), (name, 'build'))
        if name in static_builds(suite.required) or name == 'Rattle':
            require(build.get('linkage') == 'static', (name, 'static executable'))
        else:
            require('linkage' not in build, (name, 'unexpected static label'))
        if name == 'Rattle':
            require(system == 'linux' and report['avx2'] and build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA
                    and build['mode'] == 'Rust dialect, unproved', 'Rattle')
        if name.startswith('Sakust'):
            if name == suite.previous:
                expected, counter = suite.previous_c, suite.previous_meter
            else:
                expected = sha256(code[name].encode('ascii')).hexdigest()
                counter = sha256(metered(code[name], suite.heap_limit_mib).encode('ascii')).hexdigest()
            require(build['emitted_c_sha256'] == expected and build['metered_c_sha256'] == counter and
                    signature(build['metered_executable_sha256']), (name, 'emitted C'))
            if name == 'Sakust clang':
                require(system == 'linux' and 'clang' in build['version'].lower(), 'Clang')
            elif name in MUSL:
                require(re.fullmatch(r'Zig [0-9]+[.][0-9]+[.][0-9]+\S*', build['version']), 'Zig version')
            else:
                require(build['version'] == report['builds']['Sakust']['version'], 'mixed C versions')
        for prefix, other in [('Rust', 'Rust release'), ('C++', 'C++17')]:
            if name.startswith(prefix):
                require(build['version'] == report['builds'][other]['version'], (prefix, 'mixed versions'))
    for key, _, (info, _) in suite.inputs(folder / 'verify.bin', size):
        case = report['cases'][key]
        require(case['input'] == info and list(case['results']) == names, (key, 'oracle'))
        for name, result in case['results'].items():
            data = result['samples']
            require(len(data) == runs, (key, name, 'sample count'))
            for i, row in enumerate(data):
                require(type(row['round']) is int and type(row['slot']) is int and
                        row['round'] == i and row['slot'] == report['order'][i].index(name) and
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
                        h['requested_bytes'] >= h['peak_bytes'] and type(h['live_bytes']) is int and h['live_bytes'] == 0,
                        (key, name, 'allocation counters'))
                require(h['peak_bytes'] >= suite.min_peak, (key, name, 'missing input buffer'))
                if suite.check_heap:
                    suite.check_heap(name, key, info, h)
                elif name != suite.previous:
                    # Include the final short read and fixed argument/formatting costs.
                    require(h['calls'] <= 24 and h['requested_bytes'] < suite.max_requested,
                            (key, name, 'unbounded temporary storage'))
    print('PASS', suite.schema, 'inputs, output hashes, builds, order, observations, counters and summaries')


def measure(folder, args, suite):
    if args.baseline and args.rows > suite.max_baseline:
        raise ValueError(f'with --baseline use at most --rows {suite.max_baseline}')
    commands, counters, builds, wide = prepare(folder, args, suite)
    names = list(commands)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    report = dict(schema=suite.schema, system=sys.platform, platform=platform.platform(), machine=platform.machine(),
                  python=platform.python_version(), cpu=cpu_name(), logical_cpus=os.cpu_count(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=suite.hashes(), rows=args.rows,
                  builds=builds, avx2=wide, cycles=args.cycles, runs=runs, order=order, warmups=warmups, cases={})
    path = folder / 'signal.bin'
    for key, signature, (info, expected) in suite.inputs(path, args.rows):
        argv = [path, *suite.arguments(key, info)]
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
                if (digest(path) != signature or meter(cmd, expected, subprocess.DEVNULL) != h or
                        digest(path) != signature):
                    raise ValueError((name, 'inconsistent meter or changed input'))
                result['heap'] = h
            print(key, name, result['summary'], result.get('heap', ''), flush=True)
        report['cases'][key] = dict(input=info, results=results)
    verify(report, folder, suite)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


def main(suite, description):
    parser = ArgumentParser(description=description)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--rows', type=int, default=min(suite.max_bytes, suite.default_rows),
                        help='input size in ' + suite.unit)
    parser.add_argument('--cycles', type=int, default=1)
    if suite.previous:
        parser.add_argument('--baseline', type=Path, help='checkout or archive of ' + suite.previous)
    else:
        parser.set_defaults(baseline=None)
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--rattle-sources', type=Path)
    parser.add_argument('--clang', action='store_true')
    parser.add_argument('--static', action='store_true', help='add musl Sakust, musl Rust and static C++ on Linux')
    args = parser.parse_args()
    if not 1 <= args.rows <= suite.max_bytes or not 1 <= args.cycles <= 16:
        parser.error(f'expected 1..{suite.max_bytes} {suite.unit} and 1..16 cycles')
    if bool(args.rattle) != bool(args.rattle_sources):
        parser.error('supply --rattle and --rattle-sources together')
    if not args.verify:
        if sys.platform not in ('linux', 'win32') or platform.machine().lower() not in ('x86_64', 'amd64'):
            parser.error('the native comparisons require x86-64 Windows or Linux')
        if (args.rattle or args.clang or args.static) and sys.platform != 'linux':
            parser.error('Rattle, Clang and static comparisons require Linux')
    with TemporaryDirectory(prefix=suite.schema.partition('/')[0] + '-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder, suite)
        else:
            measure(folder, args, suite)
