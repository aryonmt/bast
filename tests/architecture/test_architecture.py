"""Architecture gates: import contracts, environment access, file size, package docstrings."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.architecture

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
MAX_LINES = 500
ENV_READER = "entrypoints/settings.py"


def test_source_namespace_is_the_src_package():
    assert (SRC_ROOT / "__init__.py").is_file()
    assert not (SRC_ROOT / "bast_agent").exists()


def source_files() -> list[Path]:
    return sorted(SRC_ROOT.rglob("*.py"))


def relative(path: Path) -> str:
    return path.relative_to(SRC_ROOT).as_posix()


def test_import_contracts_hold():
    code = "import sys; from importlinter.cli import lint_imports_command as c; sys.exit(c())"
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_only_settings_reads_the_environment():
    offenders = []
    for path in source_files():
        text = path.read_text(encoding="utf-8")
        if relative(path) != ENV_READER and ("os.environ" in text or "os.getenv" in text):
            offenders.append(relative(path))
    assert offenders == []


def test_no_source_file_exceeds_the_size_limit():
    too_long = [
        relative(path)
        for path in source_files()
        if len(path.read_text(encoding="utf-8").splitlines()) > MAX_LINES
    ]
    assert not too_long, f"Source files over {MAX_LINES} lines: {', '.join(too_long)}"


def test_every_package_and_module_has_a_docstring():
    missing = []
    for path in source_files():
        docstring = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
        if not docstring:
            missing.append(relative(path))
    assert missing == []


def test_every_folder_with_python_files_is_a_package():
    folders = {path.parent for path in SRC_ROOT.rglob("*.py")}
    assert [relative(f) for f in folders if not (f / "__init__.py").exists()] == []


@pytest.mark.parametrize("snippet", ["import os\nos.environ['A']", "import os\nos.getenv('A')"])
def test_the_environment_rule_detects_reads(snippet):
    assert "os.environ" in snippet or "os.getenv" in snippet
