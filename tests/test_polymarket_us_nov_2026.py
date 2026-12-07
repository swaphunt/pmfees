"""Polymarket US taker tiers effective 2026-11-25 09:45 PM ET (2026-11-26 02:45 UTC).

Source: https://docs.polymarket.us/fees ("Effective exchange-wide from 09:45 PM ET, Wednesday,
November 25, 2026"): app and web takers 0.11 / 0.10 / 0.09 / 0.0695 by trailing 30-day taker
volume (below $10,000 / $50,000 / $250,000 / the rest), API takers a flat 0.0695.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from importlib import resources
from typing import Any
from unittest import mock

from pmfees import break_even, fee, fill_fees, load_rates
from pmfees.cli import main
from pmfees.rates import RatesError, parse_rates

EFFECTIVE = datetime(2026, 11, 26, 2, 45, tzinfo=timezone.utc)
BEFORE = EFFECTIVE - timedelta(seconds=1)
AFTER = EFFECTIVE
RATES = load_rates()

# The taker tier table from the source, row by row: (below, theta).
NEW_TIERS = [(D(10000), D("0.11")), (D(50000), D("0.10")), (D(250000), D("0.09")), (None, D("0.0695"))]


def bundled() -> dict[str, Any]:
    text = resources.files("pmfees").joinpath("data/prediction_market_fees.json").read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text, parse_float=D)
    return data


def us_fee(**kw: object) -> D:
    return fee("polymarket-us", "0.50", 100, rates=RATES, **kw).coefficient  # type: ignore[arg-type]


class UsScheduleTest(unittest.TestCase):
    def test_new_tiers_match_the_source(self) -> None:
        period = RATES.polymarket_us.period_at(AFTER)
        self.assertEqual(period.effective, EFFECTIVE)
        self.assertEqual([(t.below, t.theta) for t in period.tiers], NEW_TIERS)
        self.assertEqual(period.api_theta, D("0.0695"))
        self.assertEqual(period.new_account_theta, D("0.0695"))
        self.assertEqual(period.source_url, "https://docs.polymarket.us/fees")
        # as_of is the date the source was last checked and moves with each rates update,
        # so it is not pinned here; it can never predate the period it describes.
        self.assertRegex(period.as_of, r"^\d{4}-\d{2}-\d{2}$")
        self.assertGreaterEqual(period.as_of, f"{EFFECTIVE:%Y-%m-%d}")

    def test_effective_time_is_945_pm_eastern(self) -> None:
        # 09:45 PM EST (UTC−5) on 2026-11-25 is 02:45 UTC on 2026-11-26.
        self.assertEqual(us_fee(at="2026-11-25T21:45:00-05:00"), D("0.11"))
        self.assertEqual(us_fee(at="2026-11-25T21:44:59-05:00"), D("0.095"))
        self.assertEqual(us_fee(at="2026-11-26T02:45:00Z"), D("0.11"))

    def test_order_time_picks_the_tiers(self) -> None:
        old = fee("polymarket-us", "0.50", 100, at=BEFORE, rates=RATES)
        new = fee("polymarket-us", "0.50", 100, at=AFTER, rates=RATES)
        # Tier 1 (the default): 0.095 × 100 × 0.25 = 2.375 -> 2.38; 0.11 × 25 = 2.75.
        self.assertEqual((old.coefficient, old.fee), (D("0.095"), D("2.38")))
        self.assertEqual((new.coefficient, new.fee), (D("0.11"), D("2.75")))
        self.assertEqual(old.details["rate_period"], "before 2026-11-26 02:45 UTC")
        self.assertEqual(new.details["rate_period"], "from 2026-11-26 02:45 UTC")
        self.assertEqual(new.details["order_time"], "2026-11-26T02:45:00Z")
        # Each result carries the as_of of the period it was priced with, as the rates file has it.
        self.assertEqual(old.rates_as_of, RATES.polymarket_us.period_at(BEFORE).as_of)
        self.assertEqual(new.rates_as_of, RATES.polymarket_us.period_at(AFTER).as_of)
        self.assertGreaterEqual(new.rates_as_of, f"{EFFECTIVE:%Y-%m-%d}")

    def test_tiers_by_number(self) -> None:
        for number, (_below, theta) in enumerate(NEW_TIERS, start=1):
            with self.subTest(tier=number):
                self.assertEqual(us_fee(tier=number, at=AFTER), theta)
        self.assertEqual(us_fee(tier="new", at=AFTER), D("0.0695"))

    def test_volume_picks_the_tier(self) -> None:
        cases = [
            (0, "0.11"),
            ("9999.99", "0.11"),
            (10000, "0.10"),  # "$10,000 to less than $50,000"
            (49999, "0.10"),
            (50000, "0.09"),
            (249999, "0.09"),
            (250000, "0.0695"),  # "$250,000 or more"
            (10_000_000, "0.0695"),
        ]
        for vol, theta in cases:
            with self.subTest(volume=vol):
                self.assertEqual(us_fee(volume_30d=vol, at=AFTER), D(theta))

    def test_api_is_flat(self) -> None:
        r = fee("polymarket-us", "0.50", 100, tier="api", at=AFTER, rates=RATES)
        # 0.0695 × 100 × 0.25 = 1.7375 -> 1.74, the source's "Max (100-lot at p = $0.50)".
        self.assertEqual((r.coefficient, r.fee), (D("0.0695"), D("1.74")))
        self.assertEqual(r.details["tier"], "API (flat, any volume)")
        self.assertEqual(us_fee(tier="API", at=AFTER), D("0.0695"))
        with self.assertRaisesRegex(ValueError, "either tier or volume_30d"):
            us_fee(tier="api", volume_30d=5000, at=AFTER)

    def test_api_needs_a_period_with_an_api_rate(self) -> None:
        with self.assertRaisesRegex(
            ValueError, "no separate Polymarket US API rate for orders before 2026-11-26"
        ):
            us_fee(tier="api", at=BEFORE)
        with self.assertRaisesRegex(ValueError, "use one of: 1, 2, 3, 4, new$"):
            us_fee(tier=5, at=BEFORE)
        with self.assertRaisesRegex(ValueError, "use one of: 1, 2, 3, 4, new, api$"):
            us_fee(tier=5, at=AFTER)

    def test_makers_pay_nothing(self) -> None:
        self.assertEqual(fee("polymarket-us", "0.50", 100, maker=True, at=AFTER, rates=RATES).fee, 0)

    def test_default_time_is_now(self) -> None:
        with mock.patch("pmfees.core._now", return_value=BEFORE):
            self.assertEqual(us_fee(), D("0.095"))
        with mock.patch("pmfees.core._now", return_value=AFTER + timedelta(days=5)):
            self.assertEqual(us_fee(), D("0.11"))

    def test_fills_on_both_sides_of_the_change(self) -> None:
        # Different order times are different orders (the coefficient is set at order insertion).
        fills = [
            {"price": "0.5", "contracts": 100, "at": BEFORE},
            {"price": "0.5", "contracts": 100, "at": AFTER},
        ]
        f = fill_fees("polymarket-us", fills, same_order=False, rates=RATES)
        self.assertEqual(f.fees, (D("2.38"), D("2.75")))
        with self.assertRaisesRegex(ValueError, "share one order time.*same_order=False"):
            fill_fees("polymarket-us", fills, rates=RATES)
        g = fill_fees("polymarket-us", [("0.5", 100)] * 2, tier="api", at=AFTER, rates=RATES)
        self.assertEqual(g.fee, D("3.48"))

    def test_break_even_uses_one_period_for_both_orders(self) -> None:
        b = break_even("polymarket-us", "0.40", 500, tier=4, at=AFTER, rates=RATES)
        e = fee("polymarket-us", "0.40", 500, tier=4, at=AFTER, rates=RATES)
        self.assertEqual(b.entry_fee, e.fee)
        self.assertIsNotNone(b.exit_price)

    def test_at_still_rejected_on_kalshi(self) -> None:
        with self.assertRaisesRegex(ValueError, "at only applies to polymarket and polymarket-us"):
            fee("kalshi", "0.5", 1, at=AFTER, rates=RATES)
        with self.assertRaisesRegex(ValueError, "fill 0: at only applies"):
            fill_fees("kalshi", [{"price": "0.5", "contracts": 1, "at": AFTER}], rates=RATES)


class UsScheduleFileTest(unittest.TestCase):
    def test_a_period_without_new_accounts_keeps_the_earlier_rule(self) -> None:
        data = bundled()
        self.assertNotIn("new_accounts", data["polymarket_us"]["schedule"][0])
        period = parse_rates(data).polymarket_us.schedule[0]
        self.assertEqual(period.new_account_note, data["polymarket_us"]["new_accounts"])

    def test_a_period_can_set_its_own_new_account_rate(self) -> None:
        data = bundled()
        data["polymarket_us"]["schedule"][0]["new_accounts"] = "Θ = 0.05 for the first 7 days"
        rates = parse_rates(data)
        self.assertEqual(
            fee("polymarket-us", "0.5", 100, tier="new", at=AFTER, rates=rates).coefficient, D("0.05")
        )

    def test_a_period_without_api_rate(self) -> None:
        data = bundled()
        del data["polymarket_us"]["schedule"][0]["api_taker_theta"]
        rates = parse_rates(data)
        self.assertIsNone(rates.polymarket_us.schedule[0].api_theta)
        with self.assertRaisesRegex(ValueError, "no separate Polymarket US API rate for orders$"):
            fee("polymarket-us", "0.5", 100, tier="api", at=AFTER, rates=rates)

    def test_bad_schedules_are_rejected(self) -> None:
        base = bundled()

        def broken(change: object) -> dict[str, Any]:
            data = copy.deepcopy(base)
            change(data["polymarket_us"]["schedule"])  # type: ignore[operator]
            return data

        def unordered(s: list[Any]) -> None:
            s.append(dict(s[0], effective="2026-11-20T00:00:00Z"))

        def naive(s: list[Any]) -> None:
            s[0]["effective"] = "2026-11-26T02:45:00"

        def open_ended(s: list[Any]) -> None:
            s[0]["taker_tiers_30d_volume_usd"][-1]["below"] = 1_000_000

        def tiers_out_of_order(s: list[Any]) -> None:
            s[0]["taker_tiers_30d_volume_usd"][1]["below"] = 5000

        def no_tiers(s: list[Any]) -> None:
            del s[0]["taker_tiers_30d_volume_usd"]

        for change, message in (
            (unordered, "ordered by effective time"),
            (naive, "needs a timezone"),
            (open_ended, "last tier must have below = null"),
            (tiers_out_of_order, "ordered by volume"),
            (no_tiers, "missing field 'taker_tiers_30d_volume_usd'"),
        ):
            with self.subTest(change=change.__name__), self.assertRaisesRegex(RatesError, message):
                parse_rates(broken(change))


class UsCliTest(unittest.TestCase):
    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_at_and_api_tier(self) -> None:
        code, out, _ = self.run_cli(
            "polymarket-us",
            "--price",
            "0.50",
            "--contracts",
            "100",
            "--tier",
            "api",
            "--at",
            "2026-11-26T02:45Z",
        )
        self.assertEqual(code, 0)
        self.assertIn("Polymarket US taker fee: $1.74 (3.48% of trade value at 50¢)", out)
        self.assertIn("rate period: from 2026-11-26 02:45 UTC", out)

    def test_api_before_the_change_is_an_error(self) -> None:
        code, _, err = self.run_cli(
            "polymarket-us",
            "--price",
            "0.50",
            "--contracts",
            "100",
            "--tier",
            "api",
            "--at",
            "2026-11-26T02:44Z",
        )
        self.assertEqual(code, 2)
        self.assertIn("no separate Polymarket US API rate", err)

    def test_rates_lists_the_new_period(self) -> None:
        code, out, _ = self.run_cli("rates")
        self.assertEqual(code, 0)
        self.assertIn("Polymarket US from 2026-11-26 02:45 UTC (https://docs.polymarket.us/fees)", out)
        self.assertIn("  API: Θ 0.0695 (any volume)", out)


if __name__ == "__main__":
    unittest.main()
