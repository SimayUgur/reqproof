# Security policy

## Supported versions
Only the latest release (currently 0.1.x) receives security fixes.

## Reporting a vulnerability
Please use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab).
Do not open a public issue. You should receive an acknowledgement within 7 days.

## Security model (v0.1)
- **Local tool.** The CLI, MCP server and web UI run on your machine with your permissions.
- **Command execution.** `reqproof verify` runs the `verify.command` from `reqproof.yaml` without a shell
  and with a timeout. Treat `reqproof.yaml` like any other build script in a repository you clone.
  The REST API never executes commands; the MCP verify tool accepts no command arguments.
- **Web UI.** No authentication. Binds to 127.0.0.1 by default; do not expose it on a network.
  Responses carry a strict Content-Security-Policy; the UI renders all data as text.
- **Untrusted input.** JUnit XML is parsed with defusedxml; input files are size-limited and binary files rejected.
- **Secrets.** Never stored by reqproof. Provider keys are read from environment variables named in config.
- **LLM data flow.** With a provider configured, source documents are sent to that provider. Use `offline`
  (default) or a local OpenAI-compatible endpoint for confidential material.

See `SECURITY_REPORT.md` for the scans run on each release.
