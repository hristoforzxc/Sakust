from __future__ import annotations

import os
import subprocess
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from .ast import Program
from .checker import CheckedProgram, LocalBindings, TypeChecker
from .codegen import CEmitter
from .lexer import Lexer
from .native import NativeCompilerError, compile_c_file
from .parser import Parser
from .project import Project, ProjectError, module_identifier
from .source import CompileError, SourceFile
from .stdlib import NATIVE_MODULES, WASI_MODULES
from .tokens import Token


@dataclass(frozen=True, slots=True)
class Compilation:
    source: SourceFile
    program: Program
    checked: CheckedProgram
    project: Project | None = None

    def emit_c(self) -> str:
        return CEmitter(self.checked).emit()

    def emit_header(self) -> str:
        return CEmitter(self.checked).ffi_header()

    def link(self, c_file: Path, output: Path, target: str, link_c: tuple[Path, ...], *,
             cache_dir: Path | None = None, shared: bool = False) -> None:
        header = None
        libraries = []
        for module in self.program.modules:
            if module.module_path in NATIVE_MODULES:
                windows, unix = NATIVE_MODULES[module.module_path]
                linux = target.startswith('linux-') and unix is None
                wasi = target == 'wasm32-wasi' and module.module_path in WASI_MODULES
                if target != 'native' and not (linux or wasi):
                    name = '.'.join(module.module_path)
                    raise NativeCompilerError(f'{name} requires a native build (target: {target})')
                library = windows if os.name == 'nt' and target == 'native' else unix
                if library:
                    libraries.append(library)
        if any(fn.body is None and fn.module_path not in NATIVE_MODULES for fn in self.program.functions):
            if not link_c:
                raise NativeCompilerError('extern declarations require --link-c ADAPTER.c')
            header = c_file.with_name('sakust_ffi.h')
            header.write_text(self.emit_header(), encoding='ascii', newline='\n')
        elif link_c:
            raise NativeCompilerError('--link-c requires at least one extern declaration')
        compile_c_file(c_file, output, target, link_c=link_c, header=header, libraries=tuple(libraries),
                       threads=self.checked.threaded, cache_dir=cache_dir, shared=shared)

    def output_path(self, path: Path) -> Path:
        output = path.resolve()
        if self.project:
            for item in self.project.inputs():
                if output == item or (output.exists() and item.exists() and output.samefile(item)):
                    raise NativeCompilerError(f"output would overwrite project input '{item}'")
        if output.exists():
            for module in self.program.modules:
                if output.samefile(module.source.path):
                    raise NativeCompilerError(f"output would overwrite source file '{module.source.path}'")
        return output


def compile_source_file(path: Path, *, check_library: bool = False, testing: bool = False,
                        library: bool = False) -> Compilation:
    project = None
    if path.is_dir() or path.name == 'sakust.toml':
        project = Project(path)
        project.verify_lock()
        if project.library or library:
            if library and project.root.directory / 'src/lib.sak' not in project.root.sources:
                raise ProjectError(f'{path}: library build requires src/lib.sak')
            if not (check_library or testing or library):
                raise ProjectError(f'{path}: library package has no src/main.sak entry point')
            # Check a library in its own namespace, just as a consumer sees it.
            root_path = project.root.directory / 'sakust.toml'
            root_source = SourceFile(str(root_path), f'import {project.root.name}; func main() {{}}')
        else:
            root_path = project.entry
            root_source = _decode_source(root_path, project.root.sources[root_path])
    else:
        root_path = path.resolve()
        root_source = _read_source_file(path)
    program = _load_program(root_path, root_source, project, {})
    checked = TypeChecker(root_source).check(program, require_main=not (testing or library))
    return Compilation(root_source, program, checked, project)


def check_package_sources(path: Path) -> Compilation:
    """Check every source being shipped, using the same snapshot as the lock."""
    compilation = compile_source_file(path, check_library=True)
    project = compilation.project
    if not project:
        raise ProjectError(f'{path}: expected a package')

    # Windows Path equality ignores case. A portable package must also load
    # from a case-sensitive filesystem, including its standard imports.
    sources = {str(source): pkg for pkg in project.packages.values() for source in pkg.sources}
    standard = {str(p) for p in (Path(__file__).parent / 'std').rglob('*.sak')}
    checked = set()

    def record(program):
        for module in program.modules:
            filename = module.source.path
            if filename.endswith('.sak'):
                if filename not in sources and filename not in standard:
                    raise ProjectError(f'{filename}: module path must match the file name exactly')
                checked.add(filename)

    record(compilation.program)
    for filename, pkg in sorted(sources.items()):
        if filename in checked:
            continue
        # A dependency can have its own command as well as a library. Detached
        # modules must be checked in their own namespace, not as extra imports
        # visible to the application or its siblings.
        source = Path(filename)
        parts = source.relative_to(pkg.directory / 'src').with_suffix('').parts
        if parts == ('main',):
            root = source
            entry = _decode_source(source, pkg.sources[source])
        else:
            if not all(map(module_identifier, parts)):
                raise ProjectError(f'{filename}: invalid Sakust module name')
            name = pkg.name if parts == ('lib',) else '.'.join((pkg.name, *parts))
            root = pkg.directory / 'sakust.toml'
            entry = SourceFile(str(root), f'import {name}; func main() {{}}')
        program = _load_program(root, entry, project, {}, owner=(pkg.name,))
        TypeChecker(entry).check(program)
        record(program)
    return compilation


class ImportTokenCache:
    """One editor workspace. Reuse only immutable tokens for identical source text."""

    MAX_FILES = 256
    MAX_TOKENS = 65_536
    MAX_CHARS = 1_048_576

    def __init__(self):
        self._entries: OrderedDict[str, tuple[str, tuple[Token, ...]]] = OrderedDict()
        self._tokens = self._chars = 0

    def _discard(self, path: str) -> None:
        text, tokens = self._entries.pop(path)
        self._tokens -= len(tokens)
        self._chars -= len(path) + len(text)

    def tokenize(self, source: SourceFile) -> list[Token]:
        path, text = source.path, source.text
        previous = self._entries.get(path)
        if previous is not None:
            if previous[0] == text:
                self._entries.move_to_end(path)
                # The parser replaces >= when closing a generic type before an assignment.
                return list(previous[1])
            self._discard(path)

        tokens = Lexer(source).tokenize()
        chars = len(path) + len(text)
        if len(tokens) <= self.MAX_TOKENS and chars <= self.MAX_CHARS:
            while (len(self._entries) >= self.MAX_FILES or self._tokens + len(tokens) > self.MAX_TOKENS
                   or self._chars + chars > self.MAX_CHARS):
                self._discard(next(iter(self._entries)))
            self._entries[path] = text, tuple(tokens)
            self._tokens += len(tokens)
            self._chars += chars
        return tokens


class DocumentPaths(dict[str, Path]):
    """Resolved source locations for a single editor check, including its index."""

    def __missing__(self, filename: str) -> Path:
        # Use the exact spelling, even on systems where Path equality folds case.
        resolved = Path(filename).resolve()
        self[filename] = resolved
        return resolved


def check_document(path: Path, buffers: dict[Path, bytes], locals_index: LocalBindings, *,
                   import_cache: ImportTokenCache | None = None,
                   source_paths: DocumentPaths | None = None) -> CheckedProgram:
    program, require_main = load_document(path, buffers, import_cache=import_cache, source_paths=source_paths)
    checker = TypeChecker(program.modules[0].source, locals_index=locals_index)
    return checker.check(program, require_main=require_main)


def load_document(path: Path, buffers: dict[Path, bytes], *,
                  import_cache: ImportTokenCache | None = None,
                  source_paths: DocumentPaths | None = None) -> tuple[Program, bool]:
    """Check one editor root, preserving the namespace of a package or std module.

    Verify the snapshot on disk *before* consulting editor buffers. No uncommitted
    content enters a package digest or a build, and this path never emits C.
    """
    project = None
    if source_paths is None:
        source_paths = DocumentPaths()
    else:
        source_paths.clear()
    parts = ()
    std = Path(__file__).resolve().parent / 'std'
    if path.is_relative_to(std):
        parts = ('std', *path.relative_to(std).with_suffix('').parts)
    else:
        for folder in path.parents:
            if folder.name == 'src' and (folder.parent / 'sakust.toml').is_file():
                project = Project(folder.parent, source_paths=source_paths)
                project.verify_lock()
                if path != project.entry:
                    tail = path.relative_to(folder).with_suffix('').parts
                    parts = (project.root.name, *(() if tail == ('lib',) else tail))
                break
    if parts:
        if not all(map(module_identifier, parts)):
            raise ProjectError(f'{path}: invalid Sakust module name')
        root = path.parent / 'sakust.toml'
        source = SourceFile(str(root), f'import {".".join(parts)}; func main() {{}}')
    else:
        root = path
        source = _decode_source(path, buffers[path])
    program = _load_program(root, source, project, buffers, import_cache=import_cache, source_paths=source_paths)
    return program, project is not None


def _load_program(root_path: Path, root_source: SourceFile, project: Project | None,
                  buffers: dict[Path, bytes], *, owner: tuple[str, ...] = (),
                  import_cache: ImportTokenCache | None = None,
                  source_paths: DocumentPaths | None = None) -> Program:
    root_module = Parser(root_source, Lexer(root_source).tokenize()).parse_program().modules[0]
    modules = [root_module]
    modules_by_path = {root_module.module_path: root_module}
    active_paths = {root_path}

    def load_imports(module) -> None:
        for module_import in module.imports:
            module_name = "/".join(module_import.module_path)
            module_path = module_import.module_path
            contents = None
            if module_path[0] == 'std':
                imported_path = Path(__file__).parent.joinpath(*module_path).with_suffix('.sak')
            elif project:
                try:
                    # Check visibility even when this module was already loaded by a sibling.
                    imported_path, contents = project.module(module.module_path or owner, module_path, buffers)
                except ProjectError as error:
                    raise CompileError(module.source, module_import.span, str(error)) from error
            else:
                imported_path = root_path.parent.joinpath(*module_path).with_suffix('.sak')
            resolved_path = (source_paths[str(imported_path)] if source_paths is not None
                             else imported_path.resolve())
            if resolved_path in active_paths:
                raise CompileError(module.source, module_import.span, "cyclic module import")
            if module_import.module_path in modules_by_path:
                continue

            try:
                contents = buffers.get(resolved_path, contents)
                imported_source = (_decode_source(imported_path, contents) if contents is not None else
                                   _read_source_file(imported_path, allow_missing=True))
            except FileNotFoundError as error:
                raise CompileError(
                    module.source,
                    module_import.span,
                    f"module file '{module_name}.sak' was not found",
                ) from error

            imported_module = Parser(
                imported_source,
                import_cache.tokenize(imported_source) if import_cache else Lexer(imported_source).tokenize(),
                module_import.module_path,
            ).parse_program().modules[0]
            modules_by_path[imported_module.module_path] = imported_module
            modules.append(imported_module)
            active_paths.add(resolved_path)
            try:
                load_imports(imported_module)
            finally:
                active_paths.remove(resolved_path)

    load_imports(root_module)
    return Program(modules)


def _read_source_file(path: Path, *, allow_missing: bool = False) -> SourceFile:
    try:
        return _decode_source(path, path.read_bytes())
    except OSError as error:
        if allow_missing and isinstance(error, FileNotFoundError):
            raise
        raise NativeCompilerError(f"cannot read '{path}': {error.strerror or error}") from error


def _decode_source(path: Path, data: bytes) -> SourceFile:
    try:
        text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeDecodeError as error:
        message = f"source file is not valid UTF-8 (invalid byte at offset {error.start})"
        raise NativeCompilerError(f"{path}: error: {message}") from error
    return SourceFile(str(path), text)


def build_executable(compilation: Compilation, output_path: Path, target: str = "native", *,
                     link_c: tuple[Path, ...] = (), cache_dir: Path | None = None) -> Path:
    output_path = compilation.output_path(output_path)
    with tempfile.TemporaryDirectory(prefix="sakust-") as temporary_directory:
        c_file = Path(temporary_directory) / "generated.c"
        c_file.write_text(compilation.emit_c(), encoding="ascii", newline="\n")
        compilation.link(c_file, output_path, target, link_c, cache_dir=cache_dir)
    return output_path


def run_executable(compilation: Compilation, arguments: list[str] | None = None, *,
                   link_c: tuple[Path, ...] = (), cache_dir: Path | None = None) -> int:
    with tempfile.TemporaryDirectory(prefix="sakust-run-") as temporary_directory:
        output_path = Path(temporary_directory) / (
            "program.exe" if os.name == "nt" else "program"
        )
        build_executable(compilation, output_path, link_c=link_c, cache_dir=cache_dir)
        try:
            return subprocess.run(
                [str(output_path), *(arguments or [])], check=False
            ).returncode
        except OSError as error:
            raise NativeCompilerError(f"could not start '{output_path}': {error}") from error
