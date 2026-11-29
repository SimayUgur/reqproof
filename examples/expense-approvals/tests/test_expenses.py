"""Tests for the synthetic expense example; each one names the criterion it proves."""

import time

import pytest
from expenses import ExpenseError, ExpenseService


@pytest.fixture
def svc():
    return ExpenseService(roles={"ana": "employee", "mo": "manager", "kim": "manager"})


def test_ac_fr001_01_submitted_claim_is_pending(svc):
    claim = svc.submit("ana", 42.0, "TR000000000000000000001234")
    assert svc.claims[claim.id].status == "pending"


@pytest.mark.parametrize("amount", [0, -5])
def test_ac_fr002_01_rejects_non_positive_amount(svc, amount):
    with pytest.raises(ExpenseError, match="invalid amount"):
        svc.submit("ana", amount, "TR000000000000000000001234")
    assert svc.claims == {}


def test_ac_fr003_01_manager_approval_sets_approved(svc):
    claim = svc.submit("ana", 10.0, "TR000000000000000000001234")
    assert svc.approve(claim.id, "mo").status == "approved"


def test_ac_fr004_01_no_self_approval(svc):
    claim = svc.submit("mo", 10.0, "TR000000000000000000001234")
    with pytest.raises(ExpenseError, match="own claim"):
        svc.approve(claim.id, "mo")
    assert svc.claims[claim.id].status == "pending"


def test_ac_fr005_01_status_changes_recorded_with_user_and_utc_time(svc):
    claim = svc.submit("ana", 10.0, "TR000000000000000000001234")
    svc.approve(claim.id, "kim")
    assert [(h["user"], h["status"]) for h in svc.history] == [("ana", "pending"), ("kim", "approved")]
    assert all(h["at"].endswith("+00:00") for h in svc.history)


def test_ac_nfr001_01_only_managers_approve(svc):
    claim = svc.submit("ana", 10.0, "TR000000000000000000001234")
    with pytest.raises(ExpenseError, match="only managers"):
        svc.approve(claim.id, "ana")


def test_ac_nfr002_01_iban_masked_in_listing(svc):
    svc.submit("ana", 10.0, "TR000000000000000000001234")
    masked = svc.listing()[0]["iban"]
    assert masked.endswith("1234") and set(masked[:-4]) == {"*"}


def test_ac_nfr003_01_approval_latency_under_50ms(svc):
    for _ in range(10_000):
        svc.submit("ana", 1.0, "TR000000000000000000001234")
    start = time.perf_counter()
    svc.approve(5_000, "mo")
    assert (time.perf_counter() - start) * 1000 < 50
