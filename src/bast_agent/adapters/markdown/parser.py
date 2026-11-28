"""``MarkdownDocumentParser``: the ``DocumentParser`` port on markdown-it-py."""

from bast_agent.adapters.markdown.document import read_document
from bast_agent.domain.blocks import Block, SanitizationEvent


class MarkdownDocumentParser:
    """Parse CommonMark with GFM tables and strikethrough, sanitizing raw HTML."""

    def parse(
        self,
        text: str,
        *,
        byte_offset: int,
        max_block_bytes: int,
    ) -> tuple[list[Block], list[SanitizationEvent]]:
        """Return the numbered blocks and document-level events of ``text``.

        Args:
            text: Document text without a leading byte-order mark.
            byte_offset: Byte position where ``text`` starts in the raw file.
            max_block_bytes: Size above which a block is flagged as oversized.

        Returns:
            The blocks in document order and the document-level events.
        """
        return read_document(text, byte_offset=byte_offset, max_block_bytes=max_block_bytes)
