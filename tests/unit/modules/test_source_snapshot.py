"""Independent source discoveries and stage 2 candidates remain traceable."""

import pytest

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeCandidate
from bast_agent.domain.blocks import Block
from bast_agent.domain.business_model import BusinessField
from bast_agent.domain.claim_review import PolicyDraft
from bast_agent.domain.document_review import EvidenceSpan, SourceClaim, WindowAnswer, WindowAudit
from bast_agent.domain.policy import FactEquals, PolicyScope
from bast_agent.domain.semantic_model import SemanticClaim
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.ownership_drafting import (
    encode_explicit_ownership,
    encode_explicit_public_fields,
)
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


@pytest.mark.parametrize("both_known", [True, False])
def test_literal_public_field_list_keeps_all_names_and_the_response_scope(
    both_known: bool,
) -> None:
    prefix = "شرح کلی. "
    clause = "فهرست عمومی فقط نام و شماره را نمایش می‌دهد"
    text = f"{prefix}{clause}؛ داده‌های دیگر خصوصی‌اند."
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
        block_id="b",
        start=len(prefix),
        end=len(prefix + clause),
        evidence_hash=f"sha256:{sha256_hex(text)}",
    )
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text=clause,
                    kind="rule",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="permission",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    source = build_source_snapshot(intake, (audit,), blocks=(block,))
    fields = {
        "name": BusinessField(
            local_id="name", name="نام", entity_ref="listing", description="", source_blocks=["b"]
        ),
        "number": BusinessField(
            local_id="number",
            name="شماره",
            entity_ref="listing" if both_known else "record",
            description="",
            source_blocks=["b"],
        ),
    }
    symbols = (
        SymbolOccurrence(
            candidate_id="resource",
            kind="entities",
            local_id="listing",
            name="فهرست عمومی",
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        ),
    )

    actual = encode_explicit_public_fields(
        source.snapshot.claims,
        source.encodable_policy_ids,
        (block,),
        symbols,
        fields=fields,
    )

    if both_known:
        [draft] = actual
        assert draft.scope == PolicyScope(resource_id="listing", action="read")
        assert draft.field_ids == ("name", "number")
        assert draft.effect == "allow"
        assert draft.predicates[0].model_dump() == {
            "kind": "fact_equals",
            "fact": "response_is_public",
            "expected": True,
        }
        assert draft.evidence == (span,)
    else:
        assert not actual


@pytest.mark.parametrize("ambiguous", [False, True])
def test_public_response_privacy_keeps_fields_on_their_owning_resource(ambiguous: bool) -> None:
    text = "گزارش عمومی شماره تماس یا شناسهٔ مشترک را نمایش نمی‌دهد."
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
    claim = SemanticClaim(claim_id="claim", revision=1, text=text, evidence=(span,))
    fields = {
        identifier: BusinessField(
            local_id=identifier, name=name, entity_ref=resource, description="", source_blocks=["b"]
        )
        for identifier, name, resource in (
            ("public_id", "شناسه", "report"),
            ("phone", "شماره تماس", "subscriber"),
            ("national_id", "شناسه ملی", "subscriber"),
            *((("internal_id", "شناسه داخلی", "subscriber"),) if ambiguous else ()),
        )
    }
    symbols = tuple(
        SymbolOccurrence(
            candidate_id=identifier,
            kind="entities",
            local_id=identifier,
            name=name,
            aliases=(),
            source_blocks=("b",),
            occurrences=("b",),
        )
        for identifier, name in (("report", "گزارش عمومی"), ("subscriber", "مشترک"))
    )

    drafts = encode_explicit_public_fields((claim,), ("claim",), (block,), symbols, fields=fields)

    if ambiguous:
        assert not drafts
        return
    [draft] = drafts
    assert draft.scope == PolicyScope(resource_id="subscriber", action="read")
    assert draft.field_ids == ("phone", "national_id")
    assert draft.effect == "deny"
    assert draft.predicates == (
        FactEquals(fact="response_is_public", expected=True),
        FactEquals(fact="public_response_resource_id", expected="report"),
    )
    assert draft.evidence == (span,)


@pytest.mark.parametrize(
    ("text", "seen", "missing"),
    [
        ("مسئول فقط پیش‌نویس خودش را تغییر یا ارسال می‌کند.", ("update",), ("submit",)),
        ("فقط دبیر می‌تواند آگهی را منتشر یا رد کند.", ("publish",), ("reject",)),
        ("فقط دبیر می‌تواند آگهی را منتشر یا رد کند.", (), ("publish", "reject")),
        (
            "فقط دبیر می‌تواند آگهی را منتشر یا رد کند.",
            ("publish_or_reject",),
            ("publish", "reject"),
        ),
        ("فقط دبیر می‌تواند آگهی را منتشر یا رد کند.", ("publish", "reject"), ()),
        ("دبیر آگهی را منتشر می‌کند یا درخواست را رد می‌کند.", ("publish",), ()),
    ],
)
def test_source_retains_missing_coordinated_actions_with_shared_evidence(
    text: str,
    seen: tuple[str, ...],
    missing: tuple[str, ...],
) -> None:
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
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=tuple(
                SourceClaim(
                    text=text,
                    kind="rule",
                    evidence=(span,),
                    semantic_status="supported",
                    relevance="permission",
                    encoding_status="structured",
                    policy_draft=PolicyDraft(
                        scope=PolicyScope(resource_id="record", action=action),
                        effect="allow",
                    )
                    if action
                    else None,
                )
                for action in seen or ("",)
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    snapshot = build_source_snapshot(
        intake,
        (audit,),
        blocks=(block,),
        symbols=(
            SymbolOccurrence(
                candidate_id="resource",
                kind="entities",
                local_id="record",
                name="آگهی",
                aliases=(),
                source_blocks=("b",),
                occurrences=("b",),
            ),
        ),
    )

    gaps = tuple(c for c in snapshot.snapshot.claims if c.claim_id in snapshot.encodable_policy_ids)
    assert tuple(c.affected_scope for c in gaps) == tuple(
        PolicyScope(resource_id="record", action=action) for action in missing
    )
    assert all(c.policy is None and c.evidence == (span,) and c.text == text for c in gaps)


@pytest.mark.parametrize("suffix", ["", " مگر در وضعیت بایگانی"])
@pytest.mark.parametrize(
    ("clause", "action", "is_owner"),
    [
        ("خریدار فقط پیشنهادهای خودش را می‌بیند", "view", False),
        ("خریدار درخواست خودش را تأیید نمی‌کند", "approve", True),
    ],
)
def test_ownership_draft_preserves_the_explicit_restriction(
    suffix: str,
    clause: str,
    action: str,
    is_owner: bool,
) -> None:
    text = f"{clause}{suffix}."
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
            aliases=("درخواست",),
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
        assert draft.scope.action == action
        assert [p.model_dump() for p in draft.predicates] == [
            {"kind": "roles_required", "roles": ("buyer",), "mode": "any"},
            {"kind": "fact_equals", "fact": "actor_is_owner", "expected": is_owner},
        ]
        assert draft.evidence == (span,)


@pytest.mark.parametrize(
    "text",
    [
        "قاعدهٔ BR-EX-01: ثبت فقط در وضعیت پیش‌نویس ممکن است.",
        "**قاعده BR-EX-01**: ثبت فقط در وضعیت پیش‌نویس ممکن است.",
        "Rule BR-EX-01: Registration requires draft status.",
        "**BR-EX-01.** ثبت فقط در وضعیت پیش‌نویس ممکن است.",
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
