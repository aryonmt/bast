"""Deterministic evidence sanitization, schema alignment and path-aware GET inference."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.domain.scenarios import (
        EvidenceType,
        RequiredEvidence,
        ScenarioDraft,
        SecurityScenario,
    )
    from src.modules.scenario_gen.scenario_binding import BindingIndex

_VERSION_SEG_RE = re.compile(r"^v\d+$")
_SKIP_PATH_SEGS: frozenset[str] = frozenset({"api", "admin"})
_INTERNAL_FIELD_ID_RE = re.compile(r"^s\d+_p\d+(?:_r\d+)?_field_\d+$")
_VAGUE_EXPECTED_VALUES: frozenset[str] = frozenset(
    {"modified", "changed", "updated", "created", "deleted", "any", "exists", "true"}
)
_VAGUE_EXPECTED_PREFIXES: tuple[str, ...] = (
    "modified_by_",
    "changed_by_",
    "updated_by_",
    "victim_",
    "attacker_",
)
_DESCRIPTIVE_EXPECTED_RE = re.compile(r"[؀-ۿ].*\s|\s.*[؀-ۿ]")
_STRING_FIELDS: frozenset[str] = frozenset({"status", "state"})
_TERMINAL_STATES: frozenset[str] = frozenset({"closed", "rejected", "cancelled", "canceled"})
_BASELINE_EVIDENCE_TYPES: frozenset[str] = frozenset({"state_is", "field_changed", "counter_gt"})
_SENSITIVE_MARKER_FIELDS: frozenset[str] = frozenset(
    {
        "national_id",
        "ssn",
        "iban",
        "bank_account",
        "phone",
        "mobile",
        "email",
        "salary",
        "credit_score",
        "password",
        "token",
        "secret",
        "address",
        "tax_id",
        "card_number",
    }
)


def coerce_cd_evidence(draft: ScenarioDraft) -> RequiredEvidence:
    """Coerce Category C/D marker evidence into state/field/counter checks."""
    ev = draft.required_evidence
    if ev.evidence_type != "body_has_marker":
        return ev
    if draft.category == "C":
        return ev.model_copy(update={"evidence_type": "state_is"})
    if draft.category == "D":
        new_type: EvidenceType = (
            "counter_gt" if draft.sub_check == "repeat_sensitive_op" else "field_changed"
        )
        return ev.model_copy(update={"evidence_type": new_type})
    return ev


def _path_segments(path: str) -> tuple[str, ...]:
    segs: list[str] = []
    for raw in path.strip("/").split("/"):
        seg = raw.strip().lower()
        if not seg or seg in _SKIP_PATH_SEGS or _VERSION_SEG_RE.match(seg):
            continue
        if seg.startswith("{") and seg.endswith("}"):
            continue
        segs.append(seg)
    return tuple(segs)


def _common_prefix_len(first: tuple[str, ...], second: tuple[str, ...]) -> int:
    count = 0
    for left, right in zip(first, second, strict=False):
        if left != right:
            break
        count += 1
    return count


def _score_get_candidate(
    primary_segs: tuple[str, ...],
    cand_segs: tuple[str, ...],
    oid: str,
    *,
    param_match: bool,
) -> tuple[int, int, int, int] | None:
    prefix = _common_prefix_len(primary_segs, cand_segs)
    if prefix > 0:
        return (prefix, int(param_match), 0, -len(cand_segs))
    if primary_segs[-1] == "me" and cand_segs and cand_segs[-1] == "me":
        self_bonus = int("auth" in cand_segs or "user" in oid.lower())
        return (1, int(param_match), self_bonus, -len(cand_segs))
    return None


def _best_get_by_path(primary_op: str, index: BindingIndex) -> str | None:
    primary_path = index.op_paths.get(primary_op)
    if not primary_path:
        return None
    if index.op_methods.get(primary_op) == "GET":
        return primary_op
    primary_segs = _path_segments(primary_path)
    if not primary_segs:
        return None
    primary_has_param = "{" in primary_path
    best_op: str | None = None
    best_score: tuple[int, int, int, int] | None = None
    for oid, path in index.op_paths.items():
        if index.op_methods.get(oid) != "GET":
            continue
        score = _score_get_candidate(
            primary_segs,
            _path_segments(path),
            oid,
            param_match=("{" in path) == primary_has_param,
        )
        if score is not None and (best_score is None or score > best_score):
            best_score = score
            best_op = oid
    return best_op


def _pick_resource_get(ops: list[str], index: BindingIndex, *, prefer_item: bool) -> str | None:
    gets = [oid for oid in ops if index.op_methods.get(oid) == "GET"]
    if not gets:
        return None
    if prefer_item:
        item = next((oid for oid in gets if "{" in index.op_paths.get(oid, "")), None)
        if item:
            return item
    return gets[0]


def _resource_gets(draft: ScenarioDraft, index: BindingIndex) -> list[str]:
    """GET operations mapped to the scenario's target resource, in mapping order."""
    found: list[str] = []
    for (resource_id, _action), ops in index.ops_by_key.items():
        if resource_id != draft.target_resource:
            continue
        found.extend(o for o in ops if index.op_methods.get(o) == "GET" and o not in found)
    return found


def infer_baseline_read_op(
    draft: ScenarioDraft, index: BindingIndex, *, primary_op: str | None = None
) -> str | None:
    """Infer a GET operation_id to read baseline state/count before running an attack."""
    prefer_item = draft.required_evidence.evidence_type in {"state_is", "field_changed"}
    resource_gets = _resource_gets(draft, index)
    if resource_gets:
        return _pick_resource_get(resource_gets, index, prefer_item=prefer_item)
    if primary_op:
        by_path = _best_get_by_path(primary_op, index)
        if by_path:
            return by_path
    for action in ("read", "list"):
        picked = _pick_resource_get(
            index.ops_by_key.get((draft.target_resource, action), []),
            index,
            prefer_item=prefer_item,
        )
        if picked:
            return picked
    return None


def _is_unrelated_baseline(
    baseline_op: str,
    primary_op: str | None,
    bind_index: BindingIndex,
    resource_gets: list[str],
) -> bool:
    if resource_gets and baseline_op not in resource_gets:
        return True
    if not primary_op:
        return False
    p_path = bind_index.op_paths.get(primary_op)
    b_path = bind_index.op_paths.get(baseline_op)
    if not p_path or not b_path:
        return False
    p_segs, b_segs = _path_segments(p_path), _path_segments(b_path)
    if p_segs and b_segs and p_segs[-1] == "me" and b_segs[-1] == "me":
        return False
    return _common_prefix_len(p_segs, b_segs) == 0


def _is_vague_expected(value: str) -> bool:
    low = value.strip().lower()
    return low in _VAGUE_EXPECTED_VALUES or low.startswith(_VAGUE_EXPECTED_PREFIXES)


def _unique_suffix_match(field_path: str, schema_fields: set[str]) -> str:
    fwd = [f for f in schema_fields if f.endswith(f"_{field_path}")]
    if len(fwd) == 1:
        return fwd[0]
    rev = [f for f in schema_fields if field_path.endswith(f"_{f}")]
    return rev[0] if len(rev) == 1 else field_path


def _align_field_to_schema(field_path: str, ops: tuple[str, ...], bind_index: BindingIndex) -> str:
    schema_fields: set[str] = set()
    for oid in ops:
        schema_fields |= bind_index.op_response_fields.get(oid, frozenset())
    if not schema_fields or field_path in schema_fields or "." in field_path:
        return field_path
    return _unique_suffix_match(field_path, schema_fields)


def _clean_field_and_expected(
    draft: ScenarioDraft,
    evidence: RequiredEvidence,
    bind_index: BindingIndex | None,
) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    if evidence.expected_value and _DESCRIPTIVE_EXPECTED_RE.search(evidence.expected_value.strip()):
        updates["expected_value"] = None  # a sentence cannot be compared with a response value
    if evidence.field_path and _INTERNAL_FIELD_ID_RE.match(evidence.field_path.strip()):
        fid = evidence.field_path.strip()
        updates["field_path"] = bind_index.field_id_map.get(fid) if bind_index else None
    if (
        evidence.evidence_type == "field_changed"
        and evidence.expected_value
        and _is_vague_expected(evidence.expected_value)
    ):
        updates["expected_value"] = None
    if (
        draft.sub_check == "post_reject_cancel_action"
        and evidence.evidence_type == "state_is"
        and evidence.expected_value
        and evidence.expected_value.strip().lower() in _TERMINAL_STATES
    ):
        updates["evidence_type"] = "field_changed"
        updates["expected_value"] = None
    if (
        evidence.evidence_type == "counter_gt"
        and evidence.field_path
        and evidence.field_path.strip().lower() in _STRING_FIELDS
    ):
        updates["field_path"] = None
    return updates


def _resolve_baseline_op(
    draft: ScenarioDraft,
    evidence: RequiredEvidence,
    bind_index: BindingIndex,
    *,
    ev_type: str,
    primary_op: str | None,
) -> tuple[str | None, bool]:
    br = evidence.baseline_read_op
    changed = False
    if br and (
        bind_index.op_methods.get(br) != "GET"
        or _is_unrelated_baseline(br, primary_op, bind_index, _resource_gets(draft, bind_index))
    ):
        br = None
        changed = True
    if br is None and ev_type in _BASELINE_EVIDENCE_TYPES:
        inferred = infer_baseline_read_op(draft, bind_index, primary_op=primary_op)
        if inferred:
            return inferred, True
    return br, changed


def sanitize_evidence(
    draft: ScenarioDraft,
    evidence: RequiredEvidence,
    bind_index: BindingIndex | None,
    *,
    primary_op: str | None = None,
) -> RequiredEvidence:
    """Enforce GET-only path-matched baseline_read_op, schema alignment and oracle hygiene."""
    updates = _clean_field_and_expected(draft, evidence, bind_index)
    if not bind_index:
        return evidence.model_copy(update=updates) if updates else evidence
    ev_type = str(updates.get("evidence_type", evidence.evidence_type))
    br, br_changed = _resolve_baseline_op(
        draft, evidence, bind_index, ev_type=ev_type, primary_op=primary_op
    )
    if br_changed:
        updates["baseline_read_op"] = br
    cur_fp = updates.get("field_path", evidence.field_path)
    if isinstance(cur_fp, str) and cur_fp:
        aligned = _align_field_to_schema(
            cur_fp.strip(), tuple(o for o in (br, primary_op) if o), bind_index
        )
        if aligned != cur_fp:
            updates["field_path"] = aligned
    return evidence.model_copy(update=updates) if updates else evidence


def field_missing_from_operation(scenario: SecurityScenario, bind_index: BindingIndex) -> bool:
    """Tell whether a sensitive body-marker field is absent from flat bound responses.

    Only typed flat responses are judged: operations without declared fields, wrapped list
    responses (containing ``items``), dotted paths, or generic markers are not contradicted.
    """
    evidence, binding = scenario.required_evidence, scenario.api_binding
    field_path = (evidence.field_path or "").strip()
    if (
        evidence.evidence_type != "body_has_marker"
        or not field_path
        or "." in field_path
        or field_path.lower() not in _SENSITIVE_MARKER_FIELDS
    ):
        return False
    ops = tuple(binding.operation_ids) if binding else ()
    if not ops:
        return False
    known: set[str] = set()
    for oid in ops:
        op_fields = bind_index.op_response_fields.get(oid, frozenset())
        if not op_fields:
            return False  # an untyped/CSV operation cannot be contradicted
        known |= op_fields
    return "items" not in known and field_path not in known
