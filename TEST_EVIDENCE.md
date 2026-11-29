# Test evidence — v0.1.0

Recorded on 2026-11-30 in a Linux build environment (Python 3.13). Commands were executed; output is
quoted, not paraphrased. Re-run them yourself — CI runs the same checks on Python 3.10–3.13.

| Check | Command | Result |
|---|---|---|
| Unit, integration, end-to-end and review-regression tests | `pytest` | **96 passed** |
| Coverage | `pytest --cov=reqproof` | **93 %** line coverage (2,622 statements) |
| Lint | `ruff check src tests benchmarks examples` | All checks passed |
| Formatting | `ruff format --check …` | All files formatted |
| Types | `mypy` | Success: no issues found in 28 source files |
| Static security analysis | `bandit -r src -x src/reqproof/demo` | 0 issues (intentional cases annotated with `# nosec` and a reason; see SECURITY_REPORT.md) |
| Dependency vulnerabilities | `pip-audit --skip-editable` | No known vulnerabilities found |
| Secret scan | `detect-secrets scan $(git ls-files)` | 0 potential secrets |
| Claude Code plugin manifest | `claude plugin validate ./plugin` (Claude Code 2.1.332) | Validation passed |
| Marketplace manifest | `claude plugin validate .` | Validation passed |
| Clean install | `pip install dist/reqproof-0.1.0-py3-none-any.whl[all]` in a fresh venv, then `reqproof demo` → `analyze` → `handoff` → `verify` | Works; outputs match README |
| Web UI | `reqproof serve` + headless Chromium (Playwright) across 5 views; `curl` with a foreign Host header | Renders, 0 console errors; foreign Host → HTTP 400 |
| Rule benchmark | `python benchmarks/run_benchmark.py` | Micro P 0.98 / R 0.89 / F1 0.94 on the 60-item **development** set (see caveat in docs/BENCHMARK.md) |
| Example project (expected PASS) | `examples/expense-approvals`: `reqproof analyze requirements/ && reqproof verify` | Quality gate PASS; verification PASS (8/8 requirements verified) |
| Demo project (expected FAIL) | `reqproof demo` → `analyze` / `verify` | Gate FAIL with 3 real defects; verification FAIL listing uncovered mandatory requirements |

## Independent review
Before release, a separate reviewer agent (which had not written the code) audited security and verdict
correctness and reproduced several problems, including two ways to get a **false PASS** (IDs from a skipped
test attached to a same-named passing test; multi-line decorators and class docstrings attributed to the
wrong test), ID-pattern collisions, a vacuous PASS when nothing was verified, a fail-open Stop hook on invalid
config, undetected stale evidence, repository config able to run commands from hooks/MCP, DNS rebinding and
a chunked-body size bypass on the local server. All were fixed; each has a regression test in
`tests/test_review_regressions.py`.

## What the tests cover
- Importers for all four formats, including line provenance and ID preservation.
- Every per-requirement rule with positive and negative cases; contradictions, duplicates, gaps, overrides, scoring.
- Stable IDs when a requirement is inserted.
- LLM adapters' request shapes (Anthropic, OpenAI-compatible local endpoint, Azure OpenAI) against mocked HTTP;
  the hallucination guard rejecting an invented requirement; unanchored LLM findings dropped; cost ledger.
- JUnit parsing (incl. a rejected entity-expansion payload), ID linking without leakage between tests,
  trace roll-up, policy decisions, real execution of a pytest suite, imported-results labelling.
- Stop hook in `off`, `warn` and `block` modes and loop protection; SessionStart context.
- REST API (preview vs. save, verify via JUnit upload, run history, input validation, security headers,
  no command-execution endpoint); MCP tools including workspace path confinement.
- Plugin/marketplace JSON, portable SKILL.md frontmatter, read-only verifier subagents, hook script safety.

## Not yet tested
- Live calls to Anthropic, OpenAI or Azure OpenAI APIs.
- The plugin inside a long interactive Claude Code session (hooks were tested by invoking the handlers
  and the shell script directly).
- Docker image build; Windows and macOS.
