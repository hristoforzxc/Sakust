"""Signature help for complete calls and for the unfinished expression at the caret."""

from __future__ import annotations

from pathlib import Path
import re

from . import ast
from .checker import BUILTIN_NAMES, BUILTIN_SIGNATURES, TypeChecker, _type_parts
from .compiler import ImportTokenCache, load_document
from .editor import CHECK_ERRORS, Index, _probe_tails, code_tokens
from .integers import NARROW
from .lexer import Lexer
from .parser import Parser
from .source import CompileError, SourceFile, Span
from .tokens import Token


# Parameter names for the fixed signatures in the checker. Unlisted unary
# operations take a single value. Use distinct labels even for equal types.
_NAMES = {
    'replace': ('text', 'old', 'new'), 'split': ('text', 'separator'), 'join': ('items', 'separator'),
    'assert': ('condition', 'message'), 'min': ('a', 'b'), 'max': ('a', 'b'), 'arg_at': ('index',),
    'try_read_line_limit': ('max_bytes',), 'try_read_chunk': ('size',), 'utf8_char': ('codepoint',),
    **{key: ('path',) for key in ('read_text', 'try_read_text', 'read_bytes', 'try_read_bytes')},
    **{key: ('path', 'text') for key in ('write_text', 'try_write_text')},
    **{key: ('path', 'data') for key in ('write_bytes', 'try_write_bytes')},
}

# The checker types these operations from the arguments, not a fixed tuple.
_OPERATIONS = {
    'push': ('Unit', 'items: Array<T>', 'value: T'), 'pop': ('T', 'items: Array<T>'),
    'take_bytes': ('Bytes', 'items: Array<U8>'),
    'clear': ('Unit', 'items: Array<T>'), 'reserve': ('Unit', 'items: Array<T>', 'capacity: Int'),
    'map_remove': ('Bool', 'map: Map<K, V>', 'key: K'),
    'has': ('Bool', 'map: Map<K, V>', 'key: K'), 'get_or': ('V', 'map: Map<K, V>', 'key: K', 'fallback: V'),
    'array_filled': ('Array<T>', 'length: Int', 'value: T'),
    'array_map': ('Array<U>', 'items: Array<T>', 'transform: (T) => U'),
    'array_filter': ('Array<T>', 'items: Array<T>', 'predicate: (T) => Bool'),
    'array_any': ('Bool', 'items: Array<T>', 'predicate: (T) => Bool'),
    'array_all': ('Bool', 'items: Array<T>', 'predicate: (T) => Bool'),
    'array_fold': ('U', 'items: Array<T>', 'initial: U', 'step: (U, T) => U'),
    'parallel_map': ('Array<U>', 'items: Array<T>', 'workers: Int', 'worker: (T) => U'),
    'task_start': ('std.result.Result<std.task.Task<U>, String>', 'value: T', 'worker: (T) => U'),
}


def _builtin(name, *, combined=False):
    if name in _OPERATIONS:
        yield _OPERATIONS[name]
        if name in ('clear', 'reserve'):
            yield 'Unit', 'map: Map<K, V>', *_OPERATIONS[name][2:]
    elif name == 'append_from':
        yield 'Unit', 'dest: Array<T>', 'source: Array<T>', 'start: Int', 'count: Int'
        yield 'Unit', 'dest: Array<U8>', 'source: Bytes', 'start: Int', 'count: Int'
    elif name == 'copy_into':
        yield 'Unit', 'dest: Array<T>', 'at: Int', 'source: Array<T>', 'start: Int', 'count: Int'
        yield 'Unit', 'dest: Array<U8>', 'at: Int', 'source: Bytes', 'start: Int', 'count: Int'
    elif name in ('print', 'str'):
        types = ('Int', 'Float', 'Bool', 'String', *NARROW)
        yield 'Unit' if name == 'print' else 'String', 'value: ' + ' | '.join(types)
    elif name == 'to_int':
        yield 'Int', 'value: Float | ' + ' | '.join(NARROW)
    elif name == 'bytes_from':
        yield 'Bytes', 'value: Array<Int> | Array<U8>'
    elif name == 'len':
        yield 'Int', 'value: String | Bytes | Array<T> | Map<K, V>'
    elif name in ('slice', 'byte_at'):
        for kind in (('String | Bytes',) if combined else ('String', 'Bytes')):
            if name == 'slice':
                yield kind, 'value: ' + kind, 'start: Int', 'end: Int'
            else:
                yield 'Int', 'value: ' + kind, 'index: Int'
    elif name == 'parallel_accept':
        common = ('std.tcp.AcceptResult', 'listener: std.tcp.Listener', 'workers: Int', 'timeout_ms: Int',
                  'connections: Int')
        yield *common, 'handler: (std.tcp.Connection) => Int'
        yield *common, 'context: T', 'handler: (std.tcp.Connection, T) => Int'
    elif name == 'parallel_serve':
        common = ('std.server.ServeResult', 'listener: std.server.Listener', 'workers: Int', 'max_bytes: Int',
                  'timeout_ms: Int', 'connections: Int')
        yield *common, 'handler: (std.server.Request) => std.server.Reply'
        yield *common, 'context: T', 'handler: (std.server.Request, T) => std.server.Reply'
    else:
        result, types = BUILTIN_SIGNATURES[name]
        names = _NAMES.get(name, ('value',) if types else ())
        yield result, *(f'{n}: {t}' for n, t in zip(names, types, strict=True))


def _info(name, result, *parameters):
    return {'label': f"{name}({', '.join(parameters)}) -> {result}",
            'parameters': [{'label': param} for param in parameters]}


def _declaration(name, decl, types):
    if types and len(types) == len(decl.type_parameters):
        bindings = dict(zip(decl.type_parameters, types))
        name += '<' + ', '.join(types) + '>'
    else:
        bindings = {}
        if decl.type_parameters:
            args = [f'{t}: {decl.constraints[t]}' if t in decl.constraints else t for t in decl.type_parameters]
            name += '<' + ', '.join(args) + '>'

    def display(t):
        # Only '$'-prefixed type variables can be substituted. A module or
        # struct with the same spelling must retain its identity.
        return re.sub(r'\$(\w+)', lambda m: bindings.get(m[1], m[1]), t)

    return _info(name, display(decl.resolved_return_type),
                 *(f'{p.name}: {display(p.resolved_type)}' for p in decl.parameters))


def _headers(source, tokens):
    """Retain declarations even when a different function body cannot be parsed."""
    parts = []
    start = depth = 0
    in_header = False
    for i, token in enumerate(tokens):
        if depth:
            if token.kind == 'LEFT_BRACE':
                depth += 1
            elif token.kind == 'RIGHT_BRACE':
                depth -= 1
                if not depth:
                    start = token.span.end
            elif (token.kind in ('PUB', 'FUNC', 'STRUCT', 'IMPORT') or
                  (token.text == 'extern' and tokens[i + 1].kind == 'FUNC') or
                  (token.text == 'enum' and tokens[i + 1].kind == 'IDENTIFIER')):
                # Recover the next declaration when a closing brace is still missing.
                depth = 0
                start = token.span.start
            if depth or token.kind == 'RIGHT_BRACE':
                continue
        if token.kind == 'FUNC':
            in_header = True
        elif token.kind == 'SEMICOLON':  # extern func
            in_header = False
        elif in_header and token.kind == 'LEFT_BRACE':
            parts.extend((source.text[start:token.span.end], '}'))
            in_header = False
            depth = 1
    if not depth:
        parts.append(source.text[start:])
    return ''.join(parts).encode()


def _lookup(path, source, tokens, call, buffers, import_cache):
    # Project imports go through the same lock and visibility checks as edits.
    data = _headers(source, tokens)
    program, _ = load_document(path, {**buffers, path: data}, import_cache=import_cache)
    module = next(m for m in program.modules if Path(m.source.path).resolve() == path)
    checker = TypeChecker(program.modules[0].source)
    try:
        checker._check_declarations(program)
    except CompileError:
        # Earlier signatures can be complete despite a later invalid declaration.
        pass
    checker.current_module_path = module.module_path
    sig = checker._call_signature(call)
    if not sig:
        return None
    if call.module_path:
        if call.module_path not in checker.imports[module.module_path] or not sig.declaration.is_public:
            return None
        for t in (*sig.parameters, sig.return_type):
            checker._check_visible_leaves(t, call.name_span)
    return sig.declaration


def _find_call(module, call):
    for func in module.functions:
        if func.span.start <= call.name_span.start < func.span.end:
            node = next((node for node in ast.walk(func.body)
                         if isinstance(node, ast.CallExpr) and node.name_span == call.name_span), None)
            return func, node
    return None, None


def _argument_type(call, position=0):
    # Slices preserve the input type. Literals and fixed builtins need no
    # speculative check even in an unfinished document.
    while len(call.arguments) > position:
        value = call.arguments[position]
        position = 0
        if value.inferred_type:
            return value.inferred_type
        if isinstance(value, (ast.StringExpr, ast.InterpolatedExpr)):
            return 'String'
        if not isinstance(value, ast.CallExpr) or value.module_path:
            break
        if value.name != 'slice':
            return BUILTIN_SIGNATURES[value.name][0] if value.name in BUILTIN_SIGNATURES else None
        call = value


def _probe_type(path, source, tokens, call, buffers, import_cache, position=0):
    # Keep the actual argument and its enclosing scopes. Try the original
    # document first, then close unfinished delimiters as completion does.
    if len(call.arguments) > position:
        span = call.arguments[position].span
        prefix = source.text[:span.end]
        before = [t for t in tokens if t.span.start < span.start]
        tails = _probe_tails(path, prefix, span.start, before, source.text[span.end:])
        # An open call cannot parse without a closing parenthesis. Skip the
        # full-document attempt when the user is still typing at EOF.
        candidates = (prefix + tail for tail in tails if ')' in tail)
    else:
        candidates = (source.text,)
    for candidate in candidates:
        try:
            program, _ = load_document(path, {**buffers, path: candidate.encode()}, import_cache=import_cache)
            module = next(m for m in program.modules if Path(m.source.path).resolve() == path)
            func, node = _find_call(module, call)
            if not node or len(node.arguments) <= position:
                return None
            checker = TypeChecker(program.modules[0].source)
            checker._check_declarations(program)
            try:
                checker._check_function(func, checker._template_bindings(func))
            except CompileError:
                # The checker annotates earlier arguments before reporting a
                # missing argument or an error further down the same function.
                pass
            return node.arguments[position].inferred_type
        except CHECK_ERRORS:
            continue


class _AtCaret(Exception):
    pass


class _CallParser(Parser):
    """Keep lookahead for type arguments, lambda heads and forward declarations."""

    def __init__(self, source, tokens, offset, recover):
        super().__init__(source, tokens.copy(), open_calls=[])
        self.offset = offset
        self.recover = recover
        # Calls cannot span functions. Keep all tokens for forward declarations,
        # but don't let a syntax error in an earlier body hide the active call.
        self.current = next((i for i in reversed(range(len(tokens)))
                             if tokens[i].kind == 'FUNC' and tokens[i].span.start < offset), len(tokens) - 1)

    def _lambda_head(self):
        # A comma after the first bare argument in parentheses can only
        # introduce a lambda, even before the closing parenthesis and arrow.
        return (super()._lambda_head() or
                (self._check('LEFT_PAREN') and self._check_next('IDENTIFIER') and
                 self.tokens[self.current + 2].kind == 'COMMA'))

    def _after_type_arguments(self, segments):
        suffix = super()._after_type_arguments(segments)
        if (not self.recover or not self.open_calls or not self._check('LESS') or
                suffix in ('LEFT_PAREN', 'LEFT_BRACE', 'DOUBLE_COLON')):
            return suffix
        # An unfinished type list has no call suffix yet. A type keyword is
        # unambiguous. With plain identifiers, prefer a complete comparison
        # (e.g. assert(a<b, message)) even if a generic function shares a name.
        head = segments[0].text
        typed = self.tokens[self.current + 1].kind.startswith('TYPE_')
        if not typed:
            if len(segments) > 1:
                if head not in self.import_heads:
                    return suffix
            elif head not in self.function_names or not any(
                    self.tokens[i].kind == 'FUNC' and self.tokens[i + 1].text == head and
                    self.tokens[i + 2].kind == 'LESS' for i in range(len(self.tokens) - 2)):
                return suffix
        depth = 1
        for i in range(self.current + 1, len(self.tokens)):
            token = self.tokens[i]
            if depth and token.kind == 'LESS':
                depth += 1
            elif depth and token.kind == 'GREATER':
                depth -= 1
            elif depth and (token.kind in ('IDENTIFIER', 'DOT', 'COMMA') or token.kind.startswith('TYPE_')):
                continue
            else:
                if token.span.start >= self.offset and (typed or token.kind == 'EOF' or
                        (token.kind == 'RIGHT_PAREN' and self.tokens[i - 1].kind in ('COMMA', 'GREATER'))):
                    raise _AtCaret
                break
        return suffix

    def _advance(self):
        if self._peek().span.start >= self.offset:
            raise _AtCaret
        return super()._advance()


def signature_help(path: Path, source: SourceFile, offset: int, buffers: dict[Path, bytes], index: Index | None,
                   *, import_cache: ImportTokenCache | None = None):
    prefix = code_tokens(source, offset)
    if not prefix:
        return None
    end = Token('EOF', '', Span(offset, offset))
    # The parser disambiguates pair<A,B>(...) from two comparisons using
    # names declared anywhere in the file. Keep that lookahead when possible.
    tokens = [*prefix, end]
    if offset < len(source.text):
        try:
            tokens = Lexer(source).tokenize(incomplete_fields=True)
        except CHECK_ERRORS:
            pass
    module = index.files.get(path) if index else None
    if module and module.source.text != source.text:
        module = None
    parser = _CallParser(source, tokens, offset, module is None)
    function_start = parser.current
    try:
        parser.parse_program()
    except _AtCaret:
        pass
    except CompileError as error:
        if error.span.start < offset:
            return None
    except RecursionError:
        return None
    if not parser.open_calls:
        return None
    call, active = parser.open_calls[-1]
    checked = _find_call(module, call)[1] if module else None
    selected = 0
    if not call.module_path and call.name in BUILTIN_NAMES:
        combined = False
        if call.name in ('parallel_accept', 'parallel_serve'):
            minimum = 5 if call.name == 'parallel_accept' else 6
            selected = int(active >= minimum or (checked is not None and len(checked.arguments) > minimum))
        elif call.name in ('slice', 'byte_at', 'copy_into', 'append_from', 'clear', 'reserve'):
            position = {'copy_into': 2, 'append_from': 1}.get(call.name, 0)
            kind = _argument_type(checked or call, position)
            if kind is None and (len(call.arguments) > position or offset < len(source.text)):
                # Earlier function bodies cannot open delimiters around this argument.
                kind = _probe_type(path, source, tokens[function_start:], call, buffers, import_cache, position)
            selected = int((kind or '').startswith('Map<') if call.name in ('clear', 'reserve') else kind == 'Bytes')
            combined = position == 0 and kind not in ('String', 'Bytes')
        signatures = [_info(call.name, *item) for item in _builtin(call.name, combined=combined)]
    else:
        if checked:
            decl = index.checked.signatures[checked.resolved_module_path, call.name].declaration
        else:
            try:
                decl = _lookup(path, source, tokens, call, buffers, import_cache)
            except CHECK_ERRORS:
                return None
        if not decl:
            return None
        types = call.type_arguments
        if checked and checked.resolved_name != call.name:
            types = _type_parts(checked.resolved_name)[1]
        signatures = [_declaration('.'.join((*call.module_path, call.name)), decl, types)]
    result = {'signatures': signatures, 'activeSignature': selected}
    count = len(signatures[selected]['parameters'])
    if count:
        result['activeParameter'] = min(active, count - 1)
    return result
