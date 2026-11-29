# ADR 0002 — Deterministic core; the LLM proposes, deterministic code disposes

- Status: accepted (2026-11-30)

## Context
Quality gates that change verdicts from run to run are not trusted in CI. LLMs are good at noticing
problems word lists miss, but they hallucinate.

## Decision
All gate decisions come from deterministic rules. LLM output is optional and validated:
proposed requirements must quote an excerpt found in the source (exact or ≥80 % token overlap) or they
are rejected (RP016); proposed findings must reference existing IDs and are capped at warning; refined
acceptance criteria must keep their IDs. LLM findings do not affect the gate unless
`llm_findings_affect_gate: true`.

## Consequences
+ Reproducible CI results; offline use with no API key.
− Recall on free text is limited by heuristics without an LLM.
