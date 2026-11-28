"""Unit tests for ``kernel.ids``."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from bast_agent.kernel.errors import InvalidIdentifierError
from bast_agent.kernel.ids import (
    format_block_id,
    generate_run_id,
    validate_artifact_name,
    validate_run_id,
)

pytestmark = pytest.mark.unit


def test_run_id_has_timestamp_and_token():
    now = datetime(2026, 11, 25, 10, 15, 0, tzinfo=UTC)
    assert generate_run_id(now, "ab12cd") == "20261125T101500Z-ab12cd"


def test_run_id_converts_other_timezones_to_utc():
    now = datetime(2026, 11, 25, 13, 45, 0, tzinfo=timezone(timedelta(hours=3, minutes=30)))
    assert generate_run_id(now, "ab12cd") == "20261125T101500Z-ab12cd"


def test_run_id_rejects_naive_datetime():
    with pytest.raises(InvalidIdentifierError):
        generate_run_id(datetime(2026, 11, 25, 10, 15, 0), "ab12cd")  # noqa: DTZ001


@pytest.mark.parametrize("token", ["", "AB12CD", "ab12c", "ab12cdd", "ab12cg"])
def test_run_id_rejects_bad_token(token):
    with pytest.raises(InvalidIdentifierError):
        generate_run_id(datetime(2026, 11, 25, tzinfo=UTC), token)


@pytest.mark.parametrize("run_id", ["../x", "r17", "20261125T101500Z-ab12cd/..", ""])
def test_validate_run_id_rejects(run_id):
    with pytest.raises(InvalidIdentifierError):
        validate_run_id(run_id)


@pytest.mark.parametrize("name", ["status.json", "evidence/traffic.jsonl", "blobs/ab12.json"])
def test_validate_artifact_name_accepts(name):
    assert validate_artifact_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "/abs.json",
        "../x.json",
        "a/../b.json",
        "a\\b.json",
        "C:/x.json",
        ".hidden",
        "a//b",
        "a/",
    ],
)
def test_validate_artifact_name_rejects(name):
    with pytest.raises(InvalidIdentifierError):
        validate_artifact_name(name)


def test_block_id_is_zero_padded():
    assert format_block_id(3, 2) == "B-03-02"
    assert format_block_id(0, 1) == "B-00-01"
    assert format_block_id(12, 105) == "B-12-105"
