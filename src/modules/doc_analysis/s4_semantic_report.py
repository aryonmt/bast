"""Persian report section that names the unresolved items of the semantic review."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.modules.doc_analysis.model_report import escape_code, escape_md

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.domain.semantic_model import SemanticClaim

__all__ = ["render_unresolved_section"]

_MAX_LISTED = 20
_TEXT_LIMIT = 120


def _describe(item: str, texts: dict[str, str]) -> str:
    kind, _, rest = item.partition(":")
    if kind == "claim":
        claim_id, _, status = rest.partition(":")
        text = texts.get(claim_id)
        if text is not None:
            return f"- {escape_md(text[:_TEXT_LIMIT])} (`{escape_code(status)}`)"
    if kind == "global_review":
        ids = rest.partition(":")[2]
        count = len([item for item in ids.split(",") if item])
        return f"- بازبینی کلان برای {count} نامزد حل‌نشده ماند"
    return f"- `{escape_code(item[:_TEXT_LIMIT])}`"


def render_unresolved_section(unresolved: Sequence[str], claims: Sequence[SemanticClaim]) -> str:
    """Render the unresolved items, claims with their text and the rest as raw identifiers.

    Args:
        unresolved: Item identifiers from the semantic review audit.
        claims: Claims of the snapshot, used to show the text of unresolved claims.

    Returns:
        A Markdown section; long lists are cut after twenty entries with a remainder note.
    """
    if not unresolved:
        return "\n## موارد حل‌نشده\n\n- هیچ مورد حل‌نشده‌ای وجود ندارد.\n"
    texts = {claim.claim_id: claim.text for claim in claims}
    lines = ["", f"## موارد حل‌نشده ({len(unresolved)})", ""]
    lines.extend(_describe(item, texts) for item in unresolved[:_MAX_LISTED])
    if len(unresolved) > _MAX_LISTED:
        lines.append(f"- و {len(unresolved) - _MAX_LISTED} مورد دیگر در `semantic_review.json`.")
    return "\n".join(lines) + "\n"
