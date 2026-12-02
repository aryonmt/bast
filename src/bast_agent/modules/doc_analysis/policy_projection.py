"""Compile reviewed semantic assertions into a conservative policy projection."""

from typing import Literal

from bast_agent.domain.policy import (
    PolicyClaim,
    PolicyProjection,
    PolicyUncertainty,
    ProjectionDisposition,
)
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot


def _can_compile(claim: SemanticClaim) -> bool:
    policy = claim.policy
    return bool(
        claim.semantic_status == "supported"
        and claim.encoding_status == "structured"
        and claim.relevance == "permission"
        and policy is not None
        and policy.claim_id == claim.claim_id
        and policy.revision == claim.revision
        and all(span in claim.evidence for span in policy.evidence)
    )


def compile_policy(snapshot: SemanticSnapshot, *, source_complete: bool) -> PolicyProjection:
    """Classify every claim and retain unresolved effects as scoped uncertainties."""
    if len({claim.claim_id for claim in snapshot.claims}) != len(snapshot.claims):
        msg = "Duplicate semantic claim IDs"
        raise ValueError(msg)
    claims: list[PolicyClaim] = []
    dispositions: list[ProjectionDisposition] = []
    uncertainties: list[PolicyUncertainty] = []
    for claim in sorted(snapshot.claims, key=lambda item: item.claim_id):
        disposition: Literal["compiled", "not_applicable", "unsupported", "unresolved"]
        if _can_compile(claim) and claim.policy is not None:
            claims.append(claim.policy)
            disposition = "compiled"
        elif claim.semantic_status == "unsupported":
            disposition = "unsupported"
        elif claim.semantic_status == "supported" and claim.relevance == "other":
            disposition = "not_applicable"
        else:
            disposition = "unresolved"
            scope = (
                claim.policy.scope
                if claim.policy and claim.policy.claim_id == claim.claim_id
                else None
            )
            uncertainties.append(
                PolicyUncertainty(
                    scope=scope,
                    reason="unresolved_semantic_claim",
                    evidence=claim.evidence,
                    claim_id=claim.claim_id,
                    revision=claim.revision,
                )
            )
        dispositions.append(
            ProjectionDisposition(
                claim_id=claim.claim_id, revision=claim.revision, disposition=disposition
            )
        )
    return PolicyProjection(
        snapshot_id=snapshot.snapshot_id,
        claims=tuple(claims),
        uncertainties=tuple(uncertainties),
        dispositions=tuple(dispositions),
        global_incomplete=not source_complete or any(item.scope is None for item in uncertainties),
    )
