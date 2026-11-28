"""Plain state objects of stage 2: one planned model call and the material gathered from them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from bast_agent.domain.business_model import RawCallRecord, SectionExtractionPayload

PassName = Literal["pass1_section", "pass2_consolidation"]


@dataclass(frozen=True, slots=True)
class CallPlan:
    """Everything one model call needs, and what its record must say about it."""

    pass_name: PassName
    batch_id: str
    block_ids: list[str]
    oversized_counts: dict[str, int]
    system_prompt: str
    user_prompt: str
    prompt_hash: str


@dataclass(frozen=True, slots=True)
class Collected:
    """Everything stage 2 has gathered before it writes its artifacts."""

    payload: SectionExtractionPayload
    raw_calls: list[RawCallRecord]
    errors: list[str]
    last_meta: tuple[str, str, str]
    batch_count: int
