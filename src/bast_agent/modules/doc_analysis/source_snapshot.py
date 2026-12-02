"""Convert source discoveries into semantic claims and typed permission rules."""

from collections.abc import Sequence

from pydantic import ValidationError

from bast_agent.domain.analysis_intake import AnalysisIntake
from bast_agent.domain.claim_review import PolicyDraft
from bast_agent.domain.document_review import WindowAudit
from bast_agent.domain.policy import PolicyClaim
from bast_agent.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceSnapshot,
)
from bast_agent.kernel.hashing import dump_artifact_json, sha256_hex


def build_source_snapshot(intake: AnalysisIntake, audit: Sequence[WindowAudit]) -> SourceSnapshot:
    """Conserve source claims and type evidenced permission rules from the same review."""
    claims = []
    reviewable_policy_ids = []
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
            policy = None
            if item.relevance == "permission" and item.policy_draft is not None:
                try:
                    draft = PolicyDraft.model_validate(item.policy_draft)
                    policy = PolicyClaim(
                        claim_id=claim_id,
                        revision=1,
                        scope=draft.scope,
                        effect=draft.effect,
                        predicates=draft.predicates,
                        closed_roles=draft.closed_roles,
                        evidence=item.evidence,
                    )
                except ValidationError:
                    status, encoding = "provisional", "unresolved"
            if item.relevance == "permission" and status == "supported" and policy is None:
                status, encoding = "provisional", "unresolved"
            if item.relevance != "permission" and item.policy_draft is not None:
                status, encoding = "provisional", "unresolved"
            # Source discovery and policy drafting share one model call. A separate
            # review must confirm scope and conditions before a permission is definitive.
            if item.relevance == "permission" and status == "supported":
                if (
                    policy is not None
                    and encoding == "structured"
                    and window.answer.disposition == "claims"
                ):
                    reviewable_policy_ids.append(claim_id)
                status = "provisional"
            claims.append(
                SemanticClaim(
                    claim_id=claim_id,
                    revision=1,
                    text=item.text,
                    kind=item.kind,
                    evidence=item.evidence,
                    semantic_status=status,
                    encoding_status=encoding,
                    relevance=item.relevance,
                    policy=policy,
                )
            )
    digest = sha256_hex(dump_artifact_json([claim.model_dump(mode="json") for claim in claims]))
    snapshot = SemanticSnapshot(snapshot_id=f"S-{digest}", claims=tuple(claims))
    return SourceSnapshot(
        snapshot=snapshot,
        reviewable_policy_ids=tuple(reviewable_policy_ids),
        candidate_dispositions=tuple(
            CandidateDisposition(candidate_id=candidate.candidate_id)
            for candidate in intake.candidates
        ),
    )
