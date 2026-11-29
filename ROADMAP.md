# Roadmap

Public, honest, and subject to change. Items move only when they ship with tests.
Dates are targets for a single maintainer, not promises.

## Now — v0.1.x (December 2026)
- Publish to PyPI; signed releases with provenance (GitHub Actions trusted publishing).
- Live-API smoke tests for the Anthropic and OpenAI-compatible adapters (currently mock-tested only).
- Comment-based test linking for JavaScript/TypeScript, Go and Java test files.
- First externally labelled benchmark set; publish held-out precision/recall.
- `reqproof diff`: what changed between two specs (added/removed/changed requirements, ID map).

## Next — v0.2 (Q1 2027)
- Spec Kit extension and OpenSpec integration that call reqproof gates from their own commands.
- Requirement change → affected tests impact analysis (from the trace).
- LLM-assisted extraction evaluated against the benchmark; cost per analysed page reported from the ledger.
- Mermaid process-flow drafts from requirements (process modelling), with grounding checks.
- GitHub Action published to the Marketplace (analyze + SARIF + evidence comment on PRs).

## Later — v0.3+ (Q2 2027)
- Connectors: Jira, Azure DevOps Boards, GitHub Issues, Confluence (read requirements, write back findings).
- Additional languages for rules (starting with Turkish and German), with separate benchmarks.
- Repository intelligence: map requirements to code areas; flag code changes without linked requirements.
- Signed evidence bundles (in-toto/SLSA-style attestations) for audit.

## Platform track (exploratory)
- Multi-workspace server with database-backed store, SSO/OIDC, RBAC, audit log.
- Workflow builder for human approvals between analysis, implementation and verification.
- Token and cost analytics across teams and providers.

## Not planned
- Generating production code itself — reqproof checks and proves; coding agents build.
