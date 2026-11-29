# Rule benchmark

Dataset: `benchmarks/requirements_smells.jsonl` — 60 synthetic requirement statements, each labelled with
the smells a careful reviewer would flag. Reproduce with `python benchmarks/run_benchmark.py`.

> **Caveat — read before quoting these numbers.** The statements and labels were written by the
> reqproof author, and this set was also used *during development*: three rules were refined after
> inspecting their misses here (escape-clause terms no longer double-count as vague terms; speed words
> followed by a number are not vague; 'every <interval>' is a frequency, not a universal quantifier),
> and two labels were corrected. It is a development set, not a held-out evaluation, so the scores are
> optimistic. Independently labelled datasets are the top contribution we are asking for
> (see CONTRIBUTING.md).

**Micro-average over rules RP001–RP012: precision 0.98, recall 0.89, F1 0.94**

| Rule | Name | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|
| RP001 | vague-term | 13 | 0 | 2 | 1.00 | 0.87 | 0.93 |
| RP002 | unmeasurable-nfr | 8 | 0 | 1 | 1.00 | 0.89 | 0.94 |
| RP003 | placeholder | 2 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| RP004 | compound-requirement | 3 | 0 | 1 | 1.00 | 0.75 | 0.86 |
| RP005 | escape-clause | 2 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| RP006 | universal-quantifier | 3 | 1 | 0 | 0.75 | 1.00 | 0.86 |
| RP007 | comparative-without-baseline | 1 | 0 | 1 | 1.00 | 0.50 | 0.67 |
| RP008 | passive-without-agent | 6 | 0 | 1 | 1.00 | 0.86 | 0.92 |
| RP009 | unclear-obligation | 4 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| RP010 | ambiguous-reference | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| RP011 | open-ended-list | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| RP012 | negative-requirement | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |

## Known misses

| # | Rule | Type | Statement |
|---|---|---|---|
| 32 | RP008 | false negative | Notifications should be sent where appropriate. |
| 34 | RP006 | false positive | The system shall log every failed sign-in attempt with the user name, source IP and timestamp. |
| 35 | RP007 | false negative | The search results shall be ranked optimally. |
| 44 | RP002 | false negative | The system shall comply with applicable regulations. |
| 47 | RP001 | false negative | The documentation shall be comprehensive. |
| 56 | RP004 | false negative | Reports shall be printable, exportable and shareable. |
| 57 | RP001 | false negative | The search shall tolerate minor typos in product names. |
