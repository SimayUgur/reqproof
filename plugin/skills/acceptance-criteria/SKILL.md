---
name: acceptance-criteria
description: Review and refine the Given/When/Then acceptance criteria reqproof drafted for each requirement, and write tests that carry the criterion IDs. Use when implementing a story from .reqproof/TASKS.md or when the user asks for acceptance criteria or BDD scenarios.
license: Apache-2.0
compatibility: Requires the reqproof CLI and an existing .reqproof/spec.json (run reqproof analyze first).
allowed-tools: Bash(reqproof show *) Bash(reqproof report *) Read Grep Glob
metadata:
  project: https://github.com/SimayUgur/reqproof
  version: 0.1.0
---

# Acceptance criteria and ID-tagged tests

1. Read `.reqproof/TASKS.md` and pick the next task in order (mandatory items first).
2. For each criterion of the task (IDs like `AC-001-01`), read its Given/When/Then in
   `.reqproof/SPEC.md` or `.reqproof/features/`. Criteria marked *draft* were generated
   deterministically and may be generic; make the test concrete, but do not change what the
   requirement asks for. If the criterion is wrong, tell the user instead of testing something else.
3. Write at least one test per criterion and put the ID in the test:
   - name: `def test_ac_001_01_rejects_double_booking():` (separators `-`/`_` are interchangeable), or
   - comment inside the test: `# covers: AC-001-01`, or
   - pytest property: `record_property("covers", "AC-001-01")`, or
   - for JS/TS and other runners: put the ID in the test title, e.g. `it("AC-001-01 rejects double booking")`.
4. A test must exercise the behaviour, not just reference the ID. Tests that only assert `True`
   are not evidence.
5. Then use the `evidence-verification` skill.
