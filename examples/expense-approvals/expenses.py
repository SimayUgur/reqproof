"""Synthetic expense-approval service for the reqproof example."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


class ExpenseError(ValueError):
    pass


@dataclass
class Claim:
    id: int
    employee: str
    amount: float
    iban: str
    status: str = "pending"


@dataclass
class ExpenseService:
    roles: dict[str, str]
    claims: dict[int, Claim] = field(default_factory=dict)
    history: list[dict[str, str]] = field(default_factory=list)

    def submit(self, employee: str, amount: float, iban: str) -> Claim:
        if amount <= 0:
            raise ExpenseError("invalid amount")
        claim = Claim(len(self.claims) + 1, employee, amount, iban)
        self.claims[claim.id] = claim
        self._record(claim, employee, "pending")
        return claim

    def approve(self, claim_id: int, user: str) -> Claim:
        claim = self.claims[claim_id]
        if self.roles.get(user) != "manager":
            raise ExpenseError("only managers can approve")
        if claim.employee == user:
            raise ExpenseError("cannot approve own claim")
        claim.status = "approved"
        self._record(claim, user, "approved")
        return claim

    def listing(self) -> list[dict[str, str]]:
        return [
            {"id": str(c.id), "iban": "*" * (len(c.iban) - 4) + c.iban[-4:], "status": c.status}
            for c in self.claims.values()
        ]

    def _record(self, claim: Claim, user: str, status: str) -> None:
        self.history.append(
            {"claim": str(claim.id), "user": user, "status": status, "at": datetime.now(timezone.utc).isoformat()}
        )
