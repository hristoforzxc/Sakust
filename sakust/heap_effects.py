"""Identify where repeated execution can introduce new managed objects."""

from dataclasses import fields

from . import ast
from .stdlib import NATIVE_MODULES


ALLOCATING_BUILTINS = frozenset({
    'read_text', 'try_read_text', 'read_stdin', 'try_read_stdin', 'try_read_line', 'try_read_line_limit',
    'join', 'split', 'words', 'lines', 'replace', 'str', 'utf8_char', 'copy_text', 'float_text',
    'bytes_from', 'copy_bytes', 'read_bytes', 'try_read_bytes', 'read_stdin_bytes', 'try_read_stdin_bytes',
})


def effects(node):
    """Yield None for allocation or a concrete call target for a possible one."""
    if isinstance(node, (tuple, list)):
        for item in node:
            yield from effects(item)
    elif isinstance(node, (ast.Expr, ast.Stmt)):
        if isinstance(node, (ast.ArrayExpr, ast.MapExpr)):
            yield None
        elif isinstance(node, ast.BinaryExpr) and node.inferred_type in ('String', 'Bytes'):
            yield None
        elif isinstance(node, ast.CallExpr):
            if node.resolved_name is not None:
                yield node.resolved_module_path, node.resolved_name
            elif node.name in ALLOCATING_BUILTINS:
                yield None
        for field in fields(node):
            yield from effects(getattr(node, field.name))


def collecting_functions(signatures):
    # Reverse reachability also covers mutually recursive specializations.
    callers = {}
    for key, signature in signatures.items():
        if not signature.declaration.type_parameters:
            if signature.declaration.body is None and key[0] in NATIVE_MODULES:
                # Runtime calls can return managed arrays, strings and structs.
                callers.setdefault(None, set()).add(key)
            for target in effects(signature.declaration.body):
                callers.setdefault(target, set()).add(key)
    pending = [None]
    found = set()
    while pending:
        for caller in callers.get(pending.pop(), ()):
            if caller not in found:
                pending.append(caller)
                found.add(caller)
    return found
