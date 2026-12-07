"""Atomic semantic patch and lineage rules."""

import pytest

from src.domain.document_review import EvidenceSpan
from src.domain.semantic_model import (
    ReviewDecision,
    SemanticClaim,
    SemanticPatch,
    SemanticSnapshot,
)
from src.modules.doc_analysis.s4_semantic_patches import apply_patch_group, mark_reviewed

pytestmark = pytest.mark.unit

EVIDENCE = EvidenceSpan(block_id="b", start=0, end=2, evidence_hash="hash")


def claim(claim_id: str, text: str, revision: int = 1) -> SemanticClaim:
    return SemanticClaim(
        claim_id=claim_id,
        revision=revision,
        text=text,
        evidence=(EVIDENCE,),
        semantic_status="supported",
    )


def test_stale_patch_rejects_whole_group_without_mutating_snapshot() -> None:
    initial = SemanticSnapshot(snapshot_id="s1", claims=(claim("a", "old"),))
    patches = (
        SemanticPatch(
            action="add",
            snapshot_id="s1",
            outputs=(claim("b", "new"),),
            reason="evidence",
            evidence=(EVIDENCE,),
        ),
        SemanticPatch(
            action="replace",
            snapshot_id="s1",
            target_ids=("a",),
            expected_revisions={"a": 2},
            outputs=(claim("a", "changed", 2),),
            reason="repair",
            evidence=(EVIDENCE,),
        ),
    )
    result = apply_patch_group(initial, patches, {"b": ("hash", 10)})
    assert not result.applied
    assert result.snapshot == initial
    assert result.reason == "stale_revision"


def test_split_keeps_lineage_and_requires_new_review() -> None:
    initial = SemanticSnapshot(snapshot_id="s1", claims=(claim("a", "two rules"),))
    patch = SemanticPatch(
        action="split",
        snapshot_id="s1",
        target_ids=("a",),
        expected_revisions={"a": 1},
        outputs=(claim("b", "first"), claim("c", "second")),
        reason="separate claims",
        evidence=(EVIDENCE,),
    )
    result = apply_patch_group(initial, (patch,), {"b": ("hash", 10)})
    assert result.applied
    assert [c.claim_id for c in result.snapshot.claims] == ["b", "c"]
    assert all(c.semantic_status == "unreviewed" for c in result.snapshot.claims)
    assert result.lineage == {"a": ("b", "c")}
    decision = ReviewDecision(
        snapshot_id=result.snapshot.snapshot_id,
        claim_id="b",
        revision=1,
        status="supported",
        evidence=(EVIDENCE,),
        reviewer="gemini",
    )
    approved = mark_reviewed(result.snapshot, (decision,), {"b": ("hash", 10)})
    assert approved.claims[0].semantic_status == "supported"
    assert approved.claims[1].semantic_status == "unreviewed"


def test_stale_review_cannot_promote_a_changed_claim() -> None:
    snapshot = SemanticSnapshot(
        snapshot_id="s2",
        claims=(claim("a", "changed", 2).model_copy(update={"semantic_status": "unreviewed"}),),
    )
    decision = ReviewDecision(
        snapshot_id="s1",
        claim_id="a",
        revision=1,
        status="supported",
        evidence=(EVIDENCE,),
        reviewer="gemini",
    )
    with pytest.raises(ValueError, match="stale"):
        mark_reviewed(snapshot, (decision,), {"b": ("hash", 10)})


def test_changed_claim_invalidates_transitive_dependents() -> None:
    a = claim("a", "original")
    b = claim("b", "depends").model_copy(update={"references": ("a",)})
    c = claim("c", "indirect").model_copy(update={"references": ("b",)})
    snapshot = SemanticSnapshot(snapshot_id="s1", claims=(a, b, c))
    patch = SemanticPatch(
        action="replace",
        snapshot_id="s1",
        target_ids=("a",),
        expected_revisions={"a": 1},
        outputs=(claim("a", "new", 2),),
        reason="repair",
        evidence=(EVIDENCE,),
    )
    result = apply_patch_group(snapshot, (patch,), {"b": ("hash", 10)})
    assert result.applied
    assert all(item.semantic_status == "unreviewed" for item in result.snapshot.claims)


def test_explicit_dependent_scope_is_invalidated_and_missing_scope_rejected() -> None:
    snapshot = SemanticSnapshot(snapshot_id="s1", claims=(claim("a", "one"), claim("b", "two")))
    patch = SemanticPatch(
        action="replace",
        snapshot_id="s1",
        target_ids=("a",),
        expected_revisions={"a": 1},
        outputs=(claim("a", "new", 2),),
        reason="repair",
        evidence=(EVIDENCE,),
        dependent_scope=("b",),
    )
    result = apply_patch_group(snapshot, (patch,), {"b": ("hash", 10)})
    assert result.snapshot.claims[1].semantic_status == "unreviewed"
    missing = patch.model_copy(update={"dependent_scope": ("missing",)})
    assert (
        apply_patch_group(snapshot, (missing,), {"b": ("hash", 10)}).reason == "missing_dependent"
    )


def test_patch_with_unresolvable_evidence_is_rejected() -> None:
    initial = SemanticSnapshot(snapshot_id="s1", claims=())
    patch = SemanticPatch(
        action="add",
        snapshot_id="s1",
        outputs=(claim("a", "new"),),
        reason="new",
        evidence=(EVIDENCE,),
    )
    assert apply_patch_group(initial, (patch,), {}).reason == "invalid_evidence"


def test_group_cannot_reuse_retired_identity_or_create_cyclic_references() -> None:
    initial = SemanticSnapshot(snapshot_id="s1", claims=(claim("a", "old"),))
    split = SemanticPatch(
        action="split",
        snapshot_id="s1",
        target_ids=("a",),
        expected_revisions={"a": 1},
        outputs=(claim("b", "first"), claim("c", "second")),
        reason="split",
        evidence=(EVIDENCE,),
    )
    reuse = SemanticPatch(
        action="add",
        snapshot_id="s1",
        outputs=(claim("a", "other", 2),),
        reason="add",
        evidence=(EVIDENCE,),
    )
    result = apply_patch_group(initial, (split, reuse), {"b": ("hash", 10)})
    assert not result.applied
    assert result.snapshot == initial
    cyclic = claim("x", "self").model_copy(update={"references": ("x",)})
    add = SemanticPatch(
        action="add", snapshot_id="s1", outputs=(cyclic,), reason="add", evidence=(EVIDENCE,)
    )
    assert apply_patch_group(initial, (add,), {"b": ("hash", 10)}).reason == "cyclic_reference"


def test_patch_without_expected_revisions_uses_the_snapshot_revisions() -> None:
    initial = SemanticSnapshot(snapshot_id="s1", claims=(claim("a", "x"), claim("b", "y")))
    patch = SemanticPatch(
        action="merge",
        snapshot_id="s1",
        target_ids=("a", "b"),
        outputs=(claim("a", "x and y", 2),),
        reason="duplicate",
        evidence=(EVIDENCE,),
    )

    result = apply_patch_group(initial, (patch,), {"b": ("hash", 10)})

    assert result.applied
    assert [c.claim_id for c in result.snapshot.claims] == ["a"]
