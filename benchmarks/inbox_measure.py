"""Measure full native archive commands, including SQLite, process startup and disk I/O."""

from argparse import ArgumentParser
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from buffers import METER, TOTALS, meter
from byte_stream import metered
from history_scan import ROOT, compiler, cpu_name, digest, emitted, schedule, summary
from inbox_oracle import database, generate, inspect_db, preflight
from process_sample import sample
from run_benchmarks import _find_rustc


HERE = ROOT / 'benchmarks'
APP = ROOT / 'examples/inbox'
PEER = HERE / 'inbox'
PROBE = PEER / 'version.sak'
PREVIOUS = 'Sakust 9748bcf'
COMPAT = 'Sakust compat'
REVISION = '9748bcf1363d5fa5ba6336c299f254d87b2f60ff'
PREVIOUS_APP = 'f3a58b8653b25ccf28c7a3b0bf7b9f7beae50b5491523ce4d1654d43364bb0ed'
PREVIOUS_C = '19330b9707a199fafcb8eaa083397b20828c16eca988148afe59279097d19149'
COMPAT_C = '31053014ff42e9c028aa9892c7199f0f71d7b02ec2cbd24400099c7bc3f820ac'
REQUIRED = ('Sakust', 'Rust release')
CASES = ('backup', 'restore', 'replay')
FILES = (METER, TOTALS, Path(__file__).resolve(), PROBE,
         *(PEER / p for p in ('Cargo.toml', 'Cargo.lock', 'src/main.rs', 'src/telegram.rs')),
         *(HERE / p for p in ('inbox_oracle.py', 'inbox_import.py', 'history_scan.py', 'process_sample.py',
                               'process_sample.c', 'byte_stream.py', 'buffers.py', 'run_benchmarks.py')))


def fingerprint(path):
    return sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def app_hash(path):
    paths = [path / 'sakust.toml', *(path / 'src').glob('*.sak')]
    files = {p.relative_to(path).as_posix(): fingerprint(p) for p in paths}
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def sources():
    return {p.relative_to(ROOT).as_posix(): fingerprint(p) for p in FILES}


def options(name, system):
    if name in ('Rust release', 'Rust slice'):
        return ['--release', '--offline', '--locked']
    if system == 'win32':
        flags = ['/std:c11', '/W4', '/MT', '/O2', '/GL', '/utf-8', 'bcrypt.lib', 'winsqlite3.lib', 'ws2_32.lib']
        if name != PREVIOUS:
            flags.extend(['delayimp.lib', '/link', '/DELAYLOAD:WS2_32.dll'])
        return flags
    return ['-pthread', '-std=c11', '-O2', '-lsqlite3', '-lm']


def require(test, why):
    if not test:
        raise ValueError(why)


def build_rust(folder, env):
    rustc, version = _find_rustc()
    env = dict(env, PATH=str(rustc.parent) + os.pathsep + env['PATH'])
    cargo = shutil.which('cargo', path=env['PATH'])
    if os.name == 'nt':
        # Link to the system winsqlite3.dll just like std.sqlite. The import
        # library's filename is the only difference required by libsqlite3-sys.
        sdk = folder / 'sdk'
        sdk.mkdir()
        lib = next(Path(p) / 'winsqlite3.lib' for p in env['LIB'].split(';') if (Path(p) / 'winsqlite3.lib').is_file())
        shutil.copyfile(lib, sdk / 'sqlite3.lib')
        env.update(SQLITE3_LIB_DIR=str(sdk), SQLITE3_STATIC='0')
    flags = options('Rust release', sys.platform)
    subprocess.run([cargo, 'build', *flags, '--target-dir', folder], cwd=PEER, env=env, check=True, timeout=300)
    exe = folder / 'release' / ('inbox-archive.exe' if os.name == 'nt' else 'inbox-archive')
    if os.name == 'nt':
        require(b'winsqlite3.dll' in exe.read_bytes().lower(), 'Rust must use system SQLite')
    return exe, version


def prepare(folder, baseline):
    cc, env, version = compiler()
    old = baseline.resolve(strict=True) if baseline else None
    programs = {'Sakust': (ROOT, APP)}
    if old:
        project = old / 'examples/inbox'
        require(app_hash(project) == PREVIOUS_APP, 'expected the 9748bcf Inbox sources')
        programs.update({COMPAT: (ROOT, project), PREVIOUS: (old, project)})
    rust, rust_version = build_rust(folder, env)
    sqlite = subprocess.check_output([rust, '--sqlite-version'], timeout=20).decode().strip()
    commands, counters, builds = {}, {}, {}
    for index, name in enumerate((*REQUIRED, *((COMPAT, PREVIOUS) if old else ()))):
        flags = options(name, sys.platform)
        if name == 'Rust release':
            exe = rust
            build = dict(version=rust_version, profile='release', lto='fat', codegen_units=1)
        else:
            compiler_dir, app = programs[name]
            path = folder / f'inbox{index}.c'
            key = emitted(compiler_dir, path, app)
            if name != 'Sakust':
                require(key == (PREVIOUS_C if name == PREVIOUS else COMPAT_C), (name, 'unexpected C', key))
            if name != COMPAT:
                probe = folder / f'sqlite{index}.exe'
                subprocess.run([sys.executable, '-B', '-m', 'sakust', 'build', PROBE, '-o', probe],
                               cwd=compiler_dir, check=True, timeout=180)
                source_id = subprocess.check_output([probe], timeout=20).decode().strip()
                require(source_id == sqlite, (name, source_id, sqlite))
            instrumented = folder / f'heap{index}.c'
            instrumented.write_text(metered(path.read_text('ascii')), 'ascii', newline='\n')
            for source in (path, instrumented):
                binary = source.with_suffix('.exe')
                cmd = ([cc, '/nologo', source, '/Fe:' + str(binary), *flags] if os.name == 'nt' else
                       [cc, source, *flags, '-o', binary])
                proc = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, timeout=180)
                if proc.returncode:
                    raise RuntimeError((proc.returncode, proc.stdout[-3000:], proc.stderr[-3000:]))
            exe = path.with_suffix('.exe')
            counters[name] = instrumented.with_suffix('.exe')
            build = dict(version=version, emitted_c_sha256=key, app_sha256=app_hash(app),
                         metered_c_sha256=digest(instrumented), metered_executable_sha256=digest(counters[name]))
        preflight(exe, folder, atomic_schema=name in REQUIRED)
        commands[name] = exe
        builds[name] = dict(**build, flags=flags, sqlite=sqlite, cache_kib=None if name in (COMPAT, PREVIOUS) else 256,
                            executable_sha256=digest(exe), executable_bytes=exe.stat().st_size)
    return commands, counters, builds


def metadata(info, key):
    output = info['sha256' if key == 'backup' else 'logical_db_sha256']
    return dict(**info, output_sha256=output)


def execute(exe, key, folder, info, per_chat, chats, source_hash, instrumented=False):
    source, archive = folder / 'input.db', folder / 'input.jsonl'
    with TemporaryDirectory(dir=folder) as tmp:
        fresh = Path(tmp) / 'restored.db'
        backup = Path(tmp) / 'backup.jsonl'
        args = {'backup': (source, 'export', backup), 'restore': (fresh, 'import', archive),
                'replay': (source, 'import', archive)}[key]
        command = [exe, *args]
        expected = f"{info['records']} records\n".encode()
        result = (meter(command, expected, subprocess.DEVNULL) if instrumented else
                  asdict(sample(command, expected, timeout=180)))
        require(digest(archive) == info['sha256'] and digest(source) == source_hash, 'modified input')
        if key == 'backup':
            actual = digest(backup)
        elif key == 'restore':
            actual = inspect_db(fresh, per_chat, chats)
        else:
            # Its bytes match the already checked database. Also reject any
            # extra journal that could change the logical contents on reopen.
            actual = info['logical_db_sha256']
        require(not list(folder.glob('input.db-*')), 'unexpected journal')
        require(actual == info['output_sha256'], (key, exe, 'output'))
        return result


def positive(n):
    return type(n) is int and n > 0


def signature(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def verify_run(report, folder, schema, fingerprints, programs):
    """Check the native build and balanced run contract shared by both archive formats."""
    require(report['schema'] == schema and report['sources'] == fingerprints, 'schema or sources')
    system, builds = report['system'], report['builds']
    require(system in ('win32', 'linux') and positive(report['logical_cpus']) and report['cpu']
            and report['python'] and report['platform'] and report['python_sqlite'], 'host')
    names = list(builds)
    require(tuple(names) in programs, 'programs')
    require(report['baseline'] == (REVISION if PREVIOUS in names else None), 'baseline')
    require(positive(report['cycles']), 'cycles')
    runs = 2 * len(names) * report['cycles']
    require(positive(report['runs']) and report['runs'] == runs and len(report['order']) == runs
            and report['order'] == schedule(names, runs)
            and report['warmups'] == schedule(names, 2), 'order')
    path = folder / 'current.c'
    current = emitted(ROOT, path, APP)
    sqlite = builds['Sakust']['sqlite']
    require(re.fullmatch(r'\d+\.\d+\.\d+\S* \d{4}-\d\d-\d\d \d\d:\d\d:\d\d \S+', sqlite), 'SQLite source ID')
    for name, build in builds.items():
        require(positive(build['executable_bytes']) and signature(build['executable_sha256']) and build['version']
                and build['flags'] == options(name, system) and build['sqlite'] == sqlite, (name, 'build'))
        require(build['cache_kib'] == (None if name in (COMPAT, PREVIOUS) else 256), (name, 'cache'))
        if name in ('Rust release', 'Rust slice'):
            require(build['profile'] == 'release' and build['lto'] == 'fat' and build['codegen_units'] == 1, 'Rust profile')
            continue
        reference = {'Sakust': current, COMPAT: COMPAT_C, PREVIOUS: PREVIOUS_C}[name]
        require(build['emitted_c_sha256'] == reference and build['version'] == builds['Sakust']['version']
                and build['app_sha256'] == (app_hash(APP) if name == 'Sakust' else PREVIOUS_APP), (name, 'compiler'))
        require(signature(build['metered_c_sha256']) and signature(build['metered_executable_sha256']), (name, 'meter'))
        if name == 'Sakust':
            expected = sha256(metered(path.read_text('ascii')).encode('ascii')).hexdigest()
            require(build['metered_c_sha256'] == expected, 'instrumentation')
    per_chat, chats = report['per_chat'], report['chats']
    require(positive(per_chat) and positive(chats) and per_chat * chats <= 1_000_000, 'row counts')
    require(signature(report['source_db_sha256']) and positive(report['source_db_bytes']), 'physical database')
    return per_chat, chats


def verify_samples(report, expected):
    names, runs, system = list(report['builds']), report['runs'], report['system']
    require(list(report['cases']) == list(expected), 'operations')
    for key, case in report['cases'].items():
        want = expected[key]
        require(case['input'] == want and list(case['results']) == names, (key, 'reference input or results'))
        for name, result in case['results'].items():
            samples = result['samples']
            require(len(samples) == runs, (name, key, 'count'))
            for i, row in enumerate(samples):
                require(type(row['round']) is int and type(row['slot']) is int
                        and row['round'] == i and row['slot'] == report['order'][i].index(name)
                        and row['output_sha256'] == want['output_sha256'], (name, key, 'observation'))
                require(positive(row['wall_ns']) and type(row['cpu_ns']) is int and row['cpu_ns'] >= 0, 'time')
                peak, commit = row['peak_rss_bytes'], row['peak_commit_bytes']
                require(positive(peak) and (positive(commit) if system == 'win32' else commit is None), 'memory')
            require(result['summary'] == summary(samples, want['rows']), (name, key, 'statistics'))
            if name in ('Rust release', 'Rust slice'):
                require('heap' not in result, 'unexpected Sakust instrumentation')
                continue
            heap = result['heap']
            require(all(positive(heap[k]) for k in ('calls', 'peak_bytes', 'requested_bytes'))
                    and type(heap['live_bytes']) is int and heap['live_bytes'] == 0
                    and max(heap['calls'], heap['peak_bytes']) <= heap['requested_bytes'], (key, name, 'heap'))


def verify(report, folder):
    per_chat, chats = verify_run(report, folder, 'inbox/1', sources(), (REQUIRED, REQUIRED + (COMPAT, PREVIOUS)))
    info = generate(folder / 'reference.jsonl', per_chat, chats)
    verify_samples(report, {key: metadata(info, key) for key in CASES})
    print('PASS Inbox sources, SQLite builds, reference archive, database rows, order, samples and statistics')


def measure(folder, args):
    commands, counters, builds = prepare(folder, args.baseline)
    names = list(builds)
    runs = 2 * len(names) * args.cycles
    order, warmups = schedule(names, runs), schedule(names, 2)
    per_chat, chats = args.per_chat, args.chats
    db = folder / 'input.db'
    info = generate(folder / 'input.jsonl', per_chat, chats)
    database(db, per_chat, chats)
    require(inspect_db(db, per_chat, chats) == info['logical_db_sha256'], 'source DB')
    source_hash = digest(db)
    report = dict(schema='inbox/1', system=sys.platform, platform=platform.platform(), cpu=cpu_name(),
                  logical_cpus=os.cpu_count(), python=platform.python_version(), python_sqlite=sqlite3.sqlite_version,
                  generated_at_utc=datetime.now(timezone.utc).isoformat(), sources=sources(),
                  baseline=REVISION if args.baseline else None, source_db_sha256=source_hash,
                  source_db_bytes=db.stat().st_size, per_chat=per_chat, chats=chats,
                  builds=builds, cycles=args.cycles, runs=runs, warmups=warmups, order=order, cases={})
    for key in CASES:
        expected = metadata(info, key)
        results = {name: dict(samples=[]) for name in names}
        params = key, folder, expected, per_chat, chats, source_hash
        for i, sequence in enumerate(warmups + order, -len(warmups)):
            for pos, name in enumerate(sequence):
                run = execute(commands[name], *params)
                if i >= 0:
                    results[name]['samples'].append(dict(round=i, slot=pos,
                                                        output_sha256=expected['output_sha256'], **run))
        require(inspect_db(db, per_chat, chats) == info['logical_db_sha256'], 'source database after measurement')
        for name, result in results.items():
            result['summary'] = summary(result['samples'], info['rows'])
            if name in counters:
                result['heap'] = execute(counters[name], *params, instrumented=True)
            print(key, name, result['summary'], result.get('heap', ''), flush=True)
        report['cases'][key] = dict(input=expected, results=results)
    verify(report, folder)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', 'utf-8', newline='\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group(required=True)
    dest.add_argument('--output', type=Path)
    dest.add_argument('--verify', type=Path)
    parser.add_argument('--cycles', type=int, default=3)
    parser.add_argument('--per-chat', type=int, default=5000)
    parser.add_argument('--chats', type=int, default=6)
    parser.add_argument('--baseline', type=Path, help='compiler and complete Inbox app at 9748bcf')
    args = parser.parse_args()
    if min(args.cycles, args.per_chat, args.chats) < 1 or args.per_chat * args.chats > 1_000_000:
        parser.error('expected positive cycles, per-chat count and chats, with at most 1000000 messages')
    with TemporaryDirectory(prefix='inbox-measure-') as temp:
        folder = Path(temp).resolve()
        if args.verify:
            verify(json.loads(args.verify.read_bytes()), folder)
        else:
            measure(folder, args)
