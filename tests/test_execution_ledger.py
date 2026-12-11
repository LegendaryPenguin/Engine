from decimal import Decimal
import sqlite3

import pytest

from marketengine.execution_ledger import PaperLedger


def test_partial_fills_restart_duplicates_and_fifo(tmp_path):
    path = tmp_path / "orders.sqlite3"
    ledger = PaperLedger.create(path)
    ledger.propose("buy-1", "BTCUSD", "BUY", "2", "100")
    assert ledger.snapshot()["reserved_cash"] == "202.00"
    assert ledger.fill("fill-1", "buy-1", "1", "90", ".9", "2026-12-11T00:00:00Z") == "partially_filled"
    ledger = PaperLedger(path)  # restart between partial fills
    before = ledger.snapshot()
    assert ledger.fill("fill-1", "buy-1", "1.0", "90.0", "0.90", "2026-12-11T00:00:00Z") == "duplicate_ignored"
    assert ledger.snapshot() == before
    assert ledger.fill("fill-2", "buy-1", "1", "100", "1", "2026-12-11T00:00:01Z") == "filled"
    ledger.propose("sell-1", "BTCUSD", "SELL", "1.5", "120")
    with pytest.raises(ValueError, match="holdings"):
        ledger.propose("sell-2", "BTCUSD", "SELL", "1", "120")
    ledger.fill("fill-3", "sell-1", "1.5", "120", "1.8", "2026-12-11T00:00:02Z")
    result = ledger.snapshot()
    assert Decimal(result["cash"]) == Decimal("986.3")
    assert Decimal(result["realized_fifo_gain"]) == Decimal("36.8")
    assert Decimal(result["positions"]["BTCUSD"]) == Decimal(".5")
    assert ledger.reconcile("986.30", {"btcusd": ".5"}) == []
    assert ledger.reconcile("0", {"BTCUSD": ".1"}) == ["cash mismatch", "position mismatch: BTCUSD"]


def test_reservations_prevent_overcommit_and_release_after_cancel(tmp_path):
    ledger = PaperLedger.create(tmp_path / "orders.sqlite3")
    ledger.propose("a", "SPY", "BUY", 5, 100)
    with pytest.raises(ValueError, match="cash"):
        ledger.propose("b", "SPY", "BUY", 5, 100)
    ledger.terminate("a", "canceled")
    ledger.terminate("a", "canceled")  # retry acknowledgement
    assert ledger.snapshot()["reserved_cash"] == "0"
    ledger.propose("b", "SPY", "BUY", 5, 100)
    ledger.terminate("b", "rejected")
    assert ledger.snapshot()["available_cash"] == "1000"


def test_conflicting_order_and_fill_ids_fail_without_mutation(tmp_path):
    ledger = PaperLedger.create(tmp_path / "orders.sqlite3")
    ledger.propose("a", "SPY", "BUY", 1, 100)
    assert ledger.propose("a", "SPY", "BUY", "1.0", "100.0") == "open"
    with pytest.raises(ValueError, match="Idempotency"):
        ledger.propose("a", "SPY", "BUY", 2, 100)
    ledger.fill("x", "a", 1, 100, 1, "2026-12-11T00:00:00Z")
    before = ledger.snapshot()
    with pytest.raises(ValueError, match="different economics"):
        ledger.fill("x", "a", 1, 99, 1, "2026-12-11T00:00:00Z")
    assert ledger.snapshot() == before


@pytest.mark.parametrize("quantity,price,fee,message", [(2, 100, 1, "Overfill"),
    (1, 101, 1, "limit"), (1, 100, 2, "fee"), (1, 100, -1, "Invalid"),
    ("NaN", 100, 0, "Nonfinite"), (0, 100, 0, "Invalid")])
def test_invalid_fills_leave_account_unchanged(tmp_path, quantity, price, fee, message):
    ledger = PaperLedger.create(tmp_path / "orders.sqlite3")
    ledger.propose("a", "SPY", "BUY", 1, 100)
    before = ledger.snapshot()
    with pytest.raises(ValueError, match=message):
        ledger.fill("x", "a", quantity, price, fee, "2026-12-11T00:00:00Z")
    assert ledger.snapshot() == before


def test_partial_cancel_preserves_owned_lot_and_rejects_late_fill(tmp_path):
    ledger = PaperLedger.create(tmp_path / "orders.sqlite3")
    ledger.propose("a", "SPY", "BUY", 2, 100)
    ledger.fill("x", "a", 1, 100, 1, "2026-12-11T00:00:00Z")
    ledger.terminate("a", "canceled")
    assert ledger.snapshot()["positions"] == {"SPY": "1"}
    assert ledger.snapshot()["reserved_cash"] == "0"
    with pytest.raises(ValueError, match="terminal"):
        ledger.fill("y", "a", 1, 100, 1, "2026-12-11T00:00:01Z")


def test_out_of_order_and_naive_timestamps_require_review(tmp_path):
    ledger = PaperLedger.create(tmp_path / "orders.sqlite3")
    ledger.propose("a", "SPY", "BUY", 2, 100)
    ledger.fill("x", "a", 1, 100, 1, "2026-12-11T00:00:01Z")
    with pytest.raises(ValueError, match="Out-of-order"):
        ledger.fill("y", "a", 1, 100, 1, "2026-12-11T00:00:00Z")
    with pytest.raises(ValueError, match="timezone"):
        ledger.fill("y", "a", 1, 100, 1, "2026-12-11T00:00:02")


def test_insufficient_lots_roll_back_disposal_transaction(tmp_path):
    path = tmp_path / "orders.sqlite3"
    ledger = PaperLedger.create(path)
    ledger.propose("a", "SPY", "BUY", 2, 100)
    ledger.fill("x", "a", 2, 100, 2, "2026-12-11T00:00:01Z")
    ledger.propose("b", "SPY", "SELL", 2, 100)
    # Fault injection: an inconsistent inventory checkpoint must not partially
    # consume the remaining lot or credit cash when a fill cannot reconcile.
    with sqlite3.connect(path) as db:
        db.execute("UPDATE lots SET remaining='1'")
    before = ledger.snapshot()
    with pytest.raises(ValueError, match="Insufficient lots"):
        ledger.fill("y", "b", 2, 100, 2, "2026-12-11T00:00:02Z")
    assert ledger.snapshot() == before
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM disposals").fetchone()[0] == 0


def test_missing_ledger_cannot_silently_initialize(tmp_path):
    with pytest.raises(ValueError, match="Missing paper"):
        PaperLedger(tmp_path / "missing.sqlite3")
