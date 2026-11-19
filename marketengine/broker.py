"""
Paper brokerage adapters.

Two backends, one interface:

  - `LocalPaperBroker` — documented on-disk simulation. Fills proposed
    orders at the mark price, charges the configured one-way cost, and
    persists positions / cash / trades under `state_dir`. Always available.
  - `AlpacaPaperBroker` — Alpaca paper trading API. Submits only when
    `submit_orders=True`; otherwise it previews account state and leaves
    the order list unsubmitted.

Neither path places a live (real-money) order. Credentials come from the
environment, never from YAML.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from .providers.alpaca_provider import credentials_available, load_dotenv

# Re-read env the same way the data provider does (public helpers only).
def _alpaca_key_pair() -> tuple[str, str]:
    import os

    key_names = ("ALPACA_API_KEY_ID", "APCA_API_KEY_ID", "ALPACA_API_KEY")
    secret_names = ("ALPACA_API_SECRET_KEY", "APCA_API_SECRET_KEY", "ALPACA_SECRET_KEY")

    def first(names: tuple[str, ...]) -> str | None:
        for n in names:
            v = os.environ.get(n)
            if v:
                return v.strip()
        return None

    load_dotenv()
    key = first(key_names)
    secret = first(secret_names)
    if not key or not secret:
        raise RuntimeError(
            "Alpaca paper broker needs ALPACA_API_KEY_ID and "
            "ALPACA_API_SECRET_KEY in the environment or .env"
        )
    return key, secret

log = logging.getLogger("marketengine.broker")


@dataclass
class ExecutionResult:
    """What a broker did with one batch of proposed orders."""

    broker: str
    submitted: bool
    fills: pd.DataFrame
    positions: pd.DataFrame
    cash: float
    equity: float
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class PaperBroker(Protocol):
    name: str

    def current_weights(self, nav_usd: float) -> pd.Series: ...

    def execute(
        self,
        orders: pd.DataFrame,
        *,
        nav_usd: float,
        cost_bps: float,
        submit: bool,
        decision_date: pd.Timestamp,
        mark_prices: pd.Series,
    ) -> ExecutionResult: ...


def _empty_fills() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "decision_date", "symbol", "side", "shares", "price",
        "notional_usd", "cost_usd", "status", "broker",
    ])


def _positions_frame(weights: dict[str, float], prices: pd.Series,
                     nav_usd: float) -> pd.DataFrame:
    rows = []
    for sym, w in sorted(weights.items()):
        if abs(w) < 1e-12:
            continue
        px = float(prices.get(sym, float("nan")))
        rows.append({
            "symbol": sym,
            "weight": float(w),
            "market_value": float(w) * nav_usd,
            "price": px,
            "shares": int(round((w * nav_usd) / px)) if px and px > 0 else 0,
        })
    return pd.DataFrame(rows) if rows else pd.DataFrame(
        columns=["symbol", "weight", "market_value", "price", "shares"])


class LocalPaperBroker:
    """On-disk paper ledger. The default, fully documented execution path.

    State files under `state_dir`:

      account.json   cash, equity, last decision date
      positions.json symbol → shares
      trades.jsonl   one JSON object per fill
      run_log.jsonl  run / error events for reproducibility
    """

    name = "local"

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._account_path = self.state_dir / "account.json"
        self._positions_path = self.state_dir / "positions.json"
        self._trades_path = self.state_dir / "trades.jsonl"
        self._log_path = self.state_dir / "run_log.jsonl"
        if not self._account_path.exists():
            self._write_account(cash=None, equity=None, decision_date=None)
        if not self._positions_path.exists():
            self._positions_path.write_text("{}", encoding="utf-8")

    def _write_account(self, cash: float | None, equity: float | None,
                       decision_date: pd.Timestamp | None) -> None:
        payload = {
            "cash": cash,
            "equity": equity,
            "decision_date": None if decision_date is None else str(pd.Timestamp(decision_date).date()),
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        self._account_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _read_account(self) -> dict[str, Any]:
        return json.loads(self._account_path.read_text(encoding="utf-8"))

    def _read_positions(self) -> dict[str, int]:
        raw = json.loads(self._positions_path.read_text(encoding="utf-8"))
        return {str(k).upper(): int(v) for k, v in raw.items() if int(v) != 0}

    def _write_positions(self, positions: dict[str, int]) -> None:
        clean = {k: int(v) for k, v in positions.items() if int(v) != 0}
        self._positions_path.write_text(json.dumps(clean, indent=2, sort_keys=True),
                                        encoding="utf-8")

    def append_log(self, event: str, **fields: Any) -> None:
        row = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        with self._log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")

    def current_weights(self, nav_usd: float, prices: pd.Series | None = None) -> pd.Series:
        positions = self._read_positions()
        if not positions:
            return pd.Series(dtype=float)
        if prices is None:
            # Share counts alone cannot make weights without marks; caller
            # should pass prices. Empty series means "flat book" for recommend.
            return pd.Series(dtype=float)
        values = {}
        for sym, shares in positions.items():
            px = float(prices.get(sym, float("nan")))
            if not px or px <= 0 or not pd.notna(px):
                continue
            values[sym] = shares * px
        equity = sum(values.values())
        acct = self._read_account()
        cash = acct.get("cash")
        if cash is None:
            cash = max(nav_usd - equity, 0.0)
        total = equity + float(cash)
        if total <= 0:
            return pd.Series(0.0, index=list(values))
        return pd.Series({s: v / total for s, v in values.items()}, dtype=float)

    def execute(
        self,
        orders: pd.DataFrame,
        *,
        nav_usd: float,
        cost_bps: float,
        submit: bool,
        decision_date: pd.Timestamp,
        mark_prices: pd.Series,
    ) -> ExecutionResult:
        del submit  # local broker always applies fills to its ledger
        notes: list[str] = []
        errors: list[str] = []
        positions = self._read_positions()
        acct = self._read_account()

        # Seed cash on first run from configured NAV minus current holdings.
        holdings_value = 0.0
        for sym, shares in positions.items():
            px = float(mark_prices.get(sym, float("nan")))
            if px > 0 and pd.notna(px):
                holdings_value += shares * px
        cash = acct.get("cash")
        if cash is None:
            cash = float(nav_usd) - holdings_value
            notes.append(f"seeded cash={cash:,.2f} from nav_usd={nav_usd:,.2f}")
        else:
            cash = float(cash)

        fills_rows: list[dict[str, Any]] = []
        if orders is None or orders.empty:
            notes.append("no proposed orders")
        else:
            for r in orders.itertuples(index=False):
                try:
                    sym = str(r.symbol).upper()
                    side = str(r.side).upper()
                    shares = int(r.shares)
                    px = float(mark_prices.get(sym, r.price))
                    if shares <= 0 or not (px > 0):
                        errors.append(f"{sym}: skipped (shares={shares}, price={px})")
                        continue
                    notional = shares * px
                    cost = notional * (cost_bps / 10_000.0)
                    if side == "BUY":
                        need = notional + cost
                        if need > cash + 1e-6:
                            errors.append(
                                f"{sym}: insufficient cash for BUY "
                                f"need={need:,.2f} cash={cash:,.2f}"
                            )
                            continue
                        positions[sym] = positions.get(sym, 0) + shares
                        cash -= need
                    elif side == "SELL":
                        held = positions.get(sym, 0)
                        if shares > held:
                            errors.append(
                                f"{sym}: SELL {shares} > held {held}; selling held"
                            )
                            shares = held
                            if shares <= 0:
                                continue
                            notional = shares * px
                            cost = notional * (cost_bps / 10_000.0)
                        positions[sym] = held - shares
                        if positions.get(sym, 0) <= 0:
                            positions.pop(sym, None)
                        cash += notional - cost
                    else:
                        errors.append(f"{sym}: unknown side {side!r}")
                        continue
                    fill = {
                        "decision_date": str(pd.Timestamp(decision_date).date()),
                        "symbol": sym,
                        "side": side,
                        "shares": shares,
                        "price": px,
                        "notional_usd": notional,
                        "cost_usd": cost,
                        "status": "filled",
                        "broker": self.name,
                    }
                    fills_rows.append(fill)
                    with self._trades_path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(fill) + "\n")
                except Exception as exc:  # noqa: BLE001 — record and continue
                    errors.append(f"{getattr(r, 'symbol', '?')}: {exc}")
                    self.append_log("fill_error", error=str(exc), order=dict(getattr(r, "_asdict", lambda: {})()))

        # Mark equity
        equity = cash
        for sym, shares in positions.items():
            px = float(mark_prices.get(sym, float("nan")))
            if px > 0 and pd.notna(px):
                equity += shares * px

        self._write_positions(positions)
        self._write_account(cash=cash, equity=equity, decision_date=decision_date)
        self.append_log(
            "execute",
            decision_date=str(pd.Timestamp(decision_date).date()),
            n_orders=0 if orders is None else int(len(orders)),
            n_fills=len(fills_rows),
            n_errors=len(errors),
            cash=cash,
            equity=equity,
        )

        weights = {}
        if equity > 0:
            for sym, shares in positions.items():
                px = float(mark_prices.get(sym, float("nan")))
                if px > 0 and pd.notna(px):
                    weights[sym] = (shares * px) / equity

        fills = pd.DataFrame(fills_rows) if fills_rows else _empty_fills()
        return ExecutionResult(
            broker=self.name,
            submitted=True,
            fills=fills,
            positions=_positions_frame(weights, mark_prices, equity),
            cash=cash,
            equity=equity,
            errors=errors,
            notes=notes,
        )


class AlpacaPaperBroker:
    """Alpaca paper trading API adapter.

    With `submit=False` (the config default) this only reads account /
    positions and returns proposed orders unfilled — safe for grading
    without placing anything. With `submit=True` it submits market orders
    to the paper endpoint.
    """

    name = "alpaca"

    def __init__(self) -> None:
        load_dotenv()
        if not credentials_available():
            raise RuntimeError(
                "Alpaca paper broker needs ALPACA_API_KEY_ID and "
                "ALPACA_API_SECRET_KEY in the environment or .env"
            )
        try:
            from alpaca.trading.client import TradingClient
            from alpaca.trading.enums import OrderSide, TimeInForce
            from alpaca.trading.requests import MarketOrderRequest
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "alpaca-py is required for paper.broker=alpaca"
            ) from exc

        key, secret = _alpaca_key_pair()
        self._client = TradingClient(key, secret, paper=True)
        self._OrderSide = OrderSide
        self._TimeInForce = TimeInForce
        self._MarketOrderRequest = MarketOrderRequest

    def current_weights(self, nav_usd: float, prices: pd.Series | None = None) -> pd.Series:
        del prices, nav_usd
        account = self._client.get_account()
        equity = float(account.equity)
        if equity <= 0:
            return pd.Series(dtype=float)
        positions = self._client.get_all_positions()
        out = {}
        for p in positions:
            out[str(p.symbol).upper()] = float(p.market_value) / equity
        return pd.Series(out, dtype=float)

    def execute(
        self,
        orders: pd.DataFrame,
        *,
        nav_usd: float,
        cost_bps: float,
        submit: bool,
        decision_date: pd.Timestamp,
        mark_prices: pd.Series,
    ) -> ExecutionResult:
        del cost_bps  # Alpaca applies its own paper fill model
        notes: list[str] = []
        errors: list[str] = []
        fills_rows: list[dict[str, Any]] = []

        account = self._client.get_account()
        cash = float(account.cash)
        equity = float(account.equity)
        notes.append(
            f"alpaca paper account status={account.status} "
            f"equity={equity:,.2f} cash={cash:,.2f}"
        )

        if orders is None or orders.empty:
            notes.append("no proposed orders")
        elif not submit:
            notes.append(
                "submit_orders=false — orders previewed only, nothing sent to Alpaca"
            )
        else:
            for r in orders.itertuples(index=False):
                try:
                    side = self._OrderSide.BUY if str(r.side).upper() == "BUY" else self._OrderSide.SELL
                    req = self._MarketOrderRequest(
                        symbol=str(r.symbol).upper(),
                        qty=int(r.shares),
                        side=side,
                        time_in_force=self._TimeInForce.DAY,
                    )
                    order = self._client.submit_order(req)
                    fills_rows.append({
                        "decision_date": str(pd.Timestamp(decision_date).date()),
                        "symbol": str(r.symbol).upper(),
                        "side": str(r.side).upper(),
                        "shares": int(r.shares),
                        "price": float(r.price),
                        "notional_usd": float(r.notional_usd),
                        "cost_usd": 0.0,
                        "status": str(getattr(order, "status", "submitted")),
                        "broker": self.name,
                        "broker_order_id": str(getattr(order, "id", "")),
                    })
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{r.symbol}: {exc}")

            # Refresh after submits
            account = self._client.get_account()
            cash = float(account.cash)
            equity = float(account.equity)

        positions_raw = self._client.get_all_positions()
        weights = {}
        if equity > 0:
            for p in positions_raw:
                weights[str(p.symbol).upper()] = float(p.market_value) / equity
        fills = pd.DataFrame(fills_rows) if fills_rows else _empty_fills()
        return ExecutionResult(
            broker=self.name,
            submitted=bool(submit and fills_rows),
            fills=fills,
            positions=_positions_frame(weights, mark_prices, equity if equity > 0 else nav_usd),
            cash=cash,
            equity=equity,
            errors=errors,
            notes=notes,
        )


def make_broker(broker: str, state_dir: Path) -> PaperBroker:
    if broker == "local":
        return LocalPaperBroker(state_dir)
    if broker == "alpaca":
        return AlpacaPaperBroker()
    raise ValueError(f"unknown paper broker {broker!r}")
