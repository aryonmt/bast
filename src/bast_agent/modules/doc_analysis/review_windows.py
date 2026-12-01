"""Deterministic bounded primary spans and their source context."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.kernel.hashing import sha256_hex


@dataclass(frozen=True, slots=True)
class ReviewWindow:
    """A primary source span and related block IDs in priority order."""

    target: EvidenceSpan
    context_ids: tuple[str, ...]


def review_windows(blocks: Sequence[Block], *, max_chars: int) -> Iterator[ReviewWindow]:
    """Cover every block exactly once by target spans, retaining structural context."""
    if max_chars <= 0:
        msg = "max_chars must be positive"
        raise ValueError(msg)
    for block in blocks:
        refs: list[str] = []
        if block.table_context and block.table_context.intro_block_id:
            refs.append(block.table_context.intro_block_id)
        if block.list_context:
            refs.extend(reversed(block.list_context.ancestor_block_ids))
            if block.list_context.intro_block_id:
                refs.append(block.list_context.intro_block_id)
        refs.extend(heading.block_id for heading in reversed(block.heading_path))
        refs.extend(x for x in (block.previous_block_id, block.next_block_id) if x)
        context = tuple(ref for ref in dict.fromkeys(refs) if ref != block.id)
        for start in range(0, max(1, len(block.text)), max_chars):
            yield ReviewWindow(
                target=EvidenceSpan(
                    block_id=block.id,
                    start=start,
                    end=min(start + max_chars, len(block.text)),
                    evidence_hash=f"sha256:{sha256_hex(block.text)}",
                ),
                context_ids=context,
            )
