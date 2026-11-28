"""``DocumentParser`` port: Markdown text to numbered blocks (stage 1)."""

from typing import Protocol

from bast_agent.domain.blocks import Block, SanitizationEvent


class DocumentParser(Protocol):
    """Turns Markdown text into blocks and document-level sanitization events."""

    def parse(
        self,
        text: str,
        *,
        byte_offset: int,
        max_block_bytes: int,
    ) -> tuple[list[Block], list[SanitizationEvent]]:
        """Parse ``text`` (BOM already removed).

        Args:
            text: Document text without a leading byte-order mark.
            byte_offset: Byte position where ``text`` starts in the raw file (3 after a BOM).
            max_block_bytes: Blocks longer than this (UTF-8 bytes) are flagged, never cut.

        Returns:
            The blocks in document order and the events that belong to the document.

        Raises:
            DocumentEmptyError: If no visible block remains.
            DocumentTooDeeplyNestedError: If the nesting is beyond the parser's safe limit.
        """
        ...
