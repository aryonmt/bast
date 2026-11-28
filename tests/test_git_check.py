"""Tests for the tiny git-flow checker."""

from pathlib import Path

import pytest
from tools.git_check import BRANCH, PROTECTED, check_commit_header, main


@pytest.mark.unit
@pytest.mark.parametrize(
    "header",
    ["feat(api): add run endpoint", "fix: handle empty document", "Merged PR 12: feat(x): y"],
)
def test_good_headers_pass(header: str) -> None:
    assert check_commit_header(header) is None


@pytest.mark.unit
@pytest.mark.parametrize("header", ["bad message", "feat add thing", "Feat(x): y", "feat(x):"])
def test_bad_headers_fail(header: str) -> None:
    assert check_commit_header(header) is not None


@pytest.mark.unit
def test_branch_rules() -> None:
    assert BRANCH.match("feature/bank-loans")
    assert not BRANCH.match("Feature/Foo")
    assert not BRANCH.match("feature/foo_bar")
    assert all(PROTECTED.match(b) for b in ("main", "develop", "release/1.0"))
    assert not PROTECTED.match("feature/x")


@pytest.mark.unit
def test_commit_msg_file(tmp_path: Path) -> None:
    good = tmp_path / "good"
    good.write_text("feat(core): add thing\n\nbody", encoding="utf-8")
    bad = tmp_path / "bad"
    bad.write_text("bad message\n", encoding="utf-8")
    assert main(["commit-msg", str(good)]) == 0
    assert main(["commit-msg", str(bad)]) == 1
    assert main([]) == 1
