"""Diagnostic only. Compare automatic and explicit CPU placement after the handshake."""
from argparse import Namespace
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
import json
import os
import platform

import roundtrip as net


def placement():
    allowed = sorted(os.sched_getaffinity(0))
    cores = {}
    for cpu in allowed:
        root = Path(f'/sys/devices/system/cpu/cpu{cpu}/topology')
        ident = tuple(int((root / name).read_text()) for name in ('physical_package_id', 'core_id'))
        cores.setdefault(ident, []).append(cpu)
    first, *others = list(cores.values())
    cases = {'auto': (allowed, allowed), 'same': ([first[0]], [first[0]])}
    if others:
        cases['split'] = ([first[0]], [others[0][0]])
    if len(first) >= 2:
        cases['smt'] = ([first[0]], [first[1]])
    return cases


def measure(folder):
    args = Namespace(clang=True, rattle=Path('rattle-bin'), rattle_sources=Path('upstream'))
    binaries, builds, client, client_build = net.prepare(folder, args)
    names = list(binaries)
    layout = placement()
    print('::notice::CPU layout', layout, net.cpu_name(), platform.release(), flush=True)
    rounds = net.schedule(names, len(names)*2)
    plans = net.schedule(list(layout), len(rounds))
    report = dict(builds=builds, client=client_build, sources=net.sources(), cpu=net.cpu_name(),
                  kernel=platform.release(), layout=layout, servers=rounds, placement=plans, cases={})
    run = net.process_sample.run
    initial = os.sched_getaffinity(0)

    def place(*arg, interact):
        # The sampler and server inherit the first mask. Only after the sampler
        # exists, switch this Python thread so the client inherits the second.
        def place_client(child):
            os.sched_setaffinity(0, target[1])
            assert os.sched_getaffinity(0) == set(target[1])
            interact(child)
        try:
            os.sched_setaffinity(0, target[0])
            assert os.sched_getaffinity(0) == set(target[0])
            return run(*arg, interact=place_client)
        finally:
            os.sched_setaffinity(0, initial)

    net.process_sample.run = place
    for key in ('single', 'pipeline', 'attachment'):
        records = report['cases'][key] = {mode: {n: [] for n in names} for mode in layout}
        case = net.CASES[key]
        for i, order in enumerate([names, names[::-1]] + rounds, -2):
            for mode in plans[i]:
                target = layout[mode]
                for name in order:
                    counters, _, audit = net.trial(binaries[name], client, case, capture=i == -2 and mode == 'auto')
                    if i >= 0:
                        records[mode][name].append(counters)
        for mode, by_name in records.items():
            summary = []
            for name, samples in by_name.items():
                ms = [s['wall_ns']/1e6 for s in samples]
                cpu = median(s['cpu_ns']/1e6 for s in samples)
                q1, _, q3 = quantiles(ms, n=4)
                summary.append(f'{name} {median(ms):.2f}[{q1:.2f},{q3:.2f}]/{cpu:.2f}')
            print('::notice::', key, mode, 'wall[Q1,Q3]/cpu (ms)', ' | '.join(summary), flush=True)
        Path('tcp-placement.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    with TemporaryDirectory() as d:
        measure(Path(d).resolve())
