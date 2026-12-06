"""Claims with no scenario are sent back to the model in focused slices."""

from typing import Any

import pytest

from src.domain.analysis_package import AnalysisManifest
from src.modules.doc_analysis.analysis_package import AnalysisPackage
from src.modules.scenario_gen.scenario_claim_slices import build_uncovered_claims_slices
from src.modules.scenario_gen.scenario_prompts import build_scenario_user_prompt

pytestmark = pytest.mark.unit


def _claim(claim_id: str, resource: str, action: str) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "scope": {"resource_id": resource, "action": action},
        "effect": "deny",
        "predicates": [{"kind": "roles_required", "roles": ["role_01"], "mode": "any"}],
        "evidence": [{"block_id": "B-01-01"}],
    }


def _package() -> AnalysisPackage:
    manifest = AnalysisManifest(
        run_id="20261206T100000Z-000001",
        document_hash="sha256:doc",
        snapshot_id="snap",
        complete=True,
        files={},
    )
    artifacts: dict[str, dict[str, Any]] = {
        "blocks.json": {"blocks": [{"id": "B-01-01", "text": "متن سند"}]},
        "model.json": {
            "entities": [{"local_id": "entity_01", "name": "آگهی"}],
            "business_roles": [{"local_id": "role_01", "name": "مالک"}],
            "explicit_principles": [],
        },
        "matrix.json": {
            "claims": [_claim("c1", "entity_01", "read"), _claim("c2", "entity_01", "update")],
            "rule_candidates": [],
        },
    }
    return AnalysisPackage(manifest=manifest, artifacts=artifacts)


def test_only_uncovered_claims_are_sent_in_the_slice() -> None:
    [slice_item] = build_uncovered_claims_slices(
        package=_package(), uncovered_ids={"c2"}, system_map=None
    )

    assert slice_item.kind == "uncovered_claims"
    assert [claim["claim_id"] for claim in slice_item.target_claims] == ["c2"]
    assert slice_item.resource_ids == ("entity_01",)


def test_no_uncovered_claims_yield_no_slice() -> None:
    assert (
        build_uncovered_claims_slices(package=_package(), uncovered_ids=set(), system_map=None)
        == ()
    )


def test_prompt_lists_the_target_claims_and_demands_a_real_attacker() -> None:
    [slice_item] = build_uncovered_claims_slices(
        package=_package(), uncovered_ids={"c1"}, system_map=None
    )

    prompt = build_scenario_user_prompt(slice_item)

    assert "uncovered_claims" in prompt
    assert "ZERO security scenarios" in prompt
    assert "claim_refs" in prompt
