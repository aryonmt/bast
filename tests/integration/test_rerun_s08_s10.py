"""Tests for the stage 8-10 rerun tool: stage names and default run selection."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from tools.rerun_s08_s10 import _STAGES_8_TO_10, _find_latest_run

from src.adapters.storage.fs_run_store import FsRunStore
from src.entrypoints.debug.test_systems import TARGET_SYSTEMS
from src.modules.registry import STAGE_NAMES

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.integration

DEMO_RUN = "20261206T210000Z-aaaaaa"
TARGET_RUN = "20261205T100000Z-bbbbbb"


def test_rerun_stage_names_exist_in_registry() -> None:
    assert set(STAGE_NAMES) >= _STAGES_8_TO_10


def test_default_run_skips_newer_run_without_target_system(tmp_path: Path) -> None:
    system = TARGET_SYSTEMS[0]
    store = FsRunStore(tmp_path)
    documents = {
        DEMO_RUN: "# سفارش‌ها\n\nمشتری فقط سفارش خودش را می‌بیند.\n",
        TARGET_RUN: f"# {system.name}\n\nسند کامل سامانه.\n",
    }
    for run_id, doc in documents.items():
        store.write_text(run_id, "objectives.json", "{}")
        store.write_text(run_id, "document.md", doc)

    assert _find_latest_run(store, tmp_path, None) == TARGET_RUN


def test_default_run_fails_clearly_when_no_run_has_target_system(tmp_path: Path) -> None:
    store = FsRunStore(tmp_path)
    store.write_text(DEMO_RUN, "objectives.json", "{}")
    store.write_text(DEMO_RUN, "document.md", "# سفارش‌ها\n")

    with pytest.raises(SystemExit, match="target system"):
        _find_latest_run(store, tmp_path, None)
