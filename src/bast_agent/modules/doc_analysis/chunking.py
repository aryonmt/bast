"""Deterministic section batching and oversized-block chunking for stage 2.

Handles two real-world cases discovered in stage 1 evaluation:
1. Headingless documents whose blocks all live in section ``00`` (split into bounded batches).
2. Blocks marked ``oversized=True`` (split deterministically with overlap and ``parent_block_id``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bast_agent.domain.blocks import Block


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    """Bounds controlling section batching and oversized-block splitting."""

    max_blocks_per_batch: int = 25
    max_batch_bytes: int = 16000
    max_chunk_bytes: int = 4000
    chunk_overlap_bytes: int = 200


@dataclass(frozen=True, slots=True)
class BlockChunk:
    """One deterministic slice of an oversized block, referencing ``parent_block_id``."""

    parent_block_id: str
    chunk_index: int
    chunk_count: int
    text: str


@dataclass(frozen=True, slots=True)
class ExtractionBatch:
    """One Pass 1 unit sent to Model A."""

    batch_id: str
    section_no: str
    blocks: tuple[Block, ...]
    oversized_chunks: dict[str, tuple[BlockChunk, ...]]

    @property
    def block_ids(self) -> tuple[str, ...]:
        """Ordered stage 1 block IDs contained in this batch."""
        return tuple(block.id for block in self.blocks)


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _slice_end_index(text: str, start: int, max_bytes: int) -> int:
    """Find the largest character index >= start+1 whose UTF-8 slice fits in ``max_bytes``."""
    low = start + 1
    high = len(text)
    best = low
    while low <= high:
        mid = (low + high) // 2
        if _utf8_len(text[start:mid]) <= max_bytes:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    if best < len(text):
        for sep in ("\n\n", "\n", "، ", ". ", " "):
            pos = text.rfind(sep, start + 1, best)
            if pos > start:
                return pos + len(sep)
    return best


def _backtrack_overlap(text: str, end: int, overlap_bytes: int, floor: int) -> int:
    """Step back from ``end`` by at most ``overlap_bytes`` without going below ``floor``."""
    if overlap_bytes <= 0 or end <= floor:
        return end
    pos = end
    while pos > floor and _utf8_len(text[pos - 1 : end]) <= overlap_bytes:
        pos -= 1
    return pos


def split_oversized_block(
    block: Block,
    *,
    max_chunk_bytes: int,
    overlap_bytes: int,
) -> tuple[BlockChunk, ...]:
    """Deterministically split an oversized block into overlapping UTF-8 chunks.

    Args:
        block: Stage 1 block flagged as ``oversized``.
        max_chunk_bytes: Maximum UTF-8 byte length per chunk.
        overlap_bytes: Overlap between adjacent chunks to preserve sentence continuity.

    Returns:
        Ordered tuple of chunks, each referencing ``block.id`` as ``parent_block_id``.
    """
    text = block.text
    if _utf8_len(text) <= max_chunk_bytes:
        return (BlockChunk(block.id, 1, 1, text),)

    raw_slices: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = _slice_end_index(text, start, max_chunk_bytes)
        raw_slices.append(text[start:end])
        if end >= length:
            break
        next_start = _backtrack_overlap(text, end, overlap_bytes, start + 1)
        start = next_start if next_start > start else end

    total = len(raw_slices)
    return tuple(
        BlockChunk(
            parent_block_id=block.id,
            chunk_index=idx,
            chunk_count=total,
            text=slice_text,
        )
        for idx, slice_text in enumerate(raw_slices, start=1)
    )


def build_extraction_batches(
    blocks: list[Block],
    config: ChunkingConfig,
) -> list[ExtractionBatch]:
    """Group blocks by section and partition large sections into bounded Pass 1 batches.

    Args:
        blocks: Ordered blocks from stage 1 ``blocks.json``.
        config: Batch and oversized-chunk size limits.

    Returns:
        Deterministic list of ``ExtractionBatch`` units in document order.
    """
    grouped: list[tuple[str, list[Block]]] = []
    for block in blocks:
        if not grouped or grouped[-1][0] != block.section_no:
            grouped.append((block.section_no, [block]))
        else:
            grouped[-1][1].append(block)

    batches: list[ExtractionBatch] = []
    for section_no, sec_blocks in grouped:
        part_index = 1
        current: list[Block] = []
        current_bytes = 0
        for block in sec_blocks:
            blk_bytes = _utf8_len(block.text)
            exceeds_count = len(current) >= config.max_blocks_per_batch
            exceeds_bytes = current and (current_bytes + blk_bytes > config.max_batch_bytes)
            if exceeds_count or exceeds_bytes:
                batches.append(_finalize_batch(section_no, part_index, current, config))
                part_index += 1
                current = []
                current_bytes = 0
            current.append(block)
            current_bytes += blk_bytes
        if current:
            batches.append(_finalize_batch(section_no, part_index, current, config))
    return batches


def _finalize_batch(
    section_no: str,
    part_index: int,
    blocks: list[Block],
    config: ChunkingConfig,
) -> ExtractionBatch:
    batch_id = f"s{section_no}_p{part_index:02d}"
    chunks: dict[str, tuple[BlockChunk, ...]] = {}
    for block in blocks:
        if block.oversized:
            chunks[block.id] = split_oversized_block(
                block,
                max_chunk_bytes=config.max_chunk_bytes,
                overlap_bytes=config.chunk_overlap_bytes,
            )
    return ExtractionBatch(
        batch_id=batch_id,
        section_no=section_no,
        blocks=tuple(blocks),
        oversized_chunks=chunks,
    )
