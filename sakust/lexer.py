from __future__ import annotations

from .source import CompileError, SourceFile, Span
from .tokens import Token


class Lexer:
    _KEYWORDS = {
        "func": "FUNC",
        "pub": "PUB",
        "import": "IMPORT",
        "let": "LET",
        "var": "VAR",
        "return": "RETURN",
        "if": "IF",
        "else": "ELSE",
        "while": "WHILE",
        "for": "FOR",
        "in": "IN",
        "break": "BREAK",
        "continue": "CONTINUE",
        "struct": "STRUCT",
        "true": "TRUE",
        "false": "FALSE",
        "Int": "TYPE_INT",
        "Float": "TYPE_FLOAT",
        "Bool": "TYPE_BOOL",
        "String": "TYPE_STRING",
        "Bytes": "TYPE_BYTES",
        "Unit": "TYPE_UNIT",
        "Array": "TYPE_ARRAY",
        "Map": "TYPE_MAP",
    }
    _SINGLE_CHARACTER_TOKENS = {
        "(": "LEFT_PAREN",
        ")": "RIGHT_PAREN",
        "{": "LEFT_BRACE",
        "}": "RIGHT_BRACE",
        "[": "LEFT_BRACKET",
        "]": "RIGHT_BRACKET",
        ",": "COMMA",
        ":": "COLON",
        ";": "SEMICOLON",
        ".": "DOT",
        "+": "PLUS",
        "-": "MINUS",
        "*": "STAR",
        "/": "SLASH",
        "%": "PERCENT",
        "?": "QUESTION",
    }
    _DOUBLE_CHARACTER_TOKENS = {
        "::": "DOUBLE_COLON",
        "->": "ARROW",
        "=>": "FAT_ARROW",
        "..": "RANGE",
        "==": "EQUAL_EQUAL",
        "!=": "BANG_EQUAL",
        "<=": "LESS_EQUAL",
        ">=": "GREATER_EQUAL",
        "&&": "AND_AND",
        "||": "OR_OR",
    }

    def __init__(self, source: SourceFile, *, comments: list[Token] | None = None):
        self.source = source
        self.text = source.text
        self.current = 0
        self.tokens: list[Token] = []
        self.comments = comments

    def tokenize(self) -> list[Token]:
        while not self._at_end():
            self._skip_whitespace_and_comments()
            if self._at_end():
                break
            self._scan_token()
        self.tokens.append(Token("EOF", "", Span(len(self.text), len(self.text))))
        return self.tokens

    def _scan_token(self) -> None:
        start = self.current
        character = self._advance()

        if character.isascii() and (character.isalpha() or character == "_"):
            self._identifier(start)
            return
        if character.isascii() and character.isdigit():
            self._number(start)
            return
        if character == '"':
            self._string(start)
            return

        possible_pair = character + self._peek()
        pair_kind = self._DOUBLE_CHARACTER_TOKENS.get(possible_pair)
        if pair_kind is not None:
            self._advance()
            self.tokens.append(Token(pair_kind, possible_pair, Span(start, self.current)))
            return

        if character == "=":
            self.tokens.append(Token("EQUAL", character, Span(start, self.current)))
            return
        if character == "<":
            self.tokens.append(Token("LESS", character, Span(start, self.current)))
            return
        if character == ">":
            self.tokens.append(Token("GREATER", character, Span(start, self.current)))
            return
        if character == "!":
            self.tokens.append(Token("BANG", character, Span(start, self.current)))
            return

        kind = self._SINGLE_CHARACTER_TOKENS.get(character)
        if kind is not None:
            self.tokens.append(Token(kind, character, Span(start, self.current)))
            return

        if character in ("&", "|"):
            self._fail(start, f"expected '{character}{character}'")
        self._fail(start, f"unexpected character {character!r}")

    def _skip_whitespace_and_comments(self) -> None:
        while not self._at_end():
            if self._peek().isspace():
                self._advance()
                continue
            if self._peek() == "/" and self._peek_next() == "/":
                start = self.current
                while not self._at_end() and self._peek() != "\n":
                    self._advance()
                self._comment('LINE_COMMENT', start)
                continue
            if self._peek() == "/" and self._peek_next() == "*":
                comment_start = self.current
                self._advance()
                self._advance()
                while not self._at_end() and not (
                    self._peek() == "*" and self._peek_next() == "/"
                ):
                    self._advance()
                if self._at_end():
                    self._fail(comment_start, "unterminated block comment")
                self._advance()
                self._advance()
                self._comment('BLOCK_COMMENT', comment_start)
                continue
            return

    def _comment(self, kind: str, start: int) -> None:
        if self.comments is not None:
            self.comments.append(Token(kind, self.text[start:self.current], Span(start, self.current)))

    def _identifier(self, start: int) -> None:
        while self._peek().isascii() and (
            self._peek().isalnum() or self._peek() == "_"
        ):
            self._advance()
        text = self.text[start : self.current]
        kind = self._KEYWORDS.get(text, "IDENTIFIER")
        literal = text if kind == "IDENTIFIER" else None
        self.tokens.append(Token(kind, text, Span(start, self.current), literal))

    def _number(self, start: int) -> None:
        while self._peek().isascii() and self._peek().isdigit():
            self._advance()

        is_float = False
        if self._peek() == "." and self._peek_next().isascii() and self._peek_next().isdigit():
            is_float = True
            self._advance()
            while self._peek().isascii() and self._peek().isdigit():
                self._advance()

        if self._peek() in ("e", "E"):
            exponent_position = self.current
            exponent_cursor = self.current + 1
            if exponent_cursor < len(self.text) and self.text[exponent_cursor] in ("+", "-"):
                exponent_cursor += 1
            if exponent_cursor < len(self.text) and self.text[exponent_cursor].isascii() and self.text[exponent_cursor].isdigit():
                is_float = True
                self.current += 1
                if self._peek() in ("+", "-"):
                    self._advance()
                while self._peek().isascii() and self._peek().isdigit():
                    self._advance()
            elif exponent_position == start:
                self._fail(start, "invalid floating-point literal")

        text = self.text[start : self.current]
        try:
            value: int | float = float(text) if is_float else int(text)
        except ValueError:
            self._fail(start, "invalid numeric literal")
        self.tokens.append(Token("FLOAT" if is_float else "INTEGER", text, Span(start, self.current), value))

    def _string(self, start: int) -> None:
        characters: list[str] = []
        escapes = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}

        while not self._at_end() and self._peek() != '"':
            character = self._advance()
            if character == "\n":
                self._fail(self.current - 1, "string literal cannot contain an unescaped newline")
            if character != "\\":
                characters.append(character)
                continue

            if self._at_end():
                self._fail(start, "unterminated escape sequence")
            escape_position = self.current - 1
            escaped = self._advance()
            decoded = escapes.get(escaped)
            if decoded is None:
                self._fail(escape_position, f"unknown string escape \\{escaped}")
            characters.append(decoded)

        if self._at_end():
            self._fail(start, "unterminated string literal")
        self._advance()
        self.tokens.append(
            Token("STRING", self.text[start : self.current], Span(start, self.current), "".join(characters))
        )

    def _at_end(self) -> bool:
        return self.current >= len(self.text)

    def _advance(self) -> str:
        character = self.text[self.current]
        self.current += 1
        return character

    def _peek(self) -> str:
        if self._at_end():
            return "\0"
        return self.text[self.current]

    def _peek_next(self) -> str:
        if self.current + 1 >= len(self.text):
            return "\0"
        return self.text[self.current + 1]

    def _fail(self, offset: int, message: str) -> None:
        raise CompileError(self.source, Span(offset, min(offset + 1, len(self.text))), message)
