"""Live Persian activity log written atomically to ``console/activity_log.json``."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, Literal

from pydantic_core import to_jsonable_python

from src.kernel.redaction import redact

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from src.ports.run_store import RunStore

ACTIVITY_ARTIFACT = "activity_log.json"
_MAX_ENTRIES = 600

ActivityLevel = Literal["running", "done", "info", "warn", "error"]

STAGE_LABELS_FA: dict[str, str] = {
    "s01_ingest": "استیج 1: دریافت و بلوک‌بندی سند",
    "s02_extract": "استیج 2: استخراج موجودیتها، نقشها و کارتها",
    "s03_structural_check": "استیج 3: اعتبارسنجی ساختاری مدل",
    "s04_semantic_judge": "استیج 4: تحلیل معنایی و بازبینی منبع",
    "s05_matrix": "استیج 5: کامپایل ماتریس دسترسی و پلمپ بسته",
    "s06_system_map": "استیج 6: نگاشت سند به OpenAPI و حسابها",
    "s07_objectives": "استیج 7: تولید و اولویت‌بندی سناریوهای امنیتی",
    "s08_agent_loop": "استیج 8: اجرای زنده سناریوها روی سامانه هدف",
    "s09_adjudicator": "استیج 9: داوری شواهد و تشخیص آسیب‌پذیری",
    "s10_report": "استیج 10: تولید گزارش نهایی و حکم Gate",
}


class ActivityLog:
    """Thread-safe best-effort writer of human-readable live stage activity entries."""

    def __init__(
        self,
        store: RunStore,
        *,
        run_id: str,
        now: Callable[[], datetime],
        redactor: Callable[[object], object] = redact,
        max_entries: int = _MAX_ENTRIES,
    ) -> None:
        """Bind the activity log to one run folder."""
        self._store = store
        self._run_id = run_id
        self._now = now
        self._redactor = redactor
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []

    def record(
        self,
        stage: str,
        message: str,
        *,
        level: str = "info",
        details: Mapping[str, object] | None = None,
    ) -> None:
        """Append one redacted activity entry and persist ``activity_log.json`` atomically."""
        clean_msg = str(self._redactor(message))
        clean_details: object = None
        if details:
            clean_details = self._redactor(to_jsonable_python(dict(details)))
        entry: dict[str, Any] = {
            "ts": self._now().isoformat(),
            "stage": stage,
            "level": level,
            "message": clean_msg,
        }
        if clean_details is not None:
            entry["details"] = clean_details
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]
            snapshot = {"entries": list(self._entries)}
            try:
                self._store.write_json(self._run_id, ACTIVITY_ARTIFACT, snapshot)
            except OSError:
                return


def stage_label(stage_name: str) -> str:
    """Return a concise Persian display label for a stage name."""
    return STAGE_LABELS_FA.get(stage_name, stage_name)


def format_stage_summary(stage_name: str, summary: Mapping[str, object]) -> str:
    """Format a stage's ``StageResult.summary`` into a compact Persian status line."""
    label = stage_label(stage_name)
    if not summary:
        return f"پایان {label}"
    parts = [f"{k}={v}" for k, v in summary.items() if v is not None]
    joined = " | ".join(parts)
    return f"پایان {label} ({joined})" if joined else f"پایان {label}"
