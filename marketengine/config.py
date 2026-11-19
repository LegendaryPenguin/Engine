"""
Typed configuration.

The YAML is parsed into frozen dataclasses once, at the edge of the
program, and every other module takes the dataclass. That means a typo in
the config fails immediately with a named field rather than surfacing
three modules later as a `KeyError` inside a rolling window.

The SHA-256 of the raw file text is carried on the object and written
into the run manifest, so an output directory can always be traced back
to the exact bytes of the config that produced it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

VALID_PROVIDERS = ("yfinance", "alpaca")
VALID_ALIGN = ("benchmark", "intersect", "union")


@dataclass(frozen=True)
class UniverseConfig:
    tickers: tuple[str, ...]
    benchmark: str

    @property
    def all_symbols(self) -> tuple[str, ...]:
        """Universe plus benchmark, de-duplicated, order preserved.

        The benchmark is downloaded and cleaned exactly like everything
        else — it is a price series, not a special case — but it must not
        appear twice if the user also lists it in `tickers`.
        """
        seen: dict[str, None] = {}
        for sym in (*self.tickers, self.benchmark):
            seen.setdefault(sym, None)
        return tuple(seen)


@dataclass(frozen=True)
class WindowConfig:
    start: date
    end: date | None  # None = most recent available close


@dataclass(frozen=True)
class CalendarConfig:
    align: str
    max_ffill_days: int


@dataclass(frozen=True)
class AnalyticsConfig:
    rolling_vol_windows: tuple[int, ...]
    corr_window: int
    risk_free_annual: float
    trading_days_per_year: int
    min_history_days: int
    extreme_return_threshold: float
    extreme_return_vol_units: float
    quality_vol_window: int
    stale_price_sessions: int

    @property
    def risk_free_daily(self) -> float:
        """Geometric de-annualisation, not `annual / 252`.

        The difference is small at 2% but it is free to be correct, and
        the Sharpe ratio is a graded number.
        """
        return (1.0 + self.risk_free_annual) ** (1.0 / self.trading_days_per_year) - 1.0


@dataclass(frozen=True)
class StorageConfig:
    root: Path
    duckdb_file: str


@dataclass(frozen=True)
class OutputConfig:
    figures: bool
    dpi: int


@dataclass(frozen=True)
class MomentumConfig:
    window: int
    skip: int


@dataclass(frozen=True)
class ReversalConfig:
    return_window: int
    vol_window: int


@dataclass(frozen=True)
class BreakoutConfig:
    window: int


@dataclass(frozen=True)
class PortfolioConfig:
    n_long: int
    cost_bps: float
    cost_grid_bps: tuple[float, ...]
    # Milestone 3: explicit commission + slippage that sum to cost_bps.
    # Older configs omit them; the simulator then treats cost_bps as one number.
    commission_bps: float | None = None
    slippage_bps: float | None = None
    max_weight: float | None = None
    max_participation: float | None = None
    adv_window: int = 20
    assumed_nav_usd: float = 1_000_000.0
    # Milestone 4 — construction / risk. Defaults preserve M2/M3 behaviour:
    # equal weight, no gross cap, rebalance every session.
    sizing: str = "equal"
    vol_window: int = 20
    max_gross_exposure: float | None = None
    rebalance_every: int = 1


@dataclass(frozen=True)
class StrategiesConfig:
    """The Milestone 2 rules. Absent means the data pipeline still runs
    and `backtest` refuses, rather than inventing parameters the config
    did not state."""

    momentum: MomentumConfig
    reversal: ReversalConfig
    breakout: BreakoutConfig
    portfolio: PortfolioConfig


@dataclass(frozen=True)
class ValidationConfig:
    """Chronological train / untouched-test split for Milestone 3."""

    train_fraction: float
    overfitting_sharpe_drop: float


VALID_PAPER_BROKERS = ("local", "alpaca")


@dataclass(frozen=True)
class PaperConfig:
    """Milestone 5 — daily recommendations and paper execution.

    Credentials never live here. Alpaca keys come from the environment /
    `.env`, same as the market-data provider.
    """

    strategy: str
    broker: str
    nav_usd: float
    # Weight-delta band: |target - current| below this is HOLD (no order).
    hold_band: float
    # Ignore proposed trades smaller than this weight fraction of NAV.
    min_trade_weight: float
    # When True and broker=alpaca, submit live paper orders. Local broker
    # always "executes" into its on-disk ledger; this flag is ignored there.
    submit_orders: bool
    # Refuse to recommend when the newest curated bar looks provisional.
    require_closed_session: bool
    state_dir: Path


@dataclass(frozen=True)
class Config:
    run_id: str
    provider: str
    universe: UniverseConfig
    window: WindowConfig
    calendar: CalendarConfig
    analytics: AnalyticsConfig
    storage: StorageConfig
    outputs: OutputConfig
    source_path: Path
    source_sha256: str
    strategies: StrategiesConfig | None = None
    validation: ValidationConfig | None = None
    paper: PaperConfig | None = None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    # ---- where things go -------------------------------------------
    # Every path is derived, never passed around by hand, so `ingest`
    # and `analyze` cannot disagree about where the data lives.

    @property
    def raw_dir(self) -> Path:
        """One Parquet per symbol, exactly as the provider returned it.

        Keyed by provider as well as run, because the whole point of
        having two providers is being able to compare them.
        """
        return self.storage.root / "raw" / self.provider

    @property
    def curated_dir(self) -> Path:
        return self.storage.root / "curated" / self.run_id

    @property
    def output_dir(self) -> Path:
        return self.storage.root / "outputs" / self.run_id

    @property
    def report_dir(self) -> Path:
        return Path("reports") / self.run_id

    @property
    def figure_dir(self) -> Path:
        return self.report_dir / "figures"

    @property
    def duckdb_path(self) -> Path:
        return self.storage.root / self.storage.duckdb_file

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.curated_dir, self.output_dir,
                  self.report_dir, self.figure_dir):
            d.mkdir(parents=True, exist_ok=True)


def _as_date(value: Any, field_name: str) -> date | None:
    """Accept a real YAML date, an ISO string, or null.

    PyYAML already turns an unquoted `2015-01-01` into a `date`, but a
    quoted one stays a string, and both spellings are natural to write.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError(f"{field_name}: {value!r} is not an ISO date (YYYY-MM-DD)") from exc
    raise ValueError(f"{field_name}: expected a date, got {type(value).__name__}")


def _require(section: dict[str, Any], key: str, where: str) -> Any:
    if key not in section:
        raise ValueError(f"config is missing `{where}.{key}`")
    return section[key]


def load_config(path: str | Path) -> Config:
    """Read, validate, and hash a config file.

    Validation is eager and total: everything that could be wrong is
    checked here so that no downstream module has to defend itself.
    """
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    doc = yaml.safe_load(text) or {}
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: top level of the config must be a mapping")

    run_id = str(doc.get("run_id", "baseline")).strip()
    if not run_id:
        raise ValueError("config: `run_id` must not be empty (it names the output directories)")

    provider = str(_require(doc, "provider", "config")).strip().lower()
    if provider not in VALID_PROVIDERS:
        raise ValueError(f"config: provider must be one of {VALID_PROVIDERS}, got {provider!r}")

    uni = _require(doc, "universe", "config")
    tickers_raw = _require(uni, "tickers", "universe")
    if not isinstance(tickers_raw, list) or not tickers_raw:
        raise ValueError("universe.tickers: expected a non-empty list")
    tickers = tuple(dict.fromkeys(str(t).strip().upper() for t in tickers_raw))
    benchmark = str(_require(uni, "benchmark", "universe")).strip().upper()
    if not benchmark:
        raise ValueError("universe.benchmark: must not be empty")

    win = doc.get("window") or {}
    start = _as_date(_require(win, "start", "window"), "window.start")
    end = _as_date(win.get("end"), "window.end")
    if end is not None and start is not None and end <= start:
        raise ValueError(f"window: end ({end}) must be after start ({start})")

    cal = doc.get("calendar") or {}
    align = str(cal.get("align", "benchmark")).strip().lower()
    if align not in VALID_ALIGN:
        raise ValueError(f"calendar.align must be one of {VALID_ALIGN}, got {align!r}")
    # Default 0: prices are NOT forward-filled. See clean.py assumption 3 —
    # a carried price is a fabricated 0% return followed by a fabricated
    # real one, which at a one-day-to-one-month holding period is an
    # artefact big enough to trade on.
    max_ffill = int(cal.get("max_ffill_days", 0))
    if max_ffill < 0:
        raise ValueError("calendar.max_ffill_days must be >= 0")

    an = doc.get("analytics") or {}
    vol_windows = tuple(int(w) for w in an.get("rolling_vol_windows", [21, 63, 252]))
    if not vol_windows or any(w < 2 for w in vol_windows):
        raise ValueError("analytics.rolling_vol_windows: every window must be >= 2")
    corr_window = int(an.get("corr_window", 63))
    if corr_window < 2:
        raise ValueError("analytics.corr_window must be >= 2")
    trading_days = int(an.get("trading_days_per_year", 252))
    if trading_days < 1:
        raise ValueError("analytics.trading_days_per_year must be >= 1")

    quality_vol_window = int(an.get("quality_vol_window", 20))
    if quality_vol_window < 5:
        raise ValueError("analytics.quality_vol_window must be >= 5 to estimate a std")
    vol_units = float(an.get("extreme_return_vol_units", 8.0))
    if vol_units <= 0:
        raise ValueError("analytics.extreme_return_vol_units must be > 0")
    stale_sessions = int(an.get("stale_price_sessions", 3))
    if stale_sessions < 2:
        raise ValueError("analytics.stale_price_sessions must be >= 2 (a run needs a repeat)")

    analytics = AnalyticsConfig(
        rolling_vol_windows=vol_windows,
        corr_window=corr_window,
        risk_free_annual=float(an.get("risk_free_annual", 0.0)),
        trading_days_per_year=trading_days,
        min_history_days=int(an.get("min_history_days", 250)),
        extreme_return_threshold=float(an.get("extreme_return_threshold", 0.50)),
        extreme_return_vol_units=vol_units,
        quality_vol_window=quality_vol_window,
        stale_price_sessions=stale_sessions,
    )

    sto = doc.get("storage") or {}
    storage = StorageConfig(
        root=Path(str(sto.get("root", "data"))),
        duckdb_file=str(sto.get("duckdb_file", "marketengine.duckdb")),
    )

    out = doc.get("outputs") or {}
    outputs = OutputConfig(figures=bool(out.get("figures", True)), dpi=int(out.get("dpi", 150)))

    strategies = _parse_strategies(doc.get("strategies"))
    validation = _parse_validation(doc.get("validation"))
    paper = _parse_paper(doc.get("paper"), strategies)

    return Config(
        run_id=run_id,
        provider=provider,
        universe=UniverseConfig(tickers=tickers, benchmark=benchmark),
        window=WindowConfig(start=start, end=end),
        calendar=CalendarConfig(align=align, max_ffill_days=max_ffill),
        analytics=analytics,
        storage=storage,
        outputs=outputs,
        source_path=path,
        source_sha256=sha,
        strategies=strategies,
        validation=validation,
        paper=paper,
        raw=doc,
    )


def _parse_strategies(section: Any) -> StrategiesConfig | None:
    """Parse the strategy block. `None` in the file means "not this run".

    Every number a backtest depends on is required once the block exists.
    A default here would be a parameter the report could not point at.
    """
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ValueError("strategies: expected a mapping")

    mom = _require(section, "momentum", "strategies")
    rev = _require(section, "reversal", "strategies")
    brk = _require(section, "breakout", "strategies")
    port = _require(section, "portfolio", "strategies")

    momentum = MomentumConfig(
        window=_at_least(mom, "window", "strategies.momentum", 2),
        skip=_at_least(mom, "skip", "strategies.momentum", 0),
    )
    reversal = ReversalConfig(
        return_window=_at_least(rev, "return_window", "strategies.reversal", 1),
        vol_window=_at_least(rev, "vol_window", "strategies.reversal", 2),
    )
    breakout = BreakoutConfig(window=_at_least(brk, "window", "strategies.breakout", 2))

    n_long = _at_least(port, "n_long", "strategies.portfolio", 1)
    cost = float(_require(port, "cost_bps", "strategies.portfolio"))
    if cost < 0:
        raise ValueError("strategies.portfolio.cost_bps must be >= 0")
    grid_raw = _require(port, "cost_grid_bps", "strategies.portfolio")
    if not isinstance(grid_raw, list) or not grid_raw:
        raise ValueError("strategies.portfolio.cost_grid_bps: expected a non-empty list")
    grid = tuple(float(v) for v in grid_raw)
    if any(v < 0 for v in grid):
        raise ValueError("strategies.portfolio.cost_grid_bps: every value must be >= 0")
    if cost not in grid:
        # The headline cost has to be one of the points the sweep reports,
        # or the table and the prose describe two different experiments.
        raise ValueError(
            "strategies.portfolio.cost_bps must be one of cost_grid_bps, "
            f"got {cost:g} against {list(grid)}"
        )

    commission = port.get("commission_bps")
    slippage = port.get("slippage_bps")
    if commission is None and slippage is None:
        commission_bps = None
        slippage_bps = None
    else:
        if commission is None or slippage is None:
            raise ValueError(
                "strategies.portfolio: set both commission_bps and slippage_bps, or neither"
            )
        commission_bps = float(commission)
        slippage_bps = float(slippage)
        if commission_bps < 0 or slippage_bps < 0:
            raise ValueError("strategies.portfolio: commission_bps and slippage_bps must be >= 0")
        if abs((commission_bps + slippage_bps) - cost) > 1e-9:
            raise ValueError(
                "strategies.portfolio.cost_bps must equal commission_bps + slippage_bps, "
                f"got {cost:g} vs {commission_bps:g}+{slippage_bps:g}"
            )

    max_weight = port.get("max_weight")
    if max_weight is not None:
        max_weight = float(max_weight)
        if not (0 < max_weight <= 1):
            raise ValueError("strategies.portfolio.max_weight must be in (0, 1]")

    max_participation = port.get("max_participation")
    if max_participation is not None:
        max_participation = float(max_participation)
        if not (0 < max_participation <= 1):
            raise ValueError("strategies.portfolio.max_participation must be in (0, 1]")

    adv_window = int(port.get("adv_window", 20))
    if adv_window < 2:
        raise ValueError("strategies.portfolio.adv_window must be >= 2")
    assumed_nav = float(port.get("assumed_nav_usd", 1_000_000.0))
    if assumed_nav <= 0:
        raise ValueError("strategies.portfolio.assumed_nav_usd must be > 0")

    sizing = str(port.get("sizing", "equal")).strip().lower()
    if sizing not in ("equal", "inverse_vol"):
        raise ValueError(
            "strategies.portfolio.sizing must be 'equal' or 'inverse_vol', "
            f"got {sizing!r}"
        )
    vol_window = int(port.get("vol_window", 20))
    if vol_window < 2:
        raise ValueError("strategies.portfolio.vol_window must be >= 2")

    max_gross = port.get("max_gross_exposure")
    if max_gross is not None:
        max_gross = float(max_gross)
        if not (0 < max_gross <= 1):
            raise ValueError("strategies.portfolio.max_gross_exposure must be in (0, 1]")

    rebalance_every = int(port.get("rebalance_every", 1))
    if rebalance_every < 1:
        raise ValueError("strategies.portfolio.rebalance_every must be >= 1")

    return StrategiesConfig(
        momentum=momentum,
        reversal=reversal,
        breakout=breakout,
        portfolio=PortfolioConfig(
            n_long=n_long,
            cost_bps=cost,
            cost_grid_bps=grid,
            commission_bps=commission_bps,
            slippage_bps=slippage_bps,
            max_weight=max_weight,
            max_participation=max_participation,
            adv_window=adv_window,
            assumed_nav_usd=assumed_nav,
            sizing=sizing,
            vol_window=vol_window,
            max_gross_exposure=max_gross,
            rebalance_every=rebalance_every,
        ),
    )


def _parse_validation(section: Any) -> ValidationConfig | None:
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ValueError("validation: expected a mapping")
    frac = float(_require(section, "train_fraction", "validation"))
    if not (0.5 <= frac < 1.0):
        raise ValueError("validation.train_fraction must be in [0.5, 1)")
    drop = float(section.get("overfitting_sharpe_drop", 0.40))
    if not (0 < drop < 1):
        raise ValueError("validation.overfitting_sharpe_drop must be in (0, 1)")
    return ValidationConfig(train_fraction=frac, overfitting_sharpe_drop=drop)


def _parse_paper(section: Any, strategies: StrategiesConfig | None) -> PaperConfig | None:
    """Parse the Milestone 5 paper block. Absent means `paper` refuses."""
    if section is None:
        return None
    if not isinstance(section, dict):
        raise ValueError("paper: expected a mapping")
    if strategies is None:
        raise ValueError("paper: requires a `strategies:` section (scores and targets)")

    from . import strategies as strat_mod

    strategy = str(_require(section, "strategy", "paper")).strip().lower()
    if strategy not in strat_mod.NAMES:
        raise ValueError(
            f"paper.strategy must be one of {strat_mod.NAMES}, got {strategy!r}"
        )
    broker = str(section.get("broker", "local")).strip().lower()
    if broker not in VALID_PAPER_BROKERS:
        raise ValueError(
            f"paper.broker must be one of {VALID_PAPER_BROKERS}, got {broker!r}"
        )
    nav = float(section.get("nav_usd", strategies.portfolio.assumed_nav_usd))
    if nav <= 0:
        raise ValueError("paper.nav_usd must be > 0")
    hold_band = float(section.get("hold_band", 0.01))
    if not (0 <= hold_band < 1):
        raise ValueError("paper.hold_band must be in [0, 1)")
    min_trade = float(section.get("min_trade_weight", 0.002))
    if not (0 <= min_trade < 1):
        raise ValueError("paper.min_trade_weight must be in [0, 1)")
    submit = bool(section.get("submit_orders", False))
    require_closed = bool(section.get("require_closed_session", True))
    state_dir = Path(str(section.get("state_dir", "data/paper")))
    return PaperConfig(
        strategy=strategy,
        broker=broker,
        nav_usd=nav,
        hold_band=hold_band,
        min_trade_weight=min_trade,
        submit_orders=submit,
        require_closed_session=require_closed,
        state_dir=state_dir,
    )


def _at_least(section: dict[str, Any], key: str, where: str, minimum: int) -> int:
    value = int(_require(section, key, where))
    if value < minimum:
        raise ValueError(f"{where}.{key} must be >= {minimum}, got {value}")
    return value
