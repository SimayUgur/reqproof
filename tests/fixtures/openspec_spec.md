# Auth Specification (synthetic)

## Purpose
Authentication for the demo service.

## Requirements

### Requirement: Session expiry
The system SHALL expire inactive sessions after 30 minutes.

#### Scenario: Inactive session
- **GIVEN** a signed-in user
- **WHEN** the user is inactive for 30 minutes
- **THEN** the session is expired
- **AND** the user is redirected to the sign-in page

### Requirement: Lockout
The system SHALL lock an account after 5 failed sign-in attempts.

#### Scenario: Too many failures
- **WHEN** a user enters a wrong password 5 times
- **THEN** the account is locked
