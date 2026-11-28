---
name: implement-stage
description: Use when implementing or extending a pipeline stage (s01..s10) or a port/adapter in src/bast_agent. Covers domain models first, tests first, registry and wiring. Triggers - new stage, add adapter, add port, task T03..T18.
---

# Implement a pipeline stage

1. Read the acceptance criterion in `docs/project/01b_Tasks_and_Acceptance_Criteria.md` and the stage row
   in `docs/architecture/overview.md`. Behaviour details: the matching section of
   `architecture.md` (large; read by section only).
2. Domain models first in `src/bast_agent/domain/` (Pydantic, `frozen=True`,
   `extra="forbid"`).
3. Write the failing test first (skill `write-tests`) and watch it fail.
4. Stage code goes in `modules/<package>/`, takes ports through its constructor and never
   imports adapters or SDKs.
5. Implement `run(self, request, ctx) -> StageResult`. Do not emit trace events from the
   stage: the runner emits `stage.started`, `stage.completed` and `stage.failed` around it.
6. Register the stage in `modules/registry.py` (set `implemented=True`) and map it in
   `modules/default_stages.py`. The runner refuses a mismatch between the two.
7. Store artifacts only through `ctx.write_json` / `ctx.write_text`; record the new artifact
   names in `docs/reference/run-folder.md`.
8. Verdicts and the gate are plain code, never a language model.
9. Finish with the gate from `AGENTS.md` and `uv run bast run-demo` on the sample document.
   Ask a human about blocking ambiguities instead of guessing.
