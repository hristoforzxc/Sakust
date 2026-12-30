"""Measure binary TCP round trips, validating every status byte, ID and payload."""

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
import re
import shutil
import socket
from statistics import median
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, sleep

from history_scan import (DRIVER, ROOT, RATTLE, RATTLE_SHA, compiler, cpu_name, digest,
                          emitted, flags, schedule, summary)
import process_sample
from run_benchmarks import _find_rustc


HERE = ROOT / 'benchmarks'
NET = HERE / 'roundtrip'
PROGRAMS = {'Sakust': 'serve', 'Sakust framed': 'framed', 'Sakust channel': 'channel'}
SOURCES = (Path(__file__).resolve(), DRIVER, HERE / 'history_scan.py', HERE / 'run_benchmarks.py',
           HERE / 'process_sample.c', HERE / 'process_sample.py',
           *(NET / (name + '.sak') for name in PROGRAMS.values()),
           *(NET / name for name in ('serve.rs', 'serve.cpp', 'net.hpp', 'client.cpp')))
REQUIRED = (*PROGRAMS, 'Rust release', 'C++17')
# Peers, rounds per peer, frames per round, payload size, deliberate pause.
# The slow connection has 32 separate 256 KiB frames and no timed requests.
CASES = {'single': (1, 4096, 1, 64, 0), 'pipeline': (1, 1024, 128, 96, 0),
         'attachment': (1, 192, 1, 262144, 0), 'concurrent': (16, 384, 32, 128, 0),
         'backpressure': (5, 768, 1, 64, 75)}
PERCENTILES = (50, 95, 99)


def sources():
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for p in SOURCES}


def shape(case, peer):
    _, rounds, batch, size, pause = case
    if pause and peer == 0:
        return 32, 1, 262144, 0
    return rounds, batch, size, rounds


def message(peer, size, at, serial, status):
    header = struct.pack('>IBII', size, status, peer, serial)
    return header + bytes((i * 43 + peer * 67 + at * 13 + i // 251) % 256 for i in range(13, size + 4))


@cache
def oracle(case):
    """Canonical wire order is by peer, then frame ID. ID 0 is an untimed handshake."""
    request, reply = sha256(), sha256()
    frames = latencies = wire = 0
    for peer in range(case[0]):
        rounds, batch, size, timed = shape(case, peer)
        frames += rounds * batch
        latencies += timed
        width = size + 4
        wire += rounds * batch * width
        request.update(message(peer, 16, 0, 0, 1))
        reply.update(message(peer, 16, 0, 0, 0))
        payload = bytearray().join(message(peer, size, i * width, 0, 1) for i in range(batch))
        answer = bytearray(payload)
        answer[4::width] = bytes(batch)
        for i in range(rounds):
            for j in range(batch):
                pos = j * width + 9
                seq = 1 + i * batch + j
                struct.pack_into('>I', payload, pos, seq)
                struct.pack_into('>I', answer, pos, seq)
            request.update(payload)
            reply.update(answer)
    return dict(peers=case[0], rounds=case[1], batch=case[2], payload_bytes=case[3], pause_ms=case[4],
                rows=frames, handshakes=case[0], timed_batches=latencies, timed_wire_bytes_each_way=wire,
                input_sha256=request.hexdigest(), output_sha256=reply.hexdigest())


def require(condition, why):
    if not condition:
        raise ValueError(why)


def parse_times(data, case):
    lines = data.splitlines()
    require(len(lines) == case[0], 'missing client')
    latency, elapsed, fast = [], 0, 0
    for peer, line in enumerate(lines):
        rounds, batch, size, timed = shape(case, peer)
        values = [int(x) for x in line.split()]
        require(len(values) == 3 + timed and all(n > 0 for n in values), 'invalid client observations')
        wall, checked, wire, *samples = values
        require(checked == rounds * batch and wire == checked * (size + 4), 'incorrect transcript size')
        require(sum(samples) <= wall, 'inconsistent per-peer timer')
        if timed:
            fast = max(fast, wall)
        else:
            require(wall >= case[4] * 1_000_000, 'missing slow reader pause')
        elapsed = max(elapsed, wall)
        latency.extend(samples)
    latency.sort()
    # Nearest rank over the individual batches, not averages over clients.
    points = {f'p{p}_ns': latency[ceil(p * len(latency) / 100) - 1] for p in PERCENTILES}
    return dict(wall_ns=elapsed, active_ns=fast, batches=len(latency), **points)


def latency_summary(samples):
    metrics = {f'p{p}_us': round(median(s[f'p{p}_ns'] for s in samples) / 1000, 4) for p in PERCENTILES}
    return dict(active_ms=round(median(s['active_ns'] for s in samples) / 1e6, 3), **metrics)


def port_line(stream, child, timeout=15):
    """Read an independently opened output file, including a fragmented port.

    No background read holds the Python stream lock when a server stalls.
    The caller owns the process and kills it (or the Linux group) on timeout.
    """
    deadline = monotonic() + timeout
    line = bytearray()
    while len(line) < 7 and not line.endswith(b'\n'):
        part = stream.readline(7 - len(line))
        if part:
            line.extend(part)
            continue
        if child.poll() is not None:
            break
        if monotonic() >= deadline:
            raise subprocess.TimeoutExpired(child.args, timeout)
        sleep(0.001)
    require(re.fullmatch(rb'[1-9]\d{0,4}\r?\n', line) and int(line) <= 65535, 'missing port')
    return int(line)


def transcript(folder, case):
    """Hash captured send and receive buffers in canonical peer order."""
    info = oracle(case)
    audit = {}
    for direction, field in [('request', 'input_sha256'), ('reply', 'output_sha256')]:
        observed = sha256()
        for peer in range(case[0]):
            path = folder / f'{direction}-{peer}.bin'
            rounds, batch, size, _ = shape(case, peer)
            require(path.stat().st_size == 20 + rounds * batch * (size + 4), 'wrong captured length')
            with path.open('rb') as f:
                while chunk := f.read(1 << 20):
                    observed.update(chunk)
        audit[field] = observed.hexdigest()
        require(audit[field] == info[field], ('wrong captured bytes', direction))
    return audit


def cpu_pair():
    """Prefer two physical cores on one package for single-peer Linux tests."""
    if sys.platform != 'linux' or not hasattr(os, 'sched_setaffinity'):
        return None
    try:
        cores = {}
        for cpu in sorted(os.sched_getaffinity(0)):
            root = Path(f'/sys/devices/system/cpu/cpu{cpu}/topology')
            package = int((root / 'physical_package_id').read_text())
            core = int((root / 'core_id').read_text())
            if package < 0 or core < 0:
                continue
            first = cores.setdefault(package, [cpu, package, core])
            if core != first[2]:
                return dict(server=first, client=[cpu, package, core])
    except (OSError, ValueError):
        pass
    return None


def check_pair(pair, system):
    if pair is None:
        return
    require(system == 'linux' and isinstance(pair, dict) and set(pair) == {'server', 'client'} and
            all(type(row) is list and len(row) == 3 and all(type(n) is int and n >= 0 for n in row)
                for row in pair.values()), 'CPU placement')
    server, client = pair['server'], pair['client']
    require(server[0] != client[0] and server[1] == client[1] and server[2] != client[2], 'distinct physical cores')


@contextmanager
def inherit_cpu(pair, role):
    """The child inherits this mask at spawn. Restore the caller on every exit."""
    if pair is None:
        yield
        return
    previous = os.sched_getaffinity(0)
    target = {pair[role][0]}
    try:
        os.sched_setaffinity(0, target)
        require(os.sched_getaffinity(0) == target, 'could not set CPU placement')
        yield
    finally:
        os.sched_setaffinity(0, previous)


def trial(server, client, case, *, capture=False, pair=None):
    result = []

    def interact(child):
        port = port_line(reader, child)
        command = [client, str(port), *map(str, case)]
        if capture:
            command.append('--capture')
        with inherit_cpu(pair, 'client'):
            proc = subprocess.run(command, cwd=folder, capture_output=True, timeout=45)
        require(proc.returncode == 0 and not proc.stderr, ('load generator', server.name, proc.stderr[:300]))
        result.append(proc.stdout)

    with TemporaryDirectory(prefix='sakust-net-') as tmp, TemporaryFile() as err:
        folder = Path(tmp)
        path = folder / 'stdout'
        with path.open('wb') as writer, path.open('rb') as reader:
            try:
                with inherit_cpu(pair, 'server'):
                    counters, status = process_sample.run([server, str(case[0])], writer, err,
                                                          15, subprocess.DEVNULL, interact=interact)
            except BaseException:
                err.seek(0)
                print('failed server', server.name, err.read(512), file=sys.stderr)
                raise
            data, = result
            output = reader.read(128)
            err.seek(0)
            error = err.read(512)
            expected = str(oracle(case)['rows'] + case[0]).encode()
            require(status == 0 and not error and output in (expected + b'\n', expected + b'\r\n'),
                    (server.name, status, output, error))
        audit = transcript(folder, case) if capture else None
    return dict(cpu_ns=counters.cpu_ns, peak_rss_bytes=counters.peak_rss_bytes,
                peak_commit_bytes=counters.peak_commit_bytes, **parse_times(data, case)), data, audit


def check_protocol(server):
    """Fragmented headers, coalesced frames, allocation boundaries and malformed requests."""
    sizes = (9, 64, 4096, 4097, 32, 65533, 1048576, 15)
    requests = [message(29, n, 7, i, 1) for i, n in enumerate(sizes)]
    replies = [message(29, n, 7, i, 0) for i, n in enumerate(sizes)]
    # Only send a small pipelined prefix before the large body to avoid
    # depending on a full duplex megabyte of socket buffer space.
    for bad in (None, b'\x00\x00', struct.pack('>I', 1048577), struct.pack('>I', 8) + bytes(8),
                message(1, 9, 0, 1, 2), message(1, 33, 0, 2, 1)[:-1]):
        with (TemporaryDirectory(prefix='sakust-port-') as tmp,
              (Path(tmp) / 'stdout').open('wb') as writer, (Path(tmp) / 'stdout').open('rb') as reader,
              subprocess.Popen([server, '1'], stdin=subprocess.DEVNULL, stdout=writer,
                               stderr=subprocess.PIPE) as child):
            try:
                port = port_line(reader, child)
                with socket.create_connection(('127.0.0.1', port), timeout=10) as sock:
                    if bad is not None:
                        sock.sendall(bad)
                        try:
                            sock.shutdown(socket.SHUT_WR)
                            require(not sock.recv(1), 'answered malformed input')
                        except ConnectionResetError:
                            pass
                    else:
                        for start, end in ((0, 6), (6, 7), (7, 8)):
                            wire = b''.join(requests[start:end])
                            for n in (1, 2, 3, 5, 13):
                                sock.sendall(wire[:n])
                                wire = wire[n:]
                            if wire:
                                sock.sendall(wire)
                            expected = b''.join(replies[start:end])
                            actual = bytearray()
                            while len(actual) < len(expected):
                                data = sock.recv(len(expected) - len(actual))
                                require(data, 'missing reply')
                                actual.extend(data)
                            require(actual == expected, 'incorrect reply')
                        sock.shutdown(socket.SHUT_WR)
                        require(not sock.recv(1), 'extra bytes')
                _, err = child.communicate(timeout=10)
                out = reader.read(128)
                if bad is None:
                    require(not child.returncode and out.split() == [b'8'] and not err, (out, err))
                else:
                    require(child.returncode == 1 and not out, ('malformed input', bad[:16], child.returncode, err))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)


def options(name, system):
    if name.startswith('Sakust'):
        return (['/std:c11', '/W4', '/MT', '/O2', '/GL', '/utf-8', 'ws2_32.lib'] if system == 'win32'
                else ['-std=c11', '-O2', '-lm', '-pthread'])
    if name in ('C++17', 'client'):
        return [*flags('C++17', system), 'ws2_32.lib' if system == 'win32' else '-pthread']
    return flags(name, system)


def code_units(folder):
    units = {}
    for key, source in PROGRAMS.items():
        path = folder / (source + '.c')
        emitted(ROOT, path, NET / (source + '.sak'))
        units[key] = path
    units['Sakust clang'] = units['Sakust']
    return units


def prepare(folder, args):
    names = list(REQUIRED)
    if args.clang:
        names.append('Sakust clang')
    if args.rattle:
        names.append('Rattle')
    cc, env, c_version = compiler()
    cpp, cpp_env, cpp_version = compiler(cpp=True)
    rustc, rust_version = _find_rustc()
    code = code_units(folder)
    binaries, builds = {}, {}
    for i, name in enumerate([*names, 'client']):
        binary = folder / f'net{i}.exe'
        opts = options(name, sys.platform)
        build = dict(flags=opts)
        if name in code or name in ('client', 'C++17'):
            if name in code:
                src, tool, config, version = code[name], cc, env, c_version
                build['emitted_c_sha256'] = digest(src)
                if name == 'Sakust clang':
                    tool = shutil.which('clang')
                    version = subprocess.check_output([tool, '--version'], text=True).splitlines()[0]
            else:
                src = NET / ('client.cpp' if name == 'client' else 'serve.cpp')
                tool, config, version = cpp, cpp_env, cpp_version
            build['version'] = version
            command = ([tool, '/nologo', *opts, src, '/Fe:' + str(binary)] if os.name == 'nt'
                       else [tool, src, *opts, '-o', binary])
            subprocess.run(command, env=config, cwd=folder, check=True, timeout=180)
        elif name == 'Rust release':
            build['version'] = rust_version
            subprocess.run([rustc, *opts, NET / 'serve.rs', '-o', binary], cwd=folder, check=True, timeout=180)
        else:
            tool = args.rattle.resolve(strict=True)
            upstream = args.rattle_sources.resolve(strict=True)
            require(digest(tool) == RATTLE_SHA and not subprocess.check_output(
                ['git', 'status', '--porcelain', '--', 'rattle/library'], cwd=upstream), 'Rattle compiler or library')
            subprocess.run(['bash', DRIVER, tool, upstream, NET / 'serve.rs', binary], check=True, timeout=600)
            build.update(version=RATTLE, compiler_sha256=RATTLE_SHA, mode='Rust dialect, unproved')
        build.update(executable_bytes=binary.stat().st_size, executable_sha256=digest(binary))
        binaries[name], builds[name] = binary, build
        if name != 'client':
            check_protocol(binary)
    client, client_build = binaries.pop('client'), builds.pop('client')
    return binaries, builds, client, client_build


def positive(n):
    return type(n) is int and n > 0


def signature(s):
    return isinstance(s, str) and re.fullmatch(r'[a-f0-9]{64}', s)


def verify_samples(report, raw=None):
    """Check measurements independently of current compiler and source versions."""
    system = report['system']
    require(report['schema'] == 'roundtrip/1', 'schema')
    require(system in ('linux', 'win32') and report['cpu'] and report['platform'] and report['python'] and
            report['machine'].lower() in ('x86_64', 'amd64') and positive(report['logical_cpus']), 'host')
    names = list(report['builds'])
    optional = [n for n in ('Sakust clang', 'Rattle') if n in names and system == 'linux']
    require(names == [*REQUIRED, *optional], 'build set')
    require(report['timings_xz_sha256'] is None or signature(report['timings_xz_sha256']), 'timing archive')
    require(positive(report['cycles']) and report['cycles'] <= 16, 'cycles')
    runs = 2 * len(names) * report['cycles']
    require(positive(report['runs']) and report['runs'] == runs and report['order'] == schedule(names, runs)
            and report['warmups'] == schedule(names, 2), 'launch order')
    require('single_peer_cpus' in report, 'missing CPU placement')
    check_pair(report['single_peer_cpus'], system)
    require(list(report['cases']) == list(CASES), 'case list')
    for key, case in CASES.items():
        group = report['cases'][key]
        info = oracle(case)
        require(group['input'] == info and list(group['results']) == names, (key, 'transcript or programs'))
        for name, result in group['results'].items():
            require(result['audit'] == {k: info[k] for k in ('input_sha256', 'output_sha256')},
                    (key, name, 'wire capture'))
            samples = result['samples']
            require(len(samples) == runs, (key, name, 'runs'))
            for i, row in enumerate(samples):
                require(type(row['round']) is int and type(row['slot']) is int and row['round'] == i and
                        row['slot'] == report['order'][i].index(name) and row['output_sha256'] == info['output_sha256']
                        and signature(row['timings_sha256']), (key, name, 'sample'))
                require(type(row['cpu_ns']) is int and row['cpu_ns'] >= 0 and row['batches'] == info['timed_batches'] and
                        all(positive(row[field]) for field in ('batches', 'wall_ns', 'active_ns', 'p50_ns', 'p95_ns', 'p99_ns'))
                        and row['p50_ns'] <= row['p95_ns'] <= row['p99_ns'] <= row['active_ns'] <= row['wall_ns']
                        and (row['wall_ns'] >= case[4] * 1_000_000 if case[4] else row['active_ns'] == row['wall_ns']),
                        (key, name, 'latency or CPU'))
                rss, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                if system == 'win32':
                    require(positive(rss) and positive(commit), (key, name, 'memory'))
                else:
                    require(commit is None and (rss is None or positive(rss)), (key, name, 'memory'))
            require(result['summary'] == summary(samples, info['rows']) and
                    result['latency'] == latency_summary(samples), (key, name, 'summary'))
        if raw is not None:
            for i, order in enumerate(report['order']):
                for name in order:
                    row = group['results'][name]['samples'][i]
                    block = b''.join(raw.readline(4 << 20) for _ in range(case[0]))
                    require(sha256(block).hexdigest() == row['timings_sha256'] and
                            all(row[k] == n for k, n in parse_times(block, case).items()), (key, name, i, 'timings'))
    if raw is not None:
        require(not raw.read(1), 'unexpected observations')


def verify(report, folder, raw=None):
    require(report['sources'] == sources(), 'source digests')
    verify_samples(report, raw)
    system = report['system']
    units = code_units(folder)
    for name, build in {**report['builds'], 'client': report['client']}.items():
        require(build['version'] and build['flags'] == options(name, system) and
                positive(build['executable_bytes']) and signature(build['executable_sha256']), (name, 'build'))
        if name in units:
            require(build['emitted_c_sha256'] == digest(units[name]), (name, 'emitted C'))
        if name == 'Rattle':
            require(build['version'] == RATTLE and build['compiler_sha256'] == RATTLE_SHA
                    and build['mode'] == 'Rust dialect, unproved', 'Rattle')
        if name == 'Sakust clang':
            require('clang' in build['version'].lower(), 'Clang')
    require(len({report['builds'][name]['version'] for name in PROGRAMS}) == 1 and
            report['client']['version'] == report['builds']['C++17']['version'], 'mixed compiler versions')
    print('PASS roundtrip/1 transcripts, builds, order, process counters, latencies and summaries' +
          (' including individual batches' if raw is not None else ''))


def measure(folder, args):
    servers, builds, client, client_build = prepare(folder, args)
    names = list(servers)
    runs = 2 * args.cycles * len(names)
    order, warmups = schedule(names, runs), schedule(names, 2)
    pair = cpu_pair()
    report = dict(single_peer_cpus=pair, schema='roundtrip/1', system=sys.platform, platform=platform.platform(), machine=platform.machine(),
                  python=platform.python_version(), cpu=cpu_name(), logical_cpus=os.cpu_count(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=sources(),
                  builds=builds, client=client_build, cycles=args.cycles, runs=runs, order=order, warmups=warmups, cases={})
    with lzma.open(args.timings, 'wb', preset=2) if args.timings else nullcontext() as raw:
        for key, case in CASES.items():
            info = oracle(case)
            results = {name: dict(samples=[]) for name in names}
            for i, sequence in enumerate(warmups + order, -len(warmups)):
                for pos, name in enumerate(sequence):
                    # Capture only the first warmup. Every timed batch still
                    # undergoes a full byte comparison in the native client.
                    capture = i == -len(warmups)
                    sample, data, audit = trial(servers[name], client, case, capture=capture,
                                                pair=pair if case[0] == 1 else None)
                    if capture:
                        results[name]['audit'] = audit
                    if i >= 0:
                        if raw is not None:
                            raw.write(data)
                        results[name]['samples'].append(dict(
                            round=i, slot=pos, output_sha256=results[name]['audit']['output_sha256'],
                            timings_sha256=sha256(data).hexdigest(), **sample))
            for name, result in results.items():
                result['summary'] = summary(result['samples'], info['rows'])
                result['latency'] = latency_summary(result['samples'])
                print(key, name, result['summary'], result['latency'], flush=True)
            report['cases'][key] = dict(input=info, results=results)
    report['timings_xz_sha256'] = digest(args.timings) if args.timings else None
    verify_archive(report, folder, args.timings)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


def verify_archive(report, folder, timings):
    if timings:
        require(digest(timings) == report['timings_xz_sha256'], 'timing archive digest')
    with lzma.open(timings, 'rb') if timings else nullcontext() as raw:
        verify(report, folder, raw)


def main():
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--timings', type=Path, help='write or check the individual batch timings as an XZ stream')
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--clang', action='store_true')
    parser.add_argument('--rattle', type=Path)
    parser.add_argument('--rattle-sources', type=Path)
    args = parser.parse_args()
    if args.timings and args.timings.resolve() == (args.verify or args.output).resolve():
        parser.error('use separate report and timing paths')
    if not 1 <= args.cycles <= 16 or bool(args.rattle) != bool(args.rattle_sources):
        parser.error('use 1..16 cycles and supply --rattle and --rattle-sources together')
    if not args.verify:
        if sys.platform not in ('win32', 'linux') or platform.machine().lower() not in ('x86_64', 'amd64'):
            parser.error('native comparison requires Windows or Linux x86-64')
        if (args.clang or args.rattle) and sys.platform != 'linux':
            parser.error('Clang and Rattle measurements require Linux')
    with TemporaryDirectory(prefix='roundtrip-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify_archive(json.loads(args.verify.read_bytes()), folder, args.timings)
        else:
            measure(folder, args)


if __name__ == '__main__':
    main()
