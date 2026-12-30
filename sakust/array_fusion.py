"""Select adjacent array operations that can share one traversal.

Sakust's normal evaluation is eager. A producer may not be interleaved
with a consumer that can change the input, and a short-circuiting predicate
may not suppress a later failure from a producer. Use a small allow-list,
including the same integer proofs used for checked scalar lowering.
"""

from collections import Counter
from copy import copy
from typing import NamedTuple

from . import ast
from .integers import INTEGERS, NARROW
from .text_loops import group_source, is_join


class Pipeline(NamedTuple):
    source: ast.Expr
    producers: tuple[ast.CallExpr, ...]


def _updated(node, **changes):
    # Preserve type checker annotations, including fields with init=False.
    new = copy(node)
    for key, value in changes.items():
        setattr(new, key, value)
    return new


def _consume(statement, name, source):
    """Inline only into the very next operation's first evaluated argument."""
    if isinstance(statement, ast.ForEachStmt):
        value = statement.collection
        if isinstance(value, ast.NameExpr) and value.name == name and (source.name == 'byte_array' or group_source(source)):
            return _updated(statement, collection=source)
        return None
    if isinstance(statement, ast.VarDeclStmt):
        field = 'initializer'
    elif isinstance(statement, (ast.ReturnStmt, ast.AssignStmt)):
        field = 'value'
    elif isinstance(statement, ast.ExprStmt):
        field = 'expression'
    else:
        return None
    call = getattr(statement, field)
    outer = None
    if (isinstance(call, ast.CallExpr) and not call.module_path and call.resolved_name is None
            and call.name in ('print', 'eprint')):
        outer, call = call, call.arguments[0]
    if not isinstance(call, ast.CallExpr):
        return None
    measure = None
    length = not call.module_path and call.resolved_name is None and call.name == 'len'
    if length:
        arg = call.arguments[0]
        if is_join(arg) or (isinstance(arg, ast.CallExpr) and arg.name == 'bytes_from'
                            and not arg.module_path and arg.resolved_name is None):
            measure, call = call, arg
    if is_join(source) and not length:
        return None
    if not is_join(call) and (call.module_path or call.resolved_name is not None or call.name not in (
            'len', 'bytes_from', 'array_filter', 'array_map', 'array_fold', 'array_any', 'array_all')):
        return None
    # bytes_from(array_map(kept, ...)) still evaluates kept first. Only
    # descend through the first argument of checked array primitives.
    parents = []
    if call.name in ('bytes_from', 'array_map', 'array_filter'):
        inner = call.arguments[0]
        while (isinstance(inner, ast.CallExpr) and not inner.module_path and inner.resolved_name is None
               and inner.name in ('array_map', 'array_filter')):
            parents.append(call)
            call, inner = inner, inner.arguments[0]
    arg = call.arguments[0]
    if not isinstance(arg, ast.NameExpr) or arg.name != name:
        return None
    call = _updated(call, arguments=[source, *call.arguments[1:]])
    for parent in reversed(parents):
        call = _updated(parent, arguments=[call, *parent.arguments[1:]])
    if measure is not None:
        call = _updated(measure, arguments=[call])
    if outer is not None:
        call = _updated(outer, arguments=[call])
    return _updated(statement, **{field: call})


def join_bindings(function):
    """Recover a nested expression from adjacent, single-use immutable lets.

    This step never skips a producer. The ordinary planner still decides
    which allocations can disappear. No expressions, statements or lifetime
    boundaries can intervene. Leave the checked tree intact for other users.
    """
    uses = None

    def visit(node):
        nonlocal uses
        if isinstance(node, ast.BlockStmt):
            out = []
            depth = 0
            for statement in node.statements:
                current = visit(statement)
                if out and depth < 12 and isinstance(out[-1], ast.VarDeclStmt) and not out[-1].mutable:
                    prev = out[-1]
                    init = prev.initializer
                    if (group_source(init) or is_join(init) or isinstance(init, ast.CallExpr) and not init.module_path
                            and init.resolved_name is None and init.name in (
                                'byte_array', 'array_map', 'array_filter', 'bytes_from')):
                        if uses is None:
                            uses = Counter(v.name for v in ast.walk(function.body)
                                           if isinstance(v, (ast.NameExpr, ast.AssignStmt, ast.AssignIndexStmt)))
                        if uses[prev.name] == 1:
                            joined = _consume(current, prev.name, init)
                            if joined is not None:
                                out[-1] = joined
                                depth += 1
                                continue
                depth = 0
                out.append(current)
            if len(out) != len(node.statements) or any(a is not b for a, b in zip(out, node.statements)):
                return _updated(node, statements=out)
        elif isinstance(node, (ast.WhileStmt, ast.ForStmt, ast.ForEachStmt, ast.MatchArm)):
            body = visit(node.body)
            if body is not node.body:
                return _updated(node, body=body)
        elif isinstance(node, ast.MatchStmt):
            arms = [visit(arm) for arm in node.arms]
            if any(a is not b for a, b in zip(arms, node.arms)):
                return _updated(node, arms=arms)
        elif isinstance(node, ast.IfStmt):
            yes, no = visit(node.then_branch), visit(node.else_branch)
            if yes is not node.then_branch or no is not node.else_branch:
                return _updated(node, then_branch=yes, else_branch=no)
        return node

    body = visit(function.body)
    return function if body is function.body else _updated(function, body=body)


def _simple(expr, proven, *, total):
    """No writes, allocations, I/O or early returns. Optionally no traps."""
    for node in ast.walk(expr):
        if isinstance(node, (ast.IntExpr, ast.BoolExpr, ast.FloatExpr, ast.StringExpr, ast.NameExpr,
                             ast.FieldExpr, ast.StructExpr, ast.VariantExpr, ast.IfExpr)):
            continue
        if isinstance(node, (ast.UnaryExpr, ast.BinaryExpr)):
            if node.inferred_type in ('String', 'Bytes'):
                return False
            if total and node.inferred_type in INTEGERS and id(node) not in proven:
                return False
            continue
        if isinstance(node, ast.CallExpr) and not node.module_path and node.resolved_name is None:
            if node.name in ('max', 'min', 'to_float', 'is_finite', 'encode_utf8'):
                continue
            if node.name == 'to_int' and node.arguments[0].inferred_type in NARROW:
                continue
            if node.inferred_type in NARROW and node.name == 'to_' + node.inferred_type.lower():
                if not total or id(node) in proven:
                    continue
            if node.name == 'len' and node.arguments[0].inferred_type in ('String', 'Bytes'):
                continue
            if not total and node.name in ('len', 'byte_at', 'abs'):
                continue
        if isinstance(node, ast.IndexExpr) and (not total or id(node) in proven):
            continue
        return False
    return True


def pipeline(call: ast.CallExpr, proven: set[int]) -> Pipeline | None:
    """Keep the largest safe suffix. The source is always evaluated once."""
    source = call.arguments[0]
    if not isinstance(source, ast.CallExpr):
        return None
    if call.name == 'len':
        if call.module_path or call.resolved_name is not None or not source.inferred_type.startswith('Array<'):
            return None
    elif group_source(source) and (call.array_lambda or call.array_callback):
        # No callback can observe or modify this private array. Yielding
        # an immutable view has no effects after validating the layout.
        return Pipeline(source, ())
    elif not call.array_lambda or not _simple(call.array_lambda.body, proven, total=False):
        return None
    if call.name == 'array_fold' and not _simple(call.arguments[1], proven, total=False):
        return None
    producers = []
    while (isinstance(source, ast.CallExpr) and source.name in ('array_filter', 'array_map')
           and source.array_lambda and _simple(source.array_lambda.body, proven, total=True)):
        producers.append(source)
        source = source.arguments[0]
    # byte_array normally makes a mutable copy. These operations neither
    # expose nor modify it, so a direct load from immutable Bytes suffices.
    if (isinstance(source, ast.CallExpr) and source.name == 'byte_array'
            and not source.module_path and source.resolved_name is None):
        source = source.arguments[0]
    elif not producers:
        return None
    return Pipeline(source, tuple(reversed(producers)))


def group_reduction(call, stages):
    """Identify a monotone sum of lengths or a count of immutable views."""
    fn = call.array_lambda
    if not fn or call.name != 'array_fold' or call.inferred_type != 'Int':
        return None
    body = fn.body
    if not isinstance(body, ast.BinaryExpr) or body.operator not in ('+', '-'):
        return None
    acc, item = fn.parameters

    def refers(node, param):
        return isinstance(node, ast.NameExpr) and node.name == param.name

    def measures(node, param):
        return (isinstance(node, ast.CallExpr) and node.name == 'len' and not node.module_path
                and node.resolved_name is None and refers(node.arguments[0], param))

    term = body.right
    if not refers(body.left, acc):
        if body.operator != '+' or not refers(body.right, acc):
            return None
        term = body.left
    op = 'sk_add' if body.operator == '+' else 'sk_sub'
    if not stages:
        if measures(term, item):
            return op, 'bytes'
        if isinstance(term, ast.IntExpr) and term.value == 1:
            return op, 'count'
    if len(stages) == 1 and stages[0][0].name == 'array_map' and refers(term, item):
        mapping = stages[0][0].array_lambda
        if measures(mapping.body, mapping.parameters[0]):
            return op, 'bytes'
    return None


def additive_range(call, proven, intervals):
    """Bound the change to an Int fold accumulator in one iteration."""
    if call.name != 'array_fold' or call.inferred_type != 'Int' or not call.array_lambda:
        return None
    fn = call.array_lambda
    body = fn.body
    if not (isinstance(body, ast.BinaryExpr) and body.operator in ('+', '-')
            and isinstance(body.left, ast.NameExpr) and body.left.name == fn.parameters[0].name
            and id(body) not in proven and _simple(body.right, proven, total=False)):
        return None
    interval = intervals.get(id(body.right))
    if interval is None:
        return None
    low, high = interval
    if body.operator == '-':
        low, high = -high, -low
    # Do not duplicate a loop if it could prove only a few iterations.
    if max(abs(low), abs(high)) > 1 << 48:
        return None
    return low, high
