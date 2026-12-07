"""Apply reviewed semantic proposals transactionally to immutable snapshots."""

from collections.abc import Mapping, Sequence

from src.domain.document_review import EvidenceSpan
from src.domain.semantic_model import (
    PatchResult,
    ReviewDecision,
    SemanticClaim,
    SemanticPatch,
    SemanticSnapshot,
)
from src.kernel.hashing import dump_artifact_json, sha256_hex

_MULTIPLE = 2


def _valid_evidence(spans: Sequence[EvidenceSpan], index: Mapping[str, tuple[str, int]]) -> bool:
    return all(
        span.block_id in index
        and span.evidence_hash == index[span.block_id][0]
        and 0 <= span.start < span.end <= index[span.block_id][1]
        for span in spans
    )


def _shape(patch: SemanticPatch) -> bool:
    targets, outputs = len(patch.target_ids), len(patch.outputs)
    return (
        (patch.action == "add" and targets == 0 and outputs == 1)
        or (patch.action in {"replace", "references"} and targets == outputs == 1)
        or (patch.action == "split" and targets == 1 and outputs >= _MULTIPLE)
        or (patch.action == "merge" and targets >= _MULTIPLE and outputs == 1)
    )


def _cyclic(claims: Mapping[str, SemanticClaim]) -> bool:
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(key: str) -> bool:
        if key in visiting:
            return True
        if key in done:
            return False
        visiting.add(key)
        if any(visit(ref) for ref in claims[key].references):
            return True
        visiting.remove(key)
        done.add(key)
        return False

    return any(visit(key) for key in claims)


def _invalidate_dependents(claims: dict[str, SemanticClaim], affected: set[str]) -> None:
    while True:
        expanded = affected | {
            key for key, claim in claims.items() if affected.intersection(claim.references)
        }
        if expanded == affected:
            break
        affected = expanded
    for key in affected.intersection(claims):
        claims[key] = claims[key].model_copy(update={"semantic_status": "unreviewed"})


def apply_patch_group(
    snapshot: SemanticSnapshot,
    patches: Sequence[SemanticPatch],
    source_index: Mapping[str, tuple[str, int]],
) -> PatchResult:
    """Apply all proposals or return the unchanged snapshot with a failure reason."""
    original = {claim.claim_id: claim for claim in snapshot.claims}
    if len(original) != len(snapshot.claims):
        return PatchResult(applied=False, reason="duplicate_claim", snapshot=snapshot)
    updated = dict(original)
    lineage: dict[str, tuple[str, ...]] = {}
    touched: set[str] = set()
    scoped: set[str] = set()
    for patch in patches:
        reason = _target_error(snapshot, patch, original, touched)
        reason = reason or _output_error(patch, original, updated, source_index)
        if reason:
            return PatchResult(applied=False, reason=reason, snapshot=snapshot)
        outputs = tuple(
            claim.model_copy(update={"semantic_status": "unreviewed"}) for claim in patch.outputs
        )
        for target in patch.target_ids:
            del updated[target]
            lineage[target] = tuple(item.claim_id for item in outputs)
        updated.update((item.claim_id, item) for item in outputs)
        touched.update(patch.target_ids)
        scoped.update(patch.dependent_scope)
    if not scoped.issubset(updated):
        return PatchResult(applied=False, reason="missing_dependent", snapshot=snapshot)
    if any(ref not in updated for claim in updated.values() for ref in claim.references):
        return PatchResult(applied=False, reason="broken_reference", snapshot=snapshot)
    if _cyclic(updated):
        return PatchResult(applied=False, reason="cyclic_reference", snapshot=snapshot)
    _invalidate_dependents(updated, touched | scoped)
    ordered = tuple(updated[key] for key in sorted(updated))
    digest = sha256_hex(dump_artifact_json([item.model_dump(mode="json") for item in ordered]))
    revised = SemanticSnapshot(snapshot_id=f"S-{digest}", claims=ordered)
    return PatchResult(applied=True, reason="applied", snapshot=revised, lineage=lineage)


def _target_error(
    snapshot: SemanticSnapshot,
    patch: SemanticPatch,
    original: Mapping[str, SemanticClaim],
    touched: set[str],
) -> str | None:
    if patch.snapshot_id != snapshot.snapshot_id:
        return "stale_snapshot"
    if not _shape(patch) or len(set(patch.target_ids)) != len(patch.target_ids):
        return "invalid_shape"
    if any(target not in original or target in touched for target in patch.target_ids):
        return "missing_target"
    # An omitted revision means "the one in this snapshot": the snapshot id was already checked.
    if not set(patch.expected_revisions) <= set(patch.target_ids):
        return "invalid_revisions"
    expected = {t: patch.expected_revisions.get(t, original[t].revision) for t in patch.target_ids}
    if any(original[target].revision != expected[target] for target in patch.target_ids):
        return "stale_revision"
    return None


def _output_error(
    patch: SemanticPatch,
    original: Mapping[str, SemanticClaim],
    updated: Mapping[str, SemanticClaim],
    source_index: Mapping[str, tuple[str, int]],
) -> str | None:
    ids = [item.claim_id for item in patch.outputs]
    if len(set(ids)) != len(ids) or any(
        (key in updated or key in original) and key not in patch.target_ids for key in ids
    ):
        return "duplicate_claim"
    for claim in patch.outputs:
        if claim.claim_id in original and claim.revision != original[claim.claim_id].revision + 1:
            return "invalid_revision"
        if claim.claim_id not in original and claim.revision != 1:
            return "invalid_revision"
    if not _valid_evidence(patch.evidence, source_index) or any(
        not _valid_evidence(item.evidence, source_index) for item in patch.outputs
    ):
        return "invalid_evidence"
    return None


def mark_reviewed(
    snapshot: SemanticSnapshot,
    decisions: Sequence[ReviewDecision],
    source_index: Mapping[str, tuple[str, int]],
) -> SemanticSnapshot:
    """Apply evidenced decisions only to the exact reviewed snapshot and revisions."""
    by_id = {claim.claim_id: claim for claim in snapshot.claims}
    if len({decision.claim_id for decision in decisions}) != len(decisions):
        msg = "duplicate review decision"
        raise ValueError(msg)
    for decision in decisions:
        claim = by_id.get(decision.claim_id)
        if (
            decision.snapshot_id != snapshot.snapshot_id
            or claim is None
            or decision.revision != claim.revision
        ):
            msg = "stale review decision"
            raise ValueError(msg)
        if not _valid_evidence(decision.evidence, source_index):
            msg = "invalid review evidence"
            raise ValueError(msg)
    statuses = {decision.claim_id: decision.status for decision in decisions}
    claims = tuple(
        item.model_copy(
            update={"semantic_status": statuses.get(item.claim_id, item.semantic_status)}
        )
        for item in snapshot.claims
    )
    digest = sha256_hex(dump_artifact_json([item.model_dump(mode="json") for item in claims]))
    return SemanticSnapshot(snapshot_id=f"S-{digest}", claims=claims)
