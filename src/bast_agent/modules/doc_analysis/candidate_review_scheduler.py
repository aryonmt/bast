"""Bounded concurrent scheduling for candidate reconciliation."""

from __future__ import annotations

from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from bast_agent.domain.analysis_intake import IntakeCandidate
    from bast_agent.domain.blocks import Block
    from bast_agent.domain.candidate_review import CandidateReviewAudit
    from bast_agent.modules.doc_analysis.candidate_reconciliation import CandidateReviewer

REVIEW_WORKERS = 3
MAX_RELATED_SOURCES = 4
_RETRY_BATCH_SIZE = 20


def review_candidate_groups(  # noqa: C901, PLR0912, PLR0913, PLR0915 - coordinates bounded review queues
    reviewer: CandidateReviewer,
    active: tuple[IntakeCandidate, ...],
    audits: dict[str, CandidateReviewAudit],
    *,
    candidates_model: dict[str, Any],
    index: dict[str, Block],
    claims: dict[str, Any],
    related_sources: Mapping[str, tuple[str, ...]] | None,
    cancelled: Callable[[], bool] | None,
    prompt: str,
) -> None:
    """Schedule independent candidate groups and preserve unsent audits."""
    started = reviewer.clock.monotonic()
    calls = 0
    groups = deque(
        active[offset : offset + reviewer.batch_size]
        for offset in range(0, len(active), reviewer.batch_size)
    )
    with ThreadPoolExecutor(max_workers=REVIEW_WORKERS) as pool:
        pending: dict[Future[dict[str, CandidateReviewAudit]], tuple[IntakeCandidate, ...]] = {}
        while groups or pending:
            while groups and len(pending) < REVIEW_WORKERS and calls < reviewer.max_calls:
                if (
                    cancelled and cancelled()
                ) or reviewer.clock.monotonic() - started >= reviewer.max_seconds:
                    break
                group = groups.popleft()
                payload, spans, eligible = reviewer._prepare(
                    group, candidates_model, index, claims, related_sources or {}
                )
                if not eligible:
                    continue
                if (
                    len(payload.encode("utf-8")) + len(prompt.encode("utf-8"))
                    > reviewer.max_input_bytes
                ):
                    if len(group) > 1:
                        middle = len(group) // 2
                        groups.appendleft(group[middle:])
                        groups.appendleft(group[:middle])
                    continue
                calls += 1
                sent_block_ids = {span.block_id for span in spans}
                sent_claim_ids = {
                    key
                    for key, claim in claims.items()
                    if any(ref.block_id in sent_block_ids for ref in claim.evidence)
                }
                pending[
                    pool.submit(
                        reviewer._call, payload, spans, eligible, sent_claim_ids, batch_id=calls
                    )
                ] = group
            if not pending:
                break
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                group = pending.pop(future)
                responses = future.result()
                if (
                    len(group) > 1
                    and calls < reviewer.max_calls
                    and reviewer.clock.monotonic() - started < reviewer.max_seconds
                    and not (cancelled and cancelled())
                    and responses
                    and all(item.outcome == "provider_error" for item in responses.values())
                ):
                    middle = len(group) // 2
                    groups.appendleft(group[middle:])
                    groups.appendleft(group[:middle])
                    continue
                for candidate in group:
                    if candidate.candidate_id not in responses:
                        continue
                    omitted = tuple(
                        ref
                        for ref in (related_sources or {}).get(candidate.candidate_id, ())
                        if ref not in candidate.source_blocks
                    )[MAX_RELATED_SOURCES:]
                    audit = responses[candidate.candidate_id]
                    assessment = audit.assessment
                    downgraded = bool(
                        omitted and assessment is not None and assessment.status == "supported"
                    )
                    if omitted and assessment is not None:
                        assessment = assessment.model_copy(update={"status": "uncertain"})
                    responses[candidate.candidate_id] = audit.model_copy(
                        update={
                            "assessment": assessment,
                            "omitted_context": omitted,
                            "downgraded_by_omitted_context": downgraded,
                        }
                    )
                audits.update(responses)
                missed = tuple(
                    c
                    for c in group
                    if c.candidate_id in responses
                    and responses[c.candidate_id].outcome == "not_answered"
                )
                if (
                    missed
                    and len(missed) < len(group)
                    and any(a.outcome == "assessed" for a in responses.values())
                    and calls < reviewer.max_calls
                    and reviewer.clock.monotonic() - started < reviewer.max_seconds
                    and not (cancelled and cancelled())
                ):
                    for offset in range(0, len(missed), _RETRY_BATCH_SIZE):
                        groups.append(missed[offset : offset + _RETRY_BATCH_SIZE])
