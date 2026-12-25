"""Build once and isolate Sakust tests in separate processes."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .codegen import CEmitter
from .compiler import compile_source_file
from .project import ProjectError
from .source import CompileError


def run_tests(path: Path, pattern: str, timeout: int, *, link_c: tuple[Path, ...] = (),
              cache_dir: Path | None = None) -> int:
    compilation = compile_source_file(path, testing=True)
    package = compilation.project.root.name if compilation.project else None
    tests = {}
    for module in compilation.program.modules:
        if module.module_path and module.module_path[0] != package:
            continue
        for function in module.functions:
            if function.body is None or not function.name.startswith('test_'):
                continue
            if function.parameters or function.type_parameters or function.resolved_return_type != 'Unit':
                raise CompileError(module.source, function.name_span,
                                   'test functions must be non-generic, take no arguments and return Unit')
            name = '.'.join((*module.module_path, function.name))
            if pattern in name:
                tests[name] = function
    if not tests:
        raise ProjectError(f'{path}: no matching tests; declare func test_name() {{ ... }}')

    names = sorted(tests)
    failed = 0
    with tempfile.TemporaryDirectory(prefix='sakust-tests-') as temp:
        source = Path(temp) / 'tests.c'
        exe = Path(temp) / ('tests.exe' if os.name == 'nt' else 'tests')
        c = CEmitter(compilation.checked).emit(tests=tuple(tests[name] for name in names))
        source.write_text(c, encoding='ascii', newline='\n')
        # The generated switch contains the selected functions in runner order.
        # Only filters selecting exactly the same suite can share its executable.
        suite_cache = cache_dir / 'tests' if cache_dir is not None else None
        compilation.link(source, exe, 'native', link_c, cache_dir=suite_cache)
        for index, name in enumerate(names):
            try:
                run = subprocess.run([exe, str(index)], timeout=timeout, stdin=subprocess.DEVNULL)
                reason = f'exit {run.returncode}' if run.returncode else ''
            except subprocess.TimeoutExpired:
                reason = f'timed out after {timeout}s'
            if reason:
                failed += 1
                print(f'{name}: {reason}', file=sys.stderr)
            print(f'{"FAIL" if reason else "PASS"} {name}', flush=True)
    print(f'{len(names) - failed} passed, {failed} failed')
    return int(failed != 0)
