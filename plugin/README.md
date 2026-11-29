# reqproof — Claude Code plugin

Requirements quality gates and test-evidence verification for Claude Code. The plugin teaches Claude to check
requirements before building them, to tag tests with acceptance-criterion IDs, and to prove completion with
executed tests instead of claims.

## Install
```text
/plugin install reqproof --marketplace SimayUgur/reqproof
```

(On Claude Code versions before 2.1.275: `/plugin marketplace add SimayUgur/reqproof`, then
`/plugin install reqproof@reqproof`.)
The plugin calls the `reqproof` CLI, which must be on your PATH:
`pipx install "reqproof[all] @ git+https://github.com/SimayUgur/reqproof"`.

## Contents
- Skills: `requirements-quality`, `acceptance-criteria`, `evidence-verification` (portable Agent Skills frontmatter).
- Subagents: `ba-validator` and `independent-verifier` (both read-only), `acceptance-test-author`.
- Hooks: `SessionStart` (spec status in context) and `Stop` (evidence check; `off`/`warn`/`block` via `reqproof.yaml`).
- MCP server: `reqproof mcp` with status, analyze, requirements, criteria and verify tools.

Projects without `.reqproof/spec.json` are ignored. See the main README for details and limitations.
