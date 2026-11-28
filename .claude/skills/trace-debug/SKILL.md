---
name: trace-debug
description: Use when a run looks wrong - a failed run, a stage that did not run, a missing artifact. Reads runs/<run_id>/status.json and trace.jsonl. Triggers - failed run, stage skipped, wrong status.
---

# Debug a run

Start from the `run_id`. Never edit files inside a run folder; reproduce with a failing test
before fixing.

1. Runs live in `runs/<run_id>/` (override with `BAST_RUNS_ROOT` or `--runs-root`).
2. `status.json`: `state`, `stage` (where it stopped), `error_code`, `stage_outcomes`.
3. `trace.jsonl`: one JSON event per line. The `stage.failed` line has `error_class`,
   `error_code` and `error_message`; `stage.skipped` has the reason.
4. Write a failing test that reproduces the cause, then fix it.
