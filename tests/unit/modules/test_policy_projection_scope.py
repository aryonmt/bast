"""Projection: exclusivity wording on field grants and the ownership check on create actions."""

import pytest

from src.domain.business_model import BusinessField
from src.domain.document_review import EvidenceSpan
from src.domain.policy import (
    AnyOf,
    PolicyClaim,
    PolicyProjection,
    PolicyScope,
    PredicateGroup,
    RolesRequired,
)
from src.domain.semantic_model import SemanticClaim, SemanticSnapshot
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.policy_projection import compile_policy
from tests.unit.modules.test_permission_policy import SOURCE

pytestmark = pytest.mark.unit


def _project(
    text: str, policy: PolicyClaim, fields: dict[str, BusinessField] | None = None
) -> PolicyProjection:
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    policy = policy.model_copy(update={"evidence": evidence})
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
    return compile_policy(
        snapshot, source_complete=True, source_blocks=(block,), field_inventory=fields or {}
    )


_ANY_OF = AnyOf(
    alternatives=(
        PredicateGroup(predicates=(RolesRequired(roles=("reviewer",), mode="any"),)),
        PredicateGroup(predicates=(RolesRequired(roles=("admin",), mode="any"),)),
    )
)


def _policy(action: str, **overrides: object) -> PolicyClaim:
    values: dict[str, object] = {
        "claim_id": "a",
        "revision": 1,
        "scope": PolicyScope(resource_id="parcel", action=action),
        "effect": "allow",
        "evidence": (EvidenceSpan(block_id="b", start=0, end=1, evidence_hash="h"),),
        "predicates": (_ANY_OF,),
    }
    values.update(overrides)
    return PolicyClaim.model_validate(values)


def _fields() -> dict[str, BusinessField]:
    return {
        fid: BusinessField(
            local_id=fid, entity_ref="parcel", name=name, description="", source_blocks=["b"]
        )
        for fid, name in (("f1", "اطلاعات تماس"), ("f2", "شناسه ملی"))
    }


def test_exclusive_wording_on_a_field_grant_becomes_allow_only() -> None:
    fields = _fields()
    text = "اطلاعات تماس و شناسه ملی فقط برای بازبین مجاز است."

    projection = _project(text, _policy("read", field_ids=("f1", "f2")), fields)

    assert [claim.effect for claim in projection.claims] == ["allow_only"]


def test_necessary_condition_wording_is_not_turned_into_allow_only() -> None:
    fields = _fields()
    text = "فقط اطلاعات تماس و شناسه ملی تأییدشده قابل نمایش است."

    projection = _project(text, _policy("read", field_ids=("f1", "f2")), fields)

    assert all(claim.effect != "allow_only" for claim in projection.claims)


def test_create_action_does_not_need_an_ownership_predicate() -> None:
    text = "ثبت آگهی و رسیدگی به پیشنهادهای ملک خودش برای ثبت‌کننده مجاز است."

    projection = _project(text, _policy("create"))

    assert len(projection.claims) == 1
    assert not projection.uncertainties


def test_update_action_still_needs_the_ownership_predicate() -> None:
    text = "ثبت آگهی و رسیدگی به پیشنهادهای ملک خودش برای ثبت‌کننده مجاز است."

    projection = _project(text, _policy("update"))

    assert projection.claims == ()
    assert [u.reason for u in projection.uncertainties if hasattr(u, "reason")] != []


def test_provisional_structured_claim_still_enters_the_matrix() -> None:
    text = "ثبت آگهی برای ثبت‌کننده مجاز است."
    block = SOURCE.blocks[0].model_copy(update={"text": text})
    evidence = (
        EvidenceSpan(
            block_id="b", start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
        ),
    )
    policy = _policy("create").model_copy(update={"evidence": evidence})
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id="a",
                revision=1,
                text=text,
                evidence=evidence,
                semantic_status="provisional",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )

    projection = compile_policy(
        snapshot, source_complete=True, source_blocks=(block,), field_inventory={}
    )

    assert [claim.claim_id for claim in projection.claims] == ["a"]
    assert not projection.uncertainties
