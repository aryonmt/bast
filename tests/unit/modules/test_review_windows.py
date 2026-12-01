"""Coverage and context windows used for independent document review."""

import pytest

from bast_agent.domain.blocks import Block, HeadingRef, ListContext
from bast_agent.modules.doc_analysis.review_windows import review_windows

pytestmark = pytest.mark.unit


def test_long_blocks_are_covered_without_gaps_and_keep_referenced_context() -> None:
    heading = Block(
        id="h",
        type="heading",
        text="Rules",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=5,
    )
    item = Block(
        id="b",
        type="list_item",
        text="abcdefghij",
        section_no="1",
        block_no="2",
        line_start=2,
        line_end=2,
        source_start_byte=6,
        source_end_byte=16,
        heading_path=[HeadingRef(level=1, text="Rules", block_id="h")],
        list_context=ListContext(ancestor_block_ids=["h"], marker_kind="bullet", level=1),
    )
    windows = list(review_windows([heading, item], max_chars=4))
    selected = [window for window in windows if window.target.block_id == "b"]
    assert [(w.target.start, w.target.end) for w in selected] == [(0, 4), (4, 8), (8, 10)]
    assert all("h" in w.context_ids for w in selected)


def test_empty_block_still_gets_an_explicit_coverage_window() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=0,
    )
    windows = list(review_windows([block], max_chars=4))
    assert [(w.target.start, w.target.end) for w in windows] == [(0, 0)]
