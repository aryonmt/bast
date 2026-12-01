"""Find names declared in the introductory business role table."""

import re
from collections.abc import Sequence

from bast_agent.domain.blocks import Block

_ROLE_HEADINGS = {"نقش‌ها", "نقش‌های سامانه"}  # noqa: RUF001 - Persian document headings
_NUMBER_PREFIX = re.compile(r"^\s*\d+[.)-]\s*")
_MAX_ROLE_NAMES = 32
_MAX_NAME_CHARS = 120


def declared_role_names(blocks: Sequence[Block]) -> tuple[str, ...]:
    """Return bounded spelling hints from the first introductory role table.

    Later sections may use a role column for participant groups or contextual
    relationships. Those rows remain in their original batches only.
    """
    first_section = next((block.section_no for block in blocks if block.section_no != "00"), "00")
    names: dict[str, None] = {}
    table_id: str | None = None
    for block in blocks:
        if block.section_no != first_section or not block.heading_path:
            continue
        heading = _NUMBER_PREFIX.sub("", block.heading_path[-1].text).strip()
        table = block.table_context
        if heading not in _ROLE_HEADINGS or table is None or block.structural:
            continue
        name = table.cell_by_header.get("نقش", "").strip()
        if not name or len(name) > _MAX_NAME_CHARS:
            continue
        if table_id is None:
            table_id = table.table_id
        if table.table_id == table_id:
            names[name] = None
        if len(names) == _MAX_ROLE_NAMES:
            break
    return tuple(names)
