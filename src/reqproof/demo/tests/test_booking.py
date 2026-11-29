"""Demo tests. Each test carries the acceptance-criterion or requirement ID it proves.

reqproof links tests to IDs through the test name (test_ac_001_01_...) or a `covers:` comment.
"""

from datetime import datetime, timedelta

import pytest
from app.booking import BookingError, BookingService

NOW = datetime(2026, 12, 1, 9, 0)  # a Tuesday
SLOT = datetime(2026, 12, 3, 10, 0)


def test_ac_001_01_patient_books_online():
    svc = BookingService()
    appt = svc.book("pat@example.org", "therapist-a", SLOT, user="pat@example.org", now=NOW)
    assert svc.appointments[appt.id] == appt


def test_ac_001_02_rejects_incomplete_booking():
    svc = BookingService()
    with pytest.raises(BookingError):
        svc.book("", "therapist-a", SLOT, user="anon", now=NOW)
    assert svc.appointments == {}


def test_ac_002_01_cancel_up_to_24_hours_before():
    svc = BookingService()
    appt = svc.book("pat@example.org", "therapist-a", SLOT, user="pat", now=NOW)
    svc.cancel(appt.id, user="pat", now=SLOT - timedelta(hours=25))
    assert appt.id not in svc.appointments
    late = svc.book("pat@example.org", "therapist-a", SLOT, user="pat", now=NOW)
    with pytest.raises(BookingError):
        svc.cancel(late.id, user="pat", now=SLOT - timedelta(hours=2))


def test_ac_003_01_no_double_booking_for_a_therapist():
    svc = BookingService()
    svc.book("a@example.org", "therapist-a", SLOT, user="a", now=NOW)
    with pytest.raises(BookingError):
        svc.book("b@example.org", "therapist-a", SLOT, user="b", now=NOW)


def test_confirmation_email_is_queued_immediately():
    # covers: AC-004-01  (queued at booking time, well within the 5-minute limit)
    svc = BookingService()
    svc.book("pat@example.org", "therapist-a", SLOT, user="pat", now=NOW)
    assert svc.outbox[0]["subject"] == "Booking confirmed"
    assert svc.outbox[0]["queued_at"] == NOW.isoformat()


def test_ac_006_01_receptionist_sees_day_filtered_by_therapist():
    svc = BookingService()
    svc.book("a@example.org", "therapist-a", SLOT, user="a", now=NOW)
    svc.book("b@example.org", "therapist-b", SLOT, user="b", now=NOW)
    assert [a.therapist for a in svc.day_schedule(SLOT, therapist="therapist-b")] == ["therapist-b"]


def test_ac_011_01_free_slots_next_14_days():
    svc = BookingService()
    slots = svc.free_slots("therapist-a", now=NOW)
    assert slots and all(NOW < s <= NOW + timedelta(days=14) for s in slots)


def test_ac_012_01_rejects_taken_slot():
    svc = BookingService()
    svc.book("a@example.org", "therapist-a", SLOT, user="a", now=NOW)
    assert SLOT not in svc.free_slots("therapist-a", now=NOW)
    with pytest.raises(BookingError, match="no longer free"):
        svc.book("b@example.org", "therapist-a", SLOT, user="b", now=NOW)


def test_req_017_booking_changes_are_audited():
    # covers: AC-017-01
    svc = BookingService()
    appt = svc.book("a@example.org", "therapist-a", SLOT, user="reception-1", now=NOW)
    svc.cancel(appt.id, user="reception-1", now=NOW)
    assert [(e["action"], e["user"]) for e in svc.audit_log] == [
        ("book", "reception-1"),
        ("cancel", "reception-1"),
    ]
    assert all(e["timestamp"] for e in svc.audit_log)
