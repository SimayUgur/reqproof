"""Measure precision/recall of reqproof's per-requirement rules on a labelled, synthetic dataset.

Usage: python benchmarks/run_benchmark.py [--markdown docs/BENCHMARK.md]

Caveat (also printed in the report): the statements and labels were written by the reqproof
author, so results are optimistic. Independent, externally labelled datasets are welcome.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from reqproof.config import QualityPolicy
from reqproof.importers import priority_from_text
from reqproof.models import Priority, Requirement, RequirementKind, SourceRef
from reqproof.quality import RULES, analyze

HERE = Path(__file__).parent
EVALUATED = [f"RP{n:03d}" for n in range(1, 13)]


def load() -> list[dict]:
    return [json.loads(line) for line in (HERE / "requirements_smells.jsonl").read_text().splitlines() if line.strip()]


def run() -> tuple[dict[str, Counter], list[dict]]:
    stats: dict[str, Counter] = {r: Counter() for r in EVALUATED}
    misses: list[dict] = []
    policy = QualityPolicy(nfr_checklist=[])
    for item in load():
        prio = priority_from_text(item["text"])
        req = Requirement(
            id="REQ-001",
            text=item["text"],
            kind=RequirementKind(item["kind"]),
            category=item.get("category"),
            priority=prio if prio is not Priority.UNSPECIFIED else Priority.UNSPECIFIED,
            source=SourceRef(file="bench", line_start=1, line_end=1, excerpt=item["text"]),
        )
        found = {f.rule_id for f in analyze([req], policy).findings if f.rule_id in EVALUATED}
        expected = set(item["expected"])
        for rule in EVALUATED:
            if rule in found and rule in expected:
                stats[rule]["tp"] += 1
            elif rule in found:
                stats[rule]["fp"] += 1
                misses.append({"id": item["id"], "rule": rule, "type": "false positive", "text": item["text"]})
            elif rule in expected:
                stats[rule]["fn"] += 1
                misses.append({"id": item["id"], "rule": rule, "type": "false negative", "text": item["text"]})
    return stats, misses


def prf(c: Counter) -> tuple[float, float, float]:
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 1.0
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def markdown(stats: dict[str, Counter], misses: list[dict], n: int) -> str:
    total = sum(stats.values(), Counter())
    p, r, f = prf(total)
    lines = [
        "# Rule benchmark",
        "",
        f"Dataset: `benchmarks/requirements_smells.jsonl` — {n} synthetic requirement statements, each labelled with",
        "the smells a careful reviewer would flag. Reproduce with `python benchmarks/run_benchmark.py`.",
        "",
        "> **Caveat — read before quoting these numbers.** The statements and labels were written by the",
        "> reqproof author, and this set was also used *during development*: three rules were refined after",
        "> inspecting their misses here (escape-clause terms no longer double-count as vague terms; speed words",
        "> followed by a number are not vague; 'every <interval>' is a frequency, not a universal quantifier),",
        "> and two labels were corrected. It is a development set, not a held-out evaluation, so the scores are",
        "> optimistic. Independently labelled datasets are the top contribution we are asking for",
        "> (see CONTRIBUTING.md).",
        "",
        f"**Micro-average over rules RP001–RP012: precision {p:.2f}, recall {r:.2f}, F1 {f:.2f}**",
        "",
        "| Rule | Name | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for rule in EVALUATED:
        c = stats[rule]
        rp, rr, rf = prf(c)
        lines.append(
            f"| {rule} | {RULES[rule].name} | {c['tp']} | {c['fp']} | {c['fn']} | {rp:.2f} | {rr:.2f} | {rf:.2f} |"
        )
    lines += ["", "## Known misses", "", "| # | Rule | Type | Statement |", "|---|---|---|---|"]
    lines += [f"| {m['id']} | {m['rule']} | {m['type']} | {m['text']} |" for m in misses]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--markdown")
    args = ap.parse_args()
    stats, misses = run()
    report = markdown(stats, misses, len(load()))
    if args.markdown:
        Path(args.markdown).write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
