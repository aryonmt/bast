"""Encode cited document rules provisionally, within the stage 4 request budget."""

import json
import re
from collections import Counter, deque
from collections.abc import Callable, Mapping, Sequence

from pydantic import ValidationError

from src.domain.blocks import Block
from src.domain.claim_review import PolicyDraftAnswer, PolicyDraftBatch, PolicyDraftItem
from src.domain.policy import (
    AnyOf,
    ClosedRoles,
    FactEquals,
    PolicyClaim,
    PolicyScope,
    Predicate,
    QuantityCompare,
    RolesRequired,
)
from src.domain.semantic_model import SemanticClaim, SourceReviewAudit
from src.domain.symbol_inventory import OperationOccurrence, SymbolOccurrence
from src.modules.doc_analysis.policy_canonical import (
    CanonicalVocabulary,
    build_canonical_vocabulary,
    canonical_action,
    canonicalize_draft_item,
    resolve_id,
)
from src.modules.doc_analysis.s4_policy_drafting_prompt import DRAFTING_PROMPT as _PROMPT
from src.modules.doc_analysis.s4_symbol_inventory import symbol_legend
from src.ports.llm_provider import LlmError, LlmOutputInvalidError, LlmProvider, LlmRequest

_MAX_CALLS = 60
_BATCH_SIZE = 10
_MAX_INPUT_BYTES = 28_000


_PUBLIC_DENY = re.compile(r"(?:(?:نقشه|فهرست|گزارش|پاسخ)[\u200cٔ ]*ی?\s+عمومی|عمومی\s+نیست)")
_REVEALS_OWNER = re.compile(r"مالک\s+را\s+مشخص\s+نمی[\u200c ]*کند")
_DYNAMIC_BOUND = re.compile(r"(?:موجودی|سقف|حداکثر|بیشتر\s+از\s+موجودی)")


def _symbol_context(
    symbols: Sequence[SymbolOccurrence],
    operations: Sequence[OperationOccurrence],
    field_entities: Mapping[str, str] | None = None,
) -> dict[str, object]:
    grouped = symbol_legend(symbols, field_entities)
    actions = sorted({op.value for op in operations if op.kind == "action" and op.value})
    context: dict[str, object] = {}
    if grouped:
        context["symbols"] = grouped
    if actions:
        context["operations"] = actions
    return context


def _align_field_scope(
    item: PolicyDraftItem,
    vocab: CanonicalVocabulary,
    *,
    hint: PolicyScope | None,
    field_entities: Mapping[str, str] | None,
) -> tuple[str, str | None, tuple[str, ...]]:
    resource_id, field_id, field_ids = item.resource_id, item.field_id, item.field_ids
    if field_entities and (field_id or field_ids):
        all_fids = (*field_ids, field_id) if field_id else field_ids
        owners = {field_entities[f] for f in all_fids if f in field_entities}
        if len(owners) == 1 and hint is None:
            owner_entity = next(iter(owners))
            if not vocab.entity_ids or owner_entity in vocab.entity_ids:
                resource_id = owner_entity
        elif len(owners) > 1 and field_ids:
            same = tuple(f for f in field_ids if field_entities.get(f) == resource_id)
            field_ids = same or field_ids
    if field_ids and (field_id is None or field_id in field_ids):
        field_id, field_ids = (field_ids[0], ()) if len(field_ids) == 1 else (None, field_ids)
    return resource_id, field_id, field_ids


def _ensure_public_deny_facts(predicates: list[Predicate], text: str) -> list[Predicate]:
    if not _PUBLIC_DENY.search(text):
        return predicates
    updated = [
        p.model_copy(update={"expected": True})
        if isinstance(p, FactEquals) and p.fact == "response_is_public" and p.expected is False
        else p
        for p in predicates
    ]
    has_pub = any(
        isinstance(p, FactEquals)
        and any(k in p.fact.lower() for k in ("public", "anonymous", "audience"))
        for p in updated
    )
    if not has_pub:
        updated.append(FactEquals(fact="response_is_public", expected=True))
    if _REVEALS_OWNER.search(text) and not any(
        isinstance(p, FactEquals) and "owner" in p.fact.lower() for p in updated
    ):
        updated.append(FactEquals(fact="reveals_owner_identity", expected=True))
    return updated


def _has_zero_dynamic_bound(predicates: Sequence[Predicate], text: str) -> bool:
    return bool(_DYNAMIC_BOUND.search(text)) and any(
        isinstance(p, QuantityCompare) and p.operator == "gt" and p.threshold.value == 0.0
        for p in predicates
    )


def _proposal(
    item: PolicyDraftItem,
    claim: SemanticClaim,
    vocab: CanonicalVocabulary,
    *,
    field_entities: Mapping[str, str] | None = None,
) -> PolicyClaim | None:
    effect = item.effect
    if effect == "unresolved" or item.unrepresented:
        return None
    canonical = canonicalize_draft_item(item, vocab)
    if canonical is None:
        return None
    item = canonical
    hint = claim.affected_scope
    if hint is not None and (item.resource_id, item.action) != (hint.resource_id, hint.action):
        return None
    resource_id, field_id, field_ids = _align_field_scope(
        item, vocab, hint=hint, field_entities=field_entities
    )
    predicates: list[Predicate] = [*item.facts, *item.limits]
    if item.alternatives:
        predicates.append(AnyOf(alternatives=item.alternatives))
    has_alt_roles = bool(item.alternatives) and any(
        isinstance(p, RolesRequired) for grp in item.alternatives for p in grp.predicates
    )
    if item.roles and not (effect == "allow_only" and has_alt_roles):
        predicates.append(RolesRequired(roles=item.roles, mode=item.role_mode))
    if effect == "deny":
        predicates = _ensure_public_deny_facts(predicates, claim.text)
    if (effect == "allow" and not predicates) or _has_zero_dynamic_bound(predicates, claim.text):
        return None
    closed_roles = (
        ClosedRoles(universe=item.role_universe, allowed=item.roles)
        if effect == "allow"
        and item.role_universe
        and item.roles
        and set(item.roles).issubset(item.role_universe)
        else None
    )
    scope = PolicyScope(resource_id=resource_id, action=item.action, field_id=field_id)
    return PolicyClaim(
        claim_id=claim.claim_id,
        revision=claim.revision,
        evidence=claim.evidence,
        scope=scope,
        field_ids=field_ids,
        effect=effect,
        predicates=tuple(predicates),
        closed_roles=closed_roles,
    )


def _request_batch(
    provider: LlmProvider,
    claims: dict[str, SemanticClaim],
    payload: str,
    vocab: CanonicalVocabulary,
    *,
    field_entities: Mapping[str, str] | None = None,
) -> PolicyDraftBatch:
    req = LlmRequest(
        system_prompt=_PROMPT,
        user_prompt=payload,
        response_schema=PolicyDraftAnswer,
        purpose="encode_document_policies",
    )
    try:
        response = provider.generate_structured(req)
    except LlmOutputInvalidError:
        return PolicyDraftBatch(claim_ids=tuple(claims), outcome="invalid_answer")
    except LlmError:
        return PolicyDraftBatch(claim_ids=tuple(claims), outcome="provider_error")
    counts = Counter(item.claim_id for item in response.parsed.items)
    proposals = []
    unresolved_scopes = {}
    for item in response.parsed.items:
        claim = claims.get(item.claim_id)
        if claim is None or counts[item.claim_id] != 1:
            continue
        try:
            proposal = _proposal(item, claim, vocab, field_entities=field_entities)
        except ValidationError:
            proposal = None
        if proposal is not None:
            proposals.append(proposal)
        elif claim.affected_scope is not None:
            unresolved_scopes[item.claim_id] = claim.affected_scope
        elif (
            vocab.entity_ids
            and (resource := resolve_id(item.resource_id, vocab.entity_ids, vocab.entity_aliases))
            and (action := canonical_action(item.action))
        ):
            unresolved_scopes[item.claim_id] = PolicyScope(resource_id=resource, action=action)
    unrep = {
        i.claim_id: i.unrepresented
        for i in response.parsed.items
        if i.claim_id in claims and counts[i.claim_id] == 1 and i.unrepresented
    }
    done = not response.dropped and len(proposals) == len(claims)
    return PolicyDraftBatch(
        claim_ids=tuple(claims),
        outcome="answered" if done else "partial",
        proposals=tuple(proposals),
        model=response.model,
        dropped_items=len(response.dropped),
        unrepresented=unrep,
        unresolved_scopes=unresolved_scopes,
    )


def _table_context(claim: SemanticClaim, block_by_id: dict[str, Block]) -> list[dict[str, object]]:
    seen: set[str] = set()
    contexts: list[dict[str, object]] = []
    for ref in claim.evidence:
        if ref.block_id in seen:
            continue
        seen.add(ref.block_id)
        block = block_by_id.get(ref.block_id)
        if block is not None and block.table_context is not None:
            cells = [c.model_dump(mode="json") for c in block.table_context.cells]
            hdr = block.table_context.header_texts
            contexts.append({"table_headers": hdr, "table_cells": cells})
    return contexts


def _draft_batches(
    source: SourceReviewAudit,
    blocks: Sequence[Block],
    exclude: frozenset[str],
    dump: Callable[[list[dict[str, object]]], str],
    *,
    extra_ids: frozenset[str],
) -> tuple[deque[tuple[dict[str, SemanticClaim], list[dict[str, object]]]], tuple[str, ...]]:
    identifiers = (set(source.encodable_policy_ids) | set(extra_ids)) - exclude
    block_by_id = {block.id: block for block in blocks}
    index = {block.id: block.text for block in blocks}
    prompt_bytes = len(_PROMPT.encode("utf-8"))

    def _fits(rows: list[dict[str, object]]) -> bool:
        return len(dump(rows).encode("utf-8")) + prompt_bytes <= _MAX_INPUT_BYTES

    queued: deque[tuple[dict[str, SemanticClaim], list[dict[str, object]]]] = deque()
    oversize: list[str] = []
    claims: dict[str, SemanticClaim] = {}
    rows: list[dict[str, object]] = []
    for claim in source.source_snapshot.claims:
        if claim.claim_id not in identifiers:
            continue
        row: dict[str, object] = {
            "claim_id": claim.claim_id,
            "assertion": claim.text,
            "excerpts": [index[ref.block_id][ref.start : ref.end] for ref in claim.evidence],
        }
        if claim.affected_scope:
            row["operation"] = claim.affected_scope.model_dump(mode="json", exclude_none=True)
        table_contexts = _table_context(claim, block_by_id)
        if len(table_contexts) == 1:
            row["table_headers"] = table_contexts[0]["table_headers"]
            row["table_cells"] = table_contexts[0]["table_cells"]
        elif table_contexts:
            row["table_contexts"] = table_contexts
        if not _fits([row]):
            oversize.append(claim.claim_id)
            continue
        if len(rows) == _BATCH_SIZE or not _fits([*rows, row]):
            queued.append((claims, rows))
            claims, rows = {}, []
        claims[claim.claim_id] = claim
        rows.append(row)
    if claims:
        queued.append((claims, rows))
    return queued, tuple(oversize)


def encode_policy_drafts(  # noqa: PLR0913 - explicit stage inputs, controls and frozen vocabulary
    source: SourceReviewAudit,
    blocks: Sequence[Block],
    provider: LlmProvider,
    *,
    cancelled: Callable[[], bool] | None = None,
    exclude: frozenset[str] = frozenset(),
    extra_ids: frozenset[str] = frozenset(),
    vocabulary: tuple[Sequence[SymbolOccurrence], Sequence[OperationOccurrence]] = ((), ()),
    field_entities: Mapping[str, str] | None = None,
) -> tuple[PolicyDraftBatch, ...]:
    """Attempt bounded requests for eligible textual permission rules."""
    context = _symbol_context(*vocabulary, field_entities=field_entities)
    vocab = build_canonical_vocabulary(vocabulary[0])

    def _dump(rows: list[dict[str, object]]) -> str:
        return json.dumps({**context, "claims": rows}, ensure_ascii=False)

    queued, oversize = _draft_batches(source, blocks, exclude, _dump, extra_ids=extra_ids)
    batches: list[PolicyDraftBatch] = []
    retried: set[str] = set()
    calls = 0
    while queued and calls < _MAX_CALLS and not (cancelled and cancelled()):
        batch_claims, batch_rows = queued.popleft()
        calls += 1
        result = _request_batch(
            provider, batch_claims, _dump(batch_rows), vocab, field_entities=field_entities
        )
        if (
            result.outcome in {"invalid_answer", "provider_error"}
            and len(batch_rows) > 1
            and calls < _MAX_CALLS
        ):
            mid = len(batch_rows) // 2
            for part in (batch_rows[mid:], batch_rows[:mid]):
                ids = [str(row["claim_id"]) for row in part]
                queued.appendleft(({claim_id: batch_claims[claim_id] for claim_id in ids}, part))
            continue
        batches.append(result)
        if result.outcome == "partial" and calls < _MAX_CALLS:
            done_ids = (
                {p.claim_id for p in result.proposals}
                | result.unrepresented.keys()
                | result.unresolved_scopes.keys()
            )
            skipped = [
                row
                for row in batch_rows
                if (cid := str(row["claim_id"])) not in done_ids and cid not in retried
            ]
            if skipped:
                s_ids = [str(row["claim_id"]) for row in skipped]
                retried.update(s_ids)
                queued.append(({cid: batch_claims[cid] for cid in s_ids}, skipped))
    unsent = (*oversize, *(cid for claims, _ in queued for cid in claims))
    if unsent:
        batches.append(PolicyDraftBatch(claim_ids=unsent, outcome="not_sent"))
    return tuple(batches)


def apply_policy_drafts(
    source: SourceReviewAudit,
    batches: Sequence[PolicyDraftBatch],
    *,
    reencode_ids: frozenset[str] = frozenset(),
    symbols: Sequence[SymbolOccurrence] = (),
) -> tuple[SemanticClaim, ...]:
    """Attach canonical drafts and clear rejected non-canonical inline drafts."""
    encoded = set(source.encodable_policy_ids) | set(reencode_ids)
    proposals = {p.claim_id: p for batch in batches for p in batch.proposals}
    scopes = {key: scope for batch in batches for key, scope in batch.unresolved_scopes.items()}
    entities = {item.local_id or item.candidate_id for item in symbols if item.kind == "entities"}

    def _update(claim: SemanticClaim) -> SemanticClaim:
        cid = claim.claim_id
        prop = proposals.get(cid)
        if (
            cid in encoded
            and prop is not None
            and (claim.policy is None or cid in reencode_ids)
            and prop.revision == claim.revision
            and prop.evidence == claim.evidence
        ):
            return claim.model_copy(update={"policy": prop, "encoding_status": "structured"})
        if cid in reencode_ids:
            scope = scopes.get(cid, claim.affected_scope)
            original = claim.policy.scope if claim.policy else None
            if (
                scope is None
                and original is not None
                and original.resource_id in entities
                and (action := canonical_action(original.action))
            ):
                scope = PolicyScope(resource_id=original.resource_id, action=action)
            return claim.model_copy(
                update={
                    "policy": None,
                    "encoding_status": "unresolved",
                    "semantic_status": "provisional",
                    "affected_scope": scope,
                }
            )
        if cid in encoded and cid in scopes:
            return claim.model_copy(update={"affected_scope": scopes[cid]})
        return claim

    return tuple(_update(claim) for claim in source.source_snapshot.claims)
