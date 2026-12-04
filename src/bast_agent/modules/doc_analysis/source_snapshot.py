"""Convert source discoveries into semantic claims and typed permission rules."""

import re
from collections import defaultdict
from collections.abc import Sequence

from pydantic import ValidationError

from bast_agent.domain.analysis_intake import AnalysisIntake
from bast_agent.domain.blocks import Block
from bast_agent.domain.document_review import EvidenceSpan, SourceClaim, WindowAudit
from bast_agent.domain.policy import PolicyClaim
from bast_agent.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceSnapshot,
)
from bast_agent.kernel.hashing import dump_artifact_json, sha256_hex

_DECLARED_RULE = re.compile(
    r"^\s*\*{0,2}(?:قاعده(?:ٔ|‌ی)?|Rule)\s+\*{0,2}"
    r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\*{0,2}(?=\s|[:\uff1a])"
)


def rule_body(text: str) -> str:
    """Return one statement, leaving its declaration label out of the comparison."""
    marker = _DECLARED_RULE.match(text)
    return (text[marker.end() :].lstrip(" :\uff1a\t\n") if marker else text).strip()


def _policy(item: SourceClaim, claim_id: str) -> PolicyClaim | None:
    draft = item.policy_draft
    if item.relevance != "permission" or draft is None:
        return None
    try:
        return PolicyClaim(
            claim_id=claim_id,
            revision=1,
            scope=draft.scope,
            field_ids=draft.field_ids,
            effect=draft.effect,
            predicates=draft.predicates,
            closed_roles=draft.closed_roles,
            evidence=item.evidence,
        )
    except ValidationError:
        return None


def _unreviewed_declarations(
    run_id: str, blocks: Sequence[Block], claims: Sequence[SemanticClaim]
) -> list[SemanticClaim]:
    covered_ends: dict[str, int] = defaultdict(int)
    for claim in claims:
        if claim.kind in {"rule", "exception"}:
            for ref in claim.evidence:
                covered_ends[ref.block_id] = max(covered_ends[ref.block_id], ref.end)
    uncovered = []
    for block in blocks:
        marker = _DECLARED_RULE.match(block.text)
        if (
            block.type not in {"paragraph", "list_item"}
            or marker is None
            or not block.text[marker.end() :].lstrip(" :\uff1a\t\n")
            or covered_ends[block.id] > marker.end()
        ):
            continue
        text_digest = sha256_hex(block.text)
        identity = sha256_hex(dump_artifact_json([run_id, block.id, text_digest]))
        uncovered.append(
            SemanticClaim(
                claim_id=f"D-{identity[:24]}",
                revision=1,
                kind="rule",
                text=block.text,
                evidence=(
                    EvidenceSpan(
                        block_id=block.id,
                        start=0,
                        end=len(block.text),
                        evidence_hash=f"sha256:{text_digest}",
                    ),
                ),
            )
        )
    return uncovered


def build_source_snapshot(
    intake: AnalysisIntake, audit: Sequence[WindowAudit], *, blocks: Sequence[Block] = ()
) -> SourceSnapshot:
    """Conserve source claims and type evidenced permission rules from the same review."""
    claims = []
    reviewable_policy_ids = []
    encodable_policy_ids = []
    for window in audit:
        if window.outcome != "reviewed" or window.answer is None:
            continue
        for index, item in enumerate(window.answer.claims):
            seed = dump_artifact_json(
                {"run_id": intake.run_id, "target": window.target, "position": index, "claim": item}
            )
            claim_id = f"C-{sha256_hex(seed)[:24]}"
            status = item.semantic_status
            encoding = item.encoding_status
            relevance = item.relevance
            policy = _policy(item, claim_id)
            if item.policy_draft is not None and policy is None:
                status, encoding = "provisional", "unresolved"
            if item.kind == "reference" and status == "supported" and relevance == "unknown":
                relevance = "other"
            # Source discovery and policy drafting share one model call. A separate
            # review must confirm scope and conditions before a permission is definitive.
            if relevance == "permission" and status == "supported":
                if policy is None:
                    encoding = "unresolved"
                elif encoding == "structured" and window.answer.disposition == "claims":
                    reviewable_policy_ids.append(claim_id)
                status = "provisional"
            if (
                relevance == "permission"
                and status == "provisional"
                and policy is None
                and window.answer.disposition == "claims"
            ):
                encoding = "unresolved"
                encodable_policy_ids.append(claim_id)
            claims.append(
                SemanticClaim(
                    claim_id=claim_id,
                    revision=1,
                    text=item.text,
                    kind=item.kind,
                    evidence=item.evidence,
                    semantic_status=status,
                    encoding_status=encoding,
                    relevance=relevance,
                    policy=policy,
                )
            )
    claims.extend(_unreviewed_declarations(intake.run_id, blocks, claims))
    digest = sha256_hex(dump_artifact_json([claim.model_dump(mode="json") for claim in claims]))
    snapshot = SemanticSnapshot(snapshot_id=f"S-{digest}", claims=tuple(claims))
    return SourceSnapshot(
        snapshot=snapshot,
        reviewable_policy_ids=tuple(reviewable_policy_ids),
        encodable_policy_ids=tuple(encodable_policy_ids),
        candidate_dispositions=tuple(
            CandidateDisposition(candidate_id=candidate.candidate_id)
            for candidate in intake.candidates
        ),
    )
