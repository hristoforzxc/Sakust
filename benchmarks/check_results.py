"""Validate the checked-in reports, optionally using each revision's original verifier."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from history_scan import schedule, summary


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'benchmarks/results'
DRIVERS = {'history': 'history_scan.py', 'events': 'chat_events.py', 'jsonl': 'jsonl_measure.py'}
EXTRA = dict.fromkeys(('sync', 'storage', 'session', 'host'), 'buffers.py')
SYSTEMS = {'linux': 'linux', 'windows': 'win32'}


def check(path, digest, system):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f'{path}: SHA-256 mismatch')
    data = json.loads(raw)
    suite = path.stem.split('-')[0]
    if suite in EXTRA and (data.get('schema') != 'buffers/1' or data.get('suite') != suite):
        raise ValueError(f'{path}: inconsistent buffer workload')
    if suite in ('telemetry', 'transform', 'inbox', 'views', 'telegram', 'compose', 'roundtrip', 'filter', 'query',
                 'presence', 'subscribers') and data.get('schema') != f'{suite}/1':
        raise ValueError(f'{path}: inconsistent {suite} workload')
    builds = list(data['builds'])
    count = data['runs']
    order = schedule(builds, count)
    if (data['system'] != SYSTEMS[system] or data['order'] != order or
            data['warmups'] != schedule(builds, 2) or not data['cases']):
        raise ValueError(f'{path}: inconsistent host or launch order')
    if suite in ('roundtrip', 'subscribers'):
        from roundtrip import signature
        if suite == 'roundtrip':
            from roundtrip import verify_samples
        else:
            from subscribers import verify_samples
        verify_samples(data)
        if not signature(data['timings_xz_sha256']):
            raise ValueError(f'{path}: missing timing archive digest')
    total = 0
    for key, case in data['cases'].items():
        if set(case['results']) != set(builds):
            raise ValueError(f'{path}: missing results for {key}')
        for name, result in case['results'].items():
            samples = result['samples']
            if len(samples) != count or result['summary'] != summary(samples, case['input']['rows']):
                raise ValueError(f'{path}: inconsistent statistics for {key}, {name}')
            for i, sample in enumerate(samples):
                if (sample['round'] != i or sample['slot'] != order[i].index(name) or
                        sample['output_sha256'] != case['input']['output_sha256']):
                    raise ValueError(f'{path}: inconsistent sample for {key}, {name}, round {i}')
            total += count
    return total


def replay(commit, reports):
    # This opt-in step needs a trusted Git checkout with the measured history.
    # It never switches branches, fetches a revision or edits the user's files.
    with TemporaryDirectory(prefix='sakust-verify-') as tmp:
        archive = Path(tmp) / 'measured.zip'
        subprocess.run(['git', 'archive', '--format=zip', '-o', archive, commit,
                        'sakust', 'benchmarks', 'examples', 'tests/heap_meter.h'], cwd=ROOT, check=True)
        with ZipFile(archive) as z:
            z.extractall(tmp)
        for report, driver in reports.items():
            subprocess.run([sys.executable, '-B', 'benchmarks/' + driver, '--verify', report],
                           cwd=tmp, check=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--replay', action='store_true', help='execute historical verifiers from this Git repository')
    args = parser.parse_args()
    runs = json.loads((RESULTS / 'runs.json').read_bytes())
    files = set()
    for folder, run in runs.items():
        commit = run['commit']
        if not re.fullmatch('[0-9a-f]{40}', commit) or folder != commit[:7] or set(run['jobs']) != set(SYSTEMS):
            raise ValueError(f'invalid run metadata for {folder}')
        suites = run.get('suites', list(DRIVERS))
        # The initial three workloads were extended first by sync and storage,
        # then sessions, native hosts, byte reductions, maps, Inbox, retained slices,
        # Telegram JSON, composition, TCP round trips, byte filters, queries, session snapshots and long-lived subscribers.
        expected = {**DRIVERS, **EXTRA, 'telemetry': 'telemetry.py', 'transform': 'transform.py',
                    'inbox': 'inbox_measure.py', 'views': 'views.py', 'telegram': 'telegram_measure.py',
                    'compose': 'compose.py', 'roundtrip': 'roundtrip.py', 'filter': 'filter_bytes.py',
                    'query': 'query_bytes.py', 'presence': 'presence.py', 'subscribers': 'subscribers.py'}
        if (len(suites) != 3 and not 5 <= len(suites) <= len(expected)) or suites != list(expected)[:len(suites)]:
            raise ValueError(f'incomplete suites for {folder}')
        drivers = {name: expected[name] for name in suites}
        reports = {RESULTS / folder / f'{case}-{system}.json': driver
                   for case, driver in drivers.items() for system in SYSTEMS}
        if set(run['sha256']) != {p.name for p in reports}:
            raise ValueError(f'incomplete manifest for {folder}')
        count = sum(check(p, run['sha256'][p.name], p.stem.split('-')[-1]) for p in reports)
        files.update(reports)
        print(f"PASS {folder}, run {run['run']}, {len(reports)} reports, {count} timed samples", flush=True)
        if args.replay:
            replay(commit, reports)
    if not files or set(RESULTS.glob('*/*.json')) != files:
        raise ValueError('unexpected or missing result files')


if __name__ == '__main__':
    main()
