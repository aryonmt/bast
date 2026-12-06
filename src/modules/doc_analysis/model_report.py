"""Human-readable Persian Markdown report builder for stage 2 (``model_report.md``)."""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

from src.domain.cards import NumericLimitCard

if TYPE_CHECKING:
    from src.domain.business_model import BusinessModel


_MD_CHARS = '\\`*_{}[]()#+-!|<>~&"'
_MD_SPECIAL = re.compile("([" + re.escape(_MD_CHARS) + "])")


def escape_md(text: str) -> str:
    """Escape model free text so it renders as plain text inside the report.

    Args:
        text: Free text produced by the model.

    Returns:
        The text with Markdown and HTML delimiters escaped and line breaks flattened.
    """
    flat = " ".join(text.split())
    return _MD_SPECIAL.sub(r"\\\1", flat)


def escape_code(text: str) -> str:
    """Make model text safe inside a Markdown code span, where backslashes are literal.

    Args:
        text: Free text that will sit between backticks.

    Returns:
        The text without backticks and with line breaks flattened.
    """
    return " ".join(text.replace("`", "").split())


def render_model_report_fa(model: BusinessModel, extraction_errors: list[str]) -> str:
    """Render a Persian summary report for ``model.json``.

    Args:
        model: Validated stage 2 business model.
        extraction_errors: Non-fatal extraction or validation errors recorded during stage 2.

    Returns:
        UTF-8 Persian Markdown report text.
    """
    dispositions = Counter(c.disposition for c in model.block_coverage)
    card_types = Counter(c.type for c in model.cards)
    text_only_cards = [c for c in model.cards if c.representation == "text_only"]
    numeric_cards = [c for c in model.cards if isinstance(c, NumericLimitCard)]

    lines: list[str] = [
        "# گزارش استخراج مدل کسبوکار (مرحلهی ۲)",
        "",
        f"- شناسهی اجرا: `{model.run_id}`",
        f"- هش سند: `{model.document_hash}`",
        f"- مدل زبانی: `{model.extraction_metadata.model}` "
        f"(نسخهی `{model.extraction_metadata.model_version}`)",
        "",
        "## خلاصهی شمارشها",
        "",
        "| شاخص | تعداد |",
        "|---|---:|",
        f"| موجودیتها | {len(model.entities)} |",
        f"| نقشهای کسبوکار | {len(model.business_roles)} |",
        f"| فیلدهای کسبوکار | {len(model.business_fields)} |",
        f"| کل کارتهای قاعده | {len(model.cards)} |",
        f"| کارتهای سقف عددی | {len(numeric_cards)} |",
        f"| کارتهای فقطمتنی | {len(text_only_cards)} |",
        f"| اصلهای صریح | {len(model.explicit_principles)} |",
        f"| بندهای دارای قاعده یا پشتیبان | "
        f"{dispositions['has_rules'] + dispositions['supporting_only']} |",
        f"| بندهای زمینهای | {dispositions['context_only']} |",
        f"| بندهای غیرامنیتی (در انتظار بازبینی مرحلهی ۴) | {dispositions['non_security']} |",
        f"| بندهای حلنشده | {dispositions['unresolved']} |",
        f"| موارد حلنشده (یادداشتها) | {len(model.unresolved_items)} |",
        f"| خطاهای استخراج و اعتبارسنجی | {len(extraction_errors)} |",
        "",
        "## تفکیک کارتها بر اساس نوع",
        "",
    ]

    if card_types:
        for card_type, count in sorted(card_types.items()):
            lines.append(f"- نوع `{card_type}`: {count} کارت")
    else:
        lines.append("- هیچ کارت قاعدهای استخراج نشد.")

    lines.extend(["", "## نقشهای کسبوکار", ""])
    lines.append(
        "نگاشت نقشهای کسبوکار به حسابهای تست در مرحلهی ۶ انجام میشود؛ "
        "همهی نقشهای استخراجشده از سند در زیر آمدهاند:"
    )
    lines.append("")
    if model.business_roles:
        for role in model.business_roles:
            lines.append(f"- نقش {role.name} (`{role.local_id}`): {role.description}")
    else:
        lines.append("- نقشی استخراج نشد.")

    lines.extend(["", "## سقفهای عددی", ""])
    if numeric_cards:
        for card in numeric_cards:
            unit = f" {card.unit}" if card.unit else ""
            lines.append(
                f"- کارت `{card.local_id}`: عملگر `{card.operator}`، مقدار `{card.value}`{unit}، "
                f"تجمیع `{card.aggregation}`، بندهای منبع: `{', '.join(card.source_blocks)}`"
            )
    else:
        lines.append("- سقف عددیای ثبت نشد.")

    lines.extend(["", "## اصلهای صریح", ""])
    if model.explicit_principles:
        for principle in model.explicit_principles:
            lines.append(
                f"- اصل `{principle.local_id}` ({principle.kind}): "
                f"`{principle.statement.invariant}` — بندها: `{', '.join(principle.source_blocks)}`"
            )
    else:
        lines.append("- اصل صریحی ثبت نشد.")

    lines.extend(["", "## موارد حلنشده و خطاها", ""])
    if model.unresolved_items:
        for item in model.unresolved_items:
            lines.append(
                f"- مورد حلنشده (`{item.reason_code}`): {escape_md(item.reason)} "
                f"— بندها: `{', '.join(item.block_ids)}`"
            )
    if extraction_errors:
        for err in extraction_errors:
            lines.append(f"- خطای اعتبارسنجی: `{err}`")
    if not model.unresolved_items and not extraction_errors:
        lines.append("- مورد حلنشده یا خطایی ثبت نشد.")

    return "\n".join(lines) + "\n"
