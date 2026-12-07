"""Compile reviewed semantic assertions into a conservative policy projection."""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import ValidationError

from src.domain.blocks import Block
from src.domain.business_model import BusinessField
from src.domain.policy import (
    AnyOf,
    FactEquals,
    PolicyClaim,
    PolicyProjection,
    PolicyScope,
    PolicyUncertainty,
    Predicate,
    ProjectionDisposition,
    RolesRequired,
)
from src.domain.semantic_model import SemanticClaim, SemanticSnapshot
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.policy_canonical import canonical_action
from src.modules.doc_analysis.policy_deduplication import (
    claim_key,
    superseded_table_grants,
)
from src.modules.doc_analysis.source_snapshot import rule_body

_NECESSARY_ONLY = re.compile(r"فقط\s+[^.!؟؛]+\s+قابل\s+[^.!؟؛]+(?:\s+(?:است|هستند)|اند|ند)\.?")
_NECESSARY_ONLY_RISK = "necessary_condition_as_grant"
_ONLY_WORD = re.compile(r"(?<!\w)فقط(?!\w)")
_OWNER_ALTERNATIVE = re.compile(
    r"(?:فقط\s+برای\s+(?:خود\s+مالک|مالک\s+همان\s+\S+)|به\s+مالکیت\s+همان\s+\S+)"
    r"\s+(?:و|یا)\s+"
)
_SELF_OWNER_ACCESS = re.compile(
    r"[^.!؟؛،]+ فقط برای خود مالک (?:و|یا) "
    r"(?:(?!\b(?:و|یا|اگر|به[\u200c ]*جز|مگر)\b)[^.!؟؛،])+ مجاز است\.?"
)
_MULTI_FIELD_PREFIX = re.compile(r"\s(?:و|یا)\s")
_APPROVAL_PREREQUISITE = re.compile(
    r"فقط\s+[^.!؟؛]+\s+(ارسال[\s‌]+شده)\s+قابل\s+تأیید\s+(?:است|هستند)\.?"
)
_PUBLIC_ACCESS = re.compile(r"(?:عمومی|همه\s+کاربران|بدون\s+احراز\s+هویت|\bpublic\b)", re.I)
_OWNER_SCOPE = re.compile(
    r"(?:خودش|حساب\s+خود|(?<!\w)مالک(?:یت)?\s+همان\b|(?<!\w)همان\s+مالک\b|"
    r"فقط\s+مالک\s+(?!(?:و|یا|می|مجاز|حق)\b)\w+|"
    r"صاحب\s+(?:وام|پرونده|مدرک|حساب))"
)
_BRANCH_SCOPE = re.compile(
    r"(?:شعبه[\u200cٔ ]*ی?\s*خودش(?:ان)?|همان\s+شعبه|در\s+شعبه[\u200cٔ ]*ی?\s*خود)"
)
_ALL_BRANCHES = re.compile(r"همه[\u200cٔ ]*ی?\s+شعبه")
_ACTOR_SCOPED_DENY = re.compile(r"(?:توسط\s+خود|خودش|خود\s+کاربر|همکار)")
_PUBLIC_CONTEXT = re.compile(r"(?:عمومی|بدون\s+احراز\s+هویت|\bpublic\b)", re.I)
_OWNER_DISCLOSURE = re.compile(
    r"شناسه[ٔ\u200c ]+[^.!؟؛،]+ در پاسخ عمومی[،,]? (?:هویت )?مالک را "
    r"(?:مشخص|آشکار) نمی[\u200c ]*کند\.?"
)
_PUBLIC_LIST_DENIAL = re.compile(
    r"[^.!؟؛]+\s(?:با\s+وضعیت)\s+`(?P<state>[a-zA-Z0-9_][a-zA-Z0-9_-]*)`"
    r"\s+(?:در|برای)\s+فهرست\s+عمومی\s+نمایش\s+داده\s+نمی[\u200c ]*شود\.?"
)
_DRAFT_OBJECT = re.compile(
    r"\bپیش[\u200c ]*نویس(?:[\u200c ]*های)?(?:\s+(?:خودش(?:ان)?|همکار(?:ان)?))?"
    r"\s+(?:را|دسترسی)\b"
)
_DRAFT_ACTIONS = frozenset({"read", "update", "submit", "delete"})
_FIELD_VARIANTS = str.maketrans({"\u200c": " ", "ٔ": None, "ي": "ی", "ك": "ک"})
_ACTOR_RELATIONS = ("owner", "self", "own", "creator", "author")


def field_inventory(raw: object) -> dict[str, BusinessField]:
    """Keep the uniquely identified and valid fields of the frozen business model."""
    fields: dict[str, BusinessField] = {}
    duplicates: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            try:
                field = BusinessField.model_validate(item)
            except ValidationError:
                continue
            if field.local_id in fields:
                duplicates.add(field.local_id)
            fields[field.local_id] = field
    return {key: value for key, value in fields.items() if key not in duplicates}


def _can_compile(claim: SemanticClaim) -> bool:
    policy = claim.policy
    return bool(
        claim.semantic_status in {"supported", "provisional"}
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


def _has_fact_keyword(predicates: Sequence[object], keywords: tuple[str, ...]) -> bool:
    for pred in predicates:
        if isinstance(pred, FactEquals) and any(k in pred.fact.lower() for k in keywords):
            return True
        if isinstance(pred, AnyOf) and any(
            _has_fact_keyword(grp.predicates, keywords) for grp in pred.alternatives
        ):
            return True
    return False


def _has_draft_state(predicates: Sequence[Predicate]) -> bool:
    return any(
        (
            isinstance(p, FactEquals)
            and p.fact in {"state", "status", "source_state"}
            and p.expected in {"draft", "پیش‌نویس", "پیش نویس"}
        )
        or (
            isinstance(p, AnyOf)
            and all(_has_draft_state(group.predicates) for group in p.alternatives)
        )
        for p in predicates
    )


def _field_matches_name(name: str, field: BusinessField) -> bool:
    norm = " ".join(name.translate(_FIELD_VARIANTS).split())
    for label in (field.name, *field.aliases):
        lbl = " ".join(label.translate(_FIELD_VARIANTS).split())
        if norm == lbl or norm.startswith(f"{lbl} ") or lbl.startswith(f"{norm} "):
            return True
    return False


def _grant_projection(
    policy: PolicyClaim | None,
    sources: Mapping[str, tuple[str, str]],
    fields: Mapping[str, BusinessField] | None,
    claim_text: str = "",
) -> tuple[PolicyClaim | None, str | None]:
    if policy is None:
        return None, None
    scope_risk = (
        "unverified_operation"
        if canonical_action(policy.scope.action) is None
        else "unverified_field_scope"
        if _has_unverified_fields(policy, fields)
        else None
    )
    if scope_risk:
        return policy, scope_risk
    texts = [
        rule_body(source[0][ref.start : ref.end])
        for ref in policy.evidence
        if (source := sources.get(ref.block_id)) is not None
        and ref.evidence_hash == source[1]
        and ref.end <= len(source[0])
    ]
    if (
        canonical_action(policy.scope.action) in _DRAFT_ACTIONS
        and any(_DRAFT_OBJECT.search(text) for text in texts)
        and not _has_draft_state(policy.predicates)
    ):
        return policy, "draft_state_unrepresented"
    if policy.effect == "deny":
        return _check_deny(policy, texts)
    if policy.effect in {"allow", "allow_only"}:
        return _check_grant(policy, texts, fields or {}, claim_text)
    return policy, None


def _check_deny(policy: PolicyClaim, texts: Sequence[str]) -> tuple[PolicyClaim, str | None]:
    if any(_OWNER_DISCLOSURE.fullmatch(text) for text in texts):
        public = FactEquals(fact="response_is_public", expected=True)
        revealing = FactEquals(fact="reveals_owner_identity", expected=True)
        if (
            len(texts) == 1
            and len(policy.evidence) == 1
            and canonical_action(policy.scope.action) == "read"
            and policy.scope.field_id is not None
            and not policy.field_ids
            and policy.closed_roles is None
            and policy.predicates in {(public,), (public, revealing), (revealing, public)}
        ):
            return policy.model_copy(update={"predicates": (public, revealing)}), None
        return policy, "owner_disclosure_scope_unrepresented"
    actor_missing = any(
        _ACTOR_SCOPED_DENY.search(text) for text in texts
    ) and not _has_fact_keyword(policy.predicates, _ACTOR_RELATIONS)
    public_missing = any(_PUBLIC_CONTEXT.search(text) for text in texts) and not (
        _has_fact_keyword(policy.predicates, ("public", "anonymous", "audience"))
    )
    scoped = _public_listing_deny(policy, texts) if public_missing and not actor_missing else None
    suspicious = actor_missing or (public_missing and scoped is None)
    return scoped or policy, "unconditional_deny_unverified" if suspicious else None


def _public_listing_deny(policy: PolicyClaim, texts: Sequence[str]) -> PolicyClaim | None:
    literal = _PUBLIC_LIST_DENIAL.fullmatch(texts[0]) if len(texts) == 1 else None
    if (
        literal is None
        or len(policy.evidence) != 1
        or canonical_action(policy.scope.action) not in {"read", "list"}
        or policy.scope.field_id is not None
        or policy.field_ids
        or policy.closed_roles is not None
        or len(policy.predicates) != 1
    ):
        return None
    state = policy.predicates[0]
    if (
        not isinstance(state, FactEquals)
        or state.fact not in {"state", "status"}
        or state.expected != literal["state"]
    ):
        return None
    return policy.model_copy(
        update={
            "scope": policy.scope.model_copy(update={"action": "list"}),
            "predicates": (state, FactEquals(fact="response_is_public", expected=True)),
        }
    )


def _has_unverified_fields(policy: PolicyClaim, fields: Mapping[str, BusinessField] | None) -> bool:
    if fields is None:
        return False
    fields_in_scope = (
        (*policy.field_ids, policy.scope.field_id) if policy.scope.field_id else policy.field_ids
    )
    if not fields:
        return bool(fields_in_scope)
    return any(
        field_id not in fields or fields[field_id].entity_ref != policy.scope.resource_id
        for field_id in fields_in_scope
    )


def _check_grant(
    policy: PolicyClaim, texts: Sequence[str], fields: Mapping[str, BusinessField], claim_text: str
) -> tuple[PolicyClaim, str | None]:
    if _has_multi_role_owner_and(policy):
        return policy, "ownership_alternative_unrepresented"
    for text in texts:
        if (
            canonical_action(policy.scope.action) == "read"
            and not (policy.scope.field_id or policy.field_ids)
            and re.search(r"\bوضعیت\s+عمومی\b", text)
        ):
            return policy, "public_status_scope_unrepresented"
        separate_owner = (
            canonical_action(policy.scope.action) == "read"
            and _SELF_OWNER_ACCESS.fullmatch(text) is not None
        )
        owner_branch_missing = separate_owner and not _has_exact_owner_branches(policy)
        if separate_owner and not owner_branch_missing:
            policy = policy.model_copy(update={"effect": "allow_only"})
        if _is_exclusive_field_grant(policy, text):
            policy = policy.model_copy(update={"effect": "allow_only"})
        if policy.effect == "allow":
            risk = _allow_risk(policy, text, claim_text)
            if risk == "necessary_condition_as_grant" and _legacy_approval_prerequisite(
                policy, text
            ):
                return policy.model_copy(update={"effect": "require"}), None
            if risk:
                return policy, risk
        if (
            owner_branch_missing
            or _missing_allow_only_owner(policy, text)
            or _unrepresented_owner_alternative(policy, text, fields)
        ):
            return policy, "ownership_alternative_unrepresented"
    return policy, None


def _is_exclusive_field_grant(policy: PolicyClaim, text: str) -> bool:
    """Tell whether a field grant says "only" (exclusive) rather than naming a precondition."""
    return (
        policy.effect == "allow"
        and bool(policy.field_ids)
        and policy.closed_roles is None
        and any(isinstance(pred, AnyOf) for pred in policy.predicates)
        and _ONLY_WORD.search(text) is not None
        and _NECESSARY_ONLY.fullmatch(text) is None
    )


def _missing_allow_only_owner(policy: PolicyClaim, text: str) -> bool:
    return (
        policy.effect == "allow_only"
        and bool(
            _OWNER_ALTERNATIVE.search(text) or _OWNER_SCOPE.search(_BRANCH_SCOPE.sub("", text))
        )
        and not _has_fact_keyword(policy.predicates, _ACTOR_RELATIONS)
    )


def _has_exact_owner_branches(policy: PolicyClaim) -> bool:
    if len(policy.predicates) != 1 or policy.closed_roles is not None:
        return False
    alternatives = policy.predicates[0]
    if not isinstance(alternatives, AnyOf):
        return False
    groups = sorted(
        (group.predicates for group in alternatives.alternatives),
        key=len,
    )
    match groups:
        case [(RolesRequired() as independent,), (first, second)]:
            owner, fact = (first, second) if isinstance(first, RolesRequired) else (second, first)
            return (
                isinstance(owner, RolesRequired)
                and len(independent.roles) == len(owner.roles) == 1
                and independent.roles != owner.roles
                and isinstance(fact, FactEquals)
                and fact.fact == "actor_is_owner"
                and fact.expected is True
            )
        case _:
            return False


def _allow_risk(policy: PolicyClaim, text: str, claim_text: str) -> str | None:
    if not (policy.predicates or policy.closed_roles or _PUBLIC_ACCESS.search(text)):
        return "unconditional_allow_unverified"
    if canonical_action(policy.scope.action) == "create":
        return _NECESSARY_ONLY_RISK if _NECESSARY_ONLY.fullmatch(text) else None
    if (
        _BRANCH_SCOPE.search(text)
        and not _ALL_BRANCHES.search(claim_text)
        and not _has_fact_keyword(policy.predicates, ("branch",))
    ) or (
        _OWNER_SCOPE.search(_BRANCH_SCOPE.sub("", text))
        and not _has_fact_keyword(policy.predicates, _ACTOR_RELATIONS)
    ):
        return "ownership_or_branch_scope_unrepresented"
    return _NECESSARY_ONLY_RISK if _NECESSARY_ONLY.fullmatch(text) else None


def _unrepresented_owner_alternative(
    policy: PolicyClaim, text: str, fields: Mapping[str, BusinessField]
) -> bool:
    owner_clause = _OWNER_ALTERNATIVE.search(text)
    if owner_clause is None:
        return False
    if policy.effect == "allow":
        return True
    parts = _MULTI_FIELD_PREFIX.split(text[: owner_clause.start()].strip())
    entity_fields = [f for f in fields.values() if f.entity_ref == policy.scope.resource_id]
    has_field_scope = policy.scope.field_id is not None or bool(policy.field_ids)
    if not has_field_scope and _covers_field_list(parts, entity_fields):
        return False
    return (
        len(parts) > 1
        and (
            has_field_scope or any(_field_matches_name(p, f) for p in parts for f in entity_fields)
        )
        and not _covers_fields(policy, parts, fields)
    )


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


def _canonical_scope(claim: SemanticClaim, policy: PolicyClaim | None) -> PolicyScope | None:
    scope = claim.affected_scope
    if policy is not None and policy.claim_id == claim.claim_id:
        scope = policy.scope
    if scope is None:
        return None
    action = canonical_action(scope.action)
    return scope.model_copy(update={"action": action}) if action else None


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
    claims: dict[tuple[object, ...], PolicyClaim] = {}
    dispositions: list[ProjectionDisposition] = []
    uncertainties: list[PolicyUncertainty] = []
    sources = {
        block.id: (block.text, f"sha256:{sha256_hex(block.text)}") for block in source_blocks
    }
    for claim in sorted(snapshot.claims, key=lambda item: item.claim_id):
        disposition: Literal["compiled", "not_applicable", "unsupported", "unresolved"]
        policy, risk = _grant_projection(claim.policy, sources, field_inventory, claim.text)
        scope = _canonical_scope(claim, policy)
        if _can_compile(claim) and policy is not None and risk is None and scope is not None:
            policy = policy.model_copy(update={"scope": scope})
            key = claim_key(policy)
            previous = claims.get(key)
            if previous is not None:
                evidence = tuple(dict.fromkeys((*previous.evidence, *policy.evidence)))
                policy = previous.model_copy(update={"evidence": evidence})
            claims[key] = policy
            disposition = "compiled"
        elif claim.semantic_status == "unsupported":
            disposition = "unsupported"
        elif claim.semantic_status == "supported" and claim.relevance == "other":
            disposition = "not_applicable"
        else:
            disposition = "unresolved"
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
    superseded = superseded_table_grants(tuple(claims.values()), source_blocks)
    return PolicyProjection(
        snapshot_id=snapshot.snapshot_id,
        claims=tuple(policy for policy in claims.values() if policy.claim_id not in superseded),
        uncertainties=tuple(uncertainties),
        dispositions=tuple(
            item.model_copy(update={"disposition": "not_applicable"})
            if item.claim_id in superseded
            else item
            for item in dispositions
        ),
        global_incomplete=not source_complete or any(item.scope is None for item in uncertainties),
    )
