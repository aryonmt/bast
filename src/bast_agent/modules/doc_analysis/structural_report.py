"""Human-readable Persian Markdown report builder for stage 3 (``model_report.md``)."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from bast_agent.modules.doc_analysis.model_report import escape_md

if TYPE_CHECKING:
    from bast_agent.domain.structural_model import ValidatedBusinessModel

_STATUS_LABELS: dict[str, str] = {
    "incomplete": "ناقص (دارای بند حل‌نشده)",
    "ready_for_semantic_review": "آماده‌ی داوری معنایی مرحله‌ی ۴",
    "complete_structurally": "کامل از نظر ساختاری",
}


def _render_rejected_section(model: ValidatedBusinessModel) -> list[str]:
    lines: list[str] = ["", "## موارد ردشده در چک ساختاری", ""]
    rejected_items: list[str] = []
    for label, items in (
        ("موجودیت", model.entities),
        ("نقش", model.business_roles),
        ("فیلد", model.business_fields),
        ("کارت", model.cards),
        ("اصل صریح", model.explicit_principles),
    ):
        for item in items:
            if item.get("validation_status") != "rejected":
                continue
            lid = escape_md(str(item.get("local_id", "نامشخص")))
            blocks = escape_md(", ".join(str(b) for b in item.get("source_blocks", []))) or "ندارد"
            err_codes = escape_md(
                ", ".join(str(e.get("code", "")) for e in item.get("validation_errors", []))
            )
            rejected_items.append(f"- {label} `{lid}` (بندها: `{blocks}`): خطاها `{err_codes}`")
    if rejected_items:
        lines.extend(rejected_items)
    else:
        lines.append("- هیچ موردی در چک ساختاری رد نشد.")
    return lines


def _render_overrides_section(model: ValidatedBusinessModel) -> list[str]:
    lines: list[str] = ["", "## نتیجه‌ی اعمال اصلاحات دستی (rules_override)", ""]
    if not model.override_results:
        lines.append("- هیچ فایل اصلاح دستی (`rules_override.json`) برای این اجرا ثبت نشده است.")
        return lines
    for outcome in model.override_results:
        state = "اعمال شد" if outcome.applied else "رد شد"
        target = f" روی `{escape_md(outcome.target)}`" if outcome.target else ""
        key = f" -> `{escape_md(outcome.result_rule_key)}`" if outcome.result_rule_key else ""
        codes = escape_md(", ".join(e.code for e in outcome.errors))
        errs = f" (خطا: `{codes}`)" if outcome.errors else ""
        lines.append(f"- ردیف {outcome.index + 1} (`{outcome.action}`{target}): {state}{key}{errs}")
    return lines


def _render_unresolved_and_warnings(model: ValidatedBusinessModel) -> list[str]:
    lines: list[str] = ["", "## بندهای حل‌نشده و هشدارهای ساختاری", ""]
    unresolved_cov = [c for c in model.block_coverage if c.disposition == "unresolved"]
    if unresolved_cov:
        for cov in unresolved_cov:
            reason = escape_md(cov.reason or "")
            lines.append(f"- بند `{cov.block_id}` (`{cov.reason_code}`): {reason}")
    else:
        lines.append("- هیچ بند حل‌نشده‌ای وجود ندارد.")

    warnings = model.structural_validation.warnings
    if warnings:
        lines.append("")
        for warn in warnings:
            lines.append(f"- هشدار `{warn.code}`: {escape_md(warn.message)}")  # noqa: PERF401 - clearer as a loop with one step per item
    return lines


def _count_card_types(cards: list[dict[str, Any]]) -> list[str]:
    counts = Counter(str(c.get("type", "unknown")) for c in cards)
    if not counts:
        return ["- هیچ کارت قاعده‌ای ثبت نشده است."]
    return [f"- نوع `{escape_md(ctype)}`: {cnt} کارت" for ctype, cnt in sorted(counts.items())]


def render_structural_report_fa(model: ValidatedBusinessModel) -> str:
    """Render the Persian Markdown validation and coverage report for stage 3.

    Args:
        model: Stage 3 validated business model.

    Returns:
        UTF-8 Persian Markdown text for ``model_report.md``.
    """
    sv = model.structural_validation
    cs = model.coverage_summary
    status_fa = _STATUS_LABELS.get(cs.status, cs.status)

    lines: list[str] = [
        "# گزارش چک ساختاری و پوشش مدل کسب‌وکار (مرحله‌ی ۳)",
        "",
        f"- شناسه‌ی اجرا: `{model.run_id}`",
        f"- هش سند: `{model.document_hash}`",
        f"- وضعیت کلی پوشش: **{status_fa}** (`{cs.status}`)",
        "",
        "## خلاصه‌ی اعتبارسنجی ساختاری",
        "",
        "| بخش | کل | معتبر | فقط‌متنی | غیرفعال | ردشده |",
        "|---|---:|---:|---:|---:|---:|",
        f"| موجودیت‌ها | {sv.total_entities} | {sv.valid_entities} | 0 | 0 | "  # noqa: RUF001 - Persian text, the letters are intended
        f"{sv.rejected_entities} |",
        f"| نقش‌های کسب‌وکار | {sv.total_roles} | {sv.valid_roles} | 0 | 0 | {sv.rejected_roles} |",
        f"| فیلدهای کسب‌وکار | {sv.total_fields} | {sv.valid_fields} | 0 | 0 | "
        f"{sv.rejected_fields} |",
        f"| کارت‌های قاعده | {sv.total_cards} | {sv.valid_cards} | "
        f"{sv.valid_text_only_cards} | {sv.disabled_cards} | {sv.rejected_cards} |",
        f"| اصل‌های صریح | {sv.total_principles} | {sv.valid_principles} | 0 | 0 | "
        f"{sv.rejected_principles} |",
        "",
        "## خلاصه‌ی پوشش بندهای سند",
        "",
        "| وضعیت پوشش | تعداد بند |",
        "|---|---:|",
        f"| کل بندهای سند (`blocks.json`) | {cs.total_blocks} |",
        f"| دارای قاعده (`has_rules`) | {cs.has_rules} |",
        f"| پشتیبان (`supporting_only`) | {cs.supporting_only} |",
        f"| زمینه‌ای (`context_only`) | {cs.context_only} |",
        f"| غیرامنیتی در انتظار مرحله‌ی ۴ (`non_security`) | {cs.non_security_pending} |",
        f"| حل‌نشده (`unresolved`) | {cs.unresolved} |",
        f"| پرشده‌ی خودکار (بند ساختاری جاافتاده) | {cs.auto_filled_structural} |",
        f"| جاافتاده‌ی غیرساختاری (`MISSING_FROM_EXTRACTION`) | {cs.missing_non_structural} |",
        f"| تنزل‌یافته به‌دلیل رد همه‌ی کارت‌ها (`ALL_CARDS_REJECTED`) | "  # noqa: RUF001 - Persian text, the letters are intended
        f"{cs.demoted_all_cards_rejected} |",
        "",
        "## تفکیک کارت‌ها بر اساس نوع",  # noqa: RUF001 - Persian text, the letters are intended
        "",
        *_count_card_types(model.cards),
        *_render_rejected_section(model),
        *_render_overrides_section(model),
        *_render_unresolved_and_warnings(model),
    ]
    return "\n".join(lines) + "\n"
