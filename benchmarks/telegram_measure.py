"""Measure a complete Telegram Desktop JSON import and unchanged SQLite replay."""

from argparse import ArgumentParser
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from buffers import meter
from history_scan import ROOT, cpu_name, digest, schedule, summary
import inbox_measure as archive
from inbox_measure import require
from inbox_oracle import database, inspect_db
from process_sample import sample
from telegram_oracle import PROFILES, generate, preflight, row_factory


SCHEMA = 'telegram/1'
PROGRAMS = ('Sakust', 'Rust release', 'Rust slice')
OPERATIONS = {name: ('import-telegram-slice' if name == 'Rust slice' else 'import-telegram') for name in PROGRAMS}


def case_name(profile, operation):
    return operation if profile == 'mixed' else f'{profile}-{operation}'


def sources():
    files = dict(archive.sources())
    for name in ('telegram_measure.py', 'telegram_oracle.py'):
        path = Path(__file__).resolve().with_name(name)
        files[path.relative_to(ROOT).as_posix()] = archive.fingerprint(path)
    return files


def verify(report, folder):
    per_chat, chats = archive.verify_run(report, folder, SCHEMA, sources(), (PROGRAMS,))
    builds = report['builds']
    require(builds['Rust release'] == builds['Rust slice'], 'Rust modes must use one binary')
    require(report['commands'] == OPERATIONS, 'reader modes')
    require(tuple(report['databases']) == PROFILES, 'profile databases')
    require(report['databases']['mixed'] == dict(sha256=report['source_db_sha256'], bytes=report['source_db_bytes']),
            'mixed input database')
    expected = {}
    for profile, db in report['databases'].items():
        require(archive.signature(db['sha256']) and archive.positive(db['bytes']), 'profile database')
        for op, info in generate(folder / 'reference.json', per_chat, chats, profile).items():
            expected[case_name(profile, op)] = info
    archive.verify_samples(report, expected)
    print('PASS Telegram sources, SQLite builds, reference JSON, ordered rows, samples and statistics')


def execute(exe, op, key, folder, info, per_chat, chats, source_hash, *, instrumented=False):
    source, doc = folder / 'input.db', folder / 'result.json'
    with TemporaryDirectory(dir=folder) as tmp:
        db = source if key == 'replay' else Path(tmp) / 'new.db'
        command = [exe, db, op, doc]
        expected = f"{chats} chats, {info['rows']} messages, {chats} skipped\n".encode()
        run = (meter(command, expected, subprocess.DEVNULL) if instrumented else
               asdict(sample(command, expected, timeout=240)))
        require(digest(doc) == info['sha256'] and digest(source) == source_hash, 'modified input')
        require(not list(folder.glob('input.db-*')) and not list(Path(tmp).glob('new.db-*')), 'journal left behind')
        # The replay database was validated before the first observation.
        # Its unchanged bytes imply the same rows, including local state.
        if key == 'import':
            actual = inspect_db(db, per_chat, chats, unread=False, make_row=row_factory(info['profile']))
            require(actual == info['output_sha256'], (op, key, 'rows'))
        return run


def measure(folder, args):
    commands, counters, builds = archive.prepare(folder, None)
    commands['Rust slice'] = commands['Rust release']
    builds['Rust slice'] = dict(builds['Rust release'])
    for name, exe in commands.items():
        preflight(exe, OPERATIONS[name], folder)
    names = list(builds)
    runs = 2 * len(names) * args.cycles
    order, warmups = schedule(names, runs), schedule(names, 2)
    per_chat, chats = args.per_chat, args.chats
    report = dict(schema=SCHEMA, system=sys.platform, platform=platform.platform(), cpu=cpu_name(),
                  logical_cpus=os.cpu_count(), python=platform.python_version(), python_sqlite=sqlite3.sqlite_version,
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=sources(), baseline=None,
                  per_chat=per_chat, chats=chats, builds=builds, commands=dict(OPERATIONS), cycles=args.cycles,
                  runs=runs, warmups=warmups, order=order, databases={}, cases={})
    for profile in PROFILES:
        with TemporaryDirectory(dir=folder) as tmp:
            root = Path(tmp)
            db = root / 'input.db'
            expected = generate(root / 'result.json', per_chat, chats, profile)
            make_row = row_factory(profile)
            database(db, per_chat, chats, make_row=make_row)
            reference = expected['replay']['output_sha256']
            require(inspect_db(db, per_chat, chats, make_row=make_row) == reference, 'reference database')
            source_hash = digest(db)
            report['databases'][profile] = dict(sha256=source_hash, bytes=db.stat().st_size)
            if profile == 'mixed':
                report.update(source_db_sha256=source_hash, source_db_bytes=db.stat().st_size)
            for key, info in expected.items():
                label = case_name(profile, key)
                results = {name: dict(samples=[]) for name in names}
                params = key, root, info, per_chat, chats, source_hash
                for i, sequence in enumerate(warmups + order, -len(warmups)):
                    for pos, name in enumerate(sequence):
                        run = execute(commands[name], OPERATIONS[name], *params)
                        if i >= 0:
                            sample_row = dict(round=i, slot=pos, output_sha256=info['output_sha256'], **run)
                            results[name]['samples'].append(sample_row)
                for name, result in results.items():
                    result['summary'] = summary(result['samples'], info['rows'])
                    if name in counters:
                        result['heap'] = execute(counters[name], OPERATIONS[name], *params, instrumented=True)
                    print(label, name, result['summary'], result.get('heap', ''), flush=True)
                require(inspect_db(db, per_chat, chats, make_row=make_row) == reference,
                        'reference database after measurement')
                report['cases'][label] = dict(input=info, results=results)
    verify(report, folder)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--cycles', type=int, default=4)
    parser.add_argument('--per-chat', type=int, default=5000)
    parser.add_argument('--chats', type=int, default=6)
    args = parser.parse_args()
    if min(args.cycles, args.per_chat, args.chats) < 1 or args.per_chat * args.chats > 1_000_000:
        parser.error('expected positive cycles, per-chat count and chats, with at most 1000000 messages')
    with TemporaryDirectory(prefix='telegram-measure-') as tmp:
        root = Path(tmp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), root)
        else:
            measure(root, args)
