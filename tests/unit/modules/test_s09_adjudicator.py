"""Unit tests for stage 9 (``s09_adjudicator``) and stage 10 gate verdicts."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.domain.request import DocumentInput, RunRequest
from src.modules.report import REPORT_MD_ARTIFACT, SUMMARY_ARTIFACT, ReportStage
from src.modules.result_analysis.s09_adjudicator import (
    FINDINGS_ARTIFACT,
    AdjudicatorStage,
    adjudicate_run,
)
from src.modules.stage import StageContext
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
