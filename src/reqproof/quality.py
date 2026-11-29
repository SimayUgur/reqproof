"""Deterministic requirements-quality gates.

Each rule maps to a quality characteristic for individual requirements or requirement sets
defined in ISO/IEC/IEEE 29148 (unambiguous, verifiable, singular, complete, consistent,
feasible, necessary, ...). Rules are pure functions over typed requirements, so the same input
always yields the same findings. An LLM may *propose* extra findings elsewhere, but it never
changes what these rules decide.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import combinations

from .config import QualityPolicy
from .lexicon import (
    AMBIGUOUS_PRONOUNS,
    COMPARATIVES,
    ERROR_HANDLING_TERMS,
    ESCAPE_CLAUSES,
    OPEN_ENDED,
    PLACEHOLDERS,
    UNIVERSALS,
    VAGUE_TERMS,
)
from .models import (
    Finding,
    GateVerdict,
    Priority,
    QualityReport,
    Requirement,
    RequirementKind,
    Severity,
)
from .textutil import MODAL_PATTERN, content_words, jaccard, normalize, quantities

RULES_VERSION = "1"


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    severity: Severity
    characteristic: str
    description: str


RULES: dict[str, Rule] = {
    r.id: r
    for r in [
        Rule(
            "RP001",
            "vague-term",
            Severity.WARNING,
            "unambiguous",
            "Uses a subjective or vague term that different readers will interpret differently.",
        ),
        Rule(
            "RP002",
            "unmeasurable-nfr",
            Severity.ERROR,
            "verifiable",
            "Non-functional requirement without a measurable threshold (number and unit).",
        ),
        Rule(
            "RP003",
            "placeholder",
            Severity.ERROR,
            "complete",
            "Contains a placeholder such as TBD/TODO or an unresolved clarification marker.",
        ),
        Rule(
            "RP004",
            "compound-requirement",
            Severity.WARNING,
            "singular",
            "States more than one requirement; split it so each can be tested and traced.",
        ),
        Rule(
            "RP005",
            "escape-clause",
            Severity.WARNING,
            "verifiable",
            "Contains an escape clause (e.g. 'if possible') that makes the requirement untestable.",
        ),
        Rule(
            "RP006",
            "universal-quantifier",
            Severity.INFO,
            "feasible",
            "Uses an absolute quantifier (always/never/all); confirm it is intended and testable.",
        ),
        Rule(
            "RP007",
            "comparative-without-baseline",
            Severity.WARNING,
            "verifiable",
            "Uses a comparative or superlative without a baseline or target value.",
        ),
        Rule(
            "RP008",
            "passive-without-agent",
            Severity.INFO,
            "unambiguous",
            "Passive voice hides who or what performs the action.",
        ),
        Rule(
            "RP009",
            "unclear-obligation",
            Severity.INFO,
            "necessary",
            "Obligation level is unclear (no shall/must/should); priority cannot be derived.",
        ),
        Rule(
            "RP010",
            "ambiguous-reference",
            Severity.INFO,
            "unambiguous",
            "Starts with a pronoun whose referent is not stated in the requirement.",
        ),
        Rule(
            "RP011",
            "open-ended-list",
            Severity.WARNING,
            "complete",
            "Open-ended list ('etc.', 'and/or', 'such as') leaves the scope undefined.",
        ),
        Rule(
            "RP012",
            "negative-requirement",
            Severity.INFO,
            "verifiable",
            "Negative requirement; make sure the absence of behaviour has an explicit test.",
        ),
        Rule("RP013", "duplicate", Severity.WARNING, "necessary", "Near-duplicate of another requirement."),
        Rule(
            "RP014",
            "contradiction",
            Severity.ERROR,
            "consistent",
            "Conflicts with another requirement (opposite obligation or different threshold).",
        ),
        Rule(
            "RP015",
            "non-ears",
            Severity.INFO,
            "conforming",
            "Does not follow an EARS template (only reported when quality.require_ears is true).",
        ),
        Rule(
            "RP016",
            "unverified-provenance",
            Severity.ERROR,
            "correct",
            "LLM-proposed requirement whose cited excerpt could not be found in the source.",
        ),
        Rule(
            "GP001",
            "missing-nfr-category",
            Severity.WARNING,
            "complete",
            "A non-functional category from the policy checklist is not addressed at all.",
        ),
        Rule(
            "GP002",
            "missing-error-handling",
            Severity.WARNING,
            "complete",
            "No requirement describes behaviour for errors, invalid input or failures.",
        ),
        Rule(
            "GP003",
            "open-question",
            Severity.INFO,
            "complete",
            "The sources contain an unanswered question that may hide a missing requirement.",
        ),
        Rule(
            "GP004",
            "no-requirements",
            Severity.ERROR,
            "complete",
            "No requirements could be identified in the sources.",
        ),
    ]
}

# Words that frequently precede a vague adjective inside a *measurable* phrase, e.g.
# "within 2 seconds is fast enough" still needs flagging, so we do not whitelist much.
_TERM_CACHE: dict[tuple[str, ...], re.Pattern[str]] = {}


def _term_regex(terms: Iterable[str]) -> re.Pattern[str]:
    key = tuple(sorted(set(terms), key=len, reverse=True))
    if key not in _TERM_CACHE:
        alternation = "|".join(re.escape(t) for t in key)
        _TERM_CACHE[key] = re.compile(rf"(?<![\w-])({alternation})(?![\w-])", re.IGNORECASE)
    return _TERM_CACHE[key]


def _find_terms(text: str, terms: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(m.group(1).lower() for m in _term_regex(terms).finditer(text)))


def _finding(
    rule_id: str,
    message: str,
    req_ids: list[str],
    evidence: str | None = None,
    suggestion: str | None = None,
    question: str | None = None,
) -> Finding:
    rule = RULES[rule_id]
    return Finding(
        rule_id=rule.id,
        rule_name=rule.name,
        severity=rule.severity,
        characteristic=rule.characteristic,
        message=message,
        requirement_ids=req_ids,
        evidence=evidence,
        suggestion=suggestion,
        question=question,
    )


# --------------------------------------------------------------------------- per-requirement rules

_PASSIVE = re.compile(
    r"\b(?:shall|must|should|will|is to|are to)\s+(?:not\s+)?be\s+(\w+(?:ed|en|wn))\b(?!\s+by\b)",
    re.IGNORECASE,
)
_NEGATIVE = re.compile(r"\b(shall not|must not|should not|will not|won't|cannot|can't|never)\b", re.IGNORECASE)
_COMPOUND = re.compile(r"\b(?:and|as well as|;)\s+(?:also\s+)?(?:shall|must|should|will)\b", re.IGNORECASE)


_SPEED_WORDS = {"fast", "quick", "quickly", "rapid", "responsive"}


def _rp001(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(req.text, (*VAGUE_TERMS, *policy.extra_vague_terms))
    escape = " ".join(_find_terms(req.text, ESCAPE_CLAUSES))
    terms = [t for t in terms if t not in escape]  # already reported as an escape clause (RP005)
    if quantities(req.text):
        terms = [t for t in terms if t not in _SPEED_WORDS]  # "fast, within 200 ms" is defined by the number
    if not terms:
        return []
    quoted = ", ".join(f"'{t}'" for t in terms)
    return [
        _finding(
            "RP001",
            f"Vague term(s) {quoted}.",
            [req.id],
            evidence=quoted,
            suggestion="Replace with an observable, measurable statement (who, what, how much, how fast).",
            question=f"What exactly does {quoted} mean for {req.id}? Give a measurable target.",
        )
    ]


_MEASURABLE_CATEGORIES = {
    "performance",
    "scalability",
    "availability",
    "reliability",
    "usability",
    "accessibility",
}
_ABSTRACT_QUALITY = re.compile(
    r"\b(?:be|is|are|remain|stay)\s+(?:fully\s+|highly\s+|very\s+)?(secure|safe|compliant|private|protected|"
    r"robust|reliable|stable|scalable|available|usable|accessible|performant|maintainable)\b"
    r"|\bin (?:accordance|compliance|line) with (?:all\s+)?(?:applicable|relevant|current|the)\b",
    re.IGNORECASE,
)
_STANDARD_ANCHOR = re.compile(
    r"\b(wcag\s*\d|owasp|iso[/ ]?\s*\d|soc\s*2|tls\s*1\.\d|aes-?\d+|gdpr|kvkk|hipaa|pci[- ]dss|nist)\b",
    re.IGNORECASE,
)


def _rp002(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    if req.kind is not RequirementKind.NON_FUNCTIONAL or quantities(req.text):
        return []
    if _STANDARD_ANCHOR.search(req.text):
        return []  # anchored to an external, checkable standard
    abstract = _ABSTRACT_QUALITY.search(req.text)
    if req.category not in _MEASURABLE_CATEGORIES and not abstract:
        return []  # e.g. "changes must be logged with user and timestamp" is concrete and testable
    finding = _finding(
        "RP002",
        f"Non-functional requirement ({req.category or 'unclassified'}) has no verifiable criterion"
        + (f" ('{abstract.group(0)}')." if abstract else "."),
        [req.id],
        suggestion="Add a measurable threshold or name the exact standard/control, e.g. "
        "'p95 < 300 ms at 200 rps' or 'passwords hashed with Argon2id'.",
        question=f"Which threshold or named standard proves {req.id} is met, and how will it be measured?",
    )
    if req.priority is not Priority.MUST:
        finding.severity = Severity.WARNING
    return [finding]


def _rp003(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(req.text, PLACEHOLDERS)
    if "[needs clarification" in req.text.lower() and "needs clarification" not in terms:
        terms.append("needs clarification")
    if not terms:
        return []
    return [
        _finding(
            "RP003",
            f"Placeholder {', '.join(terms)} left in the requirement.",
            [req.id],
            evidence=", ".join(terms),
            question=f"Who will resolve the open point in {req.id}, and by when?",
        )
    ]


def _rp004(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    modals = [m.group(1).lower() for m in MODAL_PATTERN.finditer(req.text)]
    strong = [m for m in modals if m in {"shall", "must", "should", "will", "shall not", "must not"}]
    if len(strong) >= 2 or _COMPOUND.search(req.text):
        return [
            _finding(
                "RP004",
                "More than one obligation in a single statement.",
                [req.id],
                suggestion="Split into separate requirements with one 'shall/must' each.",
            )
        ]
    return []


def _rp005(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(req.text, ESCAPE_CLAUSES)
    if not terms:
        return []
    return [
        _finding(
            "RP005",
            f"Escape clause {', '.join(repr(t) for t in terms)}.",
            [req.id],
            evidence=", ".join(terms),
            suggestion="State the exact condition under which the behaviour applies.",
        )
    ]


_FREQUENCY = re.compile(r"\bevery\s+(?:\d+|other|day|week|month|hour|minute|year|night)\b", re.IGNORECASE)


def _rp006(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(_FREQUENCY.sub(" ", req.text), UNIVERSALS)  # "every 5 minutes" is a frequency
    if not terms:
        return []
    return [
        _finding(
            "RP006",
            f"Absolute quantifier {', '.join(repr(t) for t in terms)}.",
            [req.id],
            evidence=", ".join(terms),
        )
    ]


def _rp007(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(req.text, COMPARATIVES)
    if not terms or quantities(req.text):
        return []
    return [
        _finding(
            "RP007",
            f"Comparative {', '.join(repr(t) for t in terms)} without a baseline.",
            [req.id],
            evidence=", ".join(terms),
            question=f"Better/faster than what, and by how much, for {req.id}?",
        )
    ]


def _rp008(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    if _find_terms(req.text, PLACEHOLDERS):
        return []  # "is to be decided" is a placeholder (RP003), not a passive requirement
    m = _PASSIVE.search(req.text)
    if not m:
        return []
    return [
        _finding(
            "RP008",
            f"Passive construction 'be {m.group(1)}' without an agent.",
            [req.id],
            evidence=m.group(0),
            suggestion="Name the actor or component responsible.",
        )
    ]


def _rp009(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    if req.priority is not Priority.UNSPECIFIED:
        return []
    return [_finding("RP009", "Obligation level unclear; use shall/must (mandatory) or should (desirable).", [req.id])]


def _rp010(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    first = normalize(req.text).split(" ", 1)[0] if req.text.strip() else ""
    if first in AMBIGUOUS_PRONOUNS:
        return [_finding("RP010", f"Starts with the pronoun '{first}'.", [req.id], evidence=first)]
    return []


def _rp011(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    terms = _find_terms(req.text, OPEN_ENDED)
    if not terms:
        return []
    return [
        _finding(
            "RP011",
            f"Open-ended wording {', '.join(repr(t) for t in terms)}.",
            [req.id],
            evidence=", ".join(terms),
            suggestion="List the complete set explicitly.",
        )
    ]


def _rp012(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    m = _NEGATIVE.search(req.text)
    if not m:
        return []
    return [_finding("RP012", f"Negative requirement ('{m.group(1)}').", [req.id], evidence=m.group(1))]


def _rp015(req: Requirement, policy: QualityPolicy) -> list[Finding]:
    if not policy.require_ears or req.ears_pattern or req.kind is RequirementKind.CONSTRAINT:
        return []
    return [
        _finding(
            "RP015",
            "Not written in an EARS pattern.",
            [req.id],
            suggestion="e.g. 'When <trigger>, the <system> shall <response>.'",
        )
    ]


PER_REQUIREMENT: list[Callable[[Requirement, QualityPolicy], list[Finding]]] = [
    _rp001,
    _rp002,
    _rp003,
    _rp004,
    _rp005,
    _rp006,
    _rp007,
    _rp008,
    _rp009,
    _rp010,
    _rp011,
    _rp012,
    _rp015,
]

# --------------------------------------------------------------------------- set-level rules

_POLARITY = re.compile(r"\b(shall not|must not|should not|never|cannot|can't|will not|won't|no longer)\b", re.I)


def _pairwise(reqs: list[Requirement]) -> list[Finding]:
    findings: list[Finding] = []
    bags = {r.id: content_words(r.text) for r in reqs}
    for a, b in combinations(reqs, 2):
        sim = jaccard(bags[a.id], bags[b.id])
        if sim < 0.5:
            continue
        neg_a, neg_b = bool(_POLARITY.search(a.text)), bool(_POLARITY.search(b.text))
        qa, qb = quantities(a.text), quantities(b.text)
        units_a, units_b = {u: v for v, u in qa}, {u: v for v, u in qb}
        shared = set(units_a) & set(units_b)
        numeric_conflict = any(units_a[u] != units_b[u] for u in shared)
        if neg_a != neg_b and sim >= 0.6:
            findings.append(
                _finding(
                    "RP014",
                    f"{a.id} and {b.id} state opposite obligations about the same behaviour.",
                    [a.id, b.id],
                    question=f"Which one is correct: {a.id} or {b.id}?",
                )
            )
        elif numeric_conflict and neg_a == neg_b:
            unit = sorted(shared)[0]
            findings.append(
                _finding(
                    "RP014",
                    f"{a.id} and {b.id} set different values for the same quantity "
                    f"({units_a[unit]:g} vs {units_b[unit]:g} {unit}).",
                    [a.id, b.id],
                    question=f"Which threshold applies: {units_a[unit]:g} or {units_b[unit]:g} {unit}?",
                )
            )
        elif sim >= 0.85 and neg_a == neg_b and qa == qb:
            findings.append(
                _finding(
                    "RP013",
                    f"{a.id} and {b.id} are near-duplicates ({sim:.0%} overlap).",
                    [a.id, b.id],
                    suggestion="Merge them or explain the difference.",
                )
            )
    return findings


def _gaps(reqs: list[Requirement], policy: QualityPolicy) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    present = {r.category for r in reqs if r.category}
    missing = [c for c in policy.nfr_checklist if c not in present]
    for category in missing:
        findings.append(
            _finding(
                "GP001",
                f"No requirement addresses '{category}'.",
                [],
                question=f"What are the {category} expectations? If none apply, record that decision explicitly.",
            )
        )
    functional = [r for r in reqs if r.kind is RequirementKind.FUNCTIONAL]
    if functional and not any(_find_terms(r.text, ERROR_HANDLING_TERMS) for r in reqs):
        findings.append(
            _finding(
                "GP002",
                "No requirement covers errors, invalid input or failure behaviour.",
                [],
                question="What should happen when input is invalid or a dependency fails?",
            )
        )
    return findings, missing


# --------------------------------------------------------------------------- engine


def _apply_overrides(findings: list[Finding], policy: QualityPolicy) -> list[Finding]:
    kept: list[Finding] = []
    for f in findings:
        override = policy.rules.get(f.rule_id)
        if override and not override.enabled:
            continue
        if override and override.severity:
            f.severity = Severity(override.severity)
        kept.append(f)
    return kept


def score(findings: list[Finding], requirement_count: int) -> float:
    """Readiness score 0-100.

    Each requirement starts at 100 and loses 25 per error, 8 per warning and 2 per info finding
    attached to it (floored at 0). The overall score is the mean, minus 3 points per
    document-level gap finding. The formula is intentionally simple and documented so teams
    can reason about it.
    """
    if requirement_count == 0:
        return 0.0
    penalty = {Severity.ERROR: 25, Severity.WARNING: 8, Severity.INFO: 2}
    per_req: dict[str, float] = {}
    doc_level = 0
    for f in findings:
        if f.rule_id.startswith("GP"):
            doc_level += 1 if f.severity is not Severity.INFO else 0
            continue
        share = penalty[f.severity] / max(1, len(f.requirement_ids))
        for rid in f.requirement_ids:
            per_req[rid] = per_req.get(rid, 0.0) + share
    clean = max(0, requirement_count - len(per_req))
    total = sum(max(0.0, 100.0 - p) for p in per_req.values()) + 100.0 * clean
    mean = total / max(requirement_count, len(per_req))
    return round(max(0.0, mean - 3 * doc_level), 1)


def analyze(
    reqs: list[Requirement],
    policy: QualityPolicy,
    questions: list[str] | None = None,
    extra_findings: list[Finding] | None = None,
) -> QualityReport:
    findings: list[Finding] = []
    if not reqs:
        findings.append(_finding("GP004", "No requirements found in the provided sources.", []))
    for req in reqs:
        for rule in PER_REQUIREMENT:
            findings.extend(rule(req, policy))
    findings.extend(_pairwise(reqs))
    gap_findings, missing = _gaps(reqs, policy) if reqs else ([], list(policy.nfr_checklist))
    findings.extend(gap_findings)
    for q in questions or []:
        findings.append(_finding("GP003", f"Open question in sources: {q}", [], evidence=q, question=q))
    findings = _apply_overrides(findings, policy)
    gate_findings = list(findings)
    llm = [f for f in (extra_findings or [])]
    findings.extend(llm)
    if policy.gate.llm_findings_affect_gate:
        gate_findings.extend(llm)

    counts = {s.value: sum(1 for f in gate_findings if f.severity is s) for s in Severity}
    value = score(gate_findings, len(reqs))
    if counts["error"] > policy.gate.max_errors or value < policy.gate.min_score / 2:
        verdict = GateVerdict.FAIL
    elif counts["warning"] > policy.gate.max_warnings or value < policy.gate.min_score:
        verdict = GateVerdict.WARN
    else:
        verdict = GateVerdict.PASS
    findings.sort(key=lambda f: ({"error": 0, "warning": 1, "info": 2}[f.severity.value], f.rule_id, f.requirement_ids))
    return QualityReport(
        score=value,
        verdict=verdict,
        counts=counts,
        findings=findings,
        missing_categories=missing,
        open_questions=list(questions or []),
        rules_version=RULES_VERSION,
    )
