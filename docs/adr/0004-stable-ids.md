# ADR 0004 — Stable IDs that survive edits

- Status: accepted (2026-11-30)

## Decision
Keep source IDs when present (FR-001). Otherwise reuse the previous ID of the same requirement (exact
normalised text or ≥0.9 Jaccard similarity) and give new requirements the next free `REQ-nnn`. Generated
acceptance criteria reuse previous IDs by (requirement ID, title). Tests reference these IDs, so renumbering
would silently break traceability.

## Consequences
+ Inserting a requirement does not invalidate existing tests.
− A heavily rewritten requirement gets a new ID; this is intended (it is a different requirement).
