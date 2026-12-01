# Stage 3 — Evidence intake and candidate ledger

Implement under the existing s03_structural_check checkpoint. See the [handoff entry point](README.md) for the frozen input boundary and compatibility requirements.

## Inputs and identity

Required artifacts are blocks.json and model.json. Validate supported schema versions, matching run_id and document_hash, and context run ID before processing. Reject a missing or unreadable required artifact, invalid envelope or duplicate source block IDs as a hard failure. A malformed individual candidate is recoverable. model.raw.json is optional for diagnosis and never a prerequisite. Read optional rules_override.json once, including parse failures in audit.

Use the stored artifact bytes for file digests, including already persisted redaction. Source offsets in review records are half-open Unicode code point offsets into a particular persisted Block.text, paired with block ID and evidence hash. Keep stage 1 original line and byte ranges as separate metadata. Do not compute raw Markdown offsets from cleaned text. Preserve stage 1 table cells, list structure, headings and ordering for evidence retrieval.

## Output

Publish analysis_intake.json, a versioned artifact with run_id, document_hash, frozen input artifact names and digests, and:

- A block ledger in document order with exactly one row per block. Include source identity, kind, initial coverage hint and references to original candidates. Initial review status is pending. Stage 2 coverage is a hint, including has_rules and non_security. Retain orphan or duplicate hints as diagnostics.
- A candidate ledger covering entities, roles, fields, rule cards, explicit principles, coverage records, and unresolved items. Give each occurrence an opaque run-local ID independent of a provided local ID. Point each record to its exact position in the immutable artifact. Keep type, source references and duplicate or malformed diagnostics. Never overwrite one occurrence with another. Quarantine invalid items but schedule their recoverable source for review.
- A manual override ledger. Retain add, replace and disable outcomes and original and replacement lineage. Preserve the existing override targeting contract. Translate applied outcomes into candidate directives once. Disabled originals remain in history and cannot be silently reintroduced as active duplicates. Replacement and addition require ordinary semantic review; a directive is not proof of document support. Record broken directives without discarding the unaffected model.
- A summary with counts, damaged references, missing initial coverage hints, and audit references. Keep historical structural_model.json and structural_report.md as described in the README. Those are not required inputs to stage 4.

All source evidence is resolvable through frozen artifacts. Avoid copying documents or provider output into logs. Persist through RunStore, apply the existing redaction policy, and keep stage lifecycle events in PipelineRunner.

## Acceptance

- Verify equality of source block IDs to the ledger inventory and conservation of original candidate occurrences, including duplicate local IDs and unknown candidate references.
- Check mismatch, unsupported schema, missing required file, individual malformed records and recoverable quarantine separately.
- Verify old overrides and legacy output readers, including an override seen once across later repair rounds.
- Confirm stage 1 and 2 artifacts retain their exact digests before and after the full analysis flow.
