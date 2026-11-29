"""Unit tests for ``HttpxTargetProbe``: GET only, pinned to the allowlisted origin, no redirects.

``httpx.MockTransport`` replaces the network, so these tests are offline.
"""

from collections.abc import Callable

import httpx
import pytest

from bast_agent.adapters.http.target_probe import HttpxTargetProbe

pytestmark = pytest.mark.unit

BASE = "http://127.0.0.1:8081"


def _probe(
    handler: Callable[[httpx.Request], httpx.Response],
) -> HttpxTargetProbe:
    return HttpxTargetProbe(
        base_url=BASE,
        transport=httpx.MockTransport(handler),
    )


def test_probe_sends_a_get_to_the_base_url_plus_path():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    assert _probe(handler).get("/health").status == 200
    assert [r.method for r in seen] == ["GET"]
    assert str(seen[0].url) == f"{BASE}/health"


def test_probe_refuses_an_absolute_url_or_a_path_without_a_leading_slash():
    probe = _probe(lambda request: httpx.Response(200))

    with pytest.raises(ValueError, match="path"):
        probe.get("http://evil.example/x")
    with pytest.raises(ValueError, match="path"):
        probe.get("health")


def test_probe_does_not_follow_redirects_so_it_cannot_leave_the_target():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://evil.example/"})

    assert _probe(handler).get("/moved").status == 302


def test_probe_sends_the_bearer_token_when_one_is_given():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    probe = HttpxTargetProbe(
        base_url=BASE, bearer_token="tok-123", transport=httpx.MockTransport(handler)
    )
    probe.get("/api/v1/loans")
    assert seen[0].headers["authorization"] == "Bearer tok-123"


def test_connection_errors_are_raised_as_oserror_without_the_token():
    def handler(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    probe = HttpxTargetProbe(
        base_url=BASE, bearer_token="tok-123", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(OSError) as info:
        probe.get("/health")
    assert "tok-123" not in str(info.value)


def test_response_body_is_never_kept():
    probe = _probe(lambda request: httpx.Response(200, text="secret body"))
    result = probe.get("/health")
    assert not hasattr(result, "body")


def test_get_json_returns_the_parsed_document_for_a_json_answer():
    probe = _probe(lambda request: httpx.Response(200, json={"openapi": "3.0.0", "paths": {}}))
    assert probe.get_json("/openapi.json") == {"openapi": "3.0.0", "paths": {}}


def test_get_json_refuses_a_body_larger_than_the_cap():
    big: dict[str, object] = {"paths": {f"/p{i}": {"get": {}} for i in range(20000)}}
    probe = HttpxTargetProbe(
        base_url=BASE,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=big)),
        max_body_bytes=1_000,
    )
    with pytest.raises(ValueError, match="too large"):
        probe.get_json("/openapi.json")


def test_get_json_refuses_a_non_json_answer():
    probe = _probe(lambda request: httpx.Response(200, text="<html>not json</html>"))
    with pytest.raises(ValueError, match="not JSON"):
        probe.get_json("/openapi.json")
