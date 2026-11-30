"""Execution bounds of stage 2: chunking, retries, failure budget and temperature."""

from __future__ import annotations

from dataclasses import dataclass, field

from bast_agent.modules.doc_analysis.chunking import ChunkingConfig


@dataclass(frozen=True, slots=True)
class ExtractLimits:
    """Execution bounds for stage 2 extraction."""

    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    max_retries: int = 2
    unavailable_retries: int = 2
    max_failed_attempts: int = 3
    temperature: float = 0.0
