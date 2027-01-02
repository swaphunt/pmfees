"""Fee and break-even calculations for Kalshi, Polymarket US and polymarket.com."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation
from typing import Literal

from .kalshi_series import KalshiSeries, default_kalshi_series
from .rates import (
    GlobalPeriod,
    PolymarketGlobal,
    Rates,
    RebateTier,
    Rounding,
    UsPeriod,
    _fromisoformat,
    default_rates,
)

Platform = Literal["kalshi", "polymarket-us", "polymarket"]
Side = Literal["buy", "sell"]
Number = Decimal | int | float | str
When = datetime | str
"""A fill time: a timezone-aware ``datetime`` or an ISO 8601 string with an offset (``2026-11-21T08:00Z``)."""

PLATFORMS: tuple[Platform, ...] = ("kalshi", "polymarket-us", "polymarket")

_ALIASES: dict[str, Platform] = {
    "kalshi": "kalshi",
    "polymarket-us": "polymarket-us",
    "polymarket_us": "polymarket-us",
    "pm-us": "polymarket-us",
    "polymarket": "polymarket",
    "polymarket.com": "polymarket",
    "polymarket-global": "polymarket",
    "polymarket_global": "polymarket",
}

DISPLAY_NAMES: dict[Platform, str] = {
    "kalshi": "Kalshi",
    "polymarket-us": "Polymarket US",
    "polymarket": "polymarket.com",
}

ONE = Decimal(1)
MIN_TICK = Decimal("0.0001")  # smallest price step on any of the platforms (Polymarket tick size 0.0001)
KALSHI_PRICE_STEP = Decimal("0.0001")
"""Kalshi prices have at most 4 decimals ("fixed-point dollar strings with up to 4 decimal places",
https://docs.kalshi.com/getting_started/fixed_point_migration)."""
FLOAT_NOISE = Decimal("1e-9")
"""A ``float`` price or tick closer than this to a multiple of ``MIN_TICK`` is that multiple: ``1 - 0.93``
is 0.07, not 0.06999999999999995. ``str``, ``Decimal`` and ``int`` are taken as written."""
MAX_TEXT_LENGTH = 200
"""Longest text accepted for a number, category, tier, platform or time (``MAX_TICKER_LENGTH`` for series)."""
MAX_AMOUNT = Decimal("1e15")
"""Largest contract count or USD amount accepted (``contracts``, ``volume_30d``, ``weighted_volume_30d``,
``weighted_volume()`` and ``taker_fees``). Larger values raise ``ValueError`` instead of overflowing
``decimal`` arithmetic."""


def _short(text: str, what: str) -> str:
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"{what} is longer than {MAX_TEXT_LENGTH} characters")
    return text


def _flag(value: bool, what: str) -> bool:
    # Any non-empty text is true in Python, so "false" from a query string would mean maker (fee 0).
    if not isinstance(value, bool):
        raise ValueError(f"{what} must be True or False, not {type(value).__name__}")
    return value


def _num(value: Number, what: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{what} must be a number")
    # str() first so 0.1 (float) becomes Decimal("0.1"), not its binary expansion.
    text = _short(str(value).strip(), what)
    try:
        d = value if isinstance(value, Decimal) else Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{what} must be a plain number such as 1000 or 0.5, not {text[:40]!r}") from None
    if not d.is_finite():
        raise ValueError(f"{what} must be finite")
    return d


def _amount(value: Number, what: str) -> Decimal:
    d = _num(value, what)
    if d > MAX_AMOUNT:
        raise ValueError(f"{what} must be at most {MAX_AMOUNT:,.0f}")
    return d


def _without_float_noise(value: Number, d: Decimal) -> Decimal:
    """``d`` (``value`` as a ``Decimal``) on the price grid, if ``value`` is a float within noise of it."""
    if isinstance(value, float) and 0 < d < ONE:
        near = d.quantize(MIN_TICK)
        if near != d and 0 < near < ONE and abs(d - near) < FLOAT_NOISE:
            return near.normalize()
    return d


def _price(value: Number, what: str = "price") -> Decimal:
    p = _without_float_noise(value, _num(value, what))
    if not ONE > p > 0:
        raise ValueError(f"{what} must be between 0 and 1 (exclusive), in dollars")
    if p < MIN_TICK:
        raise ValueError(f"{what} must be at least {MIN_TICK} (the smallest price step on these platforms)")
    return p


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _when(at: When | None) -> datetime:
    """``at`` as an aware UTC datetime; ``None`` is now."""
    if at is None:
        return _now()
    if isinstance(at, str):
        text = _short(at.strip(), "at")
        try:
            at = _fromisoformat(text[:-1] + "+00:00" if text[-1:] in ("Z", "z") else text)
        except ValueError as exc:
            raise ValueError(f"at must be an ISO 8601 time, e.g. 2026-11-21T08:00:00Z; got {text!r}") from exc
    if not isinstance(at, datetime):
        raise TypeError("at must be a datetime or an ISO 8601 string")
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("at needs a timezone (e.g. 2026-11-21T08:00:00Z); naive times are ambiguous")
    try:
        return at.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError(
            f"at {at.isoformat()} is outside the range that can be converted to UTC (years 0001 to 9999)"
        ) from None


def _utc_text(when: datetime) -> str:
    # Not %Y: before Python 3.14 it writes the year 1 as "1", not "0001".
    return f"{when.year:04d}-{when:%m-%d %H:%M} UTC"


def _check_rates_from(rates_from: datetime | None, when: datetime, platform: Platform) -> None:
    # The periods in a rates file have no start of their own before the first change, so without this an
    # old time would silently get the oldest rates in the file.
    if rates_from is not None and when < rates_from:
        raise ValueError(
            f"the rates file has no {DISPLAY_NAMES[platform]} rates before {_utc_text(rates_from)}; "
            f"at is {_utc_text(when)}"
        )


def platform_key(platform: str) -> Platform:
    key = _ALIASES.get(_short(platform, "platform").strip().lower())
    if key is None:
        raise ValueError(f"unknown platform {platform!r}; use one of: {', '.join(PLATFORMS)}")
    return key


@dataclass(frozen=True)
class FeeResult:
    """A fee in USD with everything that went into it."""

    platform: Platform
    platform_name: str
    side: Side
    role: Literal["taker", "maker"]
    price: Decimal
    contracts: Decimal
    coefficient: Decimal
    """The coefficient applied in coefficient × C × p × (1 − p), multipliers included."""
    raw_fee: Decimal
    """Exact fee before the platform's rounding."""
    fee: Decimal
    """Fee in USD after the platform's rounding (what you pay)."""
    rounding: str
    formula: str
    source_url: str
    rates_as_of: str
    details: dict[str, str] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @property
    def usd(self) -> float:
        return float(self.fee)

    @property
    def trade_value(self) -> Decimal:
        """C × p: what a buyer pays, or a seller receives, before fees."""
        return self.contracts * self.price

    @property
    def fee_pct_of_trade_value(self) -> Decimal | None:
        """Fee as a percentage of the trade value at this price (None when the value is 0)."""
        value = self.trade_value
        return None if value == 0 else self.fee / value * 100

    @property
    def cash_flow(self) -> Decimal:
        """Signed cash for the trade including the fee: negative when you pay."""
        return -(self.trade_value + self.fee) if self.side == "buy" else self.trade_value - self.fee

    def breakdown(self) -> dict[str, str]:
        """Plain strings, ready for JSON."""
        pct = self.fee_pct_of_trade_value
        pct_s = "" if pct is None else str(pct.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        out = {
            "platform": self.platform_name,
            "side": self.side,
            "role": self.role,
            "price": str(self.price),
            "contracts": str(self.contracts),
            "trade_value_usd": str(self.trade_value),
            "coefficient": str(self.coefficient),
            "raw_fee_usd": str(self.raw_fee),
            "fee_usd": str(self.fee),
            "fee_pct_of_trade_value": pct_s,
            "cash_flow_usd": str(self.cash_flow),
            "rounding": self.rounding,
            "formula": self.formula,
            "source_url": self.source_url,
            "rates_as_of": self.rates_as_of,
        }
        out.update(self.details)
        return out


def _quadratic(coefficient: Decimal, contracts: Decimal, price: Decimal) -> Decimal:
    return coefficient * contracts * price * (ONE - price)


def _us_tier(
    us: UsPeriod, tier: int | str | None, volume_30d: Number | None, first_change: datetime | None
) -> tuple[Decimal, str]:
    if tier is not None and volume_30d is not None:
        raise ValueError("give either tier or volume_30d, not both")
    if volume_30d is not None:
        vol = _amount(volume_30d, "volume_30d")
        if vol < 0:
            raise ValueError("volume_30d must be >= 0")
        for t in us.tiers:
            if t.below is None or vol < t.below:
                return t.theta, f"{t.label} (30-day taker volume ${vol:,})"
    if tier is None:
        first = us.tiers[0]
        return first.theta, f"{first.label} (default: the highest coefficient)"
    if isinstance(tier, str):
        _short(tier, "tier")
    if isinstance(tier, str) and tier.strip().lower() in ("new", "new-account", "new_account"):
        return us.new_account_theta, f"New account ({us.new_account_note})"
    if isinstance(tier, str) and tier.strip().lower() == "api":
        if us.api_theta is None:
            when = (
                f" before {_utc_text(first_change)}"
                if first_change is not None and us.effective is None
                else ""
            )
            raise ValueError(f"the rates file has no separate Polymarket US API rate for orders{when}")
        return us.api_theta, "API (flat, any volume)"
    try:
        n = int(str(tier).strip().lower().removeprefix("tier").removeprefix("t").strip())
    except ValueError:
        n = 0
    for t in us.tiers:
        if t.number == n:
            return t.theta, t.label
    valid = ", ".join(
        [str(t.number) for t in us.tiers] + ["new"] + (["api"] if us.api_theta is not None else [])
    )
    raise ValueError(f"unknown Polymarket US tier {tier!r}; use one of: {valid}")


def _parent_category(name: str) -> str:
    return name.split("(", 1)[0].strip()


def _global_category(
    period: GlobalPeriod,
    category: str | None,
    known: Iterable[str] = (),
    labels: Mapping[str, str] | None = None,
) -> tuple[str, Decimal, str | None]:
    """(category, rate, note). A subcategory such as ``Politics (elections)`` falls back to its parent
    category in a period that does not list it (before 2026-11-20 there was one Politics rate), but only
    when ``known`` (the categories of every period in the rates file) has it; any other name is refused.
    ``labels`` maps a category to Polymarket's own name for it (``rate_labels``, e.g. ``Other`` ->
    ``Other / General``); that name is accepted as well."""
    cats = period.rates
    # Subcategories of another period that this period prices as their parent category.
    subs = {n.lower(): n for n in known if n not in cats and _parent_category(n) in cats}
    valid = ", ".join([*cats, *subs.values()])
    if category is None:
        raise ValueError(f"polymarket.com needs a category; one of: {valid}")
    wanted = _short(category, "category").strip().lower()
    for name, label in (labels or {}).items():
        if label.strip().lower() == wanted:
            wanted = name.lower()
            break
    for name, rate in cats.items():
        if name.lower() == wanted:
            return name, rate, None
    if wanted in subs:
        parent = _parent_category(subs[wanted])
        note = f"{category.strip()} uses the {parent} rate in this period (no separate rate)."
        return parent, cats[parent], note
    raise ValueError(f"unknown polymarket.com category {category!r}; use one of: {valid}")


def _category(
    g: PolymarketGlobal, period: GlobalPeriod, category: str | None
) -> tuple[str, Decimal, str | None]:
    """``_global_category`` with the names and labels of every period in the rates file."""
    labels = {n: lbl for p in (*g.schedule, period) for n, lbl in p.rate_labels.items()}
    known = dict.fromkeys(n for p in (g.base_period, *g.schedule) for n in p.rates)
    return _global_category(period, category, known, labels)


def _period_label(effective: datetime | None, first: datetime | None) -> str:
    """``from <effective>`` for a dated period, ``before <first change>`` for the rates before it."""
    if effective is not None:
        return f"from {_utc_text(effective)}"
    return f"before {_utc_text(first)}" if first is not None else "current"


# Platforms whose rates file can hold dated changes (``schedule``), picked with ``at=``.
_DATED: tuple[Platform, ...] = ("polymarket", "polymarket-us")
_AT_KALSHI = "at only applies to polymarket and polymarket-us; Kalshi has one rate set"


# Smallest order size step per platform (official docs):
# * kalshi: 0.01 contracts on markets with fractional trading enabled ("Fractional Contracts",
#   https://docs.kalshi.com/getting_started/fixed_point_migration: "Minimum granularity is 0.01
#   contracts"); other markets trade whole contracts only, which pmfees cannot see.
# * polymarket-us: 0.01 contracts on most markets ("Fractional Contracts",
#   https://docs.polymarket.us/learn/trading/basics/fractional-shares.md); a few
#   markets, mostly futures, trade whole contracts only, which pmfees cannot see.
# * polymarket (polymarket.com): shares are six-decimal units, e.g. a market buy of
#   19.2307 shares (https://docs.polymarket.com/trading/place-orders.md).
CONTRACT_STEP: dict[str, Decimal] = {
    "kalshi": Decimal("0.01"),
    "polymarket-us": Decimal("0.01"),
    "polymarket": Decimal("0.000001"),
}
CONTRACT_STEP_TEXT: dict[str, str] = {
    "kalshi": "steps of 0.01 contracts on markets with fractional trading, e.g. 1.55",
    "polymarket-us": "steps of 0.01 contracts, e.g. 153.84",
    "polymarket": "up to 6 decimals, e.g. 19.2307",
}


def fee(
    platform: str,
    price: Number,
    contracts: Number,
    side: Side = "buy",
    tier: int | str | None = None,
    maker: bool = False,
    *,
    category: str | None = None,
    multiplier: Number | None = None,
    series: str | KalshiSeries | None = None,
    volume_30d: Number | None = None,
    at: When | None = None,
    rates: Rates | None = None,
) -> FeeResult:
    """Trading fee for one order.

    ``price`` is the price of the contract you trade, in dollars (0 < price < 1). A ``float`` within
    1e-9 of a multiple of 0.0001 counts as that multiple.
    ``side`` only changes the cash flow; the fee formulas are symmetric.

    Platform options:

    * ``kalshi``: ``multiplier`` is the multiplier M. It defaults to 1 for takers
      and 0 for makers (Kalshi charges makers only where the market says so, so pass
      ``multiplier=1`` with ``maker=True`` for those). The fee is rounded up so that the
      balance change is a whole centicent ($0.0001): fee + position cost (C × P) on a buy,
      proceeds (C × P) − fee on a sell. ``contracts`` may be fractional in steps of 0.01
      (markets with fractional trading).
      ``series`` is a series, event or market ticker (``"KXMLBGAME"``) or a
      ``KalshiSeries``: M and whether makers pay come from Kalshi's per-series
      ``fee_type`` and ``fee_multiplier`` (``kalshi_series.json``). Give either
      ``series`` or ``multiplier``. Combos (except uncorrelated NFL combos) have their own
      maker fee, 0.5 × the taker fee, so price a combo maker order with the full series
      (``series="KXMVECROSSCATEGORY"``); a ``KXMVE`` ticker that is not in the file raises
      ``ValueError`` for makers (Kalshi fee schedule 7.7.26, page 8, Non-Standard Fees).
    * ``polymarket-us``: ``tier`` is 1-4, ``"new"`` (first 7 days) or ``"api"`` (orders
      placed through the API, a flat coefficient from 2026-11-26 02:45 UTC), or give
      ``volume_30d`` (trailing 30-day taker volume in USD). Default: Tier 1, the highest
      coefficient. Makers pay no fee. ``at`` is the order time (default: now) and picks the
      tiers in force then (from 2026-11-26 02:45 UTC: 0.11 / 0.10 / 0.09 / 0.0695). Polymarket
      US sets the fee coefficient when an order is inserted, so for an order that rests across
      a change pass the time it was placed.
    * ``polymarket`` (polymarket.com): ``category`` is required. Makers pay no fee.
      ``at`` is the fill time (default: now). The rates file can hold dated changes
      (``schedule``): a fill before a change's effective time uses the older rates, a fill
      at or after it the newer ones (from 2026-11-20 23:59 UTC: Crypto 0.01, Politics 0.01,
      ``Politics (elections)`` and ``Crypto (BTC 5m/15m up/down)`` 0.05, ...). A subcategory
      the rates file has only in another period uses its parent category's rate; any other
      unknown name raises ``ValueError``.

    An ``at`` before the oldest rates in the file (``rates_from``; the bundled file: Polymarket US
    2026-11-14 05:00 UTC, polymarket.com 2026-11-08 00:00 UTC) raises ``ValueError``. On Kalshi a
    ``price`` with more than 4 decimals raises ``ValueError``.

    ``maker`` must be a ``bool``; anything else (``"false"``, ``1``) raises ``ValueError``.
    """
    r = rates if rates is not None else default_rates()
    key = platform_key(platform)
    p = _price(price)
    if key == "kalshi" and p % KALSHI_PRICE_STEP != 0:
        raise ValueError(
            f"price must have at most 4 decimals on kalshi (steps of {KALSHI_PRICE_STEP}); "
            "give the price of each fill, and use fill_fees() for several fills"
        )
    c = _amount(contracts, "contracts")
    _flag(maker, "maker")
    if c <= 0:
        raise ValueError("contracts must be > 0")
    step = CONTRACT_STEP[key]
    if c < step or c % step != 0:  # c % step underflows to 0 for a count such as 1e-999999999
        raise ValueError(f"contracts must be a multiple of {step} on {key} ({CONTRACT_STEP_TEXT[key]})")
    if side not in ("buy", "sell"):
        raise ValueError("side must be 'buy' or 'sell'")
    if key != "polymarket-us" and (tier is not None or volume_30d is not None):
        raise ValueError("tier and volume_30d only apply to polymarket-us")
    if key != "kalshi" and multiplier is not None:
        raise ValueError("multiplier only applies to kalshi")
    if key != "kalshi" and series is not None:
        raise ValueError("series only applies to kalshi")
    if key != "polymarket" and category is not None:
        raise ValueError("category only applies to polymarket (polymarket.com)")
    if key == "kalshi" and at is not None:
        raise ValueError(_AT_KALSHI)

    role: Literal["taker", "maker"] = "maker" if maker else "taker"
    details: dict[str, str] = {}
    notes: list[str] = []
    rounding: Rounding

    if key == "kalshi":
        k = r.kalshi
        s: KalshiSeries | None = None
        if series is not None:
            if multiplier is not None:
                raise ValueError("give either series or multiplier, not both")
            table = default_kalshi_series()
            s = series if isinstance(series, KalshiSeries) else table.lookup(series)
            if maker and not s.listed and s.ticker.startswith("KXMVE"):
                raise ValueError(
                    f"{s.ticker} is not in kalshi_series.json ({table.as_of}), and Kalshi combos (KXMVE...) "
                    "have their own maker fee; pass the full series ticker, e.g. KXMVECROSSCATEGORY"
                )
            m = s.multiplier
            # Kalshi OpenAPI: maker fee = the taker formula × 0.25 (0.5 for combo maker fees),
            # × M; 0.07 × 0.25 is the fee schedule's maker rate 0.0175.
            base = k.taker_rate * s.maker_share if maker else k.taker_rate
            details["series"] = s.ticker
            details["series_fee_type"] = s.fee_type if s.listed else f"{s.fee_type} (not listed: standard)"
            details["series_as_of"] = table.as_of
            if not s.listed:
                notes.append(
                    f"{s.ticker} is not among the {len(table.series)} non-standard series in "
                    f"kalshi_series.json ({table.as_of}), so the standard structure "
                    f"({s.fee_type}, M = {s.multiplier}) is assumed."
                )
            if maker and s.maker_share == 0:
                notes.append(f"Series {s.ticker} has no maker fees (fee_type {s.fee_type}).")
        else:
            default_m = Decimal(0) if maker else ONE
            m = default_m if multiplier is None else _num(multiplier, "multiplier")
            base = k.maker_rate if maker else k.taker_rate
        if m not in k.multipliers:
            allowed = ", ".join(str(x) for x in k.multipliers)
            hint = "; for combo maker fees pass series=, e.g. KXMVECROSSCATEGORY" if maker else ""
            raise ValueError(f"unknown Kalshi series multiplier {m}; the rates file lists: {allowed}{hint}")
        coefficient = m * base
        details["base_rate"] = str(base)
        details["multiplier"] = str(m)
        if k.version:
            details["fee_schedule_version"] = k.version
        if maker and multiplier is None and s is None:
            notes.append(
                "Kalshi maker multiplier defaults to 0; pass multiplier=1 for markets with maker fees, "
                "or series= to look it up."
            )
        rounding, formula, source, as_of = k.rounding, k.formula, k.source_url, k.as_of
    elif key == "polymarket-us":
        us = r.polymarket_us
        when = _when(at)
        _check_rates_from(us.rates_from, when, key)
        us_period = us.period_at(when)
        first_us = us.schedule[0].effective if us.schedule else None
        theta, label = _us_tier(us_period, tier, volume_30d, first_us)
        details["tier"] = label
        details["theta"] = str(theta)
        details["order_time"] = when.isoformat().replace("+00:00", "Z")
        details["rate_period"] = _period_label(us_period.effective, first_us)
        if maker:
            coefficient = Decimal(0)
            notes.append(f"Makers: {us.makers}. Maker rebates are not modelled.")
        else:
            coefficient = theta
        rounding, formula = us.rounding, us.formula
        source, as_of = us_period.source_url, us_period.as_of or us.as_of
    else:
        g = r.polymarket_global
        when = _when(at)
        _check_rates_from(g.rates_from, when, key)
        period = g.period_at(when)
        cat, rate, cat_note = _category(g, period, category)
        details["category"] = cat
        details["category_rate"] = str(rate)
        details["fill_time"] = when.isoformat().replace("+00:00", "Z")
        first = g.schedule[0].effective if g.schedule else None
        details["rate_period"] = _period_label(period.effective, first)
        if cat_note:
            notes.append(cat_note)
        if maker:
            coefficient = Decimal(0)
            notes.append("polymarket.com: makers are never charged fees.")
        else:
            coefficient = rate
        notes.append(
            "Each market's own feeSchedule is authoritative; series can differ from the category rate."
        )
        rounding, formula, source, as_of = g.rounding, g.formula, period.source_url, period.as_of or g.as_of

    raw = _quadratic(coefficient, c, p)
    # Kalshi (basis fee_plus_position_cost) rounds the balance change (−C × P − fee on a buy,
    # C × P − fee on a sell); the others round the fee alone.
    rounded, rounding_text = rounding.apply(raw, c * p, side), rounding.describe()
    return FeeResult(
        platform=key,
        platform_name=DISPLAY_NAMES[key],
        side=side,
        role=role,
        price=p,
        contracts=c,
        coefficient=coefficient,
        raw_fee=raw,
        fee=rounded,
        rounding=rounding_text,
        formula=formula,
        source_url=source,
        rates_as_of=as_of or r.as_of,
        details=details,
        notes=tuple(notes),
    )


@dataclass(frozen=True)
class BreakEven:
    """The smallest price move that puts a round trip in profit after the fees on both orders."""

    platform_name: str
    side: Side
    contracts: Decimal
    entry_price: Decimal
    entry_fee: Decimal
    exit_price: Decimal | None
    """First price on the tick grid where the round trip is > 0 after fees (None: none exists)."""
    exit_fee: Decimal | None
    move: Decimal | None
    """exit_price − entry_price (positive for a buy, negative for a sell)."""
    profit_at_exit: Decimal | None
    tick: Decimal

    @property
    def move_cents(self) -> Decimal | None:
        return None if self.move is None else self.move * 100


def break_even(
    platform: str,
    price: Number,
    contracts: Number,
    side: Side = "buy",
    tier: int | str | None = None,
    maker: bool = False,
    *,
    tick: Number = "0.01",
    category: str | None = None,
    multiplier: Number | None = None,
    series: str | KalshiSeries | None = None,
    volume_30d: Number | None = None,
    at: When | None = None,
    rates: Rates | None = None,
) -> BreakEven:
    """How far the price must move before closing the position is in profit after fees.

    Opens ``contracts`` at ``price`` (``side="buy"`` buys, ``"sell"`` sells) and closes
    them at a later price on the ``tick`` grid, paying the fee on both orders with the
    same role and options. Returns the first exit price where
    proceeds − cost − entry fee − exit fee > 0. On polymarket.com and Polymarket US both
    orders use the rates in force at ``at`` (default: now).
    """
    r = rates if rates is not None else default_rates()
    if at is None and platform_key(platform) in _DATED:
        at = _now()
    t = _without_float_noise(tick, _num(tick, "tick"))
    if t < MIN_TICK:
        raise ValueError(f"tick must be at least {MIN_TICK} (the smallest price step on these platforms)")
    if t >= ONE:
        raise ValueError("tick must be less than 1 (prices run from 0 to 1)")
    if platform_key(platform) == "kalshi" and t % KALSHI_PRICE_STEP != 0:
        raise ValueError(f"tick must be a multiple of {KALSHI_PRICE_STEP} on kalshi")

    def leg(leg_price: Number, leg_side: Side) -> FeeResult:
        return fee(
            platform,
            leg_price,
            contracts,
            leg_side,
            tier,
            maker,
            category=category,
            multiplier=multiplier,
            series=series,
            volume_30d=volume_30d,
            at=at,
            rates=r,
        )

    entry = leg(price, side)
    exit_side: Side = "sell" if side == "buy" else "buy"
    step = t if side == "buy" else -t
    q = entry.price + step
    while ONE > q > 0:
        ex = leg(q, exit_side)
        profit = entry.cash_flow + ex.cash_flow
        if profit > 0:
            return BreakEven(
                platform_name=entry.platform_name,
                side=side,
                contracts=entry.contracts,
                entry_price=entry.price,
                entry_fee=entry.fee,
                exit_price=q,
                exit_fee=ex.fee,
                move=q - entry.price,
                profit_at_exit=profit,
                tick=t,
            )
        q += step
    return BreakEven(
        platform_name=entry.platform_name,
        side=side,
        contracts=entry.contracts,
        entry_price=entry.price,
        entry_fee=entry.fee,
        exit_price=None,
        exit_fee=None,
        move=None,
        profit_at_exit=None,
        tick=t,
    )


FillInput = tuple[Number, Number] | Mapping[str, object]
"""A fill: ``(price, contracts)`` or a mapping with ``price``, ``contracts`` and optionally ``maker``
and ``at`` (fill time on polymarket.com, order time on Polymarket US; not Kalshi)."""

SIX_DP = Decimal("0.000001")


@dataclass(frozen=True)
class FillFees:
    """Fees for a list of fills, each fill priced and rounded on its own, then summed."""

    platform_name: str
    side: Side
    fills: tuple[FeeResult, ...]
    """One ``FeeResult`` per fill; ``FeeResult.fee`` is that fill rounded on its own."""
    rebates: tuple[Decimal, ...]
    """Amount taken off each fill's rounded fee by the per-order rule: Kalshi's fee accumulator
    refund, or Polymarket US's cut to the rounded cumulative fee (all 0 unless same_order)."""
    same_order: bool
    """True when a per-order rule was applied (Kalshi or Polymarket US; never polymarket.com)."""
    unrebated_rounding: Decimal
    """Kalshi: rounding still held in the accumulator after the last fill (0 elsewhere)."""

    @property
    def fees(self) -> tuple[Decimal, ...]:
        """Net fee per fill: the fill's rounded fee minus its rebate."""
        return tuple(f.fee - r for f, r in zip(self.fills, self.rebates, strict=True))

    @property
    def fee(self) -> Decimal:
        """Total fee in USD for all fills."""
        return sum(self.fees, Decimal(0))

    @property
    def raw_fee(self) -> Decimal:
        """Total of the fills' exact fees before rounding."""
        return sum((f.raw_fee for f in self.fills), Decimal(0))

    @property
    def contracts(self) -> Decimal:
        return sum((f.contracts for f in self.fills), Decimal(0))

    @property
    def trade_value(self) -> Decimal:
        return sum((f.trade_value for f in self.fills), Decimal(0))

    @property
    def cash_flow(self) -> Decimal:
        """Signed cash for all fills including the fees: negative when you pay."""
        sign = -1 if self.side == "buy" else 1
        return sign * self.trade_value - self.fee

    def breakdown(self) -> dict[str, object]:
        """Plain strings and lists, ready for JSON."""
        return {
            "platform": self.platform_name,
            "side": self.side,
            "same_order": self.same_order,
            "fills": [
                {
                    "price": str(f.price),
                    "contracts": str(f.contracts),
                    "role": f.role,
                    "raw_fee_usd": str(f.raw_fee),
                    "fee_usd": str(f.fee),
                    "rebate_usd": str(r),
                    "net_fee_usd": str(f.fee - r),
                }
                for f, r in zip(self.fills, self.rebates, strict=True)
            ],
            "contracts": str(self.contracts),
            "trade_value_usd": str(self.trade_value),
            "raw_fee_usd": str(self.raw_fee),
            "fee_usd": str(self.fee),
            "unrebated_rounding_usd": str(self.unrebated_rounding),
            "cash_flow_usd": str(self.cash_flow),
        }


def _fill(item: FillInput, i: int) -> tuple[Number, Number, bool | None, When | None]:
    if isinstance(item, Mapping):
        try:
            price, contracts = item["price"], item["contracts"]
        except KeyError as exc:
            raise ValueError(f"fill {i}: needs 'price' and 'contracts'") from exc
        maker = item.get("maker")
        if maker is not None and not isinstance(maker, bool):
            raise ValueError(f"fill {i}: 'maker' must be True or False")
        return price, contracts, maker, item.get("at")  # type: ignore[return-value]
    if isinstance(item, (tuple, list)) and len(item) == 2:
        return item[0], item[1], None, None
    raise ValueError(f"fill {i}: expected (price, contracts) or a mapping with price and contracts")


def fill_fees(
    platform: str,
    fills: Iterable[FillInput],
    side: Side = "buy",
    tier: int | str | None = None,
    maker: bool = False,
    *,
    same_order: bool = True,
    category: str | None = None,
    multiplier: Number | None = None,
    series: str | KalshiSeries | None = None,
    volume_30d: Number | None = None,
    at: When | None = None,
    rates: Rates | None = None,
) -> FillFees:
    """Fee per fill, summed: each fill is priced and rounded on its own with ``fee()``.

    ``fills`` are ``(price, contracts)`` pairs, or mappings with ``price``, ``contracts`` and
    optionally ``maker`` (overrides ``maker`` for that fill). All other options are the same as
    for ``fee()`` and apply to every fill. An empty ``fills`` raises ``ValueError``.

    Kalshi (default ``same_order=True``): the fills are one order. Each fill is rounded up to a
    whole centicent, and Kalshi's fee accumulator refunds that rounding in centicent steps, so
    the total converges to one equivalent fill. Kalshi: "The fee accumulator applies across all
    fills of an order so that the total fee converges to what a single equivalent fill would
    cost" (https://docs.kalshi.com/getting_started/fee_rounding.md). Pass ``same_order=False``
    for fills from different orders: each is rounded on its own and nothing is refunded.

    Polymarket US (default ``same_order=True``): the fills are one aggressive order. Each fill is
    charged its banker's-rounded fee, cut where needed so the order's total never exceeds the
    banker's rounding of the cumulative exact fee; the cut is in ``rebates``. Polymarket US:
    "The adjustment can only reduce a fill's charge, never increase it" (Standard Fee Rules,
    https://docs.polymarket.us/fees). ``same_order=False`` rounds each fill on its own.

    polymarket.com documents no per-order adjustment, so there every fill is always rounded on
    its own and ``same_order`` has no effect.

    polymarket.com: each fill uses the rates in force at its own ``at`` (from the mapping), else
    the ``at`` argument, else now. Fills of one order on both sides of a dated change are
    therefore priced with the old and the new rates respectively. Polymarket US works the same
    way, with ``at`` the order time (the coefficient is set when an order is inserted); fills with
    different order times are different orders, so they need ``same_order=False``.
    """
    r = rates if rates is not None else default_rates()
    key = platform_key(platform)
    _flag(maker, "maker")
    _flag(same_order, "same_order")
    accumulate = same_order and key == "kalshi"
    cap_us = same_order and key == "polymarket-us"
    if at is not None and key == "kalshi":
        raise ValueError(_AT_KALSHI)
    default_at = at if at is not None or key not in _DATED else _now()
    results: list[FeeResult] = []
    for i, item in enumerate(fills):
        price, contracts, fill_maker, fill_at = _fill(item, i)
        if fill_at is not None and key == "kalshi":
            raise ValueError(f"fill {i}: {_AT_KALSHI}")
        if fill_at is None:
            fill_at = default_at
        try:
            results.append(
                fee(
                    key,
                    price,
                    contracts,
                    side,
                    tier,
                    maker if fill_maker is None else fill_maker,
                    category=category,
                    multiplier=multiplier,
                    series=series,
                    volume_30d=volume_30d,
                    at=fill_at,
                    rates=r,
                )
            )
        except ValueError as exc:
            raise ValueError(f"fill {i}: {exc}") from exc
    if not results:
        raise ValueError("fills must not be empty")
    if cap_us and len({res.details["order_time"] for res in results}) > 1:
        raise ValueError(
            "fills of one Polymarket US order share one order time (at); "
            "pass same_order=False for fills from different orders"
        )

    rebates = [Decimal(0)] * len(results)
    held = Decimal(0)
    if cap_us:
        # Polymarket US: each fill is charged its banker's-rounded fee, cut so the order's running
        # total never exceeds the banker's rounding of the cumulative exact fee (never raised).
        cumulative = charged = Decimal(0)
        for i, res in enumerate(results):
            cumulative += res.raw_fee
            room = r.polymarket_us.rounding.apply(cumulative) - charged
            rebates[i] = max(res.fee - max(room, Decimal(0)), Decimal(0))
            charged += res.fee - rebates[i]
    elif accumulate:
        # Kalshi fee rounding: trade fee = model fee rounded up to $0.000001; the rounding fee is
        # what the fill's balance alignment adds on top. It goes into the order's accumulator,
        # which is refunded in steps of the balance precision, never more than the fill's fee.
        step = Decimal(1).scaleb(-r.kalshi.rounding.decimals)
        for i, res in enumerate(results):
            trade_fee = res.raw_fee.quantize(SIX_DP, rounding=ROUND_UP)
            held += max(res.fee - trade_fee, Decimal(0))
            rebate = min(held, res.fee).quantize(step, rounding=ROUND_DOWN)
            rebates[i] = rebate
            held -= rebate
    return FillFees(
        platform_name=results[0].platform_name,
        side=side,
        fills=tuple(results),
        rebates=tuple(rebates),
        same_order=accumulate or cap_us,
        unrebated_rounding=held,
    )


def weighted_volume(fills: Iterable[FillInput]) -> Decimal:
    """polymarket.com weighted volume: the sum of shares × price × (1 − price) over ``fills``.

    This is what the rebate tiers from 2026-11-20 23:59 UTC are measured in (over 30 days),
    not dollar volume (shares × price). Sum maker and taker fills separately: maker fills
    count only toward the maker tier, taker fills only toward the taker tier.
    """
    total = Decimal(0)
    for i, item in enumerate(fills):
        price, contracts, _maker, _at = _fill(item, i)
        p, c = _price(price, f"fill {i}: price"), _amount(contracts, f"fill {i}: contracts")
        if c <= 0:
            raise ValueError(f"fill {i}: contracts must be > 0")
        total += c * p * (ONE - p)
    return total


Role = Literal["maker", "taker"]


def _rebate_period(role: str, at: When | None, rates: Rates) -> tuple[GlobalPeriod, tuple[RebateTier, ...]]:
    if role not in ("maker", "taker"):
        raise ValueError("role must be 'maker' or 'taker'")
    when = _when(at)
    _check_rates_from(rates.polymarket_global.rates_from, when, "polymarket")
    period = rates.polymarket_global.period_at(when)
    tiers = period.maker_rebate_tiers if role == "maker" else period.taker_rebate_tiers
    if not tiers:
        later = [p.effective for p in rates.polymarket_global.schedule if p.effective and p.effective > when]
        since = f" from {_utc_text(later[0])}" if later else ""
        raise ValueError(
            f"polymarket.com {role} rebate tiers are only modelled{since}; at {_utc_text(when)} "
            "Polymarket ran the older programs (category multipliers, daily maker rebate pools)"
        )
    return period, tiers


def polymarket_rebate_tier(
    role: Role,
    weighted_volume_30d: Number,
    *,
    at: When | None = None,
    rates: Rates | None = None,
) -> RebateTier:
    """The polymarket.com rebate tier for a 30-day weighted volume (see ``weighted_volume()``)."""
    r = rates if rates is not None else default_rates()
    _period, tiers = _rebate_period(role, at, r)
    vol = _amount(weighted_volume_30d, "weighted_volume_30d")
    if vol < 0:
        raise ValueError("weighted_volume_30d must be >= 0")
    for t in tiers:
        if t.below is None or vol < t.below:
            return t
    return tiers[-1]


@dataclass(frozen=True)
class Rebate:
    """A polymarket.com maker or taker rebate on taker fees."""

    role: Role
    tier: RebateTier
    taker_fees: Decimal
    """Taker fees the rebate is a share of: paid by you (taker) or generated by your fills (maker)."""
    rebate: Decimal
    """Exact rebate in USD (Polymarket documents no rounding for rebates)."""
    basis: str
    source_url: str
    rates_as_of: str
    notes: tuple[str, ...] = ()

    @property
    def rate(self) -> Decimal:
        return self.tier.rebate

    def breakdown(self) -> dict[str, str]:
        return {
            "role": self.role,
            "tier": self.tier.name,
            "rebate_rate": str(self.tier.rebate),
            "taker_fees_usd": str(self.taker_fees),
            "rebate_usd": str(self.rebate),
            "basis": self.basis,
            "source_url": self.source_url,
            "rates_as_of": self.rates_as_of,
        }


def polymarket_rebate(
    role: Role,
    taker_fees: Number,
    *,
    tier: str | None = None,
    weighted_volume_30d: Number | None = None,
    category: str | None = None,
    at: When | None = None,
    rates: Rates | None = None,
) -> Rebate:
    """polymarket.com rebate from 2026-11-20 23:59 UTC: the tier's share of ``taker_fees``.

    ``role="taker"``: ``taker_fees`` are the taker fees you paid; tiers None, Gold, Platinum,
    Diamond, Obsidian, Onyx. ``role="maker"``: ``taker_fees`` are the taker fees your eligible
    maker fills generated; tiers None, Tier 1-4. Give the tier by name (``tier="Tier 4"``) or
    by ``weighted_volume_30d`` (30-day weighted volume, see ``weighted_volume()``).
    ``category`` ``Combos`` or ``Geopolitics`` (fee-free) earn no maker rebate; a name that ``fee()``
    does not know raises ``ValueError``.

    Example from Polymarket: a Tier 4 maker whose fills generate $100 in taker fees earns $15.
    """
    r = rates if rates is not None else default_rates()
    period, tiers = _rebate_period(role, at, r)
    if (tier is None) == (weighted_volume_30d is None):
        raise ValueError("give either tier or weighted_volume_30d")
    if tier is not None:
        wanted = _short(tier, "tier").lower().replace(" ", "")
        found = [t for t in tiers if t.name.lower().replace(" ", "") == wanted]
        if not found:
            raise ValueError(
                f"unknown {role} rebate tier {tier!r}; use one of: {', '.join(t.name for t in tiers)}"
            )
        chosen = found[0]
    else:
        chosen = polymarket_rebate_tier(role, weighted_volume_30d, at=at, rates=r)  # type: ignore[arg-type]
    fees = _amount(taker_fees, "taker_fees")
    if fees < 0:
        raise ValueError("taker_fees must be >= 0")
    # The same names as in fee(): a misspelled one would otherwise get the full rebate.
    name = None if category is None else _category(r.polymarket_global, period, category)[0]
    notes: list[str] = []
    amount = fees * chosen.rebate
    excluded = {c.lower() for c in period.no_maker_rebate_categories}
    if role == "maker" and category is not None and name is not None and name.lower() in excluded:
        amount = Decimal(0)
        notes.append(f"{category.strip()} fills earn no maker rebates.")
    if role == "maker":
        notes.append("Maker fills count only toward the maker tier.")
        basis = "share of the taker fees generated by your eligible maker fills"
    else:
        notes.append("Taker fills count only toward the taker tier.")
        basis = "share of the taker fees you paid"
    return Rebate(
        role=role,
        tier=chosen,
        taker_fees=fees,
        rebate=amount,
        basis=basis,
        source_url=period.source_url,
        rates_as_of=period.as_of,
        notes=tuple(notes),
    )
