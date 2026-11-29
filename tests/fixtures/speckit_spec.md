# Feature Specification: Expense approvals (synthetic)

## User Scenarios & Testing

### User Story 1 - Submit an expense (Priority: P1)

An employee submits an expense claim with a receipt.

**Acceptance Scenarios**:

1. **Given** a signed-in employee, **When** they submit a claim with a receipt, **Then** the claim is stored as pending
2. **Given** a signed-in employee, **When** they submit a claim without a receipt, **Then** the claim is rejected

### User Story 2 - Approve an expense (Priority: P2)

A manager approves or rejects pending claims.

### Edge Cases

- What happens when the approving manager is on leave?

## Requirements

### Functional Requirements

- **FR-001**: System MUST allow employees to submit expense claims with a receipt image.
- **FR-002**: System MUST notify the manager when a claim is submitted.
- **FR-003**: System MUST retain receipts for [NEEDS CLARIFICATION: retention period not specified].

### Success Criteria

- **SC-001**: 90% of claims are approved or rejected within 2 days.
