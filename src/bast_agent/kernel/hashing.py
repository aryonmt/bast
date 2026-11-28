"""Hashing and the canonical JSON form of stored artifacts.

Artifact hashes (``ArtifactRef.sha256``) must be stable across processes and platforms, so
every stored JSON artifact goes through ``dump_artifact_json``.
"""

import hashlib
import json

from pydantic_core import to_jsonable_python

HASH_PREFIX = "sha256:"


def sha256_hex(data: str | bytes) -> str:
    """Return the lowercase SHA-256 hex digest of text (UTF-8) or bytes.

    Text is encoded with ``surrogatepass`` so hashing is total: ill-formed text (lone
    surrogates) still gets a stable hash and the caller can reject it with a domain error.

    Args:
        data: Text or bytes to hash.

    Returns:
        The 64-character hex digest.
    """
    raw = data.encode("utf-8", errors="surrogatepass") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def dump_artifact_json(value: object) -> bytes:
    """Serialise ``value`` as the pretty JSON stored in run folders.

    Args:
        value: Pydantic model or JSON-compatible object.

    Returns:
        Indented UTF-8 JSON ending with a single newline.
    """
    text = json.dumps(to_jsonable_python(value), indent=2, ensure_ascii=False)
    return f"{text}\n".encode()
