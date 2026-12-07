"""Execution bounds of stage 2: chunking, retries, failure budget and temperature."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from src.modules.doc_analysis.s2_chunking import ChunkingConfig


@dataclass(frozen=True, slots=True)
class ExtractLimits:
    """Execution bounds for stage 2 extraction."""

    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    max_retries: int = 2
    unavailable_retries: int = 2
    max_failed_attempts: int = 3
    temperature: float = 0.0

    def __post_init__(self) -> None:
        """Reject invalid retry and failure budgets before making any request."""
        if self.max_retries < 0 or self.unavailable_retries < 0 or self.max_failed_attempts <= 0:
            msg = "Retry counts must be nonnegative and the failure limit positive"
            raise ValueError(msg)
        if not math.isfinite(self.temperature):
            msg = "Temperature must be finite"
            raise ValueError(msg)
