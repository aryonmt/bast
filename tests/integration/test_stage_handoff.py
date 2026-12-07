"""A stage handoff detects changed code and rejects inventory paths outside the checkout."""

import hashlib
from pathlib import Path

import pytest
from tools.verify_stage_handoff import verify_inventory

pytestmark = pytest.mark.integration


def _inventory(root: Path) -> dict[str, object]:
    code = root / "src" / "example.py"
    code.parent.mkdir()
    code.write_text('"""Example."""\n', encoding="utf-8")
    return {
        "schema_version": "1.0",
        "files": {
            "src/example.py": "sha256:" + hashlib.sha256(code.read_bytes()).hexdigest(),
        },
    }


def test_unchanged_handoff_verifies(tmp_path: Path) -> None:
    assert verify_inventory(tmp_path, _inventory(tmp_path)) == []


@pytest.mark.parametrize("remove", [False, True])
def test_changed_or_missing_code_is_reported(tmp_path: Path, remove: bool) -> None:
    inventory = _inventory(tmp_path)
    code = tmp_path / "src/example.py"
    if remove:
        code.unlink()
    else:
        code.write_text('"""Changed."""\n', encoding="utf-8")
    errors = verify_inventory(tmp_path, inventory)
    assert len(errors) == 1
    assert "src/example.py" in errors[0]


@pytest.mark.parametrize("name", ["../outside.py", ".env", "src/../.env", "src/\0.py"])
def test_unsafe_inventory_paths_are_rejected_without_reading_them(
    tmp_path: Path, name: str
) -> None:
    errors = verify_inventory(
        tmp_path, {"schema_version": "1.0", "files": {name: "sha256:" + "0" * 64}}
    )
    assert errors


def test_symlink_to_secret_name_is_rejected_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Path.resolve

    def resolve(path: Path) -> Path:
        return tmp_path / ".env" if path.name == "alias.py" else original(path)

    monkeypatch.setattr(Path, "resolve", resolve)
    errors = verify_inventory(
        tmp_path,
        {
            "schema_version": "1.0",
            "files": {"src/alias.py": "sha256:" + "0" * 64},
        },
    )
    assert len(errors) == 1
    assert "Unsafe" in errors[0]
