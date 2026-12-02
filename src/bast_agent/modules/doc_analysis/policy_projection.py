"""Compile reviewed semantic assertions into a conservative policy projection."""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from bast_agent.domain.blocks import Block
from bast_agent.domain.policy import (
    FactEquals,
    PolicyClaim,
    PolicyProjection,
    PolicyUncertainty,
    ProjectionDisposition,
)
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.source_snapshot import rule_body

_NECESSARY_ONLY = re.compile(r"فقط\s+[^.!؟؛]+\s+قابل\s+[^.!؟؛]+\s+(?:است|هستند)\.?")
_OWNER_ALTERNATIVE = re.compile(r"\bفقط\s+برای\s+خود\s+مالک\s+(?:و|یا)\s+")
_MULTI_FIELD_PREFIX = re.compile(r"\s(?:و|یا)\s")
_APPROVAL_PREREQUISITE = re.compile(
    r"فقط\s+[^.!؟؛]+\s+(ارسال[\s‌]+شده)\s+قابل\s+تأیید\s+(?:است|هستند)\.?"
)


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


def _legacy_approval_prerequisite(policy: PolicyClaim, text: str) -> bool:
    if (
        len(policy.evidence) != 1
        or policy.scope.action != "approve"
        or policy.scope.field_id is not None
        or policy.closed_roles is not None
        or len(policy.predicates) != 1
    ):
        return False
    fact = policy.predicates[0]
    match = _APPROVAL_PREREQUISITE.fullmatch(text)
    return (
        match is not None
        and isinstance(fact, FactEquals)
        and fact.fact == "state"
        and fact.expected == match[1]
    )


def _grant_projection(
    policy: PolicyClaim | None, sources: Mapping[str, tuple[str, str]]
) -> tuple[PolicyClaim | None, str | None]:
    if policy is None or policy.effect not in {"allow", "allow_only"}:
        return policy, None
    for ref in policy.evidence:
        source = sources.get(ref.block_id)
        if source is None or ref.evidence_hash != source[1] or ref.end > len(source[0]):
            continue
        text = rule_body(source[0][ref.start : ref.end])
        if policy.effect == "allow" and _NECESSARY_ONLY.fullmatch(text):
            if _legacy_approval_prerequisite(policy, text):
                return policy.model_copy(update={"effect": "require"}), None
            return policy, "necessary_condition_as_grant"
        owner_clause = _OWNER_ALTERNATIVE.search(text)
        if owner_clause is not None and (
            policy.effect == "allow" or _MULTI_FIELD_PREFIX.search(text[: owner_clause.start()])
        ):
            return policy, "ownership_alternative_unrepresented"
    return policy, None


def compile_policy(
    snapshot: SemanticSnapshot, *, source_complete: bool, source_blocks: Sequence[Block] = ()
) -> PolicyProjection:
    """Classify every claim and retain unresolved effects as scoped uncertainties."""
    if len({claim.claim_id for claim in snapshot.claims}) != len(snapshot.claims):
        msg = "Duplicate semantic claim IDs"
        raise ValueError(msg)
    claims: list[PolicyClaim] = []
    dispositions: list[ProjectionDisposition] = []
    uncertainties: list[PolicyUncertainty] = []
    sources = {
        block.id: (block.text, f"sha256:{sha256_hex(block.text)}") for block in source_blocks
    }
    for claim in sorted(snapshot.claims, key=lambda item: item.claim_id):
        disposition: Literal["compiled", "not_applicable", "unsupported", "unresolved"]
        policy, risk = _grant_projection(claim.policy, sources)
        if _can_compile(claim) and policy is not None and risk is None:
            claims.append(policy)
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
            if risk is not None and scope is not None:
                scope = scope.model_copy(update={"field_id": None})
            uncertainties.append(
                PolicyUncertainty(
                    scope=scope,
                    reason=risk or "unresolved_semantic_claim",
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
