"""Compare the JavaScript package in js/ with this package on random and chosen edge cases.

Every case is run in both languages and every field of the result, or the error, must be equal.
The cases come from a fixed seed, so a run can be repeated.

    npm --prefix js ci && npm --prefix js run build
    python3 tests/js_parity.py                      # 20,000 random cases plus the chosen ones
    python3 tests/js_parity.py --count 200000 --seed 7
"""

from __future__ import annotations

import argparse
import dataclasses
import decimal
import json
import math
import os
import random
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pmfees
from pmfees.kalshi_series import parse_kalshi_series
from pmfees.rates import parse_rates

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "js" / "test" / "parity-runner.mjs"
DATA = ROOT / "src" / "pmfees" / "data"
RATES_TEXT = (DATA / "prediction_market_fees.json").read_text(encoding="utf-8")
SERIES_TEXT = (DATA / "kalshi_series.json").read_text(encoding="utf-8")
# datetime.fromisoformat() takes more forms from Python 3.11 (+0530, +05, any number of decimals).
NEW_ISO = sys.version_info >= (3, 11)

Case = dict[str, Any]


# --- Python side -------------------------------------------------------------------------------

SNAKE = {"volume30d": "volume_30d", "sameOrder": "same_order", "weightedVolume30d": "weighted_volume_30d"}

# The same error, worded for JavaScript.
WORDING = (
    ("weighted_volume_30d", "weightedVolume30d"),
    ("volume_30d", "volume30d"),
    ("same_order=False", "sameOrder: false"),
    ("same_order", "sameOrder"),
    ("taker_fees", "takerFees"),
    ("True or False", "true or false"),
    ("use fill_fees()", "use fillFees()"),
    ("pass series=", "pass series"),
    ("pass multiplier=1", "pass multiplier: 1"),
    ("or series= to", "or series to"),
    ("(price, contracts) or a mapping with", "[price, contracts] or an object with"),
    ("a datetime or", "a Date or"),
    ("not 'None'", "not 'null'"),
    ("tier True;", "tier true;"),
)
TYPE_NAMES = {"str": "string", "int": "number", "float": "number", "NoneType": "null"}


def reword(text: str) -> str:
    for old, new in WORDING:
        text = text.replace(old, new)
    for old, new in TYPE_NAMES.items():
        if text.endswith(f"true or false, not {old}"):
            text = text.removesuffix(old) + new
    return text


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(word[:1].upper() + word[1:] for word in rest)


def plain(value: Any) -> Any:
    """A result as the JavaScript package would give it: camelCase fields, decimals as text."""
    if isinstance(value, pmfees.FillFees):
        out = fields(value, "platform_name", "side", "same_order", "unrebated_rounding")
        for name in ("fills", "rebates", "fees", "fee", "raw_fee", "contracts", "trade_value", "cash_flow"):
            out[camel(name)] = plain(getattr(value, name))
        return out
    if isinstance(value, pmfees.FeeResult):
        out = {camel(f.name): plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
        out["details"] = {camel(k): v for k, v in value.details.items()}
        out["notes"] = [reword(n) for n in value.notes]
        out["tradeValue"] = str(value.trade_value)
        out["feePctOfTradeValue"] = str(value.fee_pct_of_trade_value)
        out["cashFlow"] = str(value.cash_flow)
        return out
    if isinstance(value, pmfees.BreakEven):
        out = {camel(f.name): plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
        out["moveCents"] = plain(value.move_cents)
        return out
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        names = [f.name for f in dataclasses.fields(value) if f.name != "path"]
        out = fields(value, *names)
        if isinstance(value, pmfees.Rebate):
            out["rate"] = str(value.rate)
        return out
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


def fields(value: Any, *names: str) -> dict[str, Any]:
    return {camel(n): plain(getattr(value, n)) for n in names}


def failure(error: Exception) -> dict[str, str]:
    if isinstance(error, pmfees.RatesError):
        kind = "RatesError"
    elif isinstance(error, (ValueError, InvalidOperation, decimal.Overflow)):
        kind = "RangeError"
    elif isinstance(error, (TypeError, AttributeError)):
        kind = "TypeError"
    else:
        raise error
    return {"error": kind, "message": reword(str(error))}


def decode(value: Any, rates: list[Any]) -> Any:
    if isinstance(value, list):
        return [decode(v, rates) for v in value]
    if not isinstance(value, dict):
        return value
    tag = value.get("$")
    if tag in ("nan", "inf", "-inf"):
        return float(tag)
    if tag == "bigint":
        return int(value["value"])
    if tag == "date":
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=value["ms"])
    if tag == "rates":
        return rates[value["index"]]
    if tag == "series":
        return pmfees.KalshiSeries(
            ticker=value["ticker"],
            fee_type=value["feeType"],
            multiplier=Decimal(value["multiplier"]),
            maker_share=Decimal(value["makerShare"]),
            listed=value["listed"],
        )
    return {k: decode(v, rates) for k, v in value.items()}


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "fee": pmfees.fee,
    "breakEven": pmfees.break_even,
    "fillFees": pmfees.fill_fees,
    "weightedVolume": pmfees.weighted_volume,
    "polymarketRebate": pmfees.polymarket_rebate,
    "polymarketRebateTier": pmfees.polymarket_rebate_tier,
    "platformKey": pmfees.platform_key,
    "kalshiSeries": pmfees.kalshi_series,
}


def arithmetic(op: str, a: str, b: Any = None, mode: str = "") -> Any:
    x = Decimal(a)
    if op == "str":
        return [str(x), format(x, ",")]
    if op == "quantize":
        return str(x.quantize(Decimal((0, (1,), b)), rounding=f"ROUND_{mode.upper()}"))
    y = Decimal(b)
    if op == "cmp":
        return int(x.compare(y))
    operators = {"add": x.__add__, "sub": x.__sub__, "mul": x.__mul__, "div": x.__truediv__}
    return str(operators[op](y))


def run_python(case: Case, rates: list[Any]) -> Any:
    fn, args = case["fn"], case["args"]
    try:
        if fn == "decimal":
            return arithmetic(*args)
        if fn == "parseRates":
            return rates[args[0]] if isinstance(rates[args[0]], dict) else plain(rates[args[0]])
        if fn == "parseKalshiSeries":
            return plain(parse_kalshi_series(json.loads(args[0], parse_float=Decimal)))
        options = {SNAKE.get(k, k): v for k, v in decode(case["opts"] or {}, rates).items()}
        if isinstance(options.get("rates"), dict):
            return options["rates"]
        result = FUNCTIONS[fn](*decode(args, rates), **options)
        return plain(result)
    except (ValueError, TypeError, AttributeError, ArithmeticError) as error:
        return failure(error)


def load(text: str) -> Any:
    """Parsed rates, or the error that parsing gives."""
    try:
        data = json.loads(text, parse_float=Decimal)
        if not isinstance(data, dict):
            raise pmfees.RatesError("expected a JSON object")
        return parse_rates(data, "<memory>")
    except ValueError as error:
        return {"error": "RatesError", "message": str(error)}


# --- cases --------------------------------------------------------------------------------------

BUNDLED = pmfees.load_rates(DATA / "prediction_market_fees.json")
SERIES: list[str] = list(json.loads(SERIES_TEXT)["series"])
PLATFORMS = ("kalshi", "polymarket-us", "polymarket")
PERIODS: list[Any] = [*BUNDLED.polymarket_global.schedule, *BUNDLED.polymarket_us.schedule]
# The dated changes, and the oldest time each platform has rates for.
EFFECTIVE: list[datetime] = sorted(
    t
    for t in [
        *(p.effective for p in PERIODS),
        BUNDLED.polymarket_global.rates_from,
        BUNDLED.polymarket_us.rates_from,
    ]
    if t is not None
)
CATEGORIES = sorted(
    {*BUNDLED.polymarket_global.rates}
    | {c for p in BUNDLED.polymarket_global.schedule for c in (*p.rates, *p.rate_labels.values())}
)
THETAS = sorted(
    {t.theta for t in BUNDLED.polymarket_us.tiers}
    | {t.theta for p in BUNDLED.polymarket_us.schedule for t in p.tiers}
)
ODD_NAMES = (
    "",
    " ",
    "constructor",
    "__proto__",
    "toString",
    "x" * 200,
    "x" * 201,
    "a'b",
    "a\"b'c",
    "a\nb\x00é\u200b\xa0",
)
ODD_NUMBERS: tuple[Any, ...] = (
    "0",
    "-0",
    "-1",
    "abc",
    "",
    "  ",
    ".",
    "1.",
    ".5",
    "+.5",
    "5e-1",
    "5E+0",
    "1e",
    "e5",
    "0x10",
    "1,000",
    "1 000",
    "1_000",
    "_1_",
    "1__0",
    "NaN",
    "-nan",
    "sNaN12",
    "Infinity",
    "-inf",
    "infinit",
    "\t\n 0.5 \x1c\x85",
    "\ufeff0.5",
    "0.5\u3000",
    "0e999999",
    "1e999999",
    "1e-999999999",
    "-1e999999",
    "1e1000000000000000000",
    "0." + "5" * 198,
    "0." + "5" * 199,
    "x" * 41 + "'",
    "a\nb",
    {"$": "nan"},
    {"$": "inf"},
    {"$": "-inf"},
    True,
    False,
    None,
    0,
    -1,
    1e-7,
    1.5e-5,
    {"$": "bigint", "value": "100"},
    {"$": "bigint", "value": "1" + "0" * 30},
)


def number(x: float) -> float | int:
    """JavaScript has one number type: a whole float is the integer."""
    return int(x) if math.isfinite(x) and x == int(x) else x


class Maker:
    def __init__(self, seed: int) -> None:
        self.r = random.Random(seed)
        self.noise = 1.0  # scales how often invalid input is made

    def rare(self, share: float = 0.04) -> bool:
        return self.r.random() < share * self.noise

    def digits(self, n: int) -> str:
        return "".join(self.r.choice("0123456789") for _ in range(n))

    def price(self) -> Any:
        r = self.r
        if self.rare():
            return r.choice(ODD_NUMBERS)
        if r.random() < 0.15:
            return self.noisy()
        kind = r.randrange(8)
        if kind == 0:
            return f"0.{r.randrange(1, 100):02d}"
        if kind == 1:
            return f"0.{r.randrange(1, 10000):04d}"
        if kind == 2:
            return r.choice(["0.0001", "0.0002", "0.00009999999", "0.9999", "0.99999999", "1", "1.0001"])
        if kind == 3:  # more digits than the 28 that decimal keeps
            return r.choice(["0.", "0.000", "0.999999999999999999999999999"]) + self.digits(
                r.randrange(20, 60)
            )
        if kind == 4:
            return number(round(r.random(), r.randrange(1, 17)))
        if kind == 5:
            return number(r.randrange(1, 100) / 100)
        if kind == 6:
            return f"{r.randrange(1, 10000)}e-4"
        return f"0.{r.randrange(1, 100):02d}5000"

    def noisy(self) -> float:
        """A float from price arithmetic, mostly a hair off the 0.0001 grid, sometimes further."""
        r = self.r
        cent = r.randrange(1, 99)
        kind = r.randrange(5)
        if kind == 0:
            return 1 - cent / 100
        if kind == 1:
            return cent / 100 + 0.01
        if kind == 2:
            return (cent / 100 + (cent + 1) / 100) / 2
        if kind == 3:
            return 1 - r.randrange(1, 10000) / 10000
        off = r.choice([1e-9, 9.99e-10, 1.001e-9, 1e-8, 1e-12])
        return r.choice([0, 1, cent / 100]) + r.choice([off, -off])

    def contracts(self, platform: str) -> Any:
        r = self.r
        if self.rare():
            return r.choice(ODD_NUMBERS)
        places = 6 if platform == "polymarket" else 2
        if self.rare(0.02):  # finer than the platform's step
            places += 1
        kind = r.randrange(8)
        if kind <= 1:
            return r.randrange(1, 1000)
        if kind == 2:
            return str(r.randrange(1, 10 ** r.randrange(1, 16)))
        if kind == 3:
            return f"{r.randrange(0, 1000)}.{self.digits(places)}"
        if kind == 4:
            step = "0." + "0" * (places - 1) + "1"
            return r.choice([step, "1e15", "999999999999999." + "9" * places, "1000000000000000.01", "1e3"])
        if kind == 5:
            return number(round(r.random() * 1000, r.randrange(0, 3)))
        if kind == 6:
            return f"{r.randrange(1, 10**15)}.{self.digits(places)}"
        return r.choice(["100", "100.00", "00100", " 7 ", "1.55", "1_000", "100." + "0" * 40])

    def at(self) -> Any:
        r = self.r
        if self.rare():
            return r.choice(
                [
                    "2026-11-21",
                    "2026-11-21T08:00",
                    "yesterday",
                    "",
                    "2026-13-01T00:00Z",
                    "2026-02-29T00:00Z",
                    "2028-02-29T00:00Z",
                    "2026-11-21T24:00Z",
                    "2026-11-21T08:60Z",
                    "2026-11-21T08:00:60Z",
                    "0000-01-01T00:00Z",
                    "9999-12-31T23:59:59-01:00",
                    "0001-01-01T00:00:00+01:00",
                    "0001-01-01T00:00Z",
                    "0999-06-01T00:00Z",
                    "0050-01-01T00:00Z",
                    "9999-12-31T23:59:59.999999Z",
                    "x" * 201,
                    "2026-11-21T08:00:00+24:00",
                    5,
                ]
            )
        if EFFECTIVE and r.random() < 0.7:
            step = r.choice([0, 1, -1, 999, -999, 1_000, -1_000, 1_000_000, -1_000_000, 3_600_000_000])
            when = r.choice(EFFECTIVE) + timedelta(microseconds=step)
        else:
            when = datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(
                seconds=r.randrange(0, 5 * 366 * 86400)
            )
        if self.rare(0.1):
            return {
                "$": "date",
                "ms": (when - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1),
            }
        offset = r.choice([0, 0, 330, -480, 840, -720, 1439])
        local = when.astimezone(timezone(timedelta(minutes=offset)))
        text = local.strftime(f"%Y-%m-%d{r.choice('TTTt ')}%H:%M")
        if local.second or local.microsecond or r.random() < 0.5:
            text += f":{local.second:02d}"
            if local.microsecond:
                text += f".{local.microsecond:06d}"
                if NEW_ISO and self.rare(0.2):
                    text += self.digits(3)  # past microseconds: cut off
        if offset == 0 and r.random() < 0.7:
            return text + r.choice("ZZz")
        sign, hours, minutes = "+" if offset >= 0 else "-", abs(offset) // 60, abs(offset) % 60
        colon = ":" if not NEW_ISO or r.random() < 0.8 else ""
        return f"{text}{sign}{hours:02d}{colon}{minutes:02d}"

    def name(self, names: list[str] | tuple[str, ...]) -> str:
        r = self.r
        value = r.choice(names)
        if self.rare():
            return r.choice(ODD_NAMES)
        if self.rare(0.15):
            return r.choice([value.upper(), value.lower(), f" {value} ", value.title()])
        if self.rare():
            return value[:-1]
        return value

    def platform(self) -> str:
        if self.rare():
            return self.name(["polymarket.com", "pm-us", "polymarket_us", "Polymarket-Global"])
        return self.r.choice(PLATFORMS)

    def ticker(self) -> str:
        r = self.r
        series = r.choice(SERIES)
        kind = r.randrange(10)
        if kind <= 4:
            return series
        if kind == 5:
            return series.lower()
        if kind == 6:
            return f"{series}-26NOV14NYYBOS-NYY"
        if kind == 7:
            return r.choice(["KXHIGHNY", "KXFOO-1", "KXMVE", "KXMVEZZZ-1", "kxmveq", "-", "KX-", "a-b-c-d"])
        if kind == 8:
            return self.name([series])
        return series + "X"

    def tier(self) -> Any:
        return self.r.choice(
            [
                1,
                2,
                3,
                4,
                "1",
                "4",
                "t2",
                "tier 3",
                "Tier4",
                "new",
                "New-Account",
                "new_account",
                "api",
                " API ",
                0,
                5,
                -1,
                "x",
                "",
                "t",
                "tt2",
                "1_0",
                "+2",
                " 2 ",
                2.5,
                True,
                "x" * 201,
            ]
        )

    def volume(self) -> Any:
        r = self.r
        if self.rare(0.15):
            return r.choice(ODD_NUMBERS)
        edge = r.choice([0, 10_000, 50_000, 250_000])
        return r.choice(
            [
                edge,
                str(edge),
                f"{edge}.00",
                number(edge + 0.01),
                number(edge - 0.01),
                edge + 1,
                edge - 1,
                "1e3",
                "1e15",
                "1000000000000000.01",
                r.randrange(0, 10**7),
            ]
        )

    def flag(self) -> Any:
        if self.rare(0.03):
            return self.r.choice(["false", "true", 0, 1, None, ""])
        return self.r.random() < 0.4

    def multiplier(self) -> Any:
        return self.r.choice([0, 1, 0.5, "0.50", "1.0", "0.5", "0e3", "1e0", "2", -1, "abc", 1, 1, 0.5])

    def options(self, platform: str) -> dict[str, Any]:
        """Mostly options that fit the platform, sometimes one that does not."""
        r = self.r
        key = platform.strip().lower()
        o: dict[str, Any] = {}
        if r.random() < 0.6:
            o["side"] = (
                r.choice(["buy", "sell", "sell", "sell"]) if not self.rare() else r.choice(["BUY", "", None])
            )
        if r.random() < 0.4:
            o["maker"] = self.flag()
        if "kalshi" in key:
            kind = r.randrange(5)
            if kind == 1:
                o["multiplier"] = self.multiplier()
            if kind >= 3:
                o["series"] = self.ticker()
            if kind == 2 and self.rare(0.3):
                o["series"] = {
                    "$": "series",
                    "ticker": r.choice(["KXTEST", "KXMVEQ"]),
                    "feeType": "quadratic",
                    "multiplier": r.choice(["1", "0.5", "0.50", "3"]),
                    "makerShare": r.choice(["0", "0.25", "0.5"]),
                    "listed": r.random() < 0.5,
                }
        elif "us" in key:
            kind = r.randrange(4)
            if kind == 1:
                o["tier"] = self.tier()
            if kind == 2:
                o["volume30d"] = self.volume()
            o["at"] = self.at()
        else:
            if not self.rare():
                o["category"] = self.name(CATEGORIES)
            o["at"] = self.at()
        if self.rare(0.03):
            o.update(
                r.choice(
                    [
                        {"tier": 1},
                        {"category": "Sports"},
                        {"multiplier": 1},
                        {"series": "KXMLBGAME"},
                        {"volume30d": 5},
                        {"at": "2026-11-21T00:00Z"},
                    ]
                )
            )
        return o

    def fill(self, platform: str, shared_at: Any) -> Any:
        r = self.r
        price, contracts = self.price(), self.contracts(platform)
        if self.rare(0.02):
            return r.choice([[price], [price, contracts, 1], {"price": price}, "ab", 5, None, {}])
        if r.random() < 0.6:
            return [price, contracts]
        item: dict[str, Any] = {"price": price, "contracts": contracts}
        if r.random() < 0.5:
            item["maker"] = self.flag()
        if r.random() < 0.4 and (platform != "kalshi" or self.rare()):
            item["at"] = shared_at if r.random() < 0.7 else self.at()
        return item


def case(fn: str, *args: Any, **opts: Any) -> Case:
    return {"fn": fn, "args": list(args), "opts": opts}


def random_cases(seed: int, count: int) -> list[Case]:
    m = Maker(seed)
    r = m.r
    cases: list[Case] = []
    for _ in range(count):
        kind = r.random()
        platform = m.platform()
        key = platform.strip().lower()
        known = "polymarket-us" if "us" in key else "kalshi" if "kalshi" in key else "polymarket"
        if kind < 0.65:
            cases.append(case("fee", platform, m.price(), m.contracts(known), **m.options(platform)))
        elif kind < 0.82:
            o = m.options(platform)
            if r.random() < 0.4:
                o["sameOrder"] = m.flag()
            shared = o.get("at", "2026-12-01T00:00Z")
            m.noise = 0.1  # one bad fill out of several spoils the whole order
            # Repeated fills make the accumulator and the cap work.
            if r.random() < 0.3:
                items = [m.fill(known, shared)] * r.randrange(2, 30)
            else:
                items = [m.fill(known, shared) for _ in range(r.randrange(0, 8))]
            m.noise = 1.0
            cases.append(case("fillFees", platform, items, **o))
        elif kind < 0.87:
            o = m.options(platform)
            if r.random() < 0.6:
                o["tick"] = r.choice(
                    [
                        0.1 - 0.09,
                        1 - 0.99,
                        0.0001 + 1e-12,
                        0.00015,
                        "0.01",
                        "0.001",
                        0.005,
                        "0.05",
                        "0.5",
                        "0.0001",
                        "0.99",
                        "1",
                        "0",
                        "x",
                        None,
                    ]
                )
            price = m.price() if r.random() < 0.2 else f"0.{r.randrange(1, 100):02d}"
            cases.append(case("breakEven", platform, price, m.contracts(known), **o))
        elif kind < 0.91:
            items = [m.fill("polymarket", None) for _ in range(r.randrange(0, 6))]
            cases.append(case("weightedVolume", items))
        elif kind < 0.99:
            role = r.choice(["maker", "taker", "maker", "taker", "Maker", ""])
            edge = r.choice([0, 200_000, 1_000_000, 4_000_000, 10_000_000, 75_000_000])
            volume = m.volume() if m.rare(0.2) else r.choice([edge, edge + 1, edge - 1, f"{edge}.0000001"])
            o = {"at": m.at() if r.random() < 0.4 else "2026-12-01T00:00Z"} if r.random() < 0.8 else {}
            if r.random() < 0.4:
                cases.append(case("polymarketRebateTier", role, volume, **o))
                continue
            by_volume = r.random() < 0.5
            if by_volume or m.rare(0.05):
                o["weightedVolume30d"] = volume
            if not by_volume or m.rare(0.05):
                names = (
                    ["None", "Tier 1", "Tier 2", "tier3", "Tier4"]
                    if role == "maker"
                    else ["None", "Gold", "onyx"]
                )
                o["tier"] = m.name([*names, "Platinum", "Diamond", "Obsidian"] if role == "taker" else names)
            if r.random() < 0.5:
                o["category"] = m.name(["Combos", "Geopolitics", "Sports", "Combo", "Other / General"])
            fees = (
                m.volume() if r.random() < 0.3 else f"{r.randrange(0, 10**9)}.{m.digits(r.randrange(0, 40))}"
            )
            cases.append(case("polymarketRebate", role, fees, **o))
        elif kind < 0.995:
            cases.append(case("platformKey", m.name([*PLATFORMS, "polymarket.com", "pm-us"])))
        else:
            cases.append(case("kalshiSeries", m.ticker()))
    return cases


def ties(seed: int, per_group: int) -> list[Case]:
    """Orders whose exact fee lies on a rounding boundary, and one step of price from it."""
    r = random.Random(seed)
    cases: list[Case] = []
    cents = [Decimal(p) / 100 for p in range(1, 100)]
    for theta in THETAS:
        found = [
            (p, c)
            for p in cents
            for c in range(1, 401)
            if (theta * c * p * (1 - p) * 100) % 1 == Decimal("0.5")
        ]
        for p, c in r.sample(found, min(per_group, len(found))):
            for at in ("2026-11-26T02:44Z", "2026-11-26T02:45Z"):
                for o in ({"tier": 1}, {"tier": 2}, {"tier": 3}, {"tier": 4}, {"tier": "api"}):
                    cases.append(case("fee", "polymarket-us", str(p), c, at=at, **o))
    step = Decimal("0.000001")
    for category, rate in (("Sports", Decimal("0.05")), ("Crypto", Decimal("0.01"))):
        # Contracts for which rate × C × p × (1 − p) ends in exactly half of the 5th decimal.
        halves = [
            (q, n)
            for q in cents
            for k in range(1, 400)
            if (n := Decimal(2 * k + 1) / 200_000 / (rate * q * (1 - q))) == n.quantize(step)
        ]
        for q, n in r.sample(halves, min(per_group, len(halves))):
            for count in (n - step, n, n + step):
                at = "2026-11-21T00:00Z"
                cases.append(case("fee", "polymarket", str(q), str(count), category=category, at=at))
    # Kalshi: fee + position cost exactly on a centicent, and next to it.
    for _ in range(per_group * 10):
        price = Decimal(r.randrange(1, 100)) / 100
        size = Decimal(r.choice([100, 200, 400, 1000, 2000, 10000])) * r.randrange(1, 50)
        for side in ("buy", "sell"):
            for extra in (Decimal("-0.01"), Decimal(0), Decimal("0.01")):
                cases.append(case("fee", "kalshi", str(price), str(size + extra), side=side))
    return cases


def chosen_cases() -> list[Case]:
    """Every series, category and tier, both sides of every dated change, and every kind of odd input."""
    cases: list[Case] = []
    for price in ("0.1234", "0.12340000", "0.12345", "1234e-4", "12345e-5", "0." + "1" * 40):
        cases.append(case("fee", "kalshi", price, 100))
        cases.append(case("fee", "polymarket-us", price, 100, at="2026-12-01T00:00Z"))
    for cent in range(1, 100):
        for x in (1 - cent / 100, cent / 100 + 0.01, (cent / 100 + (cent + 1) / 100) / 2):
            cases.append(case("fee", "kalshi", x, 200))
            cases.append(case("fee", "polymarket-us", x, 200, at="2026-12-01T00:00Z"))
            cases.append(case("fee", "polymarket", x, 1, category="Sports", at="2026-12-01T00:00Z"))
            cases.append(case("weightedVolume", [[x, 1000]]))
    for step in (0.1 - 0.09, 1 - 0.99, 0.0001, 1e-12, 0.9999999999999999):
        cases.append(case("breakEven", "kalshi", 1 - 0.93, 100, tick=step))
    for tick in ("0.0001", "0.00010", "0.00015", "0.012345"):
        cases.append(case("breakEven", "kalshi", "0.5", 100, tick=tick))
    for category in ("Combo", "Combos", "combos", "nonsense", "", "Politics (elections)", "Other / General"):
        for role in ("maker", "taker"):
            o = {"category": category, "tier": "None", "at": "2026-12-01T00:00Z"}
            cases.append(case("polymarketRebate", role, "100", **o))
    for ticker in SERIES:
        cases.append(case("kalshiSeries", ticker))
        for maker in (False, True):
            for side in ("buy", "sell"):
                cases.append(case("fee", "kalshi", "0.37", "13.57", series=ticker, maker=maker, side=side))
        cases.append(case("fillFees", "kalshi", [["0.33", 1]] * 5, series=f"{ticker}-X", maker=True))
    moments: list[Any] = []
    for when in EFFECTIVE:
        for step in (-1_000_000, -1000, -1, 0, 1, 1000):
            moments.append((when + timedelta(microseconds=step)).isoformat())
    for at in moments:
        for maker in (False, True):
            for category in CATEGORIES:
                cases.append(
                    case("fee", "polymarket", "0.43", "1234.567891", category=category, at=at, maker=maker)
                )
            for tier in (None, 1, 2, 3, 4, "new", "api"):
                cases.append(case("fee", "polymarket-us", "0.43", "1234.56", tier=tier, at=at, maker=maker))
        for role in ("maker", "taker"):
            cases.append(case("polymarketRebateTier", role, 1_000_000, at=at))
            cases.append(case("polymarketRebate", role, "100", tier="None", at=at))
    for odd in ODD_NUMBERS:
        for platform in ("kalshi", "polymarket"):
            extra = {"category": "Sports"} if platform == "polymarket" else {}
            cases.append(case("fee", platform, odd, 10, **extra))
            cases.append(case("fee", platform, "0.5", odd, **extra))
        cases.append(case("fee", "kalshi", "0.5", 10, multiplier=odd))
        cases.append(case("fee", "polymarket-us", "0.5", 10, volume30d=odd, at="2026-12-01T00:00Z"))
        cases.append(case("breakEven", "kalshi", "0.5", 10, tick=odd))
        cases.append(case("fillFees", "kalshi", [[odd, 1]]))
        cases.append(case("fillFees", "kalshi", [["0.5", odd]]))
        cases.append(case("weightedVolume", [["0.5", odd]]))
        cases.append(case("polymarketRebate", "maker", odd, tier="Tier 4", at="2026-12-01T00:00Z"))
        cases.append(case("polymarketRebateTier", "taker", odd, at="2026-12-01T00:00Z"))
    for odd_name in ODD_NAMES:
        cases.append(case("platformKey", odd_name))
        cases.append(case("kalshiSeries", odd_name))
        cases.append(case("fee", "polymarket", "0.5", 1, category=odd_name, at="2026-12-01T00:00Z"))
        cases.append(case("fee", "polymarket-us", "0.5", 1, tier=odd_name, at="2026-12-01T00:00Z"))
        cases.append(case("fee", "polymarket-us", "0.5", 1, at=odd_name))
        cases.append(case("fee", "kalshi", "0.5", 1, side=odd_name))
        cases.append(case("polymarketRebate", "maker", 1, tier=odd_name, at="2026-12-01T00:00Z"))
    for platform in PLATFORMS:
        cases.append(case("fillFees", platform, []))
        cases.append(case("fillFees", platform, "ab"))
        cases.append(case("breakEven", platform, "0.5", 100, category=None))
    # Selling at a price off the tick grid walks below the smallest price.
    cases.append(case("breakEven", "kalshi", "0.01005", "0.01", side="sell"))
    cases.append(case("breakEven", "kalshi", "0.99995", "0.01"))
    return cases


def decimal_cases(seed: int, count: int) -> list[Case]:
    """The arithmetic on its own, far outside the ranges the fees use."""
    m = Maker(seed)
    r = m.r

    def operand() -> str:
        digits = m.digits(r.choice([1, 2, 5, 14, 27, 28, 29, 30, 57]))
        if m.rare(0.1):
            digits = r.choice(["0", "1", "5", "9" * 28, "9" * 29, "1" + "0" * 27 + "5", "25", "125"])
        exp = r.choice([0, 1, -1, -2, -6, -7, -28, -60, 5, 40, r.randrange(-200, 200)])
        if m.rare(0.05):
            exp = r.choice([-1_000_030, -1_000_026, -999_999, -500_000])
        return f"{r.choice(['', '', '-'])}{digits}e{exp}"

    cases: list[Case] = []
    for _ in range(count):
        op = r.choice(["add", "sub", "mul", "div", "cmp", "str", "quantize"])
        a, b = operand(), operand()
        if op == "div" and Decimal(b) == 0:
            continue
        if op == "quantize":
            mode = r.choice(["up", "down", "ceiling", "floor", "half_up", "half_even"])
            cases.append(case("decimal", op, a, r.choice([0, -2, -4, -5, -6, -20, 3]), mode))
        elif op == "str":
            cases.append(case("decimal", op, a))
        else:
            # A near or equal second operand makes cancellation and ties.
            if m.rare(0.2):
                b = r.choice([a, a.lstrip("-"), "-" + a.lstrip("-")])
            if op == "div" and Decimal(b) == 0:
                continue
            cases.append(case("decimal", op, a, b))
    return cases


def rate_files(seed: int) -> tuple[list[str], list[Case]]:
    """Other rate files: other rounding rules and periods, and broken files."""
    texts: list[str] = [RATES_TEXT]

    def variant(change: Callable[[Any], None]) -> None:
        data = json.loads(RATES_TEXT)
        change(data)
        texts.append(json.dumps(data))

    def rounding(platform: str, mode: str, decimals: Any, basis: str | None) -> Callable[[Any], None]:
        return lambda d: d[platform]["rounding"].update(mode=mode, decimals=decimals, basis=basis)

    for mode in ("up", "half_even", "half_up"):
        for decimals in (0, 2, 5, 6):
            for basis in (None, "fee_plus_position_cost"):
                variant(rounding("kalshi", mode, decimals, basis))
        variant(rounding("polymarket_us", mode, 3, "fee_plus_position_cost"))
        variant(rounding("polymarket_global", mode, 2, None))

    def future(d: Any) -> None:
        # After whatever the file already schedules, so the variant stays valid when rates are added.
        later = max(EFFECTIVE) + timedelta(days=90)
        d["polymarket_us"]["schedule"].append(
            {
                "effective": later.astimezone(timezone(timedelta(hours=2))).isoformat(),
                "source_url": "https://example.com/us",
                "taker_tiers_30d_volume_usd": [{"below": 5, "theta": 0.2}, {"below": None, "theta": 0}],
            }
        )
        d["polymarket_global"]["schedule"].append(
            {
                "effective": later.isoformat(),
                "source_url": "https://example.com/g",
                "rates": {"Sports": 1},
            }
        )

    variant(future)

    def undated(d: Any) -> None:
        del d["polymarket_us"]["schedule"], d["polymarket_global"]["schedule"]

    variant(undated)
    variant(
        lambda d: d["kalshi"].update(multipliers=[2, 1.0, 0.25, 0], taker_rate=1e-30, maker_rate=123456789)
    )
    variant(lambda d: d["kalshi"].update(taker_rate=10**20))
    variant(lambda d: d["polymarket_us"].update(new_accounts="Θ=0.5, then 0.7", as_of=""))
    # The same numbers written differently: the text of a coefficient shows in the result.
    texts.append(
        RATES_TEXT.replace("0.07,", "0.0700,")
        .replace("0.095\n", "9.5e-2\n")
        .replace("10000\n", "1E4\n")
        .replace("0.0\n", "0.000\n")
    )
    texts.append(RATES_TEXT.replace('"Geopolitics": 0.0', '"Geopolitics": -0'))
    usable = len(texts)

    broken: list[Callable[[Any], None]] = [
        lambda d: d.pop("kalshi"),
        lambda d: d.pop("as_of"),
        lambda d: d["kalshi"].pop("taker_rate"),
        lambda d: d["kalshi"].update(taker_rate="0.07"),
        lambda d: d["kalshi"].update(taker_rate=True),
        lambda d: d["kalshi"].update(taker_rate=-0.07),
        lambda d: d["kalshi"].update(multipliers=1),
        lambda d: d["kalshi"]["rounding"].update(mode="down"),
        lambda d: d["kalshi"]["rounding"].update(mode="constructor"),
        lambda d: d["kalshi"]["rounding"].update(decimals=2.5),
        lambda d: d["kalshi"]["rounding"].update(decimals=-1),
        lambda d: d["kalshi"]["rounding"].update(basis="fee"),
        lambda d: d["polymarket_us"].update(taker_tiers_30d_volume_usd=[]),
        lambda d: d["polymarket_us"].update(taker_tiers_30d_volume_usd=[{"below": 1, "theta": 0.1}]),
        lambda d: d["polymarket_us"]["taker_tiers_30d_volume_usd"].reverse(),
        lambda d: d["polymarket_us"].update(new_accounts="no number here"),
        lambda d: d["polymarket_us"].update(new_accounts="Θ = Infinity"),
        lambda d: d["polymarket_us"]["schedule"][0].update(effective="2026-11-26T02:45:00"),
        lambda d: d["polymarket_us"]["schedule"][0].update(effective="soon"),
        lambda d: d["polymarket_us"]["schedule"][0].update(effective="2026-11-26T02:45:00z"),
        lambda d: d["polymarket_us"]["schedule"].append(d["polymarket_us"]["schedule"][0]),
        lambda d: d["polymarket_global"].update(rates=["Crypto"]),
        lambda d: d["polymarket_global"].update(notes=5),
        lambda d: d["polymarket_global"]["schedule"][0]["taker_rebate_tiers_30d_weighted_volume_usd"].pop(),
        lambda d: d["polymarket_global"]["schedule"][0][
            "maker_rebate_tiers_30d_weighted_volume_usd"
        ].reverse(),
    ]
    for change in broken:
        variant(change)
    texts += ["", "[]", "1", "{", '{"as_of": NaN}', RATES_TEXT.replace("0.07,", "07,", 1)]

    cases = [case("parseRates") for _ in texts]
    for index, c in enumerate(cases):
        c["args"], c["opts"] = [index], None
    r = random.Random(seed)
    for index in range(1, usable):
        for c in random_cases(r.randrange(10**9), 150):
            if c["fn"] not in ("platformKey", "kalshiSeries", "weightedVolume"):
                c["opts"]["rates"] = {"$": "rates", "index": index}
                cases.append(c)
    series: list[Callable[[Any], None]] = [
        lambda d: None,
        lambda d: d.update(series_total="16_442"),
        lambda d: d.update(series_total="abc"),
        lambda d: d["default"].update(fee_type="flat"),
        lambda d: d["default"].update(multiplier=" 0.5 "),
        lambda d: next(iter(d["series"].values())).update(multiplier=-1),
        lambda d: next(iter(d["series"].values())).update(fee_type="flat"),
        lambda d: d.pop("series"),
    ]
    for change in series:
        data = json.loads(SERIES_TEXT)
        change(data)
        cases.append({"fn": "parseKalshiSeries", "args": [json.dumps(data)], "opts": None})
    return texts, cases


def build_cases(seed: int, count: int) -> tuple[list[str], list[Case]]:
    texts, file_cases = rate_files(seed)
    cases = [*chosen_cases(), *ties(seed, max(5, count // 400)), *file_cases]
    return texts, [*cases, *random_cases(seed, count), *decimal_cases(seed, count // 2)]


# --- compare ------------------------------------------------------------------------------------


def mask_now(case_: Case, result: Any) -> None:
    """Without `at` both sides use the current time, which differs."""
    if isinstance(result, dict):
        for item in (result, *result.get("fills", [])):
            for name in ("orderTime", "fillTime"):
                if name in item.get("details", {}):
                    given = case_["opts"].get("at") is not None or (
                        case_["fn"] == "fillFees"
                        and any(isinstance(f, dict) and f.get("at") for f in case_["args"][1])
                    )
                    if not given:
                        item["details"][name] = "now"


def same(case_: Case, python: Any, js: Any) -> bool:
    mask_now(case_, python)
    mask_now(case_, js)
    if python == js:
        return True
    if not (isinstance(python, dict) and isinstance(js, dict) and "error" in python):
        return False
    # A rate file error must be a RatesError in both; its details quote each language's own errors.
    if python["error"] == "RatesError":
        return bool(js.get("error") == "RatesError")
    # Errors that Python raises by itself (len() of a number, a number too large to round) are worded
    # differently; the class must still match.
    internal = python["error"] == "TypeError" and "must be" not in python["message"]
    internal = internal or "decimal." in python["message"]
    return bool(internal and js.get("error") == python["error"])


def compare(seed: int, count: int, node: str = "node") -> tuple[Counter[str], list[str]]:
    """(cases per function and outcome, mismatches)."""
    texts, cases = build_cases(seed, count)
    payload = json.dumps({"rates": texts, "cases": cases}, allow_nan=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PMFEES_")}
    out = subprocess.run(
        [node, str(RUNNER)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    if out.returncode:
        raise RuntimeError(f"the JavaScript runner failed:\n{out.stderr[-4000:]}")
    results = json.loads(out.stdout)
    assert len(results) == len(cases)
    rates = [load(t) for t in texts]
    seen: Counter[str] = Counter()
    mismatches: list[str] = []
    for c, js in zip(cases, results, strict=True):
        python = run_python(c, rates)
        error = isinstance(python, dict) and "error" in python
        seen[f"{c['fn']} {'error' if error else 'result'}"] += 1
        if not same(c, python, js):
            mismatches.append(f"{json.dumps(c)[:600]}\n  python: {python!s:.900}\n  js:     {js!s:.900}")
    return seen, mismatches


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--count", type=int, default=20_000, help="number of random cases")
    args = p.parse_args()
    for name in [k for k in os.environ if k.startswith("PMFEES_")]:
        del os.environ[name]
    node = shutil.which("node")
    if node is None:
        print("node is not on PATH")
        return 1
    seen, mismatches = compare(args.seed, args.count, node)
    for key, n in sorted(seen.items()):
        print(f"{n:>8}  {key}")
    total = sum(seen.values())
    arithmetic_only = sum(n for key, n in seen.items() if key.startswith("decimal"))
    public = total - arithmetic_only
    print(f"{total} cases ({public} of the public API), {len(mismatches)} differ, seed {args.seed}")
    for text in mismatches[:15]:
        print(text)
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
