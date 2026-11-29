<p align="center"><img src="plugin/.claude-plugin/icon.png" width="96" alt="reqproof logo"></p>

<h1 align="center">reqproof</h1>

<p align="center"><b>The requirements-quality and evidence layer for AI coding agents.</b><br>
Lint requirements before an agent builds them. Prove they are met — with executed tests — before anyone says "done".</p>

<p align="center">
<a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue"></a>
<img alt="Status: alpha" src="https://img.shields.io/badge/status-alpha%20v0.1.0-orange">
<img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-informational">
<img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-6b5cff">
</p>

---

Spec-driven tools ([Spec Kit](https://github.com/github/spec-kit), [OpenSpec](https://github.com/Fission-AI/OpenSpec),
BMAD and others) are great at turning intent into tasks for coding agents. Two gaps remain in every workflow:

1. **Garbage in.** Requirements written by people — and especially notes and meeting transcripts — are vague,
   contradictory and incomplete. An agent will happily implement "the page should be fast".
2. **"Done" without proof.** Agents report success. Whether each requirement is actually covered by a passing
   test is rarely checked, and almost never recorded.

`reqproof` sits around whichever spec workflow you already use and closes both gaps:

```
 notes · transcripts · briefs          ┌───────────────────────┐        CLAUDE.md / AGENTS.md
 Spec Kit spec.md · OpenSpec spec.md ─▶│  analyze  (quality    │──▶ TASKS.md · .feature files
 Gherkin .feature                      │  gates, IDs, AC drafts)│     SARIF for CI
                                       └───────────┬───────────┘
                                                   │  stable IDs: REQ-001 · AC-001-01
          coding agent writes code + ID-tagged tests (Claude Code, Codex, a human…)
                                                   │
                                       ┌───────────▼───────────┐
 pytest · Jest · Go · JUnit XML ─────▶ │ verify (run tests, map │──▶ EVIDENCE.md · evidence.json
                                       │ results to IDs, gate)  │     PASS / WARN / FAIL
                                       └───────────────────────┘     (Stop hook blocks "done")
```

## What it does today (v0.1.0)

| Capability | Status |
|---|---|
| Extract requirements from free text, notes and meeting transcripts — every item keeps its source file and line | ✅ implemented & tested |
| Import Spec Kit `spec.md` (FR-/SC- IDs, Given/When/Then scenarios), OpenSpec `spec.md` (Requirement/Scenario), Gherkin `.feature` (ID tags preserved) | ✅ implemented & tested |
| 16 requirement rules (RP001–RP016) and 4 document-level gap rules (GP001–GP004), each mapped to an ISO/IEC/IEEE 29148 quality characteristic (vague terms, unmeasurable NFRs, placeholders, contradictions, duplicates, missing NFR categories, missing error handling …) | ✅ implemented & tested |
| Readiness score and configurable quality gate; SARIF 2.1.0 output for GitHub code scanning | ✅ implemented & tested |
| Stable IDs across re-runs (inserting a requirement does not renumber the others) | ✅ implemented & tested |
| Draft user stories and Given/When/Then acceptance criteria, marked *draft* until reviewed | ✅ implemented & tested |
| Hand-off: managed block in `CLAUDE.md` and `AGENTS.md`, ordered `TASKS.md`, `.feature` files | ✅ implemented & tested |
| Verification: run your test command (no shell), parse JUnit XML, link tests to IDs (name, `# covers:` comment, JUnit property), requirement→criterion→test trace, policy gate, evidence with commit and SHA-256 hashes | ✅ implemented & tested |
| Claude Code plugin: 3 skills, 3 subagents, `SessionStart` + `Stop` hooks, MCP server | ✅ implemented; validated with `claude plugin validate` |
| Optional LLM enrichment (Anthropic, OpenAI-compatible incl. local models, Azure OpenAI) with a hallucination guard and token/cost ledger | ✅ implemented; tested against mocked APIs, **not yet against live APIs** |
| Local web UI and REST API | ✅ implemented & tested (API); UI manually smoke-tested |
| Rule accuracy benchmark (precision/recall) | ✅ [published](docs/BENCHMARK.md) — small, author-labelled **development** set; read the caveat |
| Jira / Azure DevOps / Confluence connectors, multi-tenant SaaS, RBAC | 🗺️ [roadmap](ROADMAP.md) — not implemented |

Nothing above is a claim of production readiness. This is an alpha released on 2026-11-30.

## Quick start (2 minutes, no API key)

```bash
pip install "reqproof[all] @ git+https://github.com/SimayUgur/reqproof"   # PyPI release planned

reqproof demo clinic && cd clinic      # synthetic project: meeting notes + a half-built app with tests
reqproof analyze notes/                # → quality gate FAIL: a contradiction (24 h vs 48 h), unmeasurable NFRs…
reqproof handoff                       # → CLAUDE.md, AGENTS.md, .reqproof/TASKS.md, .reqproof/features/
reqproof verify                        # → asks you to approve the test command once, runs pytest;
                                       #   FAIL: lists the mandatory requirements with no passing test
reqproof serve                         # → http://127.0.0.1:8765 dashboard
```

Real output from the demo:

```
$ reqproof analyze notes/
Analyzed 2 source(s): 17 requirements, 11 stories, 18 acceptance criteria.
Quality gate: FAIL  score 90.7/100  errors 3  warnings 4  info 6
  error   RP002 REQ-009          Non-functional requirement (privacy) has no verifiable criterion ('in accordance with applicable').
  error   RP002 REQ-016          Non-functional requirement (security) has no verifiable criterion ('be secure').
  error   RP014 REQ-002,REQ-010  REQ-002 and REQ-010 set different values for the same quantity (24 vs 48 hour).
  warning GP001 doc              No requirement addresses 'accessibility'.
  warning RP001 REQ-005          Vague term(s) 'fast', 'user-friendly'.
  warning RP005 REQ-008          Escape clause 'if possible'.
  ...
$ reqproof verify
Verification: FAIL  tests 9 (passed 9, failed 0, skipped 0, linked 9)
  requirements verified 8/17 · criteria verified 9/18
  - REQ-007 (must) is uncovered; policy requires verified.
  ...
```

All nine tests pass — and the work is still not done. That difference is what reqproof makes visible.

<p align="center"><img src="docs/images/ui-traceability.png" width="900" alt="Traceability and evidence view of the local web UI"></p>
<p align="center"><sub>Local web UI (<code>reqproof serve</code>): every requirement and acceptance criterion with its verification status and the test that proves it.</sub></p>

## Use it with Claude Code

```text
/plugin install reqproof --marketplace SimayUgur/reqproof
```

(On Claude Code versions before 2.1.275: `/plugin marketplace add SimayUgur/reqproof`, then
`/plugin install reqproof@reqproof`.)

The plugin needs the CLI on your `PATH` (`pipx install "reqproof[all] @ git+https://github.com/SimayUgur/reqproof"`).
It adds:

- **Skills** `requirements-quality`, `acceptance-criteria`, `evidence-verification` — portable `SKILL.md`
  files that use only [Agent Skills](https://agentskills.io) standard frontmatter fields.
- **Subagents** `ba-validator` (requirements review), `acceptance-test-author`, and `independent-verifier`.
  The reviewer and verifier have no Write/Edit tools, but they can run shell commands, so treat this as a
  separation of duties, not a sandbox.
- **Hooks** — `SessionStart` adds the spec status to context; `Stop` checks evidence before Claude ends a turn.
  Set `hooks.stop` in `reqproof.yaml` to `off`, `warn` (default: message only, flags missing, stale or imported
  evidence) or `block` (runs the tests and sends Claude back to work with the failing IDs; `stop_hook_active`
  prevents loops; an unreadable config blocks instead of silently passing).
- **MCP server** — `reqproof_status`, `reqproof_analyze`, `reqproof_requirements`, `reqproof_criteria`,
  `reqproof_verify`. Tools only read inside the workspace and only run the *configured* test command.

Projects without `.reqproof/spec.json` are ignored.

**Command trust.** `verify.command` comes from the repository's `reqproof.yaml`, so reqproof never runs it — from
the CLI, a hook or the MCP server — until you have approved that exact command for that workspace
(`reqproof trust`, or the prompt on the first `reqproof verify`). If the command changes, it needs approval
again. Approvals are stored in your user config directory, outside every repository. To stop an agent from
editing the policy, add `"deny": ["Edit(reqproof.yaml)", "Write(reqproof.yaml)"]` to your Claude Code permissions.

**Codex and other agents:** `reqproof handoff` writes the same instructions to `AGENTS.md`; the MCP server works with
any MCP client; the CLI works anywhere.

## Linking tests to requirements

Any of these links a test to `AC-001-01` (separators `-`, `_`, `.` are interchangeable, case-insensitive):

```python
def test_ac_001_01_patient_books_online(): ...          # name

def test_confirmation_email_is_queued():
    # covers: AC-004-01                                   # comment (Python test files)
    ...

def test_x(record_property):
    record_property("covers", "AC-003-01")               # JUnit property (any language that emits it)
```

```js
it("AC-001-01 books an appointment", ...)               // JS/TS: put the ID in the test title
```

A requirement is **verified** when all of its acceptance criteria are verified (or, if it has none, a directly
linked test passes). The default policy requires every `must` requirement to be verified and every `should`
requirement to be covered. Change it in `reqproof.yaml`.

## Use it in CI

```yaml
- run: pip install "reqproof @ git+https://github.com/SimayUgur/reqproof"
- run: reqproof analyze docs/requirements/ --sarif reqproof.sarif --fail-on fail
- uses: github/codeql-action/upload-sarif@v3
  with: { sarif_file: reqproof.sarif }
- run: pytest --junitxml=junit.xml || true
- run: reqproof verify --junit junit.xml          # evidence is labelled "imported results"
# or let reqproof run the tests itself (the workflow author approves the command explicitly):
- run: reqproof verify --trust
```

## Configuration

`reqproof init` writes a commented `reqproof.yaml`. Everything organisation-specific lives there: the NFR
checklist, gate thresholds, rule overrides, extra vague terms, the test command, the verification policy, the
LLM provider and model prices. Secrets are never stored — the provider section only names the environment
variable that holds a key. Without a provider the tool is fully offline and deterministic.

**Cost reporting.** With an LLM provider configured, reqproof records input/output tokens per stage from the
provider's `usage` field. It estimates USD cost **only** for models whose prices you entered under `pricing:`.
It never guesses prices, and it does not measure Claude Code subscription usage (subscriptions are not billed
per token).

## How it decides — design principles

- **Deterministic rules decide; an LLM may only propose.** Model-proposed requirements must quote an excerpt
  that exists in the source (exact or ≥80 % token match), otherwise they are rejected and reported (RP016).
  Model findings must reference real IDs and do not affect the gate unless you opt in.
- **Evidence comes from executed tests, not from claims.** Imported results are labelled as such, and evidence
  records the commit, a fingerprint of uncommitted changes and the config hash, so stale evidence is detected.
- **Fail closed.** Ambiguous test-to-ID links link to nothing; a spec with nothing verified is never PASS.
- **Everything traces to a source line or a test result.**
- **No hidden state.** A spec is a JSON file you can diff and review in a pull request.

Read [ARCHITECTURE.md](ARCHITECTURE.md) and the [decision records](docs/adr/).

## Limitations (honest list)

- English-language rules only in v0.1. Extraction from free text is heuristic and misses requirements phrased
  without modal verbs; use an LLM provider or structured inputs for better recall.
- Drafted acceptance criteria are generic until a human or an LLM refines them — they are marked as drafts.
- Comment-based linking reads Python test files only (parsed with `ast`); other languages link through test
  names or JUnit properties.
- The rule benchmark is small (60 statements), author-labelled and used during development.
- The web server has no authentication; it binds to 127.0.0.1 and must not be exposed.
- Not yet published on PyPI; install from Git.

## Project status and contributing

reqproof is new and maintained by one person. Issues, real-world (anonymised or synthetic) requirement samples,
and independently labelled benchmark data are the most valuable contributions — see
[CONTRIBUTING.md](CONTRIBUTING.md) and the issues labelled `good first issue`.

Licensed under [Apache-2.0](LICENSE). All example data in this repository is synthetic.
