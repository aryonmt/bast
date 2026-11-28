---
name: git-flow-commit
description: Use when the user asks to commit, create a branch, push or open a pull request in this repository. Enforces feature/<kebab> branches, never main/develop/release, `type(scope): subject` commits and a green gate first.
---

# Git flow commit

Commit or push only when the user asked. Rules: `docs/git-workflow.md`.

1. `git branch --show-current`. On `main`, `develop` or `release/*` stop and create a branch:
   `git switch -c feature/<lowercase-kebab> develop`.
2. `git status` and `git diff`: the change set must match the task. Never stage `.env*`,
   secrets, `runs/`, `reports/` or generated files.
3. Run the gate from `AGENTS.md` (ruff check, ruff format --check, mypy, lint-imports, pytest).
   Do not commit red.
4. Stage by name: `git add -- <paths>`, not `git add -A`.
5. Commit `type(scope): subject`, header at most 72 characters, one logical change per commit
   (the red test may be its own commit). Types: feat, fix, docs, test, refactor, chore, ci.
6. Push the feature branch only: `git push -u origin feature/<name>`; open the pull request
   into `develop`. Never force-push, never `--no-verify`, never push `main` or `develop`.

If the commit-msg or branch check (`python tools/git_check.py ...`) rejects you, fix the cause
and make a new commit; do not bypass it.
