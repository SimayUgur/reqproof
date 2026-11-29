from __future__ import annotations

from reqproof.importers import (
    detect_format,
    ears_pattern,
    import_gherkin,
    import_openspec,
    import_speckit,
    import_text,
    priority_from_text,
)
from reqproof.models import Priority, RequirementKind
from reqproof.textutil import quantities, split_sentences, strip_speaker

from .conftest import FIXTURES


def test_split_sentences_tracks_lines_sections_and_speakers():
    text = "# Scope\n\n[00:01] Dana: Patients must book online. The system shall log it.\n- Bullet item here.\n"
    s = split_sentences(text)
    assert [x.text for x in s] == [
        "Patients must book online.",
        "The system shall log it.",
        "Bullet item here.",
    ]
    assert s[0].line_start == 3 and s[2].line_start == 4
    assert all(x.section == "Scope" for x in s)


def test_strip_speaker_and_timestamp():
    assert strip_speaker("[00:12:03] Priya Shah: We need audit logs")[0] == "We need audit logs"
    assert strip_speaker("Plain sentence without speaker")[1] is None


def test_quantities_normalise_units():
    assert quantities("respond within 500 ms for 95% of requests") == [(500.0, "ms"), (95.0, "%")]
    assert quantities("cancel up to 24 hours before") == [(24.0, "hour")]


def test_text_importer_keeps_requirements_and_drops_action_items_and_questions():
    text = (
        "Dana: Patients must be able to book online.\n"
        "Lee: I'll send the API draft on Friday.\n"
        "Omar: Reminders should also go out by SMS.\n"
        "Dana: What happens when a therapist is sick and we must move patients?\n"
        "Omar: Reporting exports are TBD.\n"
        "Lee: The weather was nice.\n"
    )
    res = import_text("t.md", text)
    texts = [r.text for r in res.requirements]
    assert texts == ["Patients must be able to book online.", "Reminders should also go out by SMS."]
    assert res.requirements[0].source.line_start == 1 and res.requirements[0].actor == "patient"
    assert len(res.questions) == 2  # the question and the TBD open item
    assert res.questions[1][0].startswith("Open item:")


def test_priority_and_ears_detection():
    assert priority_from_text("The system shall log in") is Priority.MUST
    assert priority_from_text("Users should see a summary") is Priority.SHOULD
    assert priority_from_text("The app may show tips") is Priority.COULD
    assert priority_from_text("Export is out of scope") is Priority.WONT
    assert ears_pattern("When a booking is confirmed, the system shall send an email.") == "event-driven"
    assert ears_pattern("If the card is declined, then the system shall show an error.") == "unwanted-behaviour"
    assert ears_pattern("The system shall encrypt data at rest.") == "ubiquitous"
    assert ears_pattern("Make it nice") is None


def test_nfr_heading_and_category():
    res = import_text("b.md", "## Non-functional requirements\n\n- The API shall respond within 300 ms.\n")
    req = res.requirements[0]
    assert req.kind is RequirementKind.NON_FUNCTIONAL and req.category == "performance"


def test_detect_format():
    assert detect_format("a.feature", "Feature: x\n Scenario: y") == "gherkin"
    assert detect_format("spec.md", (FIXTURES / "openspec_spec.md").read_text()) == "openspec"
    assert detect_format("spec.md", (FIXTURES / "speckit_spec.md").read_text()) == "speckit"
    assert detect_format("notes.md", "The system shall work.") == "text"


def test_speckit_importer_preserves_ids_stories_and_scenarios():
    res = import_speckit("spec.md", (FIXTURES / "speckit_spec.md").read_text())
    assert [r.original_id for r in res.requirements] == ["FR-001", "FR-002", "FR-003", "SC-001"]
    assert res.requirements[3].kind is RequirementKind.NON_FUNCTIONAL
    assert [s.key for s in res.stories] == ["US1", "US2"]
    assert res.stories[0].priority is Priority.MUST
    assert len(res.criteria) == 2 and res.criteria[0].then == ["the claim is stored as pending"]
    assert res.questions and "manager is on leave" in res.questions[0][0]


def test_openspec_importer_links_scenarios_to_requirements():
    res = import_openspec("spec.md", (FIXTURES / "openspec_spec.md").read_text())
    assert [r.original_id for r in res.requirements] == ["Session expiry", "Lockout"]
    assert res.requirements[0].text.startswith("The system SHALL expire")
    assert res.criteria[0].requirement_refs == ["#0"] and res.criteria[1].requirement_refs == ["#1"]
    assert res.criteria[0].then == ["the session is expired", "the user is redirected to the sign-in page"]


def test_gherkin_importer_keeps_tags_and_story():
    res = import_gherkin("orders.feature", (FIXTURES / "orders.feature").read_text())
    assert res.criteria[0].ac_id == "AC-ORD-01"
    assert res.criteria[0].requirement_refs == ["REQ-001"]
    assert res.criteria[1].ac_id is None and res.criteria[1].then == ["the order is not placed"]
    assert res.stories[0].actor == "shopper"
