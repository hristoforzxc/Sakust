"""Recognize folds that can construct one final immutable String or Bytes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from . import ast


def group_source(node: ast.Expr) -> str | None:
    """Temporary collections whose elements are immutable, non-owning views."""
    if isinstance(node, ast.CallExpr):
        if not node.module_path and node.resolved_name is None and node.name in ('lines', 'words', 'split'):
            return node.name
        if node.resolved_module_path == ('std', 'binary') and node.resolved_name == 'records':
            return 'records'
    return None


def is_join(node: ast.Expr) -> bool:
    if not isinstance(node, ast.CallExpr):
        return False
    return ((not node.module_path and node.resolved_name is None and node.name == 'join')
            or (node.resolved_module_path == ('std', 'binary') and node.resolved_name == 'join'))


def concatenation(node: ast.Expr) -> bool:
    return (isinstance(node, ast.BinaryExpr) and node.operator == '+'
            and node.inferred_type in ('String', 'Bytes'))


def text_leaves(node: ast.Expr) -> Iterator[ast.Expr]:
    """In the same evaluation order as CEmitter._text_parts."""
    if isinstance(node, ast.InterpolatedExpr):
        for item in node.parts:
            yield from text_leaves(item)
    elif concatenation(node):
        yield from text_leaves(node.left)
        yield from text_leaves(node.right)
    else:
        if (isinstance(node, ast.CallExpr) and node.name == 'str' and not node.module_path
                and node.resolved_name is None and isinstance(node.arguments[0], ast.NameExpr)):
            # Built-in str(String) is the identity. A decimal loop index
            # can also be formatted directly into the destination.
            node = node.arguments[0]
        yield node


def growth_index(update: ast.AssignStmt) -> int | None:
    expr = update.value
    if concatenation(expr) or isinstance(expr, ast.InterpolatedExpr):
        for i, part in enumerate(text_leaves(expr)):
            if isinstance(part, ast.NameExpr) and part.name == update.name:
                return i
    return None


@dataclass(frozen=True)
class TextLoop:
    target: str | None
    left: tuple[ast.Expr, ...]
    right: tuple[ast.Expr, ...]
    index: str | None
    item: str | None


def text_loop(loop: ast.ForStmt | ast.ForEachStmt) -> TextLoop | None:
    # A single assignment, no observable intermediate versions and no calls,
    # mutation, indexing, casts or control flow. The bounds or input array
    # can still have arbitrary effects and must be evaluated exactly once.
    body = loop.body.statements
    if len(body) != 1 or not isinstance(body[0], ast.AssignStmt):
        return None
    if isinstance(loop, ast.ForEachStmt):
        if loop.collection.inferred_type not in ('Array<String>', 'Array<Bytes>'):
            return None
        index = loop.name if loop.value_name is not None else None
        item = loop.value_name or loop.name
    else:
        index, item = loop.name, None
    update = body[0]
    if update.name in (index, item) or growth_index(update) is None:
        return None
    return _layout(update.value, update.name, item, index)


def _layout(expr, target, item, index=None) -> TextLoop | None:
    # Only immutable leaves. No checked arithmetic or calls may change the
    # order in which a callback's failures or visible effects take place.
    parts = []
    split = 0 if target is None else None
    for part in text_leaves(expr):
        if isinstance(part, ast.NameExpr):
            if part.name == target:
                if split is not None:
                    return None
                split = len(parts)
                continue
            if part.name != index and part.inferred_type not in ('String', 'Bytes'):
                return None
        elif isinstance(part, ast.StringExpr):
            if not part.value:
                continue
        elif (target is None and isinstance(part, ast.CallExpr) and part.name == 'trim'
              and not part.module_path and part.resolved_name is None
              and isinstance(part.arguments[0], ast.NameExpr) and part.arguments[0].name == item):
            pass
        else:
            return None
        parts.append(part)
    if not parts or split is None:
        return None
    return TextLoop(target, tuple(parts[:split]), tuple(parts[split:]), index, item)


def text_fold(call, signatures) -> TextLoop | None:
    """A pure concatenation with exactly one occurrence of the accumulator."""
    if call.name != 'array_fold' or call.inferred_type not in ('String', 'Bytes'):
        return None
    if call.arguments[0].inferred_type not in ('Array<String>', 'Array<Bytes>'):
        return None
    if callback := _callback(call, signatures):
        body, params = callback
        return _layout(body, params[0].name, params[1].name)
    return None


def _callback(call, signatures):
    if fn := call.array_lambda:
        return fn.body, fn.parameters
    if call.array_callback:
        fn = signatures[call.array_callback].declaration
        if fn.body and len(fn.body.statements) == 1 and isinstance(stmt := fn.body.statements[0], ast.ReturnStmt):
            return stmt.value, fn.parameters
    return None


def text_mapper(join, signatures) -> TextLoop | None:
    """A private map whose complete result can be written into the join."""
    call, sep = join.arguments
    if not isinstance(call, ast.CallExpr) or call.name != 'array_map' or not (call.array_callback or call.array_lambda):
        return None
    if call.arguments[0].inferred_type not in ('Array<String>', 'Array<Bytes>'):
        return None
    # A separator callback could mutate a source array after mapping or fail
    # before a too-large mapped result. Only pre-evaluate infallible leaves.
    if isinstance(sep, ast.CallExpr) and not sep.module_path and sep.resolved_name is None and sep.name == 'encode_utf8':
        sep = sep.arguments[0]
    if not isinstance(sep, (ast.NameExpr, ast.StringExpr)):
        return None
    if callback := _callback(call, signatures):
        body, params = callback
        return _layout(body, None, params[0].name)
    return None
