"""Canonical symbol enforcement, projection guards, and GR chunk splitting."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.analysis_intake import AnalysisIntake
from bast_agent.domain.blocks import Block
from bast_agent.domain.claim_review import PolicyDraftItem
from bast_agent.domain.document_review import EvidenceSpan, SourceClaim, WindowAnswer, WindowAudit
from bast_agent.domain.policy import FactEquals, PolicyClaim, PolicyScope, RolesRequired
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot, SourceReviewAudit
from bast_agent.domain.symbol_inventory import SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.global_review import GlobalReviewer, confirmed_policy_revisions
from bast_agent.modules.doc_analysis.policy_canonical import (
    build_canonical_vocabulary,
    canonicalize_draft_item,
    is_canonical_policy,
    noncanonical_reviewable_ids,
)
from bast_agent.modules.doc_analysis.policy_drafting import (
    apply_policy_drafts,
    encode_policy_drafts,
)
from bast_agent.modules.doc_analysis.policy_projection import compile_policy
from bast_agent.modules.doc_analysis.source_snapshot import build_source_snapshot
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.unit


def _block(block_id: str, text: str) -> tuple[Block, EvidenceSpan]:
    b = Block(
        id=block_id,
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
    )
    span = EvidenceSpan(
        block_id=block_id, start=0, end=len(text), evidence_hash=f"sha256:{sha256_hex(text)}"
    )
    return b, span


def _symbols() -> tuple[SymbolOccurrence, ...]:
    return (
        SymbolOccurrence(
            candidate_id="c_e1",
            kind="entities",
            local_id="s07_p01_entity_01",
            name="حساب",
            aliases=("account",),
            source_blocks=("b1",),
            occurrences=("b1",),
        ),
        SymbolOccurrence(
            candidate_id="c_r1",
            kind="business_roles",
            local_id="s01_p01_role_01",
            name="مشتری",
            aliases=("customer",),
            source_blocks=("b1",),
            occurrences=("b1",),
        ),
    )


def test_canonicalize_maps_aliases_and_rejects_invented_ids() -> None:
    vocab = build_canonical_vocabulary(_symbols())
    good = PolicyDraftItem(
        claim_id="c1",
        effect="allow",
        resource_id="account",
        action="read",
        roles=("customer",),
        unrepresented=(),
    )
    resolved = canonicalize_draft_item(good, vocab)
    assert resolved is not None
    assert resolved.resource_id == "s07_p01_entity_01"
    assert resolved.roles == ("s01_p01_role_01",)

    bad = PolicyDraftItem(
        claim_id="c2",
        effect="allow",
        resource_id="account_and_transaction",
        action="read",
        roles=("branch_staff",),
        unrepresented=(),
    )
    assert canonicalize_draft_item(bad, vocab) is None


def test_noncanonical_sr_draft_is_reencoded_or_cleared() -> None:
    block, span = _block("b1", "مشتری فقط حساب‌های خودش را می‌بیند.")
    bad_policy = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="account", action="view"),
        effect="allow",
        predicates=(RolesRequired(roles=("customer",), mode="any"),),
        evidence=(span,),
    )
    claim = SemanticClaim(
        claim_id="c1",
        revision=1,
        text=block.text,
        evidence=(span,),
        semantic_status="provisional",
        relevance="permission",
        encoding_status="structured",
        policy=bad_policy,
    )
    source = SourceReviewAudit(
        run_id="r1",
        document_hash="d1",
        intake_digest="i1",
        prompt_hash="p1",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="s1", claims=(claim,)),
        reviewable_policy_ids=("c1",),
    )
    syms = _symbols()
    reencode = noncanonical_reviewable_ids(source, syms)
    assert reencode == frozenset({"c1"})
    assert not is_canonical_policy(bad_policy, build_canonical_vocabulary(syms))

    class Provider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "claim_id": "c1",
                            "effect": "allow",
                            "resource_id": "s07_p01_entity_01",
                            "action": "read",
                            "roles": ["s01_p01_role_01"],
                            "facts": [{"fact": "actor_is_owner", "expected": True}],
                            "unrepresented": [],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="m", model_version="v1", duration_ms=0
            )

    batches = encode_policy_drafts(
        source, (block,), Provider(), extra_ids=reencode, vocabulary=(syms, ())
    )
    updated = apply_policy_drafts(source, batches, reencode_ids=reencode)
    assert updated[0].policy is not None
    assert updated[0].policy.scope.resource_id == "s07_p01_entity_01"

    # If re-encoding produces no proposal, the non-canonical inline policy is cleared
    cleared = apply_policy_drafts(source, (), reencode_ids=reencode)
    assert cleared[0].policy is None
    assert cleared[0].encoding_status == "unresolved"


def test_projection_blocks_empty_allow_and_dropped_owner_or_branch_scope() -> None:
    b_ntf, s_ntf = _block("b1", "اعلان‌ها خصوصی‌اند: هر کاربر فقط اعلان‌های خودش را می‌بیند.")
    b_pub, s_pub = _block("b2", "فهرست شعب عمومی است و بدون احراز هویت قابل مشاهده است.")
    b_br, s_br = _block("b3", "تنها مدیر شعبه می‌تواند حساب مشتریان شعبهٔ خودش را مسدود کند.")

    def _snap(cid: str, span: EvidenceSpan, policy: PolicyClaim) -> SemanticSnapshot:
        return SemanticSnapshot(
            snapshot_id="s",
            claims=(
                SemanticClaim(
                    claim_id=cid,
                    revision=1,
                    text="t",
                    evidence=(span,),
                    semantic_status="supported",
                    encoding_status="structured",
                    relevance="permission",
                    policy=policy,
                ),
            ),
        )

    # Empty allow on private notification rule -> blocked
    p_ntf = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="n", action="read"),
        effect="allow",
        evidence=(s_ntf,),
    )
    res_ntf = compile_policy(
        _snap("c1", s_ntf, p_ntf), source_complete=True, source_blocks=(b_ntf,)
    )
    assert not res_ntf.claims
    assert res_ntf.uncertainties[0].reason == "unconditional_allow_unverified"

    # Empty allow on explicitly public rule -> compiled
    p_pub = PolicyClaim(
        claim_id="c2",
        revision=1,
        scope=PolicyScope(resource_id="br", action="read"),
        effect="allow",
        evidence=(s_pub,),
    )
    res_pub = compile_policy(
        _snap("c2", s_pub, p_pub), source_complete=True, source_blocks=(b_pub,)
    )
    assert len(res_pub.claims) == 1

    # Branch manager freeze without same_branch predicate -> blocked
    p_br_bad = PolicyClaim(
        claim_id="c3",
        revision=1,
        scope=PolicyScope(resource_id="acc", action="freeze"),
        effect="allow",
        predicates=(RolesRequired(roles=("r4",), mode="any"),),
        evidence=(s_br,),
    )
    res_br_bad = compile_policy(
        _snap("c3", s_br, p_br_bad), source_complete=True, source_blocks=(b_br,)
    )
    assert not res_br_bad.claims
    assert res_br_bad.uncertainties[0].reason == "ownership_or_branch_scope_unrepresented"

    # Branch manager freeze WITH same_branch predicate -> compiled
    p_br_ok = p_br_bad.model_copy(
        update={
            "predicates": (
                RolesRequired(roles=("r4",), mode="any"),
                FactEquals(fact="actor_is_in_same_branch", expected=True),
            )
        }
    )
    res_br_ok = compile_policy(
        _snap("c3", s_br, p_br_ok), source_complete=True, source_blocks=(b_br,)
    )
    assert len(res_br_ok.claims) == 1


def test_global_reviewer_splits_invalid_answer_chunk() -> None:
    b1, s1 = _block("b1", "قانون اول.")
    b2, s2 = _block("b2", "قانون دوم.")
    c1 = SemanticClaim(claim_id="c1", revision=1, text=b1.text, evidence=(s1,))
    c2 = SemanticClaim(claim_id="c2", revision=1, text=b2.text, evidence=(s2,))
    sym = SymbolOccurrence(
        candidate_id="r1",
        kind="business_roles",
        local_id="r1",
        name="مشتری",
        aliases=(),
        source_blocks=("b1",),
        occurrences=("b1",),
    )

    class SplitReviewer:
        def __init__(self) -> None:
            self.sizes: list[int] = []

        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            claims = payload.get("policy_claims", [])
            self.sizes.append(len(claims))
            if len(claims) == 2:
                # Simulate bad response on full chunk (no valid confirmations + bad issue)
                parsed = request.response_schema.model_validate(
                    {
                        "issues": [
                            {
                                "kind": "conflict",
                                "candidate_ids": ["UNKNOWN_ID"],
                                "reason": "bad",
                                "evidence": [s1.model_dump(mode="json")],
                                "alternatives": [],
                            }
                        ],
                        "policy_confirmations": [],
                    }
                )
            else:
                cl = claims[0]
                parsed = request.response_schema.model_validate(
                    {
                        "issues": [],
                        "policy_confirmations": [
                            {
                                "claim_id": cl["claim_id"],
                                "revision": cl["revision"],
                                "evidence": cl["evidence"],
                            }
                        ],
                    }
                )
            return LlmResponse(
                parsed=parsed, raw_text="", model="m", model_version="v1", duration_ms=0
            )

    rev = SplitReviewer()
    audits = GlobalReviewer(rev, FakeClock(), max_calls=5).review(
        (sym,), (b1, b2), policy_claims=(c1, c2)
    )
    assert rev.sizes == [2, 1, 1]
    assert confirmed_policy_revisions(audits) == {("c1", 1), ("c2", 1)}


def test_projection_allows_same_branch_for_own_branch_and_all_branches_clause() -> None:
    b_br, s_br = _block(
        "b1", "ارزیاب وثیقه فقط درباره‌ی وثیقه‌های پرونده‌های شعبه‌ی خودش تصمیم می‌گیرد."
    )
    b_all, s_all = _block(
        "b2",
        "کارکنان شعبه فقط پرونده‌های شعبه‌ی خودشان را می‌بینند. "
        "مدیر منطقه و ممیز همه‌ی شعبه‌ها را می‌بینند.",
    )
    p_br = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="e2", action="review"),
        effect="allow",
        predicates=(
            RolesRequired(roles=("r3",), mode="any"),
            FactEquals(fact="actor_is_in_same_branch", expected=True),
        ),
        evidence=(s_br,),
    )
    p_all = PolicyClaim(
        claim_id="c2",
        revision=1,
        scope=PolicyScope(resource_id="e1", action="read"),
        effect="allow",
        predicates=(RolesRequired(roles=("r5", "r7"), mode="any"),),
        evidence=(s_all,),
    )
    snap = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="c1",
                revision=1,
                text=b_br.text,
                evidence=(s_br,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=p_br,
            ),
            SemanticClaim(
                claim_id="c2",
                revision=1,
                text="مدیر منطقه و ممیز همه‌ی شعبه‌ها را می‌بینند.",
                evidence=(s_all,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=p_all,
            ),
        ),
    )
    res = compile_policy(snap, source_complete=True, source_blocks=(b_br, b_all))
    assert len(res.claims) == 2
    assert not res.uncertainties


def test_projection_blocks_overbroad_empty_deny_on_self_modification() -> None:
    b_self, s_self = _block("b1", "کاربر نقش یا شعبهٔ خودش را تغییر نمی‌دهد.")
    b_imm, s_imm = _block("b2", "تراکنش‌ها تغییرناپذیرند و هرگز حذف نمی‌شوند.")
    p_self = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="u", action="update"),
        effect="deny",
        evidence=(s_self,),
    )
    p_imm = PolicyClaim(
        claim_id="c2",
        revision=1,
        scope=PolicyScope(resource_id="tx", action="delete"),
        effect="deny",
        evidence=(s_imm,),
    )
    snap = SemanticSnapshot(
        snapshot_id="s",
        claims=(
            SemanticClaim(
                claim_id="c1",
                revision=1,
                text=b_self.text,
                evidence=(s_self,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=p_self,
            ),
            SemanticClaim(
                claim_id="c2",
                revision=1,
                text=b_imm.text,
                evidence=(s_imm,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=p_imm,
            ),
        ),
    )
    res = compile_policy(snap, source_complete=True, source_blocks=(b_self, b_imm))
    assert [c.claim_id for c in res.claims] == ["c2"]
    assert res.uncertainties[0].reason == "unconditional_deny_unverified"


@pytest.mark.parametrize(
    "text",
    [
        "اطلاعات هویتی مراجعه‌کننده عمومی نیست.",
        "شناسهٔ کاربر در پاسخ عمومی، اطلاعات تماس او را مشخص نمی‌کند.",
        "گزارش عمومی اطلاعات تماس مراجعه‌کننده را نمایش نمی‌دهد.",
    ],
)
def test_public_visibility_restriction_does_not_deny_every_read(text: str) -> None:
    block, cited = _block("b1", text)
    policy = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="visitor", action="read"),
        effect="deny",
        evidence=(cited,),
    )

    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id=policy.claim_id,
                revision=policy.revision,
                text=block.text,
                evidence=(cited,),
                semantic_status="supported",
                encoding_status="structured",
                relevance="permission",
                policy=policy,
            ),
        ),
    )
    projection = compile_policy(snapshot, source_complete=True, source_blocks=(block,))

    assert not projection.claims
    assert projection.uncertainties[0].scope == policy.scope


def test_source_snapshot_normalizes_colon_leadin_to_other() -> None:
    _, span = _block("b1", "سقف اعتبار هر مشتری بر پایه‌ی رتبه‌ی اعتباری او تعیین می‌شود:")
    audit = WindowAudit(
        target=span,
        outcome="reviewed",
        answer=WindowAnswer(
            disposition="claims",
            claims=(
                SourceClaim(
                    text="سقف اعتبار هر مشتری بر پایه‌ی رتبه‌ی اعتباری او تعیین می‌شود:",
                    kind="rule",
                    evidence=(span,),
                    semantic_status="provisional",
                    relevance="permission",
                    encoding_status="unresolved",
                    policy_draft=None,
                ),
            ),
        ),
    )
    intake = AnalysisIntake(run_id="r", document_hash="d", inputs={}, blocks=(), candidates=())
    snap = build_source_snapshot(intake, (audit,))
    assert snap.snapshot.claims[0].relevance == "other"
    assert snap.snapshot.claims[0].semantic_status == "supported"
    assert snap.encodable_policy_ids == ()


def test_nonidentifying_public_identifier_is_not_a_blanket_field_denial() -> None:
    block, cited = _block("b1", "شناسهٔ پرونده در پاسخ عمومی، مالک را مشخص نمی‌کند.")
    policy = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="record", action="read", field_id="identifier"),
        effect="deny",
        evidence=(cited,),
        predicates=(FactEquals(fact="response_is_public", expected=True),),
    )
    claim = SemanticClaim(
        claim_id=policy.claim_id,
        revision=policy.revision,
        text=block.text,
        evidence=(cited,),
        semantic_status="supported",
        encoding_status="structured",
        relevance="permission",
        policy=policy,
    )

    projection = compile_policy(
        SemanticSnapshot(snapshot_id="s", claims=(claim,)),
        source_complete=True,
        source_blocks=(block,),
    )

    [compiled] = projection.claims
    assert compiled.scope == policy.scope
    assert compiled.predicates == (
        FactEquals(fact="response_is_public", expected=True),
        FactEquals(fact="reveals_owner_identity", expected=True),
    )


@pytest.mark.parametrize("quoted_state", ["archived", "retired"])
def test_public_listing_deny_preserves_the_documented_audience_and_state(
    quoted_state: str,
) -> None:
    block, cited = _block(
        "b1", f"محصول با وضعیت `{quoted_state}` در فهرست عمومی نمایش داده نمی‌شود."
    )
    policy = PolicyClaim(
        claim_id="c1",
        revision=1,
        scope=PolicyScope(resource_id="product", action="read"),
        effect="deny",
        evidence=(cited,),
        predicates=(FactEquals(fact="state", expected="archived"),),
    )
    snapshot = SemanticSnapshot(
        snapshot_id="test",
        claims=(
            SemanticClaim(
                claim_id=policy.claim_id,
                revision=1,
                text=block.text,
                evidence=(cited,),
                relevance="permission",
                semantic_status="supported",
                encoding_status="structured",
                policy=policy,
            ),
        ),
    )

    projection = compile_policy(snapshot, source_complete=True, source_blocks=(block,))

    if quoted_state != "archived":
        assert not projection.claims
        assert projection.uncertainties[0].reason == "unconditional_deny_unverified"
        return
    [compiled] = projection.claims
    assert compiled.scope == PolicyScope(resource_id="product", action="list")
    assert set(compiled.predicates) == {
        FactEquals(fact="state", expected="archived"),
        FactEquals(fact="response_is_public", expected=True),
    }
    assert compiled.evidence == (cited,)
