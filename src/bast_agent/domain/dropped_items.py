"""Source blocks of the list items that schema validation dropped from a model answer.

The adapters write one note per dropped item, ``<list>[<index>] dropped: ...``. This module reads
those notes back against the raw answer, so the stage can retry the blocks those items cited.
"""

from __future__ import annotations

import json
import re

_DROP_NOTE = re.compile(r"^(\w+)\[(\d+)\] dropped")


def dropped_source_blocks(raw_text: str | None, notes: tuple[str, ...]) -> set[str]:
    """Return the source blocks of the list items that schema validation dropped.

    Args:
        raw_text: The raw answer the model returned, or ``None``.
        notes: The notes of the answer; those starting with ``<list>[<index>] dropped`` name
            the dropped items.

    Returns:
        The ``source_blocks`` ids of the dropped items; empty when they cannot be read.
    """
    if not raw_text or not notes:
        return set()
    start, end = raw_text.find("{"), raw_text.rfind("}")
    if start == -1 or end <= start:
        return set()
    try:
        data = json.loads(raw_text[start : end + 1])
    except ValueError:
        return set()
    if not isinstance(data, dict):
        return set()
    blocks: set[str] = set()
    for note in notes:
        match = _DROP_NOTE.match(note)
        if match is None:
            continue
        items = data.get(match.group(1))
        index = int(match.group(2))
        if not isinstance(items, list) or index >= len(items):
            continue
        item = items[index]
        if isinstance(item, dict):
            blocks.update(b for b in item.get("source_blocks") or [] if isinstance(b, str))
    return blocks
