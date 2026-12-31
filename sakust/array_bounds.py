"""Length relations for array bounds checks in checked Sakust code.

A successful element store never shortens its target. Operations that grow
storage require code generation to fetch the data pointer *after*
evaluating the index and the value. A call can shorten an array through an
alias, including a field in another argument or a deferred invocation.
"""

from collections import Counter, defaultdict

from . import ast


def _builtin(expr, name):
    return (isinstance(expr, ast.CallExpr) and expr.name == name
            and not expr.module_path and expr.resolved_name is None)


class ArrayBounds:
    """Find array bindings whose length cannot decrease during this call."""

    def __init__(self, function: ast.FunctionDecl):
        declarations = Counter(p.name for p in function.parameters)
        arrays = {p.name: None for p in function.parameters if p.resolved_type.startswith('Array<')}
        immutable = {p.name for p in function.parameters}
        assigned = set()
        references = defaultdict(set)
        local_uses = set()
        growing = set()
        lengths = {}
        may_shrink = False
        for node in ast.walk(function.body):
            if isinstance(node, ast.VarDeclStmt):
                declarations[node.name] += 1
                if node.resolved_type.startswith('Array<'):
                    arrays[node.name] = node.initializer
                if not node.mutable:
                    immutable.add(node.name)
                    if _builtin(node.initializer, 'len'):
                        lengths[node.name] = node.initializer.arguments[0]
            elif isinstance(node, ast.AssignStmt):
                assigned.add(node.name)
            elif isinstance(node, ast.ForStmt):
                declarations[node.name] += 1
                immutable.add(node.name)
            elif isinstance(node, ast.ForEachStmt):
                declarations[node.name] += 1
                if node.value_name:
                    declarations[node.value_name] += 1
                local_uses.add(id(node.collection))
            elif isinstance(node, ast.MatchArm) and node.binding:
                declarations[node.binding] += 1
            elif isinstance(node, ast.LambdaExpr):
                declarations.update(p.name for p in node.parameters)
            elif isinstance(node, ast.NameExpr) and (node.inferred_type or '').startswith('Array<'):
                references[node.name].add(id(node))
            elif isinstance(node, ast.IndexExpr):
                local_uses.add(id(node.target))
            elif isinstance(node, ast.CallExpr):
                if (node.resolved_name is not None or node.module_path or node.array_callback is not None
                        or node.name in ('pop', 'clear', 'take_bytes')):
                    may_shrink = True
                elif node.name in ('len', 'push', 'reserve', 'bytes_from', 'copy_into', 'append_from'):
                    local_uses.add(id(node.arguments[0]))
                    if node.name in ('push', 'reserve', 'append_from'):
                        growing.add(id(node.arguments[0]))
                    if node.name in ('copy_into', 'append_from'):
                        source = 2 if node.name == 'copy_into' else 1
                        local_uses.add(id(node.arguments[source]))

        # Names are safe keys only for bindings with one declaration in the
        # entire function. Ignore shadowed array and length names completely.
        self.declarations = declarations
        self.minimum = {}
        self.fixed = set()
        self.sizes = defaultdict(set)
        for name, init in arrays.items():
            if declarations[name] != 1 or name in assigned:
                continue
            literal = isinstance(init, ast.ArrayExpr)
            filled = _builtin(init, 'array_filled')
            records = (isinstance(init, ast.CallExpr) and init.resolved_module_path == ('std', 'binary')
                       and init.resolved_name == 'records')
            fresh = literal or filled or records or _builtin(init, 'byte_array')
            private = fresh and references[name] <= local_uses
            if may_shrink and not private:
                continue
            # A non-escaping allocation with no resizing operations keeps
            # both its length and its data address. copy_into and element
            # assignments change contents only. The GC never moves arrays.
            if private and references[name].isdisjoint(growing):
                self.fixed.add(name)
            self.minimum[name] = len(init.elements) if literal else 0
            if filled:
                size = init.arguments[0]
                if isinstance(size, ast.IntExpr):
                    self.minimum[name] = size.value
                elif isinstance(size, ast.NameExpr) and declarations[size.name] == 1 and size.name in immutable:
                    self.sizes[size.name].add(name)
        for size, expr in lengths.items():
            if declarations[size] == 1 and isinstance(expr, ast.NameExpr) and expr.name in self.minimum:
                self.sizes[size].add(expr.name)

    def lengths(self, expr: ast.Expr) -> frozenset[str]:
        """Return arrays whose current length is at least the given value."""
        if isinstance(expr, ast.NameExpr):
            return frozenset(self.sizes.get(expr.name, ()))
        if _builtin(expr, 'len'):
            target = expr.arguments[0]
            if isinstance(target, ast.NameExpr) and target.name in self.minimum:
                return frozenset((target.name,))
        if _builtin(expr, 'min'):
            a, b = expr.arguments
            return self.lengths(a) | self.lengths(b)
        return frozenset()
