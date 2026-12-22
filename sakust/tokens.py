from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .source import Span


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    span: Span
    literal: Any = None
