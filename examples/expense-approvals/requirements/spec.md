# Feature Specification: Expense approvals (synthetic example)

## Requirements

### Functional Requirements

- **FR-001**: The system MUST store a submitted expense claim with the status "pending".
- **FR-002**: The system MUST reject a claim whose amount is zero or negative with the error "invalid amount".
- **FR-003**: When a manager approves a pending claim, the system MUST change its status to "approved".
- **FR-004**: The system MUST NOT allow employees to approve their own claims.
- **FR-005**: The system MUST record each status change with the acting user and a UTC timestamp.

### Non-functional Requirements

- **NFR-001**: The system MUST restrict approval to users with the manager role.
- **NFR-002**: The system MUST mask all but the last 4 digits of bank account numbers in claim listings.
- **NFR-003**: The approval operation MUST complete within 50 ms for a store of 10000 claims on the reference machine.
