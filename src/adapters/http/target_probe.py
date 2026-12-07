"""``HttpxTargetProbe``: the ``TargetProbe`` port over HTTP, GET requests only.

Guarantees: only ``GET`` is sent; the path must be a plain absolute path (no scheme or host, so
a request cannot leave the configured base URL); redirects are not followed; ``get`` discards the
body, and ``get_json`` reads it only up to a size cap and keeps just the parsed object; error
messages never contain the bearer token.
"""

import json
from typing import Any, NoReturn

import httpx

from src.ports.target_probe import ProbeResponse

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_BODY_BYTES = 2_000_000


class HttpxTargetProbe:
    """Read-only probe of one test system.

    Args:
        base_url: Origin of the allowlisted test system, for example ``http://127.0.0.1:8081``.
        bearer_token: Optional token sent as ``Authorization: Bearer``; never logged.
        timeout: Seconds to wait for each request.
        transport: Replacement HTTP transport (tests inject ``httpx.MockTransport``).
    """

    def __init__(
        self,
        base_url: str,
        *,
        bearer_token: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    ) -> None:
        """Create the client; no request is sent here."""
        headers = {"Authorization": f"Bearer {bearer_token}"} if bearer_token else {}
        self._client = httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )
        self._token = bearer_token
        self._max_body_bytes = max_body_bytes

    def get(self, path: str) -> ProbeResponse:
        """Send ``GET <base_url><path>`` and return the status without buffering the body.

        Raises:
            ValueError: If ``path`` is not a plain absolute path.
            OSError: If the target cannot be reached (the message never includes the token).
        """
        self._check_path(path)
        try:
            with self._client.stream("GET", path) as response:
                return ProbeResponse(status=response.status_code)
        except httpx.HTTPError as exc:
            self._raise_unreachable(exc)

    def _check_path(self, path: str) -> None:
        if not path.startswith("/") or "://" in path or path.startswith("//"):
            msg = f"probe path must be a plain absolute path, got {path!r}"
            raise ValueError(msg)

    def _raise_unreachable(self, exc: httpx.HTTPError) -> NoReturn:
        reason = type(exc).__name__
        if self._token and self._token in str(exc):
            reason = f"{reason} (details withheld)"
        msg = f"target unreachable: {reason}"
        raise OSError(msg) from None

    def close(self) -> None:
        """Close the underlying HTTP client and release open connections."""
        self._client.close()

    def get_json(self, path: str) -> dict[str, Any]:
        """Send ``GET`` and stream JSON up to ``max_body_bytes`` (used for the OpenAPI document).

        Raises:
            ValueError: If the path is not plain, the body is too large, or it is not a JSON object.
            OSError: If the target cannot be reached.
        """
        self._check_path(path)
        buf = bytearray()
        try:
            with self._client.stream("GET", path) as response:
                for chunk in response.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > self._max_body_bytes:
                        msg = f"answer to {path} is too large (>{self._max_body_bytes} bytes)"
                        raise ValueError(msg)
        except httpx.HTTPError as exc:
            self._raise_unreachable(exc)
        try:
            value = json.loads(bytes(buf))
        except json.JSONDecodeError as exc:
            msg = f"answer to {path} is not JSON"
            raise ValueError(msg) from exc
        if not isinstance(value, dict):
            msg = f"answer to {path} is not a JSON object"
            raise TypeError(msg)
        return value
