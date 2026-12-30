"""Format trivia while retaining every Sakust token and comment."""

from .lexer import Lexer
from .parser import Parser
from .source import SourceFile, Span
from .tokens import Token


_COMMENTS = {'LINE_COMMENT', 'BLOCK_COMMENT'}
_CLOSE = {'RIGHT_PAREN', 'RIGHT_BRACKET', 'RIGHT_BRACE', 'BLOCK_CLOSE', 'TYPE_CLOSE'}
_OPEN = {'LEFT_PAREN', 'GROUP_OPEN', 'LEFT_BRACKET', 'INDEX_OPEN', 'LEFT_BRACE', 'BLOCK_OPEN', 'TYPE_OPEN'}
_CONTINUATION = {'EQUAL', 'COMPOUND', 'ARROW', 'FAT_ARROW', 'PLUS', 'MINUS', 'STAR', 'SLASH', 'PERCENT', 'LESS', 'LESS_EQUAL',
                 'GREATER', 'GREATER_EQUAL', 'EQUAL_EQUAL', 'BANG_EQUAL', 'AND_AND', 'OR_OR'}


def _parts(source):
    comments, layout = [], {}
    tokens = Lexer(source, comments=comments).tokenize()
    module = Parser(source, tokens.copy(), layout=layout).parse_program().modules[0]
    starts = sorted((d.span.start, kind) for kind, declarations in (
        ('import', module.imports), ('decl', module.structs), ('decl', module.functions)) for d in declarations)
    sections = {offset for (_, prev), (offset, kind) in zip(starts, starts[1:]) if prev != 'import' or kind != 'import'}
    pieces = [(token, layout.get(token.span.start, token.kind)) for token in tokens[:-1]]
    # The parser reads adjacent >= as two tokens only when it closes a type.
    result = []
    comment = iter(comments)
    pending = next(comment, None)
    for token, kind in pieces:
        while pending and pending.span.start < token.span.start:
            result.append((pending, pending.kind))
            pending = next(comment, None)
        if kind == 'TYPE_CLOSE_ASSIGN':
            a, b = token.span.start, token.span.end
            result.append((Token('GREATER', '>', Span(a, a + 1)), 'TYPE_CLOSE'))
            result.append((Token('EQUAL', '=', Span(a + 1, b)), 'EQUAL'))
        else:
            result.append((token, kind))
    if pending:
        result.append((pending, pending.kind))
        result.extend((item, item.kind) for item in comment)
    return result, sections


def _gap(previous, current, newlines, section):
    if previous in {'F_START', 'F_OPEN', 'F_TEXT', 'F_CLOSE'} or current in {'F_END', 'F_CLOSE', 'F_TEXT', 'F_OPEN'}:
        # Keep a Map literal distinct from the escaped opening brace '{{'.
        if previous == 'F_OPEN' and current == 'LEFT_BRACE':
            return ' '
        return ''
    if previous in _COMMENTS or current in _COMMENTS:
        if previous == 'LINE_COMMENT' or newlines:
            return '\n' * min(max(1, newlines), 2)
        return ' '
    if section:
        return '\n\n'
    if (previous, current) in {('BLOCK_OPEN', 'BLOCK_CLOSE'), ('LEFT_BRACE', 'RIGHT_BRACE')}:
        return ''
    if current == 'ELSE':
        return ' '
    if newlines or previous in {'BLOCK_OPEN', 'BLOCK_CLOSE', 'SEMICOLON'} or current == 'BLOCK_CLOSE':
        return '\n' * min(max(1, newlines), 2)
    if current in {'SEMICOLON', 'COMMA', 'COLON', 'DOT', 'DOUBLE_COLON', 'LEFT_PAREN', 'RIGHT_PAREN',
                   'RIGHT_BRACKET', 'INDEX_OPEN', 'TYPE_OPEN', 'TYPE_CLOSE', 'QUESTION', 'RANGE'}:
        return ''
    if previous in {'DOT', 'RANGE', 'DOUBLE_COLON', 'CONTEXT_VARIANT', 'LEFT_PAREN', 'GROUP_OPEN',
                    'LEFT_BRACKET', 'INDEX_OPEN', 'TYPE_OPEN', 'UNARY'}:
        return ''
    return ' '


def format_source(source: SourceFile) -> str:
    """Return canonical spacing for a source with LF newlines and no BOM."""
    parts, sections = _parts(source)
    output = []
    previous, end, indent = '', 0, 0
    for token, kind in parts:
        if kind in _CLOSE:
            indent -= 1
        if output:
            gap = _gap(previous, kind, source.text.count('\n', end, token.span.start), token.span.start in sections)
            output.append(gap)
            if gap.endswith('\n'):
                continued = int(previous in _CONTINUATION or kind in _CONTINUATION)
                output.append('    ' * (indent + continued))
        output.append(token.text)
        if kind in _OPEN:
            indent += 1
        previous, end = kind, token.span.end
    if not output:
        return ''
    text = ''.join(output) + '\n'
    if text != source.text:
        # Keep lexical and grammatical roles intact if the parser grows a new
        # ambiguity. In particular, don't turn a comparison into a type list.
        formatted, _ = _parts(SourceFile(source.path, text))
        if [(t.text, k) for t, k in formatted] != [(t.text, k) for t, k in parts]:
            raise ValueError('formatting changed the token sequence')
    return text
