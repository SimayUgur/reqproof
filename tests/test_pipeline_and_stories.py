from __future__ import annotations

from pathlib import Path

import pytest

from reqproof.config import Config
from reqproof.models import ProvenanceStatus, RequirementKind
from reqproof.pipeline import IntakeError, read_source, run_analysis, source_from_bytes
from reqproof.provenance import locate
from reqproof.stories import _actor_np, draft_criteria, third_person

from .conftest import FIXTURES, make_req


def test_provenance_levels():
    src = "Line one.\nThe system shall send a reminder\n24 hours before each appointment.\n"
    assert locate("send a reminder 24 hours before", src)[:1] == (ProvenanceStatus.VERIFIED,)
    assert locate("send a reminder 24 hours before", src)[1:] == (2, 3)
    assert locate("system send reminder hours before each appointment", src)[0] is ProvenanceStatus.PARTIAL
    assert locate("patients can pay with crypto", src)[0] is ProvenanceStatus.UNVERIFIED


def test_third_person_and_actor_phrases():
    assert third_person("send a reminder") == "sends a reminder"
    assert third_person("not allow two bookings") == "does not allow two bookings"
    assert third_person("only accept PDF") == "only accepts PDF"
    assert third_person("notify the patient") == "notifies the patient"
    assert third_person("be available") == "is available"
    assert _actor_np("Patients") == "a patient"
    assert _actor_np("The receptionist") == "the receptionist"
    assert _actor_np("The booking page") is None


def test_draft_criteria_shapes():
    event = draft_criteria(make_req("When a booking is confirmed, the system shall send an email to the patient."))
    assert event[0][2] == ["a booking is confirmed"] and event[0][3] == ["the system sends an email to the patient"]
    actor = draft_criteria(make_req("Patients must be able to book an appointment online."))
    assert actor[0][3] == ["a patient can book an appointment online"]
    assert actor[-1][4] == "negative"  # input cue "book" adds a rejection scenario
    nfr = draft_criteria(
        make_req(
            "The API shall respond within 500 ms for 95% of requests.",
            kind=RequirementKind.NON_FUNCTIONAL,
            category="performance",
        )
    )
    assert len(nfr) == 1 and nfr[0][4] == "measurement"


def test_intake_rejections(tmp_path: Path):
    with pytest.raises(IntakeError) as e:
        source_from_bytes("x.md", b"   \n")
    assert e.value.code == "empty"
    with pytest.raises(IntakeError) as e:
        source_from_bytes("x.md", b"abc\x00def")
    assert e.value.code == "binary"
    (tmp_path / "doc.pdf").write_bytes(b"%PDF")
    with pytest.raises(IntakeError) as e:
        read_source(tmp_path / "doc.pdf")
    assert e.value.code == "unsupported_type"


def test_mixed_formats_produce_linked_spec():
    sources = [read_source(FIXTURES / name, name) for name in ("speckit_spec.md", "openspec_spec.md")]
    spec = run_analysis(sources, Config(project="mix")).spec
    ids = [r.id for r in spec.requirements]
    assert ids[:4] == ["FR-001", "FR-002", "FR-003", "SC-001"]
    assert ids[4:] == ["REQ-001", "REQ-002"]  # OpenSpec titles are not token IDs
    by_id = {a.id: a for a in spec.acceptance_criteria}
    assert by_id["AC-001-01"].requirement_ids == ["REQ-001"] and by_id["AC-001-01"].origin.value == "imported"
    story_acs = [a for a in spec.acceptance_criteria if a.story_id == "US-001" and a.origin.value == "imported"]
    assert len(story_acs) == 2
    assert any(f.rule_id == "RP003" and f.requirement_ids == ["FR-003"] for f in spec.quality.findings)


def test_ids_are_stable_when_a_requirement_is_inserted():
    cfg = Config(project="stable")
    v1 = "The system shall send a receipt by email.\nThe system shall store receipts for 7 years.\n"
    spec1 = run_analysis([source_from_bytes("n.md", v1.encode())], cfg).spec
    v2 = "Managers shall approve claims above 500 EUR.\n" + v1
    spec2 = run_analysis([source_from_bytes("n.md", v2.encode())], cfg, previous=spec1).spec
    before = {r.text: r.id for r in spec1.requirements}
    after = {r.text: r.id for r in spec2.requirements}
    for text, rid in before.items():
        assert after[text] == rid
    assert after["Managers shall approve claims above 500 EUR."] == "REQ-003"
    acs1 = {a.id for a in spec1.acceptance_criteria}
    acs2 = {a.id for a in spec2.acceptance_criteria}
    assert acs1 <= acs2


def test_gherkin_tags_resolve_to_requirements():
    text = "The system shall place an order when payment succeeds.\n"
    sources = [
        source_from_bytes("n.md", text.encode()),
        read_source(FIXTURES / "orders.feature", "orders.feature"),
    ]
    result = run_analysis(sources, Config(project="g"))
    acs = {a.id: a for a in result.spec.acceptance_criteria}
    assert acs["AC-ORD-01"].requirement_ids == ["REQ-001"]
    assert not any("does not match" in w for w in result.warnings)
