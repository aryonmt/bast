"""Deterministic whole-document lexical index over the frozen source blocks."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence

from bast_agent.domain.blocks import Block

_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_PERSIAN = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"})


def _tokens(text: str) -> frozenset[str]:
    normalized = unicodedata.normalize("NFKC", text).translate(_PERSIAN).casefold()
    return frozenset(word for word in _WORDS.findall(normalized) if len(word) > 1)


class DocumentIndex:
    """Index all source blocks while preserving their original order and identity."""

    def __init__(self, blocks: Sequence[Block]) -> None:
        """Build a lexical lookup; every source block remains in the inventory."""
        self.block_ids = tuple(block.id for block in blocks)
        if len(set(self.block_ids)) != len(self.block_ids):
            msg = "Duplicate document block IDs"
            raise ValueError(msg)
        self._order = {block_id: index for index, block_id in enumerate(self.block_ids)}
        terms: dict[str, set[str]] = defaultdict(set)
        for block in blocks:
            for token in _tokens(block.text):
                terms[token].add(block.id)
        self._terms = dict(terms)

    def lookup(self, terms: Sequence[str], *, limit: int | None = None) -> tuple[str, ...]:
        """Return source IDs containing any requested term, in document order."""
        if limit is not None and limit <= 0:
            msg = "Lookup limit must be positive"
            raise ValueError(msg)
        tokens = set().union(*(_tokens(term) for term in terms))
        matches = set().union(*(self._terms.get(token, set()) for token in tokens))
        ordered = tuple(sorted(matches, key=self._order.__getitem__))
        return ordered if limit is None else ordered[:limit]
