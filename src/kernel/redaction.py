"""Secret redaction for trace events, logs and artifacts.

Two complementary mechanisms:

* **By key name**: any mapping key that looks like a credential (``authorization``,
  ``api_key``, ``password``, ``token``, ``cookie`` ...) has its whole value replaced.
* **By value**: bearer tokens, JWTs, ``sk-`` style API keys and every *known secret*
  (exact strings registered by the composition root from ``Settings``) are replaced
  wherever they appear inside text.

Counters such as ``input_tokens`` are deliberately not treated as credentials.
"""

import re
from collections.abc import Iterable, Mapping

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(authorization|api[-_]?key|password|passwd|secret|cookie|bearer|private[-_]?key"
    r"|(^|[-_])token$|^token([-_]|$))",
    re.IGNORECASE,
)
_SENSITIVE_VALUE = (
    re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
)
# A quoted credential-like key followed by a quoted value, as found inside JSON text.
_SENSITIVE_JSON_FIELD = re.compile(
    r'(?i)("[^"\n]*(?:password|passwd|secret|token|credential|api[-_]?key|private[-_]?key'
    r'|authorization|cookie)[^"\n]*"\s*:\s*")([^"\n]*)(")'
)


class Redactor:
    """Callable that returns a redacted copy of any JSON-like structure.

    Args:
        known_secrets: Exact secret values to scrub from every string. Empty values are
            ignored. Longer secrets are replaced first so that a secret that contains
            another one is removed completely.
    """

    def __init__(self, known_secrets: Iterable[str] = ()) -> None:
        """Store the known secrets, longest first."""
        self._secrets = tuple(sorted({s for s in known_secrets if s}, key=len, reverse=True))

    def __call__(self, value: object) -> object:
        """Return a redacted copy of ``value``.

        Args:
            value: Scalar, string, mapping or sequence (nested to any depth).

        Returns:
            The same structure with mappings as ``dict`` and sequences as ``list``.
        """
        if isinstance(value, str):
            return self._redact_text(value)
        if isinstance(value, Mapping):
            return {str(k): self._redact_item(str(k), v) for k, v in value.items()}
        if isinstance(value, list | tuple | set | frozenset):
            return [self(item) for item in value]
        return value

    def _redact_item(self, key: str, value: object) -> object:
        if _SENSITIVE_KEY.search(key):
            return REDACTED
        return self(value)

    def _redact_text(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        for pattern in _SENSITIVE_VALUE:
            text = pattern.sub(REDACTED, text)
        return _SENSITIVE_JSON_FIELD.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", text)


def redact(value: object, known_secrets: Iterable[str] = ()) -> object:
    """Redact ``value`` once, without keeping a ``Redactor`` around.

    Args:
        value: Structure to redact.
        known_secrets: Exact secret values to scrub in addition to the patterns.

    Returns:
        The redacted copy.
    """
    return Redactor(known_secrets)(value)
