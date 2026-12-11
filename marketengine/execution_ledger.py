"""Paper-only quantity ledger and order lifecycle rehearsal.

This module does not connect to an exchange. A future adapter must reconcile
authoritative broker fills before it is usable for real accounts. FIFO lots
are an accounting foundation, not tax-return preparation or tax advice.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sqlite3


def dec(value) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Nonfinite amount")
    return result


def stamp(value: str) -> str:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Execution time must include a timezone")
    from datetime import timezone
    return result.astimezone(timezone.utc).isoformat()


OPEN = ("open", "partially_filled")


class PaperLedger:
    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError("Missing paper ledger; explicit creation required")
        with self._connect() as db:
            if db.execute("SELECT value FROM account WHERE key='mode'").fetchone()[0] != "paper":
                raise ValueError("Only fictional paper accounts are supported")

    @classmethod
    def create(cls, path: Path, cash="1000") -> "PaperLedger":
        path = Path(path)
        cash = dec(cash)
        if path.exists() or cash <= 0:
            raise ValueError("Existing ledger or invalid seed cash")
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as db:
            db.executescript("""
              CREATE TABLE account (key TEXT PRIMARY KEY, value TEXT NOT NULL);
              CREATE TABLE orders (id TEXT PRIMARY KEY, symbol TEXT NOT NULL, side TEXT NOT NULL,
                quantity TEXT NOT NULL, filled TEXT NOT NULL, limit_price TEXT NOT NULL,
                max_fee_rate TEXT NOT NULL, status TEXT NOT NULL);
              CREATE TABLE fills (id TEXT PRIMARY KEY, order_id TEXT NOT NULL, payload TEXT NOT NULL);
              CREATE TABLE lots (id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, acquired TEXT NOT NULL,
                remaining TEXT NOT NULL, unit_cost TEXT NOT NULL);
              CREATE TABLE disposals (id INTEGER PRIMARY KEY, fill_id TEXT NOT NULL, lot_id INTEGER NOT NULL,
                quantity TEXT NOT NULL, basis TEXT NOT NULL, proceeds TEXT NOT NULL);
              CREATE TABLE events (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL);
            """)
            db.executemany("INSERT INTO account VALUES (?,?)", [("mode", "paper"),
                            ("cash", str(cash)), ("seed_cash", str(cash)), ("last_fill_time", "")])
        return cls(path)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _cash(db) -> Decimal:
        return dec(db.execute("SELECT value FROM account WHERE key='cash'").fetchone()[0])

    @staticmethod
    def _positions(db) -> dict[str, Decimal]:
        result = {}
        for row in db.execute("SELECT symbol,remaining FROM lots"):
            result[row["symbol"]] = result.get(row["symbol"], Decimal(0)) + dec(row["remaining"])
        return {s: q for s, q in result.items() if q != 0}

    @staticmethod
    def _reserved(db, exclude: str = "") -> tuple[Decimal, dict[str, Decimal]]:
        cash, shares = Decimal(0), {}
        for r in db.execute("SELECT * FROM orders WHERE status IN ('open','partially_filled') AND id != ?", (exclude,)):
            remaining = dec(r["quantity"]) - dec(r["filled"])
            if r["side"] == "BUY":
                cash += remaining * dec(r["limit_price"]) * (1 + dec(r["max_fee_rate"]))
            else:
                shares[r["symbol"]] = shares.get(r["symbol"], Decimal(0)) + remaining
        return cash, shares

    def propose(self, client_id: str, symbol: str, side: str, quantity, limit_price,
                max_fee_rate="0.01") -> str:
        """Reserve buying power/inventory, with deterministic idempotency keys."""
        quantity, price, fee = dec(quantity), dec(limit_price), dec(max_fee_rate)
        symbol, side = symbol.upper(), side.upper()
        if (not client_id or not symbol or side not in ("BUY", "SELL") or
                quantity <= 0 or price <= 0 or not 0 <= fee <= Decimal("0.1")):
            raise ValueError("Invalid paper order")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM orders WHERE id=?", (client_id,)).fetchone()
            if old:
                if (old["symbol"] != symbol or old["side"] != side or
                        any(dec(old[k]) != v for k, v in [("quantity", quantity), ("limit_price", price), ("max_fee_rate", fee)])):
                    raise ValueError("Idempotency key reused for a different order")
                return old["status"]
            reserved_cash, reserved_shares = self._reserved(db)
            if side == "BUY" and quantity * price * (1 + fee) > self._cash(db) - reserved_cash:
                raise ValueError("Insufficient unreserved cash")
            if side == "SELL" and quantity > self._positions(db).get(symbol, Decimal(0)) - reserved_shares.get(symbol, Decimal(0)):
                raise ValueError("Insufficient unreserved holdings; shorting is disabled")
            db.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)",
                       (client_id, symbol, side, str(quantity), "0", str(price), str(fee), "open"))
            db.execute("INSERT INTO events(kind,payload) VALUES (?,?)", ("proposed", json.dumps({"id": client_id})))
            return "open"

    def fill(self, fill_id: str, order_id: str, quantity, price, fee, executed_at: str) -> str:
        quantity, price, fee = dec(quantity), dec(price), dec(fee)
        at = stamp(executed_at)
        payload = {"order_id": order_id, "quantity": str(quantity.normalize()),
                   "price": str(price.normalize()), "fee": str(fee.normalize()), "executed_at": at}
        encoded = json.dumps(payload, sort_keys=True)
        if not fill_id or quantity <= 0 or price <= 0 or fee < 0:
            raise ValueError("Invalid fill")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT payload FROM fills WHERE id=?", (fill_id,)).fetchone()
            if existing:
                if existing[0] != encoded:
                    raise ValueError("Fill ID reused with different economics")
                return "duplicate_ignored"
            last = db.execute("SELECT value FROM account WHERE key='last_fill_time'").fetchone()[0]
            if last and at < last:
                raise ValueError("Out-of-order fill; authoritative replay required")
            order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if order is None or order["status"] not in OPEN:
                raise ValueError("Fill for unknown or terminal order; reconciliation required")
            filled = dec(order["filled"]) + quantity
            if filled > dec(order["quantity"]):
                raise ValueError("Overfill")
            if ((order["side"] == "BUY" and price > dec(order["limit_price"])) or
                    (order["side"] == "SELL" and price < dec(order["limit_price"]))):
                raise ValueError("Fill violates limit price")
            notional = quantity * price
            if fee > notional * dec(order["max_fee_rate"]):
                raise ValueError("Unexpected fee; reconciliation required")
            cash = self._cash(db)
            if order["side"] == "BUY":
                cash -= notional + fee
                if cash < 0:
                    raise ValueError("Negative cash")
                db.execute("INSERT INTO lots(symbol,acquired,remaining,unit_cost) VALUES (?,?,?,?)",
                           (order["symbol"], at, str(quantity), str((notional + fee) / quantity)))
            else:
                remaining = quantity
                for lot in db.execute("SELECT * FROM lots WHERE symbol=? ORDER BY acquired,id", (order["symbol"],)).fetchall():
                    amount = min(remaining, dec(lot["remaining"]))
                    if amount <= 0:
                        continue
                    db.execute("UPDATE lots SET remaining=? WHERE id=?", (str(dec(lot["remaining"]) - amount), lot["id"]))
                    db.execute("INSERT INTO disposals(fill_id,lot_id,quantity,basis,proceeds) VALUES (?,?,?,?,?)",
                               (fill_id, lot["id"], str(amount), str(amount * dec(lot["unit_cost"])),
                                str(amount * price - fee * amount / quantity)))
                    remaining -= amount
                    if remaining == 0:
                        break
                if remaining:
                    raise ValueError("Insufficient lots")
                cash += notional - fee
            status = "filled" if filled == dec(order["quantity"]) else "partially_filled"
            db.execute("UPDATE orders SET filled=?,status=? WHERE id=?", (str(filled), status, order_id))
            reserved, _ = self._reserved(db)
            if cash < reserved:
                raise ValueError("Fill would consume another order's reserved cash")
            db.execute("UPDATE account SET value=? WHERE key='cash'", (str(cash),))
            db.execute("UPDATE account SET value=? WHERE key='last_fill_time'", (at,))
            db.execute("INSERT INTO fills VALUES (?,?,?)", (fill_id, order_id, encoded))
            db.execute("INSERT INTO events(kind,payload) VALUES (?,?)", ("fill", encoded))
            return status

    def terminate(self, order_id: str, status: str):
        if status not in ("canceled", "rejected"):
            raise ValueError("Invalid terminal state")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()
            if row is None or (row[0] not in OPEN and row[0] != status):
                raise ValueError("Invalid order transition")
            if row[0] == status:
                return
            db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
            db.execute("INSERT INTO events(kind,payload) VALUES (?,?)", (status, json.dumps({"id": order_id})))

    def snapshot(self) -> dict:
        with self._connect() as db:
            cash = self._cash(db)
            reserved, shares = self._reserved(db)
            gain = sum((dec(r["proceeds"]) - dec(r["basis"]) for r in db.execute("SELECT * FROM disposals")), Decimal(0))
            return {"mode": "paper", "cash": str(cash), "reserved_cash": str(reserved),
                    "available_cash": str(cash-reserved),
                    "positions": {s: str(q) for s, q in self._positions(db).items()},
                    "reserved_positions": {s: str(q) for s, q in shares.items()},
                    "realized_fifo_gain": str(gain),
                    "fills": db.execute("SELECT count(*) FROM fills").fetchone()[0]}

    def reconcile(self, external_cash, external_positions: dict) -> list[str]:
        """Compare an external paper snapshot without overwriting discrepancies."""
        ours = self.snapshot()
        issues = []
        if dec(external_cash) != dec(ours["cash"]):
            issues.append("cash mismatch")
        a = {s: dec(q) for s, q in ours["positions"].items() if dec(q)}
        b = {s.upper(): dec(q) for s, q in external_positions.items() if dec(q)}
        for symbol in sorted(set(a) | set(b)):
            if a.get(symbol, Decimal(0)) != b.get(symbol, Decimal(0)):
                issues.append(f"position mismatch: {symbol}")
        return issues
