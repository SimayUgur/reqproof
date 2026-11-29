# Example: expense approvals (synthetic, passes both gates)

A Spec Kit-style `spec.md` with clean requirements and a small service whose tests carry the
acceptance-criterion IDs. CI runs this example to dogfood reqproof.

```bash
reqproof analyze requirements/   # Quality gate: PASS
reqproof verify                  # Verification: PASS — every requirement verified by a passing test
```
