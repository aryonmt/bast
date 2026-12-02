"""Draft explicitly documented ownership restrictions from exact source evidence."""

import re
from collections.abc import Sequence

from bast_agent.domain.blocks import Block
from bast_agent.domain.policy import FactEquals, PolicyClaim, PolicyScope, RolesRequired
from bast_agent.domain.semantic_model import SemanticClaim
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.source_snapshot import rule_body

_ONLY_OWN = re.compile(
    r"(?P<role>[^.،؛:]+?) فقط (?P<resource>[^.،؛:]+?)‌?های خودش را "
    r"(?:می‌بیند|مشاهده می‌کند)\.?"
)


def _literal_ownership(
    claim: SemanticClaim, index: dict[str, str], symbols: Sequence[SymbolOccurrence]
) -> PolicyClaim | None:
    if len(claim.evidence) != 1:
        return None
    evidence = claim.evidence[0]
    text = index.get(evidence.block_id)
    if (
        text is None
        or not evidence.start < evidence.end <= len(text)
        or evidence.evidence_hash != f"sha256:{sha256_hex(text)}"
    ):
        return None
    body = rule_body(text)
    if body != rule_body(text[evidence.start : evidence.end]) or body != rule_body(claim.text):
        return None
    match = _ONLY_OWN.fullmatch(body)
    if match is None:
        return None
    roles = {
        s.local_id
        for s in symbols
        if s.kind == "business_roles" and s.name == match["role"] and s.local_id
    }
    resources = {
        s.local_id
        for s in symbols
        if s.kind == "entities" and s.name == match["resource"].rstrip("‌") and s.local_id
    }
    if len(roles) != 1 or len(resources) != 1:
        return None
    return PolicyClaim(
        claim_id=claim.claim_id,
        revision=claim.revision,
        evidence=claim.evidence,
        scope=PolicyScope(resource_id=next(iter(resources)), action="view"),
        effect="deny",
        predicates=(
            RolesRequired(roles=tuple(roles), mode="any"),
            FactEquals(fact="actor_is_owner", expected=False),
        ),
    )


def encode_explicit_ownership(
    claims: Sequence[SemanticClaim],
    eligible: Sequence[str],
    blocks: Sequence[Block],
    symbols: Sequence[SymbolOccurrence],
) -> tuple[PolicyClaim, ...]:
    """Draft the non-owner restriction of exact, unambiguous ownership statements."""
    identifiers = set(eligible)
    index = {block.id: block.text for block in blocks}
    return tuple(
        proposal
        for claim in claims
        if claim.claim_id in identifiers
        if (proposal := _literal_ownership(claim, index, symbols)) is not None
    )
