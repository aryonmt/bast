"""Unit tests for ``kernel.redaction``."""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from src.kernel.redaction import REDACTED, Redactor, redact

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "key",
    [
        "Authorization",
        "x-api-key",
        "api_key",
        "apiKey",
        "password",
        "client_secret",
        "Cookie",
        "set-cookie",
        "token",
        "access_token",
        "bearer",
        "private_key",
    ],
)
def test_credential_looking_keys_lose_their_value(key):
    assert redact({key: "value", "other": "kept"}) == {key: REDACTED, "other": "kept"}


@pytest.mark.parametrize("key", ["input_tokens", "output_tokens", "prompt_sha256", "tokenizer"])
def test_counters_and_hashes_are_not_credentials(key):
    assert redact({key: 12}) == {key: 12}


def test_nested_structures_are_redacted_recursively():
    data = {"headers": {"Authorization": "Bearer abcdefgh12345"}, "items": [{"password": "x"}]}
    assert redact(data) == {
        "headers": {"Authorization": REDACTED},
        "items": [{"password": REDACTED}],
    }


@pytest.mark.parametrize(
    "text",
    [
        "Bearer abcdefghijkl",
        "authorization: bearer abcdefghijkl",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJl",
        "key is sk-ABCDEFGHIJKLMNOPQRSTUV here",
        "Basic dXNlcjpwYXNzd29yZA==",
    ],
)
def test_secret_looking_values_are_scrubbed_inside_text(text):
    result = redact({"message": text})
    assert isinstance(result, dict)
    assert REDACTED in result["message"]
    assert "abcdefghijkl" not in result["message"]
    assert "ABCDEFGHIJKLMNOPQRSTUV" not in result["message"]


def test_known_secrets_are_scrubbed_wherever_they_appear():
    redactor = Redactor(["hunter2-secret"])
    assert redactor("login with hunter2-secret now") == f"login with {REDACTED} now"
    assert redactor(["a-hunter2-secret-b"]) == [f"a-{REDACTED}-b"]


def test_longer_known_secret_is_removed_completely_when_it_contains_a_shorter_one():
    redactor = Redactor(["pass", "pass-word-123"])
    assert redactor("x pass-word-123 y") == f"x {REDACTED} y"


def test_empty_known_secret_is_ignored():
    assert Redactor([""])("abc") == "abc"


def test_sequences_become_lists_and_scalars_pass_through():
    assert redact(("a", 1, None, True)) == ["a", 1, None, True]
    assert redact(3.5) == 3.5


def test_input_is_not_mutated():
    data = {"password": "x", "n": [1]}
    redact(data)
    assert data == {"password": "x", "n": [1]}


@settings(max_examples=60, database=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    secret=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=6, max_size=24),
    prefix=st.text(max_size=20),
    suffix=st.text(max_size=20),
)
def test_known_secret_never_survives_in_output(secret, prefix, suffix):
    secret = f"zq-{secret}"
    result = Redactor([secret])({"m": f"{prefix}{secret}{suffix}", "n": [f"{secret}{secret}"]})
    assert secret not in str(result)


@pytest.mark.parametrize(
    "text",
    [
        '{"password": "hunter2-very-secret", "name": "ali"}',
        '{"access_token":"eyJhbGciOi.payload.sig", "ok": true}',
        '{"api_key": "k-123456789"}',
    ],
)
def test_secret_fields_inside_json_text_are_masked(text: str) -> None:
    result = str(Redactor()(text))
    assert "hunter2-very-secret" not in result
    assert "eyJhbGciOi" not in result
    assert "k-123456789" not in result
    assert REDACTED in result


def test_non_secret_fields_inside_json_text_are_kept() -> None:
    result = str(Redactor()('{"password": "hunter2", "name": "ali"}'))
    assert '"name": "ali"' in result
