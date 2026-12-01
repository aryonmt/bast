# AGENTS.md

Business-Aware Security Testing Agent (`bast_agent`, Python 3.12, src layout): an LLM-agent
pipeline that turns a business document into security test objectives and verdicts. It is a
10-day proof of concept built by one developer, so keep changes small and finish what you start.

## Read first

`docs/index.md`, `docs/decisions.md`, `docs/conventions.md`, `docs/architecture/overview.md`,
`docs/testing.md`, `docs/tracing.md`, `docs/git-workflow.md`. `docs/decisions.md` overrides
`docs/architecture/architecture.md` and `docs/architecture/tech_stack.md`, which are large and
must not be edited: read only the section you need.

## Non-negotiables

1. Layers: entrypoints > adapters > modules > ports > domain > kernel. Imports go downward
   only; enforced by `uv run lint-imports`.
2. Code in `modules/` depends on ports, never on adapters or SDKs.
3. Stages do not write trace events. `PipelineRunner` emits `run.*` and `stage.*` events
   around each stage. Every implemented stage is registered in `modules/registry.py` and
   mapped in `modules/default_stages.py`.
4. No `print` outside `entrypoints/cli.py`.
5. Tests first, with exactly one layer marker per test: `unit`, `integration`, `e2e` or
   `architecture` (`--strict-markers` is on).
6. Google-style docstrings on public code. No `noqa` or `type: ignore` without a rule code and
   a reason.
7. Never commit on `main`, `develop` or `release/*`. Branch `feature/<kebab-name>`, commit
   `type(scope): subject` (header at most 72 characters).
8. Never read or commit `.env` or secrets (`.env.example` is fine).
9. Code, identifiers and commit messages are English. Human docs under `docs/` are Persian.
   In Persian text never start a sentence, heading, list item or table cell with an English
   word, identifier or backticked code; lead with a Persian word.
10. Input documents are Markdown only (`docs/decisions.md`, decision 1).

## Gate (run before every commit)

After each evaluated real run that shows an overall improvement, commit the corresponding
changes on the working branch after the gate passes. Record the comparison and any regressions;
do not treat mere execution success or incomplete evidence as an improvement.

```
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest
```

## Definition of Done

- [ ] The gate above is green.
- [ ] Tests were added or updated first.
- [ ] `docs/` is updated when a rule or contract changed; `docs/decisions.md` when a decision did.
- [ ] `uv run bast run-demo` completes when the pipeline changed.
- [ ] No TODO, stub or dead code left behind.
- [ ] The commit message matches `type(scope): subject`.

## Skills

Project skills in `.claude/skills`: `implement-stage`, `write-tests`, `trace-debug`,
`git-flow-commit`. Use one when the task matches its description.
