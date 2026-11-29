# ADR 0005 — No command execution from remote or model-controlled inputs

- Status: accepted (2026-11-30)

## Decision
The REST API never runs commands; it only imports JUnit XML. The MCP `reqproof_verify` tool takes no
arguments and runs only `verify.command` from the committed `reqproof.yaml`. Commands run without a shell.
MCP file tools reject paths outside the workspace. The local server binds to 127.0.0.1 and has no auth in v0.1.

## Consequences
+ A prompt-injected agent or a malicious web page cannot make reqproof run arbitrary commands.
− Remote "run my tests" is not available until authentication and sandboxing exist (roadmap).
