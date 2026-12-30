"""Measure sparse and burst traffic over the same long-lived TCP connections."""

from argparse import ArgumentParser
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from functools import cache
from hashlib import sha256
import json
import lzma
from math import ceil
import os
from pathlib import Path
import platform
import shutil
import socket
from statistics import median
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic

from byte_stream import STATIC, check_static
from history_scan import (DRIVER, ROOT, RATTLE, RATTLE_SHA, compiler, cpu_name, digest,
                          emitted, flags, schedule, summary)
import process_sample
from roundtrip import check_pair, cpu_pair, inherit_cpu, options, port_line, positive, require, signature
from run_benchmarks import _find_rustc


HERE = ROOT / 'benchmarks'
SUB = HERE / 'subscribers'
REQUIRED = ('Sakust', 'Rust release', 'C++17')
PHASES = ('single', 'wave')
# Subscribers, single exchanges, waves, peers per wave, odd stride.
CASES = {'small': (16, 2048, 512, 8, 11), 'room': (512, 3072, 512, 32, 347),
         'hall': (2048, 4096, 768, 32, 739)}
SOURCES = (Path(__file__).resolve(), DRIVER, HERE / 'history_scan.py', HERE / 'run_benchmarks.py',
           HERE / 'byte_stream.py', HERE / 'process_sample.c', HERE / 'process_sample.py',
           HERE / 'roundtrip.py', HERE / 'roundtrip/net.hpp',
           *(SUB / name for name in ('serve.sak', 'serve.cpp', 'client.cpp', 'serve.rs',
                                     'linux.rs', 'rustc.rs', 'windows.rs', 'rattle.rt')))


def cases(system):
    # Limit short-lived client ports in TIME_WAIT on stock Windows hosts.
    return {k: v for k, v in CASES.items() if k != 'hall' or system == 'linux'}


def sources():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def rust_source(system, rattle):
    parts = ['serve.rs']
    if system == 'linux':
        parts += ['linux.rs', 'rattle.rt' if rattle else 'rustc.rs']
    else:
        parts += ['windows.rs']
    return b'\n'.join((SUB / part).read_bytes().replace(b'\r\n', b'\n') for part in parts)


def packet(peer, seq):
    return (struct.pack('>IBII', 64, 1, peer, seq) +
            bytes((31 * peer + 53 * seq + 127 * pos) % 256 for pos in range(13, 68)))


@cache
def oracle(case):
    """First warmup visits singles before waves. Hash its complete bidirectional transcript."""
    peers, singles, waves, width, stride = case
    request, reply = sha256(), sha256()

    def exchange(peer, seq):
        data = packet(peer, seq)
        request.update(data)
        reply.update(data[:4] + b'\0' + data[5:])

    for peer in range(peers):
        exchange(peer, 0)
    for n, base in ((singles, 0), (waves * width, 1 << 30)):
        for i in range(1, n + 1):
            exchange((i * stride) % peers, base + i)
    rows = singles + waves * width
    return dict(peers=peers, singles=singles, waves=waves, width=width, stride=stride,
                rows=rows, handshakes=peers, timed_wire_bytes_each_way=68 * rows,
                input_sha256=request.hexdigest(), output_sha256=reply.hexdigest())


def parse_times(data, case, reverse):
    """Each sample keeps two separate timers. The percentiles use individual waves."""
    _, singles, waves, width, _ = case
    lines = data.splitlines()
    require(len(lines) == 2, 'missing phase')
    if reverse:
        lines.reverse()
    result = {'wall_ns': 0}
    for key, line, expected, rounds in zip(PHASES, lines, (1, width), (singles, waves)):
        values = [int(x) for x in line.split()]
        require(len(values) == rounds + 2 and values[0] == expected and all(v > 0 for v in values), 'phase')
        _, wall, *times = values
        require(sum(times) <= wall, 'invalid individual timings')
        result['wall_ns'] += wall
        result[key + '_ns'] = wall
        times.sort()
        for p in (50, 95, 99):
            result[f'{key}_p{p}_ns'] = times[ceil(rounds * p / 100) - 1]
    return result


def latency_summary(rows):
    return {key: dict(median_ms=round(median(r[key + '_ns'] for r in rows) / 1e6, 4),
                      **{f'p{p}_us': round(median(r[f'{key}_p{p}_ns'] for r in rows) / 1000, 4)
                         for p in (50, 95, 99)}) for key in PHASES}


@contextmanager
def room_for(peers):
    """Raise only this process's soft descriptor limit for the child processes."""
    if sys.platform != 'linux':
        yield
        return
    import resource
    old = resource.getrlimit(resource.RLIMIT_NOFILE)
    if old[0] != resource.RLIM_INFINITY and old[0] < peers + 64:
        require(old[1] == resource.RLIM_INFINITY or old[1] >= peers + 64, 'file descriptor limit')
        resource.setrlimit(resource.RLIMIT_NOFILE, (peers + 64, old[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, old)


def connection_error(child, port, started, proc):
    """Capture the status before the sampler terminates an unfinished server."""
    state = child.poll()
    details = [f'client status={proc.returncode} {proc.stderr[:300]!r}', f'server status={state}',
               f'port={port}', f'elapsed={monotonic() - started:.3f}s']
    if sys.platform == 'linux':
        import resource
        details.append(f'nofile={resource.getrlimit(resource.RLIMIT_NOFILE)}')
        # Aggregate counters only. Do not include other processes or endpoints.
        try:
            stats = Path('/proc/net/sockstat').read_text().splitlines()
            details.extend(s for s in stats if s.startswith('TCP:'))
            target = f'0100007F:{port:04X}'
            with open('/proc/net/tcp') as table:
                listening = any(row[1] == target and row[3] == '0A' for row in map(str.split, table)
                                if len(row) >= 4)
            details.append(f'listening={listening}')
        except OSError:
            pass
    return ', '.join(details)


def trial(server, client, case, *, capture=False, reverse=False, pair=None):
    result = []
    info = oracle(case)
    require(not (capture and reverse), 'unexpected capture order')

    def interact(child):
        port = port_line(reader, child)
        started = monotonic()
        command = [client, str(port), *map(str, case), '2' if reverse else '1']
        if capture:
            command.append('--capture')
        with inherit_cpu(pair, 'client'):
            proc = subprocess.run(command, cwd=folder, capture_output=True, timeout=90)
        if proc.returncode or proc.stderr:
            raise ValueError(connection_error(child, port, started, proc))
        result.append(proc.stdout)

    with TemporaryDirectory(prefix='subscribers-') as tmp, TemporaryFile() as err, room_for(case[0]):
        folder = Path(tmp)
        path = folder / 'stdout'
        with path.open('wb') as writer, path.open('rb') as reader:
            try:
                with inherit_cpu(pair, 'server'):
                    counters, status = process_sample.run([server, str(case[0])], writer, err,
                                                          20, subprocess.DEVNULL, interact=interact)
            except Exception as exc:
                err.seek(0)
                raise RuntimeError(f'{exc}, server stderr={err.read(384)!r}') from exc
            data, = result
            output = reader.read(128)
            err.seek(0)
            error = err.read(512)
            expected = str(info['rows'] + case[0]).encode()
            require(not error and status == 0 and output in (expected + b'\n', expected + b'\r\n'),
                    (server.name, status, output, error))
        audit = None
        if capture:
            audit = {}
            for direction, field in [('request', 'input_sha256'), ('reply', 'output_sha256')]:
                path = folder / (direction + '.bin')
                require(path.stat().st_size == (case[0] + info['rows']) * 68, 'capture length')
                audit[field] = digest(path)
                require(audit[field] == info[field], ('incorrect wire bytes', direction))
    return dict(cpu_ns=counters.cpu_ns, peak_rss_bytes=counters.peak_rss_bytes,
                peak_commit_bytes=counters.peak_commit_bytes, **parse_times(data, case, reverse)), data, audit


def check_protocol(server):
    """Byte-at-a-time input, coalesced records, invalid lengths, opcodes and truncation."""
    ok = packet(15, 7)
    for bad in (None, ok[:1], ok[:-1], b'\0\0\0?' + ok[4:], ok[:4] + b'\x02' + ok[5:]):
        with (TemporaryDirectory(prefix='check-sub-') as tmp,
              (Path(tmp) / 'stdout').open('wb') as writer, (Path(tmp) / 'stdout').open('rb') as reader,
              subprocess.Popen([server, '1'], stdin=subprocess.DEVNULL, stdout=writer,
                               stderr=subprocess.PIPE) as child):
            try:
                port = port_line(reader, child)
                with socket.create_connection(('127.0.0.1', port), timeout=10) as peer:
                    if bad is None:
                        for i in range(len(ok)):
                            peer.sendall(ok[i:i+1])
                        rest = packet(2, 8) + packet(9, 9)
                        peer.sendall(rest)
                        peer.shutdown(socket.SHUT_WR)
                        want = bytearray(ok + rest)
                        want[4::68] = bytes(3)
                        got = bytearray()
                        while len(got) < len(want):
                            chunk = peer.recv(1024)
                            require(chunk, 'truncated response')
                            got.extend(chunk)
                        require(got == want and not peer.recv(1), 'record mismatch')
                    else:
                        peer.sendall(bad)
                        try:
                            peer.shutdown(socket.SHUT_WR)
                            require(not peer.recv(1), 'invalid input received a reply')
                        except ConnectionResetError:
                            pass
                _, err = child.communicate(timeout=10)
                out = reader.read(128)
                if bad is None:
                    require(not child.returncode and out.split() == [b'3'] and not err, (out, err))
                else:
                    require(child.returncode == 1 and not out, (bad[:8], child.returncode, err))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)


def build_flags(name, system):
    if name in STATIC:
        return [*flags(name, system), *(['-pthread'] if name != 'Rust musl' else [])]
    return options(name, system)


def prepare(folder, args):
    names = list(REQUIRED)
    if args.clang:
        names.append('Sakust clang')
    if args.rattle:
        names.append('Rattle')
    if args.static:
        names.extend(STATIC)
    cc, env, c_version = compiler()
    cpp, cpp_env, cpp_version = compiler(cpp=True)
    rustc, rust_version = _find_rustc()
    unit = folder / 'serve.c'
    emitted(ROOT, unit, SUB / 'serve.sak')
    binaries, builds = {}, {}
    for i, name in enumerate([*names, 'client']):
        dest = folder / f'sub{i}.exe'
        opts = build_flags(name, sys.platform)
        build = dict(flags=opts)
        if name.startswith('Sakust') or name.startswith('C++') or name == 'client':
            prefix = []
            if name.startswith('Sakust'):
                src, tool, config, version = unit, cc, env, c_version
                build['emitted_c_sha256'] = digest(src)
                if name == 'Sakust clang':
                    tool = shutil.which('clang')
                    version = subprocess.check_output([tool, '--version'], text=True).splitlines()[0]
                if name == 'Sakust musl':
                    tool = os.environ.get('SAKUST_ZIG', 'zig')
                    prefix = ['cc']
                    version = 'Zig ' + subprocess.check_output([tool, 'version'], text=True).strip()
            else:
                src = SUB / ('client.cpp' if name == 'client' else 'serve.cpp')
                tool, config, version = cpp, cpp_env, cpp_version
            build['version'] = version
            command = ([tool, '/nologo', *opts, src, '/Fe:' + str(dest)] if os.name == 'nt'
                       else [tool, *prefix, src, *opts, '-o', dest])
            subprocess.run(command, cwd=folder, env=config, check=True, timeout=240)
        else:
            source = folder / ('rattle.rs' if name == 'Rattle' else 'rust.rs')
            source.write_bytes(rust_source(sys.platform, name == 'Rattle'))
            build['unit_sha256'] = digest(source)
            if name == 'Rattle':
                tool = args.rattle.resolve(strict=True)
                upstream = args.rattle_sources.resolve(strict=True)
                require(digest(tool) == RATTLE_SHA and not subprocess.check_output(
                    ['git', 'status', '--porcelain', '--', 'rattle/library'], cwd=upstream), 'Rattle build')
                subprocess.run(['bash', DRIVER, tool, upstream, source, dest], check=True, timeout=600)
                build.update(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
            else:
                build['version'] = rust_version
                subprocess.run([rustc, *opts, source, '-o', dest], cwd=folder, check=True, timeout=180)
        if name in STATIC or name == 'Rattle':
            check_static(dest)
        build.update(executable_bytes=dest.stat().st_size, executable_sha256=digest(dest))
        binaries[name], builds[name] = dest, build
        if name != 'client':
            check_protocol(dest)
            print('PASS protocol', name, flush=True)
    return binaries, builds


def verify_samples(report, raw=None):
    """Validate measurements without relying on the current compiler version."""
    system = report['system']
    require(report['schema'] == 'subscribers/1' and system in ('win32', 'linux') and
            report['cpu'] and report['platform'] and report['python'] and positive(report['logical_cpus']) and
            report['machine'].lower() in ('amd64', 'x86_64'), 'schema or host')
    check_pair(report['cpus'], system)
    names = list(report['builds'])
    expected = list(REQUIRED)
    if system == 'linux':
        expected.extend(n for n in ('Sakust clang', 'Rattle') if n in names)
        if set(STATIC).intersection(names):
            expected.extend(STATIC)
    require(names == expected, 'build set')
    require(report['timings_xz_sha256'] is None or signature(report['timings_xz_sha256']), 'timing archive')
    require(positive(report['cycles']) and report['cycles'] <= 16, 'cycles')
    runs = 2 * len(names) * report['cycles']
    require(positive(report['runs']) and report['runs'] == runs and report['order'] == schedule(names, runs)
            and report['warmups'] == schedule(names, 2), 'launch order')
    require(list(report['cases']) == list(cases(system)), 'case list')
    for key, case in cases(system).items():
        group = report['cases'][key]
        info = oracle(case)
        require(group['input'] == info and list(group['results']) == names, (key, 'input or programs'))
        for name, result in group['results'].items():
            require(result['audit'] == {k: info[k] for k in ('input_sha256', 'output_sha256')},
                    (key, name, 'wire capture'))
            rows = result['samples']
            require(len(rows) == runs, (key, name, 'runs'))
            for i, row in enumerate(rows):
                require(type(row['round']) is int and type(row['slot']) is int and row['round'] == i and
                        row['slot'] == report['order'][i].index(name) and row['wave_first'] is bool(i % 2) and
                        row['output_sha256'] == info['output_sha256'] and signature(row['timings_sha256']),
                        (key, name, 'sample'))
                require(type(row['cpu_ns']) is int and row['cpu_ns'] >= 0 and positive(row['wall_ns']) and
                        row['wall_ns'] == row['single_ns'] + row['wave_ns'], (key, name, 'timer or CPU'))
                for phase in PHASES:
                    values = [row[f'{phase}_p{p}_ns'] for p in (50, 95, 99)] + [row[phase + '_ns']]
                    require(all(positive(v) for v in values) and values == sorted(values), (key, name, phase))
                rss, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                if system == 'win32':
                    require(positive(rss) and positive(commit), (key, name, 'memory'))
                else:
                    require(commit is None and (rss is None or positive(rss)), (key, name, 'memory'))
            require(result['summary'] == summary(rows, info['rows']) and
                    result['latency'] == latency_summary(rows), (key, name, 'summary'))
        if raw is not None:
            for i, order in enumerate(report['order']):
                for name in order:
                    row = group['results'][name]['samples'][i]
                    block = raw.readline(1 << 20) + raw.readline(1 << 20)
                    require(sha256(block).hexdigest() == row['timings_sha256'] and
                            all(row[k] == v for k, v in parse_times(block, case, bool(i % 2)).items()),
                            (key, name, i, 'timings'))
    if raw is not None:
        require(not raw.read(1), 'unexpected observations')


def verify(report, folder, timings=None):
    require(report['sources'] == sources(), 'source digests')
    if timings:
        require(digest(timings) == report['timings_xz_sha256'], 'timing archive digest')
    with lzma.open(timings, 'rb') if timings else nullcontext() as raw:
        verify_samples(report, raw)
    system = report['system']
    unit = emitted(ROOT, folder / 'check.c', SUB / 'serve.sak')
    for name, build in {**report['builds'], 'client': report['client']}.items():
        require(build['version'] and build['flags'] == build_flags(name, system) and
                positive(build['executable_bytes']) and signature(build['executable_sha256']), (name, 'build'))
        if name.startswith('Sakust'):
            require(build['emitted_c_sha256'] == unit, (name, 'emitted C'))
        if name.startswith('Rust') or name == 'Rattle':
            require(build['unit_sha256'] == sha256(rust_source(system, name == 'Rattle')).hexdigest(),
                    (name, 'Rust source and adapter'))
        if name == 'Rattle':
            require(build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA and
                    build['mode'] == 'Rust dialect, unproved', 'Rattle')
        if name == 'Sakust clang':
            require('clang' in build['version'].lower(), 'Clang')
    require(report['client']['version'] == report['builds']['C++17']['version'], 'C++ compiler version')
    if 'Sakust musl' in report['builds']:
        b = report['builds']
        require(b['Rust musl']['version'] == b['Rust release']['version'] and
                b['C++17 static']['version'] == b['C++17']['version'] and
                b['Sakust musl']['version'].startswith('Zig '), 'static compiler versions')
    print('PASS subscribers/1 transcripts, builds, order, process counters, phase timings and summaries' +
          (' including individual waves' if timings else ''))


def measure(folder, args):
    servers, builds = prepare(folder, args)
    client, client_build = servers.pop('client'), builds.pop('client')
    names = list(servers)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    pair = cpu_pair()
    report = dict(schema='subscribers/1', system=sys.platform, platform=platform.platform(),
                  machine=platform.machine(), python=platform.python_version(), cpu=cpu_name(),
                  logical_cpus=os.cpu_count(), generated_at_utc=datetime.now(timezone.utc).isoformat(),
                  sources=sources(), builds=builds, client=client_build, cpus=pair,
                  cycles=args.cycles, runs=runs, order=order, warmups=warmups, cases={})
    with lzma.open(args.timings, 'wb', preset=2) if args.timings else nullcontext() as raw:
        for key, case in cases(sys.platform).items():
            info = oracle(case)
            results = {name: dict(samples=[]) for name in names}
            for i, sequence in enumerate(warmups + order, -len(warmups)):
                for pos, name in enumerate(sequence):
                    capture = i == -len(warmups)
                    reverse = bool(i % 2)
                    try:
                        sample, data, audit = trial(servers[name], client, case, capture=capture,
                                                    reverse=reverse, pair=pair)
                    except Exception as error:
                        raise RuntimeError(f'{key}, {name}, round {i}, slot {pos}: {error}') from error
                    if capture:
                        results[name]['audit'] = audit
                    if i >= 0:
                        if raw is not None:
                            raw.write(data)
                        results[name]['samples'].append(dict(
                            round=i, slot=pos, wave_first=reverse, output_sha256=results[name]['audit']['output_sha256'],
                            timings_sha256=sha256(data).hexdigest(), **sample))
            for name, result in results.items():
                result['summary'] = summary(result['samples'], info['rows'])
                result['latency'] = latency_summary(result['samples'])
                print(key, name, result['summary'], result['latency'], flush=True)
            report['cases'][key] = dict(input=info, results=results)
    report['timings_xz_sha256'] = digest(args.timings) if args.timings else None
    verify(report, folder, args.timings)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


def main():
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--timings', type=Path, help='write or check individual latency observations as XZ')
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--clang', action='store_true')
    parser.add_argument('--static', action='store_true')
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--rattle-sources', type=Path)
    args = parser.parse_args()
    if args.timings and args.timings.resolve() == (args.output or args.verify).resolve():
        parser.error('use separate report and timing paths')
    if not 1 <= args.cycles <= 16 or bool(args.rattle) != bool(args.rattle_sources):
        parser.error('use 1..16 cycles and supply --rattle and --rattle-sources together')
    if not args.verify:
        if sys.platform not in ('win32', 'linux') or platform.machine().lower() not in ('x86_64', 'amd64'):
            parser.error('native comparison requires Windows or Linux x86-64')
        if (args.clang or args.rattle or args.static) and sys.platform != 'linux':
            parser.error('extra builds require Linux')
    with TemporaryDirectory(prefix='subscribers-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder, args.timings)
        else:
            measure(folder, args)


if __name__ == '__main__':
    main()
