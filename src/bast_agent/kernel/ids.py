"""Identifier helpers: run ids, block ids and artifact names.

All helpers are pure. Randomness and time are supplied by the caller (through the
``IdSource`` and ``Clock`` ports), so ids are deterministic under test.

Formats:
    run id: ``<UTC timestamp>-<6 hex>``, for example ``20261125T101500Z-ab12cd``.
    block id: ``B-<section>-<block>``, for example ``B-03-02``.
    artifact name: relative POSIX path inside the run folder, for example ``blocks.json``.
"""

import re
from datetime import UTC, datetime

from bast_agent.kernel.errors import InvalidIdentifierError

RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
RUN_ID_TOKEN_BYTES = 3

_ARTIFACT_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def generate_run_id(now: datetime, token: str) -> str:
    """Build a run id from a UTC timestamp and a short random token.

    Args:
        now: Timezone-aware moment of run creation.
        token: Exactly six lowercase hex characters (from ``IdSource``).

    Returns:
        The run id, for example ``20261125T101500Z-ab12cd``.

    Raises:
        InvalidIdentifierError: If ``now`` is naive or the result is not a valid run id.
    """
    if now.tzinfo is None:
        msg = "run id requires a timezone-aware datetime"
        raise InvalidIdentifierError(msg)
    run_id = f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{token}"
    return validate_run_id(run_id)


def validate_run_id(run_id: str) -> str:
    """Return ``run_id`` unchanged if it has the canonical shape.

    Args:
        run_id: Candidate run id.

    Returns:
        The same string, so the call can be chained.

    Raises:
        InvalidIdentifierError: If the shape is wrong (this also blocks path traversal).
    """
    if not RUN_ID_PATTERN.fullmatch(run_id):
        msg = f"invalid run id: {run_id!r}"
        raise InvalidIdentifierError(msg)
    return run_id


def validate_artifact_name(name: str) -> str:
    """Return ``name`` unchanged if it is a safe relative path inside a run folder.

    Args:
        name: Candidate artifact name using ``/`` separators.

    Returns:
        The same string.

    Raises:
        InvalidIdentifierError: If the name is empty, absolute, contains ``..``, a drive
            letter, a backslash or a segment starting with a dot.
    """
    segments = name.split("/")
    if not all(_ARTIFACT_SEGMENT.fullmatch(segment) for segment in segments):
        msg = f"invalid artifact name: {name!r}"
        raise InvalidIdentifierError(msg)
    return name


def format_block_id(section_no: int, block_no: int) -> str:
    """Format a document block id.

    Args:
        section_no: Zero-based section number (0 holds text before the first heading).
        block_no: One-based block number inside the section.

    Returns:
        The id, for example ``B-03-02``.
    """
    return f"B-{section_no:02d}-{block_no:02d}"
