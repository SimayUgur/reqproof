# ADR 0003 — Evidence comes only from executed tests in JUnit XML

- Status: accepted (2026-11-30)

## Decision
Verification consumes JUnit XML, which nearly every test runner and CI system can produce. reqproof either
runs the configured command itself (`executed_by_reqproof`) or imports results (`imported_results`); the
evidence records which. Agent statements are never evidence. XML is parsed with defusedxml.

## Consequences
+ Language-agnostic; works with pytest, Jest, Vitest, Go, JVM and .NET runners.
− Linking by source comments is implemented for Python only in v0.1; other languages link via names or properties.
