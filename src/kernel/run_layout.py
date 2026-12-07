"""Physical paths for numbered run outputs and console metadata."""

import re
from pathlib import Path

CONSOLE_FILES = frozenset({"status.json", "trace.jsonl", "llm_progress.json", "activity_log.json"})
OUTPUTS_FOLDER = "outputs"
_NUMBERED_NAME = re.compile(r"([1-9][0-9]*)-(.+)")


def console_path(run_dir: Path, name: str) -> Path:
    """Resolve a console file, keeping existing flat runs readable and writable."""
    path = run_dir / "console" / name
    legacy = run_dir / name
    return legacy if not path.is_file() and legacy.is_file() else path


def numbered_outputs(run_dir: Path) -> dict[str, tuple[int, Path]]:
    """Map logical output names to their first-write sequence and physical path."""
    outputs = run_dir / OUTPUTS_FOLDER
    found = {}
    for path in outputs.rglob("*"):
        match = _NUMBERED_NAME.fullmatch(path.name)
        if match is not None and path.is_file():
            relative = path.relative_to(outputs).with_name(match[2])
            found[relative.as_posix()] = (int(match[1]), path)
    return found
