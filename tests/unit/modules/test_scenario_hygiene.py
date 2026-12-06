"""Hygiene of validated scenarios: stray title letters, equal oracle, repeated attacks."""

from typing import Any

import pytest

from src.domain.scenarios import RequiredEvidence, ScenarioDraft, SecurityScenario
from src.modules.scenario_gen.scenario_hygiene import (
    clean_title,
    merge_same_attack,
    oracle_equals_precondition,
    title_swaps_actor,
)

pytestmark = pytest.mark.unit


def _draft(**overrides: Any) -> ScenarioDraft:
    values: dict[str, Any] = {
        "category": "C",
        "sub_check": "out_of_order_action",
        "title": "سناریو",
        "block_ids": ["b"],
        "actor_role": "role_01",
        "target_resource": "entity_01",
        "target_action": "create",
        "preconditions": ["ملک در وضعیت pending_review است"],
        "expected_behavior": "باید رد شود",
        "required_evidence": RequiredEvidence(
            evidence_type="state_is",
            description="شاهد",
            field_path="status",
            expected_value="active",
        ),
    }
    values.update(overrides)
    return ScenarioDraft.model_validate(values)


def _scenario(sub_check: str, claim: str, **overrides: Any) -> SecurityScenario:
    values: dict[str, Any] = {
        "id": "SCN-000",
        "category": "A",
        "sub_check": sub_check,
        "source_kind": "matrix_claim",
        "title": f"عنوان {sub_check}",
        "claim_refs": (claim,),
        "block_ids": ("b",),
        "actor_role": "role_03",
        "target_resource": "entity_01",
        "target_action": "publish",
        "expected_behavior": "رد",
        "required_evidence": RequiredEvidence(
            evidence_type="state_is",
            description="شاهد",
            field_path="status",
            expected_value="published",
        ),
    }
    values.update(overrides)
    return SecurityScenario.model_validate(values)


def test_stray_first_letter_of_a_title_is_dropped() -> None:
    assert clean_title("ت تلاش مشاور برای انتشار") == "تلاش مشاور برای انتشار"
    assert clean_title("تلاش مشاور") == "تلاش مشاور"
    assert clean_title("و اجرا") == "و اجرا"


def test_oracle_that_equals_the_starting_state_is_detected() -> None:
    weak = _draft(
        required_evidence=RequiredEvidence(
            evidence_type="state_is",
            description="شاهد",
            field_path="status",
            expected_value="pending_review",
        )
    )

    assert oracle_equals_precondition(weak)
    assert not oracle_equals_precondition(_draft())


def test_same_attack_in_several_sub_checks_is_merged_into_the_first() -> None:
    first = _scenario("unauthorized_final_approval", "c1")
    twin = _scenario("out_of_scope_action", "c2")
    other = _scenario("out_of_scope_action", "c3", actor_role="role_02")

    kept = merge_same_attack([first, twin, other])

    assert [item.sub_check for item in kept] == [
        "unauthorized_final_approval",
        "out_of_scope_action",
    ]
    assert set(kept[0].claim_refs) == {"c1", "c2"}


def test_title_that_names_the_victim_as_attacker_is_detected() -> None:
    aliases = {"بازبین": "role_02", "مالک": "role_03", "role_02": "role_02", "role_03": "role_03"}
    swapped = _draft(title="دسترسی بازبین به پرونده", actor_role="role_03", victim_role="role_02")
    fine = _draft(title="دسترسی مالک به پرونده بازبین", actor_role="role_03", victim_role="role_02")

    assert title_swaps_actor(swapped, aliases)
    assert not title_swaps_actor(fine, aliases)


def test_same_expected_state_on_different_field_paths_is_one_attack() -> None:
    def evidence(field: str) -> RequiredEvidence:
        return RequiredEvidence(
            evidence_type="state_is", description="d", field_path=field, expected_value="x"
        )

    first = _scenario("out_of_order_action", "c1", required_evidence=evidence("status"))
    twin = _scenario("skip_mandatory_step", "c2", required_evidence=evidence("offer_status"))

    assert len(merge_same_attack([first, twin])) == 1


def test_precondition_that_only_mentions_the_value_in_a_negation_is_not_an_equal_oracle() -> None:
    draft = _draft(
        preconditions=["وضعیت پرونده هنوز active نشده است"],
        required_evidence=RequiredEvidence(
            evidence_type="state_is", description="d", field_path="status", expected_value="active"
        ),
    )

    assert not oracle_equals_precondition(draft)
