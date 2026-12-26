"""Sakust compiler entry point for the in-browser Python runtime."""

import json
from pathlib import Path

from sakust.compiler import compile_source_file
from sakust.editor import completions
from sakust.format_cli import format_bytes
from sakust.native import NativeCompilerError
from sakust.project import ProjectError
from sakust.signature_help import signature_help
from sakust.source import CompileError, SourceFile
from sakust.stdlib import NATIVE_MODULES, PORTABLE_MODULES


def unsupported(compilation):
    """Use the same capability checks for course links and actual execution."""
    for module in compilation.program.modules:
        if module.module_path in NATIVE_MODULES and module.module_path not in PORTABLE_MODULES:
            return {'error': 'module', 'name': '.'.join(module.module_path)}
    if compilation.checked.threaded:
        return {'error': 'parallel'}
    if any(f.body is None and f.module_path not in PORTABLE_MODULES for f in compilation.program.functions):
        return {'error': 'extern'}
    return None


def judge(text: str) -> str:
    """Compare a guest's output with the exact same cases and rules as the CLI."""
    from check_practice import EXERCISES, difference, expectation, quoted

    request = json.loads(text)
    task = EXERCISES[request['exercise']]
    case = task.cases[request['index']]
    result = request['result']
    code, out, err = result['code'], result['stdout'], result['stderr']
    reason = difference(case, code, out, err)
    if not reason:
        return json.dumps({'passed': True})
    details = (f'{reason}\n\nВвод {quoted(case.data)}\nОжидалось {expectation(case)}\n'
               f'Получено {quoted(out)} в stdout, {quoted(err)} в stderr, код {code}.\n\n{task.hint}')
    return json.dumps({'passed': False, 'label': case.label, 'details': details})


def translate(text: str, mode: str, offset: int = 0) -> str:
    """Treat the editor buffer strictly as Sakust source, never as Python code."""
    path = Path('main.sak')
    try:
        if mode == 'judge':
            return judge(text)
        if mode in ('complete', 'signature'):
            path = path.resolve()
            if type(offset) is not int or not 0 <= offset <= len(text):
                raise ValueError('invalid cursor')
            source = SourceFile(str(path), text)
            buffers = {path: text.encode()}
            if mode == 'signature':
                return json.dumps({'help': signature_help(path, source, offset, buffers, None)})
            return json.dumps({'items': completions(path, source, offset, buffers, None)})
        if mode == 'format':
            return json.dumps({'formatted': format_bytes(text.encode('utf-8'), path).decode('utf-8')})
        path.write_bytes(text.encode('utf-8'))
        compilation = compile_source_file(path)
        if mode == 'check':
            return json.dumps({'checked': True})
        if mode != 'compile':
            raise ValueError('unknown operation')
        return json.dumps(unsupported(compilation) or {'c': compilation.emit_c()})
    except CompileError as exc:
        return json.dumps({'error': 'source', 'diagnostics': exc.format(), **exc.diagnostic()})
    except RecursionError:
        return json.dumps({'error': 'depth'})
    except (NativeCompilerError, ProjectError, OSError, UnicodeError) as exc:
        return json.dumps({'error': 'source', 'diagnostics': str(exc)})
