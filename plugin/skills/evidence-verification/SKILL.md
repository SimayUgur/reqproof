---
name: evidence-verification
description: Prove that implemented work meets its requirements by running the tests and mapping results to requirement and acceptance-criterion IDs. Use before saying a task is done, when the user asks "is it finished?", or when a reqproof Stop hook reports missing evidence.
license: Apache-2.0
compatibility: Requires the reqproof CLI (install from https://github.com/SimayUgur/reqproof, see Setup); verify.command in reqproof.yaml must write JUnit XML (pytest --junitxml={junit}, jest-junit, go-junit-report, Surefire...).
allowed-tools: Bash(reqproof --version) Bash(reqproof verify) Bash(reqproof report *) Read
metadata:
  project: https://github.com/SimayUgur/reqproof
  version: 0.1.0
---

# Evidence before "done"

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

1. Run `reqproof verify`. It executes the configured test command (no shell), parses the JUnit
   XML, links each test to IDs and applies the policy in `reqproof.yaml`
   (default: every `must` requirement verified by passing tests).
2. Report the verdict exactly as printed: PASS, WARN or FAIL, with the reasons.
   Never describe work as complete when the verdict is not PASS.
   If reqproof says the test command has not been approved, ask the user to review it and run
   `reqproof trust` in their terminal. Never approve it yourself (`--trust`, `--yes`).
3. On FAIL:
   - failing tests → fix the code or the test, then re-run;
   - "uncovered" requirements → write ID-tagged tests (see the `acceptance-criteria` skill);
   - a requirement that cannot be tested as written → raise it with the user; do not weaken the policy.
4. Point the user to `.reqproof/EVIDENCE.md`. It records the commit, the spec and results hashes,
   the exact command and the traceability table, so a reviewer can check the claim independently.
