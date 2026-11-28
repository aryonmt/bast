"""Unit tests for deterministic section batching and oversized block chunking."""

from __future__ import annotations

import pytest

from bast_agent.domain.blocks import Block
from bast_agent.modules.doc_analysis.chunking import (
    ChunkingConfig,
    build_extraction_batches,
    split_oversized_block,
)


def _make_block(
    block_id: str,
    section_no: str,
    block_no: str,
    text: str,
    *,
    oversized: bool = False,
) -> Block:
    return Block(
        id=block_id,
        type="paragraph",
        text=text,
        section_no=section_no,
        block_no=block_no,
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text.encode("utf-8")),
        oversized=oversized,
    )


@pytest.mark.unit
def test_splits_large_headingless_section_deterministically() -> None:
    """A 130-block section 00 (no headings) is partitioned into bounded sub-batches."""
    blocks = [
        _make_block(f"B-00-{i:02d}", "00", f"{i:02d}", f"قانون شماره {i} برای انبار.")
        for i in range(1, 131)
    ]
    config = ChunkingConfig(max_blocks_per_batch=25, max_batch_bytes=16000)

    batches_a = build_extraction_batches(blocks, config)
    batches_b = build_extraction_batches(blocks, config)

    assert len(batches_a) == 6
    assert [b.batch_id for b in batches_a] == [b.batch_id for b in batches_b]
    assert sum(len(b.block_ids) for b in batches_a) == 130
    assert [bid for b in batches_a for bid in b.block_ids] == [blk.id for blk in blocks]


@pytest.mark.unit
def test_oversized_block_splits_with_parent_block_id_and_overlap() -> None:
    """Oversized blocks are chunked deterministically while preserving parent_block_id."""
    sentence = "فقط مدیر میتواند سفارش را تأیید کند. "
    long_text = sentence * 120
    block = _make_block("B-03-05", "03", "05", long_text, oversized=True)

    chunks = split_oversized_block(block, max_chunk_bytes=1200, overlap_bytes=150)

    assert len(chunks) > 2
    assert all(c.parent_block_id == "B-03-05" for c in chunks)
    assert all(len(c.text.encode("utf-8")) <= 1200 for c in chunks)
    assert chunks[0].chunk_index == 1
    assert chunks[-1].chunk_index == len(chunks)
    assert chunks[0].text[-40:] in chunks[1].text


@pytest.mark.unit
def test_groups_distinct_sections_separately() -> None:
    """Blocks from different sections do not mix in the same Pass 1 batch."""
    blocks = [
        _make_block("B-01-01", "01", "01", "متن بخش اول."),
        _make_block("B-02-01", "02", "01", "متن بخش دوم."),
    ]
    batches = build_extraction_batches(blocks, ChunkingConfig())

    assert len(batches) == 2
    assert batches[0].block_ids == ("B-01-01",)
    assert batches[1].block_ids == ("B-02-01",)
