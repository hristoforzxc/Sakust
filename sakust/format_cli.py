"""File selection and publication for sakust fmt."""

from pathlib import Path
import os
import stat
import sys
import tempfile

from .compiler import _decode_source
from .formatter import format_source
from .project import ProjectError


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def _source_paths(target):
    info = target.lstat()
    if _link(info):
        raise ProjectError(f'{target}: formatter does not follow links')
    if stat.S_ISDIR(info.st_mode) or target.name == 'sakust.toml':
        manifest = target / 'sakust.toml' if stat.S_ISDIR(info.st_mode) else target
        info = manifest.lstat()
        if not stat.S_ISREG(info.st_mode) or _link(info):
            raise ProjectError(f'{manifest}: expected a regular package manifest')
        src = manifest.parent / 'src'
        info = src.lstat()
        if not stat.S_ISDIR(info.st_mode) or _link(info):
            raise ProjectError(f'{src}: expected a package source directory')

        def failed(error):
            raise error

        paths = []
        for cwd, dirs, files in os.walk(src, onerror=failed):
            root = Path(cwd)
            dirs[:] = [name for name in dirs if not _link((root / name).lstat())]
            paths.extend(root / name for name in files if name.endswith('.sak'))
        return sorted(paths, key=lambda path: path.relative_to(src).as_posix())
    if target.suffix != '.sak':
        raise ProjectError(f'{target}: expected .sak, a package directory or sakust.toml')
    return [target]


def format_bytes(data: bytes, path: Path) -> bytes:
    """Format one UTF-8 file, preserving its BOM and consistent CRLF line endings."""
    src = _decode_source(path, data)
    try:
        formatted = format_source(src)
    except ValueError as error:
        raise ProjectError(f'{path}: {error}') from error
    remainder = data.replace(b'\r\n', b'')
    if b'\r\n' in data and b'\r' not in remainder and b'\n' not in remainder:
        formatted = formatted.replace('\n', '\r\n')
    return (b'\xef\xbb\xbf' if data.startswith(b'\xef\xbb\xbf') else b'') + formatted.encode()


def _unchanged(path, original, info):
    now = path.lstat()
    if (_link(now) or not stat.S_ISREG(now.st_mode) or now.st_nlink != 1 or
            not os.path.samestat(info, now) or path.read_bytes() != original):
        raise ProjectError(f'{path}: source changed during formatting')


def _replace(path, original, data, info):
    out = tempfile.NamedTemporaryFile(dir=path.parent, prefix='.sakust-fmt-', delete=False)
    pending = Path(out.name)
    try:
        with out:
            out.write(data)
        pending.chmod(stat.S_IMODE(info.st_mode))
        _unchanged(path, original, info)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def run_format(target, *, check, stdout):
    if target == '-':
        data = sys.stdin.buffer.read()
        formatted = format_bytes(data, Path('<stdin>'))
        if check:
            return int(data != formatted)
        sys.stdout.buffer.write(formatted)
        return 0

    entry = Path(target)
    paths = _source_paths(entry)
    if stdout and paths != [entry]:
        raise ProjectError('--stdout requires one .sak file or -')
    changes = []
    for path in paths:
        info = path.lstat()
        if _link(info) or not stat.S_ISREG(info.st_mode):
            raise ProjectError(f'{path}: expected a regular source file')
        data = path.read_bytes()
        formatted = format_bytes(data, path)
        if stdout:
            sys.stdout.buffer.write(formatted)
        elif formatted != data:
            if not check and (info.st_nlink != 1 or not info.st_mode & stat.S_IWUSR):
                raise ProjectError(f'{path}: cannot replace a hard-linked or read-only source')
            changes.append((path, data, formatted, info))
    if check:
        for path, *_ in changes:
            print(path)
        return int(bool(changes))
    for path, original, formatted, info in changes:
        _replace(path, original, formatted, info)
        print(path)
    return 0
