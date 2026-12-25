"""Package a source-matched Sakust wheel and the pinned CPython runtime as a portable Windows x64 CLI."""

import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from .check_windows_cli import manifest, require, smoke
else:
    from check_windows_cli import manifest, require, smoke


ROOT = Path(__file__).resolve().parents[1]
# https://www.python.org/downloads/release/python-31411/ (Windows embeddable package, 64-bit)
PYTHON_ZIP = 'python-3.14.11-embed-amd64.zip'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
# sha256(manifest(runtime_files(official_zip))).hexdigest() verifies the unpacked
# runtime when assembling the full kit without retaining the original CPython ZIP.
RUNTIME_SHA256 = 'd27058283789a14030f471bdb8d630c43dc8d9368622296ae7916707cfcc3ec9'


def runtime_files(archive):
    data = archive.read_bytes()
    require(sha256(data).hexdigest() == PYTHON_SHA256, f'expected official {PYTHON_ZIP} with SHA-256 {PYTHON_SHA256}')
    # Only consult the archive after authenticating the entire input. Keep the stock
    # python314._pth (python314.zip and its own directory, no site-packages) and licenses.
    with ZipFile(BytesIO(data)) as z:
        return {'runtime/' + name: z.read(name) for name in z.namelist()
                if name not in ('python.exe', 'pythonw.exe', 'python.cat')}


def compiler_files(wheel):
    # Construct names from this source checkout. No archive-provided path is extracted.
    files = {p.relative_to(ROOT).as_posix(): p.read_bytes() for pattern in ('*.py', 'std/*.sak', 'runtime/*.h')
             for p in (ROOT / 'sakust').glob(pattern)}
    with ZipFile(wheel) as z:
        names = [name for name in z.namelist() if name.startswith('sakust/')]
        require(sorted(names) == sorted(files), 'wrong or duplicate Sakust wheel contents')
        for name, data in files.items():
            require(z.getinfo(name).file_size == len(data) and z.read(name) == data, f'wheel differs from source: {name}')
    return {'runtime/' + name: data for name, data in files.items()}


def launcher(work):
    from sakust.native import _compiler_environment

    env = _compiler_environment()
    for name in ('CL', '_CL_', 'LINK', '_LINK_'):
        env.pop(name, None)
    cl = shutil.which('cl.exe', path=env['PATH'])
    require(cl, 'MSVC x64 compiler not found')
    subprocess.run([cl, '/nologo', '/std:c11', '/W4', '/WX', '/O1', '/MT', '/utf-8', '/Brepro', '/guard:cf',
                    '/Fo:launcher.obj', '/Fe:sakust.exe', ROOT / 'tools/windows_cli.c', '/link', '/Brepro',
                    '/INCREMENTAL:NO', '/DYNAMICBASE', '/NXCOMPAT', '/guard:cf'], cwd=work, env=env, check=True, timeout=90)
    return (work / 'sakust.exe').read_bytes()


def local_files(wheel, work):
    files = compiler_files(wheel)
    sys.path.insert(0, str(ROOT))
    from sakust import __version__

    files['sakust.exe'] = launcher(work)
    files['START.ru.txt'] = (ROOT / 'tools/windows_cli_start.ru.txt').read_bytes()
    return files, __version__


def extract_cli(archive, root, expected):
    """Verify the whole CLI before writing anything or allowing its launcher to run."""
    with ZipFile(archive) as z:
        names = z.namelist()
        require(len(set(names)) == len(names), 'duplicate files in CLI archive')
        require(len(names) <= 256 and sum(info.file_size for info in z.infolist()) <= 64 * 1024 * 1024,
                'oversized CLI archive')
        runtime = {name: z.read(name) for name in names if re.fullmatch(r'runtime/[A-Za-z0-9_.-]+', name)}
        require(sha256(manifest(runtime)).hexdigest() == RUNTIME_SHA256, 'CLI runtime differs from ' + PYTHON_ZIP)
        files = {**runtime, **expected}
        files['SHA256SUMS'] = manifest(files)
        require(set(names) == set(files), 'missing or extra files in CLI archive')
        for name, data in files.items():
            if name not in runtime:
                require(z.read(name) == data, f'CLI differs from local build: {name}')
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def write_archive(output, files):
    """Fix order, timestamps and DOS attributes independently of the build host."""
    with ZipFile(output, 'x') as z:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 0x20
            z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def build(wheel, python_zip, dest):
    require(os.name == 'nt', 'build on Windows with MSVC x64')
    require(dest.suffix.lower() == '.zip' and not dest.exists(), 'choose a new .zip output')
    files = runtime_files(python_zip)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='cli-') as stage:
        work = Path(stage).resolve()
        expected, version = local_files(wheel, work)
        files.update(expected)
        files['SHA256SUMS'] = manifest(files)
        output = work / 'cli.zip'
        write_archive(output, files)
        with tempfile.TemporaryDirectory(prefix='Sakust переносной ') as tmp:
            root = Path(tmp)
            extract_cli(output, root, expected)
            smoke(root, version, native=True)
        # On Windows rename fails if another process created the destination meanwhile.
        output.rename(dest)
    print('PASS', dest, len(files), 'files,', dest.stat().st_size, 'bytes, sha256', sha256(dest.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path, help='Sakust wheel from this checkout')
    parser.add_argument('python_zip', type=Path, help=PYTHON_ZIP)
    parser.add_argument('-o', '--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.wheel, args.python_zip, args.output)
