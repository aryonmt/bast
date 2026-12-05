"""Convert source discoveries into semantic claims and typed permission rules."""

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence

from pydantic import ValidationError

from src.domain.analysis_intake import AnalysisIntake
from src.domain.blocks import Block
from src.domain.document_review import EvidenceSpan, SourceClaim, WindowAudit
from src.domain.policy import PolicyClaim, PolicyScope
from src.domain.semantic_model import (
    CandidateDisposition,
    SemanticClaim,
    SemanticSnapshot,
    SourceSnapshot,
)
from src.domain.symbol_inventory import SymbolOccurrence
from src.kernel.hashing import dump_artifact_json, sha256_hex
from src.modules.doc_analysis.policy_canonical import (
    build_canonical_vocabulary,
    canonical_action,
)

_DECLARED_RULE = re.compile(
    r"^\s*\*{0,2}(?:(?:قاعده(?:ٔ|‌ی)?|Rule)\s+\*{0,2})?"
    r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-[0-9]+\.?\*{0,2}(?=\s|[:\uff1a])"
)
_VERBAL_NOUNS = {
    "انتشار": "publish",
    "منتشر": "publish",
    "رد": "reject",
    "تأیید": "approve",
    "تایید": "approve",
    "ارسال": "submit",
    "صدور": "issue",
    "تغییر": "update",
    "ویرایش": "update",
    "حذف": "delete",
    "لغو": "cancel",
    "مشاهده": "read",
    "بارگیری": "download",
    "بارگذاری": "upload",
}
_VERB = rf"(?:{'|'.join(_VERBAL_NOUNS)})"
_COORDINATED = re.compile(rf"(?<!\w){_VERB}(?:(?:\s+(?:و|یا)\s+|\s*،\s*){_VERB})+(?!\w)")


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


_CROSS_REF_ONLY = re.compile(r"\(سند\s+[\u06f0-\u06f90-9]+\)")
_NON_FUNCTIONAL_SLA = re.compile(r"زمان\s+پاسخ.*(?:میلی[\u200c ]*ثانیه|ثانیه)")
_NORMATIVE_MODAL = re.compile(r"(?:فقط|تنها|نباید|ممنوع|مجاز|نمی[\u200c ]*(?:تواند|شود|دهد))")


def _is_context(item: SourceClaim, policy: PolicyClaim | None) -> bool:
    has_modal = bool(_NORMATIVE_MODAL.search(item.text))
    non_rule = not has_modal and bool(
        _CROSS_REF_ONLY.search(item.text) or _NON_FUNCTIONAL_SLA.search(item.text)
    )
    return (
        item.kind == "reference"
        and item.semantic_status == "supported"
        and item.relevance == "unknown"
    ) or (
        item.relevance == "permission"
        and policy is None
        and (item.text.rstrip().endswith((":", "\uff1a")) or non_rule)
    )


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


def _action_gaps(
    claims: Sequence[SemanticClaim], blocks: Sequence[Block], eligible_ids: Sequence[str]
) -> list[SemanticClaim]:
    index = {block.id: block.text for block in blocks}
    eligible = set(eligible_ids)
    texts: dict[tuple[str, int, int], str] = {}
    seen: dict[tuple[str, int, int], dict[PolicyScope, SemanticClaim]] = defaultdict(dict)
    operations: dict[tuple[str, int, int], tuple[str, ...]] = {}
    for claim in claims:
        scope = claim.policy.scope if claim.policy else claim.affected_scope
        if scope is None or claim.claim_id not in eligible:
            continue
        normalized = canonical_action(scope.action)
        parts = scope.action.split("_or_")
        joined_actions = {canonical_action(part) for part in parts} if len(parts) > 1 else set()
        for ref in claim.evidence:
            excerpt = index.get(ref.block_id, "")[ref.start : ref.end]
            for match in _COORDINATED.finditer(excerpt):
                actions = tuple(
                    dict.fromkeys(_VERBAL_NOUNS[v] for v in re.findall(_VERB, match[0]))
                )
                if normalized in actions or joined_actions == set(actions):
                    key = ref.block_id, ref.start + match.start(), ref.start + match.end()
                    operations[key] = actions
                    texts[key] = excerpt
                    seen[key][
                        PolicyScope(
                            resource_id=scope.resource_id, action=normalized or scope.action
                        )
                    ] = claim
    missing = []
    for key, policies in seen.items():
        if len({scope.resource_id for scope in policies}) != 1:
            continue
        anchor, basis = next(iter(policies.items()))
        seen_actions = {scope.action for scope in policies}
        for action in operations[key]:
            if action not in seen_actions:
                scope = anchor.model_copy(update={"action": action})
                digest = sha256_hex(dump_artifact_json([basis.claim_id, key, action]))
                missing.append(
                    SemanticClaim(
                        claim_id=f"C-{digest[:24]}",
                        revision=1,
                        text=texts[key],
                        kind=basis.kind,
                        evidence=basis.evidence,
                        semantic_status="provisional",
                        relevance="permission",
                        affected_scope=scope,
                    )
                )
    return missing


def _coordinated_object(
    claim: SemanticClaim, blocks: Mapping[str, str], entity_aliases: Mapping[str, str]
) -> PolicyScope | None:
    if len(claim.evidence) != 1:
        return None
    ref = claim.evidence[0]
    block = blocks.get(ref.block_id, "")
    clause = rule_body(block[ref.start : ref.end])
    groups = list(_COORDINATED.finditer(clause))
    if len(groups) != 1 or clause.rstrip(".") != rule_body(claim.text).rstrip("."):
        return None
    pair = groups[0]
    before = " " + " ".join(clause[: pair.start()].replace("\u200c", " ").split())
    entities = {
        identifier
        for alias, identifier in entity_aliases.items()
        if before.endswith(f" {alias} را")
    }
    if len(entities) != 1:
        return None
    return PolicyScope(
        resource_id=next(iter(entities)), action=_VERBAL_NOUNS[re.findall(_VERB, pair[0])[0]]
    )


def _with_action_hints(
    claims: list[SemanticClaim],
    blocks: Sequence[Block],
    symbols: Sequence[SymbolOccurrence],
    eligible_ids: Sequence[str],
) -> list[SemanticClaim]:
    if not symbols or not eligible_ids:
        return claims
    sources = {block.id: block.text for block in blocks}
    aliases = build_canonical_vocabulary(symbols).entity_aliases
    eligible = set(eligible_ids)
    return [
        claim.model_copy(update={"affected_scope": hint})
        if claim.claim_id in eligible and (hint := _coordinated_object(claim, sources, aliases))
        else claim
        for claim in claims
    ]


def build_source_snapshot(
    intake: AnalysisIntake,
    audit: Sequence[WindowAudit],
    *,
    blocks: Sequence[Block] = (),
    symbols: Sequence[SymbolOccurrence] = (),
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
            if _is_context(item, policy):
                relevance, status = "other", "supported"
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
    claims = _with_action_hints(claims, blocks, symbols, encodable_policy_ids)
    gaps = _action_gaps(claims, blocks, (*reviewable_policy_ids, *encodable_policy_ids))
    claims.extend(gaps)
    encodable_policy_ids.extend(claim.claim_id for claim in gaps)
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
