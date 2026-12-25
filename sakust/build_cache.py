"""Opt-in local reuse of executables built from Sakust's generated translation unit."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from . import __version__


_LIMIT = 64 * 1024 * 1024
_ENV = ('PATH', 'INCLUDE', 'LIB', 'LIBPATH', 'CL', '_CL_', 'LINK', '_LINK_', 'CC', 'CPATH',
        'C_INCLUDE_PATH', 'LIBRARY_PATH', 'GCC_EXEC_PREFIX', 'COMPILER_PATH', 'SDKROOT', 'SOURCE_DATE_EPOCH')


def _key(c_file: Path, output: Path, command: list[str], env: Mapping[str, str]) -> bytes:
    # Neither the build's private temp directory nor -o affects Sakust semantics.
    paths = {str(c_file), str(output), f'/Fe:{output}', f'/Fo:{c_file.with_suffix(".obj")}'}
    options = [arg for arg in command if arg not in paths]
    compiler = Path(command[0]).resolve()
    linker = shutil.which('link.exe' if os.name == 'nt' else 'ld', path=env.get('PATH'))
    tools = [compiler]
    if linker:
        tools.append(Path(linker).resolve())
    if os.name == 'nt':
        tools.extend(compiler.with_name(name) for name in ('c1.dll', 'c2.dll') if compiler.with_name(name).is_file())
    stamps = []
    for tool in tools:
        stat = tool.stat()
        stamps.append((str(tool), stat.st_size, stat.st_mtime_ns))
    # Both Windows toolchain discovery paths explicitly request x64.
    arch = 'x64' if os.name == 'nt' else os.uname().machine
    identity = [1, __version__, sys.platform, arch, options, stamps, {k: env.get(k) for k in _ENV}]
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode('ascii'))
    digest.update(c_file.read_bytes())
    return digest.digest()


def _read(path: Path, key: bytes) -> bytes | None:
    try:
        if not path.is_file():
            return None
        with path.open('rb') as cache:
            size = os.fstat(cache.fileno()).st_size - 32
            if not 0 < size <= _LIMIT:
                return None
            digest = cache.read(32)
            data = cache.read(size)
    except OSError:
        return None
    if len(data) == size and hashlib.sha256(key + data).digest() == digest:
        return data
    return None


def _store(path: Path, key: bytes, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / 'entry'
            staged.write_bytes(hashlib.sha256(key + data).digest() + data)
            staged.replace(path)
    except OSError:
        # Optional cache failures must not invalidate an otherwise successful build.
        pass


def cached_build(directory: Path, c_file: Path, output: Path, command: list[str],
                 environment: dict[str, str] | None,
                 invoke: Callable[[list[str], dict[str, str] | None], None]) -> None:
    key = _key(c_file, output, command, environment if environment is not None else os.environ)
    entry = directory / (key.hex() + '.sakbuild')
    data = _read(entry, key)
    # Compile into private storage: reading the caller's -o file after linking can
    # race another build targeting the same path and poison the cache.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / ('app.exe' if os.name == 'nt' else 'app')
        if data is None:
            args = command.copy()
            if os.name == 'nt':
                args[args.index(f'/Fe:{output}')] = f'/Fe:{staged}'
            else:
                args[-1] = str(staged)
            invoke(args, environment)
            if staged.stat().st_size <= _LIMIT and not entry.absolute().is_relative_to(output):
                _store(entry, key, staged.read_bytes())
        else:
            with open(staged, 'xb', opener=lambda path, flags: os.open(path, flags, 0o777)) as exe:
                exe.write(data)
        staged.replace(output)
