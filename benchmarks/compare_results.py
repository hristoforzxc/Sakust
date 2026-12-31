"""Compare two named builds on every shared input of one verified run and OS."""

from argparse import ArgumentParser
from dataclasses import dataclass
import json
from math import isfinite
import re

from check_results import RESULTS, SYSTEMS, check


@dataclass(frozen=True)
class Pair:
    case: str
    left_ms: float
    right_ms: float
    left_bytes: float
    right_bytes: float


def common(revision, system, left, right):
    archive = json.loads((RESULTS / 'runs.json').read_bytes())
    key = revision or next(reversed(archive))
    if not re.fullmatch('[a-f0-9]{7}', key) or key not in archive:
        raise ValueError(f'Unknown revision {key}')
    run = archive[key]
    if left == right or run['commit'][:7] != key or system not in SYSTEMS:
        raise ValueError('Expected two different labels, a matching revision and a known OS')
    pairs = []
    for suite in run.get('suites', ['history', 'events', 'jsonl']):
        if not re.fullmatch('[a-z0-9]+', suite):
            raise ValueError(f'Unexpected suite {suite}')
        path = RESULTS / key / f'{suite}-{system}.json'
        check(path, run['sha256'][path.name], system)
        report = json.loads(path.read_bytes())
        if {left, right} <= report['builds'].keys():
            for name, case in report['cases'].items():
                a, b = (case['results'][label]['summary'] for label in (left, right))
                pairs.append(Pair(f'{suite}/{name}', a['median_ms'], b['median_ms'],
                                  a['median_peak_rss_bytes'], b['median_peak_rss_bytes']))
    if not pairs:
        raise ValueError(f'No common inputs for {left!r} and {right!r} on {system} at {key}')
    return key, pairs


def counts(pairs, margin=0):
    """Strict savings relative to the right column, excluding ties at the threshold."""
    if not isfinite(margin) or not 0 <= margin < 100:
        raise ValueError('Margin must be a finite percentage from 0 to less than 100')
    faster = smaller = both = 0
    for pair in pairs:
        time = 100 * pair.left_ms < (100 - margin) * pair.right_ms
        memory = 100 * pair.left_bytes < (100 - margin) * pair.right_bytes
        faster += time
        smaller += memory
        both += time and memory
    return len(pairs), faster, smaller, both


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('left', help='exact label, e.g. "Sakust musl"')
    parser.add_argument('right', help='exact label, e.g. "Rust musl"')
    parser.add_argument('--revision', help='seven-character revision in results/runs.json, default last entry')
    parser.add_argument('--system', choices=SYSTEMS, default='linux')
    parser.add_argument('--margin', type=float, default=0, help='require strictly more than this %% saving')
    parser.add_argument('--details', action='store_true', help='list every shared case, including ties and losses')
    args = parser.parse_args()
    try:
        key, pairs = common(args.revision, args.system, args.left, args.right)
        total, faster, smaller, both = counts(pairs, args.margin)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f'{key} {args.system} | left = {args.left} | right = {args.right} | savings > {args.margin:g}%')
    if args.details:
        print('case\tleft_ms\tright_ms\tleft_peak_bytes\tright_peak_bytes')
        for p in pairs:
            print(p.case, p.left_ms, p.right_ms, p.left_bytes, p.right_bytes, sep='\t')
    print(f'common {total}, faster {faster}, smaller peak {smaller}, both {both}')


if __name__ == '__main__':
    main()
