"""Compare C optimizers on the same emitted Linux program, without rebuilding competitors."""

from argparse import ArgumentParser
from collections import defaultdict
import os
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from history_scan import ROOT, SCENARIOS, describe_input, digest, emitted, schedule
from process_sample import sample


def profile(folder, rows):
    c = folder / 'history.c'
    emitted(ROOT, c)
    source = c.read_text('ascii')
    marker = '#define SK_INLINE static inline\n'
    if source.count(marker) != 1:
        raise ValueError('expected one default inlining policy')
    inline = folder / 'inline.c'
    inline.write_text(source.replace(marker, '#define SK_INLINE static inline __attribute__((always_inline))\n'),
                      'ascii')
    commands = {}
    zig = [os.environ.get('SAKUST_ZIG', 'zig'), 'cc', '-target', 'x86_64-linux-musl', '-static']
    for compiler, cc in [('gcc', ['gcc']), ('clang', ['clang']), ('zig-musl', zig)]:
        for label, src, opt in [('O2', c, '-O2'), ('inline', inline, '-O2'), ('O3', c, '-O3'),
                                ('inline-O3', inline, '-O3')]:
            name = f'{compiler}-{label}'
            exe = folder / name
            subprocess.run([*cc, '-std=c11', opt, src, '-lm', '-o', exe], check=True, timeout=300)
            commands[name] = exe
    table = defaultdict(list)
    path = folder / 'input.tsv'
    order = schedule(list(commands), 2 * len(commands))
    for key in SCENARIOS:
        info, want = describe_input(path, key, rows)
        times = defaultdict(list)
        for i, seq in enumerate(order[:2] + order):
            for name in seq:
                result = sample([commands[name], path, info['query']], want)
                if i >= 2:
                    times[name].append(result.wall_ns)
        if digest(path) != info['sha256']:
            raise ValueError('input changed')
        for name, numbers in times.items():
            table[name].append(f'{median(numbers)/1e6:.3f}')
    lines = [f'{rows} rows, median ms over {len(order)} runs, ' + ', '.join(SCENARIOS)]
    for k, exe in commands.items():
        lines.append(f'{k:<20} ' + ' '.join(f'{v:>8}' for v in table[k]) + f'   {exe.stat().st_size} bytes')
    text = '\n'.join(lines)
    print(text)
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        print('::notice title=Linux optimizer comparison::' + text.replace('\n', '%0A'))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=400000)
    args = parser.parse_args()
    if args.rows < 1:
        parser.error('--rows must be positive')
    with TemporaryDirectory(prefix='history-profile-') as td:
        profile(Path(td).resolve(), args.rows)
