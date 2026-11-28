"""Map 1-indexed Markdown lines to raw-file byte offsets (stage 1, subsection 4)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from bast_agent.domain.blocks import SanitizationEvent, SanitizationKind

if TYPE_CHECKING:
    from markdown_it.tree import SyntaxTreeNode

# markdown-it normalizes exactly these three sequences to "\n"; str.splitlines() also
# breaks on \x0b, \x0c, \x1c-\x1e, \x85, U+2028 and U+2029, which would shift every
# byte offset after such a character.
LINE_BREAK = re.compile(r"\r\n|\r|\n")


class LineIndex:
    """1-indexed line -> raw-file byte-offset lookup (respects leading BOM offset)."""

    def __init__(self, text: str, byte_offset: int = 0) -> None:
        """Index the line starts of ``text``; ``byte_offset`` is the file position of its start."""
        starts: list[int] = []
        content_ends: list[int] = []
        pos = 0
        for match in LINE_BREAK.finditer(text):
            starts.append(pos)
            content_ends.append(match.start())
            pos = match.end()
        if pos < len(text):  # trailing line without a terminator
            starts.append(pos)
            content_ends.append(len(text))

        self._text = text
        self._starts = starts
        self._content_ends = content_ends
        self._byte_offset = byte_offset
        self._start_byte: list[int] = []
        acc = byte_offset
        prev = 0
        for start in starts:
            acc += len(text[prev:start].encode("utf-8"))
            self._start_byte.append(acc)
            prev = start
        self.n_lines = len(starts)

    def _clamp(self, line_1indexed: int) -> int:
        if self.n_lines == 0:
            return 1
        return max(1, min(line_1indexed, self.n_lines))

    def start_byte(self, line_1indexed: int) -> int:
        """Return the raw-file byte offset of the first byte of a line."""
        if self.n_lines == 0:
            return self._byte_offset
        return self._start_byte[self._clamp(line_1indexed) - 1]

    def content_byte_len(self, line_1indexed: int) -> int:
        """Return the UTF-8 length of a line's content, without its line break."""
        if self.n_lines == 0:
            return 0
        ln = self._clamp(line_1indexed) - 1
        return len(self._text[self._starts[ln] : self._content_ends[ln]].encode("utf-8"))

    def line_span(self, line_1indexed: int) -> tuple[int, int]:
        """Return the byte range (start, end) of a line's content."""
        sb = self.start_byte(line_1indexed)
        return sb, sb + self.content_byte_len(line_1indexed)

    def source_range(self, line_start: int, line_end: int) -> tuple[int, int]:
        """Return the byte range covering lines ``line_start`` to ``line_end``."""
        sb = self.start_byte(line_start)
        eb = self.start_byte(line_end) + self.content_byte_len(line_end)
        return sb, eb


def make_event(
    kind: str,
    tag: str | None,
    line: int,
    line_index: LineIndex,
    detail: str,
) -> SanitizationEvent:
    """Build a sanitization event located on a source line."""
    sb, eb = line_index.line_span(line)
    return SanitizationEvent(
        kind=cast("SanitizationKind", kind),
        tag=tag,
        line=line,
        source_start_byte=sb,
        source_end_byte=eb,
        detail=detail,
    )


def map_of(node: SyntaxTreeNode) -> tuple[int, int]:
    """Return the 1-indexed, end-exclusive source line range of a syntax node.

    Raises:
        ValueError: If markdown-it did not attach a source range to the node.
    """
    if node.map is None:
        msg = f"markdown-it gave no source lines for a {node.type!r} node"
        raise ValueError(msg)
    return node.map[0] + 1, node.map[1]
