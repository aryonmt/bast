"""``FakeTargetProbe``: in-memory ``TargetProbe`` that records every request (no network)."""

from collections.abc import Iterable, Mapping
from typing import Any

from bast_agent.ports.target_probe import ProbeResponse


class FakeTargetProbe:
    """Answers GET requests from a script and records what was asked.

    Args:
        responses: Path -> HTTP status to answer with. Unlisted paths answer 404.
        fail_on: Paths whose request raises ``OSError`` (a network failure).
    """

    def __init__(
        self,
        responses: Mapping[str, int],
        fail_on: Iterable[str] = (),
        documents: Mapping[str, dict[str, Any]] | None = None,
    ) -> None:
        self._responses = dict(responses)
        self._documents = dict(documents or {})
        self._fail_on = set(fail_on)
        self.requested_paths: list[str] = []
        self.methods: set[str] = set()

    def get(self, path: str) -> ProbeResponse:
        """Record the request and return the scripted answer."""
        self.methods.add("GET")
        self.requested_paths.append(path)
        if path in self._fail_on:
            msg = f"connection refused for {path}"
            raise OSError(msg)
        return ProbeResponse(status=self._responses.get(path, 404))

    def get_json(self, path: str) -> dict[str, Any]:
        """Return the document registered for ``path``; record the request."""
        self.methods.add("GET")
        self.requested_paths.append(path)
        return dict(self._documents.get(path, {}))
