# reqproof quality rules

Generated from reqproof 0.1.0 (`reqproof rules`). Each rule names the ISO/IEC/IEEE 29148
characteristic it protects. `error` blocks the quality gate by default; `warning` should be resolved or
accepted explicitly; `info` is a prompt for review. Teams change severities in `reqproof.yaml`.

| Rule | Name | Default severity | Characteristic | What it flags |
|---|---|---|---|---|
| RP001 | vague-term | warning | unambiguous | Uses a subjective or vague term that different readers will interpret differently. |
| RP002 | unmeasurable-nfr | error | verifiable | Non-functional requirement without a measurable threshold (number and unit). |
| RP003 | placeholder | error | complete | Contains a placeholder such as TBD/TODO or an unresolved clarification marker. |
| RP004 | compound-requirement | warning | singular | States more than one requirement; split it so each can be tested and traced. |
| RP005 | escape-clause | warning | verifiable | Contains an escape clause (e.g. 'if possible') that makes the requirement untestable. |
| RP006 | universal-quantifier | info | feasible | Uses an absolute quantifier (always/never/all); confirm it is intended and testable. |
| RP007 | comparative-without-baseline | warning | verifiable | Uses a comparative or superlative without a baseline or target value. |
| RP008 | passive-without-agent | info | unambiguous | Passive voice hides who or what performs the action. |
| RP009 | unclear-obligation | info | necessary | Obligation level is unclear (no shall/must/should); priority cannot be derived. |
| RP010 | ambiguous-reference | info | unambiguous | Starts with a pronoun whose referent is not stated in the requirement. |
| RP011 | open-ended-list | warning | complete | Open-ended list ('etc.', 'and/or', 'such as') leaves the scope undefined. |
| RP012 | negative-requirement | info | verifiable | Negative requirement; make sure the absence of behaviour has an explicit test. |
| RP013 | duplicate | warning | necessary | Near-duplicate of another requirement. |
| RP014 | contradiction | error | consistent | Conflicts with another requirement (opposite obligation or different threshold). |
| RP015 | non-ears | info | conforming | Does not follow an EARS template (only reported when quality.require_ears is true). |
| RP016 | unverified-provenance | error | correct | LLM-proposed requirement whose cited excerpt could not be found in the source. |
| GP001 | missing-nfr-category | warning | complete | A non-functional category from the policy checklist is not addressed at all. |
| GP002 | missing-error-handling | warning | complete | No requirement describes behaviour for errors, invalid input or failures. |
| GP003 | open-question | info | complete | The sources contain an unanswered question that may hide a missing requirement. |
| GP004 | no-requirements | error | complete | No requirements could be identified in the sources. |
