"""HTTP routes under ``/v1/runs`` for starting, polling, reporting, and cancelling runs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import PlainTextResponse

from src.entrypoints.api.schemas import (
    CancelRunResponse,
    CreateRunRequest,
    CreateRunResponse,
    RunStatusResponse,
)
from src.entrypoints.api.validation import (
    AllowlistEntry,
    validate_accounts,
    validate_document,
    validate_openapi_url,
    validate_target_token,
    validate_target_url,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence

    from src.entrypoints.api.run_manager import RunManager


def build_runs_router(  # noqa: PLR0913 - keyword-only injected collaborators of one router
    *,
    manager: RunManager,
    allowlist: Sequence[AllowlistEntry],
    password_env_prefix: str,
    target_token_env_prefix: str,
    max_document_bytes: int,
    auth_dep: Callable[..., Awaitable[None]],
    env: Mapping[str, str],
) -> APIRouter:
    """Construct the ``/v1/runs`` router with injected dependencies."""
    router = APIRouter(prefix="/v1", dependencies=[Depends(auth_dep)], tags=["runs"])

    @router.post("/runs", status_code=202, response_model=CreateRunResponse)
    async def create_run(body: CreateRunRequest, response: Response) -> CreateRunResponse:
        """Validate inputs and enqueue a new security testing run."""
        target = validate_target_url(body.target.base_url, allowlist)
        if body.api_docs is not None:
            validate_openapi_url(body.api_docs.openapi_url, target)
        validate_accounts(body.accounts, prefix=password_env_prefix, env=env)
        validate_target_token(body.target.token_env, prefix=target_token_env_prefix, env=env)
        validate_document(body.document.markdown, max_bytes=max_document_bytes)

        status = manager.start_run(body, target)
        response.headers["Location"] = f"/v1/runs/{status.run_id}"
        return CreateRunResponse(run_id=status.run_id, state=status.state)

    @router.get("/runs/{run_id}", response_model=RunStatusResponse)
    async def get_run(run_id: str) -> RunStatusResponse:
        """Return the current status of a run read from its run folder."""
        status = manager.get_status(run_id)
        inputs = manager.get_run_inputs(status.run_id)
        return RunStatusResponse(
            run_id=status.run_id,
            state=status.state,
            stage=status.stage,
            stage_outcomes=status.stage_outcomes,
            started_at=status.started_at,
            finished_at=status.finished_at,
            error_code=status.error_code,
            target=inputs["target"],
            document=inputs["document"],
            build=inputs["build"],
        )

    @router.get("/runs/{run_id}/report")
    async def get_run_report(run_id: str) -> dict[str, Any]:
        """Return the JSON report summary when ready, or 409 ``REPORT_NOT_READY``."""
        return manager.get_report(run_id)

    @router.get("/runs/{run_id}/report.md", response_class=PlainTextResponse)
    async def get_run_report_markdown(run_id: str) -> PlainTextResponse:
        """Return ``final_report.md`` when ready, or 409 ``REPORT_NOT_READY``."""
        return PlainTextResponse(
            content=manager.get_report_markdown(run_id),
            media_type="text/markdown; charset=utf-8",
        )

    @router.post("/runs/{run_id}/cancel", status_code=202, response_model=CancelRunResponse)
    async def cancel_run(run_id: str) -> CancelRunResponse:
        """Request cooperative cancellation of an active run."""
        status = manager.cancel_run(run_id)
        return CancelRunResponse(run_id=status.run_id, state=status.state)

    return router
