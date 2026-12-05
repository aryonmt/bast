"""Permission projection never makes unwarranted definite decisions."""

import pytest

from bast_agent.domain.blocks import Block, DocumentBlocks
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.policy import (
    AnyOf,
    ClosedRoles,
    Effect,
    FactEquals,
    PolicyClaim,
    PolicyQuery,
    PolicyScope,
    PolicyUncertainty,
    PredicateGroup,
    Quantity,
    QuantityCompare,
    RolesRequired,
)
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.policy_evaluation import PermissionPolicy

pytestmark = pytest.mark.unit

SOURCE = DocumentBlocks(
    run_id="r",
    document_hash="h",
    document_bytes=4,
    unicode_policy_version="1",
    blocks=[
        Block(
            id="b",
            type="paragraph",
            text="rule",
            section_no="1",
            block_no="1",
            line_start=1,
            line_end=1,
            source_start_byte=0,
            source_end_byte=4,
        )
    ],
)
EVIDENCE = (
    EvidenceSpan(block_id="b", start=0, end=4, evidence_hash=f"sha256:{sha256_hex('rule')}"),
)
SCOPE = PolicyScope(resource_id="order", action="read")


def claim(claim_id: str, effect: Effect, *, conditional: bool = False) -> PolicyClaim:
    return PolicyClaim(
        claim_id=claim_id,
        revision=1,
        scope=SCOPE,
        effect=effect,
        evidence=EVIDENCE,
        predicates=(FactEquals(fact="owner", expected=True),) if conditional else (),
    )


@pytest.mark.parametrize(
    ("claims", "facts", "value", "reason"),
    [
        ((), {}, "unknown", "no_documented_rule"),
        ((claim("a", "allow"),), {}, "allow", "explicit_allow"),
        (
            (claim("a", "allow", conditional=True),),
            {"owner": False},
            "unknown",
            "no_applicable_rule",
        ),
        ((claim("a", "allow", conditional=True),), {}, "unknown", "missing_facts"),
        ((claim("a", "allow"), claim("b", "deny")), {}, "unknown", "conflict"),
        (
            (claim("a", "allow"), claim("b", "deny", conditional=True)),
            {},
            "unknown",
            "missing_facts",
        ),
    ],
)
def test_policy_truth_table(
    claims: tuple[PolicyClaim, ...],
    facts: dict[str, bool | int | str | Quantity],
    value: str,
    reason: str,
) -> None:
    result = PermissionPolicy(claims, source=SOURCE).decide(PolicyQuery(scope=SCOPE, facts=facts))
    assert (result.value, result.reason) == (value, reason)


def test_unresolved_scope_blocks_only_related_family() -> None:
    other = PolicyScope(resource_id="invoice", action="read")
    issue = PolicyUncertainty(scope=other, reason="unknown exception", evidence=EVIDENCE)
    policy = PermissionPolicy((claim("a", "allow"),), source=SOURCE, uncertainties=(issue,))
    assert policy.decide(PolicyQuery(scope=SCOPE)).value == "allow"
    assert policy.decide(PolicyQuery(scope=other)).reason == "unresolved_policy"


def test_multiple_roles_obey_any_and_all() -> None:
    rule = claim("a", "allow").model_copy(
        update={"predicates": (RolesRequired(roles=("manager", "approver"), mode="all"),)}
    )
    policy = PermissionPolicy((rule,), source=SOURCE)
    assert policy.decide(PolicyQuery(scope=SCOPE, actor_roles=("manager",))).value == "unknown"
    assert (
        policy.decide(PolicyQuery(scope=SCOPE, actor_roles=("manager", "approver"))).value
        == "allow"
    )


@pytest.mark.parametrize(
    ("amount", "unit", "expected"),
    [
        (9, "toman", "allow"),
        (10, "toman", "unknown"),
        (11, "toman", "unknown"),
        (9, "rial", "unknown"),
    ],
)
def test_numeric_boundaries_require_same_unit(amount: int, unit: str, expected: str) -> None:
    rule = claim("a", "allow").model_copy(
        update={
            "predicates": (
                QuantityCompare(
                    fact="amount", operator="lt", threshold=Quantity(value=10, unit="toman")
                ),
            )
        }
    )
    result = PermissionPolicy((rule,), source=SOURCE).decide(
        PolicyQuery(scope=SCOPE, facts={"amount": Quantity(value=amount, unit=unit)})
    )
    assert result.value == expected


def test_explicit_allow_prevails_over_evidenced_closed_role_exclusion() -> None:
    restricted = claim("a", "allow").model_copy(
        update={"closed_roles": ClosedRoles(universe=("manager", "staff"), allowed=("manager",))}
    )
    exception = claim("b", "allow").model_copy(
        update={"predicates": (RolesRequired(roles=("staff",), mode="any"),)}
    )
    query = PolicyQuery(scope=SCOPE, actor_roles=("staff",))
    assert PermissionPolicy((restricted,), source=SOURCE).decide(query).value == "deny"
    assert PermissionPolicy((restricted, exception), source=SOURCE).decide(query).value == "allow"


@pytest.mark.parametrize(
    ("roles", "facts", "expected"),
    [
        (("staff",), {"published": True}, "deny"),
        (("manager",), {"published": True}, "allow"),
        (("staff",), {"published": False}, "unknown"),
        (("staff",), {}, "unknown"),
        (("unlisted",), {"published": True}, "unknown"),
    ],
)
def test_closed_role_exclusion_survives_the_redundant_role_predicate(
    roles: tuple[str, ...], facts: dict[str, bool | int | str | Quantity], expected: str
) -> None:
    rule = claim("a", "allow").model_copy(
        update={
            "closed_roles": ClosedRoles(universe=("manager", "staff"), allowed=("manager",)),
            "predicates": (
                RolesRequired(roles=("manager",), mode="any"),
                FactEquals(fact="published", expected=True),
            ),
        }
    )
    result = PermissionPolicy((rule,), source=SOURCE).decide(
        PolicyQuery(scope=SCOPE, actor_roles=roles, facts=facts)
    )
    assert result.value == expected


def test_unresolved_opposite_rule_prevents_definitive_deny() -> None:
    deny = claim("a", "deny")
    allow = claim("b", "allow", conditional=True)
    result = PermissionPolicy((deny, allow), source=SOURCE).decide(PolicyQuery(scope=SCOPE))
    assert result.value == "unknown"
    assert result.missing_facts == ("owner",)


def test_incomplete_global_source_blocks_otherwise_definite_result() -> None:
    policy = PermissionPolicy((claim("a", "allow"),), source=SOURCE, global_incomplete=True)
    result = policy.decide(PolicyQuery(scope=SCOPE))
    assert result.value == "unknown"
    assert result.reason == "incomplete_source_review"


@pytest.mark.parametrize(
    ("roles", "facts", "value", "reason"),
    [
        (("manager",), {"state": "draft"}, "deny", "violated_precondition"),
        (("manager",), {"state": "submitted"}, "allow", "explicit_allow"),
        (("manager",), {}, "unknown", "missing_facts"),
        (("staff",), {"state": "submitted"}, "unknown", "no_applicable_rule"),
    ],
)
def test_necessary_state_restricts_grants_without_creating_one(
    roles: tuple[str, ...], facts: dict[str, bool | int | str | Quantity], value: str, reason: str
) -> None:
    grant = claim("a", "allow").model_copy(
        update={"predicates": (RolesRequired(roles=("manager",), mode="any"),)}
    )
    guard = PolicyClaim(
        claim_id="state",
        revision=1,
        scope=SCOPE,
        effect="require",
        evidence=EVIDENCE,
        predicates=(FactEquals(fact="state", expected="submitted"),),
    )
    result = PermissionPolicy((grant, guard), source=SOURCE).decide(
        PolicyQuery(scope=SCOPE, actor_roles=roles, facts=facts)
    )
    assert (result.value, result.reason) == (value, reason)


@pytest.mark.parametrize(
    ("roles", "facts", "value"),
    [
        (("owner",), {"owner": True}, "allow"),
        (("owner",), {"owner": False}, "deny"),
        (("owner",), {}, "unknown"),
        (("reviewer",), {}, "allow"),
        (("staff",), {}, "deny"),
        (None, {}, "unknown"),
    ],
)
def test_exclusive_alternatives_keep_ownership_tied_to_its_role(
    roles: tuple[str, ...] | None, facts: dict[str, bool | int | str | Quantity], value: str
) -> None:
    rule = PolicyClaim(
        claim_id="owner-access",
        revision=1,
        scope=SCOPE,
        effect="allow_only",
        evidence=EVIDENCE,
        predicates=(
            AnyOf(
                alternatives=(
                    PredicateGroup(
                        predicates=(
                            RolesRequired(roles=("owner",), mode="any"),
                            FactEquals(fact="owner", expected=True),
                        )
                    ),
                    PredicateGroup(predicates=(RolesRequired(roles=("reviewer",), mode="any"),)),
                )
            ),
        ),
    )
    saved = PolicyClaim.model_validate_json(rule.model_dump_json())
    query = PolicyQuery(scope=SCOPE, actor_roles=roles, facts=facts)

    decision = PermissionPolicy((saved,), source=SOURCE).decide(query)

    assert decision.value == value
    if roles == ("owner",) and not facts:
        assert decision.missing_facts == ("owner",)


def test_one_rule_can_cover_two_fields_without_covering_the_whole_resource() -> None:
    record = PolicyClaim(
        claim_id="two-fields",
        revision=1,
        scope=SCOPE,
        field_ids=("email", "phone"),
        effect="deny",
        evidence=EVIDENCE,
    )
    saved = PolicyClaim.model_validate_json(record.model_dump_json())
    policy = PermissionPolicy((saved,), source=SOURCE)

    for field in ("email", "phone", "address", None):
        query = PolicyQuery(scope=SCOPE.model_copy(update={"field_id": field}))
        decision = policy.decide(query)
        if field in {"email", "phone"}:
            assert decision.value == "deny"
            assert decision.claims == (record,)
        else:
            assert decision.value == "unknown"
