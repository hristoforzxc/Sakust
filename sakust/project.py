"""Offline Sakust packages: one name per source tree, exact local dependencies."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import tempfile
import tomllib

from .lexer import Lexer


class ProjectError(Exception):
    pass


def module_identifier(value) -> bool:
    return isinstance(value, str) and value.isascii() and value.isidentifier() and value not in Lexer._KEYWORDS


def package_name(value, path: Path) -> str:
    if not module_identifier(value) or value == 'std':
        raise ProjectError(f'{path}: invalid package name {value!r}; expected a non-reserved Sakust identifier')
    return value


def package_version(value, path: Path) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value):
        raise ProjectError(f'{path}: invalid version {value!r}; expected MAJOR.MINOR.PATCH')
    return value


def init_package(directory: Path, library: bool) -> Path:
    directory = directory.resolve()
    name = package_name(directory.name, directory)
    manifest = directory / 'sakust.toml'
    source = directory / 'src' / ('lib.sak' if library else 'main.sak')
    for path in (manifest, directory / 'sakust.lock', directory / 'src/lib.sak', directory / 'src/main.sak'):
        if path.exists() or path.is_symlink():
            raise ProjectError(f'{path} already exists')
    if source.parent.is_symlink():
        raise ProjectError(f'{source.parent} is a symbolic link')
    source.parent.mkdir(parents=True, exist_ok=True)
    body = ('pub func identity<T>(value: T) -> T {\n    return value;\n}\n' if library else
            f'func main() {{\n    print("Hello, {name}!");\n}}\n')
    with manifest.open('x', encoding='utf-8', newline='\n') as file:
        file.write(f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[dependencies]\n')
    try:
        with source.open('x', encoding='utf-8', newline='\n') as file:
            file.write(body)
    except OSError:
        manifest.unlink()
        raise
    return manifest


@dataclass(frozen=True)
class Package:
    directory: Path
    name: str
    version: str
    dependencies: dict[str, tuple[Path, str | None]]
    manifest: bytes
    sources: dict[Path, bytes]

    @classmethod
    def read(cls, directory: Path, *, source_paths: dict[str, Path] | None = None) -> Package:
        path = directory / 'sakust.toml'
        raw = path.read_bytes()
        try:
            doc = tomllib.loads(raw.decode('utf-8-sig'))
        except (UnicodeError, tomllib.TOMLDecodeError) as error:
            raise ProjectError(f'{path}: {error}') from error
        meta, deps = doc.get('package'), doc.get('dependencies', {})
        if (not isinstance(meta, dict) or set(meta) != {'name', 'version'} or not isinstance(deps, dict)
                or set(doc) - {'package', 'dependencies'}):
            raise ProjectError(f'{path}: expected [package] with name and version, and optional [dependencies]')
        name = package_name(meta['name'], path)
        version = package_version(meta['version'], path)
        dependencies = {}
        for dep, spec in deps.items():
            package_name(dep, path)
            if (not isinstance(spec, dict) or set(spec) - {'path', 'version'}
                    or not isinstance(spec.get('path'), str) or not spec['path'] or '\0' in spec['path']
                    or Path(spec['path']).anchor or '://' in spec['path']):
                raise ProjectError(f'{path}: dependency {dep!r} needs a relative local path')
            required = package_version(spec['version'], path) if 'version' in spec else None
            dependencies[dep] = ((directory / spec['path']).resolve(), required)

        # Compile exactly the bytes used to compute the lock, including submodules.
        sources = {}
        src = directory / 'src'
        for source in src.rglob('*.sak'):
            if source.is_file():
                resolved = source.resolve()
                if not resolved.is_relative_to(src):
                    raise ProjectError(f'{source}: source outside package src directory')
                sources[source] = source.read_bytes()
                if source_paths is not None:
                    source_paths[str(source)] = resolved
        return cls(directory, name, version, dependencies, raw, sources)

    def digest(self) -> str:
        digest = hashlib.sha256()
        files = {'sakust.toml': self.manifest}
        files.update((p.relative_to(self.directory).as_posix(), b) for p, b in self.sources.items())
        for name, data in sorted(files.items()):
            for piece in (name.encode('utf-8'), data):
                digest.update(len(piece).to_bytes(8, 'big'))
                digest.update(piece)
        return digest.hexdigest()


class Project:
    def __init__(self, path: Path, *, source_paths: dict[str, Path] | None = None):
        self._source_paths = source_paths
        root = path.resolve()
        if root.name == 'sakust.toml' and not root.is_dir():
            root = root.parent
        self.lockfile = root / 'sakust.lock'
        self.packages: dict[str, Package] = {}
        self.root = self._resolve(root, (), None, None)
        self.entry = root / 'src/main.sak'
        self.library = self.entry not in self.root.sources
        if self.library and root / 'src/lib.sak' not in self.root.sources:
            raise ProjectError(f'{root}: missing src/main.sak or src/lib.sak')

    def _resolve(self, directory: Path, active: tuple[Path, ...], name: str | None,
                 version: str | None) -> Package:
        if directory in active:
            raise ProjectError(f'dependency cycle: {" -> ".join(map(str, (*active, directory)))}')
        existing = self.packages.get(name)
        if existing and existing.directory != directory:
            raise ProjectError(f'conflicting paths for package {name!r}: {existing.directory} and {directory}')
        package = existing or Package.read(directory, source_paths=self._source_paths)
        if name and package.name != name:
            raise ProjectError(f'{directory}: expected package {name!r}, found {package.name!r}')
        if version and version != package.version:
            raise ProjectError(f'{directory}: expected version {version}, found {package.version}')
        if not existing:
            if name and directory / 'src/lib.sak' not in package.sources:
                raise ProjectError(f'{directory}: dependency {name!r} needs src/lib.sak')
            self.packages[package.name] = package
            for dep, (child, required) in package.dependencies.items():
                self._resolve(child, (*active, directory), dep, required)
        return package

    def _lock(self) -> bytes:
        dependencies = {
            name: {'version': pkg.version, 'sha256': pkg.digest(), 'dependencies': sorted(pkg.dependencies)}
            for name, pkg in self.packages.items() if pkg is not self.root
        }
        doc = {'format': 1, 'manifest_sha256': hashlib.sha256(self.root.manifest).hexdigest(),
               'dependencies': dependencies}
        return (json.dumps(doc, sort_keys=True, indent=2) + '\n').encode('utf-8')

    def write_lock(self) -> Path:
        data = self._lock()
        temp = tempfile.NamedTemporaryFile(dir=self.root.directory, delete=False)
        tmp = Path(temp.name)
        try:
            with temp:
                temp.write(data)
            tmp.replace(self.lockfile)
        finally:
            tmp.unlink(missing_ok=True)
        return self.lockfile

    def verify_lock(self) -> None:
        if not self.root.dependencies and not self.lockfile.exists():
            return
        if not self.lockfile.is_file() or self.lockfile.read_bytes() != self._lock():
            raise ProjectError(f'{self.lockfile}: missing or stale; run sakust lock "{self.root.directory}"')

    def module(self, owner: tuple[str, ...], parts: tuple[str, ...],
               buffers: dict[Path, bytes] | None = None) -> tuple[Path, bytes]:
        caller = self.packages[owner[0]] if owner else self.root
        name, *tail = parts
        if name != caller.name and name not in caller.dependencies:
            raise ProjectError(f'package {name!r} is not a direct dependency of {caller.name!r}')
        if tail in (['lib'], ['main']):
            raise ProjectError(f'use import {name}; to access the package library')
        package = self.packages[name]
        path = (package.directory / 'src').joinpath(*(tail or ['lib'])).with_suffix('.sak')
        if buffers and path in buffers:
            return path, buffers[path]
        if path not in package.sources:
            raise ProjectError(f"module file '{path}' was not found")
        return path, package.sources[path]

    def inputs(self):
        for package in self.packages.values():
            yield package.directory / 'sakust.toml'
            yield package.directory / 'sakust.lock'
            yield from package.sources
