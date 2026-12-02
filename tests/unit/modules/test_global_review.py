"""Whole-document review produces evidenced issues without silently merging roles."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.global_review import GlobalIssue, GlobalReviewAudit, PolicyConfirmation
from bast_agent.domain.semantic_model import SemanticClaim
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer, confirmed_policy_revisions
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


class Reviewer:
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        assert [x["name"] for x in payload["symbols"]] == ["کاربر", "مدیر"]
        parsed = request.response_schema.model_validate(
            {
                "issues": [
                    {
                        "kind": "scope",
                        "candidate_ids": ["role1", "role2"],
                        "reason": "کاربر در این بند می‌تواند شامل مدیر باشد",
                        "evidence": [payload["sources"][0]["span"]],
                        "alternatives": ["کاربر مستقل است"],
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
        )


def test_global_issue_references_original_evidence_and_candidates() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="کاربر شامل مدیر است",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    symbols = tuple(
        SymbolOccurrence(
            candidate_id=candidate,
            kind="business_roles",
            local_id=local,
            name=name,
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        )
        for candidate, local, name in (("role1", "r1", "کاربر"), ("role2", "r2", "مدیر"))
    )
    result = GlobalReviewer(Reviewer(), FakeClock()).review(symbols, [block])
    assert result[0].outcome == "reviewed"
    assert result[0].batch_id == 1
    assert result[0].issues[0].candidate_ids == ("role1", "role2")
    assert result[0].issues[0].alternatives == ("کاربر مستقل است",)


def test_missing_lexical_match_does_not_discard_explicit_source() -> None:
    class EmptyReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert payload["sources"][0]["span"]["block_id"] == "b"
            parsed = request.response_schema.model_validate({"issues": []})
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=0
            )

    block = Block(
        id="b",
        type="paragraph",
        text="متن اصلی",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    symbol = SymbolOccurrence(
        candidate_id="c",
        kind="business_roles",
        local_id="r",
        name="نام استخراجی",
        aliases=(),
        source_blocks=("b",),
        occurrences=(),
    )
    audit = GlobalReviewer(EmptyReviewer(), FakeClock()).review((symbol,), (block,))
    assert audit[0].outcome == "reviewed"


def test_valid_confirmations_survive_unrelated_issue_and_single_bad_confirmation() -> None:
    b1 = Block(
        id="b1",
        type="paragraph",
        text="فقط مالک می‌تواند آگهی ثبت کند.",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    b2 = Block(
        id="b2",
        type="paragraph",
        text="متن دیگر",
        section_no="2",
        block_no="1",
        line_start=2,
        line_end=2,
        source_start_byte=11,
        source_end_byte=20,
    )
    s1 = EvidenceSpan(
        block_id="b1", start=0, end=len(b1.text), evidence_hash=f"sha256:{sha256_hex(b1.text)}"
    )
    s2 = EvidenceSpan(
        block_id="b2", start=0, end=len(b2.text), evidence_hash=f"sha256:{sha256_hex(b2.text)}"
    )

    c1 = SemanticClaim(
        claim_id="c1", revision=1, text=b1.text, evidence=(s1,), semantic_status="provisional"
    )
    c2 = SemanticClaim(
        claim_id="c2", revision=1, text=b2.text, evidence=(s2,), semantic_status="provisional"
    )
    sym = SymbolOccurrence(
        candidate_id="role1",
        kind="business_roles",
        local_id="r1",
        name="مالک",
        aliases=(),
        source_blocks=("b1",),
        occurrences=("b1",),
    )

    class ConfirmReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            parsed = request.response_schema.model_validate(
                {
                    "issues": [
                        {
                            "kind": "duplicate",
                            "candidate_ids": ["role1"],
                            "reason": "تفاوت واژگان در بخش دوم",
                            "evidence": [s2.model_dump(mode="json")],
                            "alternatives": [],
                        }
                    ],
                    "policy_confirmations": [
                        {"claim_id": "c1", "revision": 1, "evidence": [s1.model_dump(mode="json")]},
                        {
                            "claim_id": "c2",
                            "revision": 99,
                            "evidence": [s2.model_dump(mode="json")],
                        },
                    ],
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
            )

    audits = GlobalReviewer(ConfirmReviewer(), FakeClock()).review(
        (sym,), (b1, b2), policy_claims=(c1, c2)
    )
    assert audits[0].outcome == "reviewed"
    assert [c.claim_id for c in audits[0].policy_confirmations] == ["c1"]
    assert confirmed_policy_revisions(audits) == {("c1", 1)}

    # If an issue overlaps b1, c1 is blocked from confirmation
    blocked_audit = GlobalReviewAudit(
        candidate_ids=("role1",),
        batch_id=1,
        source_spans=(s1, s2),
        outcome="reviewed",
        issues=(
            GlobalIssue(
                kind="conflict",
                candidate_ids=("role1",),
                reason="تعارض در بند اول",
                evidence=(s1,),
            ),
        ),
        policy_confirmation_ids=("c1",),
        policy_confirmations=(PolicyConfirmation(claim_id="c1", revision=1, evidence=(s1,)),),
    )
    assert confirmed_policy_revisions((blocked_audit,)) == set()
