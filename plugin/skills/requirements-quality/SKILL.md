---
name: requirements-quality
description: Turn messy requirements (notes, briefs, meeting transcripts, Spec Kit or OpenSpec specs, Gherkin) into a checked specification with stable IDs. Use when the user shares requirements, asks whether a spec is ready to build, or wants ambiguities, gaps and contradictions found before coding.
license: Apache-2.0
compatibility: Requires the reqproof CLI (install from https://github.com/SimayUgur/reqproof, see Setup). Works offline; an LLM provider is optional.
allowed-tools: Bash(reqproof --version) Bash(reqproof init) Bash(reqproof analyze *) Bash(reqproof show *) Bash(reqproof rules) Read
metadata:
  project: https://github.com/SimayUgur/reqproof
  version: 0.1.0
---

# Requirements quality gate

Use the `reqproof` CLI. It is deterministic by default; never invent its output.

## Setup (first use only)

This skill drives the open-source `reqproof` CLI (Apache-2.0, https://github.com/SimayUgur/reqproof).
Check that it is available with `reqproof --version`. If it is missing, do not install anything
yourself: tell the user the skill needs the CLI and show them the command to run, then continue
after they confirm:

```bash
pipx install "reqproof[all] @ git+https://github.com/SimayUgur/reqproof@v0.1.0"
# or, inside the project's virtual environment:
pip install "reqproof[all] @ git+https://github.com/SimayUgur/reqproof@v0.1.0"
```

## Steps

1. If `reqproof.yaml` does not exist in the project, run `reqproof init` once.
2. Run `reqproof analyze <files or folders>` on the sources the user named.
   - Formats are detected automatically: free text and transcripts, Spec Kit `spec.md`,
     OpenSpec `spec.md`, Gherkin `.feature`.
3. Read `.reqproof/SPEC.md`. Report to the user, in this order:
   - the gate verdict and readiness score,
   - every **error** (contradictions, unmeasurable NFRs, placeholders) with its requirement IDs,
   - the **questions for stakeholders** section, which turns findings into concrete questions.
4. Do not silently "fix" requirements. Requirements belong to the stakeholders. Propose rewrites
   and ask the user to confirm; after they edit the source, re-run `reqproof analyze` (IDs stay stable).
5. When the user accepts the spec, suggest `reqproof approve --by "<name>"` and `reqproof handoff`.

## Interpreting rules

Run `reqproof rules` for the full list, or read [reference/rules.md](reference/rules.md). Each rule names the ISO/IEC/IEEE 29148 characteristic it
protects (unambiguous, verifiable, singular, complete, consistent, ...). Severity guide:

- `error` blocks the quality gate (default policy `max_errors: 0`).
- `warning` should be resolved or explicitly accepted.
- `info` is a prompt for review, not a defect.
