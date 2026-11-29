"""A deliberately small booking service used by the reqproof demo (synthetic, in-memory)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

CANCELLATION_WINDOW = timedelta(hours=24)


class BookingError(ValueError):
    """Raised when a booking request is rejected."""


@dataclass(frozen=True)
class Appointment:
    id: int
    patient: str
    therapist: str
    starts_at: datetime


@dataclass
class BookingService:
    slot_minutes: int = 45
    appointments: dict[int, Appointment] = field(default_factory=dict)
    outbox: list[dict[str, str]] = field(default_factory=list)
    audit_log: list[dict[str, str]] = field(default_factory=list)
    _next_id: int = 1

    def free_slots(self, therapist: str, now: datetime, days: int = 14) -> list[datetime]:
        start = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        slots = []
        for hour in range(days * 24):
            t = start + timedelta(hours=hour)
            if 9 <= t.hour < 17 and t.weekday() < 5 and not self._is_taken(therapist, t):
                slots.append(t)
        return slots

    def book(self, patient: str, therapist: str, starts_at: datetime, user: str, now: datetime) -> Appointment:
        if not patient.strip() or not therapist.strip():
            raise BookingError("patient and therapist are required")
        if starts_at <= now:
            raise BookingError("appointments must be in the future")
        if self._is_taken(therapist, starts_at):
            raise BookingError("the selected slot is no longer free")
        appt = Appointment(self._next_id, patient, therapist, starts_at)
        self.appointments[appt.id] = appt
        self._next_id += 1
        self.outbox.append({"to": patient, "subject": "Booking confirmed", "queued_at": now.isoformat()})
        self._audit("book", appt, user, now)
        return appt

    def cancel(self, appointment_id: int, user: str, now: datetime) -> None:
        appt = self.appointments.get(appointment_id)
        if appt is None:
            raise BookingError("unknown appointment")
        if appt.starts_at - now < CANCELLATION_WINDOW:
            raise BookingError("appointments can only be cancelled up to 24 hours before they start")
        del self.appointments[appointment_id]
        self._audit("cancel", appt, user, now)

    def day_schedule(self, day: datetime, therapist: str | None = None) -> list[Appointment]:
        items = [a for a in self.appointments.values() if a.starts_at.date() == day.date()]
        if therapist:
            items = [a for a in items if a.therapist == therapist]
        return sorted(items, key=lambda a: a.starts_at)

    def _is_taken(self, therapist: str, starts_at: datetime) -> bool:
        return any(a.therapist == therapist and a.starts_at == starts_at for a in self.appointments.values())

    def _audit(self, action: str, appt: Appointment, user: str, now: datetime) -> None:
        self.audit_log.append(
            {"action": action, "appointment": str(appt.id), "user": user, "timestamp": now.isoformat()}
        )
