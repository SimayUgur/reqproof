"""Hand-off to coding agents: Claude Code (CLAUDE.md), Codex and others (AGENTS.md).

Writes a managed block between markers, so re-running is idempotent and the rest of the
user's file is never touched. Also writes an ordered task plan and Gherkin features.
"""

from __future__ import annotations

from pathlib import Path

from .config import STATE_DIRNAME
from .models import Priority, Spec
from .report import gherkin_features

BEGIN = "<!-- reqproof:begin (managed block, edits inside are overwritten) -->"
END = "<!-- reqproof:end -->"
_ORDER = {Priority.MUST: 0, Priority.SHOULD: 1, Priority.UNSPECIFIED: 2, Priority.COULD: 3, Priority.WONT: 4}


def agent_instructions(spec: Spec) -> str:
    must = [r.id for r in spec.requirements if r.priority is Priority.MUST]
    example = spec.acceptance_criteria[0].id if spec.acceptance_criteria else "AC-001-01"
    func = example.lower().replace("-", "_")
    return f"""{BEGIN}
## Requirements and evidence (reqproof)

This project's requirements live in `{STATE_DIRNAME}/spec.json` (readable copy: `{STATE_DIRNAME}/SPEC.md`).
Implementation tasks are in `{STATE_DIRNAME}/TASKS.md`; Gherkin scenarios in `{STATE_DIRNAME}/features/`.

Rules for coding agents:

1. Every test that proves an acceptance criterion must carry its ID in the test name or body,
   e.g. `def test_{func}_...` or a `# covers: {example}` comment.
2. Do not edit `{STATE_DIRNAME}/spec.json` by hand. If a requirement is wrong or unclear, stop and ask.
3. Before saying a task is done, run `reqproof verify` and report its verdict. A claim is only
   "done" when the evidence verdict is PASS. Never mark work complete based on your own judgement.
4. Mandatory requirements ({len(must)}): {", ".join(must[:30]) or "none"}{"…" if len(must) > 30 else ""}.
{END}"""


def upsert_block(path: Path, block: str) -> str:
    """Insert or replace the managed block; returns 'created' | 'updated' | 'unchanged'."""
    if not path.exists():
        path.write_text(block + "\n", encoding="utf-8")
        return "created"
    text = path.read_text(encoding="utf-8")
    start = text.find(BEGIN)
    end = text.find(END, start + len(BEGIN)) if start != -1 else -1
    if start != -1 and end != -1:
        new = text[:start] + block + text[end + len(END) :]
    else:
        new = text.rstrip() + "\n\n" + block + "\n"
    if new == text:
        return "unchanged"
    path.write_text(new, encoding="utf-8")
    return "updated"


def tasks_markdown(spec: Spec) -> str:
    ac_by_id = {a.id: a for a in spec.acceptance_criteria}
    lines = [
        f"# Implementation plan — {spec.project}",
        "",
        "Ordered by priority. Each task is done only when `reqproof verify` shows its criteria verified.",
        "",
    ]
    stories = sorted(spec.stories, key=lambda s: (_ORDER.get(s.priority, 9), s.id))
    for n, s in enumerate(stories, start=1):
        lines.append(f"## {n}. {s.id} — {s.title} ({s.priority.value})")
        lines.append("")
        lines.append(f"Requirements: {', '.join(s.requirement_ids) or '—'}")
        lines.append("")
        for ac_id in s.acceptance_criteria:
            ac = ac_by_id.get(ac_id)
            if ac:
                lines.append(f"- [ ] `{ac.id}` {ac.title}")
        lines.append("")
    orphans = [a for a in spec.acceptance_criteria if not a.story_id]
    if orphans:
        lines += ["## Cross-cutting and quality criteria", ""]
        lines += [f"- [ ] `{a.id}` {a.title} ({', '.join(a.requirement_ids)})" for a in orphans]
        lines.append("")
    return "\n".join(lines)


def handoff(spec: Spec, root: Path, targets: tuple[str, ...] = ("CLAUDE.md", "AGENTS.md")) -> dict[str, str]:
    state = root / STATE_DIRNAME
    state.mkdir(exist_ok=True)
    results: dict[str, str] = {}
    (state / "TASKS.md").write_text(tasks_markdown(spec), encoding="utf-8")
    results[f"{STATE_DIRNAME}/TASKS.md"] = "written"
    features = state / "features"
    features.mkdir(exist_ok=True)
    for old in features.glob("*.feature"):
        old.unlink()
    for name, content in gherkin_features(spec).items():
        (features / name).write_text(content, encoding="utf-8")
    results[f"{STATE_DIRNAME}/features/"] = "written"
    block = agent_instructions(spec)
    for target in targets:
        results[target] = upsert_block(root / target, block)
    return results
