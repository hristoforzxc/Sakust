"""Run the same message-history query on identical TSV files, alternating launch order."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import platform
import re
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from process_sample import sample
from run_benchmarks import PROJECT_ROOT as ROOT, _find_rustc


RELEASE = '3a9f3bc16882b144e557731f3fc7c7ca5d2343b4'
SAK = ROOT / 'examples/history_scan.sak'
RUST = ROOT / 'benchmarks/history/scan.rs'
HISTORY = RUST.parent
COMPAT = HISTORY / 'compat/history_scan.sak'
DRIVER = ROOT / 'benchmarks/rattle/program.sh'
SOURCES = (SAK, COMPAT, RUST, DRIVER, Path(__file__).resolve(), ROOT / 'benchmarks/process_sample.py',
           ROOT / 'benchmarks/process_sample.c',
           *(HISTORY / x for x in ('fast.rs', 'Cargo.toml', 'Cargo.lock', 'scan.cpp', 'scan.py')))
RELEASE_C = 'ce3993572f77187bd917bc609909750dac78b96739e406c36a87d096fd5cc202'
RATTLE = '3237c1496bb7566637d2bacf51c67d8c984d4e56'
RATTLE_SHA = 'f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0'
MANDATORY = ('Sakust', 'Rust release', 'Rust checked', 'Rust memchr', 'C++17')
STATIC = ('Sakust musl', 'Rust musl', 'Rust memchr musl', 'C++17 static')
RUST_MUSL = 'x86_64-unknown-linux-musl'
OPTIONAL = ('Sakust clang', 'Sakust 0.3.0', 'Sakust compat', 'Rattle', 'Python', *STATIC)
SCENARIOS = ('short', 'international', 'long', 'absent')


def digest(path):
    with path.open('rb') as f:
        h = sha256()
        for chunk in iter(lambda: f.read(1048576), b''):
            h.update(chunk)
    return h.hexdigest()


def generate(path, scenario, count):
    """Use complete records as an independent oracle, before encoding the TSV."""
    query = {'short': 'tomorrow', 'international': 'встреча', 'long': 'items/7491', 'absent': 'unreadable'}[scenario]
    bodies = {
        'short': ['Can you call me back?', 'Yes, tomorrow at noon.', 'OK', 'Not yet.', 'Coffee?'],
        'international': ['Я в пути 🚃', '你好，明天见', 'План на неделю\tвстреча в 18:00', 'ありがとう',
                          'Café près du métro', 'Résumé 📎', 'Редакция 2', 'ניפגש מחר'],
        'long': ['Order received. ' + 'Read the checklist before confirming. ' * 48 + suffix
                 for suffix in ['items/7490', 'items/7491', 'items/1385', 'items/7492']],
        'absent': ['update: unread messages', 'unread', 'unreadable'.replace('a', 'A'), 'u' * 80],
    }[scenario]
    unread = hits = unread_hits = 0
    last = ''
    with path.open('wb') as file:
        for i in range(1, count + 1):
            chat = 1 + (i * 101) % 1021
            flag = int((i * 7) % 23 < 6)
            text = bodies[(i * 17 + i // 73) % len(bodies)] + ' #' + str(i % 8191)
            file.write(f'{chat}\t{i}\t{flag}\t{text}'.encode())
            if i != count:
                file.write(b'\r\n' if i % 5 == 0 else b'\n')
            unread += flag
            if query in text:
                hits += 1
                unread_hits += flag
                last = f'{chat}\t{i}\t{text}\n'
    return query, (f'{count}\t{unread}\t{hits}\t{unread_hits}\n' + last).encode()


def schedule(names, runs):
    # Each adjacent pair reverses all pairwise execution orders. Over a whole
    # cycle each command also occupies every position equally often.
    result = []
    for i in range(0, runs, 2):
        j = (i // 2) % len(names)
        order = names[j:] + names[:j]
        result.extend([order, order[::-1]])
    return result


def summary(samples, count):
    wall = sorted(s['wall_ns'] for s in samples)
    def mid(key):
        return median(s[key] for s in samples) if all(s[key] is not None for s in samples) else None
    return dict(median_ms=round(median(wall) / 1e6, 3), p95_ms=round(wall[ceil(len(wall) * .95) - 1] / 1e6, 3),
                rows_per_second=round(count * 1e9 / median(wall)), median_cpu_ms=round(mid('cpu_ns') / 1e6, 3),
                median_peak_rss_bytes=mid('peak_rss_bytes'), median_peak_commit_bytes=mid('peak_commit_bytes'))


def cpu_name():
    if sys.platform == 'win32':
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            return winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()
    for line in Path('/proc/cpuinfo').read_text().splitlines():
        if line.startswith('model name'):
            return line.partition(':')[2].strip()
    return platform.processor() or platform.machine()


def compiler(cpp=False):
    if sys.platform == 'win32':
        sys.path.insert(0, str(ROOT))
        try:
            from sakust.native import _compiler_environment
        finally:
            sys.path.pop(0)
        env = _compiler_environment()
        cc = shutil.which('cl.exe', path=env['PATH'])
        data = subprocess.run([cc], env=env, capture_output=True, check=True).stderr
        version = 'MSVC ' + re.search(rb'\b\d+\.\d+\.\d+\b', data).group().decode()
    else:
        env = os.environ.copy()
        cc = shutil.which(env.get('CXX', 'c++') if cpp else env.get('CC', 'cc'))
        version = subprocess.check_output([cc, '--version'], text=True).splitlines()[0]
    return cc, env, version


def flags(name, system):
    windows = system == 'win32'
    if name == 'Sakust musl':
        return ['-target', 'x86_64-linux-musl', '-static', '-std=c11', '-O2', '-lm']
    if name == 'Rust musl':
        return [*flags('Rust release', system), '--target', RUST_MUSL]
    if name == 'Rust memchr musl':
        return [*flags('Rust memchr', system), '--target', RUST_MUSL]
    if name == 'C++17 static':
        return [*flags('C++17', system), '-static']
    if name.startswith('Sakust'):
        return (['/std:c11', '/W4', '/MT', '/O2', '/GL', '/utf-8', 'bcrypt.lib'] if windows
                else ['-std=c11', '-O2', '-lm'])
    if name == 'C++17':
        return (['/std:c++17', '/EHsc', '/MT', '/O2', '/GL', '/utf-8'] if windows
                else ['-std=c++17', '-O3', '-DNDEBUG', '-flto'])
    if name == 'Rust memchr':
        return ['--release', '--locked']
    if name == 'Rattle':
        return ['--unproved', '-O3']
    if name == 'Python':
        return ['-B', '-X', 'utf8']
    return ['--edition=2021', '-C', 'opt-level=3', '-C', 'overflow-checks=' + ('on' if name == 'Rust checked' else 'off')]


def emitted(project, dest, source=SAK):
    subprocess.run([sys.executable, '-B', '-m', 'sakust', 'emit-c', source, '-o', dest],
                   cwd=project, check=True, timeout=180)
    return digest(dest)


def source_hashes():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def compile_clang(source, output):
    """An extra host compiler, keeping cc and the user's CC unchanged."""
    clang = shutil.which('clang')
    if not clang or sys.platform != 'linux':
        raise ValueError('--clang requires Clang on Linux')
    version = subprocess.check_output([clang, '--version'], text=True).splitlines()[0]
    subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', source, '-o', output],
                   cwd=ROOT, env=dict(os.environ, CC=clang), check=True, timeout=180)
    return version


def compile_all(args, folder):
    commands = {}
    builds = {}
    _, _, c_version = compiler()
    for name, project, source in [('Sakust', ROOT, SAK),
                                  ('Sakust compat', ROOT if args.baseline else None, COMPAT),
                                  ('Sakust 0.3.0', args.baseline, COMPAT)]:
        if project is None:
            continue
        if name == 'Sakust 0.3.0':
            commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=project, text=True).strip()
            if commit != RELEASE or subprocess.check_output(['git', 'status', '--porcelain', '--', 'sakust'], cwd=project):
                raise ValueError('baseline must be a clean checkout of the v0.3.0 compiler')
        exe = folder / (name.replace(' ', '-') + '.exe')
        c_hash = emitted(project, exe.with_suffix('.c'), source)
        if name == 'Sakust 0.3.0' and c_hash != RELEASE_C:
            raise ValueError('unexpected 0.3.0 output')
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', source, '-o', exe],
                       cwd=project, check=True, timeout=180)
        commands[name] = [exe]
        builds[name] = dict(emitted_c_sha256=c_hash, version=c_version)
    if args.clang:
        exe = folder / 'sakust-clang'
        builds['Sakust clang'] = dict(version=compile_clang(SAK, exe),
                                      emitted_c_sha256=builds['Sakust']['emitted_c_sha256'])
        commands['Sakust clang'] = [exe]
    rustc, version = _find_rustc()
    for kind in ('release', 'checked'):
        name = f'Rust {kind}'
        exe = folder / f'rust-{kind}.exe'
        subprocess.run([rustc, *flags(name, sys.platform), RUST, '-o', exe], cwd=folder, check=True, timeout=180)
        commands[name] = [exe]
        builds[name] = dict(version=version)
    cargo = rustc.with_name('cargo' + rustc.suffix)
    if not cargo.exists():
        cargo = shutil.which('cargo')
    target = folder / 'target'
    subprocess.run([cargo, 'build', *flags('Rust memchr', sys.platform), '--manifest-path', HISTORY / 'Cargo.toml',
                    '--target-dir', target], cwd=folder, env=dict(os.environ, RUSTC=str(rustc)), check=True, timeout=300)
    commands['Rust memchr'] = [target / 'release' / ('history-memchr.exe' if os.name == 'nt' else 'history-memchr')]
    builds['Rust memchr'] = dict(version=version, memchr='2.8.4', lto='fat', codegen_units=1)
    cxx, env, cpp_version = compiler(cpp=True)
    cpp = folder / 'cpp.exe'
    output = ['/nologo', '/Fe:' + str(cpp)] if os.name == 'nt' else ['-o', cpp]
    subprocess.run([cxx, *flags('C++17', sys.platform), HISTORY / 'scan.cpp', *output],
                   cwd=folder, env=env, check=True, timeout=180)
    commands['C++17'] = [cpp]
    builds['C++17'] = dict(version=cpp_version)
    if args.static:
        zig = os.environ.get('SAKUST_ZIG', 'zig')
        version_zig = subprocess.check_output([zig, 'version'], text=True).strip()
        native = folder / 'sakust-musl'
        subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', SAK, '--target', 'linux-x64', '-o', native],
                       cwd=ROOT, timeout=300, check=True)
        commands['Sakust musl'] = [native]
        builds['Sakust musl'] = dict(version='Zig ' + version_zig,
                                     emitted_c_sha256=builds['Sakust']['emitted_c_sha256'])
        std = folder / 'rust-musl'
        subprocess.run([rustc, *flags('Rust musl', sys.platform), RUST, '-o', std], cwd=folder,
                       check=True, timeout=180)
        commands['Rust musl'] = [std]
        builds['Rust musl'] = dict(version=version)
        subprocess.run([cargo, 'build', *flags('Rust memchr musl', sys.platform), '--manifest-path',
                        HISTORY / 'Cargo.toml', '--target-dir', target], cwd=folder,
                       env=dict(os.environ, RUSTC=str(rustc)), check=True, timeout=300)
        commands['Rust memchr musl'] = [target / RUST_MUSL / 'release/history-memchr']
        builds['Rust memchr musl'] = dict(builds['Rust memchr'])
        static_cpp = folder / 'cpp-static'
        subprocess.run([cxx, *flags('C++17 static', sys.platform), HISTORY / 'scan.cpp', '-o', static_cpp],
                       cwd=folder, env=env, check=True, timeout=180)
        commands['C++17 static'] = [static_cpp]
        builds['C++17 static'] = dict(version=cpp_version)
    if args.python:
        commands['Python'] = [Path(sys.executable), *flags('Python', sys.platform), HISTORY / 'scan.py']
        builds['Python'] = dict(version=platform.python_version(), executable_kind='interpreter')
    if args.rattle is not None:
        if sys.platform != 'linux' or platform.machine() != 'x86_64':
            raise ValueError('Rattle requires x86-64 Linux')
        tool = args.rattle.resolve(strict=True)
        upstream = args.rattle_sources.resolve(strict=True)
        if digest(tool) != RATTLE_SHA:
            raise ValueError('Rattle compiler digest differs from the reproducible bootstrap')
        original = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=upstream, text=True).strip()
        if original != RATTLE or subprocess.check_output(['git', 'status', '--porcelain', '--', 'rattle/library'],
                                                          cwd=upstream):
            raise ValueError('expected the pinned Rattle library sources without edits')
        exe = folder / 'rattle-scan'
        subprocess.run(['bash', DRIVER, tool, upstream, RUST, exe], check=True, timeout=600)
        commands['Rattle'] = [exe]
        builds['Rattle'] = dict(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
    for name, cmd in commands.items():
        exe = cmd[0]
        if name in STATIC or name == 'Rattle':
            elf = subprocess.check_output(['readelf', '-l', '-d', exe], env=dict(os.environ, LC_ALL='C'))
            if b'INTERP' in elf or b'NEEDED' in elf:
                raise ValueError(f'{name} unexpectedly requires a dynamic loader or library')
            builds[name]['linkage'] = 'static'
        builds[name].update(flags=flags(name, sys.platform), executable_bytes=exe.stat().st_size,
                            executable_sha256=digest(exe))
    return commands, builds


def describe_input(path, scenario, rows):
    count = max(1, rows // 32) if scenario == 'long' else rows
    query, expected = generate(path, scenario, count)
    return dict(rows=count, bytes=path.stat().st_size, query=query, sha256=digest(path),
                output_sha256=sha256(expected).hexdigest()), expected


def verify(report, folder):
    def require(ok, detail):
        if not ok:
            raise ValueError(detail)
    def positive(n):
        return type(n) is int and n > 0
    require(report['schema'] == 2, 'unknown report schema')
    require(report['sources'] == source_hashes(), 'source identity')
    require(positive(report['rows']) and positive(report['cycles']), 'rows or cycles')
    system = report['system']
    require(system in ('win32', 'linux') and report['platform'] and report['cpu'] and
            positive(report['logical_cpus']) and report['python'], 'host metadata')
    names = list(report['builds'])
    require(set(MANDATORY) <= set(names) <= set(MANDATORY + OPTIONAL), 'implementations')
    require(('Sakust compat' in names) == ('Sakust 0.3.0' in names), 'paired baselines')
    if set(STATIC) & set(names):
        require(set(STATIC) <= set(names) and system == 'linux', 'static comparison set')
    require(report['runs'] == report['cycles'] * 2 * len(names), 'cycles')
    require(report['order'] == schedule(names, report['runs']), 'order')
    require(report['warmups'] == schedule(names, 2), 'warmups')
    require(tuple(report['cases']) == SCENARIOS, 'scenarios')
    for lang, build in report['builds'].items():
        require(positive(build['executable_bytes']) and re.fullmatch('[0-9a-f]{64}', build['executable_sha256']),
                (lang, 'executable metadata'))
        require(build['version'] and build['flags'] == flags(lang, system), (lang, 'build options'))
        if lang in STATIC or lang == 'Rattle':
            require(build['linkage'] == 'static', (lang, 'linkage'))
        if lang.startswith('Sakust'):
            expected = RELEASE_C if lang == 'Sakust 0.3.0' else emitted(
                ROOT, folder / 'check.c', COMPAT if lang == 'Sakust compat' else SAK)
            require(build['emitted_c_sha256'] == expected, (lang, 'compiler output'))
        if lang == 'Sakust clang':
            require(system == 'linux' and 'clang' in build['version'].lower(), 'Clang identity')
        if lang == 'Rattle':
            require(system == 'linux' and build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA
                    and build['mode'] == 'Rust dialect, unproved',
                    'Rattle build')
        if lang.startswith('Rust memchr'):
            require((build['memchr'], build['lto'], build['codegen_units']) == ('2.8.4', 'fat', 1), 'memchr options')
        if lang.startswith('Rust'):
            require(build['version'] == report['builds']['Rust release']['version'], 'mixed Rust versions')
    for key, case in report['cases'].items():
        info, _ = describe_input(folder / 'verify.tsv', key, report['rows'])
        require(info == case['input'], (key, 'inputs or oracle'))
        require(list(case['results']) == names, key)
        for lang, stats in case['results'].items():
            samples = stats['samples']
            require(len(samples) == report['runs'], (key, lang, 'sample count'))
            for i, s in enumerate(samples):
                require(s['round'] == i and s['slot'] == report['order'][i].index(lang), (key, lang, 'launch order'))
                require(s['output_sha256'] == info['output_sha256'], (key, lang, 'observed output'))
                require(positive(s['wall_ns']) and type(s['cpu_ns']) is int and s['cpu_ns'] >= 0, (key, lang, 'metrics'))
                if system == 'win32':
                    require(positive(s['peak_commit_bytes']) and positive(s['peak_rss_bytes']), 'Windows counters')
                else:
                    require(s['peak_commit_bytes'] is None and
                            (s['peak_rss_bytes'] is None or positive(s['peak_rss_bytes'])), 'Linux counters')
            require(stats['summary'] == summary(samples, info['rows']), (key, lang, 'summary'))
    print('PASS source and emitted C hashes, inputs, outputs, build options, order and summaries')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    dest = ap.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    ap.add_argument('--rows', type=int, default=400_000)
    ap.add_argument('--cycles', type=int, default=3)
    ap.add_argument('--baseline', type=Path, help='checkout of Sakust v0.3.0')
    ap.add_argument('--clang', action='store_true', help='also compile with Clang on Linux')
    ap.add_argument('--static', action='store_true', help='also build static programs for x86-64 Linux')
    ap.add_argument('--python', action='store_true', help='include CPython and interpreter startup')
    ap.add_argument('--rattle', type=Path, help='path to the pinned Rattle compiler for x86-64 Linux')
    ap.add_argument('--rattle-sources', type=Path, help='matching checkout of anthropics/rattle')
    args = ap.parse_args()
    if args.static and (sys.platform != 'linux' or platform.machine() != 'x86_64'):
        ap.error('--static requires x86-64 Linux')
    if bool(args.rattle) != bool(args.rattle_sources):
        ap.error('pass --rattle and --rattle-sources together')
    with TemporaryDirectory(prefix='history-') as td:
        folder = Path(td).resolve()
        if args.verify:
            return verify(json.loads(args.verify.read_bytes()), folder)
        if args.rows < 1 or args.cycles < 1:
            ap.error('--cycles and --rows must be positive')
        commands, builds = compile_all(args, folder)
        names = list(commands)
        runs = args.cycles * 2 * len(names)
        order = schedule(names, runs)
        warmups = schedule(names, 2)
        report = dict(schema=2, system=sys.platform, cycles=args.cycles, generated_at_utc=datetime.now(timezone.utc).isoformat(), platform=platform.platform(),
                      cpu=cpu_name(), logical_cpus=os.cpu_count(), python=platform.python_version(),
                      sources=source_hashes(), builds=builds, rows=args.rows,
                      warmups=warmups, runs=runs, order=order, cases={})
        path = folder / 'history.tsv'
        for key in SCENARIOS:
            info, expected = describe_input(path, key, args.rows)
            samples = {k: [] for k in commands}
            for i, sequence in enumerate(warmups + order):
                for slot, lang in enumerate(sequence):
                    run = sample([*commands[lang], path, info['query']], expected)
                    if digest(path) != info['sha256']:
                        raise RuntimeError(f'{lang} modified input')
                    if i >= len(warmups):
                        samples[lang].append(dict(round=i - len(warmups), slot=slot,
                                                  output_sha256=sha256(expected).hexdigest(), **asdict(run)))
            results = {}
            for lang in names:
                stats = summary(samples[lang], info['rows'])
                results[lang] = dict(summary=stats, samples=samples[lang])
                print(key, lang, stats, flush=True)
            report['cases'][key] = dict(input=info, results=results)
        verify(report, folder)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    main()
