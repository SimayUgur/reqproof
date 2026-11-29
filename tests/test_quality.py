from __future__ import annotations

import pytest

from reqproof.config import QualityPolicy, RuleOverride
from reqproof.models import GateVerdict, Priority, RequirementKind, Severity
from reqproof.quality import RULES, analyze, score

from .conftest import make_req


def rule_ids(text: str, **kw) -> set[str]:
    report = analyze([make_req(text, **kw)], QualityPolicy(nfr_checklist=[]))
    return {f.rule_id for f in report.findings}


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("The page shall be fast and user-friendly.", "RP001"),
        ("Exports are TBD and shall be defined later.", "RP003"),
        ("The system shall send an email and shall log the event.", "RP004"),
        ("The system shall send reminders by SMS if possible.", "RP005"),
        ("The system shall always respond.", "RP006"),
        ("The new search shall be faster.", "RP007"),
        ("Invoices shall be approved within the workflow.", "RP008"),
        ("It shall store the receipt.", "RP010"),
        ("Users shall upload PDF, PNG, etc.", "RP011"),
        ("The system shall not delete paid invoices.", "RP012"),
    ],
)
def test_per_requirement_rules_fire(text, rule):
    assert rule in rule_ids(text)


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("The API shall respond within 300 ms for 95% of requests.", "RP001"),
        ("The system shall send a confirmation email.", "RP003"),
        ("The system shall send a confirmation email.", "RP004"),
        ("The search shall be 20% faster than 1.2 s baseline.", "RP007"),
        ("The approver shall be notified by the system.", "RP008"),
    ],
)
def test_rules_do_not_fire_on_clean_text(text, rule):
    assert rule not in rule_ids(text)


def test_unmeasurable_nfr_vs_measurable_and_standard_anchored():
    nfr = {"kind": RequirementKind.NON_FUNCTIONAL}
    assert "RP002" in rule_ids("The system shall be secure.", category="security", **nfr)
    assert "RP002" in rule_ids("The service shall be highly available.", category="availability", **nfr)
    assert "RP002" not in rule_ids("The service shall be available 99.9% per month.", category="availability", **nfr)
    assert "RP002" not in rule_ids("The UI shall conform to WCAG 2.2 AA.", category="accessibility", **nfr)
    assert "RP002" not in rule_ids(
        "All changes must be logged with user and timestamp.", category="observability", **nfr
    )


def test_unmeasurable_nfr_is_warning_when_not_mandatory():
    report = analyze(
        [
            make_req(
                "The UI shall be accessible.",
                kind=RequirementKind.NON_FUNCTIONAL,
                priority=Priority.SHOULD,
                category="accessibility",
            )
        ],
        QualityPolicy(nfr_checklist=[]),
    )
    rp2 = [f for f in report.findings if f.rule_id == "RP002"]
    assert rp2 and rp2[0].severity is Severity.WARNING


def test_contradiction_numeric_and_polarity_and_duplicate():
    reqs = [
        make_req("Patients can cancel an appointment up to 24 hours before it starts.", "REQ-001"),
        make_req("Patients can cancel an appointment up to 48 hours before it starts.", "REQ-002"),
        make_req("The system shall allow guests to export the invoice list.", "REQ-003"),
        make_req("The system shall not allow guests to export the invoice list.", "REQ-004"),
        make_req("The receptionist shall see the daily schedule for each therapist.", "REQ-005"),
        make_req("The receptionist shall see the daily schedule for each therapist.", "REQ-006"),
    ]
    report = analyze(reqs, QualityPolicy(nfr_checklist=[]))
    pairs = {(f.rule_id, tuple(f.requirement_ids)) for f in report.findings if f.rule_id in {"RP013", "RP014"}}
    assert ("RP014", ("REQ-001", "REQ-002")) in pairs
    assert ("RP014", ("REQ-003", "REQ-004")) in pairs
    assert ("RP013", ("REQ-005", "REQ-006")) in pairs


def test_gap_findings_and_open_questions():
    report = analyze(
        [make_req("Users shall upload a receipt.")],
        QualityPolicy(nfr_checklist=["security"]),
        questions=["Who approves refunds?"],
    )
    ids = [f.rule_id for f in report.findings]
    assert "GP001" in ids and "GP002" in ids and "GP003" in ids
    assert report.missing_categories == ["security"]


def test_no_requirements_fails_gate():
    report = analyze([], QualityPolicy())
    assert report.verdict is GateVerdict.FAIL and report.findings[0].rule_id == "GP004"


def test_overrides_disable_and_change_severity():
    policy = QualityPolicy(
        nfr_checklist=[],
        rules={"RP001": RuleOverride(enabled=False), "RP006": RuleOverride(severity="error")},
    )
    report = analyze([make_req("The page shall always be fast.")], policy)
    ids = {f.rule_id: f.severity for f in report.findings}
    assert "RP001" not in ids and ids["RP006"] is Severity.ERROR


def test_verdict_thresholds():
    clean = analyze(
        [make_req("The system shall send a confirmation email when a booking is created.")],
        QualityPolicy(nfr_checklist=[]),
    )
    assert clean.verdict is GateVerdict.PASS and clean.score > 90
    broken = analyze([make_req("Exports are TBD.")], QualityPolicy(nfr_checklist=[]))
    assert broken.verdict is GateVerdict.FAIL


def test_score_formula_is_documented_behaviour():
    from reqproof.models import Finding

    f = Finding(
        rule_id="RP001",
        rule_name="x",
        severity=Severity.WARNING,
        characteristic="c",
        message="m",
        requirement_ids=["REQ-001"],
    )
    assert score([f], 2) == 96.0  # (92 + 100) / 2
    assert score([], 0) == 0.0


def test_every_rule_has_a_characteristic():
    assert all(r.characteristic for r in RULES.values())
