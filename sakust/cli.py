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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sakust",
        description="Compile Sakust 0.2 programs into native executables.",
        epilog="Use 'sakust --version' to print the compiler version.",
    )
    parser.add_argument("--version", action="version", version=f"sakust {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser('lsp', help='serve editor requests using the Language Server Protocol over stdio')

    init = commands.add_parser('init', help='create an application or library package')
    init.add_argument('directory', type=Path, nargs='?', default=Path('.'))
    init.add_argument('--lib', action='store_true', help='create src/lib.sak instead of src/main.sak')

    lock = commands.add_parser('lock', help='pin the complete local dependency graph')
    lock.add_argument('directory', type=Path, nargs='?', default=Path('.'))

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

    emit = commands.add_parser("emit-c", help="write a self-contained C11 translation unit")
    emit.add_argument("-o", "--output", type=Path, help="C file (default: stdout)")
    emit.add_argument('--header', action='store_true', help='emit only the C adapter declarations')

    run = commands.add_parser("run", help="build and run a source file or project")
    for command in (check, build, emit, run):
        command.add_argument('source', type=Path, help='a .sak file, package directory or sakust.toml')
    for command in (build, run, test):
        command.add_argument('--link-c', type=Path, action='append', default=[], metavar='ADAPTER.c',
                             help='compile a C11 adapter (repeatable, before the source for run)')
    run.add_argument("program_args", nargs=argparse.REMAINDER, help="arguments passed to the program")
    return parser


def _check_json(source: Path) -> int:
    diagnostics = []
    try:
        compile_source_file(source, check_library=True)
    except CompileError as error:
        diagnostics.append({'path': error.source.path, 'message': error.message,
                            'start': error.source.location(error.span.start),
                            'end': error.source.location(error.span.end)})
    except (NativeCompilerError, ProjectError, OSError) as error:
        diagnostics.append({'path': str(source), 'message': str(error), 'start': None, 'end': None})
    print(json.dumps({'ok': not diagnostics, 'diagnostics': diagnostics}))
    return int(bool(diagnostics))


def main(arguments: list[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)

    try:
        if options.command == 'lsp':
            from .lsp import serve
            return serve(sys.stdin.buffer, sys.stdout.buffer)
        if options.command == 'init':
            print(f'created {init_package(options.directory, options.lib)}')
            return 0
        if options.command == 'lock':
            print(f'locked {Project(options.directory).write_lock()}')
            return 0
        if options.command == 'test':
            if options.timeout < 1:
                parser.error('--timeout must be positive')
            return run_tests(options.source, options.filter, options.timeout, link_c=tuple(options.link_c))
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
            built_path = build_executable(compilation, output_path, options.target, link_c=tuple(options.link_c))
            print(f"built {built_path}")
            return 0

        if options.command == "run":
            program_args = options.program_args
            if program_args and program_args[0] == "--":
                program_args = program_args[1:]
            return run_executable(compilation, program_args, link_c=tuple(options.link_c))

        parser.error(f"unknown command: {options.command}")
    except CompileError as error:
        print(error.format(), file=sys.stderr)
        return 1
    except (NativeCompilerError, ProjectError) as error:
        print(f"sakust: error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"sakust: error: {error}", file=sys.stderr)
        return 1

    raise AssertionError("unreachable command handler")
