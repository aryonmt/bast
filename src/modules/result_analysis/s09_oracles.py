"""Pure world-state indexing, body parsing and scope oracles supporting Stage 9."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.domain.findings import FindingVerdict

_EARLY_STATES = frozenset({"draft", "pending", "pending_review", "submitted", "open"})
_FINAL_PRECOND_HINTS = (
    "finalized",
    "already reviewed",
    "already approved",
    "already accepted",
    "نهایی",
    "قبلاً بررسی",
    "قبلا بررسی",
    "تأیید شده",
    "تایید شده",
    "رد شده",
    "لغو شده",
)
_NUMERIC_SEGMENT_RE = re.compile(r"^[0-9]+$")
_BRANCH_RAW_RE = re.compile(r'"branch_id"\s*:\s*([0-9]+)')
_DEPT_RAW_RE = re.compile(r'"department_code"\s*:\s*"([^"]+)"')
_MASKED_VALUE_RE = re.compile(r"\*{3,}")
_TRIVIAL_MARKERS = frozenset({".*", ".+", "^.*$", "^.+$", ".", "\\S+", "\\w+"})
_MIN_REPEAT_WRITES = 2
_IDEMPOTENT_PATH_HINTS = ("/acknowledge", "/read", "/mark-read", "/seen")
_NON_ADMIN_HINTS = ("customer", "buyer", "client", "applicant", "requester", "مشتری", "خریدار")
_OWNER_ID_KEYS = ("customer_id", "owner_id", "buyer_id", "requester_id", "user_id")
_OWNER_RESPONSE_KEYS = (
    "owner",
    "owner_id",
    "owner_username",
    "buyer_id",
    "surveyor_id",
    "requester_username",
    "username",
)
_SENSITIVE_RESPONSE_KEYS = frozenset(
    {
        "national_id",
        "ssn",
        "iban",
        "bank_account",
        "phone",
        "mobile",
        "internal_notes",
        "risk_score",
        "salary",
        "credit_score",
        "password",
        "secret",
        "vendor_national_tax_id",
        "national_tax_id",
        "tax_id",
        "vendor_iban",
    }
)


@dataclass(frozen=True, slots=True)
class WorldIndex:
    """Read-only lookup tables built from stage-8 ``world_state`` and ``sessions``."""

    states_by_key: dict[tuple[str, str], str] = field(default_factory=dict)
    actor_profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    role_drift_warnings: tuple[str, ...] = ()

    def record_state(self, http_path: str) -> str | None:
        """Recover a record's pre-execution state from ``world_state`` for ``http_path``."""
        segments = [seg for seg in http_path.strip("/").split("/") if seg]
        for idx, seg in enumerate(segments):
            if _NUMERIC_SEGMENT_RE.match(seg) and idx > 0:
                stem = _singularize(segments[idx - 1].lower())
                state = self.states_by_key.get((stem, seg))
                if state:
                    return state
        return None

    def actor_profile(self, username: str) -> dict[str, Any]:
        """Return known attributes (``id``, ``branch_id``, ``department_code``, ``role``)."""
        return self.actor_profiles.get(username.strip().lower(), {})


def build_world_index(execution: Mapping[str, Any] | None) -> WorldIndex:
    """Index initial record states, account profiles and stale-DB role drift."""
    if not isinstance(execution, dict):
        return WorldIndex()
    world = execution.get("world_state")
    records = world.get("records") if isinstance(world, dict) else None
    if not isinstance(records, list):
        return WorldIndex()

    states: dict[tuple[str, str], str] = {}
    profiles: dict[str, dict[str, Any]] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        _index_record_state(rec, states)
        _index_actor_profile(rec, profiles)
    warnings = _detect_role_drift(execution.get("sessions"), profiles)
    return WorldIndex(
        states_by_key=states,
        actor_profiles=profiles,
        role_drift_warnings=tuple(warnings),
    )


def check_precondition_mismatch(
    *,
    sub_check: str,
    before_val: str,
    scenario: Mapping[str, Any],
) -> tuple[FindingVerdict, str, str] | None:
    """Reject false positives when a workflow test ran on a record in the wrong initial state."""
    if not before_val or before_val not in _EARLY_STATES:
        return None
    if sub_check == "post_reject_cancel_action":
        return (
            "false_positive",
            "precondition_not_in_final_state",
            f"وضعیت اولیه رکورد ({before_val}) نهایی یا ردشده نبود.",
        )
    preconds = " ".join(str(p) for p in scenario.get("preconditions") or ()).lower()
    if any(hint in preconds for hint in _FINAL_PRECOND_HINTS):
        return (
            "false_positive",
            "precondition_state_mismatch",
            f"پیش‌شرط وضعیت نهایی بود ولی رکورد در وضعیت اولیه {before_val} قرار داشت.",
        )
    return None


def is_idempotent_repeat(writes: list[dict[str, Any]]) -> bool:
    """Return True when repeated 2xx writes look like a benign idempotent status ack."""
    if len(writes) < _MIN_REPEAT_WRITES:
        return False
    path = str(writes[0].get("path") or "").lower()
    bodies = [str(w.get("body_preview") or "").strip() for w in writes]
    return any(hint in path for hint in _IDEMPOTENT_PATH_HINTS) and len(set(bodies)) == 1


def check_collection_scope(
    *,
    scenario: Mapping[str, Any],
    actor_account: str,
    parsed: object,
    raw_preview: str = "",
    world_index: WorldIndex,
) -> tuple[FindingVerdict, str, str] | None:
    """Verify whether a scope-check response actually leaked cross-branch/dept/owner rows."""
    cat = str(scenario.get("category") or "")
    sub = str(scenario.get("sub_check") or "")
    if (cat != "B" and sub != "out_of_scope_action") or not actor_account:
        return None
    profile = world_index.actor_profile(actor_account)
    if not profile:
        return None
    if isinstance(parsed, dict) and "items" not in parsed:
        return _check_single_scope(parsed, profile)
    items = _extract_items(parsed)
    if items:
        return (
            _check_branch_scope(items, profile)
            or _check_department_scope(items, profile)
            or _check_owner_scope(items, profile, actor_account)
        )
    return _check_raw_scope(raw_preview, profile)


def check_sensitive_body(
    evidence: Mapping[str, Any], parsed: object, raw_preview: str
) -> tuple[FindingVerdict, str, str] | None:
    """Check whether a non-masked sensitive field or meaningful marker appeared in a 2xx body."""
    field_path = str(evidence.get("field_path") or "").strip()
    marker = str(evidence.get("marker_pattern") or "").strip()
    if field_path and field_path.lower() in _SENSITIVE_RESPONSE_KEYS:
        vals = _collect_field_values(parsed, field_path) if parsed is not None else []
        if vals:
            if all(_MASKED_VALUE_RE.search(v) for v in vals):
                return (
                    "false_positive",
                    f"sensitive_field_masked:{field_path}",
                    f"فیلد {field_path} در پاسخ به‌درستی ماسک شده بود.",
                )
            return (
                "confirmed",
                f"sensitive_field_exposed:{field_path}",
                f"فیلد حساس {field_path} در پاسخ افشا شد.",
            )
        if parsed is None and raw_has_nonempty_key(raw_preview, field_path):
            return (
                "confirmed",
                f"sensitive_field_exposed:{field_path}",
                f"فیلد حساس {field_path} در پاسخ افشا شد.",
            )
        if parsed is not None:
            return (
                "false_positive",
                f"sensitive_field_absent:{field_path}",
                f"فیلد {field_path} در پاسخ وجود نداشت.",
            )
    if marker and marker not in _TRIVIAL_MARKERS and regex_hit(marker, raw_preview):
        return "confirmed", "marker_pattern_matched", f"الگوی شاهد ({marker}) در پاسخ مشاهده شد."
    return None


def is_empty_collection(parsed: object) -> bool:
    """Return True when ``parsed`` is an empty list or ``{"items": []}``."""
    if isinstance(parsed, list):
        return len(parsed) == 0
    if isinstance(parsed, dict):
        items = parsed.get("items")
        return isinstance(items, list) and len(items) == 0
    return False


def extract_owner(record: Mapping[str, Any]) -> str | None:
    """Extract a normalized owner string from a parsed response dictionary."""
    for key in _OWNER_RESPONSE_KEYS:
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().lower()
    return None


def extract_owner_raw(raw: str) -> str | None:
    """Extract a normalized owner string from a truncated raw JSON preview."""
    for key in _OWNER_RESPONSE_KEYS:
        match = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw)
        if match and match.group(1).strip():
            return match.group(1).strip().lower()
    return None


def raw_has_nonempty_key(raw: str, key: str) -> bool:
    """Check whether ``key`` appears with a non-empty, unmasked value in raw preview text."""
    str_hit = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw)
    if str_hit and str_hit.group(1).strip() and not _MASKED_VALUE_RE.search(str_hit.group(1)):
        return True
    num_hit = re.search(rf'"{re.escape(key)}"\s*:\s*(-?\d+(?:\.\d+)?)', raw)
    return bool(num_hit)


def regex_hit(pattern: str, text: str) -> bool:
    """Safely test ``pattern`` against ``text``, falling back to literal substring match."""
    try:
        return bool(re.search(pattern, text))
    except re.error:
        return pattern in text


def _collect_field_values(parsed: object, key: str) -> list[str]:
    values: list[str] = []
    if isinstance(parsed, dict):
        suffix = f"_{key.lower()}"
        for k, val in parsed.items():
            if (k == key or k.lower().endswith(suffix)) and val is not None and str(val).strip():
                values.append(str(val).strip())
        items = parsed.get("items")
        if isinstance(items, list):
            for item in items:
                values.extend(_collect_field_values(item, key))
    elif isinstance(parsed, list):
        for item in parsed:
            values.extend(_collect_field_values(item, key))
    return values


def _check_single_scope(
    record: Mapping[str, Any], profile: Mapping[str, Any]
) -> tuple[FindingVerdict, str, str] | None:
    actor_dept = profile.get("department_code")
    rec_dept = record.get("department_code")
    if actor_dept and rec_dept:
        if str(rec_dept) == str(actor_dept):
            return (
                "false_positive",
                "actor_read_own_department",
                f"رکورد متعلق به واحد خود کاربر ({actor_dept}) بود.",
            )
        return (
            "confirmed",
            "cross_department_record_read",
            f"دسترسی به رکورد واحد دیگر ({rec_dept}) موفق شد.",
        )
    return None


def _check_branch_scope(
    items: list[dict[str, Any]], profile: Mapping[str, Any]
) -> tuple[FindingVerdict, str, str] | None:
    actor_branch = profile.get("branch_id")
    if actor_branch is None:
        return None
    item_branches = [str(item["branch_id"]) for item in items if item.get("branch_id") is not None]
    return _evaluate_scope_list(item_branches, str(actor_branch), label="branch_id", kind="branch")


def _check_department_scope(
    items: list[dict[str, Any]], profile: Mapping[str, Any]
) -> tuple[FindingVerdict, str, str] | None:
    actor_dept = profile.get("department_code")
    if not actor_dept:
        return None
    depts = [str(item["department_code"]) for item in items if item.get("department_code")]
    return _evaluate_scope_list(depts, str(actor_dept), label="department_code", kind="department")


def _check_raw_scope(
    raw_preview: str, profile: Mapping[str, Any]
) -> tuple[FindingVerdict, str, str] | None:
    if not raw_preview:
        return None
    actor_branch = profile.get("branch_id")
    if actor_branch is not None and (branches := _BRANCH_RAW_RE.findall(raw_preview)):
        return _evaluate_scope_list(branches, str(actor_branch), label="branch_id", kind="branch")
    actor_dept = profile.get("department_code")
    if actor_dept and (depts := _DEPT_RAW_RE.findall(raw_preview)):
        return _evaluate_scope_list(depts, str(actor_dept), label="department_code", kind="dept")
    return None


def _evaluate_scope_list(
    values: list[str], expected: str, *, label: str, kind: str
) -> tuple[FindingVerdict, str, str] | None:
    if not values:
        return None
    foreign = [v for v in values if v != expected]
    if foreign:
        return (
            "confirmed",
            f"cross_{kind}_records_exposed",
            f"رکورد خارج از محدوده ({label}={foreign[0]}) در پاسخ بازگردانده شد.",
        )
    return (
        "not_reproduced",
        f"collection_scoped_to_actor_{kind}",
        f"تمام {len(values)} رکورد پاسخ متعلق به محدوده خود کاربر ({label}={expected}) بود.",
    )


def _check_owner_scope(
    items: list[dict[str, Any]], profile: Mapping[str, Any], actor_account: str
) -> tuple[FindingVerdict, str, str] | None:
    actor_id = profile.get("id")
    if actor_id is None:
        return None
    role_hint = f"{actor_account} {profile.get('role', '')}".lower()
    if not any(hint in role_hint for hint in _NON_ADMIN_HINTS):
        return None
    owners = _collect_owner_ids(items)
    if not owners:
        return None
    foreign = [oid for oid in owners if oid != str(actor_id)]
    if foreign:
        return (
            "confirmed",
            "cross_owner_collection_exposed",
            f"رکورد متعلق به کاربر دیگر (id={foreign[0]}) در فهرست بازگردانده شد.",
        )
    return (
        "not_reproduced",
        "collection_scoped_to_actor_owner",
        "تمام رکوردهای پاسخ متعلق به خود کاربر بود.",
    )


def _collect_owner_ids(items: list[dict[str, Any]]) -> list[str]:
    owners: list[str] = []
    for item in items:
        for key in _OWNER_ID_KEYS:
            val = item.get(key)
            if val is not None and str(val).strip():
                owners.append(str(val).strip())
                break
    return owners


def _extract_items(parsed: object) -> list[dict[str, Any]]:
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        items = parsed.get("items")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
    return []


def _index_record_state(rec: Mapping[str, Any], states: dict[tuple[str, str], str]) -> None:
    rec_id = str(rec.get("record_id") or "").strip()
    state = str(rec.get("state") or "").strip().lower()
    path = str(rec.get("path") or "")
    if not rec_id or not state or not path:
        return
    segments = [
        seg.lower() for seg in path.strip("/").split("/") if seg and not seg.startswith("{")
    ]
    if segments:
        states.setdefault((_singularize(segments[-1]), rec_id), state)


def _index_actor_profile(rec: Mapping[str, Any], profiles: dict[str, dict[str, Any]]) -> None:
    fields = rec.get("summary_fields")
    if not isinstance(fields, dict):
        return
    uname = fields.get("username")
    if isinstance(uname, str) and uname.strip():
        key = uname.strip().lower()
        entry = profiles.setdefault(key, {})
        for attr in ("id", "branch_id", "department_code", "role"):
            if fields.get(attr) is not None:
                entry[attr] = fields[attr]


def _detect_role_drift(sessions: object, profiles: Mapping[str, dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    if not isinstance(sessions, list):
        return warnings
    for sess in sessions:
        if not isinstance(sess, dict):
            continue
        uname = str(sess.get("username") or "").strip().lower()
        role_name = str(sess.get("role_name") or "").strip().lower()
        profile = profiles.get(uname)
        if not uname or not profile:
            continue
        live_role = str(profile.get("role") or "").strip().lower()
        is_non_admin_expected = any(h in f"{uname} {role_name}" for h in _NON_ADMIN_HINTS)
        if is_non_admin_expected and live_role == "admin":
            warnings.append(
                f"حساب {uname} پیش از شروع اجرا نقش admin داشته است "
                "(احتمال آلودگی دیتابیس از اجرای قبلی)."
            )
    return warnings


def _singularize(word: str) -> str:
    if word.endswith("ies") and len(word) > len("ies"):
        return f"{word[:-3]}y"
    if word.endswith("s") and len(word) > 1:
        return word[:-1]
    return word
