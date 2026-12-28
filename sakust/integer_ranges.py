"""Prove when the normal result of one integer operation needs no runtime check.

Only immutable bindings feed the expression environment. Counted loops
can separately prove updates to scalar locals. Calls can resize arrays
and change their elements, so we never infer the value of a second load from
an earlier one. The emitter still evaluates both operands in source order.
"""

from dataclasses import fields
from typing import NamedTuple

from . import ast
from .array_bounds import ArrayBounds
from .integers import INTEGERS, NARROW
from .loop_ranges import LoopBounds


INT = (-(1 << 63), (1 << 63) - 1)
BINARY = {prefix + kind.lower() + order: NARROW[kind]
          for prefix in ('', 'get_') for order in ('le', 'be') for kind in ('U16', 'I16', 'U32', 'I32')}
REVERSE = {'<': '>', '<=': '>=', '>': '<', '>=': '<=', '==': '==', '!=': '!='}
NEGATE = {'<': '>=', '<=': '>', '>': '<=', '>=': '<', '==': '!=', '!=': '=='}


def _intersect(a, b):
    low, high = max(a[0], b[0]), min(a[1], b[1])
    # An empty range can indicate dead code or a guaranteed trap. Do not
    # rely on unreachability to discard any subsequent diagnostic.
    return (low, high) if low <= high else a


def _arithmetic(op, left, right):
    lo, hi = left
    a, b = right
    if op == '+':
        return lo + a, hi + b
    if op == '-':
        return lo - b, hi - a
    if op == '*':
        products = (lo * a, lo * b, hi * a, hi * b)
        return min(products), max(products)
    # C division and remainder both have undefined behavior for MIN / -1.
    if a <= 0 <= b or (lo == INT[0] and a <= -1 <= b):
        return None
    if op == '%':
        bound = max(abs(a), abs(b)) - 1
        return max(min(lo, 0), -bound), min(max(hi, 0), bound)
    if op == '/':
        def divide(x, y):
            quotient = abs(x) // abs(y)
            return -quotient if (x < 0) != (y < 0) else quotient
        values = (divide(lo, a), divide(lo, b), divide(hi, a), divide(hi, b))
        return min(values), max(values)
    return None


def _exits(block):
    return block and block.statements and isinstance(block.statements[-1], (ast.ReturnStmt, ast.BreakStmt, ast.ContinueStmt))


class _Fact(NamedTuple):
    interval: tuple[int, int]
    below: frozenset[str] = frozenset()  # strictly less than these array lengths


def proven_operations(function: ast.FunctionDecl, *, intervals=None, array_calls=None,
                      loop_guards=None, fixed_storage=None) -> set[int]:
    """Return AST identities, not names. A shadowed binding starts a new fact."""
    safe = set()
    bounds = {} if intervals is None else intervals
    elements = {}
    arrays = ArrayBounds(function)
    deferred = set()

    def in_bounds(name, index, env):
        lo, hi = value(index)
        if lo < 0 or name not in arrays.minimum:
            return False
        if hi < arrays.minimum[name]:
            return True
        return isinstance(index, ast.NameExpr) and index.name in env and name in env[index.name].below

    def value(expr):
        return bounds.get(id(expr), NARROW.get(expr.inferred_type, INT))

    loops = LoopBounds(arrays, value, INT)

    def checked_slot(node, name, *, repeated=False):
        safe.add(id(node))
        if fixed_storage is not None and (repeated or loops.stack) and name in arrays.fixed:
            fixed_storage.add(name)

    def refine(env, condition, truth):
        if isinstance(condition, ast.UnaryExpr) and condition.operator == '!':
            refine(env, condition.operand, not truth)
        if not isinstance(condition, ast.BinaryExpr):
            return
        op = condition.operator
        if op == ('&&' if truth else '||'):
            refine(env, condition.left, truth)
            refine(env, condition.right, truth)
        if op not in REVERSE or condition.left.inferred_type not in INTEGERS:
            return
        op = op if truth else NEGATE[op]
        x, y = condition.left, condition.right
        for target, other, test in ((x, y, op), (y, x, REVERSE[op])):
            if not isinstance(target, ast.NameExpr) or target.name not in env:
                continue
            (lo, hi), below = env[target.name]
            a, b = value(other)
            if test == '==':
                allowed = (a, b)
            elif test == '!=':
                if a != b:
                    continue
                allowed = (lo + (lo == a), hi - (hi == a))
            elif test in ('<', '<='):
                allowed = (lo, b - (test == '<'))
            else:
                allowed = (a + (test == '>'), hi)
            if test == '<':
                below |= arrays.lengths(other)
            env[target.name] = _Fact(_intersect((lo, hi), allowed), below)

    def result(node, env):
        kind = node.inferred_type
        limit = NARROW.get(kind, INT)
        if isinstance(node, ast.IntExpr) and node.value <= INT[1]:
            return node.value, node.value
        if isinstance(node, ast.NameExpr):
            return env[node.name].interval if node.name in env else limit
        if isinstance(node, ast.IfExpr):
            left, right = value(node.then_value), value(node.else_value)
            return min(left[0], right[0]), max(left[1], right[1])
        if isinstance(node, ast.CallExpr):
            if node.resolved_module_path == ('std', 'binary'):
                return BINARY.get(node.resolved_name, limit)
            if node.resolved_module_path == ('std', 'bits'):
                if node.resolved_name in ('high32', 'low32'):
                    return NARROW['U32']
                if node.resolved_name in ('popcount', 'leading_zeros', 'trailing_zeros'):
                    return 0, 64
            if node.resolved_name is not None or node.module_path:
                return limit
            if node.name == 'byte_at':
                return NARROW['U8']
            if node.name == 'len':
                size = loops.length(node.arguments[0])
                return 0, INT[1] if size is None else size
            if node.name == 'abs':
                return 0, INT[1]
            if node.name in ('min', 'max'):
                combine = min if node.name == 'min' else max
                a, b = map(value, node.arguments)
                return combine(a[0], b[0]), combine(a[1], b[1])
            if node.name == 'to_int' and node.arguments[0].inferred_type in NARROW:
                return value(node.arguments[0])
            if kind not in NARROW or node.name != 'to_' + kind.lower():
                return limit
            interval = value(node.arguments[0])
        elif isinstance(node, ast.UnaryExpr) and node.operator == '-':
            if isinstance(node.operand, ast.IntExpr) and node.operand.value == 1 << 63:
                return INT[0], INT[0]
            lo, hi = value(node.operand)
            interval = -hi, -lo
        elif isinstance(node, ast.BinaryExpr):
            interval = _arithmetic(node.operator, value(node.left), value(node.right))
            if interval is None:
                return limit
        else:
            return limit
        if limit[0] <= interval[0] and interval[1] <= limit[1]:
            safe.add(id(node))
        return _intersect(limit, interval)

    def visit(node, env):
        if isinstance(node, (tuple, list)):
            for item in node:
                visit(item, env)
        elif isinstance(node, ast.BlockStmt):
            visit(node.statements, env.copy())
        elif isinstance(node, ast.VarDeclStmt):
            visit(node.initializer, env)
            loops.bind(node)
            env.pop(node.name, None)
            if not node.mutable and node.resolved_type in INTEGERS:
                env[node.name] = _Fact(value(node.initializer))
        elif isinstance(node, ast.AssignStmt):
            visit(node.value, env)
            loops.assign(node)
        elif isinstance(node, (ast.IfStmt, ast.IfExpr)):
            visit(node.condition, env)
            yes, no = env.copy(), env.copy()
            refine(yes, node.condition, True)
            refine(no, node.condition, False)
            if isinstance(node, ast.IfStmt):
                visit(node.then_branch, yes)
                visit(node.else_branch, no)
                if _exits(node.then_branch):
                    env.update(no)
                elif _exits(node.else_branch):
                    env.update(yes)
            else:
                visit(node.then_value, yes)
                visit(node.else_value, no)
                if node.inferred_type in INTEGERS:
                    bounds[id(node)] = result(node, env)
        elif isinstance(node, ast.WhileStmt):
            visit(node.condition, env)
            loops.enter()
            visit(node.body, env)
            loops.leave(node, safe, loop_guards)
        elif isinstance(node, ast.ForStmt):
            visit(node.start, env)
            visit(node.end, env)
            inner = env.copy()
            interval = _intersect(INT, (value(node.start)[0], value(node.end)[1] - 1))
            inner[node.name] = _Fact(interval, arrays.lengths(node.end))
            loops.enter()
            visit(node.body, inner)
            loops.leave(node, safe, loop_guards)
        elif isinstance(node, ast.ForEachStmt):
            collection = node.collection
            if (array_calls is not None and isinstance(collection, ast.CallExpr) and not collection.module_path
                    and collection.resolved_name is None and collection.name == 'byte_array'):
                # A fresh mutable copy cannot escape through an iteration
                # variable of type U8. Only its immutable source is needed.
                array_calls.append(node)
            visit(node.collection, env)
            inner = env.copy()
            kind = node.collection.inferred_type
            inner.pop(node.name, None)
            inner.pop(node.value_name, None)
            below = frozenset()
            if isinstance(node.collection, ast.NameExpr) and node.collection.name in arrays.minimum:
                checked_slot(node, node.collection.name, repeated=True)
                below = frozenset((node.collection.name,))
            if node.value_name and not kind.startswith('Map<'):
                length = loops.length(node.collection)
                inner[node.name] = _Fact((0, (length or INT[1]) - 1), below)
            if kind in ('String', 'Bytes'):
                inner[node.value_name or node.name] = _Fact(NARROW['U8'])
            loops.enter()
            visit(node.body, inner)
            loops.leave(node, safe, loop_guards)
        elif isinstance(node, ast.MatchArm):
            inner = env.copy()
            inner.pop(node.binding, None)
            visit(node.body, inner)
        elif isinstance(node, ast.DeferStmt):
            # Only arguments are expressions at the defer site. The outer
            # call runs at scope exit with already captured values.
            deferred.add(id(node.call))
            visit(node.call, env)
        elif isinstance(node, ast.CallExpr) and node.array_lambda:
            if array_calls is not None and id(node) not in deferred:
                array_calls.append(node)
            # A nested map/filter result is fresh and not exposed to the
            # consumer. Its elements can have a tighter bound than their type.
            # Never carry this information through a mutable array binding.
            visit(node.arguments[:-1], env)
            fn = node.array_lambda
            inner = env.copy()
            for param in fn.parameters:
                inner.pop(param.name, None)
            item = fn.parameters[-1]
            if item.inferred_type in INTEGERS:
                interval = elements.get(id(node.arguments[0]), NARROW.get(item.inferred_type, INT))
                inner[item.name] = _Fact(interval)
            visit(fn.body, inner)
            if node.name == 'array_filter' and item.inferred_type in INTEGERS:
                # Only items for which this very invocation returned true
                # reach the next stage. Keep no relations to array lengths.
                refine(inner, fn.body, True)
                elements[id(node)] = inner[item.name].interval
            elif node.name == 'array_map' and fn.body.inferred_type in INTEGERS:
                elements[id(node)] = value(fn.body)
        elif isinstance(node, ast.LambdaExpr):
            inner = env.copy()
            for param in node.parameters:
                inner.pop(param.name, None)
            visit(node.body, inner)
        elif isinstance(node, (ast.Expr, ast.Stmt)):
            if (array_calls is not None and isinstance(node, ast.CallExpr) and id(node) not in deferred
                    and (node.array_callback or (node.name == 'len' and node.resolved_name is None and not node.module_path))):
                array_calls.append(node)
            for field in fields(node):
                if field.init:
                    visit(getattr(node, field.name), env)
            if isinstance(node, ast.Expr) and node.inferred_type in INTEGERS:
                bounds[id(node)] = result(node, env)
            if isinstance(node, ast.IndexExpr) and isinstance(node.target, ast.NameExpr):
                if in_bounds(node.target.name, node.index, env):
                    checked_slot(node, node.target.name)
            if isinstance(node, ast.AssignIndexStmt) and not node.is_map and in_bounds(node.name, node.index, env):
                checked_slot(node, node.name)

    visit(function.body, {p.name: _Fact(NARROW.get(p.resolved_type, INT)) for p in function.parameters
                          if p.resolved_type in INTEGERS})
    return safe
