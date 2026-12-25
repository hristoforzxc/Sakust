from __future__ import annotations

from dataclasses import dataclass
from unicodedata import combining, east_asian_width


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: str
    text: str

    def location(self, offset: int) -> tuple[int, int]:
        """Return the one-based line and column containing a character offset."""
        bounded_offset = min(max(offset, 0), len(self.text))
        line = self.text.count("\n", 0, bounded_offset) + 1
        last_line_break = self.text.rfind("\n", 0, bounded_offset)
        column = bounded_offset - last_line_break
        return line, column


@dataclass(frozen=True, slots=True)
class Span:
    start: int
    end: int


class CompileError(Exception):
    def __init__(self, source: SourceFile, span: Span, message: str, *, replacement: str | None = None):
        super().__init__(message)
        self.source = source
        self.span = span
        self.message = message
        self.replacement = replacement

    def diagnostic(self) -> dict:
        item = {'path': self.source.path, 'message': self.message,
                'start': self.source.location(self.span.start), 'end': self.source.location(self.span.end)}
        if self.replacement is not None:
            item['replacement'] = self.replacement
        return item

    def format(self) -> str:
        line, column = self.source.location(self.span.start)
        heading = f"{self.source.path}:{line}:{column}: error: {self.message}"
        # Preserve code point coordinates in the header. Render a bounded excerpt
        # with a separate display width for tabs, combining marks and wide glyphs.
        text = self.source.text
        pos = min(len(text), self.span.start)
        start = max(pos - column + 1, pos - 64)
        stop = text.find('\n', pos, pos + 96)
        if stop == -1:
            stop = min(pos + 96, len(text))
        if start == stop:
            return heading
        raw = text[start:stop]
        visible = ''.join(c if c.isprintable() or c == '\t' else '?' for c in raw)

        def width(segment: str) -> int:
            return sum(2 if east_asian_width(c) in ('F', 'W') else 1
                       for c in segment.expandtabs(4) if not combining(c))

        prefix = '...' if start > pos - column + 1 else ''
        suffix = '...' if stop < len(text) and text[stop] != '\n' else ''
        left = width(visible[:pos - start])
        right = width(visible[:self.span.end - start])
        marker = ' ' * (len(prefix) + left) + '^' * max(1, right - left)
        return f'{heading}\n{prefix}{visible.expandtabs(4)}{suffix}\n{marker}'
