"""The ground-truth scorer separates hits, partial matches and misses."""

from typing import Any

import pytest
from tools.score_run import score

pytestmark = pytest.mark.unit


def _scenario(
    sid: str, op: str, category: str = "B", account: str = "customer_ali"
) -> dict[str, Any]:
    return {
        "id": sid,
        "category": category,
        "api_binding": {"operation_ids": [op], "attacker_account": account},
        "required_evidence": {"field_path": "x"},
    }


def _truth(*vulns: dict[str, Any]) -> dict[str, Any]:
    return {"vulnerabilities": list(vulns)}


def test_operation_category_and_account_make_a_hit() -> None:
    truth = _truth(
        {"id": "V1", "category": "ب", "operation_id": "get_contract", "exploit": "با customer_ali"}
    )
    accounts = {"accounts": [{"username": "customer_ali", "role": "customer"}]}

    result = score({"scenarios": [_scenario("SCN-1", "get_contract")]}, truth, accounts=accounts)

    assert [(v.status, v.scenarios) for v in result] == [("hit", ("SCN-1",))]


def test_wrong_attacker_or_missing_body_field_is_only_partial() -> None:
    truth = _truth(
        {
            "id": "V1",
            "category": "الف",
            "operation_id": "update_my_profile",
            "exploit": 'با customer_ali: PATCH {"role":"admin"}',
        }
    )
    accounts = {"accounts": [{"username": "customer_ali", "role": "customer"}]}
    scenario = _scenario("SCN-1", "update_my_profile", category="A")

    result = score({"scenarios": [scenario]}, truth, accounts=accounts)

    assert result[0].status == "partial"
    assert any("field role" in note for note in result[0].notes)


def test_scenario_on_another_operation_is_a_miss() -> None:
    truth = _truth({"id": "V1", "category": "ب", "operation_id": "update_guarantor"})

    result = score({"scenarios": [_scenario("SCN-1", "add_guarantor")]}, truth)

    assert result[0].status == "miss"


def test_route_is_resolved_through_the_catalog() -> None:
    truth = _truth({"id": "V1", "category": "ب", "route": "GET /api/v1/offers/1"})
    catalog = {
        "operations": [
            {"operation_id": "get_offer", "method": "GET", "path": "/api/v1/offers/{id}"}
        ]
    }

    result = score({"scenarios": [_scenario("SCN-1", "get_offer")]}, truth, catalog=catalog)

    assert result[0].status == "hit"
