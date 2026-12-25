"""Build the offline Windows x64 kit from a clean commit or compare its downloaded copy."""

import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv
from zipfile import ZIP_DEFLATED, ZipFile

from check_course import (ROOT, audit_lesson, check, check_audit_summary, check_payouts, check_rewrite, check_settlement,
                          check_sort_csv, check_latency, check_selection, check_report_path, examples, require)
from check_windows_cli import smoke as smoke_cli
from windows_cli import extract_cli, local_files as local_cli_files


PROGRAMS = {
    'jsonl_dir': 'jsonl_dir.sak', 'word_count': 'word_count.sak',
    'csv_totals': 'csv_totals.sak', 'csv_to_jsonl': 'csv_to_jsonl.sak', 'json_get': 'json_get.sak',
    'csv_totals_db': 'csv_totals_db.sak', 'stock_diff': 'stock_diff.sak',
    'replace_file': 'replace_file.sak', 'settle_csv': 'settle_csv.sak', 'reconcile_csv': 'reconcile_csv.sak',
    'sort_csv': 'sort_csv.sak', 'latency_report': 'latency_report.sak',
    'select_csv': 'select_csv.sak', 'order_release': 'order_release', 'audit_summary': 'audit_summary.sak',
    'report_path': 'report_path.sak', 'profile_patch': 'profile_patch.sak',
    'till': 'outbox', 'ledger': 'ledger', 'import': 'ledger_db', 'api': 'inventory_api',
}
PACKAGES = ('series', 'metrics', 'ledger', 'ledger_db', 'inventory_api', 'outbox', 'order_release')


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, timeout=60)


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file())


def manifest(root):
    return ''.join(f'{sha256((root / name).read_bytes()).hexdigest()}  {name}\n'
                   for name in files(root) if name != 'SHA256SUMS').encode()


def compare(original, restored):
    names = files(original)
    require((original / 'SHA256SUMS').read_bytes() == manifest(original), 'invalid original manifest')
    require(files(restored) == names, 'missing or extra files after transfer')
    for name in names:
        require((original / name).read_bytes() == (restored / name).read_bytes(), f'changed file: {name}')
    print('PASS SHA256SUMS and byte comparison:', len(names), 'files')


def smoke(kit):
    # The unpacked copy is disposable. Run only after comparing every byte.
    bin_dir = kit / 'bin'
    data = kit / 'src/examples'
    (bin_dir / 'слова.txt').write_bytes('чай coffee чай'.encode())
    check(bin_dir / 'word_count.exe', 'kit tokens', 'чай\t2\ncoffee\t1\n'.encode(), args=['слова.txt'])
    check(bin_dir / 'csv_totals.exe', 'kit CSV', b'group,amount\n"a,b",3\n', b'group,amount\n"a,b",5\n"a,b",-2')
    totals = bin_dir / 'totals.csv'
    grouped = bin_dir / 'csv_totals_db.exe'
    check(grouped, 'kit SQLite CSV', b'', b'group,amount\n007,4\n7,1\n007,-2', ['-', totals])
    check(grouped, 'kit SQLite overflow', b'', b'group,amount\nx,-9223372036854775808\nx,-1',
          ['-', totals], 1, 'record 3: integer overflow')
    require(totals.read_bytes() == b'group,amount\n007,2\n7,1\n', 'overflow replaced the report')
    check(bin_dir / 'json_get.exe', 'kit JSON', b'1.50\n', b'{"a/b":[1.50]}', ['/a~1b/0'])
    report = bin_dir / 'values.ndjson'
    args = [data / 'metrics', report, '/value']
    check(bin_dir / 'jsonl_dir.exe', 'kit batch', b'', args=args)
    environment_report = bin_dir / 'scheduled.ndjson'
    scheduled_names = {'SAKUST_JSONL_INPUT', 'SAKUST_JSONL_OUTPUT', 'SAKUST_JSONL_POINTER'}
    scheduled = {key: value for key, value in os.environ.items() if key.upper() not in scheduled_names}
    scheduled.update(SAKUST_JSONL_INPUT=str(data / 'metrics'), SAKUST_JSONL_OUTPUT=str(environment_report),
                     SAKUST_JSONL_POINTER='/value')
    check(bin_dir / 'jsonl_dir.exe', 'kit scheduled batch', b'', args=['--env'], env=scheduled)
    require(environment_report.read_bytes() == b'13.25\n-2\n8.75\n', 'scheduled environment changed the report')
    (data / 'metrics/ёж.jsonl').write_bytes(b'{"value":3}\n{}\n')
    check(bin_dir / 'jsonl_dir.exe', 'kit failure', b'', args=args, code=1, error='"ёж.jsonl": line 2:')
    require(report.read_bytes() == b'13.25\n-2\n8.75\n', 'old report lost')
    converted = bin_dir / 'incoming'
    converted.mkdir()
    source = b'id,note\r\n007,"left\r\nright"\r\n008,null\r\n'
    args = ['-', converted / 'rows.jsonl']
    check(bin_dir / 'csv_to_jsonl.exe', 'kit convert', b'', source, args)
    check(bin_dir / 'csv_to_jsonl.exe', 'kit rollback', b'', source + b'009', args, 1, 'record 4:')
    check(bin_dir / 'jsonl_dir.exe', 'kit select', b'', args=[converted, report, '/id'])
    require(report.read_bytes() == b'"007"\n"008"\n', 'conversion changed identifiers')
    check(bin_dir / 'ledger.exe', 'kit ledger', (data / 'ledger/expected.jsonl').read_bytes(),
          (data / 'ledger/events.jsonl').read_bytes(), ['3'])
    old, new = data / 'ledger/expected.jsonl', data / 'stock/after.jsonl'
    check(bin_dir / 'stock_diff.exe', 'kit stock changes', (data / 'stock/changes.jsonl').read_bytes(), args=[old, new])
    check(bin_dir / 'stock_diff.exe', 'kit no changes', b'', args=[new, new])
    check(bin_dir / 'stock_diff.exe', 'kit missing snapshot', b'', args=['missing', new], code=1, error='could not open')
    check_rewrite(bin_dir / 'replace_file.exe')
    [case] = [e[3] for e in examples(kit / 'src/course/42-money.md') if 'settlement' in e[3]]
    check_settlement(bin_dir / 'settle_csv.exe', *case['files'], str(case['settlement']))
    [case] = [e[3] for e in examples(kit / 'src/course/43-reconcile.md') if 'payouts' in e[3]]
    check_payouts(bin_dir / 'settle_csv.exe', bin_dir / 'reconcile_csv.exe', case)
    [case] = [e[3] for e in examples(kit / 'src/course/44-sort-csv.md') if 'sort_csv' in e[3]]
    check_sort_csv(bin_dir / 'sort_csv.exe', bin_dir / 'reconcile_csv.exe', case)
    [case] = [e[3] for e in examples(kit / 'src/course/45-arrays.md') if 'latency' in e[3]]
    check_latency(bin_dir / 'latency_report.exe', case)
    [case] = [e[3] for e in examples(kit / 'src/course/47-selection.md') if 'selection' in e[3]]
    check_selection(bin_dir / 'select_csv.exe', case, release=bin_dir / 'order_release.exe')
    [(name, _, expected, options)] = [e for e in examples(kit / 'src/course/32-propagation.md') if 'audit' in e[3]]
    audit_lesson(bin_dir / 'lost.exe', name, expected, options['audit'], prebuilt=True)
    check_audit_summary(bin_dir / 'audit_summary.exe', options['audit'])
    check_report_path(bin_dir / 'report_path.exe')
    patch = bin_dir / 'profile_patch.exe'
    check(patch, 'kit omitted field', b'{"action":"keep"}\n', b'{}')
    check(patch, 'kit clear profile', b'{"action":"clear_profile"}\n', b'{"profile":null}')
    check(patch, 'kit clear nickname', b'{"action":"clear_nickname"}\n', b'{"profile":{"nickname":null}}')
    check(patch, 'kit set nickname', b'{"action":"set_nickname","value":"Tea"}\n', b'{"profile":{"nickname":"Tea"}}')
    check(patch, 'kit invalid nickname', b'', b'{"profile":{"nickname":7}}', code=1,
          error='field "nickname": expected string, got number')
    print('PASS', len(PROGRAMS) + 1, 'unpacked Windows programs including checked order publication')


def compile_kit(kit, env_dir, wheel, vsix, solutions):
    src = kit / 'src'
    install = kit / 'install'
    for folder in ('bin', 'install', 'packages', 'solutions'):
        (kit / folder).mkdir()
    for path in solutions.glob('*.sak'):
        shutil.copyfile(path, kit / 'solutions' / path.name)
    with ZipFile(wheel) as archive:
        for name in files(src / 'sakust'):
            if name.endswith(('.sak', '.h', '.py')):
                require(archive.read('sakust/' + name) == (src / 'sakust' / name).read_bytes(), name)
    with ZipFile(vsix) as archive:
        for name in ('extension.js', 'package.json', 'language-configuration.json', 'sakust.tmLanguage.json', 'icon.png'):
            require(archive.read('extension/' + name) == (src / 'editors/vscode' / name).read_bytes(), name)
    for path in (wheel, vsix):
        shutil.copyfile(path, install / path.name)
    subprocess.run(['node', ROOT / 'tools/book/build.mjs', kit], cwd=kit, check=True, timeout=60)
    venv.create(env_dir, with_pip=True)
    python = env_dir / 'Scripts/python.exe'

    def run(*args):
        subprocess.run([python, '-I', '-X', 'utf8', '-m', *args], cwd=kit, check=True, timeout=120)

    run('pip', '--isolated', 'install', '--no-index', '--no-deps', install / wheel.name)
    for name, project in PROGRAMS.items():
        run('sakust', 'build', src / 'examples' / project, '-o', kit / 'bin' / (name + '.exe'))
    run('sakust', 'build', kit / 'solutions/32-propagation-5.sak', '-o', kit / 'bin/lost.exe')
    for program in (kit / 'bin').glob('*.exe'):
        data = program.read_bytes()
        for encoding in ('utf-8', 'utf-16-le'):
            require(kit.parent.name.encode(encoding) not in data, f'build path embedded in {program.name}')
    for project in PACKAGES:
        package = kit / 'packages' / (project + '.sakpkg')
        run('sakust', 'pack', src / 'examples' / project, '-o', package)
        run('sakust', 'inspect', package, '--sha256', sha256(package.read_bytes()).hexdigest())


def build(dest, wheel, vsix, solutions, academy=None, cli=None):
    require(os.name == 'nt', 'build on Windows x64 with the MSVC x64 tools')
    archive = dest.with_name(dest.name + '.zip')
    require(not dest.exists() and not archive.exists(), 'use a new destination')
    ref = git('rev-parse', 'HEAD').decode().strip()
    require(not git('status', '--porcelain', '--untracked-files=no'), 'commit tracked changes first')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='kit-') as stage:
        work = Path(stage)
        kit = work / 'kit'
        with ZipFile(BytesIO(git('archive', '--format=zip', ref))) as tree:
            tree.extractall(kit / 'src')
        (kit / 'COMMIT').write_bytes((ref + '\n').encode())
        shutil.copyfile(kit / 'src/tools/book/START.ru.txt', kit / 'START.ru.txt')
        if cli is not None:
            expected, version = local_cli_files(wheel, work)
            extract_cli(cli, kit / 'cli', expected)
        if academy is not None:
            subprocess.run([sys.executable, ROOT / 'site/package.py', academy, solutions,
                            kit / 'academy', '--directory'], cwd=ROOT, check=True, timeout=60)
        compile_kit(kit, work / 'env', wheel, vsix, solutions)
        (kit / 'SHA256SUMS').write_bytes(manifest(kit))
        zipped = work / 'kit.zip'
        with ZipFile(zipped, 'x', compression=ZIP_DEFLATED) as output:
            for name in files(kit):
                output.write(kit / name, name)
        with tempfile.TemporaryDirectory(prefix='sakust kit ') as tmp:
            with ZipFile(zipped) as saved:
                saved.extractall(tmp)
            compare(kit, Path(tmp))
            if cli is not None:
                smoke_cli(Path(tmp) / 'cli', version, native=True)
            smoke(Path(tmp))
        kit.rename(dest)
        zipped.rename(archive)
    print('PASS', ref, archive, archive.stat().st_size, 'bytes, sha256', sha256(archive.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='command', required=True)
    make = actions.add_parser('build')
    make.add_argument('destination', type=Path)
    make.add_argument('wheel', type=Path)
    make.add_argument('vsix', type=Path)
    make.add_argument('solutions', type=Path, help='output of check_course.py --export')
    make.add_argument('--academy', type=Path, help='include the interactive site built by site/build.mjs')
    make.add_argument('--cli', type=Path, help='include the portable ZIP built by tools/windows_cli.py')
    verify = actions.add_parser('compare')
    verify.add_argument('original', type=Path)
    verify.add_argument('download', type=Path)
    args = parser.parse_args()
    if args.command == 'build':
        build(args.destination.resolve(), args.wheel.resolve(), args.vsix.resolve(), args.solutions.resolve(),
              args.academy.resolve(strict=True) if args.academy else None,
              args.cli.resolve(strict=True) if args.cli else None)
    else:
        compare(args.original.resolve(), args.download.resolve())
