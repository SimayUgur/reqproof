# Changelog

## Unreleased
- Skills: consent-based setup section (the agent never installs the CLI itself) and corrected install
  command (reqproof is not on PyPI yet).
- `requirements-quality` skill ships a generated `reference/rules.md`.
- `scripts/package_skills.py` builds deterministic standalone skill zips for marketplaces and directories.

## 0.1.0 — 2026-11-30 (first public alpha)
- Requirements extraction from free text, notes and meeting transcripts with source line provenance.
- Importers for Spec Kit `spec.md`, OpenSpec `spec.md` and Gherkin `.feature` (IDs preserved).
- 16 requirement rules and 4 gap rules mapped to ISO/IEC/IEEE 29148 characteristics; readiness score; gate.
- Stable IDs across runs; user story and Given/When/Then drafting.
- Hand-off to Claude Code and Codex (`CLAUDE.md`/`AGENTS.md` managed block, `TASKS.md`, `.feature` files).
- Verification from JUnit XML with requirement→criterion→test trace, policy gate and evidence records.
- Claude Code plugin (skills, subagents, SessionStart/Stop hooks, MCP server) and marketplace manifest.
- Optional LLM enrichment (Anthropic, OpenAI-compatible, Azure OpenAI) with provenance guard and token ledger.
- Local web UI and REST API; SARIF, Markdown, CSV and Gherkin exports; synthetic demo project; rule benchmark.
- Hardened before release after an independent review: AST-based test linking (no ID leakage between tests or
  same-named tests), stricter ID matching, no vacuous PASS, command trust-on-first-use, stale/imported-evidence
  detection in the Stop hook, fail-closed hook on invalid config, process-group kill on timeout, Host/Origin
  checks and streaming body limits in the local server.
