"""FastAPI application factory for the Business-Aware Security Testing Agent service."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from fastapi import FastAPI

from bast_agent.adapters.http.target_probe import HttpxTargetProbe
from bast_agent.entrypoints.api.auth import make_bearer_auth
from bast_agent.entrypoints.api.errors import register_exception_handlers
from bast_agent.entrypoints.api.openapi_fetch import fetch_openapi
from bast_agent.entrypoints.api.routes_runs import build_runs_router
from bast_agent.entrypoints.api.run_manager import RunManager, RunManagerDeps, TargetInputsFactory
from bast_agent.entrypoints.api.validation import ValidatedTarget, parse_allowlist
from bast_agent.entrypoints.bootstrap import build_runner, build_runtime
from bast_agent.entrypoints.settings import Settings, environment_snapshot
from bast_agent.kernel.redaction import redact
from bast_agent.modules.default_stages import TargetInputs
from bast_agent.ports.target_probe import TargetProbe

OPENAPI_FETCH_TIMEOUT_SECONDS = 2.0

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    import threading

    from bast_agent.ports.clock import Clock
    from bast_agent.ports.id_source import IdSource
    from bast_agent.ports.llm_provider import LlmProvider


def create_app(
    settings: Settings | None = None,
    *,
    llm: LlmProvider | None = None,
    clock: Clock | None = None,
    ids: IdSource | None = None,
    env: Mapping[str, str] | None = None,
    probe_factory: ProbeFactory | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application.

    Fails fast if ``BAST_SERVICE_TOKEN`` is empty. Reconciles any runs left in
    ``QUEUED`` or ``RUNNING`` from a previous process by marking them ``ABORTED``.

    Args:
        settings: Optional pre-built ``Settings`` (loaded from env if omitted).
        llm: Optional ``LlmProvider`` override for offline testing.
        clock: Optional ``Clock`` override for deterministic tests.
        ids: Optional ``IdSource`` override for deterministic tests.
        env: Optional environment mapping for secret-variable existence checks.
        probe_factory: Builds the GET-only probe of a run's target (tests inject a fake).

    Returns:
        Configured FastAPI application instance.

    Raises:
        ValueError: If ``BAST_SERVICE_TOKEN`` is empty or an allowlist entry is invalid.
    """
    cfg = settings or Settings()
    token = cfg.service_token.get_secret_value().strip()
    if not token:
        msg = "BAST_SERVICE_TOKEN must be configured and non-empty to start the API service."
        raise ValueError(msg)

    allowlist = parse_allowlist(cfg.target_allowlist)
    env_map: Mapping[str, str] = environment_snapshot() if env is None else env
    runtime = build_runtime(cfg, clock=clock, ids=ids)
    manager = RunManager(
        runs_root=cfg.runs_root,
        deps=RunManagerDeps(
            store=runtime.store,
            clock=runtime.clock,
            ids=runtime.ids,
            redact=lambda value: redact(value, cfg.secret_values()),
            runner_factory=lambda inputs: build_runner(runtime, llm=llm, target=inputs),
            target_inputs_factory=_target_inputs_factory(probe_factory, env_map),
        ),
    )
    manager.reconcile_interrupted_runs()

    app = FastAPI(title="Business-Aware Security Testing Agent", version="0.1.0")
    register_exception_handlers(app)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        """Unauthenticated liveness probe."""
        return {"status": "ok"}

    runs_router = build_runs_router(
        manager=manager,
        allowlist=allowlist,
        password_env_prefix=cfg.password_env_prefix,
        target_token_env_prefix=cfg.target_token_env_prefix,
        max_document_bytes=cfg.max_document_bytes,
        auth_dep=make_bearer_auth(token),
        env=env_map,
    )
    app.include_router(runs_router)
    return app


ProbeFactory = Callable[[str, str | None], TargetProbe]


def _default_probe_factory(base_url: str, bearer_token: str | None) -> TargetProbe:
    return HttpxTargetProbe(base_url, bearer_token=bearer_token)


def _target_inputs_factory(
    probe_factory: ProbeFactory | None,
    env: Mapping[str, str] | None,
    *,
    timeout_seconds: float = OPENAPI_FETCH_TIMEOUT_SECONDS,
) -> TargetInputsFactory:
    """Build stage-8 inputs for one run: a GET-only probe and the run's OpenAPI document."""
    make_probe = probe_factory or _default_probe_factory

    def build(
        target: ValidatedTarget,
        token_env: str | None,
        cancel_event: threading.Event,
    ) -> TargetInputs | None:
        token = (env or {}).get(token_env) if token_env else None
        probe = make_probe(target.base_url, token)
        openapi = fetch_openapi(
            probe,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
        )
        return TargetInputs(probe=probe, openapi=openapi)

    return build
