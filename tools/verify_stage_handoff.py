"""Verify the checked-in stage handoff inventory without changing any files."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_DEFAULT_INVENTORY = "reports/stages1-4/code-inventory.json"


def verify_inventory(repo_root: Path, inventory: object) -> list[str]:
    """Report missing or changed files and unsafe paths in a versioned inventory.

    Args:
        repo_root: Checkout directory whose files may be read.
        inventory: Decoded JSON object with a schema version and file digest mapping.

    Returns:
        Human-readable errors; an empty list means all recorded files match.
    """
    if not isinstance(inventory, dict) or inventory.get("schema_version") != "1.0":
        return ["Unsupported handoff inventory"]
    files = inventory.get("files")
    if not isinstance(files, dict) or not files:
        return ["Handoff inventory must name at least one file"]
    root = repo_root.resolve()
    errors = []
    for name, digest in files.items():
        if (
            not isinstance(name, str)
            or not isinstance(digest, str)
            or not _DIGEST.fullmatch(digest)
        ):
            errors.append("Invalid inventory entry")
            continue
        relative = Path(name)
        try:
            path = (root / relative).resolve()
        except (OSError, RuntimeError, ValueError):
            errors.append(f"Unsafe inventory path: {name!r}")
            continue
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or any(part.casefold().startswith(".env") for part in relative.parts)
            or not path.is_relative_to(root)
            or any(part.casefold().startswith(".env") for part in path.relative_to(root).parts)
        ):
            errors.append(f"Unsafe inventory path: {name}")
            continue
        try:
            actual = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            errors.append(f"Missing or unreadable file: {name}")
            continue
        if actual != digest:
            errors.append(f"Changed file: {name}")
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Check an inventory from the CLI and return zero only when every file matches.

    Args:
        argv: Optional command-line arguments without the script name.

    Returns:
        Zero for a matching inventory, one for invalid or changed inventory data.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=Path(_DEFAULT_INVENTORY))
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    inventory_path = (root / args.inventory).resolve()
    if not inventory_path.is_relative_to(root) or any(
        part.casefold().startswith(".env") for part in inventory_path.relative_to(root).parts
    ):
        sys.stderr.write("Inventory path must remain inside this checkout.\n")
        return 1
    try:
        inventory = json.loads(inventory_path.read_bytes())
    except (OSError, ValueError):
        sys.stderr.write("Cannot read the handoff inventory.\n")
        return 1
    errors = verify_inventory(root, inventory)
    if errors:
        sys.stderr.write("\n".join(errors) + "\n")
        return 1
    sys.stdout.write(f"Handoff verified: {len(inventory['files'])} files match.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
