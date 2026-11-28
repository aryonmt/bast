"""Tiny git-flow checks used by the pre-commit hooks (stdlib only, no uv needed).

Rules (company GitFlow, see docs/git-workflow.md):

* no direct commits on ``main``, ``develop`` or ``release/*``;
* working branches are ``feature/<kebab-case>``;
* commit header is ``type(scope): subject`` (at most 72 characters).

Usage: ``python tools/git_check.py {not-protected|branch-name|commit-msg FILE}``.
"""

import re
import subprocess
import sys
from pathlib import Path

PROTECTED = re.compile(r"^(main|develop|release/.+)$")
BRANCH = re.compile(r"^feature/[a-z0-9]+(-[a-z0-9]+)*$")
TYPES = "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert"
HEADER = re.compile(rf"^({TYPES})(\([a-z0-9-]+\))?: \S.{{0,70}}$")
AUTO = re.compile(r"^(Merge |Merged PR \d+: |Revert \")")


def current_branch() -> str:
    """Return the checked-out branch name ('' when HEAD is detached)."""
    result = subprocess.run(
        ["git", "branch", "--show-current"],  # noqa: S607 - git from PATH
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def check_commit_header(header: str) -> str | None:
    """Return an error message for a bad commit header, or None when it is fine."""
    if AUTO.match(header) or HEADER.match(header):
        return None
    return f"commit header must look like 'type(scope): subject' (types: {TYPES}); got: {header!r}"


def main(argv: list[str]) -> int:
    """Run one check; return a process exit code (0 = ok)."""
    command = argv[0] if argv else ""
    error: str | None = None
    if command == "not-protected":
        branch = current_branch()
        if PROTECTED.match(branch) and not Path(".git/MERGE_HEAD").exists():
            error = f"direct commits on '{branch}' are not allowed; use a feature/<name> branch"
    elif command == "branch-name":
        branch = current_branch()
        if branch and not PROTECTED.match(branch) and not BRANCH.match(branch):
            error = f"branch '{branch}' must match feature/<kebab-case>"
    elif command == "commit-msg" and len(argv) == 2:  # noqa: PLR2004 - command + file
        text = Path(argv[1]).read_text(encoding="utf-8")
        error = check_commit_header(text.splitlines()[0] if text.strip() else "")
    else:
        error = "usage: git_check.py {not-protected|branch-name|commit-msg FILE}"
    if error:
        print(f"git-flow: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
