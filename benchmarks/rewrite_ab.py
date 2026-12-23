"""Time the same file rewrite with the byte-by-byte and prefix-skipping feed loops."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

import rewrite_file as bench
from sakust.checker import TypeChecker
from sakust.compiler import Compilation, load_document


SEARCH = bench.PROJECT_ROOT / 'sakust/std/search.sak'
SOURCES = [*bench.SOURCES, Path(__file__), bench.PROJECT_ROOT / 'sakust/runtime/search.h']
NAMES = ('scalar', 'skip', 'python')


def variants():
    # Reconstruct the loop from 05c0719 in memory. Keep the rest of today's
    # compiler, runtime, std.search and std.rewrite identical in both builds.
    text = SEARCH.read_text('utf-8')
    prefix, feed = text.split('pub func feed(')
    start = feed.index('    let lead = ')
    stop = feed.index('            if s.overlap')
    loop = '''    var pos = s.consumed;
    var n = s.matched;
    for b in data {
        n = advance(t.needle, t.back, n, b);
        pos = pos + 1;
        if n == len(t.needle) {
            push(hits, pos - n);
'''
    scalar = prefix + 'pub func feed(' + feed[:start] + loop + feed[stop:].replace('consumed: end', 'consumed: pos')
    buffers = {bench.PROGRAM: bench.PROGRAM.read_bytes(), SEARCH.resolve(): scalar.encode()}
    tree, _ = load_document(bench.PROGRAM, buffers)
    if not any(m.source.text == scalar for m in tree.modules):
        raise ValueError('scalar variant was not loaded')
    root = tree.modules[0].source
    return {'scalar': Compilation(root, tree, TypeChecker(root).check(tree)),
            'skip': bench.compile_source_file(bench.PROGRAM)}


def experiment(work):
    result = dict(generated_at_utc=datetime.now(timezone.utc).isoformat(), environment=bench.environment(),
                  runs=12, warmups=3, sources={p.name: sha256(p.read_bytes()).hexdigest() for p in SOURCES},
                  emitted_c_sha256={}, workloads={})
    commands = {'python': [sys.executable, '-I', bench.PEER.resolve()]}
    for name, program in variants().items():
        c = bench.benchmark_c(program)
        result['emitted_c_sha256'][name] = sha256(c.encode()).hexdigest()
        commands[name] = bench.build(work, program, c, name)
        if name == 'skip':
            prefix = '#define _CRT_SECURE_NO_WARNINGS\n#define _POSIX_C_SOURCE 200809L\n'
            meter = bench.build(work, program, prefix + bench.METER.read_text('ascii') + '\n' + c, 'meter')
    for label, data, old, new, n, want in bench.corpora():
        source = work / 'src'
        source.write_bytes(data)
        samples = {name: [] for name in NAMES}
        for turn in range(-3, 12):
            for i in range(3):
                name = NAMES[(turn + i) % 3]
                elapsed = bench.check_run(work, commands[name], old, new, n, want)
                if turn >= 0:
                    samples[name].append(elapsed)
        if source.read_bytes() != data:
            raise ValueError('source file changed')
        row = dict(data=bench.describe(data, old, new, n, want),
                   runtime={name: bench._stats(v) for name, v in samples.items()})
        for fail, key in [(False, 'peak_bytes'), (True, 'rejected_peak_bytes')]:
            row[key] = bench.check_run(work, meter, old, new, n, want, meter=True, fail=fail)
        result['workloads'][label] = row
        print(label, row['runtime'], flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rewrite ab ') as tmp:
        report = experiment(Path(tmp))
    args.output.write_text(json.dumps(report, indent=2) + '\n', 'utf-8', newline='\n')
