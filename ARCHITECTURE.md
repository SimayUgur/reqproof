# Architecture

This document separates **what v0.1.0 implements** from **the target platform**. Anything in the target
section that is not in the implemented section does not exist yet.

## 1. Implemented (v0.1.0)

```
                 ┌──────────────────────────── interfaces ─────────────────────────────┐
                 │  CLI (argparse)   REST API + web UI (FastAPI)   MCP server (stdio)  │
                 │  Claude Code plugin: skills · subagents · hooks → CLI / MCP          │
                 └───────────────────────────────┬──────────────────────────────────────┘
                                                 │ typed artefacts (Pydantic v2)
 ┌──────────── analysis pipeline (pipeline.py) ──┴──────────────────────────────────────┐
 │ intake        importers            [LLM proposals]   IDs          quality    stories  │
 │ gating ──▶ text/transcript ──▶ provenance-checked ──▶ stable ──▶ rules ──▶ & ACs     │
 │ (size,     Spec Kit, OpenSpec,  (optional)            IDs        + gate    (drafts)  │
 │  binary,   Gherkin                                                                     │
 │  encoding)                                                                              │
 └──────────────────────────────────────────────┬─────────────────────────────────────────┘
                                                │ Spec (.reqproof/spec.json)
         handoff.py ──▶ CLAUDE.md / AGENTS.md managed block · TASKS.md · .feature files
                                                │
 ┌────────────── verification (verify.py) ──────┴─────────────────────────────────────────┐
 │ run verify.command (no shell, timeout) or import JUnit XML ──▶ defusedxml parse ──▶     │
 │ link tests to IDs (name · property · Python comment) ──▶ trace (AC → requirement) ──▶   │
 │ policy gate ──▶ Evidence (commit, dirty flag, spec + results SHA-256, command, env)     │
 └──────────────────────────────────────────────┬─────────────────────────────────────────┘
                                                │ .reqproof/evidence.json · EVIDENCE.md
                               store.py: file-based workspace + immutable run history
```

### Module map

| Module | Responsibility |
|---|---|
| `models.py` | All artefacts: `Requirement`, `Finding`, `UserStory`, `AcceptanceCriterion`, `Spec`, `Evidence`, `TraceRow`, `UsageRecord`. Versioned schema (`schema_version`). |
| `config.py` | `reqproof.yaml` model. Organisation-specific policy lives here, never in code. |
| `textutil.py`, `lexicon.py` | Sentence splitting with line tracking, transcript speaker removal, quantities/units, word lists. |
| `importers.py` | Format detection and importers (text, Spec Kit, OpenSpec, Gherkin); EARS pattern detection; priority, kind, category, actor heuristics. |
| `quality.py` | Rule registry (ID, severity, ISO/IEC/IEEE 29148 characteristic), per-requirement rules, pairwise consistency rules, gap rules, score, gate. |
| `provenance.py` | Exact/fuzzy excerpt location — the hallucination guard. |
| `stories.py` | Deterministic story and Given/When/Then drafting with stable AC IDs. |
| `llm.py` | Provider adapters over plain HTTP (Anthropic Messages, OpenAI-compatible, Azure OpenAI), token ledger, validated enrichment steps. |
| `pipeline.py` | Orchestrates analysis; stable ID assignment and reuse. |
| `verify.py` | Test execution, JUnit parsing, ID linking, trace, policy decision, evidence. |
| `handoff.py`, `report.py` | Agent instructions, task plan, Markdown/SARIF/Gherkin/CSV renderers. |
| `store.py` | `.reqproof/` state and run history. |
| `hooks.py`, `mcp_server.py`, `server.py`, `cli.py` | Interfaces. |

### Key properties

- **Deterministic core.** Same inputs and config → same spec (except timestamps). LLM steps are optional
  and gated by validation.
- **Stable IDs.** Source IDs (`FR-001`) are kept; otherwise `REQ-nnn` IDs are reused for unchanged
  requirements across runs (exact or ≥0.9 Jaccard text match) and new ones get the next free number.
- **Traceability.** Requirement → source line; AC → requirement/story; test → AC/requirement; evidence →
  commit + hashes.
- **No command execution from remote inputs.** The web API only accepts JUnit XML; the MCP verify tool only
  runs the configured command.

## 2. Target platform (roadmap, not implemented)

The long-term product is a modular **agentic engineering platform** that connects business analysis with
AI-assisted software delivery and independent verification. reqproof v0.1 is its first vertical slice: the
contract (requirements with IDs) and the proof (evidence) that every other module plugs into.

```
            Enterprise data & integrations: Jira · Azure DevOps · GitHub/GitLab · Confluence · SharePoint · documents
                                         │ connectors (planned) · MCP · REST
          ┌──────────────────────────────┴──────────────────────────────┐
          │           Orchestration (workflows, handoffs, approvals)     │
          └──────────────┬───────────────────────────────┬──────────────┘
       AI business analysis                         Engineering agents
   requirements ✅ · gap analysis ✅ ·           Claude Code ✅ · Codex (AGENTS.md ✅) ·
   user stories ✅ · acceptance criteria ✅ ·     architecture · repository intelligence ·
   traceability ✅ · BA validator ✅ ·            code review · security · QA ✅ (verify) ·
   process modelling (planned)                    performance (planned)
          └──────────────┬───────────────────────────────┬──────────────┘
          Shared: quality gates ✅ · evaluation (benchmark ✅) · token & cost ledger ✅ ·
          governance/audit (evidence ✅; audit log planned) · RBAC/SSO/tenancy (planned)
                        Interfaces: CLI ✅ · API ✅ · web UI ✅ · MCP ✅ · plugin ✅
```

Design rules for growing into the platform:

1. **The spec and the evidence are the stable contracts.** New modules read and write `Spec`/`Evidence`
   (versioned schemas) rather than calling each other's internals.
2. **Adapters at the edges.** Model providers, tracker connectors and test runners are adapters behind small
   protocols; the core never imports a vendor SDK.
3. **Tenancy is additive.** The file store is one `Store` implementation; a database-backed, tenant-scoped
   store implements the same interface. Workspaces map to tenants/projects.
4. **Open core.** The core engine, rules, CLI, plugin and local UI stay Apache-2.0. Hosted multi-tenant
   features (SSO, RBAC, central audit, connectors at scale) may become a commercial layer, without moving
   existing open features behind it.

See [ROADMAP.md](ROADMAP.md) for sequencing and [docs/adr](docs/adr/) for decisions.
