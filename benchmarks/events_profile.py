"""Compare optimizer choices on identical generated event code. Linux diagnostic, not a score."""

from argparse import ArgumentParser
import os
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


def profile(folder, rows):
    c = folder / 'events.c'
    emitted(ROOT, c, SAK)
    commands = {}
    for compiler, label, flags in variants():
        name = f'{compiler}-{label}'
        exe = folder / name
        subprocess.run([compiler, '-std=c11', *flags, c, '-lm', '-o', exe], check=True, timeout=90)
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
    for compiler in ('gcc', 'clang'):
        assembly = folder / f'{compiler}.s'
        subprocess.run([compiler, '-std=c11', '-O2', '-S', '-masm=intel', c, '-o', assembly],
                       check=True, timeout=90)
        lines = assembly.read_text().splitlines()
        # Show the loop near the payload size test in the CI trace, if retained.
        hit = next((i for i, line in enumerate(lines) if '16777216' in line or '16777217' in line), None)
        if hit is not None:
            report(compiler + ' event loop', '\n'.join(lines[max(0, hit - 35):hit + 65]))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=1000000)
    args = parser.parse_args()
    if args.rows < 1:
        parser.error('--rows must be positive')
    with TemporaryDirectory(prefix='events-profile-') as td:
        profile(Path(td).resolve(), args.rows)
