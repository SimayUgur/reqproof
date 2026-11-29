# reqproof demo — clinic booking (synthetic)

Everything in this folder is invented for demonstration purposes.

```bash
reqproof analyze notes/     # extract requirements, run quality gates, draft acceptance criteria
reqproof handoff            # write CLAUDE.md / AGENTS.md instructions, TASKS.md and .feature files
reqproof verify             # run the tests, link them to IDs, produce evidence
```

The service in `app/` implements only part of the requirements on purpose. `reqproof verify`
therefore reports FAIL and lists exactly which mandatory requirements still have no passing test,
which is the point: "done" needs evidence.
