"""Stage 1 on the four sample business documents: nothing structural is lost, nothing hidden leaks.

The counts are taken from the source Markdown outside code fences, so an example inside a code
block (which stage 1 keeps verbatim by design) does not count as content.
"""

import re
from pathlib import Path

import pytest

from bast_agent.domain.blocks import DocumentBlocks
from tests.fakes.ingest import stage_one

pytestmark = pytest.mark.integration

SAMPLES = sorted((Path(__file__).resolve().parents[1] / "fixtures" / "md-samples").glob("*.md"))
HIDDEN_ELEMENT = re.compile(
    r"<(\w+)\b[^>]*?(?:display:\s*none|visibility:\s*hidden|aria-hidden=\"true\"|\shidden\b)[^>]*>"
    r"(.*?)</\1>",
    re.S | re.IGNORECASE,
)
TAG = re.compile(r"<[^>]+>")


def outside_fences(markdown: str) -> list[str]:
    lines: list[str] = []
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            lines.append(line)
    return lines


def count_blocks(document: DocumentBlocks, kind: str) -> int:
    return sum(1 for block in document.blocks if block.type == kind)


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_headings_list_items_and_table_rows_are_all_kept(path: Path) -> None:
    markdown = path.read_text(encoding="utf-8")
    document = stage_one(markdown)
    lines = outside_fences(markdown)
    headings = sum(1 for line in lines if re.match(r"^#{1,6}\s+\S", line))
    items = sum(1 for line in lines if re.match(r"^\s*([-*+]|\d+[.)])\s+\S", line))
    rows = sum(
        1
        for line in lines
        if line.strip().startswith("|") and not re.match(r"^\s*\|?\s*:?-{3,}", line)
    )
    assert count_blocks(document, "heading") == headings
    assert count_blocks(document, "list_item") == items
    assert count_blocks(document, "table_row") == rows


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_hidden_elements_never_reach_visible_text(path: Path) -> None:
    markdown = path.read_text(encoding="utf-8")
    document = stage_one(markdown)
    visible = " ".join(block.text for block in document.blocks if block.type != "code_block")
    hidden = [TAG.sub("", m.group(2)).strip()[:30] for m in HIDDEN_ELEMENT.finditer(markdown)]
    hidden = [text for text in hidden if text]
    assert hidden, "the sample is expected to contain hidden elements"
    assert [text for text in hidden if text in visible] == []
