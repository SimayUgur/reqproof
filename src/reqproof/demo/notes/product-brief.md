# Product brief — Clinic Booking (synthetic example)

## Goals

Reduce phone bookings and no-shows for a small physiotherapy clinic.

## Functional requirements

- As a patient, I want to see free slots for the next 14 days so that I can choose a convenient time.
- The system shall reject a booking request when the selected slot is no longer free.
- If the email service is unavailable, the system shall retry sending the confirmation 3 times.

## Non-functional requirements

- The booking API shall respond within 500 ms for 95% of requests.
- The service shall be available 99.5% of the time per calendar month.
- The system shall be secure.
- All booking changes must be logged with the user and a timestamp.
