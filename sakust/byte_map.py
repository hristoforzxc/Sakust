"""Specialize closed, total byte-to-byte functions over their entire domain.

Evaluate only a small integer/Bool language. Failure for even one possible
input leaves the original checked loop intact. This is independent of the
actual input distribution, including empty arrays and unseen byte values.
"""

import operator
from collections import Counter
from dataclasses import fields

from . import ast
from .integer_ranges import INT
from .integers import INTEGERS, NARROW


_BINARY = {'+': operator.add, '-': operator.sub, '*': operator.mul,
           '<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge,
           '==': operator.eq, '!=': operator.ne}


class _Unsupported(Exception):
    pass


def _checked(node, param, value):
    kind = node.inferred_type
    if kind != 'Bool' and kind not in INTEGERS:
        raise _Unsupported
    result = _evaluate(node, param, value)
    if kind == 'Bool':
        if type(result) is not bool:
            raise _Unsupported
    else:
        lo, hi = NARROW.get(kind, INT)
        if type(result) is not int or not lo <= result <= hi:
            raise _Unsupported
    return result


def _evaluate(node, param, value):
    if isinstance(node, (ast.IntExpr, ast.BoolExpr)):
        return node.value
    if isinstance(node, ast.NameExpr) and node.name == param:
        return value
    if isinstance(node, ast.UnaryExpr):
        if node.operator == '-' and isinstance(node.operand, ast.IntExpr) and node.operand.value == 1 << 63:
            return INT[0]
        arg = _checked(node.operand, param, value)
        if node.operator == '-':
            return -arg
        if node.operator == '!':
            return not arg
    if isinstance(node, ast.IfExpr):
        branch = node.then_value if _checked(node.condition, param, value) else node.else_value
        return _checked(branch, param, value)
    if isinstance(node, ast.BinaryExpr):
        a = _checked(node.left, param, value)
        op = node.operator
        if op == '&&':
            return a and _checked(node.right, param, value)
        if op == '||':
            return a or _checked(node.right, param, value)
        b = _checked(node.right, param, value)
        if op in _BINARY:
            return _BINARY[op](a, b)
        if op in ('/', '%') and b:
            # Truncate towards zero, never through Python floating point.
            q = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                q = -q
            return q if op == '/' else a - q * b
    if isinstance(node, ast.CallExpr) and not node.module_path and node.resolved_name is None:
        if node.name in ('min', 'max'):
            op = min if node.name == 'min' else max
            return op(*(_checked(x, param, value) for x in node.arguments))
        if node.name == 'abs':
            return abs(_checked(node.arguments[0], param, value))
        if (node.inferred_type in INTEGERS and node.name == 'to_' + node.inferred_type.lower()
                and node.arguments[0].inferred_type in INTEGERS):
            return _checked(node.arguments[0], param, value)
    raise _Unsupported


def byte_map(call, source_type, stages, signatures):
    """Return all 256 outputs for a private map, or None for a general loop."""
    if source_type not in ('Bytes', 'Array<U8>'):
        return None
    functions = []
    budget = 96
    for op in [*(op for op, _ in stages), call]:
        if op.name != 'array_map':
            return None
        if op.array_lambda:
            fn = op.array_lambda
            if fn.captures:
                return None
            body = fn.body
        elif op.array_callback:
            fn = signatures[op.array_callback].declaration
            if not fn.body or len(fn.body.statements) != 1 or not isinstance(fn.body.statements[0], ast.ReturnStmt):
                return None
            body = fn.body.statements[0].value
        else:
            return None
        for _ in ast.walk(body):
            budget -= 1
            if budget < 0:
                return None
        functions.append((body, fn.parameters[0].name))
    output = bytearray()
    try:
        for x in range(256):
            for body, param in functions:
                x = _checked(body, param, x)
            if not 0 <= x <= 255:
                return None
            output.append(x)
    except _Unsupported:
        return None
    return bytes(output)


def normalized_product(table):
    """Recognize floor((x * factor + bias) / 255) on the entire domain.

    factor is either a constant byte (determined at x=255) or x. Each
    observed output y gives the closed interval of legal integer biases
    [255*y - x*factor, 255*y - x*factor + 254]. Intersect all 256.
    """
    if table[0]:
        return None
    for square in (False, True):
        lo, hi = 0, 254
        for x, y in enumerate(table):
            delta = 255 * y - x * (x if square else table[255])
            lo, hi = max(lo, delta), min(hi, delta + 254)
            if lo > hi:
                break
        else:
            return square, table[255], lo
    return None


def product_plan(table):
    """Allow reversing either axis and shifting a normalized product.

    For an increasing map subtract its first output to obtain a function
    starting at zero. For a decreasing map use its distance below that
    first output. In byte arithmetic a - q == (q ^ 255) + (a + 1).
    Try both input orders to cover a square after an inversion as well.
    """
    for reverse, values in ((0, table), (255, table[::-1])):
        start = values[0]
        if start <= values[-1]:
            if min(values) < start:
                continue
            normalized = values if start == 0 else bytes(y - start for y in values)
            flip, shift = 0, start
        else:
            if max(values) > start:
                continue
            normalized = bytes(start - y for y in values)
            flip, shift = 255, (start + 1) & 255
        if product := normalized_product(normalized):
            return (*product, reverse, flip, shift)
    return None


def translation(table):
    """Recognize one conditional addition or XOR over an unsigned interval."""
    changed = [i for i, v in enumerate(table) if i != v]
    if not changed:
        return 'copy', 0, 255, 0
    if min(table) == max(table):
        return 'fill', 0, 255, table[0]
    lo, hi = changed[0], changed[-1]
    if hi - lo + 1 != len(changed):
        return None
    add = (table[lo] - lo) & 255
    if all((i + add) & 255 == table[i] for i in changed):
        return 'add', lo, hi, add
    mask = table[lo] ^ lo
    if all(i ^ mask == table[i] for i in changed):
        return 'xor', lo, hi, mask
    return None


def _builtin(expr, names):
    return (isinstance(expr, ast.CallExpr) and expr.name in names
            and not expr.module_path and expr.resolved_name is None)


# Only these calls guarantee a new, writable allocation for nonempty data.
# In particular, slice, encode_utf8 and arbitrary user calls may return views.
_FRESH = frozenset(('read_bytes', 'read_stdin_bytes', 'copy_bytes', 'bytes_from', 'take_bytes'))


def _input_result(expr):
    return (_builtin(expr, ('try_read_chunk', 'try_read_stdin_bytes', 'try_read_bytes'))
            or (isinstance(expr, ast.CallExpr) and expr.resolved_module_path == ('std', 'fs')
                and expr.resolved_name == 'read'))


def unique_inputs(function):
    """Find uniquely consumed byte stores, including immutable forwarders.

    A use inside a repeated region (including a lambda or while condition)
    must belong to the same iteration as the definition. More than one use
    is safe only when every pair belongs to mutually exclusive branches.
    Whole-record reads and retained aliases count. Reject shadowing.
    """
    declarations = Counter(p.name for p in function.parameters)
    bindings, uses = [], {}
    path = {}

    def reference(name, node, scope):
        refs = uses.setdefault(name, [])
        # Bound the pairwise check even on very large generated switch trees.
        if len(refs) <= 16:
            refs.append((id(node), scope, path.copy()))

    def visit(node, scope):
        if isinstance(node, (list, tuple)):
            for part in node:
                visit(part, scope)
            return
        if not isinstance(node, (ast.Expr, ast.Stmt, ast.MatchArm)):
            return
        if isinstance(node, ast.VarDeclStmt):
            declarations[node.name] += 1
            init = node.initializer
            if not node.mutable and (node.resolved_type == 'Bytes' or _input_result(init)):
                bindings.append((node.name, scope, init))
        elif isinstance(node, ast.FieldExpr) and isinstance(node.target, ast.NameExpr):
            # Reading a Chunk's status cannot publish its value. A whole
            # struct read is still counted by the NameExpr case below.
            if node.name not in ('ok', 'done', 'error'):
                reference(node.target.name, node, scope)
            return
        elif isinstance(node, ast.NameExpr):
            reference(node.name, node, scope)
            return
        elif isinstance(node, ast.MatchArm) and node.binding:
            declarations[node.binding] += 1
        if isinstance(node, (ast.IfStmt, ast.IfExpr, ast.MatchStmt)):
            if isinstance(node, ast.MatchStmt):
                visit(node.value, scope)
                arms = node.arms
            else:
                visit(node.condition, scope)
                arms = ((node.then_branch, node.else_branch) if isinstance(node, ast.IfStmt)
                        else (node.then_value, node.else_value))
            for index, arm in enumerate(arms):
                path[id(node)] = index
                visit(arm, scope)
            del path[id(node)]
            return
        if isinstance(node, (ast.WhileStmt, ast.ForEachStmt, ast.ForStmt, ast.LambdaExpr)):
            scope = id(node)
            if isinstance(node, ast.LambdaExpr):
                declarations.update(p.name for p in node.parameters)
            elif not isinstance(node, ast.WhileStmt):
                declarations[node.name] += 1
                if isinstance(node, ast.ForEachStmt) and node.value_name:
                    declarations[node.value_name] += 1
        for field in fields(node):
            if field.init:
                visit(getattr(node, field.name), scope)

    visit(function.body, None)
    unique = {}
    for name, scope, init in bindings:
        refs = uses.get(name, ())
        if declarations[name] != 1 or not 1 <= len(refs) <= 16:
            continue
        if any(region != scope for _, region, _ in refs):
            continue
        kind = 'fresh' if _builtin(init, _FRESH) else 'read' if _input_result(init) else unique.get(id(init))
        if not kind:
            continue
        for index, (ref, _, branch) in enumerate(refs):
            if all(any(k in other and other[k] != v for k, v in branch.items())
                   for j, (_, _, other) in enumerate(refs) if j != index):
                unique[ref] = kind
    return unique


class BytePlans:
    """Compose total byte maps, including small named Bytes -> Bytes helpers."""

    def __init__(self, signatures):
        self.signatures = signatures
        self.direct = {}
        self.helpers = {}
        self.function = None
        self.unique = None
        for key, sig in signatures.items():
            fn = sig.declaration
            if fn.type_parameters or not fn.body:
                continue
            if (len(fn.parameters) != 1 or fn.parameters[0].resolved_type != 'Bytes'
                    or fn.resolved_return_type != 'Bytes' or len(fn.body.statements) != 1):
                continue
            statement = fn.body.statements[0]
            if not isinstance(statement, ast.ReturnStmt):
                continue
            plan = self._direct(statement.value)
            if plan:
                source, table = plan
                if isinstance(source, ast.NameExpr) and source.name == fn.parameters[0].name:
                    self.helpers[key] = table

    def enter(self, function):
        self.function = function
        self.unique = None

    def _owned(self, source):
        if _builtin(source, _FRESH):
            return 'fresh'
        if isinstance(source, ast.FieldExpr):
            if source.name != 'value' or source.inferred_type != 'Bytes':
                return False
            if _input_result(source.target):
                return 'read'
        elif not isinstance(source, ast.NameExpr):
            return False
        # Most functions never apply a byte transform. Defer the use-count
        # traversal until a specific value might qualify for storage reuse.
        if self.unique is None:
            self.unique = unique_inputs(self.function)
        return self.unique.get(id(source))

    def _direct(self, node):
        if not _builtin(node, ('bytes_from',)):
            return None
        if id(node) not in self.direct:
            result = None
            source = node.arguments[0]
            ops = []
            while _builtin(source, ('array_map',)):
                ops.append(source)
                source = source.arguments[0]
            if ops:
                if _builtin(source, ('byte_array',)):
                    source = source.arguments[0]
                stages = [(op, ()) for op in reversed(ops[1:])]
                table = byte_map(ops[0], source.inferred_type, stages, self.signatures)
                if table is not None:
                    result = source, table
            self.direct[id(node)] = result
        return self.direct[id(node)]

    def transform(self, node):
        table = None
        source = node
        while isinstance(source, ast.CallExpr) and source.inferred_type == 'Bytes':
            if plan := self._direct(source):
                source, inner = plan
            else:
                key = source.resolved_module_path, source.resolved_name
                if key not in self.helpers:
                    break
                source, inner = source.arguments[0], self.helpers[key]
            table = inner if table is None else inner.translate(table)
        if table is None:
            return None
        owned = self._owned(source)
        if not owned and node.resolved_name and source is node.arguments[0]:
            # The helper already has its own fast path for shared input.
            return None
        return source, table, owned
