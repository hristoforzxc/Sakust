from __future__ import annotations

from dataclasses import dataclass, field, fields

from .source import Span


@dataclass(slots=True)
class Program:
    modules: list[Module]

    @property
    def functions(self) -> list[FunctionDecl]:
        return [function for module in self.modules for function in module.functions]


@dataclass(slots=True)
class ModuleImport:
    module_path: tuple[str, ...]
    span: Span


@dataclass(slots=True)
class StructField:
    name: str
    type_name: str | None  # Only a payload-free enum variant omits the type.
    span: Span
    json_names: tuple[str, ...] = ()  # Canonical external name, then read aliases in priority order.
    resolved_type: str | None = field(default=None, init=False)

    @property
    def wire_names(self) -> tuple[str, ...]:
        return self.json_names or (self.name,)


@dataclass(slots=True)
class StructDecl:
    # Both named value types use the same visibility, generic specialization
    # and layout dependency graph. Enum members are alternatives, not fields.
    name: str
    fields: list[StructField]
    span: Span
    is_public: bool = False
    module_path: tuple[str, ...] = ()
    name_span: Span | None = None
    is_builtin: bool = False
    type_parameters: tuple[str, ...] = ()
    is_enum: bool = False

    @property
    def kind(self) -> str:
        return 'enum' if self.is_enum else 'struct'


@dataclass(slots=True)
class Module:
    module_path: tuple[str, ...]
    source: SourceFile
    imports: list[ModuleImport]
    structs: list[StructDecl]
    functions: list[FunctionDecl]
    type_names: list[tuple[str, Span]] = field(default_factory=list)


@dataclass(slots=True)
class Parameter:
    name: str
    type_name: str
    span: Span
    resolved_type: str | None = field(default=None, init=False)


@dataclass(slots=True)
class FunctionDecl:
    name: str
    parameters: list[Parameter]
    return_type: str
    body: BlockStmt | None  # An extern declaration has a signature but no Sakust body.
    span: Span
    is_public: bool = False
    module_path: tuple[str, ...] = ()
    name_span: Span | None = None
    type_parameters: tuple[str, ...] = ()
    specialization_of: str | None = None
    constraints: dict[str, str] = field(default_factory=dict)
    resolved_return_type: str | None = field(default=None, init=False)


@dataclass(slots=True)
class Expr:
    span: Span
    inferred_type: str | None = field(default=None, init=False, repr=False)


@dataclass(slots=True)
class IntExpr(Expr):
    value: int


@dataclass(slots=True)
class FloatExpr(Expr):
    value: float


@dataclass(slots=True)
class BoolExpr(Expr):
    value: bool


@dataclass(slots=True)
class StringExpr(Expr):
    value: str


@dataclass(slots=True)
class InterpolatedExpr(Expr):
    parts: list[Expr]


@dataclass(slots=True)
class ArrayExpr(Expr):
    elements: list[Expr]


@dataclass(slots=True)
class MapExpr(Expr):
    entries: list[tuple[Expr, Expr]]


@dataclass(slots=True)
class StructExpr(Expr):
    type_name: str
    fields: list[tuple[str, Expr]]
    name_span: Span
    field_spans: list[Span]


@dataclass(slots=True)
class VariantExpr(Expr):
    type_name: str | None
    type_span: Span  # The leading :: for a constructor with contextual type.
    name: str
    name_span: Span
    payload: Expr | None
    tag: int = field(init=False)


@dataclass(slots=True)
class NameExpr(Expr):
    name: str
    name_span: Span = field(init=False)

    def __post_init__(self):
        # Parentheses later extend the expression, but not its identifier.
        self.name_span = self.span


@dataclass(slots=True)
class LambdaExpr(Expr):
    parameters: list[NameExpr]
    body: Expr
    # Free variables in first-use order. They are evaluated at the call site,
    # including for defer, and are not additional uses in the source tree.
    captures: list[NameExpr] = field(default_factory=list, init=False, repr=False)


@dataclass(slots=True)
class UnaryExpr(Expr):
    operator: str
    operand: Expr


@dataclass(slots=True)
class IfExpr(Expr):
    condition: Expr
    then_value: Expr
    else_value: Expr


@dataclass(slots=True)
class BinaryExpr(Expr):
    left: Expr
    operator: str
    right: Expr


@dataclass(slots=True)
class CallExpr(Expr):
    name: str
    arguments: list[Expr]
    name_span: Span
    module_path: tuple[str, ...] = ()
    type_arguments: tuple[str, ...] = ()
    resolved_module_path: tuple[str, ...] | None = field(default=None, init=False, repr=False)
    resolved_name: str | None = field(default=None, init=False, repr=False)
    parallel_worker: tuple[tuple[str, ...], str] | None = field(default=None, init=False, repr=False)
    array_callback: tuple[tuple[str, ...], str] | None = field(default=None, init=False, repr=False)

    @property
    def array_lambda(self) -> LambdaExpr | None:
        if self.arguments and isinstance(self.arguments[-1], LambdaExpr):
            return self.arguments[-1]
        return None


@dataclass(slots=True)
class PropagateExpr(Expr):
    operand: Expr
    operator_span: Span
    return_type: str = field(init=False)
    success_name: str = field(init=False)
    failure_type: str | None = field(init=False)
    failure_tag: int = field(init=False)


@dataclass(slots=True)
class IndexExpr(Expr):
    target: Expr
    index: Expr


@dataclass(slots=True)
class FieldExpr(Expr):
    target: Expr
    name: str
    name_span: Span


@dataclass(slots=True)
class Stmt:
    span: Span


@dataclass(slots=True)
class BlockStmt(Stmt):
    statements: list[Stmt]


@dataclass(slots=True)
class VarDeclStmt(Stmt):
    name: str
    mutable: bool
    annotation: str | None
    initializer: Expr
    name_span: Span
    resolved_type: str | None = field(default=None, init=False)


@dataclass(slots=True)
class AssignStmt(Stmt):
    name: str
    value: Expr
    name_span: Span


@dataclass(slots=True)
class AssignIndexStmt(Stmt):
    name: str
    index: Expr
    value: Expr
    name_span: Span
    element_type: str | None = field(default=None, init=False)
    is_map: bool = field(default=False, init=False)


@dataclass(slots=True)
class AssignFieldStmt(Stmt):
    target: FieldExpr
    value: Expr


@dataclass(slots=True)
class AssignNestedIndexStmt(Stmt):
    target: IndexExpr
    value: Expr


@dataclass(slots=True)
class UpdateStmt(Stmt):
    # The left operand is both the read and the destination. Keep one copy
    # so effects, references and specialization visit each index exactly once.
    value: BinaryExpr


@dataclass(slots=True)
class ReturnStmt(Stmt):
    value: Expr | None


@dataclass(slots=True)
class ExprStmt(Stmt):
    expression: Expr


@dataclass(slots=True)
class DeferStmt(Stmt):
    call: CallExpr


@dataclass(slots=True)
class IfStmt(Stmt):
    condition: Expr
    then_branch: BlockStmt
    else_branch: BlockStmt | None


@dataclass(slots=True)
class MatchArm:
    name: str
    name_span: Span
    binding: str | None
    binding_span: Span | None
    body: BlockStmt
    tag: int = field(init=False)
    payload_type: str = field(init=False)


@dataclass(slots=True)
class MatchStmt(Stmt):
    value: Expr
    arms: list[MatchArm]


@dataclass(slots=True)
class WhileStmt(Stmt):
    condition: Expr
    body: BlockStmt


@dataclass(slots=True)
class ForStmt(Stmt):
    name: str
    start: Expr
    end: Expr
    body: BlockStmt
    name_span: Span


@dataclass(slots=True)
class ForEachStmt(Stmt):
    name: str
    name_span: Span
    collection: Expr
    body: BlockStmt
    value_name: str | None
    value_span: Span | None


@dataclass(slots=True)
class BreakStmt(Stmt):
    pass


@dataclass(slots=True)
class ContinueStmt(Stmt):
    pass


def walk(node, *, skip_returns=False):
    """Visit executable nodes, including expressions in map and struct literals."""
    if isinstance(node, (tuple, list)):
        for item in node:
            yield from walk(item, skip_returns=skip_returns)
    elif isinstance(node, (Expr, Stmt, MatchArm)):
        yield node
        if skip_returns and isinstance(node, ReturnStmt):
            return
        for member in fields(node):
            # Type-checker annotations are not children and may not exist yet.
            if member.init:
                yield from walk(getattr(node, member.name), skip_returns=skip_returns)
