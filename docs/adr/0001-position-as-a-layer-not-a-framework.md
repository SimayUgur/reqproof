# ADR 0001 — Position reqproof as a quality and evidence layer, not another spec framework

- Status: accepted (2026-11-30)

## Context
Competitor research (Nov 2026) found the spec → plan → tasks → implement loop well served by Spec Kit
(~142k stars), OpenSpec (~73k), BMAD (~54k) and others. Gaps that remain: deterministic, measurable
requirement-quality gates; turning messy input (notes, transcripts) into requirements with provenance;
and a format-independent link from requirements to executed test evidence.

## Decision
reqproof reads other tools' formats (Spec Kit, OpenSpec, Gherkin, free text), keeps their IDs, and adds
quality gates and evidence. It does not prescribe a planning methodology.

## Consequences
+ Complements existing workflows instead of competing with them; users keep their tooling.
− Must track upstream format changes (Spec Kit and OpenSpec evolve quickly). Importers are small and isolated.
