"""Independent source discoveries and stage 2 candidates remain traceable."""

import pytest

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeCandidate
from bast_agent.domain.blocks import Block
from bast_agent.domain.claim_review import PolicyDraft
from bast_agent.domain.document_review import EvidenceSpan, SourceClaim, WindowAnswer, WindowAudit
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.ownership_drafting import encode_explicit_ownership
from bast_agent.modules.doc_analysis.policy_projection import compile_policy
from bast_agent.modules.doc_analysis.source_snapshot import build_source_snapshot

pytestmark = pytest.mark.unit


def test_source_first_keeps_multiple_claims_and_all_candidates_pending() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=3, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="first",
                    kind="rule",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="permission",
                    encoding_status="structured",
                    policy_draft=PolicyDraft.model_validate(
                        {
                            "scope": {"resource_id": "invoice", "action": "approve"},
                            "effect": "allow",
                        }
                    ),
                ),
                SourceClaim(
                    text="second",
                    kind="exception",
                    evidence=(span,),
                    semantic_status="provisional",
                    relevance="permission",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(
        run_id="r",
        document_hash="d",
        inputs={},
        blocks=(),
        candidates=(
            IntakeCandidate(candidate_id="c1", kind="cards", position=0),
            IntakeCandidate(candidate_id="c2", kind="cards", position=1, quarantined=True),
        ),
    )
    first = build_source_snapshot(intake, (audit,))
    second = build_source_snapshot(intake, (audit,))
    assert first == second
    assert [claim.text for claim in first.snapshot.claims] == ["first", "second"]
    assert [claim.semantic_status for claim in first.snapshot.claims] == [
        "provisional",
        "provisional",
    ]
    assert first.snapshot.claims[0].policy is not None
    assert first.snapshot.claims[0].policy.scope.resource_id == "invoice"
    assert [item.candidate_id for item in first.candidate_dispositions] == ["c1", "c2"]
    assert all(item.status == "pending" for item in first.candidate_dispositions)


def test_invalid_permission_draft_cannot_be_published_as_supported() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=3, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim.model_validate(
                    {
                        "text": "A role may act.",
                        "kind": "rule",
                        "evidence": (span,),
                        "semantic_status": "supported",
                        "relevance": "permission",
                        "encoding_status": "structured",
                        "policy_draft": {"scope": {"resource_id": "invoice"}},
                    }
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    claim = build_source_snapshot(intake, (audit,)).snapshot.claims[0]
    assert claim.semantic_status == "provisional"
    assert claim.encoding_status == "unresolved"
    assert claim.policy is None


def test_source_response_schema_names_the_fields_of_a_permission_draft() -> None:
    schema = SourceClaim.model_json_schema()
    options = schema["properties"]["policy_draft"]["anyOf"]
    assert {"$ref": "#/$defs/PolicyDraft"} in options
    fields = schema["$defs"]["PolicyDraft"]["properties"]
    assert set(fields) == {"scope", "field_ids", "effect", "predicates", "closed_roles"}


@pytest.mark.parametrize("suffix", ["", " مگر در وضعیت بایگانی"])
def test_ownership_draft_preserves_the_explicit_restriction(suffix: str) -> None:
    text = f"خریدار فقط پیشنهادهای خودش را می‌بیند{suffix}."
    block = Block(
        id="b",
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
    )
    span = EvidenceSpan(
        block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
    )
    answer = WindowAnswer(
        disposition="claims",
        claims=(
            SourceClaim(
                text=text,
                kind="rule",
                evidence=(span,),
                semantic_status="supported",
                relevance="permission",
                encoding_status="unresolved",
                policy_draft=None,
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    source = build_source_snapshot(
        intake, (WindowAudit(target=span, outcome="reviewed", answer=answer),)
    )
    symbols = (
        SymbolOccurrence(
            candidate_id="buyer",
            kind="business_roles",
            local_id="buyer",
            name="خریدار",
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        ),
        SymbolOccurrence(
            candidate_id="offer",
            kind="entities",
            local_id="offer",
            name="پیشنهاد",
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        ),
    )
    actual = encode_explicit_ownership(
        source.snapshot.claims, source.encodable_policy_ids, (block,), symbols
    )

    if suffix:
        assert actual == ()
    else:
        [draft] = actual
        assert draft.effect == "deny"
        assert draft.scope.resource_id == "offer"
        assert [p.model_dump() for p in draft.predicates] == [
            {"kind": "roles_required", "roles": ("buyer",), "mode": "any"},
            {"kind": "fact_equals", "fact": "actor_is_owner", "expected": False},
        ]
        assert draft.evidence == (span,)


@pytest.mark.parametrize(
    "text",
    [
        "قاعدهٔ BR-EX-01: ثبت فقط در وضعیت پیش‌نویس ممکن است.",
        "**قاعده BR-EX-01**: ثبت فقط در وضعیت پیش‌نویس ممکن است.",
        "Rule BR-EX-01: Registration requires draft status.",
    ],
)
def test_unreviewed_numbered_rule_survives_without_becoming_a_policy(text: str) -> None:
    block = Block(
        id="b",
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    source = build_source_snapshot(intake, (), blocks=(block,))

    [claim] = source.snapshot.claims
    assert claim.text == text
    assert claim.semantic_status == "unreviewed"
    assert claim.evidence[0].block_id == block.id
    assert not compile_policy(source.snapshot, source_complete=False).claims


def test_provisional_permission_claim_enters_encodable_policy_ids() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=5, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="فقط مدیر شعبه می‌تواند جریمه را ببخشد.",
                    kind="rule",
                    evidence=(span,),
                    semantic_status="provisional",
                    relevance="permission",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    source = build_source_snapshot(intake, (audit,))
    [claim] = source.snapshot.claims
    assert claim.semantic_status == "provisional"
    assert claim.encoding_status == "unresolved"
    assert source.encodable_policy_ids == (claim.claim_id,)


def test_supported_reference_with_unknown_relevance_normalizes_to_other() -> None:
    span = EvidenceSpan(block_id="b", start=0, end=12, evidence_hash="h")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="(BR-ROLE-05).",
                    kind="reference",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="unknown",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    source = build_source_snapshot(intake, (audit,))
    [claim] = source.snapshot.claims
    assert claim.relevance == "other"
    assert source.encodable_policy_ids == ()
