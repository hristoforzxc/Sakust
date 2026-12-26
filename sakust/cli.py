from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .compiler import build_executable, compile_source_file, run_executable
from .errors import CompileError
from .native import CROSS_TARGETS, NativeCompilerError, executable_path
from .project import Project, ProjectError, init_package
from .testing import run_tests

NESTING_ERROR = 'input exceeds the compiler nesting limit'


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sakust",
        description="Compile Sakust programs into native executables.",
        epilog="Use 'sakust --version' to print the compiler version.",
    )
    parser.add_argument("--version", action="version", version=f"sakust {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser('lsp', help='serve editor requests using the Language Server Protocol over stdio')

    fmt = commands.add_parser('fmt', help='format a source file or the sources of one package')
    modes = fmt.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='exit 1 if formatting would change a source')
    modes.add_argument('--stdout', action='store_true', help='preview one file without writing it')
    fmt.add_argument('source', help='.sak file, package directory, sakust.toml or - for stdin')

    init = commands.add_parser('init', help='create an application or library package')
    init.add_argument('directory', type=Path, nargs='?', default=Path('.'))
    init.add_argument('--lib', action='store_true', help='create src/lib.sak instead of src/main.sak')

    lock = commands.add_parser('lock', help='pin the complete local dependency graph')
    lock.add_argument('directory', type=Path, nargs='?', default=Path('.'))

    pack = commands.add_parser('pack', help='bundle a checked package and its locked dependencies offline')
    pack.add_argument('directory', type=Path, nargs='?', default=Path('.'))
    pack.add_argument('-o', '--output', type=Path, help='output .sakpkg (default: build/NAME-VERSION.sakpkg)')
    inspect = commands.add_parser('inspect', help='verify a source bundle and list its packages')
    inspect.add_argument('--json', action='store_true', help='print the bundle index and SHA-256 as JSON')
    unpack = commands.add_parser('unpack', help='restore a checked bundle into a new project directory')
    unpack.add_argument('-o', '--output', type=Path, required=True, help='new directory to create')
    for command in (inspect, unpack):
        command.add_argument('archive', type=Path, help='source .sakpkg')
        command.add_argument('--sha256', help='require this SHA-256 for the whole file')

    search = commands.add_parser('search', help='find source packages by name, version or description')
    search.add_argument('query', nargs='?', default='')
    search.add_argument('--json', action='store_true', help='print release records as JSON')
    fetch = commands.add_parser('fetch', help='restore an exact release and its dependencies in a new directory')
    fetch.add_argument('selector', metavar='NAME@VERSION')
    fetch.add_argument('-o', '--output', type=Path, required=True, help='new directory to create')
    fetch.add_argument('--sha256', help='require this SHA-256 before downloading the archive')
    for command in (search, fetch):
        command.add_argument('--registry', help='directory or HTTPS base URL (default: Sakust on GitHub)')
    publish = commands.add_parser('publish', help='publish a checked package to a local registry')
    publish.add_argument('directory', type=Path, nargs='?', default=Path('.'))
    publish.add_argument('--registry', required=True, help='local registry directory')
    publish.add_argument('--description', default='', help='one line, up to 200 characters')

    test = commands.add_parser('test', help='build and run test_* functions in isolated processes')
    test.add_argument('source', type=Path, nargs='?', default=Path('.'))
    test.add_argument('--filter', default='', help='substring of the qualified test name')
    test.add_argument('--timeout', type=int, default=30, help='seconds per test (default: 30)')

    check = commands.add_parser("check", help="parse and type-check a source file or project")
    check.add_argument('--json', action='store_true', help='write diagnostics with one-based source ranges as JSON')

    build = commands.add_parser("build", help="build a native executable")
    build.add_argument("-o", "--output", type=Path, help="output executable path")
    build.add_argument("--target", choices=("native", *CROSS_TARGETS), default="native",
                       help="build for this platform (default: native; cross builds use Zig)")

    lib = commands.add_parser('lib', help='build a native library or a WebAssembly module for JavaScript')
    lib.add_argument('source', type=Path, help='a .sak file, library package or sakust.toml')
    lib.add_argument('--export', action='append', required=True, metavar='NAME',
                     help='export a public function from the library root (repeatable)')
    lib.add_argument('--handle', metavar='TYPE', help='keep an opaque public struct alive across library calls')
    lib.add_argument('--name', help='library identifier for exported symbols (default: source or package name)')
    lib.add_argument('-o', '--output', type=Path, help='library file, .wasm with --js or .c with --emit-c')
    lib.add_argument('--emit-c', action='store_true', help='write standalone C11 and a header without linking')
    lib.add_argument('--link-c', type=Path, action='append', default=[], metavar='ADAPTER.c',
                     help='compile a trusted C adapter (repeatable)')
    lib.add_argument('--python', action='store_true', help='also write a Python ctypes module')
    lib.add_argument('--rust', action='store_true', help='also write a Rust module with typed wrappers')
    lib.add_argument('--java', action='store_true', help='also write typed Java FFM bindings (64-bit JDK 22+)')
    lib.add_argument('--js', action='store_true', help='write .wasm, .mjs and .d.mts for browsers and Node.js')
    lib.add_argument('--java-package', metavar='PACKAGE', help='package for --java (default: sakust.bindings)')

    emit = commands.add_parser("emit-c", help="write a self-contained C11 translation unit")
    emit.add_argument("-o", "--output", type=Path, help="C file (default: stdout)")
    emit.add_argument('--header', action='store_true', help='emit only the C adapter declarations')

    run = commands.add_parser("run", help="build and run a source file or project")
    for command in (check, build, emit, run):
        command.add_argument('source', type=Path, help='a .sak file, package directory or sakust.toml')
    for command in (build, run, test):
        command.add_argument('--cache-dir', type=Path, metavar='DIR',
                             help='reuse native builds in a trusted private directory (before the source for run)')
        command.add_argument('--link-c', type=Path, action='append', default=[], metavar='ADAPTER.c',
                             help='compile a C11 adapter (repeatable, before the source for run)')
    run.add_argument("program_args", nargs=argparse.REMAINDER, help="arguments passed to the program")
    return parser


def _check_json(source: Path) -> int:
    diagnostics = []
    try:
        compile_source_file(source, check_library=True)
    except CompileError as error:
        diagnostics.append(error.diagnostic())
    except (NativeCompilerError, ProjectError, OSError, RecursionError) as error:
        message = NESTING_ERROR if isinstance(error, RecursionError) else str(error)
        diagnostics.append({'path': str(source), 'message': message, 'start': None, 'end': None})
    print(json.dumps({'ok': not diagnostics, 'diagnostics': diagnostics}))
    return int(bool(diagnostics))


def main(arguments: list[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)

    try:
        if options.command == 'lsp':
            from .lsp import serve
            return serve(sys.stdin.buffer, sys.stdout.buffer)
        if options.command == 'fmt':
            from .format_cli import run_format
            return run_format(options.source, check=options.check, stdout=options.stdout)
        if options.command == 'init':
            print(f'created {init_package(options.directory, options.lib)}')
            return 0
        if options.command == 'lock':
            print(f'locked {Project(options.directory).write_lock()}')
            return 0
        if options.command in ('search', 'fetch', 'publish'):
            from dataclasses import asdict
            from . import registry
            base = registry.DEFAULT if options.registry is None else options.registry
            if options.command == 'search':
                hits = registry.search(base, options.query)
                if options.json:
                    print(json.dumps([asdict(r) for r in hits], sort_keys=True))
                else:
                    for hit in hits:
                        print(hit.selector + ('  ' + hit.description if hit.description else ''))
            elif options.command == 'fetch':
                item = registry.fetch(base, options.selector, options.output, options.sha256)
                print(f'fetched {item.selector} to {options.output}\nsha256 {item.sha256}')
            else:
                item = registry.publish(base, options.directory, options.description)
                print(f'published {item.selector}\nsha256 {item.sha256}')
            return 0
        if options.command == 'pack':
            from .bundle import pack
            path, digest = pack(options.directory, options.output)
            print(f'packed {path}\nsha256 {digest}')
            return 0
        if options.command in ('inspect', 'unpack'):
            from .bundle import Bundle
            bundle = Bundle.read(options.archive, options.sha256)
            if options.command == 'unpack':
                bundle.restore(options.output)
                print(f'unpacked {bundle.root} to {options.output}')
            elif options.json:
                print(json.dumps(bundle.report(), sort_keys=True))
            else:
                print(f'root {bundle.root}\nsha256 {bundle.digest}')
                for name, info in sorted(bundle.packages.items()):
                    deps = ', '.join(info['dependencies']) or '-'
                    count = len(info['sources'])
                    unit = 'source' if count == 1 else 'sources'
                    print(f"{name} {info['version']} ({count} {unit}) -> {deps}")
            return 0
        if options.command == 'lib':
            from .library import build_library
            paths = build_library(options.source, tuple(options.export), options.output, name=options.name,
                                  link_c=tuple(options.link_c), emit_c=options.emit_c,
                                  python=options.python, rust=options.rust, java=options.java,
                                  java_package=options.java_package, js=options.js, handle=options.handle)
            for path in paths:
                print(f'built {path}')
            return 0
        if options.command == 'test':
            if options.timeout < 1:
                parser.error('--timeout must be positive')
            return run_tests(options.source, options.filter, options.timeout, link_c=tuple(options.link_c),
                             cache_dir=options.cache_dir)
        if options.command == 'check' and options.json:
            return _check_json(options.source)

        compilation = compile_source_file(options.source, check_library=options.command == 'check')
        if options.command == "check":
            print(f"checked {options.source}")
            return 0

        if options.command == "emit-c":
            data = (compilation.emit_header() if options.header else compilation.emit_c()).encode('ascii')
            if options.header and not data:
                raise NativeCompilerError('no extern declarations in this program')
            if options.output is None:
                sys.stdout.buffer.write(data)
            else:
                path = compilation.output_path(options.output)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            return 0

        if options.command == "build":
            source = options.source
            if compilation.project:
                package = compilation.project.root
                source = package.directory / 'build' / f'{package.name}.sak'
            output_path = options.output or executable_path(source, options.target)
            built_path = build_executable(compilation, output_path, options.target,
                                          link_c=tuple(options.link_c), cache_dir=options.cache_dir)
            print(f"built {built_path}")
            return 0

        if options.command == "run":
            program_args = options.program_args
            if program_args and program_args[0] == "--":
                program_args = program_args[1:]
            return run_executable(compilation, program_args, link_c=tuple(options.link_c),
                                  cache_dir=options.cache_dir)

        parser.error(f"unknown command: {options.command}")
    except CompileError as error:
        print(error.format(), file=sys.stderr)
        return 1
    except RecursionError:
        print(f"sakust: error: {NESTING_ERROR}", file=sys.stderr)
        return 1
    except (NativeCompilerError, ProjectError, OSError) as error:
        print(f"sakust: error: {error}", file=sys.stderr)
        return 1

    raise AssertionError("unreachable command handler")
