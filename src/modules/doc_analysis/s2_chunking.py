"""Deterministic section batching and oversized-block chunking for stage 2.

Handles three real-world cases discovered in stage 1/2 evaluation:
1. Headingless documents whose blocks all live in section ``00`` (split into bounded batches).
2. Blocks marked ``oversized=True`` (split deterministically with overlap and ``parent_block_id``).
3. Markdown tables: rows sharing ``table_context.table_id`` stay together in one batch whenever
   the table fits within the batch bounds, avoiding split tables without column headers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.blocks import Block


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    """Bounds controlling section batching and oversized-block splitting."""

    max_blocks_per_batch: int = 25
    max_batch_bytes: int = 16000
    max_chunk_bytes: int = 4000
    chunk_overlap_bytes: int = 200

    def __post_init__(self) -> None:
        """Reject invalid batching bounds before a splitting loop is entered."""
        if min(self.max_blocks_per_batch, self.max_batch_bytes, self.max_chunk_bytes) <= 0:
            msg = "Chunk and batch size limits must be positive"
            raise ValueError(msg)
        if self.chunk_overlap_bytes < 0:
            msg = "Chunk overlap cannot be negative"
            raise ValueError(msg)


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


@dataclass(slots=True)
class _SectionAccumulator:
    """Mutable builder partitioning one section into bounded ``ExtractionBatch`` units."""

    section_no: str
    config: ChunkingConfig
    part_index: int = 1
    current: list[Block] = field(default_factory=list)
    current_bytes: int = 0
    batches: list[ExtractionBatch] = field(default_factory=list)

    def flush(self) -> None:
        """Save the current bounded group and reset its counters."""
        if not self.current:
            return
        self.batches.append(
            _finalize_batch(self.section_no, self.part_index, self.current, self.config)
        )
        self.part_index += 1
        self.current = []
        self.current_bytes = 0

    def add_unit(self, unit: list[Block]) -> None:
        """Add a table-safe unit, starting a new group when limits require it."""
        unit_bytes = sum(_utf8_len(b.text) for b in unit)
        cfg = self.config
        fits_alone = len(unit) <= cfg.max_blocks_per_batch and unit_bytes <= cfg.max_batch_bytes
        if fits_alone and not any(block.oversized for block in unit):
            next_cnt = len(self.current) + len(unit)
            over_cnt = bool(self.current) and next_cnt > cfg.max_blocks_per_batch
            next_bytes = self.current_bytes + unit_bytes
            over_bytes = bool(self.current) and next_bytes > cfg.max_batch_bytes
            if over_cnt or over_bytes:
                self.flush()
            self.current.extend(unit)
            self.current_bytes += unit_bytes
            return

        for block in unit:
            blk_bytes = _utf8_len(block.text)
            if block.oversized or blk_bytes > cfg.max_batch_bytes:
                self.flush()
                self._add_oversized_block_batches(block)
                continue
            over_cnt = len(self.current) >= cfg.max_blocks_per_batch
            next_b = self.current_bytes + blk_bytes
            over_bytes = bool(self.current) and next_b > cfg.max_batch_bytes
            if over_cnt or over_bytes:
                self.flush()
            self.current.append(block)
            self.current_bytes += blk_bytes

    def _add_oversized_block_batches(self, block: Block) -> None:
        cfg = self.config
        chunk_cap = min(cfg.max_chunk_bytes, cfg.max_batch_bytes)
        chunks = split_oversized_block(
            block, max_chunk_bytes=chunk_cap, overlap_bytes=cfg.chunk_overlap_bytes
        )
        group: list[BlockChunk] = []
        group_bytes = 0
        for chunk in chunks:
            c_bytes = _utf8_len(chunk.text)
            if group and group_bytes + c_bytes > cfg.max_batch_bytes:
                self._emit_chunk_batch(block, group)
                group = []
                group_bytes = 0
            group.append(chunk)
            group_bytes += c_bytes
        if group:
            self._emit_chunk_batch(block, group)

    def _emit_chunk_batch(self, block: Block, group: list[BlockChunk]) -> None:
        batch_id = f"s{self.section_no}_p{self.part_index:02d}"
        self.batches.append(
            ExtractionBatch(
                batch_id=batch_id,
                section_no=self.section_no,
                blocks=(block,),
                oversized_chunks={block.id: tuple(group)},
            )
        )
        self.part_index += 1


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _slice_end_index(text: str, start: int, max_bytes: int) -> int:
    """Find the largest character index >= start+1 whose UTF-8 slice fits in ``max_bytes``."""
    if _utf8_len(text[start]) > max_bytes:
        msg = "Chunk byte limit cannot fit one UTF-8 character"
        raise ValueError(msg)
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
    """Deterministically split an oversized block into overlapping UTF-8 chunks."""
    if max_chunk_bytes <= 0 or overlap_bytes < 0:
        msg = "Chunk size must be positive and overlap must be nonnegative"
        raise ValueError(msg)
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


def _table_id_of(block: Block) -> str | None:
    return block.table_context.table_id if block.table_context is not None else None


def _group_atomic_units(sec_blocks: list[Block]) -> list[list[Block]]:
    """Group consecutive blocks of the same table into one unit so tables are not split."""
    units: list[list[Block]] = []
    for block in sec_blocks:
        tid = _table_id_of(block)
        if tid is not None and units and _table_id_of(units[-1][0]) == tid:
            units[-1].append(block)
        else:
            units.append([block])
    return units


def build_extraction_batches(
    blocks: list[Block],
    config: ChunkingConfig,
) -> list[ExtractionBatch]:
    """Group blocks by section and partition large sections into bounded Pass 1 batches."""
    grouped: list[tuple[str, list[Block]]] = []
    for block in blocks:
        if not grouped or grouped[-1][0] != block.section_no:
            grouped.append((block.section_no, [block]))
        else:
            grouped[-1][1].append(block)

    batches: list[ExtractionBatch] = []
    for section_no, sec_blocks in grouped:
        acc = _SectionAccumulator(section_no=section_no, config=config)
        for unit in _group_atomic_units(sec_blocks):
            acc.add_unit(unit)
        acc.flush()
        batches.extend(acc.batches)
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
