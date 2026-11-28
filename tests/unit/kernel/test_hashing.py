"""Unit tests for ``kernel.hashing``."""

import json

import pytest

from bast_agent.kernel.hashing import dump_artifact_json, sha256_hex

pytestmark = pytest.mark.unit


def test_sha256_of_text_is_the_utf8_digest():
    assert sha256_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_hex(b"abc") == sha256_hex("abc")


def test_lone_surrogates_still_get_a_stable_hash():
    assert sha256_hex("\ud800") == sha256_hex("\ud800")
    assert len(sha256_hex("\ud800")) == 64


def test_artifact_json_is_pretty_utf8_with_one_trailing_newline():
    raw = dump_artifact_json({"b": 1, "a": "سلام"})
    assert raw.endswith(b"}\n")
    assert not raw.endswith(b"\n\n")
    assert "سلام".encode() in raw
    assert json.loads(raw) == {"b": 1, "a": "سلام"}
