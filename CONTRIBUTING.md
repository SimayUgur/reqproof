# Contributing to reqproof

Thank you for considering a contribution. reqproof is young and maintained by one person, so focused,
well-tested changes are the easiest to review.

## Most valuable contributions right now
1. **Labelled benchmark data.** Synthetic or properly anonymised requirement statements labelled with the
   smells a reviewer would flag (`benchmarks/requirements_smells.jsonl` format). Please never submit
   confidential or employer-owned material.
2. **Importer fixtures** for real-world Spec Kit / OpenSpec / Gherkin variations that break parsing.
3. **Rules** — a new rule needs: an ID, the ISO/IEC/IEEE 29148 characteristic it protects, positive and
   negative tests, and a benchmark run before/after.
4. **Test-linking support** for more languages in `verify.py`.

## Development setup
```bash
git clone https://github.com/SimayUgur/reqproof && cd reqproof
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest                       # unit, integration and end-to-end tests
ruff check src tests && ruff format --check src tests && mypy
python benchmarks/run_benchmark.py
claude plugin validate ./plugin   # if you change the Claude Code plugin
```

## Pull requests
- One topic per PR; include tests. CI must be green.
- Keep the core deterministic and offline-capable. Vendor SDKs belong behind adapters.
- Do not weaken security defaults (no shell execution, no command execution from API/MCP inputs).
- Describe user-visible changes in `CHANGELOG.md`.
- By contributing you agree that your contribution is licensed under Apache-2.0.

## Reporting bugs
Use the issue templates. Include the reqproof version, the command, and a minimal synthetic input.
Security issues: see SECURITY.md — do not open a public issue.
