# Stage 5 — Conditional permission projection and stage 6 handoff

Implement s05_matrix as a deterministic compiler and evaluator over the reviewed business model. Keep the semantic model authoritative. The matrix is a projection. Claims beyond that projection still belong in the delivered model.

## Conditional matrix

Use stable references to business actor, resource, action and context. Keep supported constraints as typed predicates and preserve unknown or unsupported predicates with their impact scope. Evaluate predicates as true, false or unknown. Define a typed query and a decision containing allow, deny or unknown, reason codes, required missing facts, matched claim IDs/revisions, and supporting evidence. Use sparse rules indexed by business operation and scope, and generate any human-readable rows from the same representation. Avoid enumerating all possible combinations.

| Case | Required behavior |
| --- | --- |
| Explicit support with all material conditions known | Return a supported result and its explanation. |
| Positive condition false | The grant does not apply. This alone never creates a deny. |
| Closed restriction with evidenced universe and axis | Derive the scoped exclusion only within that universe. |
| Explicit allow versus implicit exclusion | Explicit allow can prevail in its evidenced scope. A merely more specific phrase does not establish a general precedence rule. |
| Explicit allow and explicit deny both apply | Return unknown with conflict and both sources. |
| Silence | Return unknown with no documented rule for the query. |
| Missing fact or relevant unresolved claim | Return unknown when a plausible completion can change the decision. |
| Provisional reading or unrepresentable constraint | Preserve it and its reason. Never emit a definitive value based on it. |

Treat ownership and participant relations as conditions. Do not conflate field restrictions with a denial of the entire operation, sensitivity with authorization, transitions with blanket grants, or which role a limit applies to with a universal constraint. Compare numeric values only with compatible units and scope. Preserve exact boundary semantics. Keep explicit principles and their evidence even when they generate no matrix row. Track projection disposition for every retained claim as compiled, not applicable, unsupported, or unresolved. For partial results expose impact per family. If the missing evidence could affect any family and cannot be scoped, mark global decision readiness incomplete. A permissive default is prohibited.

An optional LLM mapping challenger starts in shadow mode. It can suggest discrepancies using original evidence, but cannot change a production matrix or publish an outcome. Keep this experiment outside the default release path. Promotion requires held-out evidence under the [evaluation plan](implementation-plan.md). Any future inline semantic correction enters stage 4's existing two-round budget before publication. No stage 5 loop may create a third repair.

## Publication and consumption

Write matrix.json with version, run/document identity, semantic snapshot ID, deterministic projection, claim disposition and readiness. Publish analysis_manifest.json last. Include version, run ID, document hash, snapshot ID, and file digests for the stage 6 inputs: the matrix, semantic model, review/evidence index, intake and frozen source artifacts they reference. Treat the manifest as the commit marker. During loading, verify all required names, versions, identities and bytes against it. Treat interrupted or stale/mismatched publications as unavailable. Distinguish a consistent partial package from a corrupt one. Repeated compilation of the same normalized snapshot must reproduce matrix content and ordering.

Expose separate mapping and definitive-decision readiness for each affected family, plus global incompleteness. Stage 6 may map supported symbols and operations from a partial package while preserving unresolved references and certainty. Provide unresolved alternatives, operation/state vocabulary and claim/source links. Keep business identifiers separate from OpenAPI identifiers. An unavailable mapping never erases a rule. The offline handoff consumer must reject corrupt or mixed files, preserve IDs exactly, and expose why a family is only partly ready.

## Acceptance

Use a table-driven test for the cases above, including operator boundaries, missing facts, multi-role any versus all, organizational scope, two conflicting claims, conditional exceptions, unchanged deterministic hashes, and unaffected decisions under localized uncertainty. Verify that every definitive decision has a resolvable evidence path, every claim has a projection disposition, the original inputs remain unchanged, and the published package works in an offline stage 6 contract fixture.
