r"""Persian Unicode and invisible-character policy, version 1.1 (stage 1, subsection 6).

All special characters are written as explicit \\uXXXX escapes or as explicit
ranges, so the policy is reviewable without a Unicode table at hand.

Every character this module touches produces a warning: `kind` says which class
it belongs to and `action` says what was done with it. Nothing is ever removed
or kept by an ad-hoc, unlogged decision (architecture.md, stage 1, subsection 6).
"""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING

from bast_agent.domain.blocks import UnicodeAction, UnicodeFinding, UnicodeWarningKind

if TYPE_CHECKING:
    from collections.abc import Callable

UNICODE_POLICY_VERSION = "1.1"


def _chars(*ranges: tuple[int, int]) -> frozenset[str]:
    return frozenset(chr(cp) for lo, hi in ranges for cp in range(lo, hi + 1))


# Essential for Persian orthography — kept untouched, never logged.
KEEP_SILENT = frozenset(
    {
        "\u200c",  # ZERO WIDTH NON-JOINER (ZWNJ / Persian half-space)
        "\u200d",  # ZERO WIDTH JOINER (ZWJ)
    }
)

# Common direction marks — kept in text, presence logged.
DIRECTION_MARKS = frozenset(
    {
        "\u061c",  # ARABIC LETTER MARK
        "\u200e",  # LEFT-TO-RIGHT MARK
        "\u200f",  # RIGHT-TO-LEFT MARK
    }
)

# Embedding / override / isolate controls that can reorder displayed text — removed, logged.
BIDI_CONTROLS = _chars(
    (0x202A, 0x202E),  # LRE, RLE, PDF, LRO, RLO
    (0x2066, 0x2069),  # LRI, RLI, FSI, PDI
)

# Invisible carriers that render as nothing — removed, logged.
# Taken from Unicode Default_Ignorable_Code_Point, minus the sets above and
# minus the shaping characters below.
STRAY_INVISIBLE = (
    _chars(
        (0x00AD, 0x00AD),  # SOFT HYPHEN
        (0x115F, 0x1160),  # HANGUL CHOSEONG/JUNGSEONG FILLER
        (0x17B4, 0x17B5),  # KHMER VOWEL INHERENT AQ/AA
        (0x200B, 0x200B),  # ZERO WIDTH SPACE
        (0x2060, 0x2064),  # WORD JOINER, INVISIBLE TIMES/SEPARATOR/PLUS
        (0x2065, 0x206F),  # unassigned + deprecated formatting
        (0x3164, 0x3164),  # HANGUL FILLER
        (0xFE00, 0xFE0F),  # VARIATION SELECTOR-1..16
        (0xFEFF, 0xFEFF),  # ZERO WIDTH NO-BREAK SPACE (mid-text BOM)
        (0xFFA0, 0xFFA0),  # HALFWIDTH HANGUL FILLER
        (0xFFF0, 0xFFF8),  # unassigned, default-ignorable
        (0x1BCA0, 0x1BCA3),  # SHORTHAND FORMAT CONTROLS
        (0x1D173, 0x1D17A),  # MUSICAL SYMBOL BEGIN/END controls
        (0xE0000, 0xE0FFF),  # TAG characters and language tags (carry invisible text)
    )
    - KEEP_SILENT
    - DIRECTION_MARKS
    - BIDI_CONTROLS
)

# Default-ignorable characters that legitimately shape text in some scripts —
# kept, but their presence is logged.
SHAPING_KEPT = _chars(
    (0x034F, 0x034F),  # COMBINING GRAPHEME JOINER
    (0x180B, 0x180D),  # MONGOLIAN FREE VARIATION SELECTOR 1..3
    (0x180F, 0x180F),  # MONGOLIAN FREE VARIATION SELECTOR 4
)

# Control characters Markdown itself relies on; never touched, never logged.
ALLOWED_CONTROLS = frozenset({"\t", "\n", "\r"})


def classify_codepoint(ch: str) -> tuple[UnicodeWarningKind, UnicodeAction] | None:
    """Return (kind, action) for a single character, or None when it is ordinary text."""
    if ch in KEEP_SILENT:
        return None
    if ch in DIRECTION_MARKS:
        return "direction_mark", "kept"
    if ch in BIDI_CONTROLS:
        return "bidi_control", "removed"
    if ch in SHAPING_KEPT:
        return "stray_invisible", "kept"
    if ch in STRAY_INVISIBLE:
        return "stray_invisible", "removed"
    if ch in ALLOWED_CONTROLS:
        return None
    category = unicodedata.category(ch)
    if category == "Cc":
        return "control", "removed"
    if category == "Cf":
        return "other_format", "kept"
    if category in ("Zl", "Zp"):
        return "separator", "removed"
    return None


_EMBEDDING_OPENERS = frozenset({0x202A, 0x202B, 0x202D, 0x202E})  # LRE, RLE, LRO, RLO
_ISOLATE_OPENERS = frozenset({0x2066, 0x2067, 0x2068})  # LRI, RLI, FSI
_PDF = "\u202c"  # POP DIRECTIONAL FORMATTING
_PDI = "\u2069"  # POP DIRECTIONAL ISOLATE


def close_open_bidi(text: str) -> str:
    """Append the terminators of bidi embeddings and isolates that `text` leaves open.

    An open override in kept code would reorder the prose that follows it in the same
    block. Only closing characters are appended; the characters of `text` are unchanged.
    The stack is a simple approximation of the bidi algorithm, which is enough to close
    what a well-formed document opens.

    Args:
        text: Text that may contain unbalanced bidi controls.

    Returns:
        `text` followed by the terminators that balance it.
    """
    stack: list[str] = []
    for ch in text:
        code = ord(ch)
        if code in _EMBEDDING_OPENERS:
            stack.append(_PDF)
        elif code in _ISOLATE_OPENERS:
            stack.append(_PDI)
        elif (ch == _PDF and stack and stack[-1] == _PDF) or (
            ch == _PDI and stack and stack[-1] == _PDI
        ):
            stack.pop()
    return text + "".join(reversed(stack))


def codepoint_label(ch: str) -> str:
    """Return the ``U+XXXX`` label of a character."""
    return f"U+{ord(ch):04X}"


def normalize_unicode(
    text: str,
    line_start: int,
    line_start_byte_fn: Callable[[int], int],
    *,
    keep_content: bool = False,
) -> tuple[str, list[UnicodeFinding]]:
    """Apply the Unicode policy to `text` and return (cleaned_text, warnings).

    `line_start` is the 1-based document line the first character of `text` sits on.

    With `keep_content=True` (code blocks, which architecture.md says are never
    sanitized) nothing is removed: every warning is recorded with
    `action="kept"` and `in_code=True`, so the log never claims a removal that
    did not happen.
    """
    out: list[str] = []
    warnings: list[UnicodeFinding] = []
    line = line_start
    for ch in text:
        if ch == "\n":
            line += 1
        verdict = classify_codepoint(ch)
        if verdict is None:
            out.append(ch)
            continue
        kind, action = verdict
        if keep_content:
            action = "kept"
        warnings.append(
            UnicodeFinding(
                kind=kind,
                action=action,
                codepoint=codepoint_label(ch),
                in_code=keep_content,
                line=line,
                source_byte=line_start_byte_fn(line),
            )
        )
        if action == "kept":
            out.append(ch)
    return "".join(out), warnings
