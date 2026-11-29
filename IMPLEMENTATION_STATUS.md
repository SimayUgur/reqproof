# Implementation status — v0.1.0 (2026-11-30)

Legend: **Done** = implemented and covered by automated tests · **Partial** = implemented with stated gaps ·
**Planned** = not implemented.

| Area | Status | Notes |
|---|---|---|
| Free-text / transcript extraction with line provenance | Done | Heuristic; English only; misses requirements without modal verbs |
| Spec Kit, OpenSpec, Gherkin importers | Done | Fixtures in `tests/fixtures/` |
| Quality rules RP001–RP016, gap rules GP001–GP004, score, gate | Done | RP015 (EARS) opt-in; RP016 applies to LLM proposals |
| SARIF 2.1.0 export | Done | Validated structurally in tests, not yet uploaded to GitHub code scanning |
| Stable IDs across runs | Done | |
| Story and Given/When/Then drafting | Partial | Drafts are generic; marked `needs_review` |
| Hand-off (CLAUDE.md, AGENTS.md, TASKS.md, .feature) | Done | |
| Verification from JUnit XML, trace, policy gate, evidence | Done | |
| Test linking by name / JUnit property | Done | Any language |
| Test linking by source comment | Partial | Python test files only |
| Claude Code plugin (skills, subagents, hooks, MCP) | Done | `claude plugin validate` passes (Claude Code 2.1.332); not yet exercised in a long live session |
| LLM adapters (Anthropic, OpenAI-compatible, Azure OpenAI) | Partial | Tested against mocked HTTP responses only; no live-API test yet |
| Token ledger and cost estimate | Done | Cost only from user-configured prices |
| Local web UI | Done | API tested; UI smoke-tested in Chromium (no console errors) |
| Docker image | Partial | Dockerfile written; image build not executed in the release environment |
| PyPI package | Planned | Wheel and sdist build and install cleanly; not uploaded |
| Connectors (Jira, Azure DevOps, Confluence, GitHub Issues) | Planned | |
| Multi-tenancy, SSO, RBAC, audit log | Planned | |
