"""Unit tests for API settings, allowlist matching, secret-env checks, and schemas."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from bast_agent.entrypoints.api.errors import ApiError
from bast_agent.entrypoints.api.schemas import AccountInput, CreateRunRequest
from bast_agent.entrypoints.api.validation import (
    parse_allowlist,
    validate_accounts,
    validate_document,
    validate_openapi_url,
    validate_run_id,
    validate_target_url,
)
from bast_agent.entrypoints.settings import Settings


@pytest.mark.unit
def test_settings_masks_service_token_and_parses_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """SecretStr never exposes the token in repr and allowlist parses comma-separated values."""
    monkeypatch.setenv("BAST_SERVICE_TOKEN", "super-secret-token")
    monkeypatch.setenv("BAST_TARGET_ALLOWLIST", "orders-qa.internal:8443, http://127.0.0.1:8080")
    settings = Settings()
    assert "super-secret-token" not in repr(settings)
    assert settings.target_allowlist == [
        "orders-qa.internal:8443",
        "http://127.0.0.1:8080",
    ]
    assert settings.max_document_bytes == 2_000_000


@pytest.mark.unit
def test_allowlist_requires_https_unless_http_explicitly_allowed() -> None:
    """Plain host:port entries allow only https; explicit http:// entries allow http."""
    entries = parse_allowlist(["orders-qa.internal:8443", "http://qa.local:8080"])

    ok_https = validate_target_url("https://orders-qa.internal:8443", entries)
    assert ok_https.scheme == "https"
    assert ok_https.host == "orders-qa.internal"
    assert ok_https.port == 8443

    ok_http = validate_target_url("http://qa.local:8080", entries)
    assert ok_http.scheme == "http"
    assert ok_http.port == 8080

    with pytest.raises(ApiError) as exc_info:
        validate_target_url("http://orders-qa.internal:8443", entries)
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "TARGET_NOT_ALLOWED"


@pytest.mark.unit
def test_empty_allowlist_refuses_every_target() -> None:
    """An empty allowlist must reject all target URLs with 403 TARGET_NOT_ALLOWED."""
    with pytest.raises(ApiError) as exc_info:
        validate_target_url("https://orders-qa.internal:8443", ())
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "TARGET_NOT_ALLOWED"


@pytest.mark.unit
def test_openapi_url_must_match_target_origin() -> None:
    """api_docs.openapi_url on a different host or port is rejected with 403."""
    entries = parse_allowlist(["orders-qa.internal:8443"])
    target = validate_target_url("https://orders-qa.internal:8443", entries)

    assert (
        validate_openapi_url("https://orders-qa.internal:8443/openapi.json", target)
        == "https://orders-qa.internal:8443/openapi.json"
    )

    with pytest.raises(ApiError) as exc_info:
        validate_openapi_url("https://other-host.internal:8443/openapi.json", target)
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "TARGET_NOT_ALLOWED"


@pytest.mark.unit
def test_validate_accounts_checks_prefix_and_missing_env_without_leaking_values() -> None:
    """Missing secret env var returns 422 ACCOUNT_SECRET_MISSING with the name only."""
    accounts = [
        AccountInput(role="customer", username="alice", password_env="BAST_PW_ALICE"),
        AccountInput(role="manager", username="mina", password_env="BAST_PW_MINA"),
    ]
    env = {"BAST_PW_ALICE": "secret-alice-value"}

    with pytest.raises(ApiError) as exc_info:
        validate_accounts(accounts, prefix="BAST_PW_", env=env)
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "ACCOUNT_SECRET_MISSING"
    assert "BAST_PW_MINA" in exc_info.value.message
    assert "secret-alice-value" not in exc_info.value.message


@pytest.mark.unit
def test_validate_accounts_rejects_disallowed_prefix() -> None:
    """Environment variable names outside the configured prefix are rejected."""
    accounts = [
        AccountInput(role="customer", username="alice", password_env="AWS_SECRET_KEY"),
        AccountInput(role="manager", username="mina", password_env="BAST_PW_MINA"),
    ]
    with pytest.raises(ApiError) as exc_info:
        validate_accounts(
            accounts,
            prefix="BAST_PW_",
            env={"AWS_SECRET_KEY": "x", "BAST_PW_MINA": "y"},
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "VALIDATION_ERROR"


@pytest.mark.unit
def test_create_run_request_forbids_unknown_fields_and_duplicate_roles() -> None:
    """Unknown fields and duplicate account roles fail Pydantic validation."""
    base: dict[str, Any] = {
        "target": {"base_url": "https://orders-qa.internal:8443"},
        "accounts": [
            {"role": "customer", "username": "alice", "password_env": "BAST_PW_ALICE"},
            {"role": "customer", "username": "bob", "password_env": "BAST_PW_BOB"},
        ],
        "api_docs": {"openapi_url": "https://orders-qa.internal:8443/openapi.json"},
        "build": {"build_id": "20261124.3", "version": "1.8.0", "environment": "qa"},
        "document": {"doc_id": "orders-ba", "version": "7", "markdown": "# Orders\nRule 1."},
        "run_level": "qa",
        "gate": {
            "fail_on_severity": "medium",
            "potential_policy": "warn",
            "inconclusive_policy": "fail",
        },
    }
    with pytest.raises(ValidationError):
        CreateRunRequest.model_validate(base)

    base["accounts"][1]["role"] = "manager"
    base["extra_field"] = True
    with pytest.raises(ValidationError):
        CreateRunRequest.model_validate(base)


@pytest.mark.unit
def test_validate_document_enforces_size_limit_and_non_empty() -> None:
    """Oversized or empty Markdown documents fail with 422 and machine error codes."""
    with pytest.raises(ApiError) as oversized:
        validate_document("a" * 101, max_bytes=100)
    assert oversized.value.status_code == 422
    assert oversized.value.code == "DOCUMENT_TOO_LARGE"

    with pytest.raises(ApiError) as empty:
        validate_document("   \n  ", max_bytes=100)
    assert empty.value.status_code == 422
    assert empty.value.code == "DOCUMENT_EMPTY"


@pytest.mark.unit
def test_validate_run_id_blocks_path_traversal() -> None:
    """Path traversal characters in run_id are rejected with 404 RUN_NOT_FOUND."""
    validate_run_id("20261125T101500Z-ab12cd")
    with pytest.raises(ApiError) as exc_info:
        validate_run_id("../etc/passwd")
    assert exc_info.value.status_code == 404
    assert exc_info.value.code == "RUN_NOT_FOUND"
