"""Compile reviewed semantic assertions into a conservative policy projection."""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from bast_agent.domain.blocks import Block
from bast_agent.domain.business_model import BusinessField
from bast_agent.domain.policy import (
    FactEquals,
    PolicyClaim,
    PolicyProjection,
    PolicyUncertainty,
    ProjectionDisposition,
    RolesRequired,
)
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.source_snapshot import rule_body

_NECESSARY_ONLY = re.compile(r"فقط\s+[^.!؟؛]+\s+قابل\s+[^.!؟؛]+\s+(?:است|هستند)\.?")
_OWNER_ALTERNATIVE = re.compile(
    r"(?:فقط\s+برای\s+(?:خود\s+مالک|مالک\s+همان\s+\S+)|به\s+مالکیت\s+همان\s+\S+)"
    r"\s+(?:و|یا)\s+"
)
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
        or policy.field_ids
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


def _has_multi_role_owner_and(policy: PolicyClaim) -> bool:
    if policy.effect != "allow":
        return False
    has_multi_role = any(
        isinstance(p, RolesRequired) and p.mode == "any" and len(p.roles) > 1
        for p in policy.predicates
    )
    has_owner_fact = any(
        isinstance(p, FactEquals) and "owner" in p.fact.lower() and p.expected is True
        for p in policy.predicates
    )
    return has_multi_role and has_owner_fact


def _field_matches_name(name: str, field: BusinessField) -> bool:
    norm = " ".join(name.replace("\u200c", " ").split())
    for label in (field.name, *field.aliases):
        lbl = " ".join(label.replace("\u200c", " ").split())
        if norm == lbl or norm.startswith(f"{lbl} ") or lbl.startswith(f"{norm} "):
            return True
    return False


def _grant_projection(  # noqa: PLR0911 - returns distinct projection failure reasons
    policy: PolicyClaim | None,
    sources: Mapping[str, tuple[str, str]],
    fields: Mapping[str, BusinessField],
) -> tuple[PolicyClaim | None, str | None]:
    if policy and any(
        field_id not in fields or fields[field_id].entity_ref != policy.scope.resource_id
        for field_id in policy.field_ids
    ):
        return policy, "unverified_field_scope"
    if policy is None or policy.effect not in {"allow", "allow_only"}:
        return policy, None
    if _has_multi_role_owner_and(policy):
        return policy, "ownership_alternative_unrepresented"
    entity_fields = [f for f in fields.values() if f.entity_ref == policy.scope.resource_id]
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
        if owner_clause is not None:
            subject = text[: owner_clause.start()].strip()
            parts = _MULTI_FIELD_PREFIX.split(subject)
            entity_matches_parts = (
                policy.scope.field_id is None
                and not policy.field_ids
                and len(entity_fields) == len(parts)
                and _covers_field_list(parts, entity_fields)
            )
            is_multi_field_subject = (
                len(parts) > 1
                and not entity_matches_parts
                and (
                    policy.scope.field_id is not None
                    or bool(policy.field_ids)
                    or any(_field_matches_name(part, f) for part in parts for f in entity_fields)
                )
            )
            if policy.effect == "allow" or (
                is_multi_field_subject and not _covers_fields(policy, parts, fields)
            ):
                return policy, "ownership_alternative_unrepresented"
    return policy, None


def _covers_field_list(names: list[str], field_list: Sequence[BusinessField]) -> bool:
    if len(names) != len(field_list):
        return False
    matched: set[str] = set()
    for name in names:
        candidates = [field.local_id for field in field_list if _field_matches_name(name, field)]
        if len(candidates) != 1 or candidates[0] in matched:
            return False
        matched.add(candidates[0])
    return True


def _covers_fields(
    policy: PolicyClaim, names: list[str], fields: Mapping[str, BusinessField]
) -> bool:
    return _covers_field_list(names, [fields[fid] for fid in policy.field_ids])


def compile_policy(
    snapshot: SemanticSnapshot,
    *,
    source_complete: bool,
    source_blocks: Sequence[Block] = (),
    field_inventory: Mapping[str, BusinessField] | None = None,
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
    fields = field_inventory or {}
    for claim in sorted(snapshot.claims, key=lambda item: item.claim_id):
        disposition: Literal["compiled", "not_applicable", "unsupported", "unresolved"]
        policy, risk = _grant_projection(claim.policy, sources, fields)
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
