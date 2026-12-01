"""Stage-8 inputs for a run that has a test system: the GET-only probe and the OpenAPI document.

Shared by the REST API and the debug console, so both probe a target the same way.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping

from bast_agent.adapters.http.target_probe import HttpxTargetProbe
from bast_agent.entrypoints.api.openapi_fetch import fetch_openapi
from bast_agent.entrypoints.api.validation import ValidatedTarget
from bast_agent.modules.default_stages import TargetInputs
from bast_agent.ports.target_probe import TargetProbe

OPENAPI_FETCH_TIMEOUT_SECONDS = 2.0

ProbeFactory = Callable[[str, str | None], TargetProbe]
TargetInputsFactory = Callable[[ValidatedTarget, str | None, threading.Event], TargetInputs | None]


def default_probe_factory(base_url: str, bearer_token: str | None) -> TargetProbe:
    """Return the GET-only HTTP probe of ``base_url``, with the bearer token if one is given."""
    return HttpxTargetProbe(base_url, bearer_token=bearer_token)


def target_inputs_factory(
    probe_factory: ProbeFactory | None,
    env: Mapping[str, str] | None,
    *,
    timeout_seconds: float = OPENAPI_FETCH_TIMEOUT_SECONDS,
) -> TargetInputsFactory:
    """Build stage-8 inputs for one run: a GET-only probe and the run's OpenAPI document."""
    make_probe = probe_factory or default_probe_factory

    def build(
        target: ValidatedTarget,
        token_env: str | None,
        cancel_event: threading.Event,
    ) -> TargetInputs | None:
        """Build the probe and fetch the target's OpenAPI document."""
        token = (env or {}).get(token_env) if token_env else None
        probe = make_probe(target.base_url, token)
        openapi = fetch_openapi(
            probe,
            timeout_seconds=timeout_seconds,
            cancel_event=cancel_event,
        )
        return TargetInputs(probe=probe, openapi=openapi)

    return build
