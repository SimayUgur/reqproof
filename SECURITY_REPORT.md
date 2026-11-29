# Security report — v0.1.0

Date: 2026-11-30. Scope: everything in this repository.

## Automated scans
| Tool | Result |
|---|---|
| bandit 1.9.4 (`-r src`, demo app excluded) | 0 findings after review. Annotated (`# nosec`, with reason): `subprocess` import and two calls (running the approved test command as an argv list without a shell; `git` with fixed arguments), and three false positives where the string "pass" is a verdict, not a password. |
| pip-audit 2.x | No known vulnerabilities in the installed dependency set |
| detect-secrets | 0 potential secrets in tracked files |
| Custom scan for organisation identifiers, internal domains, cloud key formats and private keys | 0 matches |

## Third-party licences (runtime dependencies)
MIT: pydantic, pydantic-core, PyYAML, annotated-types, anyio, h11, fastapi, mcp, typing-inspection ·
BSD-3-Clause: httpx, httpcore, idna, click, starlette, uvicorn · PSF: defusedxml, typing-extensions ·
MPL-2.0: certifi (used unmodified). All compatible with Apache-2.0 distribution.

## Threat model and mitigations
| Threat | Mitigation |
|---|---|
| Malicious JUnit XML (entity expansion, huge files) | defusedxml; 20 MB limit; test covers an entity-expansion payload |
| Malicious requirement files | Text-only formats, 2 MB limit, binary rejection, no evaluation of content |
| Prompt-injected agent asks MCP to run commands or read files | MCP verify takes no arguments and runs only an approved `verify.command`; file paths confined to the workspace |
| Cloned repository or agent edits `verify.command` | Trust-on-first-use: a command runs only after a human approved that exact command for that workspace (stored outside the repo); hooks and MCP never approve |
| False PASS from mis-linked tests | AST-based attribution per (module, class, function); ambiguous matches link nothing; strict ID patterns; no PASS when nothing is verified |
| Stale or fabricated evidence | Evidence stores commit, worktree fingerprint and config hash; Stop hook flags changes and imported results |
| DNS rebinding / CSRF against the local UI | Host allow-list, Origin check on POST, streaming body cap |
| Browser-based attack on the local UI | Binds to 127.0.0.1; strict CSP (no inline scripts); UI renders via `textContent`; API never executes commands |
| Run-history path traversal | Run IDs with separators or leading dots rejected (tested) |
| Credential leakage | No secrets in config; keys read from environment variables named in config |
| Hook wedging a Claude Code session | Hook errors exit 0; `stop_hook_active` honoured; script exits 0 when the CLI is missing |

## Independent review
See TEST_EVIDENCE.md: findings from a separate reviewer agent were fixed before release, with regression tests.

## Known limitations
- No authentication on the local server (documented; not for network exposure).
- Once you approve a test command, it runs with your permissions — review it like any build script.
- The reviewer/verifier subagents lack Write/Edit tools but can run shell commands; this is separation of duties, not a sandbox.
- With an external LLM provider configured, source documents leave the machine.
