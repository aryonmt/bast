"""Concurrent bounded scheduling for source review batches."""

from __future__ import annotations

from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from bast_agent.domain.document_review import WindowAudit
    from bast_agent.modules.doc_analysis.source_review import _ReviewJob as ReviewJob
    from bast_agent.ports.clock import Clock

_MAX_CALLS = 16
_MAX_WORKERS = 3
_RETRY_BATCH_SIZE = 20


def review_batches(  # noqa: C901 - coordinates cancellation and bounded dispatch
    prepared_batches: Sequence[tuple[ReviewJob, ...]],
    audits: list[WindowAudit | None],
    clock: Clock,
    max_seconds: float,
    *,
    cancelled: Callable[[], bool] | None,
    call_batch: Callable[[Sequence[ReviewJob], int], tuple[WindowAudit, ...]],
) -> None:
    """Dispatch prepared batches and preserve outcomes under cancellation and budgets."""
    batches = deque(prepared_batches)
    started = clock.monotonic()
    calls, stopped = 0, False

    def _can_send() -> bool:
        return (
            not stopped
            and not (cancelled and cancelled())
            and calls < _MAX_CALLS
            and clock.monotonic() - started < max_seconds
        )

    in_flight: dict[Future[tuple[WindowAudit, ...]], tuple[ReviewJob, ...]] = {}
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        while batches or in_flight:
            while batches and len(in_flight) < _MAX_WORKERS:
                if not _can_send():
                    stopped = True
                    break
                batch = batches.popleft()
                calls += 1
                in_flight[pool.submit(call_batch, batch, calls)] = batch
            if stopped:
                for job in (item for batch in batches for item in batch):
                    audits[job.index] = job.audit("not_sent")
                batches.clear()
            done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            for future in done:
                batch = in_flight.pop(future)
                batch_audits = future.result()
                if _can_send() and _should_split(batch_audits):
                    mid = len(batch) // 2
                    batches.appendleft(batch[mid:])
                    batches.appendleft(batch[:mid])
                    continue
                retry_jobs: list[ReviewJob] = []
                for job, audit in zip(batch, batch_audits, strict=True):
                    audits[job.index] = audit
                    if audit.outcome == "invalid_answer":
                        retry_jobs.append(job)
                if _can_send() and 0 < len(retry_jobs) < len(batch):
                    for offset in range(0, len(retry_jobs), _RETRY_BATCH_SIZE):
                        batches.append(tuple(retry_jobs[offset : offset + _RETRY_BATCH_SIZE]))


def _should_split(audits: Sequence[WindowAudit]) -> bool:
    return len(audits) > 1 and all(
        audit.outcome in {"provider_error", "invalid_answer"} for audit in audits
    )
