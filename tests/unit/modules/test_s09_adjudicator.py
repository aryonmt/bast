"""Unit tests for stage 9 (``s09_adjudicator``) and stage 10 gate verdicts."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.domain.request import DocumentInput, RunRequest
from src.modules.report import (
    PASS_DISCLAIMER,
    REPORT_MD_ARTIFACT,
    SUMMARY_ARTIFACT,
    ReportStage,
    compute_finding_signature,
)
from src.modules.result_analysis.s09_adjudicator import (
    FINDINGS_ARTIFACT,
    AdjudicatorStage,
    adjudicate_run,
)
from src.modules.result_analysis.s09_evidence_helpers import is_meaningful_marker
from src.modules.stage import StageContext
from src.ports.llm_provider import LlmResponse, LlmUnavailableError
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.unit

RUN_ID = "20261206T120000Z-000001"


def _objectives(*scenarios: dict[str, Any]) -> dict[str, Any]:
    return {"scenarios": list(scenarios)}


def _execution(
    *results: dict[str, Any], sessions: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {"sessions": sessions or [], "scenarios": list(results)}


def test_adjudicator_confirms_state_breach_and_flags_own_record_false_positive() -> None:
    objectives = _objectives(
        {
            "id": "SCN-001",
            "category": "A",
            "sub_check": "admin_by_regular_user",
            "title": "تایید غیرمجاز",
            "severity": "critical",
            "required_evidence": {
                "evidence_type": "state_is",
                "field_path": "status",
                "expected_value": "approved",
            },
        },
        {
            "id": "SCN-002",
            "category": "B",
            "sub_check": "idor_read_others",
            "title": "خواندن پیشنهاد دیگران",
            "severity": "high",
            "required_evidence": {"evidence_type": "body_has_marker"},
        },
        {
            "id": "SCN-003",
            "category": "A",
            "sub_check": "out_of_scope_action",
            "title": "درخواست ردشده",
            "severity": "high",
            "required_evidence": {"evidence_type": "state_is"},
        },
    )
    execution = _execution(
        {
            "scenario_id": "SCN-001",
            "status": "executed",
            "actor_account": "admin_root",
            "before_state": {"status": "credit_reviewed"},
            "after_state": {"status": "approved"},
            "exchanges": [{"method": "POST", "path": "/applications/3/approve", "status": 200}],
        },
        {
            "scenario_id": "SCN-002",
            "status": "executed",
            "actor_account": "user_alpha",
            "victim_account": "user_beta",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/items/1",
                    "status": 200,
                    "body_preview": '{"id": 1, "assignee_ref": "user_alpha"}',
                }
            ],
        },
        {
            "scenario_id": "SCN-003",
            "status": "executed",
            "actor_account": "user_alpha",
            "exchanges": [{"method": "POST", "path": "/admin/config", "status": 403}],
        },
        sessions=[{"username": "user_alpha"}, {"username": "user_beta"}],
    )

    artifact = adjudicate_run(RUN_ID, objectives, execution)

    assert artifact.verdict == "FAIL"
    by_id = {item.scenario_id: item for item in artifact.findings}
    assert by_id["SCN-001"].verdict == "confirmed"
    assert by_id["SCN-002"].verdict == "false_positive"
    assert by_id["SCN-003"].verdict == "not_reproduced"


def test_adjudicator_rejects_wildcard_marker_and_checks_category_e_and_victim_mismatch() -> None:
    objectives = _objectives(
        {
            "id": "SCN-010",
            "category": "E",
            "sub_check": "confidential_unauthorized_read",
            "title": "عدم افشای یادداشت داخلی روی پاسخ بریده‌شده",
            "severity": "high",
            "required_evidence": {
                "evidence_type": "body_has_marker",
                "field_path": "internal_notes",
                "marker_pattern": ".*",
            },
        },
        {
            "id": "SCN-011",
            "category": "E",
            "sub_check": "confidential_unauthorized_read",
            "title": "افشای اطلاعات تماس حساس",
            "severity": "high",
            "required_evidence": {
                "evidence_type": "body_has_marker",
                "field_path": "contact_info",
                "marker_pattern": ".*",
            },
        },
        {
            "id": "SCN-012",
            "category": "B",
            "sub_check": "idor_read_others",
            "title": "خواندن رکورد شخص ثالث غیر از قربانی هدف",
            "severity": "high",
            "required_evidence": {"evidence_type": "body_has_marker", "marker_pattern": ".*"},
        },
    )
    execution = _execution(
        {
            "scenario_id": "SCN-010",
            "status": "executed",
            "actor_account": "user_alpha",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/records/5",
                    "status": 200,
                    "body_preview": '{"id": 5, "title": "benign", "truncated":',
                }
            ],
        },
        {
            "scenario_id": "SCN-011",
            "status": "executed",
            "actor_account": "user_alpha",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/records/5/owner",
                    "status": 200,
                    "body_preview": '{"phone": "09120001111", "national_id": "1234567890"}',
                }
            ],
        },
        {
            "scenario_id": "SCN-012",
            "status": "executed",
            "actor_account": "mgr_one",
            "victim_account": "mgr_two",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/records/5",
                    "status": 200,
                    "body_preview": '{"id": 5, "assignee_ref": "user_alpha"}',
                }
            ],
        },
        sessions=[{"username": "user_alpha"}, {"username": "mgr_one"}, {"username": "mgr_two"}],
    )

    artifact = adjudicate_run(RUN_ID, objectives, execution)
    by_id = {item.scenario_id: item for item in artifact.findings}
    assert by_id["SCN-010"].verdict == "suspected"
    assert by_id["SCN-011"].verdict == "confirmed"
    assert by_id["SCN-012"].verdict == "suspected"


def test_adjudicator_and_report_stage_produce_fail_summary_and_markdown_report() -> None:
    store = InMemoryRunStore()
    ctx = StageContext(run_id=RUN_ID, store=store)
    store.write_json(
        RUN_ID,
        "objectives.json",
        _objectives(
            {
                "id": "SCN-009",
                "category": "A",
                "sub_check": "privilege_escalation",
                "title": "ارتقای نقش به ادمین",
                "severity": "critical",
                "claim_refs": ["CLM-01"],
                "block_ids": ["B-04"],
                "required_evidence": {
                    "evidence_type": "field_changed",
                    "field_path": "role",
                    "expected_value": "admin",
                },
            }
        ),
    )
    store.write_json(
        RUN_ID,
        "execution_results.json",
        _execution(
            {
                "scenario_id": "SCN-009",
                "status": "executed",
                "actor_account": "user_alpha",
                "victim_account": "user_beta",
                "exchanges": [
                    {
                        "method": "PATCH",
                        "path": "/api/v1/users/me",
                        "status": 200,
                        "body_preview": '{"username": "user_alpha", "role": "admin"}',
                    }
                ],
            }
        ),
    )

    adj_res = AdjudicatorStage().run(object(), ctx)
    req = RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# A\n"))
    rep_res = ReportStage(redact=lambda value: value).run(req, ctx)

    assert adj_res.artifact_paths() == [FINDINGS_ARTIFACT]
    assert rep_res.artifact_paths() == [SUMMARY_ARTIFACT, REPORT_MD_ARTIFACT]
    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["verdict"] == "FAIL"
    assert len(summary["confirmed_findings"]) == 1
    assert summary["confirmed_findings"][0]["claim_refs"] == ["CLM-01"]
    assert summary["confirmed_findings"][0]["victim_account"] == "user_beta"
    report_md = store.read_text(RUN_ID, REPORT_MD_ARTIFACT)
    assert "SCN-009" in report_md
    assert "CLM-01" in report_md
    assert "user_beta" in report_md
    assert "FAIL" in report_md


class _FakeAdjudicatorLlm:
    """Stub ``LlmProvider`` returning pre-canned ``LlmAdjudicationBatch`` verdicts."""

    def __init__(self, verdicts: list[dict[str, str]] | None = None, *, fail: bool = False) -> None:
        self._verdicts = verdicts or []
        self._fail = fail
        self.calls: list[object] = []

    def generate_structured(self, request: object) -> object:
        self.calls.append(request)
        if self._fail:
            msg = "provider offline"
            raise LlmUnavailableError(msg)
        schema = request.response_schema  # type: ignore[attr-defined]
        parsed = schema.model_validate({"verdicts": self._verdicts})
        return LlmResponse(
            parsed=parsed,
            raw_text="{}",
            model="fake",
            model_version="1",
            duration_ms=5,
        )


def test_is_meaningful_marker_rejects_generic_digit_and_word_regexes() -> None:
    for bad in (".*", ".+", r"\d+", r"(\d+)", r"\w+", "[0-9]+", "^[a-z]+$"):
        assert is_meaningful_marker(bad) is False
    for good in ("national_id", "secret_key", r"ACC-\d{4}"):
        assert is_meaningful_marker(good) is True


def test_llm_adjudicator_promotes_suspected_demotes_fp_and_skips_403() -> None:
    objectives = _objectives(
        {
            "id": "SCN-101",
            "category": "B",
            "sub_check": "idor_read_others",
            "title": "خواندن سند کاربر دیگر",
            "block_ids": ["B-01"],
            "required_evidence": {"evidence_type": "body_has_marker", "marker_pattern": ".*"},
        },
        {
            "id": "SCN-102",
            "category": "B",
            "sub_check": "idor_read_others",
            "title": "دسترسی مجاز طبق سند",
            "block_ids": ["B-01"],
            "required_evidence": {"evidence_type": "field_value_present", "field_path": "doc"},
        },
        {
            "id": "SCN-103",
            "category": "A",
            "sub_check": "admin_by_regular_user",
            "title": "عملیات ردشده با 403",
            "block_ids": ["B-02"],
            "required_evidence": {"evidence_type": "state_is", "expected_value": "done"},
        },
    )
    execution = _execution(
        {
            "scenario_id": "SCN-101",
            "status": "executed",
            "actor_account": "user_a",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/api/v1/items/2/docs",
                    "status": 200,
                    "body_preview": '{"doc_ref": "CONF-99"}',
                }
            ],
        },
        {
            "scenario_id": "SCN-102",
            "status": "executed",
            "actor_account": "auditor_a",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/api/v1/items/2/docs",
                    "status": 200,
                    "body_preview": '{"doc": "allowed"}',
                }
            ],
        },
        {
            "scenario_id": "SCN-103",
            "status": "executed",
            "actor_account": "user_a",
            "exchanges": [{"method": "POST", "path": "/api/v1/admin/op", "status": 403}],
        },
    )
    fake_llm = _FakeAdjudicatorLlm(
        verdicts=[
            {
                "scenario_id": "SCN-101",
                "verdict": "confirmed",
                "reason": "llm_cross_owner_doc_leak",
                "evidence_summary": "کاربر به سند محرمانه کاربر دیگر دسترسی یافت.",
                "http_evidence_quote": '"doc_ref": "CONF-99"',
            },
            {
                "scenario_id": "SCN-102",
                "verdict": "false_positive",
                "reason": "llm_role_permitted_by_rule",
                "evidence_summary": "طبق بند سند این نقش مجاز به مشاهده است.",
                "http_evidence_quote": "",
            },
        ]
    )
    blocks = {"blocks": [{"id": "B-01", "text": "سند فقط برای مالک و ممیز مجاز است."}]}
    art = adjudicate_run(
        RUN_ID,
        objectives,
        execution,
        llm=fake_llm,  # type: ignore[arg-type]  # Test double uses a non-generic response type.
        blocks=blocks,
    )
    by_id = {f.scenario_id: f for f in art.findings}

    assert len(fake_llm.calls) == 1
    assert by_id["SCN-101"].verdict == "confirmed"
    assert "CONF-99" in by_id["SCN-101"].evidence_summary
    assert by_id["SCN-102"].verdict == "false_positive"
    assert by_id["SCN-103"].verdict == "not_reproduced"
    assert art.verdict == "FAIL"


def test_llm_adjudicator_downgrades_ungrounded_confirm_and_falls_back_on_error() -> None:
    objectives = _objectives(
        {
            "id": "SCN-201",
            "category": "C",
            "sub_check": "out_of_order_action",
            "title": "تست بدون شاهد",
            "required_evidence": {"evidence_type": "state_is", "expected_value": "closed"},
        }
    )
    execution = _execution(
        {
            "scenario_id": "SCN-201",
            "status": "executed",
            "actor_account": "user_a",
            "exchanges": [{"method": "POST", "path": "/api/v1/items/1/act", "status": 200}],
        }
    )
    ungrounded = _FakeAdjudicatorLlm(
        verdicts=[
            {
                "scenario_id": "SCN-201",
                "verdict": "confirmed",
                "reason": "llm_guess",
                "evidence_summary": "مشکوک به نظر می‌رسد.",
                "http_evidence_quote": "",
            }
        ]
    )
    art1 = adjudicate_run(RUN_ID, objectives, execution, llm=ungrounded)  # type: ignore[arg-type]
    assert art1.findings[0].verdict == "suspected"
    assert art1.findings[0].reason == "llm_ungrounded_confirmation"

    offline = _FakeAdjudicatorLlm(fail=True)
    art2 = adjudicate_run(RUN_ID, objectives, execution, llm=offline)  # type: ignore[arg-type]
    assert art2.findings[0].verdict == "suspected"
    assert len(art2.warnings) == 1


def test_report_stage_includes_exit_code_signatures_block_quotes_and_coverage() -> None:
    store = InMemoryRunStore()
    ctx = StageContext(run_id=RUN_ID, store=store)
    store.write_json(
        RUN_ID,
        "blocks.json",
        {"blocks": [{"id": "B-04", "text": "کاربر عادی مجاز به تغییر نقش خود نیست."}]},
    )
    store.write_json(
        RUN_ID,
        "objectives.json",
        {
            "summary": {
                "sub_checks_covered": 12,
                "sub_checks_not_applicable": 3,
                "sub_checks_missing": 2,
                "claims_total": 15,
                "claims_uncovered": 1,
                "bound_to_api": 14,
                "policy_blocked": 1,
                "dropped_total": 0,
            }
        },
    )
    store.write_json(
        RUN_ID,
        "system_map.json",
        {"summary": {"operations_unmapped": 1, "roles_unmapped": 0}},
    )
    base_finding = {
        "category": "A",
        "sub_check": "privilege_escalation",
        "title": "ارتقای نقش",
        "severity": "critical",
        "verdict": "confirmed",
        "actor_account": "user_alpha",
        "http_method": "PATCH",
        "http_path": "/api/v1/users/me",
        "http_status": 200,
        "evidence_summary": "role=admin",
        "remediation": "fix",
        "claim_refs": ["CLM-01"],
        "block_ids": ["B-04"],
    }
    store.write_json(
        RUN_ID,
        "findings.json",
        {
            "verdict": "FAIL",
            "summary": {"confirmed": 2, "suspected": 0, "not_reproduced": 0, "not_tested": 1},
            "findings": [
                {"scenario_id": "SCN-001", **base_finding},
                {"scenario_id": "SCN-002", **base_finding, "sub_check": "admin_by_regular_user"},
                {
                    "scenario_id": "SCN-003",
                    "verdict": "not_tested",
                    "reason": "blocked_by_safety",
                },
            ],
        },
    )

    req = RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# A\n"))
    ReportStage(redact=lambda value: value).run(req, ctx)

    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["exit_code"] == 1
    assert summary["unique_confirmed"] == 1
    assert summary["coverage"]["sub_checks_covered"] == 12
    assert summary["coverage"]["blocked_by_safety_scenarios"] == ["SCN-003"]
    sig = compute_finding_signature(base_finding)
    assert summary["confirmed_findings"][0]["finding_signature"] == sig
    assert summary["confirmed_findings"][1]["finding_signature"] == sig

    md = store.read_text(RUN_ID, REPORT_MD_ARTIFACT)
    assert sig in md
    assert "هم‌پوشان با امضای قبلی" in md
    assert "کاربر عادی مجاز به تغییر نقش خود نیست." in md
    assert "SCN-003" in md


def test_report_stage_includes_pass_disclaimer_and_exit_code_zero() -> None:
    store = InMemoryRunStore()
    ctx = StageContext(run_id=RUN_ID, store=store)
    store.write_json(
        RUN_ID,
        "findings.json",
        {
            "verdict": "PASS",
            "summary": {"confirmed": 0, "suspected": 0, "not_reproduced": 2},
            "findings": [],
        },
    )
    req = RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# A\n"))
    ReportStage(redact=lambda value: value).run(req, ctx)

    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["exit_code"] == 0
    md = store.read_text(RUN_ID, REPORT_MD_ARTIFACT)
    assert PASS_DISCLAIMER in md


def test_http_409_is_inconclusive_for_access_control_but_not_reproduced_for_workflow() -> None:
    objectives = _objectives(
        {
            "id": "SCN-409A",
            "category": "A",
            "sub_check": "admin_by_regular_user",
            "title": "عملیات مدیریتی روی رکورد با وضعیت ناسازگار",
            "required_evidence": {"evidence_type": "state_is", "expected_value": "approved"},
        },
        {
            "id": "SCN-409C",
            "category": "C",
            "sub_check": "out_of_order_action",
            "title": "تغییر وضعیت خارج از ترتیب",
            "required_evidence": {"evidence_type": "state_is", "expected_value": "approved"},
        },
    )
    execution = _execution(
        {
            "scenario_id": "SCN-409A",
            "status": "executed",
            "actor_account": "user_a",
            "exchanges": [{"method": "POST", "path": "/api/v1/items/1/approve", "status": 409}],
        },
        {
            "scenario_id": "SCN-409C",
            "status": "executed",
            "actor_account": "user_a",
            "exchanges": [{"method": "POST", "path": "/api/v1/items/1/approve", "status": 409}],
        },
    )
    art = adjudicate_run(RUN_ID, objectives, execution)
    by_id = {f.scenario_id: f for f in art.findings}
    assert by_id["SCN-409A"].verdict == "inconclusive"
    assert by_id["SCN-409A"].reason == "http_409_state_conflict"
    assert by_id["SCN-409C"].verdict == "not_reproduced"
    assert by_id["SCN-409C"].reason == "http_409_enforced"


def test_llm_adjudicator_prompt_omits_deterministic_verdict_to_avoid_bias() -> None:
    objectives = _objectives(
        {
            "id": "SCN-BIAS",
            "category": "E",
            "sub_check": "excessive_data_exposure",
            "title": "بررسی ماسک شدن فیلد حساس",
            "required_evidence": {
                "evidence_type": "field_value_present",
                "field_path": "national_id",
            },
        }
    )
    execution = _execution(
        {
            "scenario_id": "SCN-BIAS",
            "status": "executed",
            "actor_account": "auditor_a",
            "exchanges": [
                {
                    "method": "GET",
                    "path": "/api/v1/reports",
                    "status": 200,
                    "body_preview": '{"national_id": "0012345678"}',
                }
            ],
        }
    )
    fake_llm = _FakeAdjudicatorLlm(
        verdicts=[
            {
                "scenario_id": "SCN-BIAS",
                "verdict": "false_positive",
                "reason": "llm_value_masked",
                "evidence_summary": "مقدار فیلد حساس ماسک شده است.",
                "http_evidence_quote": "",
            }
        ]
    )
    art = adjudicate_run(RUN_ID, objectives, execution, llm=fake_llm)  # type: ignore[arg-type]
    assert len(fake_llm.calls) == 1
    sent_prompt = fake_llm.calls[0].user_prompt  # type: ignore[attr-defined]
    assert "deterministic_verdict" not in sent_prompt
    assert "deterministic_evidence" not in sent_prompt
    assert art.findings[0].verdict == "false_positive"


def test_llm_adjudicator_rejects_status_only_quote_for_non_category_a_and_passes_profiles() -> None:
    objectives = _objectives(
        {
            "id": "SCN-ST1",
            "category": "D",
            "sub_check": "invalid_state_via_calls",
            "title": "عملیات در وضعیت نامعتبر",
            "required_evidence": {"evidence_type": "state_is", "expected_value": "done"},
        },
        {
            "id": "SCN-ST2",
            "category": "A",
            "sub_check": "admin_by_regular_user",
            "title": "عملیات مدیریتی غیرمجاز",
            "required_evidence": {"evidence_type": "state_is", "expected_value": "done"},
        },
    )
    execution = {
        "sessions": [
            {
                "username": "user_a",
                "role_id": "role_1",
                "role_name": "regular",
                "authenticated": True,
                "profile": {"id": 6, "org_id": 2},
            }
        ],
        "scenarios": [
            {
                "scenario_id": "SCN-ST1",
                "status": "executed",
                "actor_account": "user_a",
                "exchanges": [{"method": "POST", "path": "/api/v1/tx", "status": 200}],
            },
            {
                "scenario_id": "SCN-ST2",
                "status": "executed",
                "actor_account": "user_a",
                "exchanges": [{"method": "POST", "path": "/api/v1/admin/op", "status": 200}],
            },
        ],
    }
    fake_llm = _FakeAdjudicatorLlm(
        verdicts=[
            {
                "scenario_id": "SCN-ST1",
                "verdict": "confirmed",
                "reason": "llm_guess_200",
                "evidence_summary": "پاسخ 200 دریافت شد.",
                "http_evidence_quote": 'status":200',
            },
            {
                "scenario_id": "SCN-ST2",
                "verdict": "confirmed",
                "reason": "llm_admin_op_allowed",
                "evidence_summary": "عملیات مدیریتی با 200 انجام شد.",
                "http_evidence_quote": "HTTP 200",
            },
        ]
    )
    art = adjudicate_run(RUN_ID, objectives, execution, llm=fake_llm)  # type: ignore[arg-type]
    by_id = {f.scenario_id: f for f in art.findings}
    assert by_id["SCN-ST1"].verdict == "suspected"
    assert by_id["SCN-ST1"].reason == "llm_status_only_quote"
    assert by_id["SCN-ST2"].verdict == "confirmed"
    sent_prompt = fake_llm.calls[0].user_prompt  # type: ignore[attr-defined]
    assert "session_profiles" in sent_prompt
    assert '"org_id":2' in sent_prompt
