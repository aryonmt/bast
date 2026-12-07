"""The semantic report names each unresolved item instead of only counting them."""

import pytest

from src.domain.document_review import EvidenceSpan
from src.domain.semantic_model import SemanticClaim
from src.modules.doc_analysis.s4_semantic_report import render_unresolved_section

pytestmark = pytest.mark.unit

_SPAN = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")


def _claim(claim_id: str, text: str) -> SemanticClaim:
    return SemanticClaim(
        claim_id=claim_id,
        revision=1,
        text=text,
        evidence=(_SPAN,),
        semantic_status="provisional",
    )


def test_unresolved_claims_are_listed_with_their_text() -> None:
    claims = (_claim("c1", "نقش *الف* حق تأیید دارد."),)

    section = render_unresolved_section(["claim:c1:provisional:structured"], claims)

    assert "## موارد حل‌نشده (1)" in section
    assert r"نقش \*الف\* حق تأیید دارد." in section
    assert "`provisional:structured`" in section


def test_other_unresolved_items_are_listed_as_code() -> None:
    section = render_unresolved_section(["source_window:b:0:uncertain"], ())

    assert "`source_window:b:0:uncertain`" in section


def test_no_unresolved_items_yield_an_explicit_line() -> None:
    assert "هیچ مورد حل‌نشده‌ای" in render_unresolved_section([], ())


def test_long_lists_are_cut_with_a_remainder_note() -> None:
    items = [f"repair:{n}" for n in range(30)]

    section = render_unresolved_section(items, ())

    assert section.count("- `repair:") == 20
    assert "10 مورد دیگر" in section


def test_global_review_items_are_summarized_instead_of_listing_every_id() -> None:
    item = "global_review:reviewed:" + ",".join(f"C-{n:024d}" for n in range(30))

    section = render_unresolved_section([item], ())

    assert "بازبینی کلان برای 30 نامزد" in section
    assert "C-0000" not in section


def test_empty_global_group_does_not_invent_a_candidate() -> None:
    section = render_unresolved_section(["global_review:invalid_answer:"], ())
    assert "برای 0 نامزد" in section
