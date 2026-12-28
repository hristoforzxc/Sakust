"""Prove bounds for integer updates across a complete counted loop.

Sakust scalar locals have no writable aliases. Track every assignment to an
outer accumulator, including assignments in arms that can leave the loop.
A repeated inner region invalidates the enclosing analysis. The inner loop
can still use a bound relative to its own entry value.
"""

from dataclasses import dataclass, field
from itertools import islice

from . import ast
from .integers import INTEGERS, NARROW


@dataclass
class _Updates:
    initial: tuple[int, int]
    decrease: int = 0
    increase: int = 0
    operations: list[int] = field(default_factory=list)

    def add(self, expr, lo, hi):
        # Budget both directions independently. Counting mutually exclusive
        # statements together is conservative even on continue/break paths.
        self.decrease += max(0, -lo)
        self.increase += max(0, hi)
        self.operations.append(id(expr))


class LoopBounds:
    def __init__(self, arrays, value, int_range):
        self.arrays = arrays
        self.value = value
        self.int_range = int_range
        self.reads = {}
        self.lengths = {}
        self.locals = {}
        self.seeds = {}
        self.stack = []

    def _read(self, expr):
        if isinstance(expr, ast.NameExpr):
            return self.reads.get(expr.name)
        if isinstance(expr, ast.CallExpr):
            if ((expr.resolved_module_path == ('std', 'fs') and expr.resolved_name == 'read')
                    or (expr.resolved_name is None and not expr.module_path and expr.name == 'try_read_chunk')):
                # sk_stream_read returns at most the requested bytes. Even a
                # failed or invalid request leaves an empty value.
                low, high = self.value(expr.arguments[-1])
                return 0 if low > 16777216 else min(16777216, max(0, high))
        return None

    def length(self, expr):
        if isinstance(expr, ast.NameExpr):
            return self.lengths.get(expr.name)
        if isinstance(expr, ast.FieldExpr) and expr.name == 'value' and expr.inferred_type == 'Bytes':
            return self._read(expr.target)
        if isinstance(expr, ast.ArrayExpr):
            return len(expr.elements)
        if isinstance(expr, ast.StringExpr):
            return len(expr.value.encode('utf-8'))
        if isinstance(expr, ast.CallExpr):
            if expr.resolved_module_path == ('std', 'binary') and expr.resolved_name == 'records':
                src, width = expr.arguments
                size = self.length(src)
                # Invalid widths and partial records trap before iteration.
                if size is not None:
                    return size // max(1, self.value(width)[0])
            if expr.resolved_name is None and not expr.module_path:
                if expr.name in ('byte_array', 'bytes_from', 'encode_utf8', 'copy_bytes'):
                    return self.length(expr.arguments[0])
                if expr.name == 'array_filled':
                    return max(0, self.value(expr.arguments[0])[1])
        return None

    def bind(self, node):
        name, kind, source = node.name, node.resolved_type, node.initializer
        # Use names only for declarations with no shadowing anywhere in the
        # function, including parameters, loop indices, arms and lambdas.
        if self.arrays.declarations[name] != 1:
            return
        if name in self.arrays.fixed:
            self.lengths[name] = self.length(source)
        elif node.mutable:
            if kind in INTEGERS:
                self.locals[name] = len(self.stack), NARROW.get(kind, self.int_range)
                self.seeds[name] = self.value(source)
        elif kind in ('Bytes', 'String'):
            self.lengths[name] = self.length(source)
        elif (size := self._read(source)) is not None:
            self.reads[name] = size
        # A let alone does not prove a stable length for a named array.

    def enter(self):
        if self.stack:
            self.stack[-1] = None
        self.stack.append({})

    def assign(self, node):
        name, expr = node.name, node.value
        seed = self.seeds.pop(name, None)
        if not self.stack or self.stack[-1] is None or name not in self.locals:
            return
        depth, limit = self.locals[name]
        if depth == len(self.stack):
            return  # Declared inside this loop, never available at entry.
        changes = self.stack[-1]
        if name not in changes:
            # An enclosing loop could already have changed an older seed on
            # its previous iteration, even at the first textual assignment.
            initial = seed if seed is not None and depth + 1 == len(self.stack) else limit
            changes[name] = _Updates(initial)
        update = changes[name]
        if update is None:
            return
        if isinstance(expr, ast.BinaryExpr) and expr.operator in ('+', '-'):
            if isinstance(expr.left, ast.NameExpr) and expr.left.name == name:
                lo, hi = self.value(expr.right)
                if expr.operator == '-':
                    lo, hi = -hi, -lo
                update.add(expr, lo, hi)
                return
            if expr.operator == '+' and isinstance(expr.right, ast.NameExpr) and expr.right.name == name:
                update.add(expr, *self.value(expr.left))
                return
        changes[name] = None  # An unrelated store invalidates every update.

    def leave(self, node, safe, guards):
        changes = self.stack.pop()
        if not changes or isinstance(node, ast.WhileStmt):
            return
        if isinstance(node, ast.ForStmt):
            count = self.value(node.end)[1] - self.value(node.start)[0]
        else:
            count = self.length(node.collection)
        if count is None or count <= 0:
            return
        tests = []
        for name, update in changes.items():
            if update is None:
                continue
            _, (low, high) = self.locals[name]
            lower = low + count * update.decrease
            upper = high - count * update.increase
            if lower > upper:
                continue
            a, b = update.initial
            if lower <= a and b <= upper:
                safe.update(update.operations)
            elif guards is not None and count >= 16 and a <= upper and b >= lower:
                tests.append((name, lower if a < lower else None, upper if upper < b else None, update.operations))
        # Bound code growth. Only innermost loops with a small body qualify.
        if tests and next(islice(ast.walk(node), 256, None), None) is None:
            guards[id(node)] = tests
