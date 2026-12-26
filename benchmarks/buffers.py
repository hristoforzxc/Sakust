"""Measure integer storage, native snapshot transfers and stateful chat updates."""

from argparse import ArgumentParser
from contextlib import nullcontext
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

from history_scan import ROOT, compiler, cpu_name, digest, flags, schedule, summary
from process_sample import sample

sys.path.insert(0, str(ROOT))
try:
    from sakust.compiler import compile_source_file
    from sakust.library import build_library
    from sakust.native import compile_c_file
finally:
    sys.path.pop(0)


HERE = Path(__file__).resolve().parent
METER = ROOT / 'tests/heap_meter.h'
TOTALS = HERE / 'buffers/totals.h'
HOST = HERE / 'buffers/sync_host.c'
SYNC = ROOT / 'examples/chat_sync/sync.sak'
TYPES = ('Int', 'U32', 'U16', 'U8')
MODES = ('copy', 'take')
SESSION = ('snapshots', 'session')
PROGRAMS = {'storage': TYPES, 'sync': MODES, 'session': SESSION, 'host': ('take', 'handle')}
CASES = {
    'storage': {'1M': (1000000,), '4M': (4000000,)},
    'sync': {'one': (65536, 64, 1), 'large': (1024, 32768, 1),
             'burst': (65536, 32768, 64), 'bulk': (1048576, 32768, 65536)},
}
CASES['session'] = CASES['sync'].copy()
CASES['host'] = CASES['sync'].copy()


def sources():
    files = [Path(__file__).resolve(), HOST, SYNC, METER, TOTALS,
             *(HERE / name for name in ('history_scan.py', 'process_sample.py', 'process_sample.c'))]
    return {f.relative_to(ROOT).as_posix(): sha256(f.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for f in files}


def storage(kind):
    item = 'i % 251' if kind == 'Int' else f'to_{kind.lower()}(i % 251)'
    term = 'data[i]' if kind == 'Int' else 'to_int(data[i])'
    return f'''func main() {{
    let size = parse_int(arg_at(0));
    var data: Array<{kind}> = [];
    reserve(data, size);
    for i in 0..size {{ push(data, {item}); }}
    var sum = 0;
    for i in 0..size {{ sum = sum + {term}; }}
    print(sum);
}}
'''


def replay(name):
    # Both drivers use the same bounded stdin reader, batch boundaries and
    # stdout contract. Only state lifetime and the cost of rollback differ.
    if name == 'snapshots':
        init = '''var zero: Array<U8> = array_filled(8 * to_int(chats), 0);
    var state = take_bytes(zero);'''
        step = 'state = sync.apply_batch(state, events, chats, true)?;'
        result = 'state'
    else:
        init = 'let state = sync.start(chats)?;'
        step = 'let accepted = sync.apply(state, events, true)?;'
        result = 'sync.snapshot(state)'
    return f'''import std.result;
import sync;

func run(chats: U16, batch: Int) -> Result<Bytes, String> {{
    {init}
    let width = 16 * batch;
    let window = max(1, 4096 / batch) * width;
    while true {{
        let block = try_read_chunk(window);
        if !block.ok {{ return ::Err(block.error); }}
        if len(block.value) == 0 {{ break; }}
        var offset = 0;
        while offset < len(block.value) {{
            let end = min(offset + width, len(block.value));
            let events = slice(block.value, offset, end);
            {step}
            offset = end;
        }}
    }}
    return ::Ok({result});
}}

func main() -> Int {{
    if arg_count() != 2 {{ return 2; }}
    let chats = parse_int(arg_at(0));
    let batch = parse_int(arg_at(1));
    if chats < 1 || chats > 32768 || batch < 1 || batch > 65536 {{ return 2; }}
    match run(to_u16(chats), batch) {{
        Err(message) {{ eprint(message); return 5; }}
        Ok(output) {{ write_stdout_bytes(output); return 0; }}
    }}
}}
'''


def program(folder, name):
    path = folder / (name + '.sak')
    if name in SESSION:
        (folder / 'sync.sak').write_bytes(SYNC.read_bytes())
        body = replay(name)
        path.write_text(body, 'ascii', newline='\n')
        unit = compile_source_file(path).emit_c()
    elif name in TYPES:
        body = storage(name)
        path.write_text(body, 'ascii', newline='\n')
        unit = compile_source_file(path).emit_c()
    else:
        body = SYNC.read_text('utf-8')
        if body.count('take_bytes(state)') != 1:
            raise ValueError('expected a single snapshot handoff')
        if name == 'copy':
            body = body.replace('take_bytes(state)', 'bytes_from(state)')
        path.write_text(body, 'utf-8', newline='\n')
        out = folder / (name + '.c')
        if name == 'handle':
            build_library(path, ('start', 'apply', 'snapshot'), out, emit_c=True, name='sync', handle='Session')
        else:
            build_library(path, ('apply_batch', 'unread'), out, emit_c=True, name='sync')
        define = '#define BENCH_HANDLE 1\n' if name == 'handle' else ''
        unit = out.read_text('ascii') + '\n' + define + HOST.read_text('ascii')
    return body, unit


def inputs(path, rows, chats=None, batch=None):
    if chats is None:
        whole, tail = divmod(rows, 251)
        expected = f'{whole * 251 * 125 + tail * (tail - 1) // 2}\n'.encode()
        info = dict(rows=rows)
        args = [str(rows)]
    else:
        # Generate contiguous per-chat histories with duplicate/late events.
        # Count all incoming messages, then subtract the last read position.
        seq, incoming, seen = ([0] * chats for _ in range(3))
        state = 907
        record = struct.Struct('<IIII')
        with path.open('wb') as out:
            for _ in range(rows):
                state = (1664525 * state + 1013904223) & 0xffffffff
                index = (state >> 10) % chats
                kind = 2 if state % 19 == 0 else int((state >> 5) % 4 == 0)
                if seq[index] and state % 5 == 0:
                    number = max(1, seq[index] - state % 3)
                else:
                    seq[index] += 1
                    number = seq[index]
                    incoming[index] += kind == 0
                    if kind == 2:
                        seen[index] = incoming[index]
                out.write(record.pack(index, number, kind, 0 if kind == 2 else state >> 8))
        expected = b''.join(struct.pack('<II', s, n - r) for s, n, r in zip(seq, incoming, seen))
        info = dict(rows=rows, chats=chats, batch=batch, input_sha256=digest(path))
        args = [str(chats), str(batch)]
    info['output_sha256'] = sha256(expected).hexdigest()
    return info, args, expected


def options(system):
    return [flag for flag in flags('Sakust', system) if flag != 'bcrypt.lib']


def build(folder, name, version):
    body, unit = program(folder, name)
    prefix = ('#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT (96*1024*1024)\n'
              + METER.read_text('ascii') + '\n' + TOTALS.read_text('ascii') + '\n')
    binary = folder / (name + '.exe')
    instrumented = folder / (name + '-heap.exe')
    for exe, src in ((binary, unit), (instrumented, prefix + unit)):
        file = exe.with_suffix('.c')
        file.write_text(src, 'ascii', newline='\n')
        compile_c_file(file, exe)
    if name in MODES + SESSION + ('handle',):
        for number, message in [(3, b'gap'), (0, b'invalid event')]:
            data = struct.pack('<IIIIIIII', 0, 1, 0, 12, 0, number, 1, 0)
            for batch in ('1', '2'):
                proc = subprocess.run([binary, '1', batch], input=data, capture_output=True, timeout=10)
                if proc.returncode != 5 or proc.stdout or message not in proc.stderr:
                    raise ValueError((name, 'failed to reject bad event', proc))
    metadata = dict(source_sha256=sha256(body.encode()).hexdigest(), c_sha256=sha256(unit.encode()).hexdigest(),
                    executable_sha256=digest(binary), executable_bytes=binary.stat().st_size,
                    version=version, flags=options(sys.platform))
    return (binary, instrumented), metadata


def meter(command, expected, stdin):
    proc = subprocess.run(command, stdin=stdin, capture_output=True, timeout=120)
    match = re.fullmatch(rb'calls=(\d+) requested=(\d+) heap peak=(\d+) live=0\s*', proc.stderr)
    if proc.returncode or proc.stdout != expected or not match:
        raise RuntimeError((proc.returncode, proc.stdout[:64], proc.stderr[:256]))
    calls, requested, peak = map(int, match.groups())
    return dict(calls=calls, requested_bytes=requested, peak_bytes=peak, live_bytes=0)


def measure(folder, suite, cycles):
    names = list(PROGRAMS[suite])
    runs = 2 * len(names) * cycles
    commands, builds = {}, {}
    version = compiler()[2]
    for name in names:
        commands[name], builds[name] = build(folder, name, version)
    order, warmups = schedule(names, runs), schedule(names, 2)
    report = dict(schema='buffers/1', suite=suite, system=sys.platform, platform=platform.platform(),
                  python=platform.python_version(), cpu=cpu_name(), logical_cpus=os.cpu_count(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=sources(),
                  builds=builds, cycles=cycles, runs=runs, order=order, warmups=warmups, cases={})
    path = folder / 'events.bin'
    for key, size in CASES[suite].items():
        info, args, expected = inputs(path, *size)
        results = {}

        def stream():
            return path.open('rb') if suite != 'storage' else nullcontext(subprocess.DEVNULL)
        for name in names:
            with stream() as file:
                heap = meter([commands[name][1], *args], expected, file)
            results[name] = dict(heap=heap, samples=[])
        for i, seq in enumerate(warmups + order, -len(warmups)):
            for slot, name in enumerate(seq):
                with stream() as file:
                    run = sample([commands[name][0], *args], expected, stdin=file)
                if i >= 0:
                    results[name]['samples'].append(dict(round=i, slot=slot,
                                                        output_sha256=info['output_sha256'], **asdict(run)))
        if suite != 'storage' and digest(path) != info['input_sha256']:
            raise ValueError('input changed')
        for name, row in results.items():
            row['summary'] = summary(row['samples'], info['rows'])
            print(key, name, row['summary'], row['heap'], flush=True)
        report['cases'][key] = dict(input=info, results=results)
    return report


def verify(report, folder):
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def positive(n):
        return type(n) is int and n > 0

    suite, system = report['suite'], report['system']
    require(report['schema'] == 'buffers/1' and suite in CASES and report['sources'] == sources(), 'sources')
    require(system in ('win32', 'linux') and report['cpu'] and report['platform'] and report['python']
            and positive(report['logical_cpus']), 'host')
    names = list(PROGRAMS[suite])
    cycles, runs = report['cycles'], report['runs']
    require(positive(cycles) and positive(runs) and runs == 2 * len(names) * cycles
            and runs == len(report['order']), 'sample count')
    require(report['order'] == schedule(names, runs) and report['warmups'] == schedule(names, 2), 'order')
    require(list(report['builds']) == names and list(report['cases']) == list(CASES[suite]), 'matrix')
    for name, meta in report['builds'].items():
        body, unit = program(folder, name)
        require(meta['version'] and meta['version'] == report['builds'][names[0]]['version']
                and meta['flags'] == options(system) and positive(meta['executable_bytes'])
                and re.fullmatch('[0-9a-f]{64}', meta['executable_sha256'])
                and sha256(body.encode()).hexdigest() == meta['source_sha256']
                and sha256(unit.encode()).hexdigest() == meta['c_sha256'], (name, 'build'))
    for key, case in report['cases'].items():
        info, _, _ = inputs(folder / 'verify.bin', *CASES[suite][key])
        require(case['input'] == info and list(case['results']) == names, (key, 'reference'))
        for name, result in case['results'].items():
            heap, samples = result['heap'], result['samples']
            require(positive(heap['calls']) and positive(heap['peak_bytes']) and positive(heap['requested_bytes'])
                    and heap['requested_bytes'] >= heap['peak_bytes'] and heap['live_bytes'] == 0, (key, name, 'heap'))
            if suite == 'storage':
                width = {'Int': 8, 'U32': 4, 'U16': 2, 'U8': 1}[name]
                require(0 < heap['peak_bytes'] - width * info['rows'] < 4096, (key, name, 'storage'))
            elif name == 'handle':
                # The C input window is static and shared by both drivers. Only
                # the private state, rollback storage and final result are owned.
                size = info['chats'] * 8
                require(2 * size < heap['peak_bytes'] < 10 * size + 65536, (key, name, 'bounded heap'))
                if info['batch'] > 1 and info['batch'] * 16 >= size:
                    require(heap['peak_bytes'] < 2 * size + 2048, (key, name, 'retained dense backup'))
                if info['batch'] == 1:
                    require(heap['calls'] <= 12 and heap['requested_bytes'] < 2 * size + 2048,
                            (key, name, 'per-event heap traffic'))
            elif suite == 'session':
                size = info['chats'] * 8
                window = max(1, 4096 // info['batch']) * info['batch'] * 16
                require(size + window <= heap['peak_bytes'] < 16 * (size + window) + 1048576,
                        (key, name, 'bounded memory'))
                if name == 'snapshots':
                    calls = (info['rows'] + info['batch'] - 1) // info['batch']
                    require(heap['requested_bytes'] > size * (calls + 1), (key, name, 'snapshot traffic'))
            else:
                calls = (info['rows'] + info['batch'] - 1) // info['batch']
                # One current and one previous buffer. The copy variant also keeps
                # the original array until its independent export is ready.
                size = info['chats'] * 8
                copies = 2 if name == 'copy' else 1
                extra, rest = divmod(heap['requested_bytes'], calls)
                require(not rest and heap['calls'] == calls * (4 if name == 'copy' else 3)
                        and 0 < extra - copies * size < 512
                        and heap['peak_bytes'] == extra + (size + 1 if calls > 1 else 0),
                        (key, name, 'snapshot allocations'))
            require(len(samples) == runs, (key, name, 'count'))
            for i, row in enumerate(samples):
                require(row['round'] == i and row['slot'] == report['order'][i].index(name)
                        and row['output_sha256'] == info['output_sha256'], (key, name, 'sample'))
                require(positive(row['wall_ns']) and type(row['cpu_ns']) is int and row['cpu_ns'] >= 0,
                        (key, name, 'time'))
                peak, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                require((positive(peak) and positive(commit)) if system == 'win32' else
                        (commit is None and (peak is None or positive(peak))), (key, name, 'process memory'))
            require(result['summary'] == summary(samples, info['rows']), (key, name, 'summary'))
    print(f'PASS {suite}, generated programs, inputs, full outputs, allocation counts, order and summaries')


def main():
    parser = ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument('--output', type=Path)
    option.add_argument('--verify', type=Path)
    parser.add_argument('--suite', choices=CASES)
    parser.add_argument('--cycles', type=int, help='complete balanced cycles, default 24 samples per program')
    args = parser.parse_args()
    if args.verify and (args.suite or args.cycles is not None):
        parser.error('--verify reads the suite and cycle count from the report')
    if args.output and (not args.suite or (args.cycles is not None and args.cycles < 1)):
        parser.error('--output requires --suite and a positive cycle count')
    with TemporaryDirectory(prefix='sakust-buffers-') as tmp:
        folder = Path(tmp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder)
        else:
            data = measure(folder, args.suite, args.cycles or (3 if args.suite == 'storage' else 6))
            verify(data, folder)
            args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    main()
