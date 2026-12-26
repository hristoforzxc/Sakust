"""Compare optimizer choices on identical generated event code. Linux diagnostic, not a score."""

from argparse import ArgumentParser
import os
import re
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from chat_events import CASES, SAK, ROOT, check_inputs, digest, emitted, generate, schedule
from process_sample import sample


def variants():
    # Different compilers combine adjacent field copies in very different ways.
    for compiler in ('gcc', 'clang'):
        yield compiler, 'O2', ['-O2']
        yield compiler, 'O3', ['-O3']
        yield compiler, 'auto', ['-O2', '-DSK_DEFAULT_INLINE']
        yield compiler, 'native', ['-O3', '-march=native']
    for flag in ('-fno-tree-slp-vectorize', '-fno-tree-sra', '-fno-strict-aliasing',
                 '-fno-store-merging', '-finline-limit=1200', '-fno-tree-pre'):
        yield 'gcc', flag[2:], ['-O2', flag]


def report(title, body):
    print(body)
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        print(f'::notice title={title}::' + body.replace('%', '%25').replace('\n', '%0A'))


def profile(folder, rows, previous=None):
    c = folder / 'events.c'
    emitted(ROOT, c, SAK)
    commands = {}
    prior = folder / 'previous.c'
    configs = [(cc, label, flags, c) for cc, label, flags in variants()]
    # Keep the checks and order of the emitted program. Only the lowering of
    # pure Int selections changes. Test both compilers on the same input.
    source = c.read_text(encoding='ascii')
    select = '(sk_v_fresh ? sk_v_bytes : INT64_C(0))'
    if source.count(select) == 1:
        masked = folder / 'masked.c'
        masked.write_text(source.replace(select, '(-(int64_t)sk_v_fresh & sk_v_bytes)').replace(
            '(sk_v_fresh ? INT64_C(1) : INT64_C(0))', '((int64_t)sk_v_fresh)'), encoding='ascii')
        configs.extend((cc, 'mask', ['-O2'], masked) for cc in ['gcc', 'clang'])
    if previous:
        # Compare the previous program and its compiler on this same host.
        # The new program may rely on a newer language feature.
        emitted(previous.resolve(), prior, previous.resolve() / 'examples/chat_events.sak')
        configs.extend((cc, 'previous', ['-O2'], prior) for cc in ['gcc', 'clang'])
    for compiler, label, flags, unit in configs:
        name = f'{compiler}-{label}'
        exe = folder / name
        subprocess.run([compiler, '-std=c11', *flags, unit, '-lm', '-o', exe], check=True, timeout=90)
        commands[name] = exe
    check_inputs(commands, folder)
    order = schedule(list(commands), len(commands))
    path = folder / 'events.bin'
    times = {name: [] for name in commands}
    for key in CASES:
        info, want = generate(path, key, rows)
        data = {name: [] for name in commands}
        for i, sequence in enumerate(order[:2] + order):
            for name in sequence:
                result = sample([commands[name], path, str(info['chats'])], want)
                if i >= 2:
                    data[name].append(result.wall_ns)
        if digest(path) != info['sha256']:
            raise ValueError('input changed')
        for name, values in data.items():
            times[name].append(f'{median(values)/1e6:8.3f}')
    header = f'{rows} events, median ms over {len(order)} runs, ' + ', '.join(CASES)
    report('Event optimizer comparison', '\n'.join([header, *(f'{name:28} ' + ' '.join(t)
                                                           for name, t in times.items())]))
    for compiler, label, flags, unit in configs:
        if label not in ('O2', 'previous'):
            continue
        assembly = folder / f'{compiler}-{label}.s'
        subprocess.run([compiler, '-std=c11', '-O2', '-S', '-masm=intel', unit, '-o', assembly],
                       check=True, timeout=90)
        lines = assembly.read_text().splitlines()
        # Show the loop near the payload size test in the CI trace, if retained.
        hit = next((i for i, line in enumerate(lines) if '16777216' in line or '16777217' in line), None)
        if hit is not None:
            # GCC sometimes splits the body into another basic block several
            # hundred lines below its header. Include its continuation as well.
            report(compiler + '-' + label + ' event loop', '\n'.join(lines[max(0, hit - 10):hit + 67]))
            if compiler == 'gcc':
                targets = set(re.findall(r'\b(?:jb|je|ja|jne|jbe|jae|jle|jg)\s+(\.L\d+)',
                                         '\n'.join(lines[hit:hit + 22])))
                for i, line in enumerate(lines[hit + 67:], hit + 67):
                    if line.rstrip(':') in targets and any('add\t' in part or 'add ' in part for part in lines[i:i+22]):
                        report(compiler + '-' + label + ' continuation', '\n'.join(lines[i:i + 42]))
                        break


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=1000000)
    parser.add_argument('--previous', type=Path, help='optional previous program and compiler checkout')
    args = parser.parse_args()
    if args.rows < 1:
        parser.error('--rows must be positive')
    with TemporaryDirectory(prefix='events-profile-') as td:
        profile(Path(td).resolve(), args.rows, args.previous)
