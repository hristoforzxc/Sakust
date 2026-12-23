"""A static index of immutable source bundles. Only explicit fetch goes online for code."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import urlsplit

from .bundle import Bundle, MAX_BYTES, MAX_INDEX, checked_archive, portable_name
from .project import ProjectError, package_name, package_version


DEFAULT = 'https://raw.githubusercontent.com/hristoforzxc/Sakust/main/registry'
INDEX = 'index.json'


def _require(ok, message):
    if not ok:
        raise ProjectError(f'registry: {message}')


def _identity(name, version):
    package_name(name, Path(INDEX))
    package_version(version, Path(INDEX))
    _require(portable_name(name) and len(version) <= 40, 'non-portable name or version')
    return f'{name}@{version}'


@dataclass(frozen=True)
class Release:
    name: str
    version: str
    description: str
    bytes: int
    sha256: str

    def __post_init__(self):
        _identity(self.name, self.version)
        _require(isinstance(self.description, str) and self.description.isprintable()
                 and len(self.description) <= 200, 'expected up to 200 printable characters in description')
        _require(type(self.bytes) is int and 0 < self.bytes <= MAX_BYTES, 'invalid archive size')
        _require(isinstance(self.sha256, str) and re.fullmatch('[0-9a-f]{64}', self.sha256), 'invalid SHA-256')

    @property
    def selector(self):
        return f'{self.name}@{self.version}'

    @property
    def filename(self):
        return f'{self.name}-{self.version}.sakpkg'

    def order(self):
        return self.name, tuple(map(int, self.version.split('.'))), self.version


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), 'duplicate JSON field')
    return result


def _decode(data: bytes) -> dict[str, Release]:
    try:
        doc = json.loads(data.decode('utf-8'), object_pairs_hook=_object)
    except (ValueError, RecursionError) as error:
        raise ProjectError(f'registry: invalid {INDEX}: {error}') from error
    _require(isinstance(doc, dict) and doc.keys() == {'format', 'releases'} and
             type(doc['format']) is int and doc['format'] == 1 and isinstance(doc['releases'], list),
             'unsupported index format')
    releases, names = {}, {}
    for item in doc['releases']:
        _require(isinstance(item, dict) and item.keys() == {'name', 'version', 'description', 'bytes', 'sha256'},
                 'invalid release fields')
        release = Release(**item)
        _require(release.selector not in releases, f'duplicate release {release.selector}')
        _require(names.setdefault(release.name.lower(), release.name) == release.name,
                 'package names differ only in case')
        releases[release.selector] = release
    return releases


def _encode(releases) -> bytes:
    doc = {'format': 1, 'releases': [asdict(r) for r in sorted(releases, key=Release.order)]}
    data = (json.dumps(doc, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    _require(len(data) <= MAX_INDEX, 'index exceeds 1 MiB')
    _decode(data)  # Validate cross-release invariants before touching either file.
    return data


def _local(path: Path, limit: int) -> bytes:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) &
             getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0), f'expected regular file: {path}')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    _require(len(data) <= limit, f'{path} exceeds {limit} bytes')
    return data


def _read(base: str, filename: str, limit: int) -> bytes:
    if '://' not in base:
        return _local(Path(base) / filename, limit)
    # Only the command line supplies the origin. Index entries never supply URLs.
    try:
        url = urlsplit(base)
        _require(base.isascii() and all('!' <= c <= '~' for c in base) and url.hostname
                 and url.username is None and not any(c in base for c in '?#\\') and
                 (url.scheme == 'https' or (url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1'))),
                 'expected a directory, HTTPS URL or loopback HTTP URL without credentials, query or fragment')
        client = HTTPSConnection if url.scheme == 'https' else HTTPConnection
        conn = client(url.hostname, url.port, timeout=20)
        try:
            conn.request('GET', url.path.rstrip('/') + '/' + filename, headers={'User-Agent': 'sakust'})
            with conn.getresponse() as response:
                _require(response.status == 200, f'{filename}: HTTP {response.status}')
                _require(response.length is None or response.length <= limit, f'{filename} exceeds {limit} bytes')
                length = response.length
                data = response.read(limit + 1)
                _require(len(data) <= limit, f'{filename} exceeds {limit} bytes')
                _require(length is None or length == len(data), f'truncated {filename}')
                return data
        finally:
            conn.close()
    except (ValueError, OSError, HTTPException) as error:
        raise ProjectError(f'registry: cannot read {filename}: {error}') from error


def search(base: str, query: str) -> list[Release]:
    releases = _decode(_read(base, INDEX, MAX_INDEX))
    needle = query.casefold()
    return sorted((r for r in releases.values() if needle in r.selector.casefold()
                   or needle in r.description.casefold()), key=Release.order)


def fetch(base: str, selector: str, dest: Path, expected: str | None) -> Release:
    name, _, version = selector.partition('@')
    _identity(name, version)
    _require(expected is None or re.fullmatch('[a-fA-F0-9]{64}', expected), 'invalid SHA-256')
    _require(not dest.exists() and not dest.is_symlink(), f'{dest} already exists')
    release = _decode(_read(base, INDEX, MAX_INDEX)).get(selector)
    _require(release is not None, f'no release {selector}')
    _require(expected is None or expected.lower() == release.sha256, f'SHA-256 mismatch for {selector} in index')
    data = _read(base, release.filename, release.bytes)
    _require(len(data) == release.bytes, f'wrong size for {selector}')
    bundle = Bundle.from_bytes(data, Path(release.filename), release.sha256)
    _require(bundle.root == name and bundle.packages[name]['version'] == version, 'archive identity mismatch')
    bundle.restore(dest)
    return release


def publish(base: str, directory: Path, description: str) -> Release:
    _require(base and '://' not in base, 'publish requires a local directory')
    compilation, data = checked_archive(directory)
    root = compilation.project.root
    release = Release(root.name, root.version, description, len(data), sha256(data).hexdigest())
    folder = Path(base)
    folder.mkdir(parents=True, exist_ok=True)
    index = folder / INDEX
    archive = folder / release.filename
    lock = folder / '.publish-lock'
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ProjectError(f'registry: busy: {lock}') from error
    try:
        try:
            entries = _decode(_local(index, MAX_INDEX))
        except FileNotFoundError:
            entries = {}
        old = entries.get(release.selector)
        _require(old is None or old == release, f'{release.selector} is immutable; use a new version')
        if old is not None:
            _require(_local(archive, len(data)) == data, 'published archive differs from source')
            return release
        updated = _encode([*entries.values(), release])
        with tempfile.TemporaryDirectory(dir=folder) as stage:
            draft = Path(stage) / INDEX
            draft.write_bytes(updated)
            # Publish the index last. After interruption reuse an orphan only if identical.
            payload = Path(stage) / release.filename
            payload.write_bytes(data)
            try:
                archive.hardlink_to(payload)
            except FileExistsError:
                _require(_local(archive, len(data)) == data, f'conflicting file {archive}')
            draft.replace(index)
        return release
    finally:
        lock.rmdir()
