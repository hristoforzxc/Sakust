from __future__ import annotations

import math
from collections import deque
from collections.abc import Iterable
from copy import copy, deepcopy
from dataclasses import dataclass
from enum import Flag, auto

from . import ast
from .integers import INTEGERS, NARROW
from .source import CompileError, SourceFile, Span
from .stdlib import NATIVE_MODULES, SERIAL_HANDLES, WORKER_MODULES

RESULT_TYPES = {"IoResult": "String", "IntResult": "Int", "FloatResult": "Float",
                "LineResult": "String", "BytesResult": "Bytes",
                **{kind + 'Result': kind for kind in NARROW}}
SUPPORTED_TYPES = frozenset({*INTEGERS, "Float", "Bool", "String", "Bytes", "Unit", *RESULT_TYPES})
MAX_INT = 2**63 - 1
CONSTRAINTS = {
    "Number": INTEGERS | {"Float"},
    "Ordered": INTEGERS | {"Float", "String"},
    "Equatable": INTEGERS | {"Float", "String", "Bool", "Bytes"},
}
BUILTIN_SIGNATURES = {
    "len": ("Int", ("String",)),
    "byte_at": ("Int", ("String", "Int")),
    "utf8_char": ("String", ("Int",)),
    "copy_text": ("String", ("String",)),
    "bytes_from": ("Bytes", ("Array<Int>",)),
    "byte_array": ("Array<U8>", ("Bytes",)),
    "copy_bytes": ("Bytes", ("Bytes",)),
    "encode_utf8": ("Bytes", ("String",)),
    "decode_utf8": ("String", ("Bytes",)),
    "try_decode_utf8": ("IoResult", ("Bytes",)),
    "read_bytes": ("Bytes", ("String",)),
    "try_read_bytes": ("BytesResult", ("String",)),
    "read_stdin_bytes": ("Bytes", ()),
    "try_read_stdin_bytes": ("BytesResult", ()),
    "try_read_chunk": ("BytesResult", ("Int",)),
    "write_bytes": ("Unit", ("String", "Bytes")),
    "try_write_bytes": ("IoResult", ("String", "Bytes")),
    "write_stdout_bytes": ("Unit", ("Bytes",)),
    "slice": ("String", ("String", "Int", "Int")),
    "trim": ("String", ("String",)),
    "words": ("Array<String>", ("String",)),
    "lines": ("Array<String>", ("String",)),
    "replace": ("String", ("String", "String", "String")),
    "split": ("Array<String>", ("String", "String")),
    "join": ("String", ("Array<String>", "String")),
    "arg_count": ("Int", ()),
    "arg_at": ("String", ("Int",)),
    "read_text": ("String", ("String",)),
    "write_text": ("Unit", ("String", "String")),
    "try_read_text": ("IoResult", ("String",)),
    "try_write_text": ("IoResult", ("String", "String")),
    "read_stdin": ("String", ()),
    "try_read_stdin": ("IoResult", ()),
    "try_read_line": ("LineResult", ()),
    "try_read_line_limit": ("LineResult", ("Int",)),
    "write_stdout": ("Unit", ("String",)),
    "flush_stdout": ("Unit", ()),
    "assert": ("Unit", ("Bool", "String")),
    "eprint": ("Unit", ("String",)),
    "parse_int": ("Int", ("String",)),
    "try_parse_int": ("IntResult", ("String",)),
    "parse_float": ("Float", ("String",)),
    "try_parse_float": ("FloatResult", ("String",)),
    "float_text": ("String", ("Float",)),
    "to_float": ("Float", ("Int",)),
    "to_int": ("Int", ("Float",)),
    **{'to_' + t.lower(): (t, ('Int',)) for t in NARROW},
    **{'try_to_' + t.lower(): (t + 'Result', ('Int',)) for t in NARROW},
    "try_to_int": ("IntResult", ("Float",)),
    "is_finite": ("Bool", ("Float",)),
    "abs": ("Int", ("Int",)),
    "min": ("Int", ("Int", "Int")),
    "max": ("Int", ("Int", "Int")),
    "sqrt": ("Float", ("Float",)),
}
ARRAY_BUILTIN_NAMES = frozenset(("push", "pop", "reserve", "clear", "take_bytes", "copy_into", "append_from"))
ARRAY_OPERATIONS = frozenset(("array_map", "array_filter", "array_fold", "array_any", "array_all"))
MAP_BUILTIN_NAMES = frozenset(("has", "get_or", "map_remove"))
BUILTIN_NAMES = frozenset(("print", "str", "array_filled", "parallel_map", "parallel_serve", "parallel_accept", "task_start", *BUILTIN_SIGNATURES,
                           *ARRAY_BUILTIN_NAMES, *ARRAY_OPERATIONS, *MAP_BUILTIN_NAMES))

# Stdin has a shared cursor. Workers return values to the caller for ordered
# output; only the caller can write files, print or start another batch.
SERIAL_BUILTINS = frozenset({
    'print', 'eprint', 'write_stdout', 'write_stdout_bytes', 'flush_stdout', 'write_text', 'try_write_text',
    'write_bytes', 'try_write_bytes', 'read_stdin', 'try_read_stdin', 'read_stdin_bytes',
    'try_read_stdin_bytes', 'try_read_chunk', 'try_read_line', 'try_read_line_limit',
})
FunctionKey = tuple[tuple[str, ...], str]


def _one_edit(a: str, b: str) -> bool:
    """One insertion, deletion, replacement or adjacent transposition."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return (a[i + 1:] == b[i + 1:] or
            (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]))


def _name_hint(name: str, choices: Iterable[str]) -> tuple[str, str] | None:
    # A typo should have one clear correction, independent of declaration order.
    if len(name) < 3:
        return None
    best = None
    for choice in choices:
        if choice != best and len(choice) >= 3 and _one_edit(name, choice):
            if best is not None:
                return None
            best = choice
    return (name, best) if best else None


def _type_parts(type_name: str) -> tuple[str, tuple[str, ...]]:
    """Split a canonical named type only at its outermost argument separators."""
    base, opening, rest = type_name.partition("<")
    if not opening:
        return base, ()
    arguments = []
    start = 0
    depth = 0
    for i, char in enumerate(rest[:-1]):
        if char == "," and depth == 0:
            arguments.append(rest[start:i].lstrip())
            start = i + 1
        depth += (char == "<") - (char == ">")
    arguments.append(rest[start:-1].lstrip())
    return base, tuple(arguments)


def _applied_type(base: str, arguments: tuple[str, ...]) -> str:
    return f"{base}<{', '.join(arguments)}>" if arguments else base


def map_types(type_name: str | None) -> tuple[str, str] | None:
    if type_name is None or not type_name.startswith("Map<"):
        return None
    key, value = _type_parts(type_name)[1]
    return key, value


@dataclass(frozen=True, slots=True)
class FunctionSignature:
    parameters: tuple[str, ...]
    return_type: str
    declaration: ast.FunctionDecl


@dataclass(frozen=True, slots=True)
class CheckedProgram:
    program: ast.Program
    signatures: dict[tuple[tuple[str, ...], str], FunctionSignature]
    struct_layouts: dict[str, ast.StructDecl]
    parallel_workers: tuple[FunctionKey, ...] = ()
    server_handlers: tuple[FunctionKey, ...] = ()

    @property
    def threaded(self) -> bool:
        return bool(self.parallel_workers or self.server_handlers or
                    any(m.module_path == ('std', 'task') for m in self.program.modules))


@dataclass(frozen=True, slots=True)
class Variable:
    type_name: str
    mutable: bool
    declaration: Span
    elements_mutable: bool = False


LocalBindings = dict[str, dict[Span, Variable]]


class _Flow(Flag):
    # Track only the two ways to reach code after a statement or its loop.
    # A return and a continue both stop the block without exiting via break.
    STOP = 0
    NEXT = auto()
    BREAK = auto()


class TypeChecker:
    def __init__(self, source: SourceFile, *, locals_index: LocalBindings | None = None):
        self.source = source
        self.locals_index = locals_index
        self.current_source = source
        self.current_module_path: tuple[str, ...] = ()
        self.modules: dict[tuple[str, ...], ast.Module] = {}
        self.imports: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
        self.signatures: dict[tuple[tuple[str, ...], str], FunctionSignature] = {}
        self.structs: dict[str, ast.StructDecl] = {}
        self.layouts: dict[str, ast.StructDecl] = {}
        self.scopes: list[dict[str, Variable]] = []
        self.lambda_scopes: list[tuple[int, dict[str, ast.NameExpr]]] = []
        self.type_bindings: dict[str, str] = {}
        self.current_template: str | None = None
        self.constraints: dict[str, str] = {}
        self.type_flows: dict[tuple[str, ...], list[tuple[tuple[str, ...], bool]]] = {}
        self.pending: deque[tuple[ast.FunctionDecl, dict[str, str]]] = deque()
        self.worker_checks: dict[tuple[str, FunctionKey], tuple[SourceFile, Span]] = {}
        self.parallel_workers: dict[FunctionKey, None] = {}
        self.server_handlers: dict[FunctionKey, None] = {}
        self.return_type = "Unit"
        self.loop_depth = 0

    def _check_declarations(self, program: ast.Program) -> None:
        """Resolve the shared declaration environment before checking any function bodies."""
        self.signatures = {}
        self.type_bindings = {}
        self.type_flows.clear()
        self.pending.clear()
        self.worker_checks.clear()
        self.parallel_workers.clear()
        self.server_handlers.clear()
        self.modules = {module.module_path: module for module in program.modules}
        self.imports = {
            module.module_path: {module_import.module_path for module_import in module.imports}
            for module in program.modules
        }
        self.structs = {}
        self.layouts = {}
        root_module = self.modules.get(())
        if root_module is None:
            self._fail(self._eof_span(), "program has no root module")

        for module in program.modules:
            for struct in module.structs:
                if struct.name in RESULT_TYPES and not struct.is_builtin:
                    self.current_source = module.source
                    self._fail(struct.name_span or struct.span, f"'{struct.name}' is reserved")

        result_span = Span(len(root_module.source.text), len(root_module.source.text))
        for name, value_type in RESULT_TYPES.items():
            if any(struct.is_builtin and struct.name == name for struct in root_module.structs):
                continue
            fields = [
                ast.StructField("ok", "Bool", result_span),
                ast.StructField("value", value_type, result_span),
                ast.StructField("error", "String", result_span),
            ]
            if name == "LineResult":
                fields.append(ast.StructField("done", "Bool", result_span))
            root_module.structs.append(
                ast.StructDecl(
                    name=name,
                    fields=fields,
                    span=result_span,
                    is_public=True,
                    name_span=result_span,
                    is_builtin=True,
                )
            )

        for module in program.modules:
            self.current_source = module.source
            self.current_module_path = module.module_path
            for struct in module.structs:
                type_name = self._struct_type_name(struct.module_path, struct.name)
                if type_name in self.structs:
                    self._fail(struct.name_span or struct.span, f"{struct.kind} '{struct.name}' is already declared")
                self.structs[type_name] = struct

        for struct in self.structs.values():
            self.current_source = self.modules[struct.module_path].source
            self.current_module_path = struct.module_path
            self.type_bindings = self._template_bindings(struct)
            field_names: set[str] = set()
            wire_names: set[str] = set()
            for field in struct.fields:
                if field.name in field_names:
                    if struct.is_enum:
                        self._fail(field.span, f"duplicate variant '{field.name}' in enum '{struct.name}'")
                    self._fail(field.span, f"field '{field.name}' is already declared in struct '{struct.name}'")
                field_names.add(field.name)
                for key in field.wire_names:
                    if key in wire_names:
                        self._fail(field.span, f"duplicate JSON field name {key!r} in struct '{struct.name}'")
                    wire_names.add(key)
                if field.type_name is None:
                    field.resolved_type = 'Unit'
                    continue
                field.resolved_type = self._resolve_type(field.type_name, field.span)
                if field.resolved_type == "Unit":
                    if struct.is_enum:
                        self._fail(field.span, 'a variant payload cannot be Unit; omit the parentheses')
                    self._fail(field.span, "struct fields cannot have type Unit")
                if struct.type_parameters:
                    self._record_field_flows(struct, field.resolved_type, field.span)

        # Resolve forward references before expanding any fields. Even unused
        # templates need a finite layout when their parameters are left symbolic.
        self.type_flows.clear()
        for base, struct in self.structs.items():
            # Unlike the results named by the C runtime, the fixed-width
            # conversion results need a layout only upon first use.
            if struct.is_builtin and RESULT_TYPES[base] in NARROW:
                continue
            self.current_source = self.modules[struct.module_path].source
            args = tuple(self._template_bindings(struct).values())
            self._ensure_type(_applied_type(base, args), struct.span)
        self._order_struct_layouts()

        # A loose module opened in the editor or checked as a test file has
        # no import path of its own. It can still declare public exports.
        root_has_main = any(f.name == 'main' for f in root_module.functions)
        externs = {}
        for module in program.modules:
            self.current_source = module.source
            self.current_module_path = module.module_path
            for function in module.functions:
                key = (module.module_path, function.name)
                if key in self.signatures:
                    self._fail(function.span, f"function '{function.name}' is already declared")
                if function.name in BUILTIN_NAMES and (
                        not function.is_public or (not module.module_path and root_has_main)):
                    self._fail(function.span, f"'{function.name}' is reserved for a built-in function")
                if key == ((), "main") and function.type_parameters:
                    self._fail(function.name_span or function.span, "'main' cannot be generic")
                if function.body is None and module.module_path not in NATIVE_MODULES:
                    location = function.name_span or function.span
                    if key == ((), 'main'):
                        self._fail(location, "'main' cannot be extern")
                    if function.type_parameters:
                        self._fail(location, 'extern functions cannot be generic')
                    scalar = (*INTEGERS, 'Float', 'Bool')
                    for parameter in function.parameters:
                        if parameter.type_name not in (*scalar, 'String', 'Bytes'):
                            self._fail(parameter.span, f'unsupported extern parameter type {parameter.type_name}')
                    if function.return_type not in (*scalar, 'Unit'):
                        self._fail(location, f'unsupported extern return type {function.return_type}')
                    signature = tuple(p.type_name for p in function.parameters), function.return_type
                    if externs.setdefault(function.name, signature) != signature:
                        self._fail(location, f"conflicting extern declarations for '{function.name}'")
                self.type_bindings = self._template_bindings(function)
                for constraint in function.constraints.values():
                    if constraint not in CONSTRAINTS:
                        self._fail(function.name_span, f"unknown constraint '{constraint}'")
                for parameter in function.parameters:
                    parameter.resolved_type = self._require_known_type(
                        parameter.type_name, parameter.span
                    )
                    if parameter.resolved_type == "Unit":
                        self._fail(parameter.span, "parameters cannot have type Unit")
                function.resolved_return_type = self._require_known_type(
                    function.return_type, function.span
                )
                if function.type_parameters:
                    types = [p.resolved_type for p in function.parameters] + [function.resolved_return_type]
                    used = {leaf for t in types for leaf in self._type_leaves(t)}
                    for name, variable in self.type_bindings.items():
                        if variable not in used:
                            self._fail(
                                function.name_span or function.span,
                                f"cannot infer type parameter '{name}'; it must appear in the signature",
                            )
                self.signatures[key] = FunctionSignature(
                    tuple(parameter.resolved_type for parameter in function.parameters),
                    function.resolved_return_type,
                    function,
                )

        self.current_source = root_module.source
        self.current_module_path = ()

    def check(self, program: ast.Program, *, require_main: bool = True) -> CheckedProgram:
        self._check_declarations(program)
        main = self.signatures.get(((), "main"))
        if main is None and require_main:
            self._fail(self._eof_span(), "program must declare 'func main()'")
        if main and main.parameters:
            self._fail(main.declaration.span, "'main' must not have parameters")
        if main and main.return_type not in ("Int", "Unit"):
            self._fail(main.declaration.span, "'main' must return Int or Unit")

        for module in program.modules:
            for function in module.functions:
                self._check_function(function, self._template_bindings(function))

        # Check concrete copies in their defining module, outside the caller's scopes.
        # A concrete body may request further specializations, including itself.
        while self.pending:
            function, bindings = self.pending.popleft()
            self._check_function(function, bindings)
        self._validate_workers()
        return CheckedProgram(program, self.signatures.copy(), self._order_struct_layouts(),
                              tuple(self.parallel_workers), tuple(self.server_handlers))

    def _template_bindings(self, declaration: ast.FunctionDecl | ast.StructDecl) -> dict[str, str]:
        for name in declaration.type_parameters:
            if name in RESULT_TYPES:
                self._fail(declaration.name_span or declaration.span, f"'{name}' is reserved")
        # '$' cannot occur in a source identifier, even for a struct also named T.
        return {name: f"${name}" for name in declaration.type_parameters}

    def _check_function(self, function: ast.FunctionDecl, bindings: dict[str, str]) -> None:
        self.current_source = self.modules[function.module_path].source
        self.current_module_path = function.module_path
        self.current_template = function.name if function.type_parameters else None
        self.constraints = function.constraints if function.type_parameters else {}
        self.type_bindings = bindings
        self.return_type = function.resolved_return_type
        self.scopes = [{}]
        self.loop_depth = 0
        for parameter in function.parameters:
            self._declare(
                parameter.name,
                Variable(
                    parameter.resolved_type,
                    False,
                    parameter.span,
                    self._is_collection(parameter.resolved_type),
                ),
                parameter.span,
            )
        if function.body is None:
            return
        flow = self._check_block(function.body, create_scope=False)
        if function.resolved_return_type != "Unit" and flow & _Flow.NEXT:
            return_name = self._display_type(function.resolved_return_type)
            self._fail(
                function.span,
                f"function '{function.name}' may finish without returning {return_name}",
            )

    def _check_block(self, block: ast.BlockStmt, create_scope: bool = True) -> _Flow:
        if create_scope:
            self.scopes.append({})
        flow = _Flow.NEXT
        for statement in block.statements:
            # Type-check unreachable statements too, but ignore their exits.
            exits = self._check_statement(statement)
            if flow & _Flow.NEXT:
                flow = (flow & _Flow.BREAK) | exits
        if create_scope:
            self.scopes.pop()
        return flow

    def _check_statement(self, statement: ast.Stmt) -> _Flow:
        if isinstance(statement, ast.BlockStmt):
            return self._check_block(statement)

        if isinstance(statement, ast.VarDeclStmt):
            if statement.annotation is not None:
                variable_type = self._require_known_type(statement.annotation, statement.span)
                initializer_type = self._check_expression(statement.initializer, variable_type)
                self._require_same_type(statement.span, variable_type, initializer_type)
            else:
                initializer_type = self._check_expression(statement.initializer)
                variable_type = initializer_type
            if variable_type == "Unit":
                self._fail(statement.span, "variables cannot have type Unit")
            statement.resolved_type = variable_type
            self._declare(
                statement.name,
                Variable(
                    variable_type,
                    statement.mutable,
                    statement.name_span,
                    statement.mutable and self._is_collection(variable_type),
                ),
                statement.span,
            )
            return _Flow.NEXT

        if isinstance(statement, ast.AssignStmt):
            variable = self._find_variable(statement.name, statement.name_span)
            if not variable.mutable:
                self._fail(statement.name_span, f"cannot assign to immutable value '{statement.name}'")
            value_type = self._check_expression(statement.value, variable.type_name)
            self._require_same_type(statement.value.span, variable.type_name, value_type)
            return _Flow.NEXT

        if isinstance(statement, ast.AssignIndexStmt):
            variable = self._find_variable(statement.name, statement.name_span)
            if not variable.elements_mutable:
                self._fail(
                    statement.name_span,
                    f"cannot assign to elements of immutable value '{statement.name}'",
                )
            statement.is_map = map_types(variable.type_name) is not None
            element_type = self._check_index(variable.type_name, statement.index, statement.name_span)
            value_type = self._check_expression(statement.value, element_type)
            self._require_same_type(statement.value.span, element_type, value_type)
            statement.element_type = element_type
            return _Flow.NEXT

        if isinstance(statement, (ast.AssignFieldStmt, ast.AssignNestedIndexStmt, ast.UpdateStmt)):
            target = statement.value.left if isinstance(statement, ast.UpdateStmt) else statement.target
            root = target
            while isinstance(root, (ast.FieldExpr, ast.IndexExpr)):
                root = root.target
            if not isinstance(root, ast.NameExpr):
                self._fail(target.span, "assignment path must start with a variable")
            variable = self._find_variable(root.name, root.name_span)
            # Collection parameters allow element writes, including a field
            # inside an element. A struct parameter is still a read-only copy.
            if not (variable.mutable or variable.elements_mutable):
                kind = 'fields' if isinstance(target, ast.FieldExpr) else 'elements'
                self._fail(root.name_span, f"cannot assign to {kind} of immutable value '{root.name}'")
            if isinstance(statement, ast.UpdateStmt):
                value_type = self._check_expression(statement.value)
                target_type = target.inferred_type
            else:
                target_type = self._check_expression(target)
                value_type = self._check_expression(statement.value, target_type)
            self._require_same_type(statement.value.span, target_type, value_type)
            return _Flow.NEXT

        if isinstance(statement, ast.ReturnStmt):
            actual_type = "Unit" if statement.value is None else self._check_expression(statement.value, self.return_type)
            self._require_same_type(statement.span, self.return_type, actual_type)
            return _Flow.STOP

        if isinstance(statement, ast.ExprStmt):
            self._check_expression(statement.expression)
            return _Flow.NEXT

        if isinstance(statement, ast.DeferStmt):
            self._check_expression(statement.call)
            return _Flow.NEXT

        if isinstance(statement, ast.MatchStmt):
            return self._check_match(statement)

        if isinstance(statement, ast.IfStmt):
            condition_type = self._check_expression(statement.condition)
            self._require_same_type(statement.condition.span, "Bool", condition_type)
            then_flow = self._check_block(statement.then_branch)
            else_flow = _Flow.NEXT if statement.else_branch is None else self._check_block(statement.else_branch)
            return then_flow | else_flow

        if isinstance(statement, ast.WhileStmt):
            condition_type = self._check_expression(statement.condition)
            self._require_same_type(statement.condition.span, "Bool", condition_type)
            self.loop_depth += 1
            try:
                body = self._check_block(statement.body)
            finally:
                self.loop_depth -= 1
            # Only a literal true rules out exiting via the condition. Each
            # loop consumes its own breaks, including those inside match arms.
            if (isinstance(statement.condition, ast.BoolExpr) and statement.condition.value
                    and not (body & _Flow.BREAK)):
                return _Flow.STOP
            return _Flow.NEXT

        if isinstance(statement, (ast.ForStmt, ast.ForEachStmt)):
            item_type = "Int"
            pair = None
            if isinstance(statement, ast.ForStmt):
                self._require_same_type(statement.start.span, "Int", self._check_expression(statement.start))
                self._require_same_type(statement.end.span, "Int", self._check_expression(statement.end))
            else:
                collection = self._check_expression(statement.collection)
                pair = map_types(collection)
                if pair is None:
                    element = "Int" if collection in ("String", "Bytes") else self._array_element_type(collection)
                    if element is None:
                        self._fail(statement.collection.span, f"{self._display_type(collection)} is not iterable")
                    pair = ("Int", element)
                    item_type = element if statement.value_name is None else "Int"
                else:
                    item_type = pair[0]
            self.scopes.append({})
            try:
                self._declare(statement.name, Variable(item_type, False, statement.name_span), statement.name_span)
                if pair is not None and statement.value_name is not None:
                    self._declare(statement.value_name, Variable(pair[1], False, statement.value_span), statement.value_span)
                self.loop_depth += 1
                try:
                    self._check_block(statement.body)
                finally:
                    self.loop_depth -= 1
            finally:
                self.scopes.pop()
            return _Flow.NEXT  # A for loop may have zero iterations.

        if isinstance(statement, ast.BreakStmt):
            if self.loop_depth == 0:
                self._fail(statement.span, "'break' is only valid inside a loop")
            return _Flow.BREAK

        if isinstance(statement, ast.ContinueStmt):
            if self.loop_depth == 0:
                self._fail(statement.span, "'continue' is only valid inside a loop")
            return _Flow.STOP

        raise AssertionError(f"unhandled statement: {type(statement).__name__}")

    def _variants(self, type_name: str, span: Span, operation: str) -> dict[str, tuple[int, ast.StructField]]:
        layout = self.layouts.get(type_name)
        if not layout or not layout.is_enum:
            self._fail(span, f'{operation} requires an enum, found {self._display_type(type_name)}')
        return {v.name: (index, v) for index, v in enumerate(layout.fields)}

    def _check_field_visibility(self, owner: str, name: str, span: Span) -> None:
        # Only check the declared type. A generic field can hold an opaque
        # type supplied by the caller. Contextual values such as [] and {}
        # can otherwise construct a private field without naming its type.
        declaration = self.structs[_type_parts(owner)[0]]
        original = next(item for item in declaration.fields if item.name == name)
        self._check_visible_leaves(original.resolved_type, span)

    def _member_names(self, owner: str, span: Span, exclude=()):
        # Check the declared type, just as for a real access. A type argument
        # provided by the caller may be opaque to the generic function.
        for field in self.structs[_type_parts(owner)[0]].fields:
            if field.name in exclude:
                continue
            try:
                self._check_visible_leaves(field.resolved_type, span)
            except CompileError:
                continue
            yield field.name

    def _variant(self, type_name: str, variants, name: str, span: Span, arms=()) -> tuple[int, ast.StructField]:
        if name not in variants:
            choices = self._member_names(type_name, span, {arm.name for arm in arms})
            self._fail(span, f"unknown variant '{name}' on enum '{self._display_type(type_name)}'",
                       hint=_name_hint(name, choices))
        tag, variant = variants[name]
        # As for fields, only names written in the declaration have to be
        # visible here. T may stand for an opaque type supplied by a caller.
        original = self.structs[_type_parts(type_name)[0]].fields[tag]
        self._check_visible_leaves(original.resolved_type, span)
        return tag, variant

    def _check_match(self, statement: ast.MatchStmt) -> _Flow:
        subject = self._check_expression(statement.value)
        variants = self._variants(subject, statement.value.span, 'match')
        seen = set()
        flow = _Flow.STOP
        for arm in statement.arms:
            if arm.name in seen:
                self._fail(arm.name_span, f"duplicate match arm '{arm.name}'")
            seen.add(arm.name)
            arm.tag, variant = self._variant(subject, variants, arm.name, arm.name_span, statement.arms)
            arm.payload_type = variant.resolved_type
            self.scopes.append({})
            try:
                if arm.binding is not None:
                    if variant.type_name is None:
                        self._fail(arm.name_span, f"variant '{arm.name}' has no payload")
                    self._declare(arm.binding, Variable(arm.payload_type, False, arm.binding_span), arm.binding_span)
                elif variant.type_name is not None:
                    self._fail(arm.name_span, f"variant '{arm.name}' requires a payload binding")
                flow |= self._check_block(arm.body, create_scope=False)
            finally:
                self.scopes.pop()
        missing = [name for name in variants if name not in seen]
        if missing:
            self._fail(statement.value.span, 'non-exhaustive match; missing variants: ' + ', '.join(missing))
        return flow

    def _check_index(self, target: str, index: ast.Expr, span: Span) -> str:
        key, value = map_types(target) or ("Int", self._array_element_type(target))
        if value is None:
            self._fail(span, "indexing requires an Array value or a Map")
        self._require_same_type(index.span, key, self._check_expression(index, key))
        return value

    def _variant_owner(self, expression: ast.VariantExpr, expected: str | None) -> str:
        if expression.type_name is not None:
            return self._require_known_type(expression.type_name, expression.type_span, constructor=True)
        if expected is None:
            self._fail(expression.type_span, f"cannot infer the enum type for '::{expression.name}'; "
                       'specify the enum type or add a type annotation')
        # The context is already resolved, including any type arguments from
        # the caller. Do not look up a short name in the current module again.
        declaration = self.structs.get(_type_parts(expected)[0])
        if declaration and declaration.is_enum:
            self._check_type_visibility(declaration, expression.type_span)
        return expected

    def _check_propagation(self, expression: ast.PropagateExpr) -> str:
        span = expression.operator_span
        subject = self._check_expression(expression.operand)
        family, args = _type_parts(subject)
        if family == 'std.result.Result':
            success, failure, arity = 'Ok', 'Err', 2
        elif family == 'std.option.Option':
            success, failure, arity = 'Some', 'None', 1
        else:
            self._fail(span, "'?' requires std.result.Result or std.option.Option, "
                       f'found {self._display_type(subject)}')
        destination, outputs = _type_parts(self.return_type)
        if destination != family:
            self._fail(span, f"'?' requires a function returning {family}, found {self._display_type(self.return_type)}")

        # Resolve tags by declaration, including when the editor is checking a
        # modified library buffer. Never treat an unrelated two-arm enum as std.
        declaration = self.structs[family]
        parameters = declaration.type_parameters
        payloads = {v.name: v.type_name for v in declaration.fields}
        if (not declaration.is_enum or len(parameters) != arity or
                payloads != {success: parameters[0], failure: parameters[1] if arity == 2 else None}):
            self._fail(span, f"'?' requires the standard variants of {family}")
        if arity == 2:
            self._require_same_type(span, outputs[1], args[1])
        expression.failure_tag, variant = self._variants(subject, span, "'?'")[failure]
        expression.success_name = success
        expression.failure_type = variant.resolved_type if variant.type_name is not None else None
        expression.return_type = self.return_type
        expression.inferred_type = args[0]
        return args[0]

    @staticmethod
    def _integer_literal(expression: ast.Expr) -> int | None:
        if isinstance(expression, ast.IntExpr):
            return expression.value
        if (isinstance(expression, ast.UnaryExpr) and expression.operator == '-'
                and isinstance(expression.operand, ast.IntExpr)):
            return -expression.operand.value
        return None

    def _type_integer_literal(self, expression: ast.Expr, number: int, kind: str) -> None:
        low, high = NARROW[kind]
        if not low <= number <= high:
            self._fail(expression.span, f'integer literal is outside the {kind} range ({low}..{high})')
        if isinstance(expression, ast.UnaryExpr):
            expression.operand.inferred_type = 'Int'
        expression.inferred_type = kind

    def _contextual_left(self, expression: ast.Expr, left: str, right: str) -> str:
        """Give literal-only operands the same context in either order.

        A later operand can supply a type after the left side defaulted to Int.
        Never recheck conditions or calls, and never narrow a variable or the
        result of an Int operation on variables. Check each literal separately.
        """
        if left != 'Int' or right not in NARROW:
            return left
        pending = [expression]
        values = []
        while pending:
            node = pending.pop()
            number = self._integer_literal(node)
            values.append((node, number))
            if number is not None:
                continue
            if isinstance(node, ast.BinaryExpr) and node.operator in ('+', '-', '*', '/', '%'):
                pending.extend((node.right, node.left))
            elif isinstance(node, ast.UnaryExpr) and node.operator == '-':
                pending.append(node.operand)
            elif isinstance(node, ast.IfExpr):
                pending.extend((node.else_value, node.then_value))
            else:
                return left
        for node, number in values:
            if number is None:
                node.inferred_type = right
            else:
                self._type_integer_literal(node, number, right)
        return right

    def _check_expression(self, expression: ast.Expr, expected: str | None = None) -> str:
        # Only literals can acquire a narrower type from their context. Treat
        # the sign as part of a literal so e.g. -128 fits even though 128 does not.
        if expected in NARROW and (number := self._integer_literal(expression)) is not None:
            self._type_integer_literal(expression, number, expected)
            return expected
        if isinstance(expression, ast.LambdaExpr):
            self._fail(expression.span, 'a lambda is only valid as the final callback of a sequential array operation')
        if isinstance(expression, ast.IfExpr):
            condition = self._check_expression(expression.condition)
            self._require_same_type(expression.condition.span, 'Bool', condition)
            left = self._check_expression(expression.then_value, expected)
            if left == 'Unit':
                self._fail(expression.then_value.span, 'an if expression must produce a value, found Unit')
            hint = left if left in NARROW else expected or left
            right = self._check_expression(expression.else_value, hint)
            left = self._contextual_left(expression.then_value, left, right)
            self._require_same_type(expression.else_value.span, left, right)
            expression.inferred_type = left
            return left
        if isinstance(expression, ast.PropagateExpr):
            if self.lambda_scopes:
                self._fail(expression.operator_span, "'?' cannot return from a lambda; use a named function or a loop")
            return self._check_propagation(expression)

        if isinstance(expression, ast.IntExpr):
            if expression.value > MAX_INT:
                self._fail(expression.span, "integer literal is outside the Int range")
            expression.inferred_type = "Int"
            return "Int"

        if isinstance(expression, ast.FloatExpr):
            if not math.isfinite(expression.value):
                self._fail(expression.span, "floating-point literal is outside the Float range")
            expression.inferred_type = "Float"
            return "Float"

        if isinstance(expression, ast.BoolExpr):
            expression.inferred_type = "Bool"
            return "Bool"

        if isinstance(expression, ast.StringExpr):
            if "\0" in expression.value:
                self._fail(expression.span, "String literals cannot contain NUL characters")
            expression.inferred_type = "String"
            return "String"

        if isinstance(expression, ast.InterpolatedExpr):
            for part in expression.parts:
                kind = self._check_expression(part)
                if not self._printable(kind):
                    self._fail(part.span, 'string interpolation accepts only integers, Float, Bool, or String, '
                               f'found {self._display_type(kind)}')
            expression.inferred_type = 'String'
            return 'String'

        if isinstance(expression, ast.ArrayExpr):
            hint = self._array_element_type(expected)
            element_type = hint or "Int"
            if expression.elements:
                element_type = self._check_expression(expression.elements[0], hint)
                if element_type == "Unit":
                    self._fail(expression.elements[0].span, "Array elements cannot have type Unit")
                for element in expression.elements[1:]:
                    actual_type = self._check_expression(element, element_type)
                    self._require_same_type(element.span, element_type, actual_type)
            expression.inferred_type = f"Array<{element_type}>"
            return expression.inferred_type

        if isinstance(expression, ast.MapExpr):
            pair = map_types(expected)
            if not expression.entries and pair is None:
                self._fail(expression.span, "empty Map requires a Map<K, V> type annotation")
            for key, value in expression.entries:
                key_type = self._check_expression(key, pair[0] if pair else None)
                value_type = self._check_expression(value, pair[1] if pair else None)
                if pair is None:
                    self._validate_map_types(key_type, value_type, key.span)
                    pair = (key_type, value_type)
                self._require_same_type(key.span, pair[0], key_type)
                self._require_same_type(value.span, pair[1], value_type)
            expression.inferred_type = f"Map<{pair[0]}, {pair[1]}>"
            return expression.inferred_type

        if isinstance(expression, ast.VariantExpr):
            subject = self._variant_owner(expression, expected)
            variants = self._variants(subject, expression.type_span, 'variant construction')
            expression.tag, variant = self._variant(subject, variants, expression.name, expression.name_span)
            if variant.type_name is None:
                if expression.payload is not None:
                    self._fail(expression.name_span, f"variant '{expression.name}' has no payload")
            elif expression.payload is None:
                self._fail(expression.name_span, f"variant '{expression.name}' requires a payload")
            else:
                actual = self._check_expression(expression.payload, variant.resolved_type)
                self._require_same_type(expression.payload.span, variant.resolved_type, actual)
            expression.inferred_type = subject
            return subject

        if isinstance(expression, ast.StructExpr):
            resolved_type = self._require_known_type(expression.type_name, expression.name_span,
                                                     constructor=True)
            struct = self.layouts.get(resolved_type)
            if struct is None:
                self._fail(expression.name_span, "a struct literal requires a concrete struct type")
            if struct.is_enum:
                self._fail(expression.name_span, f"enum '{struct.name}' requires a variant constructor using '::'")
            supplied: dict[str, ast.Expr] = {}
            for index, (field_name, value) in enumerate(expression.fields):
                if field_name in supplied:
                    self._fail(value.span, f"field '{field_name}' is initialized more than once")
                field = next((item for item in struct.fields if item.name == field_name), None)
                if field is None:
                    span = expression.field_spans[index]
                    choices = self._member_names(resolved_type, span, {key for key, _ in expression.fields})
                    self._fail(span, f"unknown field '{field_name}' on struct '{struct.name}'",
                               hint=_name_hint(field_name, choices))
                self._check_field_visibility(resolved_type, field_name, expression.field_spans[index])
                value_type = self._check_expression(value, field.resolved_type)
                self._require_same_type(value.span, field.resolved_type, value_type)
                supplied[field_name] = value
            missing = [field.name for field in struct.fields if field.name not in supplied]
            if missing:
                self._fail(expression.name_span, f"missing field '{missing[0]}' in struct '{struct.name}'")
            expression.inferred_type = resolved_type
            return resolved_type

        if isinstance(expression, ast.NameExpr):
            variable = self._find_variable(expression.name, expression.name_span)
            expression.inferred_type = variable.type_name
            return variable.type_name

        if isinstance(expression, ast.UnaryExpr):
            if expression.operator == "-" and isinstance(expression.operand, ast.IntExpr):
                if expression.operand.value == 2**63:
                    expression.operand.inferred_type = "Int"
                    expression.inferred_type = "Int"
                    return "Int"
            hint = expected if expression.operator == '-' and expected in NARROW else None
            operand_type = self._check_expression(expression.operand, hint)
            if expression.operator == "!":
                self._require_same_type(expression.operand.span, "Bool", operand_type)
                expression.inferred_type = "Bool"
                return "Bool"
            if not self._satisfies(operand_type, "Number"):
                found = self._display_type(operand_type)
                self._fail(expression.operand.span, f"unary '-' requires an integer or Float, found {found}")
            expression.inferred_type = operand_type
            return operand_type

        if isinstance(expression, ast.BinaryExpr):
            hint = expected if expected in NARROW and expression.operator in ('+', '-', '*', '/', '%') else None
            left_type = self._check_expression(expression.left, hint)
            right_type = self._check_expression(expression.right, left_type if left_type in NARROW else hint)
            left_type = self._contextual_left(expression.left, left_type, right_type)
            result_type = self._binary_result_type(expression, left_type, right_type)
            expression.inferred_type = result_type
            return result_type

        if isinstance(expression, ast.IndexExpr):
            target_type = self._check_expression(expression.target)
            element_type = self._check_index(target_type, expression.index, expression.target.span)
            expression.inferred_type = element_type
            return element_type

        if isinstance(expression, ast.FieldExpr):
            target_type = self._check_expression(expression.target)
            struct = self.layouts.get(target_type)
            if struct is None:
                type_name = self._display_type(target_type)
                self._fail(expression.name_span, f"field access requires a struct value, found {type_name}")
            if struct.is_enum:
                self._fail(expression.name_span, f"use match to inspect enum '{struct.name}'")
            field = next((item for item in struct.fields if item.name == expression.name), None)
            if field is None:
                choices = self._member_names(target_type, expression.name_span)
                self._fail(expression.name_span, f"unknown field '{expression.name}' on struct '{struct.name}'",
                           hint=_name_hint(expression.name, choices))
            self._check_field_visibility(target_type, field.name, expression.name_span)
            expression.inferred_type = field.resolved_type
            return field.resolved_type

        if isinstance(expression, ast.CallExpr):
            if not expression.module_path and expression.name in ARRAY_OPERATIONS:
                return self._check_array_operation(expression, expected)
            if not expression.module_path and expression.name == 'task_start':
                return self._check_task_start(expression)
            if not expression.module_path and expression.name == 'parallel_map':
                return self._check_parallel_map(expression)
            if not expression.module_path and expression.name in ('parallel_serve', 'parallel_accept'):
                return self._check_parallel_serve(expression)
            signature = self._call_signature(expression)
            hints = signature.parameters if signature else ()
            if not expression.module_path and expression.name in BUILTIN_SIGNATURES:
                hints = BUILTIN_SIGNATURES[expression.name][1]
            bindings: dict[str, str] = {}
            if expression.type_arguments:
                if not signature or not signature.declaration.type_parameters:
                    hint = None if signature else _name_hint(expression.name, self._call_names(expression, False))
                    self._fail(expression.name_span, f"'{expression.name}' is not generic", hint=hint)
                names = signature.declaration.type_parameters
                if len(names) != len(expression.type_arguments):
                    noun = "argument" if len(names) == 1 else "arguments"
                    self._fail(expression.name_span, f"'{expression.name}' expects {len(names)} type {noun}, "
                               f"found {len(expression.type_arguments)}")
                for name, raw in zip(names, expression.type_arguments):
                    bindings[name] = self._require_known_type(raw, expression.name_span)
                    if bindings[name] == "Unit":
                        self._fail(expression.name_span, "function type arguments cannot be Unit")
                hints = tuple(self._substitute(t, bindings) for t in hints)
                for t in hints:
                    self._ensure_type(t, expression.name_span)
            argument_types = []
            for i, argument in enumerate(expression.arguments):
                hint = hints[i] if i < len(hints) and (bindings or "$" not in hints[i]) else None
                # Both Array<Int> and Array<U8> are valid. Inferring a map's
                # element type from its callback avoids forcing an explicit U8
                # result to Int. Keep the default hint for empty literals.
                if i == 0 and not expression.module_path and expression.name == 'bytes_from':
                    # A chain of filters preserves its producer's element type.
                    producer = argument
                    while (isinstance(producer, ast.CallExpr) and not producer.module_path
                           and producer.name == 'array_filter' and len(producer.arguments) == 2):
                        producer = producer.arguments[0]
                    if isinstance(producer, ast.CallExpr) and not producer.module_path and producer.name == 'array_map':
                        hint = None
                elif i == 1 and not expression.module_path and expression.name == "array_filled":
                    hint = self._array_element_type(expected)
                elif i == 1 and not expression.module_path and expression.name == "push":
                    hint = self._array_element_type(argument_types[0])
                elif not expression.module_path and ((i == 2 and expression.name == "copy_into")
                                                     or (i == 1 and expression.name == "append_from")):
                    hint = argument_types[0]
                elif i in (1, 2) and not expression.module_path and expression.name in MAP_BUILTIN_NAMES:
                    pair = map_types(argument_types[0])
                    hint = pair[i - 1] if pair else None
                argument_types.append(self._check_expression(argument, hint))
            if not expression.module_path and expression.name in ("print", "str"):
                if len(argument_types) != 1:
                    self._fail(expression.name_span, f"'{expression.name}' expects 1 argument, found {len(argument_types)}")
                if not self._printable(argument_types[0]):
                    self._fail(expression.arguments[0].span, f"'{expression.name}' accepts only integers, Float, Bool, or String")
                expression.inferred_type = "Unit" if expression.name == "print" else "String"
                return expression.inferred_type

            if not expression.module_path and expression.name == "len":
                if len(argument_types) != 1:
                    self._fail(expression.name_span, f"'len' expects 1 argument, found {len(argument_types)}")
                if argument_types[0] not in ("String", "Bytes") and not self._is_collection(argument_types[0]):
                    self._fail(expression.arguments[0].span, "'len' expects String, Bytes, Array or Map")
                expression.inferred_type = "Int"
                return "Int"

            if not expression.module_path and expression.name == 'array_filled':
                if len(argument_types) != 2:
                    self._fail(expression.name_span, f"'array_filled' expects 2 arguments, found {len(argument_types)}")
                self._require_same_type(expression.arguments[0].span, 'Int', argument_types[0])
                if argument_types[1] == 'Unit':
                    self._fail(expression.arguments[1].span, 'Array elements cannot have type Unit')
                expression.inferred_type = f'Array<{argument_types[1]}>'
                return expression.inferred_type

            if not expression.module_path and (expression.name == 'map_remove' or (
                    expression.name in ('clear', 'reserve') and argument_types and map_types(argument_types[0]))):
                return self._check_map_mutation(expression, argument_types)

            if not expression.module_path and expression.name in ARRAY_BUILTIN_NAMES:
                return self._check_array_builtin(expression, argument_types)

            if not expression.module_path and expression.name in MAP_BUILTIN_NAMES:
                count = 2 if expression.name == "has" else 3
                if len(argument_types) != count:
                    self._fail(expression.name_span, f"'{expression.name}' expects {count} arguments, found {len(argument_types)}")
                pair = map_types(argument_types[0])
                if pair is None:
                    self._fail(expression.arguments[0].span, f"'{expression.name}' requires a Map")
                self._require_same_type(expression.arguments[1].span, pair[0], argument_types[1])
                if count == 3:
                    self._require_same_type(expression.arguments[2].span, pair[1], argument_types[2])
                expression.inferred_type = pair[1] if count == 3 else "Bool"
                return expression.inferred_type

            if not expression.module_path and expression.name in BUILTIN_SIGNATURES:
                return_type, parameter_types = BUILTIN_SIGNATURES[expression.name]
                if expression.name == 'to_int' and argument_types and argument_types[0] in NARROW:
                    parameter_types = (argument_types[0],)
                if expression.name == 'bytes_from' and argument_types[:1] == ['Array<U8>']:
                    parameter_types = ('Array<U8>',)
                if expression.name in ("byte_at", "slice") and argument_types[:1] == ["Bytes"]:
                    parameter_types = ("Bytes", *parameter_types[1:])
                    if expression.name == "slice":
                        return_type = "Bytes"
                if len(argument_types) != len(parameter_types):
                    self._fail(
                        expression.name_span,
                        f"'{expression.name}' expects {len(parameter_types)} arguments, "
                        f"found {len(argument_types)}",
                    )
                for argument, actual_type, expected_type in zip(
                    expression.arguments, argument_types, parameter_types
                ):
                    self._require_same_type(argument.span, expected_type, actual_type)
                if RESULT_TYPES.get(return_type) in NARROW:
                    self._ensure_type(return_type, expression.name_span)
                expression.inferred_type = return_type
                return return_type

            return self._resolve_call(expression, argument_types, bindings)

        raise AssertionError(f"unhandled expression: {type(expression).__name__}")

    def _call_signature(self, expression: ast.CallExpr) -> FunctionSignature | None:
        # A bare built-in never names an export, even in its defining module
        # or in a callback position that only accepts declared functions.
        if not expression.module_path and expression.name in BUILTIN_NAMES:
            return None
        return self.signatures.get((expression.module_path or self.current_module_path, expression.name))

    def _call_names(self, expression: ast.CallExpr, callback: bool):
        target = expression.module_path or self.current_module_path
        if expression.module_path and target not in self.imports[self.current_module_path]:
            return
        if not expression.module_path and not callback and not expression.type_arguments:
            arity = len(expression.arguments)
            for name, (_, parameters) in BUILTIN_SIGNATURES.items():
                if len(parameters) == arity:
                    yield name
            if arity == 1:
                yield from ('print', 'str', 'pop', 'clear', 'take_bytes')
            elif arity == 2:
                yield from ('push', 'reserve', 'has', 'map_remove', 'array_filled', 'array_map', 'array_filter', 'array_any', 'array_all')
                if {('std', 'task'), ('std', 'result')} <= self.imports[target]:
                    yield 'task_start'
            elif arity == 3:
                yield from ('get_or', 'parallel_map', 'array_fold')
            elif arity == 4:
                yield 'append_from'
            elif arity == 5:
                yield 'copy_into'
            elif arity in (6, 7) and ('std', 'server') in self.imports[target]:
                yield 'parallel_serve'
            if arity in (5, 6) and ('std', 'tcp') in self.imports[target]:
                yield 'parallel_accept'
        # Walk source declarations, excluding generated generic specializations.
        for function in self.modules[target].functions:
            if not expression.module_path and function.name in BUILTIN_NAMES:
                continue
            if callback and function.resolved_return_type == 'Unit':
                continue
            if len(expression.arguments) != len(function.parameters):
                continue
            if expression.type_arguments and len(expression.type_arguments) != len(function.type_parameters):
                continue
            if target != self.current_module_path:
                if not function.is_public:
                    continue
                signature = self.signatures[target, function.name]
                try:
                    for kind in (*signature.parameters, signature.return_type):
                        self._check_visible_leaves(kind, expression.name_span)
                except CompileError:
                    continue
            yield function.name

    def _match_call(self, expression: ast.CallExpr, argument_types: list[str],
                    bindings: dict[str, str], *, callback: bool = False) -> tuple[FunctionSignature, str]:
        """Check a signature without instantiating generic code or recording type flows."""
        target_module_path = expression.module_path or self.current_module_path
        signature = self._call_signature(expression)
        if expression.module_path and expression.module_path not in self.imports.get(self.current_module_path, set()):
            module_name = ".".join(expression.module_path)
            self._fail(expression.name_span, f"module '{module_name}' is not imported")
        if signature is None:
            if not expression.module_path and (target_module_path, expression.name) in self.signatures:
                self._fail(expression.name_span, f"built-in '{expression.name}' cannot be passed as a named callback")
            qualified_name = ".".join((*target_module_path, expression.name))
            hint = _name_hint(expression.name, self._call_names(expression, callback))
            self._fail(expression.name_span, f"unknown function '{qualified_name}'", hint=hint)
        if target_module_path != self.current_module_path and not signature.declaration.is_public:
            self._fail(
                signature.declaration.name_span or signature.declaration.span,
                f"function '{expression.name}' is private",
                source=self.modules[target_module_path].source,
            )
        if target_module_path != self.current_module_path:
            for type_name in (*signature.parameters, signature.return_type):
                self._check_visible_leaves(type_name, expression.name_span)
        expected_count = len(signature.parameters)
        actual_count = len(argument_types)
        if expected_count != actual_count:
            noun = "argument" if expected_count == 1 else "arguments"
            self._fail(expression.name_span,
                       f"function '{expression.name}' expects {expected_count} {noun}, found {actual_count}")
        for argument, actual_type, expected_type in zip(expression.arguments, argument_types, signature.parameters):
            self._match_argument(argument.span, expected_type, actual_type, bindings)
        for name in signature.declaration.type_parameters:
            if name not in bindings:
                self._fail(expression.name_span, f"cannot infer type parameter '{name}'; provide explicit type arguments")
            constraint = signature.declaration.constraints.get(name)
            if constraint and not self._satisfies(bindings[name], constraint):
                found = self._display_type(bindings[name])
                self._fail(expression.name_span, f"{found} does not satisfy {constraint} for '{name}'")
        return signature, self._substitute(signature.return_type, bindings)

    def _resolve_call(self, expression: ast.CallExpr, argument_types: list[str], bindings: dict[str, str],
                      *, callback: bool = False) -> str:
        signature, return_type = self._match_call(expression, argument_types, bindings, callback=callback)
        expression.resolved_module_path = expression.module_path or self.current_module_path
        expression.resolved_name = expression.name
        if signature.declaration.type_parameters:
            self._ensure_type(return_type, expression.name_span)
            stream_record = (expression.resolved_module_path == ('std', 'json_stream')
                             and expression.name == 'read_record')
            codec = expression.resolved_module_path == ('std', 'json_record')
            # The stream performs its inspection inside the trusted module.
            # Check visibility at its public boundary in the caller's scope.
            if (stream_record or (codec and self.current_module_path != ('std', 'json_stream'))) and self.current_template is None:
                # A codec cannot manufacture opaque handles or expose fields
                # whose declared type is private to another module.
                from .json_records import record_types
                try:
                    for member in record_types(bindings['T'], self.layouts):
                        self._check_visible_leaves(member, expression.name_span)
                except ValueError as error:
                    self._fail(expression.name_span, str(error))
            if self.current_template is not None:
                self._record_type_flows(self.current_template, signature.declaration, bindings, expression.name_span)
            else:
                expression.resolved_name = self._specialize(
                    signature.declaration, bindings, tuple(argument_types), return_type
                )
        expression.inferred_type = return_type
        return return_type

    def _check_task_start(self, call: ast.CallExpr) -> str:
        for module in ('task', 'result'):
            if ('std', module) not in self.imports[self.current_module_path]:
                self._fail(call.name_span, f'task_start requires import std.{module};')
        if call.type_arguments or len(call.arguments) != 2:
            self._fail(call.name_span, 'task_start expects 2 arguments: value, function name')
        value, reference = call.arguments
        actual = self._check_expression(value)
        self._check_transfer(call.name, value, actual)
        result = self._resolve_worker(call, [value], [actual])
        if result == 'Unit':
            self._fail(reference.span, 'task_start worker cannot return Unit')
        self._check_transfer(call.name, reference, result, returning=True)
        call.inferred_type = f'std.result.Result<std.task.Task<{result}>, String>'
        self._ensure_type(call.inferred_type, call.name_span)
        return call.inferred_type

    def _check_parallel_map(self, call: ast.CallExpr) -> str:
        if call.type_arguments or len(call.arguments) != 3:
            self._fail(call.name_span, 'parallel_map expects 3 arguments: array, workers, function name')
        items, workers, reference = call.arguments
        element = self._array_element_type(self._check_expression(items))
        if element is None:
            self._fail(items.span, 'parallel_map requires an Array')
        self._require_same_type(workers.span, 'Int', self._check_expression(workers))
        self._check_transfer(call.name, items, element)
        result = self._resolve_worker(call, [items], [element])
        if result == 'Unit':
            self._fail(reference.span, 'parallel_map worker cannot return Unit')
        self._check_transfer(call.name, reference, result, returning=True)
        call.inferred_type = f'Array<{result}>'
        return call.inferred_type

    def _check_parallel_serve(self, call: ast.CallExpr) -> str:
        tcp = call.name == 'parallel_accept'
        module = 'tcp' if tcp else 'server'
        if ('std', module) not in self.imports[self.current_module_path]:
            self._fail(call.name_span, f'{call.name} requires import std.{module};')
        fixed = 4 if tcp else 5
        if call.type_arguments or len(call.arguments) not in (fixed + 1, fixed + 2):
            options = '' if tcp else 'max_bytes, '
            self._fail(call.name_span, f'{call.name} expects listener, workers, {options}timeout_ms, '
                       'connections, optional context and a function name')
        expected = [f'std.{module}.Listener', *(['Int'] * (fixed - 1))]
        for arg, kind in zip(call.arguments[:fixed], expected, strict=True):
            self._require_same_type(arg.span, kind, self._check_expression(arg, kind))
        # The runtime constructs the first argument. Point a signature error
        # at the handler, and any context mismatch at the actual argument.
        args = [call.arguments[-1]]
        types = ['std.tcp.Connection' if tcp else 'std.server.Request']
        if len(call.arguments) == fixed + 2:
            context = call.arguments[fixed]
            actual = self._check_expression(context)
            self._check_transfer(call.name, context, actual)
            args.append(context)
            types.append(actual)
        result = self._resolve_worker(call, args, types)
        self._require_same_type(call.arguments[-1].span, 'Int' if tcp else 'std.server.Reply', result)
        call.inferred_type = 'std.tcp.AcceptResult' if tcp else 'std.server.ServeResult'
        return call.inferred_type

    def _check_transfer(self, operation: str, value: ast.Expr, element: str, *, returning=False) -> None:
        # Workers may transfer ownership of collections on return. A handle is
        # valid only in the originating thread, even in a nested collection.
        pending = [element]
        seen = set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if returning and self._is_collection(name):
                pending.extend(_type_parts(name)[1])
            elif returning and name.partition('<')[0] in SERIAL_HANDLES:
                self._fail(value.span, f'{operation} worker cannot return {self._display_type(name)}')
            elif self._is_collection(name) or name.partition('<')[0] in SERIAL_HANDLES:
                self._fail(value.span, f'{operation} cannot share {self._display_type(name)} between workers')
            if name in self.layouts:
                pending.extend(field.resolved_type for field in self.layouts[name].fields)

    def _check_lambda(self, call: ast.CallExpr, expr: ast.LambdaExpr, types: list[str],
                      expected: str | None) -> str:
        if len(expr.parameters) != len(types):
            noun = 'parameter' if len(types) == 1 else 'parameters'
            self._fail(expr.span, f'{call.name} lambda expects {len(types)} {noun}, found {len(expr.parameters)}')
        captures = {}
        self.lambda_scopes.append((len(self.scopes), captures))
        self.scopes.append({})
        try:
            for param, t in zip(expr.parameters, types, strict=True):
                param.inferred_type = t
                self._declare(param.name, Variable(t, False, param.span, self._is_collection(t)), param.span)
            result = self._check_expression(expr.body, expected)
        finally:
            self.scopes.pop()
            self.lambda_scopes.pop()
        # A generic body is checked first as a template and later as concrete
        # copies. Always replace the template's captures with resolved types.
        expr.captures = list(captures.values())
        expr.inferred_type = f"({', '.join(types)}) => {result}"
        return result

    def _check_array_operation(self, call: ast.CallExpr, expected: str | None) -> str:
        fold = call.name == 'array_fold'
        arity = 3 if fold else 2
        if call.type_arguments or len(call.arguments) != arity:
            form = 'array, initial value, function name' if fold else 'array, function name'
            self._fail(call.name_span, f'{call.name} expects {arity} arguments: {form} or lambda')
        items, reference = call.arguments[0], call.arguments[-1]
        # Filtering preserves the element type. Mapping can change it, and a
        # fold's result describes its accumulator, never its input elements.
        output_element = self._array_element_type(expected)
        source_hint = expected if call.name == 'array_filter' and output_element is not None else None
        source = self._check_expression(items, source_hint)
        element = self._array_element_type(source)
        if element is None:
            self._fail(items.span, f'{call.name} requires an Array')
        args, types = [items], [element]
        if fold:
            seed = call.arguments[1]
            initial = self._check_expression(seed, expected)
            if initial == 'Unit':
                self._fail(seed.span, 'array_fold initial value cannot be Unit')
            args.insert(0, seed)
            types.insert(0, initial)
        if isinstance(reference, ast.LambdaExpr):
            hint = initial if fold else output_element if call.name == 'array_map' else 'Bool'
            result = self._check_lambda(call, reference, types, hint)
            result_span = reference.body.span
        else:
            call.array_callback, result = self._resolve_callback(call, args, types)
            result_span = reference.span
        if fold:
            self._require_same_type(result_span, initial, result)
            call.inferred_type = initial
        elif call.name in ('array_filter', 'array_any', 'array_all'):
            self._require_same_type(result_span, 'Bool', result)
            call.inferred_type = source if call.name == 'array_filter' else 'Bool'
        else:
            if result == 'Unit':
                self._fail(result_span, 'array_map callback cannot return Unit')
            if output_element is not None:
                self._require_same_type(result_span, output_element, result)
            call.inferred_type = f'Array<{result}>'
        return call.inferred_type

    def _callback_target(self, call: ast.CallExpr, args: list[ast.Expr]) -> ast.CallExpr:
        # A bare name in this position denotes a static call, not a captured
        # variable. Apply the normal module, privacy and generic call rules.
        reference = call.arguments[-1]
        if isinstance(reference, ast.LambdaExpr):
            self._fail(reference.span, f'{call.name} requires a named worker function; lambdas run sequentially')
        parts = []
        head = reference
        while isinstance(head, ast.FieldExpr):
            parts.append(head.name)
            head = head.target
        if not isinstance(head, ast.NameExpr):
            self._fail(reference.span, f'{call.name} requires a function name, without parentheses')
        parts.append(head.name)
        return ast.CallExpr(reference.span, parts[0], args, reference.name_span, tuple(reversed(parts[1:])))

    def _resolve_callback(self, call: ast.CallExpr, args: list[ast.Expr], types: list[str]) -> tuple[FunctionKey, str]:
        target = self._callback_target(call, args)
        result = self._resolve_call(target, types, {}, callback=True)
        return (target.resolved_module_path, target.resolved_name), result

    def _resolve_worker(self, call: ast.CallExpr, args: list[ast.Expr], types: list[str]) -> str:
        reference = call.arguments[-1]
        key, result = self._resolve_callback(call, args, types)
        call.parallel_worker = key
        self.worker_checks.setdefault((call.name, key), (self.current_source, reference.span))
        if self.current_template is None:
            service = call.name in ('parallel_serve', 'parallel_accept')
            registry = self.server_handlers if service else self.parallel_workers
            registry[key] = None
        return result

    def _validate_workers(self) -> None:
        # Bodies may refer forward or be mutually recursive. Walk the resolved
        # graph after the last specialization, including calls in dead branches.
        visited = set()
        for (operation, entry), (source, span) in self.worker_checks.items():
            pending = [entry]
            while pending:
                key = pending.pop()
                if (operation, key) in visited:
                    continue
                visited.add((operation, key))
                module, name = key
                function = self.signatures[key].declaration
                local_db = operation in ('parallel_serve', 'parallel_accept') and module == ('std', 'sqlite')
                if operation == 'task_start' and key == (('std', 'task'), 'cancelled'):
                    continue
                if module == ('std', 'fs') and name in ('open', 'read', 'read_into', 'line', 'tell', 'seek', 'close'):
                    continue
                if function.body is None and module not in WORKER_MODULES and not local_db:
                    callee = '.'.join((*module, name))
                    self._fail(span, f"{operation} worker cannot call extern '{callee}'", source)
                for node in ast.walk(function.body):
                    if not isinstance(node, ast.CallExpr):
                        continue
                    if node.parallel_worker is not None:
                        self._fail(span, f'nested {node.name} in a {operation} worker is not supported', source)
                    if node.array_callback is not None:
                        pending.append(node.array_callback)
                    if node.resolved_name is not None:
                        pending.append((node.resolved_module_path, node.resolved_name))
                    elif node.name in SERIAL_BUILTINS:
                        self._fail(span, f"{operation} worker cannot call '{node.name}' in '{name}'", source)

    def _match_argument(
        self, span: Span, expected: str, actual: str, bindings: dict[str, str]
    ) -> None:
        if "$" not in expected:
            self._require_same_type(span, expected, actual)
            return
        if expected.startswith("$"):
            if actual == "Unit":
                self._fail(span, "parameters cannot have type Unit")
            bound = bindings.setdefault(expected[1:], actual)
            self._require_same_type(span, bound, actual)
            return
        base, pattern = _type_parts(expected)
        other, arguments = _type_parts(actual)
        if base == other and len(pattern) == len(arguments):
            for part, concrete in zip(pattern, arguments):
                self._match_argument(span, part, concrete, bindings)
            return
        self._require_same_type(span, self._substitute(expected, bindings), actual)

    def _substitute(self, type_name: str, bindings: dict[str, str]) -> str:
        if "$" not in type_name:
            return type_name
        if type_name.startswith("$"):
            return bindings.get(type_name[1:], type_name)
        base, args = _type_parts(type_name)
        return _applied_type(base, tuple(self._substitute(part, bindings) for part in args))

    def _record_field_flows(self, owner: ast.StructDecl, field_type: str, span: Span) -> None:
        base, args = _type_parts(field_type)
        if base in self.structs and args:
            target = self.structs[base]
            bindings = dict(zip(target.type_parameters, args))
            self._record_type_flows(owner.name, target, bindings, span)
        for arg in args:
            self._record_field_flows(owner, arg, span)

    def _record_type_flows(
        self, caller: str, callee: ast.FunctionDecl | ast.StructDecl, bindings: dict[str, str], span: Span
    ) -> None:
        # A cycle that wraps a parameter creates infinitely many specializations.
        for parameter, value in bindings.items():
            target = (*callee.module_path, callee.name, parameter)
            for variable in self._type_leaves(value):
                if not variable.startswith("$"):
                    continue
                source = (*self.current_module_path, caller, variable[1:])
                edge = (target, value != variable)
                stack = [edge]
                visited = set()
                while stack:
                    node, grows = stack.pop()
                    if node == source and grows:
                        kind = callee.kind + 's' if isinstance(callee, ast.StructDecl) else 'calls'
                        self._fail(span, f"recursive generic {kind} cannot grow type arguments indefinitely")
                    if (node, grows) in visited:
                        continue
                    visited.add((node, grows))
                    for child, wraps in self.type_flows.get(node, ()):
                        stack.append((child, grows or wraps))
                self.type_flows.setdefault(source, []).append(edge)

    def _specialize(
        self,
        template: ast.FunctionDecl,
        bindings: dict[str, str],
        parameters: tuple[str, ...],
        return_type: str,
    ) -> str:
        arguments = ",".join(bindings[name] for name in template.type_parameters)
        name = f"{template.name}<{arguments}>"
        key = (template.module_path, name)
        if key not in self.signatures:
            instance = deepcopy(template)
            instance.name = name
            instance.specialization_of = template.name
            instance.type_parameters = ()
            for parameter, type_name in zip(instance.parameters, parameters):
                parameter.resolved_type = type_name
            instance.resolved_return_type = return_type
            self.signatures[key] = FunctionSignature(parameters, return_type, instance)
            self.pending.append((instance, bindings))
        return name

    def _printable(self, type_name: str) -> bool:
        # Ordered admits integers, Float and String, including Number-constrained T.
        return type_name == 'Bool' or self._satisfies(type_name, 'Ordered')

    def _satisfies(self, type_name: str, constraint: str) -> bool:
        allowed = CONSTRAINTS[constraint]
        if type_name.startswith("$"):
            bound = self.constraints.get(type_name[1:])
            return bound is not None and CONSTRAINTS[bound] <= allowed
        return type_name in allowed

    def _binary_result_type(
        self, expression: ast.BinaryExpr, left_type: str, right_type: str
    ) -> str:
        operator = expression.operator
        if operator in ("&&", "||"):
            self._require_same_type(expression.left.span, "Bool", left_type)
            self._require_same_type(expression.right.span, "Bool", right_type)
            return "Bool"

        if operator in ("==", "!="):
            self._require_same_type(expression.right.span, left_type, right_type)
            if not self._satisfies(left_type, "Equatable"):
                type_name = self._display_type(left_type)
                self._fail(expression.span, f"values of type {type_name} cannot be compared")
            return "Bool"

        self._require_same_type(expression.right.span, left_type, right_type)
        if operator == "+" and left_type in ("String", "Bytes"):
            return left_type
        if operator in ("<", "<=", ">", ">="):
            if not self._satisfies(left_type, "Ordered"):
                self._fail(expression.span, f"operator '{operator}' requires numeric or String operands")
            return "Bool"
        if operator == "%" and left_type not in INTEGERS:
            self._fail(expression.span, "operator '%' requires Int or fixed-width integer operands")
        if not self._satisfies(left_type, "Number"):
            self._fail(expression.span, f"operator '{operator}' requires numeric operands")
        return left_type

    def _declare(self, name: str, variable: Variable, span: Span) -> None:
        current_scope = self.scopes[-1]
        if name in current_scope:
            self._fail(span, f"'{name}' is already declared in this scope")
        current_scope[name] = variable
        self._record_local(variable.declaration, variable)

    def _record_local(self, span: Span, variable: Variable) -> None:
        if self.locals_index is not None:
            # The template is checked before its specializations. Keep T at
            # its declaration, even when a later call instantiates T = Int.
            self.locals_index.setdefault(self.current_source.path, {}).setdefault(span, variable)

    def _find_variable(self, name: str, span: Span) -> Variable:
        for index in range(len(self.scopes) - 1, -1, -1):
            variable = self.scopes[index].get(name)
            if variable is not None:
                # Each enclosing lambda between the use and its declaration
                # must carry the binding, even if only an inner body reads it.
                for boundary, captures in reversed(self.lambda_scopes):
                    if index >= boundary:
                        break
                    if name not in captures:
                        value = ast.NameExpr(span, name)
                        value.inferred_type = variable.type_name
                        captures[name] = value
                self._record_local(span, variable)
                return variable
        choices = (key for scope in reversed(self.scopes) for key in scope)
        self._fail(span, f"unknown variable '{name}'", hint=_name_hint(name, choices))

    def _require_same_type(self, span: Span, expected: str, actual: str) -> None:
        if expected != actual:
            expected_name = self._display_type(expected)
            actual_name = self._display_type(actual)
            self._fail(
                span,
                f"type mismatch: expected {expected_name}, found {actual_name}; "
                "implicit conversions are not supported",
            )

    def _check_map_mutation(self, expression: ast.CallExpr, argument_types: list[str]) -> str:
        name = expression.name
        count = 1 if name == 'clear' else 2
        if len(argument_types) != count:
            self._fail(expression.name_span, f"'{name}' expects {count} arguments, found {len(argument_types)}")
        table = expression.arguments[0]
        pair = map_types(argument_types[0])
        if pair is None:
            self._fail(table.span, f"'{name}' requires a Map")
        if not isinstance(table, ast.NameExpr) or not self._find_variable(table.name, table.name_span).elements_mutable:
            self._fail(table.span, f"'{name}' requires a mutable map variable")
        if count == 2:
            expected = pair[0] if name == 'map_remove' else 'Int'
            self._require_same_type(expression.arguments[1].span, expected, argument_types[1])
        expression.inferred_type = 'Bool' if name == 'map_remove' else 'Unit'
        return expression.inferred_type

    def _check_array_builtin(
        self, expression: ast.CallExpr, argument_types: list[str]
    ) -> str:
        expected_count = {'pop': 1, 'clear': 1, 'take_bytes': 1, 'copy_into': 5,
                          'append_from': 4}.get(expression.name, 2)
        if len(argument_types) != expected_count:
            self._fail(
                expression.name_span,
                f"'{expression.name}' expects {expected_count} arguments, found {len(argument_types)}",
            )

        first_argument = expression.arguments[0]
        element_type = self._array_element_type(argument_types[0])
        if element_type is None:
            self._fail(first_argument.span, f"'{expression.name}' requires an Array value")
        if not isinstance(first_argument, ast.NameExpr):
            self._fail(first_argument.span, f"'{expression.name}' requires an array variable")
        variable = self._find_variable(first_argument.name, first_argument.name_span)
        if not variable.elements_mutable:
            self._fail(first_argument.span, f"'{expression.name}' requires a mutable array variable")

        if expression.name == "push":
            self._require_same_type(expression.arguments[1].span, element_type, argument_types[1])
            result_type = "Unit"
        elif expression.name == "pop":
            result_type = element_type
        elif expression.name == "take_bytes":
            self._require_same_type(first_argument.span, "Array<U8>", argument_types[0])
            result_type = "Bytes"
        elif expression.name in ("copy_into", "append_from"):
            source = 2 if expression.name == "copy_into" else 1
            for i in range(1, expected_count):
                if i != source:
                    self._require_same_type(expression.arguments[i].span, "Int", argument_types[i])
            if not (element_type == "U8" and argument_types[source] == "Bytes"):
                self._require_same_type(expression.arguments[source].span, argument_types[0], argument_types[source])
            result_type = "Unit"
        elif expression.name == "clear":
            result_type = "Unit"
        else:
            self._require_same_type(expression.arguments[1].span, "Int", argument_types[1])
            result_type = "Unit"
        expression.inferred_type = result_type
        return result_type

    @staticmethod
    def _array_element_type(type_name: str | None) -> str | None:
        if type_name is None or not type_name.startswith("Array<") or not type_name.endswith(">"):
            return None
        return type_name[6:-1]

    def _is_collection(self, type_name: str) -> bool:
        return self._array_element_type(type_name) is not None or map_types(type_name) is not None

    def _type_leaves(self, type_name: str):
        base, args = _type_parts(type_name)
        yield base
        for arg in args:
            yield from self._type_leaves(arg)

    def _check_visible_leaves(self, type_name: str, span: Span) -> None:
        for leaf in self._type_leaves(type_name):
            struct = self.structs.get(leaf)
            if struct is not None and not struct.is_builtin:
                self._check_type_visibility(struct, span)

    def _validate_map_types(self, key: str, value: str, span: Span) -> None:
        if key not in INTEGERS and key not in ("Bool", "String") and not key.startswith("$"):
            self._fail(span, f"Map key must be an integer, Bool, or String, found {self._display_type(key)}")
        if value == "Unit":
            self._fail(span, "Map values cannot have type Unit")

    def _ensure_type(self, type_name: str, span: Span) -> None:
        """Materialize named layouts from already resolved, module-qualified types."""
        pending = [type_name]
        while pending:
            current = pending.pop()
            if current in self.layouts:
                continue
            base, args = _type_parts(current)
            pending.extend(args)
            if base == "Map":
                self._validate_map_types(*args, span)
            declaration = self.structs.get(base)
            if declaration is None:
                continue
            layout = declaration
            if args:
                bindings = dict(zip(declaration.type_parameters, args))
                layout = copy(declaration)
                layout.type_parameters = ()
                layout.fields = [copy(field) for field in declaration.fields]
                for field in layout.fields:
                    field.resolved_type = self._substitute(field.resolved_type, bindings)
            # Cache first: Node<T> can contain children of type Array<Node<T>>.
            self.layouts[current] = layout
            pending.extend(field.resolved_type for field in layout.fields)

    def _require_known_type(self, type_name: str, span: Span, *, constructor: bool = False) -> str:
        resolved = self._resolve_type(type_name, span, constructor=constructor)
        self._ensure_type(resolved, span)
        return resolved

    def _resolve_type(self, type_name: str, span: Span, *, constructor: bool = False) -> str:
        base, raw_args = _type_parts(type_name)
        # Only the constructor's own name already has an exact span. Its type
        # arguments, like annotations, are indexed separately by the parser.
        args = tuple(self._resolve_type(part, span) for part in raw_args)
        if base == "Map":
            self._validate_map_types(*args, span)
        elif base == "Array":
            if args[0] == "Unit":
                self._fail(span, "Array elements cannot have type Unit")
        elif base in SUPPORTED_TYPES or base in self.type_bindings:
            if args:
                self._fail(span, f"'{base}' does not accept type arguments")
            return self.type_bindings.get(base, base)
        else:
            base = self._resolve_struct_name(base, span, constructor=constructor)
            count = len(self.structs[base].type_parameters)
            if len(args) != count:
                noun = "argument" if count == 1 else "arguments"
                self._fail(span, f"{self.structs[base].kind} '{base}' expects {count} type {noun}, found {len(args)}")
            if "Unit" in args:
                self._fail(span, f"{self.structs[base].kind} type arguments cannot be Unit")
        return _applied_type(base, args)

    def _type_name_span(self, type_name: str, span: Span) -> Span:
        module = self.modules[self.current_module_path]
        for name, token in module.type_names:
            if token.start >= span.start and name == type_name:
                return token
        return span

    def _resolve_struct_name(self, type_name: str, span: Span, *, constructor: bool) -> str:
        if "." in type_name:
            struct = self.structs.get(type_name)
            module_path = tuple(type_name.split(".")[:-1])
            if struct is None:
                if (
                    module_path in self.modules
                    and module_path != self.current_module_path
                    and module_path not in self.imports.get(self.current_module_path, set())
                ):
                    module_name = ".".join(module_path)
                    self._fail(span, f"module '{module_name}' is not imported")
                hint = None
                if module_path in self.imports[self.current_module_path] or module_path == self.current_module_path:
                    member = type_name.rsplit('.', 1)[1]
                    choices = (s.name for s in self.modules[module_path].structs
                               if s.is_public or module_path == self.current_module_path)
                    hint = _name_hint(member, choices)
                    if hint and not constructor:
                        span = self._type_name_span(type_name, span)
                self._fail(span, f"unknown type '{type_name}'", hint=hint)
            self._check_type_visibility(struct, span)
            return type_name

        local_type = self._struct_type_name(self.current_module_path, type_name)
        if local_type in self.structs:
            return local_type

        imported_paths = self.imports.get(self.current_module_path, set())
        imported_structs = [
            self.structs[self._struct_type_name(module_path, type_name)]
            for module_path in imported_paths
            if self._struct_type_name(module_path, type_name) in self.structs
        ]
        public_structs = [struct for struct in imported_structs if struct.is_public]
        if len(public_structs) > 1:
            self._fail(span, f"type '{type_name}' is ambiguous; use a module-qualified type name")
        if public_structs:
            return self._struct_type_name(public_structs[0].module_path, type_name)
        if imported_structs:
            self._fail(span, f"{imported_structs[0].kind} '{type_name}' is private")

        matching_structs = [
            struct for struct in self.structs.values() if struct.name == type_name
        ]
        if len(matching_structs) == 1:
            struct = matching_structs[0]
            if struct.module_path not in imported_paths:
                self._fail(span, f"module containing type '{type_name}' is not imported")
            self._fail(span, f"{struct.kind} '{type_name}' is private")
        if matching_structs:
            self._fail(
                span,
                f"type '{type_name}' is not visible; import its module and qualify the type name",
            )
        self._fail(span, f"unknown type '{type_name}'")

    def _check_type_visibility(self, struct: ast.StructDecl, span: Span) -> None:
        if struct.module_path == self.current_module_path:
            return
        if struct.module_path not in self.imports.get(self.current_module_path, set()):
            module_name = ".".join(struct.module_path)
            self._fail(span, f"module '{module_name}' is not imported")
        if not struct.is_public:
            self._fail(span, f"{struct.kind} '{struct.name}' is private")

    @staticmethod
    def _struct_type_name(module_path: tuple[str, ...], name: str) -> str:
        return ".".join((*module_path, name))

    def _display_type(self, type_name: str | None) -> str:
        if type_name is None:
            return "<unresolved>"
        return type_name.replace("$", "")

    def _order_struct_layouts(self) -> dict[str, ast.StructDecl]:
        # A C field stored by value needs a complete type, even across imports.
        ordered = {}
        states: dict[str, int] = {}

        def visit(type_name: str) -> None:
            struct = self.layouts[type_name]
            states[type_name] = 1
            for field in struct.fields:
                child_type = field.resolved_type
                if child_type not in self.layouts:
                    continue
                child_state = states.get(child_type, 0)
                if child_state == 1:
                    self.current_source = self.modules[struct.module_path].source
                    self.current_module_path = struct.module_path
                    member = 'enum payloads' if struct.is_enum else 'struct fields'
                    self._fail(field.span, f"{member} cannot form a recursive value type")
                if child_state == 0:
                    visit(child_type)
            states[type_name] = 2
            if "$" not in type_name:
                ordered[type_name] = struct

        for type_name in self.layouts:
            if states.get(type_name, 0) == 0:
                visit(type_name)
        return ordered

    def _fail(self, span: Span, message: str, source: SourceFile | None = None, *,
              hint: tuple[str, str] | None = None) -> None:
        source = source or self.current_source
        # Offer a single edit only if this span covers exactly the misspelled identifier.
        # Some synthetic calls and types are checked at a wider declaration span.
        replacement = None
        if hint and source.text[span.start:span.end] == hint[0]:
            replacement = hint[1]
            message += f" (did you mean '{replacement}'?)"
        raise CompileError(source, span, message, replacement=replacement)

    def _eof_span(self) -> Span:
        return Span(len(self.source.text), len(self.source.text))
