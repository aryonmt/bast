"""Whole-document review produces evidenced issues without silently merging roles."""

import json

import pytest
from pydantic import BaseModel

from src.domain.blocks import Block
from src.domain.document_review import EvidenceSpan
from src.domain.policy import PolicyClaim, PolicyScope
from src.domain.s4_global_review import GlobalIssue, GlobalReviewAudit, PolicyConfirmation
from src.domain.semantic_model import SemanticClaim
from src.domain.symbol_inventory import SymbolOccurrence
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.s4_global_review import GlobalReviewer, confirmed_policy_revisions
from src.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


def test_silent_policy_review_is_not_repeated_to_obtain_confirmation() -> None:
    class SilentReviewer:
        def __init__(self) -> None:
            self.calls = 0

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            self.calls += 1
            return LlmResponse(
                parsed=request.response_schema.model_validate({"issues": []}),
                raw_text="{}",
                model="silent",
                model_version="1",
                duration_ms=0,
            )

    block = Block(
        id="b",
        type="paragraph",
        text="business rule",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=13,
    )
    span = EvidenceSpan(
        block_id="b",
        start=0,
        end=len(block.text),
        evidence_hash=f"sha256:{sha256_hex(block.text)}",
    )
    claims = tuple(
        SemanticClaim(claim_id=key, revision=1, text=block.text, evidence=(span,))
        for key in ("one", "two")
    )
    provider = SilentReviewer()
    audits = GlobalReviewer(provider, FakeClock(), max_calls=5).review(
        (),
        (block,),
        policy_claims=claims,
    )
    assert provider.calls == 1
    assert len(audits) == 1
    assert confirmed_policy_revisions(audits) == set()


class Reviewer:
    def __init__(self, *, kind: str, alternatives: list[str]) -> None:
        self.kind = kind
        self.alternatives = alternatives

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        payload = json.loads(request.user_prompt)
        assert [x["name"] for x in payload["symbols"]] == ["کاربر", "مدیر"]
        parsed = request.response_schema.model_validate(
            {
                "issues": [
                    {
                        "kind": self.kind,
                        "candidate_ids": ["role1", "role2"],
                        "reason": "کاربر در این بند می‌تواند شامل مدیر باشد",
                        "evidence": [payload["sources"][0]["span"]],
                        "alternatives": self.alternatives,
                    }
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
        )


@pytest.mark.parametrize(
    ("kind", "cross_kind", "alternatives", "diagnostic"),
    [
        ("scope", False, ["کاربر مستقل است"], False),
        ("duplicate", True, [], True),
        ("conflict", True, [], True),
        ("conflict", True, ["بازبین مجاز است", "بازبین مجاز نیست"], False),
        ("conflict", False, [], False),
    ],
)
def test_global_issue_references_original_evidence_and_candidates(
    kind: str,
    cross_kind: bool,
    alternatives: list[str],
    diagnostic: bool,
) -> None:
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
    if cross_kind:
        symbols = (symbols[0], symbols[1].model_copy(update={"kind": "entities"}))
    reviewer = Reviewer(kind=kind, alternatives=alternatives)
    result = GlobalReviewer(reviewer, FakeClock()).review(symbols, [block])
    assert result[0].outcome == "reviewed"
    assert result[0].batch_id == 1
    if diagnostic:
        assert not result[0].issues
        assert result[0].diagnostics[0].candidate_ids == ("role1", "role2")
    else:
        assert result[0].issues[0].candidate_ids == ("role1", "role2")
        assert result[0].issues[0].alternatives == tuple(alternatives)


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
    assert confirmed_policy_revisions((*audits, blocked_audit)) == set()


def test_invalid_policy_review_does_not_split_without_budget_for_both_halves() -> None:
    block = Block(
        id="b",
        type="paragraph",
        text="فقط مالک می‌تواند آگهی ثبت کند.",
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    span = EvidenceSpan(
        block_id="b", start=0, end=len(block.text), evidence_hash=f"sha256:{sha256_hex(block.text)}"
    )
    claims = tuple(
        SemanticClaim(
            claim_id=f"c{i}",
            revision=1,
            text=block.text,
            evidence=(span,),
            semantic_status="provisional",
        )
        for i in range(2)
    )

    class InvalidReviewer:
        def __init__(self) -> None:
            self.calls = 0

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            self.calls += 1
            parsed = request.response_schema.model_validate(
                {
                    "issues": [
                        {
                            "kind": "scope",
                            "candidate_ids": ["outside-batch"],
                            "reason": "شناسه بیرون از دسته است",
                            "evidence": [span.model_dump(mode="json")],
                            "alternatives": [],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="test", model_version="v1", duration_ms=0
            )

    reviewer = InvalidReviewer()
    result = GlobalReviewer(reviewer, FakeClock(), max_calls=2).review(
        (), (block,), policy_claims=claims
    )

    assert reviewer.calls == 1
    assert len(result) == 1
    assert result[0].outcome == "invalid_answer"


@pytest.mark.parametrize(
    ("outcome", "pending", "covers_source", "objection", "supported"),
    [
        ("reviewed", False, True, False, True),
        ("reviewed", False, True, True, False),
        ("reviewed", False, False, False, False),
        ("reviewed", True, True, False, False),
        ("provider_error", False, True, False, False),
    ],
)
def test_exact_literal_draft_only_survives_silence_with_complete_review(
    *, outcome: str, pending: bool, covers_source: bool, objection: bool, supported: bool
) -> None:
    span = EvidenceSpan(block_id="b", start=0, end=15, evidence_hash="h")
    draft = PolicyClaim(
        claim_id="c",
        revision=2,
        scope=PolicyScope(resource_id="record", action="read"),
        effect="deny",
        evidence=(span,),
    )
    review = GlobalReviewAudit.model_validate(
        {
            "candidate_ids": ["record"],
            "outcome": outcome,
            "cross_group_pending": pending,
            "source_spans": [span] if covers_source else [],
            "policy_confirmation_ids": [draft.claim_id],
            "issues": [
                GlobalIssue(
                    kind="exception", candidate_ids=("record",), reason="x", evidence=(span,)
                )
            ]
            if objection
            else [],
        }
    )

    assert not confirmed_policy_revisions((review,))
    assert confirmed_policy_revisions((review,), literal_drafts=(draft,)) == (
        {("c", 2)} if supported else set()
    )


def test_invalid_issue_citation_does_not_leave_confirmations_in_reviewed_audit() -> None:
    block = Block(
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
    span = EvidenceSpan(
        block_id="b1",
        start=0,
        end=len(block.text),
        evidence_hash=f"sha256:{sha256_hex(block.text)}",
    )
    forged = span.model_copy(update={"evidence_hash": "sha256:forged"})
    claim = SemanticClaim(
        claim_id="c1", revision=1, text=block.text, evidence=(span,), semantic_status="provisional"
    )
    symbol = SymbolOccurrence(
        candidate_id="role1",
        kind="business_roles",
        local_id="r1",
        name="مالک",
        aliases=(),
        source_blocks=("b1",),
        occurrences=("b1",),
    )

    class FlaggingReviewer:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            parsed = request.response_schema.model_validate(
                {
                    "issues": [
                        {
                            "kind": "conflict",
                            "candidate_ids": ["role1"],
                            "reason": "تعارض",
                            "evidence": [forged.model_dump(mode="json")],
                            "alternatives": ["الف", "ب"],
                        }
                    ],
                    "policy_confirmations": [
                        {
                            "claim_id": "c1",
                            "revision": 1,
                            "evidence": [span.model_dump(mode="json")],
                        }
                    ],
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
            )

    audits = GlobalReviewer(FlaggingReviewer(), FakeClock()).review(
        (symbol,), (block,), policy_claims=(claim,)
    )

    assert [audit.outcome for audit in audits] == ["invalid_answer"]
    assert not audits[0].policy_confirmations
    assert confirmed_policy_revisions(audits) == set()
