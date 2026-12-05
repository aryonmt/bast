"""``TargetProbe`` port: read-only HTTP GET against the allowlisted test system.

Layer: ``ports``. The probe answers only GET requests. Implementations live in ``adapters``.
"""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ProbeResponse:
    """What the target answered to one GET request."""

    status: int


class TargetProbe(Protocol):
    """Sends one GET request to a path of the target and returns its status."""

    def get(self, path: str) -> ProbeResponse:
        """Return the status of ``GET <target><path>``.

        Raises:
            OSError: If the target cannot be reached.
        """
        ...

    def get_json(self, path: str) -> dict[str, Any]:
        """Return the JSON object of ``GET <target><path>`` (the run's OpenAPI document).

        Raises:
            ValueError: If the answer is too large or not a JSON object.
            OSError: If the target cannot be reached.
        """
        ...
