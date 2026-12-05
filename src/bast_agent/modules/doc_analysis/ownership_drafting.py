"""Draft literal ownership and public visibility rules from exact source evidence."""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from bast_agent.domain.blocks import Block
from bast_agent.domain.business_model import BusinessField
from bast_agent.domain.policy import FactEquals, PolicyClaim, PolicyScope, RolesRequired
from bast_agent.domain.semantic_model import SemanticClaim
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.policy_canonical import (
    CanonicalVocabulary,
    build_canonical_vocabulary,
    resolve_id,
)
from bast_agent.modules.doc_analysis.source_snapshot import rule_body

_ONLY_OWN = re.compile(
    r"(?P<role>[^.،؛:]+?) فقط (?P<resource>[^.،؛:]+?)‌?های خودش را "
    r"(?:می‌بیند|مشاهده می‌کند)\.?"
)
_NO_SELF_APPROVAL = re.compile(
    r"(?P<subject>[^.،؛:]+?) خودش را (?:تأیید|تایید) نمی[\u200c ]*کند\.?"
)
_PUBLIC_FIELDS = re.compile(
    r"(?P<resource>[^.؛:؟!]+? عمومی) فقط (?P<fields>[^.؛:؟!]+?) را "
    r"(?:نمایش|نشان) می[\u200c ]*دهد\.?"
)
_HIDDEN_PUBLIC_FIELDS = re.compile(
    r"(?P<resource>[^.؛:؟!]+? عمومی) (?P<fields>[^.؛:؟!]+?) را "
    r"(?:نمایش|نشان) نمی[\u200c ]*دهد\.?"
)
_LIST_SEPARATOR = re.compile(r"\s*[,،]\s*|\s+و\s+")
_HIDDEN_FIELD_SEPARATOR = re.compile(r"\s*[,،]\s*|\s+(?:و|یا)\s+")
_END = ".؛؟!"
_NAME_VARIANTS = str.maketrans({"ٔ": None, "\u200c": " "})


def _literal_source(claim: SemanticClaim, index: Mapping[str, str]) -> tuple[str, str] | None:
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
    quoted = rule_body(text[evidence.start : evidence.end])
    if quoted.rstrip(_END) != rule_body(claim.text).rstrip(_END):
        return None
    before, after = text[: evidence.start].rstrip(), text[evidence.end :].lstrip()
    if (before and before[-1] not in _END) or (
        after and text[evidence.end - 1] not in _END and after[0] not in _END
    ):
        return None
    return text, quoted


def _literal_ownership(
    claim: SemanticClaim, index: Mapping[str, str], vocab: CanonicalVocabulary
) -> PolicyClaim | None:
    source = _literal_source(claim, index)
    if source is None or rule_body(source[0]) != source[1]:
        return None
    own_read = _ONLY_OWN.fullmatch(source[1])
    self_approval = _NO_SELF_APPROVAL.fullmatch(source[1])
    if own_read:
        labels = [(own_read["role"], own_read["resource"].rstrip("‌"))]
    elif self_approval:
        words = self_approval["subject"].split()
        labels = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    else:
        return None
    matches = {
        (role, resource)
        for role_label, resource_label in labels
        if (role := resolve_id(role_label, vocab.role_ids, vocab.role_aliases))
        and (resource := resolve_id(resource_label, vocab.entity_ids, vocab.entity_aliases))
    }
    if len(matches) != 1:
        return None
    role, resource = next(iter(matches))
    is_owner = self_approval is not None
    return PolicyClaim(
        claim_id=claim.claim_id,
        revision=claim.revision,
        evidence=claim.evidence,
        scope=PolicyScope(resource_id=resource, action="approve" if is_owner else "view"),
        effect="deny",
        predicates=(
            RolesRequired(roles=(role,), mode="any"),
            FactEquals(fact="actor_is_owner", expected=is_owner),
        ),
    )


def encode_explicit_ownership(
    claims: Sequence[SemanticClaim],
    eligible: Sequence[str],
    blocks: Sequence[Block],
    symbols: Sequence[SymbolOccurrence],
) -> tuple[PolicyClaim, ...]:
    """Draft explicit owner-scoped prohibitions on viewing or self-approval."""
    identifiers = set(eligible)
    index = {block.id: block.text for block in blocks}
    vocab = build_canonical_vocabulary(symbols)
    if not vocab.role_ids or not vocab.entity_ids:
        return ()
    return tuple(
        proposal
        for claim in claims
        if claim.claim_id in identifiers
        if (proposal := _literal_ownership(claim, index, vocab)) is not None
    )


def _name(value: str) -> str:
    return " ".join(value.translate(_NAME_VARIANTS).split())


def _public_field_ids(
    labels: str, resource: str, fields: Mapping[str, BusinessField]
) -> tuple[str, ...] | None:
    identifiers = []
    for label in _LIST_SEPARATOR.split(labels):
        matches = [
            field.local_id
            for field in fields.values()
            if field.entity_ref == resource
            and _name(label) in {_name(name) for name in (field.name, *field.aliases)}
        ]
        if len(matches) != 1 or matches[0] in identifiers:
            return None
        identifiers.append(matches[0])
    return tuple(identifiers)


def _hidden_field(
    raw: str, fields: Mapping[str, BusinessField], entity_aliases: Mapping[str, str]
) -> BusinessField | None:
    label = _name(raw)
    exact = [field for field in fields.values() if _matches_field(label, field)]
    if exact:
        return exact[0] if len(exact) == 1 else None
    qualified = {
        field.local_id: field
        for owner, resource in entity_aliases.items()
        if label.endswith(f" {owner}")
        if (head := label.removesuffix(f" {owner}"))
        for field in fields.values()
        if field.entity_ref == resource and _matches_field(head, field, prefix=True)
    }
    return next(iter(qualified.values())) if len(qualified) == 1 else None


def _matches_field(label: str, field: BusinessField, *, prefix: bool = False) -> bool:
    return any(
        label == name or (prefix and name.startswith(f"{label} "))
        for raw in (field.name, *field.aliases)
        if (name := _name(raw))
    )


def _public_field_scope(
    text: str, vocab: CanonicalVocabulary, fields: Mapping[str, BusinessField]
) -> tuple[PolicyScope, tuple[str, ...], Literal["allow", "deny"], tuple[FactEquals, ...]] | None:
    visible = _PUBLIC_FIELDS.fullmatch(text)
    match = visible or _HIDDEN_PUBLIC_FIELDS.fullmatch(text)
    if match is None or not vocab.entity_ids:
        return None
    response = resolve_id(match["resource"], vocab.entity_ids, vocab.entity_aliases)
    if response is None:
        return None
    resource = response
    predicates: tuple[FactEquals, ...] = (FactEquals(fact="response_is_public", expected=True),)
    if visible:
        ids = _public_field_ids(match["fields"], response, fields)
        if not ids:
            return None
    else:
        labels = _HIDDEN_FIELD_SEPARATOR.split(match["fields"])
        found = [
            field
            for label in labels
            if (field := _hidden_field(label, fields, vocab.entity_aliases)) is not None
        ]
        resources = {field.entity_ref for field in found}
        ids = tuple(dict.fromkeys(field.local_id for field in found))
        if len(found) != len(labels) or len(resources) != 1 or len(ids) != len(found):
            return None
        resource = next(iter(resources))
        predicates += (FactEquals(fact="public_response_resource_id", expected=response),)
    single_field = ids[0] if len(ids) == 1 else None
    return (
        PolicyScope(resource_id=resource, action="read", field_id=single_field),
        () if single_field else ids,
        "allow" if visible else "deny",
        predicates,
    )


def encode_explicit_public_fields(
    claims: Sequence[SemanticClaim],
    eligible: Sequence[str],
    blocks: Sequence[Block],
    symbols: Sequence[SymbolOccurrence],
    *,
    fields: Mapping[str, BusinessField],
) -> tuple[PolicyClaim, ...]:
    """Draft the stated field exposure or restriction for a named public response."""
    identifiers = set(eligible)
    index = {block.id: block.text for block in blocks}
    vocab = build_canonical_vocabulary(symbols)
    proposals = []
    for claim in claims:
        if claim.claim_id not in identifiers or (source := _literal_source(claim, index)) is None:
            continue
        result = _public_field_scope(source[1], vocab, fields)
        if result is None:
            continue
        scope, ids, effect, predicates = result
        proposals.append(
            PolicyClaim(
                claim_id=claim.claim_id,
                revision=claim.revision,
                evidence=claim.evidence,
                scope=scope,
                field_ids=ids,
                effect=effect,
                predicates=predicates,
            )
        )
    return tuple(proposals)
