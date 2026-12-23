"""Reproducible offline source bundles. Restore only validated module names."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import stat
import struct
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .compiler import Compilation, check_package_sources
from .project import Project, ProjectError, module_identifier, package_name, package_version


INDEX = 'sakust.json'
MAX_BYTES = 64 * 1024 * 1024
MAX_INDEX = 1024 * 1024
MAX_PACKAGES = 128
MAX_SOURCES = 4096
DEVICE = re.compile(r'con|prn|aux|nul|(?:com|lpt)[0-9]', re.I)
ZIP_END = struct.Struct('<4s4H2IH')


def _require(ok, message):
    if not ok:
        raise ProjectError(f'sakpkg: {message}')


def _json(index) -> bytes:
    return (json.dumps(index, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


def portable_name(name: str) -> bool:
    return len(name) <= 200 and module_identifier(name) and not DEVICE.fullmatch(name)


def _validate(index, path: Path) -> dict[str, str]:
    """Validate the complete graph before deriving any filesystem paths."""
    _require(isinstance(index, dict) and index.keys() == {'format', 'root', 'packages'}
             and type(index['format']) is int and index['format'] == 1, 'unsupported index format')
    root = package_name(index['root'], path)
    packages = index['packages']
    _require(isinstance(packages, dict) and root in packages and len(packages) <= MAX_PACKAGES,
             'missing root or too many packages')
    _require(len({name.lower() for name in packages}) == len(packages), 'package names differ only in case')
    files = {}
    for name, info in packages.items():
        _require(portable_name(package_name(name, path)), f'non-portable package name {name!r}')
        _require(isinstance(info, dict) and info.keys() == {'version', 'dependencies', 'sources'},
                 f'invalid package record for {name}')
        package_version(info['version'], path)
        deps = info['dependencies']
        _require(isinstance(deps, list) and len(deps) <= len(packages)
                 and all(isinstance(d, str) and d in packages for d in deps) and deps == sorted(set(deps)),
                 f'invalid dependencies of {name}')
        sources = info['sources']
        _require(isinstance(sources, dict) and ('lib.sak' in sources or (name == root and 'main.sak' in sources)),
                 f'missing entry point for {name}')
        _require(len(files) + len(sources) <= MAX_SOURCES, 'too many source files')
        spellings = {}
        for module, digest in sources.items():
            parts = module.removesuffix('.sak').split('/')
            _require(module.endswith('.sak') and len(module) <= 512 and all(map(portable_name, parts)),
                     f'non-portable module path {module!r}')
            # Account for case-insensitive directories as well as leaf names.
            prefix = ''
            for part in module.split('/'):
                prefix += '/' + part
                _require(spellings.setdefault(prefix.lower(), prefix) == prefix,
                         f'module paths differ only in case: {prefix}')
            _require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest), 'invalid source checksum')
            files[f'packages/{name}/src/{module}'] = digest

    visited, active = set(), set()

    def visit(name):
        _require(name not in active, f'dependency cycle at {name}')
        if name not in visited:
            active.add(name)
            for dep in packages[name]['dependencies']:
                visit(dep)
            active.remove(name)
            visited.add(name)

    visit(root)
    _require(visited == packages.keys(), 'unreachable package in index')
    return files


def _archive(project: Project) -> bytes:
    packages, files = {}, {}
    for name, pkg in project.packages.items():
        sources = {}
        for source, data in pkg.sources.items():
            module = source.relative_to(pkg.directory / 'src').as_posix()
            sources[module] = sha256(data).hexdigest()
            files[f'packages/{name}/src/{module}'] = data
        packages[name] = dict(version=pkg.version, dependencies=sorted(pkg.dependencies), sources=sources)
    index = dict(format=1, root=project.root.name, packages=packages)
    _validate(index, project.root.directory)
    files[INDEX] = _json(index)
    _require(len(files[INDEX]) <= MAX_INDEX, 'index exceeds 1 MiB')
    _require(sum(map(len, files.values())) <= MAX_BYTES, 'sources exceed 64 MiB')
    return _encode(files)


def _encode(files: dict[str, bytes]) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        for name, data in sorted(files.items()):
            # Stored entries, fixed DOS epoch and Unix mode: no dependence on
            # the local clock, zlib version, checkout path or file permissions.
            member = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(member, data)
    _require(stream.tell() <= MAX_BYTES, 'archive exceeds 64 MiB')
    return stream.getvalue()


def _check_directory(data: bytes) -> None:
    # Bound the central directory *before* ZipFile allocates one object per
    # entry. Format 1 has one disk, no ZIP64, no extra fields and no comment.
    _require(len(data) >= ZIP_END.size, 'truncated archive')
    magic, disk, start, count, total, size, offset, comment = ZIP_END.unpack_from(data, -ZIP_END.size)
    _require(magic == b'PK\x05\x06' and disk == start == comment == 0 and 1 <= count == total <= MAX_SOURCES + 1
             and size <= count * 800 and offset + size + ZIP_END.size == len(data), 'invalid archive directory')


def checked_archive(directory: Path) -> tuple[Compilation, bytes]:
    _require(directory.is_dir() or directory.name == 'sakust.toml', 'expected package directory or sakust.toml')
    compilation = check_package_sources(directory)
    return compilation, _archive(compilation.project)


def pack(directory: Path, output: Path | None) -> tuple[Path, str]:
    compilation, data = checked_archive(directory)
    root = compilation.project.root
    if output is None:
        output = root.directory / 'build' / f'{root.name}-{root.version}.sakpkg'
    _require(output.suffix == '.sakpkg' and not output.is_symlink(), 'output must be a regular .sakpkg file')
    output = compilation.output_path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        draft = Path(temp) / 'bundle'
        draft.write_bytes(data)
        draft.replace(output)
    return output, sha256(data).hexdigest()


@dataclass(frozen=True)
class Bundle:
    root: str
    packages: dict
    digest: str
    files: dict[str, bytes]

    @classmethod
    def read(cls, path: Path, expected: str | None = None) -> Bundle:
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        return cls.from_bytes(data, path, expected)

    @classmethod
    def from_bytes(cls, data: bytes, path: Path, expected: str | None = None) -> Bundle:
        _require(len(data) <= MAX_BYTES, 'archive exceeds 64 MiB')
        digest = sha256(data).hexdigest()
        _require(expected is None or digest == expected.lower(), f'SHA-256 mismatch; got {digest}')
        _check_directory(data)
        try:
            with ZipFile(BytesIO(data)) as archive:
                members = archive.infolist()
                _require(len(members) <= MAX_SOURCES + 1 and INDEX in archive.namelist(), 'invalid file list')
                for entry in members:
                    _require(entry.compress_type == ZIP_STORED and entry.compress_size == entry.file_size
                             and entry.orig_filename == entry.filename and entry.flag_bits == 0
                             and stat.S_ISREG(entry.external_attr >> 16), 'expected stored regular files')
                _require(sum(m.file_size for m in members) <= MAX_BYTES, 'sources exceed 64 MiB')
                _require(archive.getinfo(INDEX).file_size <= MAX_INDEX, 'index exceeds 1 MiB')
                raw = archive.read(INDEX)
                index = json.loads(raw.decode('ascii'))
                _require(raw == _json(index), 'noncanonical or duplicate index keys')
                checksums = _validate(index, path)
                _require(sorted(archive.namelist()) == sorted([INDEX, *checksums]), 'unexpected or duplicate files')
                files = {}
                for name, checksum in checksums.items():
                    contents = archive.read(name)
                    _require(sha256(contents).hexdigest() == checksum, f'checksum mismatch: {name}')
                    files[name] = contents
        except (BadZipFile, ValueError, EOFError, NotImplementedError, RecursionError, struct.error) as error:
            raise ProjectError(f'{path}: invalid bundle or checksum: {error}') from error
        _require(_encode({INDEX: raw, **files}) == data, 'noncanonical archive')
        return cls(index['root'], index['packages'], digest, files)

    def report(self) -> dict:
        return dict(format=1, root=self.root, packages=self.packages, sha256=self.digest)

    def _manifest(self, name: str) -> bytes:
        info = self.packages[name]
        lines = ['[package]', f'name = "{name}"', f'version = "{info["version"]}"', '', '[dependencies]']
        prefix = 'vendor' if name == self.root else '..'
        for dep in info['dependencies']:
            version = self.packages[dep]['version']
            lines.append(f'{dep} = {{ path = "{prefix}/{dep}", version = "{version}" }}')
        return ('\n'.join(lines) + '\n').encode('ascii')

    def restore(self, destination: Path) -> None:
        def require_new():
            _require(not destination.exists() and not destination.is_symlink(), f'{destination} already exists')

        require_new()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            root = Path(temp) / 'project'
            folders = {name: root if name == self.root else root / 'vendor' / name for name in self.packages}
            for name, folder in folders.items():
                folder.mkdir(parents=True, exist_ok=True)
                (folder / 'sakust.toml').write_bytes(self._manifest(name))
                for module in self.packages[name]['sources']:
                    source = folder / 'src' / module
                    source.parent.mkdir(parents=True, exist_ok=True)
                    with source.open('xb') as target:
                        target.write(self.files[f'packages/{name}/src/{module}'])
            # Rewritten relative paths change the manifest digests. Make each
            # package independently checkable, including dependencies in LSP.
            for folder in folders.values():
                Project(folder).write_lock()
            check_package_sources(root)
            require_new()
            root.rename(destination)
