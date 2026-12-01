# Implementation, review and delivery

Start from [README.md](README.md). Treat the three stage specs as acceptance criteria. Leave stages 1–2 frozen and implement only document analysis and the handoff contract. No live target is required.

## Work order

1. Inspect the current branch and worktree before editing. Preserve existing changes. Identify all readers of legacy artifacts and use the repository's working-branch rules. Capture a baseline from the checked-in evidence and keep fixture generation independent of local runs. Do not read secrets.
2. Write tests first. Introduce typed schemas and shared pure checks for manifest identity, claim conservation, evidence and revision lineage. Put data contracts below orchestration. Use the existing RunStore and model provider ports; wire independent model roles in the entrypoint. Keep provider code, SDK details, and environment reads outside modules. Use one test layer marker per test.
3. Implement stage 3 intake and compatibility. Check individual candidate quarantine, file integrity, manual overrides, and existing run readers. Keep the legacy checks only as needed for compatibility or reusable validation.
4. Implement a vertical slice of stage 4 with an offline provider: source-first scan, cross-section index, one real missing claim, one scoped term, one failed atomic patch, and one corrected claim verified against evidence. Then extend to all supported shapes, incomplete coverage, oversized inputs, provider failure, cancellation, and both repair rounds.
5. Implement stage 5 compiler, evaluator and package reader. Capture executable truth tables before coding combination rules. Cover provenance and model/matrix conservation. Add an offline consumer contract check across all five stages before switching normal default wiring.
6. Mark the completed checkpoints implemented in registry.py and bind them in default_stages.py and bootstrap. Exercise normal CLI and any affected API/debug path. Stages do not write lifecycle trace events. Keep evidence and review records in stage artifacts, handled within existing store, redaction and reporting conventions.
7. Update permanent project decisions, run-folder artifact descriptions and affected documentation in Persian. Leave the historical architecture and tech stack untouched. Remove temporary migration scaffolding as appropriate once its required compatibility behavior is covered.

## Review and re-review

Run a focused review after each slice and an independent integrated review before delivery if another reviewer is available. If unavailable, perform a distinct self-review and state that limitation. Give the reviewer the specs, actual diff, fixtures and check results. Review implementation behavior and test coverage rather than relying on summaries.

- Pass 1 covers frozen artifacts, legacy consumers and overrides, no-loss invariants, lifecycle wiring and partial publication.
- Pass 2 covers meaning and traceability. Challenge anchoring, missed second claims and distant exceptions, scope changes, atomic repair, re-review, ID lineage, and cases where uncertainty could affect an otherwise certain result.
- Pass 3 covers projection and independently reading the package. Challenge false allows and false denies, priority, missing facts, field scope, conflict, corrupt manifests and retry/cancellation.

For each pass record findings with file locations and severity. Fix actionable findings, add focused regression coverage, rerun affected checks and request renewed review of the revised diff. Repeat until no actionable issue remains, then run the full gate. Model review/re-review of document claims is separate from these engineering reviews and is bounded as specified in stage 4.

## Quality evidence

Use human-labeled Persian cases from the checked-in reports and held-out documents. Annotate primary source spans, all separable claims, material fields, cross-section relations, and expected permission queries. Existing system benchmark files are not exhaustive source-extraction labels. Do not expose held-out labels to any model under evaluation.

Record the baseline and compare stage 2 alone versus the reviewed output for claim precision/recall, omissions, lost conditions and evidence errors. For the optional stage 5 challenger compare code projection versus assisted proposals on identical inputs. Count false definitive allows and denies separately, unsupported expansions of scope, unresolved results, covered claims, cost and latency. Run repeated evaluations for model variation. Require zero false definitive decisions on critical reference cases for acceptance and flag the limited sample size. Keep the challenger disabled by default unless held-out evaluation shows repeatable coverage gains, no regression in either definitive error rate and acceptable cost. Report this experiment independently of the default implementation gate.

## Delivery gate

Before committing run the project's gate: uv run ruff check ., uv run ruff format --check ., uv run mypy, uv run lint-imports, and uv run pytest. Run uv run bast run-demo after changing the pipeline. Use the offline fixture path where supported and report any provider-dependent check explicitly. Record baseline and final checks, new artifacts, rollout compatibility, independent review status and remaining quality limitations. An existing green gate alone does not establish semantic quality. Follow the repository's branch and commit rules.
