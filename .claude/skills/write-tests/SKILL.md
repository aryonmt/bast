---
name: write-tests
description: Use when writing, fixing or reviewing tests in this repository - unit, integration, e2e and architecture tests, TDD red-green, fakes, markers. Triggers - add tests, failing test, coverage gap, pytest, marker.
---

# Write tests

Layers and fakes: `docs/testing.md`.

1. Derive tests from the acceptance criterion, not the implementation; write the failing test
   first and watch it fail for the right reason.
2. Exactly one layer marker per test: `unit`, `integration`, `e2e` or `architecture`
   (`--strict-markers`).
3. No network, real clock, sleeping or order dependence (`--disable-socket` is global). Use
   the fakes in `tests/fakes/` and `tmp_path`.
4. Name by behaviour: `test_<unit>_<does what>_<when>`; arrange, act, assert.
5. Never skip, xfail or delete a test to get green. A defect gets a reproducing test first.
6. Loop: `uv run pytest tests/unit/modules -q`, then the full gate in `AGENTS.md`.
