"""Source-level navigation over a checked program. No generated names or C offsets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import ast
from .checker import ARRAY_OPERATIONS, BUILTIN_NAMES, RESULT_TYPES, CheckedProgram, LocalBindings, TypeChecker
from .compiler import DocumentPaths, ImportTokenCache, check_document, load_document
from .lexer import Lexer
from .native import NativeCompilerError
from .parser import Parser
from .project import ProjectError
from .source import CompileError, SourceFile, Span
from .tokens import Token


CHECK_ERRORS = (CompileError, ProjectError, NativeCompilerError, OSError, RecursionError)


class RenameError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Location:
    path: Path
    span: Span


@dataclass(frozen=True, slots=True)
class Symbol:
    span: Span
    detail: str
    target: Location | None


def declarations(module: ast.Module):
    return sorted([*(s for s in module.structs if not s.is_builtin), *module.functions],
                  key=lambda decl: decl.span.start)


def signature(decl: ast.FunctionDecl | ast.StructDecl) -> str:
    if isinstance(decl, ast.StructDecl):
        params = '<' + ', '.join(decl.type_parameters) + '>' if decl.type_parameters else ''
        return f'{decl.kind} {decl.name}{params}'
    args = ', '.join(f'{p.name}: {p.resolved_type or p.type_name}' for p in decl.parameters)
    params = [f'{t}: {decl.constraints[t]}' if t in decl.constraints else t for t in decl.type_parameters]
    types = '<' + ', '.join(params) + '>' if params else ''
    result = decl.resolved_return_type or decl.return_type
    return f'func {decl.name}{types}({args}) -> {result}'.replace('$', '')


def field_name(field: ast.StructField) -> Span:
    return Span(field.span.start, field.span.start + len(field.name))


def variant_detail(owner, name, payload):
    args = f'({payload})' if payload and payload != 'Unit' else ''
    return f'{owner}::{name}{args}'.replace('$', '')


class Index:
    def __init__(self, checked: CheckedProgram, bindings: LocalBindings, *,
                 source_paths: DocumentPaths | None = None):
        self.modules = {m.module_path: m for m in checked.program.modules}
        if source_paths is None:
            source_paths = DocumentPaths()
        self.paths = {key: source_paths[m.source.path] for key, m in self.modules.items()
                      if Path(m.source.path).suffix == '.sak'}
        self.files = {path: self.modules[key] for key, path in self.paths.items()}
        self.bindings = {path: bindings.get(m.source.path, {}) for path, m in self.files.items()}
        self.symbols: dict[Path, list[Symbol]] = {}
        self.callbacks: set[tuple[Path, int]] = set()
        self.structs = {'.'.join((*m.module_path, s.name)): s for m in self.modules.values()
                        for s in m.structs if not s.is_builtin}
        self.checked = checked
        for path, module in self.files.items():
            self.symbols[path] = list(self._symbols(path, module))

    def _location(self, decl, span=None):
        return Location(self.paths[decl.module_path], span or decl.name_span)

    def _function(self, span, key):
        decl = self.checked.signatures[key].declaration
        return Symbol(span, signature(decl), self._location(decl))

    def _field(self, owner, name, span, inferred):
        struct = self.structs.get(owner.partition('<')[0])
        target = None
        if struct:
            original = next(f for f in struct.fields if f.name == name)
            target = self._location(struct, field_name(original))
        return Symbol(span, f'{name}: {inferred}'.replace('$', ''), target)

    def _variant(self, owner, node, payload):
        enum = self.structs[owner.partition('<')[0]]
        target = self._location(enum, field_name(enum.fields[node.tag]))
        return Symbol(node.name_span, variant_detail(owner, node.name, payload), target)

    def _symbols(self, path, module):
        for span, variable in self.bindings[path].items():
            name = module.source.text[span.start:span.end]
            yield Symbol(span, f'{name}: {variable.type_name}'.replace('$', ''),
                         Location(path, variable.declaration))
        visible = {}
        for imp in module.imports:
            imported = self.modules[imp.module_path]
            yield Symbol(imp.span, 'import ' + '.'.join(imp.module_path),
                         Location(self.paths[imp.module_path], Span(0, 0)))
            visible.update((s.name, s) for s in imported.structs if s.is_public)
        visible.update((s.name, s) for s in module.structs if not s.is_builtin)
        for name, span in module.type_names:
            struct = self.structs.get(name) if '.' in name else visible.get(name)
            if struct and not any(name in d.type_parameters and d.span.start <= span.start < d.span.end
                                  for d in (*module.structs, *module.functions)):
                yield Symbol(span, signature(struct), self._location(struct))
        for decl in declarations(module):
            yield Symbol(decl.name_span, signature(decl), Location(path, decl.name_span))
            if isinstance(decl, ast.StructDecl):
                for f in decl.fields:
                    name = field_name(f)
                    detail = (variant_detail(decl.name, f.name, f.type_name) if decl.is_enum
                              else f'{f.name}: {f.type_name}')
                    yield Symbol(name, detail, Location(path, name))
                continue
            for node in ast.walk(decl.body):
                if isinstance(node, ast.CallExpr):
                    if node.resolved_name is not None:
                        yield self._function(node.name_span, (node.resolved_module_path, node.resolved_name))
                    else:
                        args = ', '.join(a.inferred_type or 'func' for a in node.arguments)
                        detail = f'{node.name}({args}) -> {node.inferred_type}'.replace('$', '')
                        yield Symbol(node.name_span, detail, None)
                    callback = node.parallel_worker or node.array_callback
                    if callback:
                        span = node.arguments[-1].name_span
                        self.callbacks.add((path, span.start))
                        yield self._function(span, callback)
                elif isinstance(node, ast.VariantExpr):
                    enum = self.structs[node.inferred_type.partition('<')[0]]
                    yield Symbol(node.type_span, 'enum ' + node.inferred_type.replace('$', ''), self._location(enum))
                    yield self._variant(node.inferred_type, node, node.payload.inferred_type if node.payload else None)
                elif isinstance(node, ast.MatchStmt):
                    for arm in node.arms:
                        yield self._variant(node.value.inferred_type, arm, arm.payload_type)
                elif isinstance(node, ast.PropagateExpr):
                    owner = node.operand.inferred_type
                    enum = self.structs[owner.partition('<')[0]]
                    variant = enum.fields[node.failure_tag]
                    failure = variant_detail(node.return_type, variant.name, node.failure_type)
                    detail = f'{owner}? -> {node.inferred_type}; return {failure}'.replace('$', '')
                    yield Symbol(node.operator_span, detail, self._location(enum, field_name(variant)))
                elif isinstance(node, ast.StructExpr):
                    struct = self.structs.get(node.inferred_type.partition('<')[0])
                    if struct:
                        yield Symbol(node.name_span, 'struct ' + node.inferred_type.replace('$', ''),
                                     self._location(struct))
                    for (name, value), span in zip(node.fields, node.field_spans):
                        yield self._field(node.inferred_type, name, span, value.inferred_type)
                elif isinstance(node, ast.FieldExpr) and node.inferred_type:
                    yield self._field(node.target.inferred_type, node.name, node.name_span, node.inferred_type)
                elif isinstance(node, ast.Expr) and node.inferred_type and not isinstance(node, ast.NameExpr):
                    yield Symbol(node.span, node.inferred_type.replace('$', ''), None)

    def lookup(self, path: Path, offset: int) -> Symbol | None:
        matches = (s for s in self.symbols[path] if s.span.start <= offset < s.span.end)
        return min(matches, key=lambda s: s.span.end - s.span.start, default=None)

    def rename(self, path: Path, span: Span, name: str, buffers: dict[Path, bytes], *,
               import_cache: ImportTokenCache | None = None) -> list[Span]:
        if not (name.isascii() and name.isidentifier()) or name in Lexer._KEYWORDS:
            raise RenameError('Expected a non-reserved Sakust identifier')
        before = self.bindings[path]
        declaration = before[span].declaration
        source = self.files[path].source.text
        edits, fragments = [], []
        shifted = {}
        cursor = delta = 0
        for use in sorted(before, key=lambda s: s.start):
            start = use.start + delta
            if before[use].declaration == declaration:
                fragments.extend((source[cursor:use.start], name))
                edits.append(use)
                cursor = use.end
                delta += len(name) - (use.end - use.start)
            shifted[use] = Span(start, use.end + delta)
        fragments.append(source[cursor:])

        # A shadowed name of the same type still compiles. Compare the binding
        # of *every* use, including references to the old owner of the new name.
        bindings = {}
        try:
            checked = check_document(path, {**buffers, path: ''.join(fragments).encode()}, bindings,
                                     import_cache=import_cache)
        except CHECK_ERRORS as error:
            raise RenameError(str(error)) from error
        module = next(m for m in checked.program.modules if m.module_path == self.files[path].module_path)
        after = bindings.get(module.source.path, {})
        expected = {shifted[use]: shifted[var.declaration] for use, var in before.items()}
        if {s: v.declaration for s, v in after.items()} != expected:
            raise RenameError(f"Renaming to '{name}' would change which declaration a reference uses")
        return edits


def _items(module, public):
    for decl in declarations(module):
        if not public and isinstance(decl, ast.FunctionDecl) and decl.name in BUILTIN_NAMES:
            continue  # Only module-qualified completion can offer this export.
        if not public or decl.is_public:
            kind = (13 if decl.is_enum else 22) if isinstance(decl, ast.StructDecl) else 3
            yield {'label': decl.name, 'kind': kind, 'detail': signature(decl)}


class _AtCursor(Exception):
    """Stop a speculative check before the incomplete expression can fail."""


class _CompletionChecker(TypeChecker):
    _CALL_ARITY = {**dict.fromkeys(ARRAY_OPERATIONS, 2), 'array_fold': 3, 'task_start': 2,
                   'parallel_map': 3, 'parallel_serve': 6, 'parallel_accept': 5}

    def __init__(self, program, path, cursor):
        super().__init__(program.modules[0].source)
        self.document = next(m for m in program.modules if Path(m.source.path).resolve() == path)
        self.cursor = cursor
        self.items = []
        self.members_only = False
        self.map_result = None

    def _members(self, owner, *, variants, exclude=()):
        # A known receiver can have no visible fields. In that case an
        # identically named import must not supply unrelated suggestions.
        self.members_only = True
        layout = self.layouts.get(owner)
        if not layout or layout.is_enum != variants:
            return
        original = self.structs[owner.partition('<')[0]]
        for field, concrete in zip(original.fields, layout.fields):
            if field.name in exclude:
                continue
            try:
                self._check_visible_leaves(field.resolved_type, self.cursor)
            except CompileError:
                continue
            detail = self._display_type(concrete.resolved_type)
            if variants:
                detail = variant_detail(owner, field.name, detail)
            self.items.append({'label': field.name, 'kind': 20 if variants else 5, 'detail': detail})

    def _check_match(self, statement):
        if self.current_source is self.document.source and any(a.name_span == self.cursor for a in statement.arms):
            handled = {a.name for a in statement.arms if a.name_span != self.cursor}
            self._members(self._check_expression(statement.value), variants=True, exclude=handled)
            raise _AtCursor
        return super()._check_match(statement)

    def _resolve_callback(self, call, args, types):
        reference = call.arguments[-1]
        if (self.current_source is not self.document.source or
                getattr(reference, 'name_span', None) != self.cursor):
            return super()._resolve_callback(call, args, types)
        # The optional context may be a value like cfg[0]. instead of a module.
        context = call.name in ('parallel_accept', 'parallel_serve') and len(call.arguments) == self._CALL_ARITY[call.name]
        try:
            target = self._callback_target(call, args)
        except CompileError:
            if context:
                self._check_expression(reference)
            raise
        if context and target.module_path not in self.imports[self.current_module_path]:
            self._check_expression(reference)
        if context:
            # A local object and an imported module can have the same name.
            # Both cfg.port and cfg.handler are useful before the next comma.
            try:
                owner = self._check_expression(reference.target)
            except CompileError:
                pass  # Only a module, with no same-named local object.
            else:
                self._members(owner, variants=False)
        module = self.modules.get(target.module_path) if target.module_path else self.document
        self.members_only = True
        if not module:
            raise _AtCursor
        expected = {'array_filter': 'Bool', 'array_all': 'Bool', 'array_any': 'Bool',
                    'array_fold': types[0], 'parallel_accept': 'Int', 'parallel_serve': 'std.server.Reply'}.get(call.name, self.map_result)
        # Only declarations can be passed by name. Check generic constraints,
        # parameter types and visibility without specializing every suggestion.
        for function in module.functions:
            target.name = function.name
            old_size = len(self.layouts)
            try:
                _, result = self._match_call(target, types, {})
                if result == 'Unit' or (expected is not None and result != expected):
                    continue
                if function.type_parameters:
                    self._ensure_type(result, reference.name_span)
                if call.name == 'task_start':
                    self._check_transfer(call.name, reference, result, returning=True)
            except CompileError:
                continue
            finally:
                # _ensure_type only appends missing layouts, including before a
                # nested field can fail. Discard new entries in LIFO order.
                while len(self.layouts) > old_size:
                    self.layouts.popitem()
            self.items.append({'label': function.name, 'kind': 3, 'detail': signature(function)})
        raise _AtCursor

    def _check_expression(self, expression, expected=None):
        # Pad only the speculative call. The checker normally rejects missing
        # arguments before visiting a partly typed input, seed or worker count.
        if (self.current_source is self.document.source and isinstance(expression, ast.CallExpr)
                and not expression.module_path and expression.name in self._CALL_ARITY
                and expression.span.start <= self.cursor.start < expression.span.end):
            args = expression.arguments
            arity = self._CALL_ARITY[expression.name]
            if (expression.name in ('parallel_accept', 'parallel_serve') and len(args) == arity and
                    getattr(args[-1], 'name_span', None) != self.cursor):
                arity += 1  # The cursor is inside a context expression.
            while len(args) < arity:
                args.append(ast.NameExpr(expression.name_span, '__missing'))
            if expression.name in ('array_map', 'parallel_map') and getattr(args[-1], 'name_span', None) == self.cursor:
                self.map_result = self._array_element_type(expected)
        if (self.current_source is self.document.source and isinstance(expression, ast.StructExpr)
                and self.cursor in expression.field_spans):
            owner = self._require_known_type(expression.type_name, expression.name_span)
            supplied = {name for (name, _), span in zip(expression.fields, expression.field_spans)
                        if span != self.cursor}
            self._members(owner, variants=False, exclude=supplied)
            raise _AtCursor
        if (self.current_source is not self.document.source or
                getattr(expression, 'name_span', None) != self.cursor):
            return super()._check_expression(expression, expected)
        if isinstance(expression, ast.VariantExpr):
            self._members(self._variant_owner(expression, expected), variants=True)
        elif isinstance(expression, ast.FieldExpr):
            self._members(self._check_expression(expression.target), variants=False)
        else:
            scope = {name: v for frame in self.scopes for name, v in frame.items()}
            self.items = [{'label': name, 'kind': 6, 'detail': self._display_type(v.type_name)}
                          for name, v in scope.items()]
            self.items.extend(_items(self.document, False))
        raise _AtCursor


def _probe_tails(path, prefix, start, tokens, rest):
    # A complete document already has the arguments, closing delimiters and
    # forward declarations. Only reparse a prefix if the first probe failed.
    yield rest
    layout = {}
    end = len(prefix)
    probe = [*tokens, Token('IDENTIFIER', prefix[start:], Span(start, end)), Token('EOF', '', Span(end, end))]
    try:
        Parser(SourceFile(str(path), prefix), probe, layout=layout).parse_program()
    except (CompileError, RecursionError):
        # The parser marks blocks and type arguments as it enters them, even
        # when the expression itself has not been typed to the end yet.
        pass
    stack = []
    closers = {'LEFT_PAREN': ')', 'LEFT_BRACKET': ']', 'F_START': '"', 'F_OPEN': '}'}
    for t in tokens:
        role = layout.get(t.span.start, t.kind)
        if role == 'TYPE_OPEN':
            stack.append(('>', 'type'))
        elif role in ('TYPE_CLOSE', 'TYPE_CLOSE_ASSIGN') and stack and stack[-1][1] == 'type':
            stack.pop()
        elif t.kind in closers:
            stack.append((closers[t.kind], 'expression'))
        elif t.kind == 'LEFT_BRACE':
            stack.append(('}', 'block' if role == 'BLOCK_OPEN' else 'key'))
        elif not stack or t.kind == 'F_TEXT':
            continue
        elif stack[-1][0] == t.text:
            stack.pop()
        elif t.kind == 'COLON' and stack[-1][1] == 'key':
            stack[-1] = ('}', 'value')
        elif t.kind == 'COMMA' and stack[-1][1] == 'value':
            stack[-1] = ('}', 'key')
    if stack and stack[-1][1] == 'key' and rest.strip():
        # Preserve fields after the cursor and declarations below the current
        # function when a field still lacks its colon or its initializer.
        tail = rest.lstrip()
        yield ':0' + (tail[1:] if tail.startswith(':') else rest)
    # Complete each unfinished Map entry or struct field before closing the
    # literal. The checker stops at the cursor before checking the dummy value.
    suffix = []
    while stack and stack[-1][1] != 'block':
        closer, role = stack.pop()
        suffix.append(':0}' if role == 'key' else closer)
    closing = ''.join(c for c, _ in reversed(stack))
    expression = ''.join(suffix)
    yield expression + ';' + closing
    if tokens and tokens[-1].kind in ('LEFT_BRACE', 'RIGHT_BRACE'):
        # Keep any later match arms and forward declarations.
        yield ' {}' + rest
    yield expression + ' {}' + closing  # Match arm, condition or loop header.


def _probe(path, text, start, tokens, buffers, import_cache):
    # Replace just the word under the caret. Prefer the whole document for
    # forward declarations. At EOF, finish a simple expression and its blocks.
    end = start
    while end < len(text) and text[end].isascii() and (text[end].isalnum() or text[end] == '_'):
        end += 1
    marker = '__completion'
    prefix = text[:start] + marker
    for tail in _probe_tails(path, prefix, start, tokens, text[end:]):
        try:
            program, _ = load_document(path, {**buffers, path: (prefix + tail).encode()}, import_cache=import_cache)
            checker = _CompletionChecker(program, path, Span(start, len(prefix)))
            checker.check(program, require_main=False)
        except _AtCursor:
            return checker.items, checker.members_only
        except CHECK_ERRORS:
            continue
    return [], False


def code_tokens(source: SourceFile, offset: int) -> list[Token] | None:
    """Return the code prefix, or None in a literal or comment."""
    try:
        # A line comment swallows the sentinel; a string or block comment
        # produces a lexer error. Do not offer code inside either one.
        tokens = Lexer(SourceFile(source.path, source.text[:offset] + ';')).tokenize(incomplete_fields=True)[:-1]
    except (CompileError, RecursionError):
        return None
    if not tokens or tokens.pop().span.start != offset:
        return None
    # The sentinel splits an escaped '{{' in two and invents a field.
    if (tokens and tokens[-1].kind == 'F_OPEN' and tokens[-1].span.end == offset
            and source.text.startswith('{', offset)):
        return None
    return tokens


def completions(path: Path, source: SourceFile, offset: int, buffers: dict[Path, bytes], index: Index | None,
                *, import_cache: ImportTokenCache | None = None):
    """A trailing dot is a parse error. Recover imports from tokens up to the cursor,
    then let the actual project loader check visibility on a temporary root.
    """
    tokens = code_tokens(source, offset)
    if tokens is None:
        return []
    start = offset
    if tokens and tokens[-1].kind == 'IDENTIFIER' and tokens[-1].span.end == offset:
        start = tokens.pop().span.start
    if tokens and tokens[-1].kind == 'DOUBLE_COLON':
        return _probe(path, source.text, start, tokens, buffers, import_cache)[0]
    if not tokens or tokens[-1].kind != 'DOT':
        result, members_only = _probe(path, source.text, start, tokens, buffers, import_cache)
        if members_only:
            return result
        if not result and index:
            result.extend(_items(index.files[path], False))
        result.extend({'label': name, 'kind': 3} for name in sorted(BUILTIN_NAMES))
        result.extend({'label': name, 'kind': 22, 'detail': 'struct ' + name} for name in RESULT_TYPES)
        result.extend({'label': name, 'kind': 14} for name in (*Lexer._KEYWORDS, 'extern', 'defer', 'enum', 'match'))
        return result
    parts = []
    cursor = len(tokens)
    while cursor >= 2 and tokens[cursor-1].kind == 'DOT' and tokens[cursor-2].kind == 'IDENTIFIER':
        cursor -= 2
        parts.append(tokens[cursor].text)
    owner = tuple(reversed(parts))
    if (owner and index and (path, start) not in index.callbacks and tokens[cursor].span not in index.bindings[path] and
            owner in {i.module_path for i in index.files[path].imports}):
        return list(_items(index.modules[owner], True))
    # In incomplete documents, ask the checker whether this is a local value
    # before falling back to the import recovered from the prefix.
    result, members_only = _probe(path, source.text, start, tokens, buffers, import_cache)
    if members_only or not owner:
        return result
    for i, token in enumerate(tokens[:cursor]):
        if token.kind != 'IMPORT':
            continue
        end = i + 2 * len(owner)
        if end < cursor and tokens[end].kind == 'SEMICOLON' and (
                ''.join(t.text for t in tokens[i+1:end]) == '.'.join(owner)):
            text = f'import {".".join(owner)}; func main() {{}}'
            try:
                checked = check_document(path, {**buffers, path: text.encode()}, {}, import_cache=import_cache)
            except CHECK_ERRORS:
                return []
            for module in checked.program.modules:
                if module.module_path == owner:
                    return list(_items(module, True))
    return result
