"""Recognize an affine sum of bytes inside a proven additive prefix.

A filter may select an inclusive interval of the original byte values.
A map may change the slope or intercept. This analysis never guesses which
side of an expression is the element and never evaluates a capture again.
"""

from typing import NamedTuple

from . import ast
from .integers import INTEGERS


class ByteFold(NamedTuple):
    low: str
    high: str
    scale: int
    offset: int


def _term(expr, param, form, proven):
    """Return (a, b) if the expression equals a * original_byte + b."""
    if expr.inferred_type not in INTEGERS:
        return None
    if isinstance(expr, ast.IntExpr):
        return 0, expr.value
    if isinstance(expr, ast.NameExpr) and expr.name == param:
        return form
    if (isinstance(expr, ast.CallExpr) and not expr.module_path and expr.resolved_name is None
            and expr.name == 'to_int' and expr.arguments[0].inferred_type in INTEGERS):
        return _term(expr.arguments[0], param, form, proven)
    if id(expr) not in proven:
        return None
    if isinstance(expr, ast.UnaryExpr) and expr.operator == '-':
        term = _term(expr.operand, param, form, proven)
        return (-term[0], -term[1]) if term else None
    if not isinstance(expr, ast.BinaryExpr) or expr.operator not in ('+', '-', '*'):
        return None
    left = _term(expr.left, param, form, proven)
    right = _term(expr.right, param, form, proven)
    if left is None or right is None:
        return None
    a, b = left
    c, d = right
    if expr.operator == '*':
        return None if a and c else (a * d + b * c, b * d)
    if expr.operator == '-':
        return a - c, b - d
    return a + c, b + d


def _limits(node, param, captures, proven, *, negate=False):
    if isinstance(node, ast.UnaryExpr) and node.operator == '!':
        return _limits(node.operand, param, captures, proven, negate=not negate)
    if not isinstance(node, ast.BinaryExpr):
        return None
    if node.operator == ('||' if negate else '&&'):
        left = _limits(node.left, param, captures, proven, negate=negate)
        right = _limits(node.right, param, captures, proven, negate=negate)
        return left + right if left and right else None
    reverse = {'<': '>', '>': '<', '<=': '>=', '>=': '<=', '==': '=='}
    op = node.operator
    if negate:
        op = {'<': '>=', '>': '<=', '<=': '>', '>=': '<', '!=': '=='}.get(op)
    if op not in reverse:
        return None
    x, y = node.left, node.right
    if _term(x, param, (1, 0), proven) != (1, 0):
        if _term(y, param, (1, 0), proven) != (1, 0):
            return None
        y, op = x, reverse[op]
    if isinstance(y, ast.IntExpr) and y.value < 1 << 63:
        bound = f'INT64_C({y.value})'
    elif isinstance(y, ast.NameExpr) and y.name in captures:
        bound = captures[y.name]
    else:
        return None
    return [(op, f'sk_byte_bound({bound})')]


def _reduction(bounds, term, op):
    if term is None:
        return None
    a, b = term
    if max(abs(a), abs(b)) >= 1 << 63:
        return None
    if op == '-':
        a, b = -a, -b
    low, high = '0', '255'
    for op, bound in bounds:
        if op in ('>', '>=', '=='):
            low = f'sk_max({low}, {bound}{" + 1" if op == ">" else ""})'
        if op in ('<', '<=', '=='):
            high = f'sk_min({high}, {bound}{" - 1" if op == "<" else ""})'
    return ByteFold(low, high, a, b)


def byte_fold(call, source_type, stages, proven):
    """For use only after additive_range has proved a safe prefix."""
    if source_type not in ('Bytes', 'Array<U8>'):
        return None
    form = (1, 0)
    limits = []
    for stage, slots in stages:
        fn = stage.array_lambda
        param = fn.parameters[0].name
        if stage.name == 'array_map':
            form = _term(fn.body, param, form, proven)
            if form is None:
                return None
        else:
            if form != (1, 0):
                return None
            captures = {v.name: s for v, s in zip(fn.captures, slots, strict=True)}
            bounds = _limits(fn.body, param, captures, proven)
            if not bounds:
                return None
            limits.extend(bounds)
    if call.name == 'len':
        return _reduction(limits, (0, 1), '+')
    fn = call.array_lambda
    term = _term(fn.body.right, fn.parameters[1].name, form, proven)
    return _reduction(limits, term, fn.body.operator)


def byte_test(call, source_type, stages, slots, proven):
    """Return the band and whether the first counterexample lies inside it."""
    if source_type not in ('Bytes', 'Array<U8>') or not call.array_lambda:
        return None
    # A filter changes the domain of a universal quantifier. Keep the
    # ordinary short-circuit loop when a stage discards or remaps bytes.
    for stage, _ in stages:
        fn = stage.array_lambda
        if stage.name != 'array_map' or _term(fn.body, fn.parameters[0].name, (1, 0), proven) != (1, 0):
            return None
    fn = call.array_lambda
    captures = {v.name: s for v, s in zip(fn.captures, slots, strict=True)}
    for negate in (False, True):
        bounds = _limits(fn.body, fn.parameters[0].name, captures, proven, negate=negate)
        if bounds:
            band = _reduction(bounds, (0, 1), '+')
            inside = (call.name == 'array_any') != negate
            return band, inside
    return None


def byte_loop(loop, proven):
    """Recognize a single accumulation, optionally guarded by a byte test.

    Only the accumulator may change. An index, the current byte or the
    accumulator itself must never be mistaken for an invariant threshold.
    """
    if loop.collection.inferred_type not in ('String', 'Bytes', 'Array<U8>'):
        return None
    body = loop.body.statements
    tests = []
    while body and isinstance(body[0], ast.IfStmt):
        branch = body[0]
        inner = branch.then_branch.statements
        if branch.else_branch or not inner:
            return None
        skip = len(inner) == 1 and isinstance(inner[0], ast.ContinueStmt)
        if not skip and len(body) != 1:
            return None
        tests.append((branch.condition, skip))
        body = body[1:] if skip else inner
    if len(body) != 1 or not isinstance(body[0], ast.AssignStmt):
        return None
    update = body[0]
    expr = update.value
    if not (isinstance(expr, ast.BinaryExpr) and expr.operator in ('+', '-') and expr.inferred_type == 'Int'):
        return None
    acc, rhs = expr.left, expr.right
    if not isinstance(acc, ast.NameExpr) or acc.name != update.name:
        if expr.operator != '+' or not isinstance(rhs, ast.NameExpr) or rhs.name != update.name:
            return None
        rhs = expr.left
    item = loop.value_name or loop.name
    term = _term(rhs, item, (1, 0), proven)
    if term is None:
        return None
    changing = {loop.name, item, update.name}
    limits = []
    for condition, skip in tests:
        captures = {v.name: f'sk_v_{v.name}' for v in ast.walk(condition)
                    if isinstance(v, ast.NameExpr) and v.name not in changing}
        bounds = _limits(condition, item, captures, proven, negate=skip)
        if not bounds:
            return None
        limits.extend(bounds)
    vector = _reduction(limits, term, expr.operator)
    if vector is None:
        return None
    # A filtered-out byte contributes zero. Bound every prefix over the
    # full byte domain, independently of the actual thresholds at run time.
    extremes = (0, vector.offset, 255 * vector.scale + vector.offset)
    if max(map(abs, extremes)) > 1 << 48:
        return None
    return update.name, vector, (min(extremes), max(extremes))
