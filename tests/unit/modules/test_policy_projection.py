"""Projection preserves every claim and prevents premature definitive decisions."""

from typing import Literal

import pytest

from bast_agent.domain.business_model import BusinessField
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.policy import (
    AnyOf,
    FactEquals,
    PolicyClaim,
    PolicyProjection,
    PolicyQuery,
    PolicyScope,
    PolicyUncertainty,
    PredicateGroup,
    RolesRequired,
)
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.policy_evaluation import PermissionPolicy
from bast_agent.modules.doc_analysis.policy_projection import compile_policy
from bast_agent.modules.doc_analysis.s05_matrix import _family_readiness
from tests.unit.modules.test_permission_policy import SOURCE

pytestmark = pytest.mark.unit

SPAN = EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h")
SCOPE = PolicyScope(resource_id="order", action="read")


def test_projection_classifies_every_claim_and_marks_unfinished_source_global() -> None:
    permission = PolicyClaim(
        claim_id="a", revision=1, scope=SCOPE, effect="allow", evidence=(SPAN,)
    )
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="allow",
                evidence=(SPAN,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=permission,
            ),
            SemanticClaim(
                claim_id="b",
                revision=1,
                text="maybe",
                evidence=(SPAN,),
                semantic_status="provisional",
                relevance="unknown",
            ),
            SemanticClaim(
                claim_id="c",
                revision=1,
                text="definition",
                evidence=(SPAN,),
                semantic_status="supported",
                relevance="other",
            ),
        ),
    )
    result = compile_policy(snapshot, source_complete=False)
    assert [(row.claim_id, row.disposition) for row in result.dispositions] == [
        ("a", "compiled"),
        ("b", "unresolved"),
        ("c", "not_applicable"),
    ]
    assert result.claims == (permission,)
    assert result.global_incomplete
    assert result.uncertainties[0].scope is None
    assert result.uncertainties[0].claim_id == "b"
    assert result.uncertainties[0].revision == 1


def test_mismatched_policy_claim_identity_is_not_compiled() -> None:
    policy = PolicyClaim(
        claim_id="other", revision=1, scope=SCOPE, effect="allow", evidence=(SPAN,)
    )
    snapshot = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="x",
                evidence=(SPAN,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    result = compile_policy(snapshot, source_complete=True)
    assert not result.claims
    assert result.dispositions[0].disposition == "unresolved"


def test_projection_merges_equivalent_read_claims_and_preserves_citations() -> None:
    second_span = SPAN.model_copy(update={"block_id": "b2"})
    first = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=SCOPE,
        effect="allow",
        evidence=(SPAN,),
        predicates=(RolesRequired(roles=("staff", "owner"), mode="any"),),
    )
    second = first.model_copy(
        update={
            "claim_id": "b",
            "scope": SCOPE.model_copy(update={"action": "view"}),
            "evidence": (second_span,),
            "predicates": (RolesRequired(roles=("owner", "staff"), mode="any"),),
        }
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=tuple(
            SemanticClaim(
                claim_id=policy.claim_id,
                revision=policy.revision,
                text="Read permission",
                evidence=policy.evidence,
                relevance="permission",
                semantic_status="supported",
                encoding_status="structured",
                policy=policy,
            )
            for policy in (second, first)
        ),
    )

    projection = compile_policy(snapshot, source_complete=True)

    [compiled] = projection.claims
    assert compiled.scope == SCOPE
    assert compiled.evidence == (SPAN, second_span)
    assert {row.claim_id: row.disposition for row in projection.dispositions} == {
        "a": "compiled",
        "b": "compiled",
    }


@pytest.mark.parametrize("operation", ["خواندن یا ویرایش", "publish_or_reject"])
def test_projection_refuses_noncanonical_action_without_a_known_family(operation: str) -> None:
    scope = SCOPE.model_copy(update={"action": operation})
    policy = PolicyClaim(claim_id="a", revision=1, scope=scope, effect="deny", evidence=(SPAN,))
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="Unsplit actions",
                evidence=(SPAN,),
                relevance="permission",
                semantic_status="supported",
                encoding_status="structured",
                policy=policy,
            ),
        ),
    )

    projection = compile_policy(snapshot, source_complete=True)

    assert not projection.claims
    assert projection.global_incomplete
    assert projection.uncertainties[0].scope is None


@pytest.mark.parametrize("includes_state", [False, True])
def test_ownership_grant_preserves_the_documented_draft_state(includes_state: bool) -> None:
    text = "ویراستار فقط پیش‌نویس‌های خودش را تغییر یا ارسال می‌کند."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    cited = SPAN.model_copy(
        update={"end": len(text), "evidence_hash": f"sha256:{sha256_hex(text)}"}
    )
    facts: tuple[FactEquals, ...] = (FactEquals(fact="actor_is_owner", expected=True),)
    if includes_state:
        facts += (FactEquals(fact="state", expected="draft"),)
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="article", action="submit"),
        effect="allow",
        evidence=(cited,),
        predicates=facts,
    )
    claim = SemanticClaim(
        claim_id="a",
        revision=1,
        text=text,
        evidence=(cited,),
        relevance="permission",
        semantic_status="supported",
        encoding_status="structured",
        policy=policy,
    )
    projection = compile_policy(
        SemanticSnapshot(snapshot_id="s", claims=(claim,)),
        source_complete=True,
        source_blocks=(block,),
    )

    if includes_state:
        assert projection.claims == (policy,)
    else:
        assert not projection.claims
        assert projection.uncertainties[0].scope == policy.scope


@pytest.mark.parametrize("same_role", [True, False])
def test_role_table_summary_does_not_widen_a_confirmed_exclusive_permission(
    same_role: bool,
) -> None:
    role_row = "ویراستار | ارسال نوشته‌های خودش"
    rule = "ویراستار فقط پیش‌نویس‌های خودش را ارسال می‌کند."
    blocks = tuple(
        SOURCE.blocks[0].model_copy(update={"id": key, "type": kind, "text": text})
        for key, kind, text in (("t", "table_row", role_row), ("r", "paragraph", rule))
    )
    claims = []
    for block in blocks:
        span = SPAN.model_copy(
            update={
                "block_id": block.id,
                "end": len(block.text),
                "evidence_hash": f"sha256:{sha256_hex(block.text)}",
            }
        )
        facts: tuple[FactEquals, ...] = (FactEquals(fact="actor_is_owner", expected=True),)
        if block.id == "r":
            facts += (FactEquals(fact="state", expected="draft"),)
        policy = PolicyClaim(
            claim_id=block.id,
            revision=1,
            scope=PolicyScope(resource_id="article", action="submit"),
            effect="allow",
            evidence=(span,),
            predicates=(
                RolesRequired(
                    roles=("editor",) if same_role or block.id == "t" else ("reviewer",),
                    mode="any",
                ),
                *facts,
            ),
        )
        claims.append(
            SemanticClaim(
                claim_id=block.id,
                revision=1,
                text=block.text,
                evidence=(span,),
                relevance="permission",
                semantic_status="supported",
                encoding_status="structured",
                policy=policy,
            )
        )

    projection = compile_policy(
        SemanticSnapshot(snapshot_id="s", claims=tuple(claims)),
        source_complete=True,
        source_blocks=blocks,
    )
    assert [claim.claim_id for claim in projection.claims] == (["r"] if same_role else ["r", "t"])
    assert not projection.uncertainties


@pytest.mark.parametrize(
    ("text", "predicates", "reason"),
    [
        (
            "قاعدهٔ BR-X-01: فقط گزارش‌های ارسال‌شده قابل تأیید هستند.",
            (FactEquals(fact="state", expected="ارسال‌شده"),),
            "necessary_condition_as_grant",
        ),
        (
            "قاعدهٔ BR-X-02: اطلاعات تماس فقط برای خود مالک و بازبین مجاز است.",
            (RolesRequired(roles=("owner", "reviewer"), mode="any"),),
            "ownership_alternative_unrepresented",
        ),
    ],
)
def test_projection_holds_incomplete_grants_even_after_review(
    text: str, predicates: tuple[FactEquals | RolesRequired, ...], reason: str
) -> None:
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    scope = SCOPE.model_copy(update={"field_id": "detail"})
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="Paraphrase that omitted the original condition",
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=PolicyClaim(
                    claim_id="a",
                    revision=1,
                    scope=scope,
                    effect="allow",
                    evidence=evidence,
                    predicates=predicates,
                ),
            ),
        ),
    )

    projection = compile_policy(snapshot, source_complete=True, source_blocks=(block,))

    assert not projection.claims
    assert projection.dispositions[0].disposition == "unresolved"
    assert projection.uncertainties[0].reason == reason
    assert projection.uncertainties[0].scope == SCOPE
    assert not projection.global_incomplete


def test_projection_restores_necessary_approval_from_a_cited_legacy_draft() -> None:
    text = "قاعدهٔ BR-X-01: فقط گزارش‌های ارسال‌شده قابل تأیید هستند."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="report", action="approve"),
        effect="allow",
        evidence=evidence,
        predicates=(FactEquals(fact="state", expected="ارسال‌شده"),),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )

    projection = compile_policy(snapshot, source_complete=True, source_blocks=(block,))

    assert projection.claims == (policy.model_copy(update={"effect": "require"}),)
    assert not projection.uncertainties


@pytest.mark.parametrize("second_entity", ["order", "shipment"])
def test_projection_checks_every_field_against_the_frozen_entity(second_entity: str) -> None:
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=SCOPE,
        effect="deny",
        evidence=(SPAN,),
        field_ids=("description", "comment"),
    )
    fields = {
        field_id: BusinessField(
            local_id=field_id,
            entity_ref=entity,
            name=field_id,
            description="",
            source_blocks=["b"],
        )
        for field_id, entity in (("description", "order"), ("comment", second_entity))
    }
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text="Rule for two fields",
                evidence=(SPAN,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )

    projection = compile_policy(snapshot, source_complete=True, field_inventory=fields)

    if second_entity == "order":
        assert projection.claims == (policy,)
        assert not projection.uncertainties
    else:
        assert not projection.claims
        assert projection.uncertainties[0].reason == "unverified_field_scope"


def test_evaluator_from_projection_respects_global_incompleteness() -> None:
    snapshot = SemanticSnapshot(snapshot_id="s", claims=())
    projection = compile_policy(snapshot, source_complete=False)
    decision = PermissionPolicy.from_projection(projection, source=SOURCE).decide(
        PolicyQuery(scope=SCOPE)
    )
    assert decision.value == "unknown"
    assert decision.reason == "incomplete_source_review"


@pytest.mark.parametrize("source_complete", [True, False])
def test_family_readiness_has_one_row_for_multiple_field_scopes(source_complete: bool) -> None:
    email = PolicyScope(resource_id="order", action="read", field_id="email")
    amount = PolicyScope(resource_id="order", action="read", field_id="amount")
    projection = PolicyProjection(
        snapshot_id="s",
        claims=(
            PolicyClaim(claim_id="q1", revision=1, scope=email, effect="allow", evidence=(SPAN,)),
        ),
        uncertainties=(
            PolicyUncertainty(scope=amount, reason="conflicting_text", evidence=(SPAN,)),
        ),
        dispositions=(),
        global_incomplete=not source_complete,
    )

    expected_reasons = ["conflicting_text"]
    if not source_complete:
        expected_reasons.append("incomplete_source_review")
    assert _family_readiness(projection, source_complete=source_complete) == [
        {
            "resource_id": "order",
            "action": "read",
            "mapping_ready": True,
            "definitive_ready": False,
            "reasons": expected_reasons,
        }
    ]


def test_projection_accepts_allow_only_with_possessive_multi_field_names() -> None:
    text = "قاعدهٔ BR-LS-07: اطلاعات تماس و شناسهٔ ملی مالک فقط برای خود مالک و بازبین مجاز است."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    fields = {
        "f1": BusinessField(
            local_id="f1",
            entity_ref="parcel",
            name="اطلاعات تماس",
            description="",
            source_blocks=["b"],
        ),
        "f2": BusinessField(
            local_id="f2",
            entity_ref="parcel",
            name="شناسه ملی",
            description="",
            source_blocks=["b"],
        ),
    }
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="parcel", action="read"),
        field_ids=("f1", "f2"),
        effect="allow_only",
        evidence=evidence,
        predicates=(
            AnyOf(
                alternatives=(
                    PredicateGroup(
                        predicates=(
                            RolesRequired(roles=("owner",), mode="any"),
                            FactEquals(fact="actor_is_owner", expected=True),
                        )
                    ),
                    PredicateGroup(predicates=(RolesRequired(roles=("reviewer",), mode="any"),)),
                )
            ),
        ),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    projection = compile_policy(
        snapshot, source_complete=True, source_blocks=(block,), field_inventory=fields
    )
    assert projection.claims == (policy,)
    assert not projection.uncertainties


def test_projection_rejects_multi_role_allow_with_owner_fact() -> None:
    text = "قاعدهٔ BR-RE-08: سند مالکیت و مدارک هویتی فقط برای مالک همان ملک و بازبین مجاز است."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="deed", action="access"),
        effect="allow",
        evidence=evidence,
        predicates=(
            FactEquals(fact="actor_is_property_owner", expected=True),
            RolesRequired(roles=("owner", "reviewer"), mode="any"),
        ),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    projection = compile_policy(snapshot, source_complete=True, source_blocks=(block,))
    assert not projection.claims
    assert projection.uncertainties[0].reason == "ownership_alternative_unrepresented"


def test_projection_accepts_whole_entity_allow_only_when_entity_equals_subject_fields() -> None:
    text = "قاعدهٔ BR-LS-07: اطلاعات تماس و شناسهٔ ملی مالک فقط برای خود مالک و بازبین مجاز است."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    fields = {
        "f1": BusinessField(
            local_id="f1",
            entity_ref="contact_entity",
            name="اطلاعات تماس",
            description="",
            source_blocks=["b"],
        ),
        "f2": BusinessField(
            local_id="f2",
            entity_ref="contact_entity",
            name="شناسه ملی",
            aliases=["شناسهٔ ملی مالک"],
            description="",
            source_blocks=["b"],
        ),
    }
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="contact_entity", action="read"),
        effect="allow_only",
        evidence=evidence,
        predicates=(
            AnyOf(
                alternatives=(
                    PredicateGroup(
                        predicates=(
                            RolesRequired(roles=("owner",), mode="any"),
                            FactEquals(fact="actor_is_owner", expected=True),
                        )
                    ),
                    PredicateGroup(predicates=(RolesRequired(roles=("reviewer",), mode="any"),)),
                )
            ),
        ),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    projection = compile_policy(
        snapshot, source_complete=True, source_blocks=(block,), field_inventory=fields
    )
    assert projection.claims == (policy,)
    assert not projection.uncertainties


@pytest.mark.parametrize("effect", ["allow", "allow_only"])
@pytest.mark.parametrize("owner_condition", [True, False])
def test_projection_preserves_exclusive_ownership_branches_and_field_names(
    effect: Literal["allow", "allow_only"],
    owner_condition: bool,
) -> None:
    text = "قاعدهٔ BR-LS-07: اطلاعات تماس و شناسهٔ ملی مالک فقط برای خود مالک و بازبین مجاز است."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    fields = {
        "f1": BusinessField(
            local_id="f1",
            entity_ref="parcel",
            name="اطلاعات تماس مالک",
            description="",
            source_blocks=["b"],
        ),
        "f2": BusinessField(
            local_id="f2",
            entity_ref="parcel",
            name="شناسهٔ ملی مالک",
            description="",
            source_blocks=["b"],
        ),
    }
    policy = PolicyClaim(
        claim_id="a",
        revision=1,
        scope=PolicyScope(resource_id="parcel", action="read"),
        field_ids=("f1", "f2"),
        effect=effect,
        evidence=evidence,
        predicates=(
            AnyOf(
                alternatives=(
                    PredicateGroup(
                        predicates=(
                            RolesRequired(roles=("owner",), mode="any"),
                            FactEquals(fact="actor_is_owner", expected=owner_condition),
                        )
                    ),
                    PredicateGroup(predicates=(RolesRequired(roles=("reviewer",), mode="any"),)),
                )
            ),
        ),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    projection = compile_policy(
        snapshot, source_complete=True, source_blocks=(block,), field_inventory=fields
    )
    if owner_condition:
        assert projection.claims == (policy.model_copy(update={"effect": "allow_only"}),)
        assert not projection.uncertainties
    else:
        assert not projection.claims
        assert projection.uncertainties[0].reason == "ownership_alternative_unrepresented"
