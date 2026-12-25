"""Prepare GitHub release files from one tested Windows build, without network access."""

import argparse
from hashlib import file_digest
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust import __version__

PREFIX = 'sakust-' + __version__
WHEEL = PREFIX + '-py3-none-any.whl'
VSIX = PREFIX + '.vsix'
CLI = PREFIX + '-cli-windows-x64.zip'
KIT = PREFIX + '-windows-x64.zip'
COURSE = PREFIX + '-academy.zip'
SOURCE = PREFIX + '-source.zip'
BENCHMARKS = (PREFIX + '-benchmarks.json', PREFIX + '-words.json')


def inventory(archive, prefix=''):
    items = {}
    for item in archive.infolist():
        if item.is_dir() or not item.filename.startswith(prefix):
            continue
        name = item.filename[len(prefix):]
        if name in items:
            raise ValueError('Duplicate archive member: ' + item.filename)
        with archive.open(item) as stream:
            items[name] = file_digest(stream, 'sha256').hexdigest()
    if not items:
        raise ValueError('Missing files in ' + archive.filename + '/' + prefix)
    return items


def manifest(items):
    return ''.join(f'{items[key]}  {key}\n' for key in sorted(items)).encode()


def verify(folder, commit):
    with ZipFile(folder / KIT) as kit:
        if kit.read('COMMIT') != (commit + '\n').encode():
            raise ValueError('Kit and release commit disagree')
        entries = inventory(kit)
        del entries['SHA256SUMS']
        if manifest(entries) != kit.read('SHA256SUMS'):
            raise ValueError('Kit manifest and files disagree')
        for name in (WHEEL, VSIX):
            if kit.read('install/' + name) != (folder / name).read_bytes():
                raise ValueError('Kit installer differs: ' + name)
        for name in BENCHMARKS:
            if kit.read('src/benchmarks/' + name) != (folder / name).read_bytes():
                raise ValueError('Kit benchmark differs: ' + name)
        for name, directory in ((COURSE, 'academy/'), (CLI, 'cli/'), (SOURCE, 'src/')):
            expected = {key[len(directory):]: value for key, value in entries.items() if key.startswith(directory)}
            with ZipFile(folder / name) as archive:
                prefix = PREFIX + '/' if name == SOURCE else ''
                actual = inventory(archive, prefix)
                if actual != expected or any(not k.startswith(prefix) for k in archive.namelist()):
                    raise ValueError('Kit and standalone archive disagree: ' + name)
    print('PASS kit manifest, commit, installers, benchmarks, course, CLI and source archive')


def prepare(dist, vsix, output, tag):
    if tag != 'v' + __version__:
        raise ValueError('Release tag must match v' + __version__)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staged = Path(scratch) / 'publish'
        staged.mkdir()
        count = assemble(dist, vsix, staged, commit)
        staged.rename(output)
    print('PASS', tag, commit, count, 'release assets and SHA256SUMS')


def assemble(dist, vsix, output, commit):
    inputs = {KIT: dist / 'windows-x64.zip', COURSE: dist / 'sakust-academy.zip',
              WHEEL: dist / WHEEL, VSIX: vsix, CLI: dist / CLI}
    inputs.update({name: ROOT / 'benchmarks' / name for name in BENCHMARKS})
    for name, path in inputs.items():
        shutil.copyfile(path, output / name)
    subprocess.run(['git', 'archive', '--format=zip', '--prefix=' + PREFIX + '/',
                    '--output=' + str(output.resolve() / SOURCE), commit], cwd=ROOT, check=True)
    verify(output, commit)
    files = {}
    for path in output.iterdir():
        with path.open('rb') as stream:
            files[path.name] = file_digest(stream, 'sha256').hexdigest()
    (output / 'SHA256SUMS').write_bytes(manifest(files))
    return len(files)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path)
    parser.add_argument('vsix', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tag', required=True)
    args = parser.parse_args()
    prepare(args.dist, args.vsix, args.output, args.tag)
