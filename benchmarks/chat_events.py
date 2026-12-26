"""Replay a fixed-width chat event stream. Compare independent, checked outputs."""

from argparse import ArgumentParser
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from history_scan import (DRIVER, RATTLE, RATTLE_SHA, RELEASE, ROOT, compile_clang, compiler, cpu_name, digest, emitted,
                          flags, schedule, summary)
from process_sample import sample
from run_benchmarks import _find_rustc


SAK = ROOT / 'examples/chat_events.sak'
RUST = ROOT / 'benchmarks/events/consume.rs'
CPP = RUST.with_suffix('.cpp')
COMPAT = RUST.parent / 'compat/chat_events.sak'
SOURCES = (SAK, COMPAT, RUST, CPP, DRIVER, Path(__file__).resolve(), *(ROOT / 'benchmarks' / f for f in
           ('history_scan.py', 'process_sample.py', 'process_sample.c', 'run_benchmarks.py')))
REQUIRED = ('Sakust', 'Rust release', 'Rust checked', 'C++17')
STATIC = ('Sakust musl', 'Rust musl', 'C++17 static')
CASES = {'notifications': 64, 'reconnect': 1024, 'many chats': 32768}
RECORD = struct.Struct('<IIII')


def sources():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def generate(path, key, rows):
    """Generate events and derive the oracle from their histories before encoding."""
    size = CASES[key]
    state = 4513
    # Count new messages monotonically. A read receipt updates the base,
    # independently of the clients' increment/reset implementation.
    last, messages, seen = ([0] * size for _ in range(3))
    accepted = traffic = 0
    with path.open('wb') as out:
        chunk = bytearray()
        for seq in range(1, rows + 1):
            state = (1664525 * state + 1013904223) % 2**32
            chat = (state >> 12) % size
            number = seq
            if key == 'reconnect' and state % 11 < 5 and last[chat]:
                number = max(1, last[chat] - state % 3)
            kind = 2 if state % 23 == 0 else (1 if (state >> 6) % 5 == 0 else 0)
            length = 0 if kind == 2 else (state >> 4) % 65537
            if number > last[chat]:
                last[chat] = number
                accepted += 1
                traffic += length
                messages[chat] += kind == 0
                if kind == 2:
                    seen[chat] = messages[chat]
            chunk.extend(RECORD.pack(chat, number, kind, length))
            if len(chunk) >= 65536:
                out.write(chunk)
                chunk.clear()
        out.write(chunk)
    values = [accepted, rows - accepted, size - last.count(0), sum(messages) - sum(seen),
              traffic, sum(i * high for i, high in enumerate(last, 1))]
    want = ('\t'.join(map(str, values)) + '\n').encode('ascii')
    return dict(rows=rows, chats=size, bytes=path.stat().st_size, sha256=digest(path),
                output_sha256=sha256(want).hexdigest(), totals=values), want


def check_inputs(commands, folder):
    # Also check invalid replays. A stale sequence cannot hide a bad payload.
    path = folder / 'edges.bin'
    one = RECORD.pack(0, 8, 0, 1)
    for raw in [one + b'\0', one[:-1], RECORD.pack(2, 1, 0, 1), RECORD.pack(0, 0, 1, 0),
                one + RECORD.pack(0, 7, 3, 0), one + RECORD.pack(0, 8, 2, 1), RECORD.pack(1, 1, 1, 16777217),
                one * 4096 + RECORD.pack(0, 7, 2, 1)]:
        path.write_bytes(raw)
        for name, exe in commands.items():
            result = subprocess.run([exe, path, '2'], cwd=folder, capture_output=True, timeout=10)
            if result.returncode == 0 or result.stdout or path.read_bytes() != raw:
                raise ValueError((name, 'invalid input', raw))
    # Switch into replay mode, then back to ordered delivery. A late receipt
    # cannot clear unread messages, and a late payload cannot add traffic.
    ordered = b''.join(RECORD.pack(0, seq, 0, 2) for seq in range(9, 4105))
    mixed = one * 4096 + ordered + RECORD.pack(0, 4103, 2, 0) + RECORD.pack(0, 7, 1, 100)
    # A high bit in the sequence can turn a packed Int negative. Compare
    # the extracted sequence as unsigned. A stale receipt must not clear it.
    high = b''.join(RECORD.pack(1, seq, kind, n) for seq, kind, n in (
        (2147483647, 0, 4), (2147483648, 0, 5), (4294967295, 0, 7),
        (2147483648, 2, 0), (4294967295, 0, 1), (1, 2, 0)))
    for raw, want in [(high, b'3\t3\t1\t3\t16\t8589934590\n'),
                      (one * 4096 + high, b'4\t4098\t2\t4\t17\t8589934598\n'),
                      (b'', b'0\t0\t0\t0\t0\t0\n'),
                      (mixed, b'4097\t4097\t1\t4097\t8193\t4104\n'),
                      (one * 4096 + RECORD.pack(1, 4294967295, 1, 16777216),
                       b'2\t4095\t2\t1\t16777217\t8589934598\n')]:
        path.write_bytes(raw)
        for exe in commands.values():
            sample([exe, path, '2'], want)
            if path.read_bytes() != raw:
                raise ValueError('modified input')


def prepare(folder, args):
    commands, builds = {}, {}
    _, _, cc_version = compiler()
    cxx, env, cpp_version = compiler(cpp=True)
    rustc, rust_version = _find_rustc()
    if args.baseline:
        rev = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=args.baseline, text=True).strip()
        if rev != RELEASE or subprocess.check_output(['git', 'status', '--porcelain', '--', 'sakust'], cwd=args.baseline):
            raise ValueError('expected clean v0.3.0 compiler')
    names = [*REQUIRED]
    if args.baseline:
        names.extend(('Sakust compat', 'Sakust 0.3.0'))
    if args.clang:
        names.append('Sakust clang')
    if args.static:
        names.extend(STATIC)
    if args.rattle:
        names.append('Rattle')
    for name in names:
        exe = folder / (name.replace(' ', '-') + '.exe')
        options = flags(name, sys.platform)
        build = dict(flags=options)
        if name.startswith('Sakust'):
            source = args.baseline if name == 'Sakust 0.3.0' else ROOT
            program = COMPAT if name in ('Sakust 0.3.0', 'Sakust compat') else SAK
            build['emitted_c_sha256'] = emitted(source, exe.with_suffix('.c'), program)
            command = [sys.executable, '-B', '-m', 'sakust', 'build', program, '-o', exe]
            build['version'] = cc_version
            if name == 'Sakust musl':
                command.extend(['--target', 'linux-x64'])
                zig = os.environ.get('SAKUST_ZIG', 'zig')
                build['version'] = 'Zig ' + subprocess.check_output([zig, 'version'], text=True).strip()
            if name == 'Sakust clang':
                build['version'] = compile_clang(program, exe)
            else:
                subprocess.run(command, cwd=source, check=True, timeout=300)
        elif name.startswith('Rust'):
            build['version'] = rust_version
            subprocess.run([rustc, *options, RUST, '-o', exe], cwd=folder, check=True, timeout=180)
        elif name.startswith('C++'):
            build['version'] = cpp_version
            output = ['/nologo', '/Fe:' + str(exe)] if os.name == 'nt' else ['-o', exe]
            subprocess.run([cxx, *options, CPP, *output], cwd=folder, env=env, check=True, timeout=180)
        else:
            tool = args.rattle.resolve(strict=True)
            upstream = args.rattle_sources.resolve(strict=True)
            if digest(tool) != RATTLE_SHA or subprocess.check_output(
                    ['git', 'status', '--porcelain', '--', 'rattle/library'], cwd=upstream):
                raise ValueError('expected pinned Rattle compiler and unchanged library')
            subprocess.run(['bash', DRIVER, tool, upstream, RUST, exe], check=True, timeout=600)
            build.update(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
        if name in STATIC or name == 'Rattle':
            elf = subprocess.check_output(['readelf', '-l', '-d', exe], env=dict(os.environ, LC_ALL='C'))
            if b'INTERP' in elf or b'NEEDED' in elf:
                raise ValueError(f'{name} unexpectedly requires a dynamic loader or library')
            build['linkage'] = 'static'
        build.update(executable_bytes=exe.stat().st_size, executable_sha256=digest(exe))
        commands[name], builds[name] = exe, build
    check_inputs(commands, folder)
    return commands, builds


def verify(report, folder):
    def require(test, why):
        if not test:
            raise ValueError(why)

    def valid_number(n):
        return type(n) is int and n > 0

    require(report['schema'] == 'events/1' and report['sources'] == sources(), 'source or schema')
    system = report['system']
    require(system in ('win32', 'linux') and report['platform'] and report['cpu'] and report['python']
            and valid_number(report['logical_cpus']), 'host')
    require(valid_number(report['rows']) and report['rows'] <= 2**32 - 1 and valid_number(report['cycles']), 'size')
    names = list(report['builds'])
    require(set(REQUIRED) <= set(names) <= set((*REQUIRED, *STATIC, 'Sakust 0.3.0', 'Sakust compat',
                                             'Sakust clang', 'Rattle')), 'implementations')
    require(('Sakust 0.3.0' in names) == ('Sakust compat' in names), 'baseline pair')
    if set(names) & set(STATIC):
        require(system == 'linux' and set(STATIC) <= set(names), 'static set')
    runs = 2 * len(names) * report['cycles']
    require(report['runs'] == runs and report['warmups'] == schedule(names, 2) and
            report['order'] == schedule(names, runs), 'launch order')
    require(list(report['cases']) == list(CASES), 'cases')
    current = emitted(ROOT, folder / 'check.c', SAK)
    for name, build in report['builds'].items():
        require(build['flags'] == flags(name, system) and build['version'] and valid_number(build['executable_bytes'])
                and re.fullmatch('[0-9a-f]{64}', build['executable_sha256']), (name, 'build'))
        if name in STATIC or name == 'Rattle':
            require(build['linkage'] == 'static', (name, 'linkage'))
        if name == 'Rattle':
            require(system == 'linux' and build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA
                    and build['mode'] == 'Rust dialect, unproved', 'Rattle version')
        if name.startswith('Sakust'):
            expected = ('77ca0f8ea10954f8862ee452649f959d9f7f1fcbc9330c19422c6fe5bb2854c8'
                        if name == 'Sakust 0.3.0' else current)
            if name == 'Sakust compat':
                expected = emitted(ROOT, folder / 'compat.c', COMPAT)
            require(build['emitted_c_sha256'] == expected, (name, 'emitted C'))
        if name == 'Sakust clang':
            require(system == 'linux' and 'clang' in build['version'].lower(), 'Clang identity')
        if name.startswith('Rust'):
            require(build['version'] == report['builds']['Rust release']['version'], 'mixed Rust versions')
    for key, case in report['cases'].items():
        info, _ = generate(folder / 'verify.bin', key, report['rows'])
        require(case['input'] == info and list(case['results']) == names, (key, 'oracle'))
        for name, entry in case['results'].items():
            data = entry['samples']
            require(len(data) == runs, (key, name, 'sample count'))
            for i, row in enumerate(data):
                require(row['round'] == i and row['slot'] == report['order'][i].index(name)
                        and row['output_sha256'] == info['output_sha256'], (key, name, 'observation'))
                require(valid_number(row['wall_ns']) and type(row['cpu_ns']) is int and row['cpu_ns'] >= 0,
                        (key, name, 'time'))
                peak, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                if system == 'win32':
                    require(valid_number(peak) and valid_number(commit), (key, name, 'memory'))
                else:
                    require(commit is None and (peak is None or valid_number(peak)), (key, name, 'memory'))
            require(entry['summary'] == summary(data, info['rows']), (key, name, 'summary'))
    print('PASS events, toolchain identity, compiler output, inputs, command order, metrics and summaries')


def measure(folder, args):
    commands, builds = prepare(folder, args)
    names = list(commands)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    report = dict(schema='events/1', system=sys.platform, python=platform.python_version(),
                  cpu=cpu_name(), logical_cpus=os.cpu_count(), platform=platform.platform(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), rows=args.rows, cycles=args.cycles,
                  sources=sources(), builds=builds, runs=runs, order=order, warmups=warmups, cases={})
    path = folder / 'events.bin'
    for key in CASES:
        info, expected = generate(path, key, args.rows)
        results = {name: dict(samples=[]) for name in names}
        for i, seq in enumerate(warmups + order):
            for pos, name in enumerate(seq):
                run = sample([commands[name], path, str(info['chats'])], expected)
                if digest(path) != info['sha256']:
                    raise ValueError('input changed')
                if i >= len(warmups):
                    results[name]['samples'].append(dict(round=i - len(warmups), slot=pos,
                                                         output_sha256=info['output_sha256'], **asdict(run)))
        for name, row in results.items():
            row['summary'] = summary(row['samples'], args.rows)
            print(key, name, row['summary'], flush=True)
        report['cases'][key] = dict(input=info, results=results)
    verify(report, folder)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


def main():
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--rows', type=int, default=1000000)
    parser.add_argument('--cycles', type=int, default=2)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--rattle-sources', type=Path)
    parser.add_argument('--clang', action='store_true', help='also compile with Clang on Linux')
    parser.add_argument('--static', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.rows < 2**32 or args.cycles < 1:
        parser.error('expected 1..4294967295 events and positive cycles')
    if bool(args.rattle) != bool(args.rattle_sources):
        parser.error('pass --rattle and --rattle-sources together')
    if (args.static or args.rattle) and (sys.platform != 'linux' or platform.machine() != 'x86_64'):
        parser.error('static targets and Rattle require x86-64 Linux')
    with TemporaryDirectory(prefix='events-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder)
        else:
            measure(folder, args)


if __name__ == '__main__':
    main()
