"""Times before the rates we have, rebate categories, Kalshi price precision and the series check."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

from pmfees import (
    break_even,
    fee,
    fill_fees,
    load_rates,
    polymarket_rebate,
    polymarket_rebate_tier,
    weighted_volume,
)
from pmfees.cli import main
from pmfees.rates import RatesError, parse_rates

ROOT = Path(__file__).resolve().parents[1]
US_FIRST = "2026-11-14 05:00 UTC"  # "effective": "2026-11-14 00:00 ET" in the rates file
PM_FIRST = "2026-11-08 00:00 UTC"  # "as_of" of the rates before 2026-11-20 23:59 UTC
OLD = "2025-12-25T12:00:00Z"


def data() -> dict[str, Any]:
    path = ROOT / "src" / "pmfees" / "data" / "prediction_market_fees.json"
    out: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    return out


class TooOldTest(unittest.TestCase):
    def assert_too_old(self, first: str, call: Any) -> None:
        with self.assertRaises(ValueError) as caught:
            call()
        self.assertIn(first, str(caught.exception))

    def test_polymarket_us(self) -> None:
        opts: Any = {"at": OLD}
        self.assert_too_old(US_FIRST, lambda: fee("polymarket-us", "0.5", 100, **opts))
        self.assert_too_old(US_FIRST, lambda: fee("polymarket-us", "0.5", 100, maker=True, **opts))
        self.assert_too_old(US_FIRST, lambda: break_even("polymarket-us", "0.5", 100, **opts))
        self.assert_too_old(US_FIRST, lambda: fill_fees("polymarket-us", [("0.5", 1)], **opts))
        fill = {"price": "0.5", "contracts": 1, "at": OLD}
        self.assert_too_old(US_FIRST, lambda: fill_fees("polymarket-us", [fill]))

    def test_polymarket_com(self) -> None:
        opts: Any = {"category": "Politics", "at": "2024-01-01T00:00:00Z"}
        self.assert_too_old(PM_FIRST, lambda: fee("polymarket", "0.5", 100, **opts))
        self.assert_too_old(PM_FIRST, lambda: break_even("polymarket", "0.5", 100, **opts))
        self.assert_too_old(PM_FIRST, lambda: fill_fees("polymarket", [("0.5", 1)], **opts))
        self.assert_too_old(PM_FIRST, lambda: polymarket_rebate("maker", 100, tier="Tier 4", at=OLD))
        self.assert_too_old(PM_FIRST, lambda: polymarket_rebate_tier("taker", 100, at=OLD))

    def test_years_before_1000_have_four_digits(self) -> None:
        # strftime("%Y") pads the year on Python 3.14 but not on 3.12 or 3.13.
        for year in ("0001", "0999"):
            with self.subTest(year=year), self.assertRaises(ValueError) as caught:
                fee("polymarket-us", "0.5", 100, at=f"{year}-01-01T00:00Z")
            self.assertTrue(str(caught.exception).endswith(f"; at is {year}-01-01 00:00 UTC"))

    def test_rates_command_writes_early_years_with_four_digits(self) -> None:
        d = data()
        for platform in ("polymarket_us", "polymarket_global"):
            d[platform]["rates_from"] = "0999-01-01T00:00:00Z"
            for month, period in enumerate(d[platform]["schedule"], start=2):
                period["effective"] = f"0999-{month:02d}-01T00:00:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rates.json"
            path.write_text(json.dumps(d, default=float), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["rates", "--rates", str(path)]), 0)
        for platform in ("Polymarket US", "polymarket.com"):
            self.assertIn(f"{platform}, from 0999-01-01 00:00 UTC", out.getvalue())
            self.assertIn(f"{platform} from 0999-02-01 00:00 UTC", out.getvalue())

    def test_hour_24_is_refused(self) -> None:
        # datetime.fromisoformat() reads it as the next day from Python 3.14.
        for at in (
            "2026-11-21T24:00Z",
            "2026-11-21 24:00:00+00:00",
            "20261121T2400Z",
            "2026-W47-6T24:00Z",
            "2026-W47T24Z",
        ):
            with self.subTest(at=at), self.assertRaisesRegex(ValueError, "at must be an ISO 8601 time"):
                fee("polymarket-us", "0.5", 100, at=at)
        d = data()
        d["polymarket_us"]["rates_from"] = "2026-11-13T24:00:00Z"
        with self.assertRaisesRegex(RatesError, "not an ISO 8601 time"):
            parse_rates(d)

    def test_first_moment_is_priced(self) -> None:
        self.assertEqual(fee("polymarket-us", "0.5", 100, at="2026-11-14T05:00Z").fee, Decimal("2.38"))
        r = fee("polymarket", "0.5", 100, category="Politics", at="2026-11-08T00:00Z")
        self.assertEqual(r.fee, Decimal("1.00000"))
        self.assert_too_old(US_FIRST, lambda: fee("polymarket-us", "0.5", 100, at="2026-11-14T04:59:59Z"))
        self.assert_too_old(
            PM_FIRST, lambda: fee("polymarket", "0.5", 1, category="Politics", at="2026-11-07T23:59:59Z")
        )

    def test_cli(self) -> None:
        for args, first in (
            (["polymarket-us"], US_FIRST),
            (["polymarket", "--category", "Politics", "--break-even"], PM_FIRST),
        ):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = main([*args, "--price", "0.5", "--contracts", "100", "--at", OLD])
            self.assertEqual(code, 2)
            self.assertIn(first, err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(
                ["polymarket-rebate", "--role", "maker", "--taker-fees", "1", "--tier", "None", "--at", OLD]
            )
        self.assertEqual(code, 2)
        self.assertIn(PM_FIRST, err.getvalue())

    def test_own_rates_file_without_rates_from_has_no_limit(self) -> None:
        d = data()
        del d["polymarket_us"]["rates_from"], d["polymarket_global"]["rates_from"]
        rates = parse_rates(d)
        self.assertEqual(fee("polymarket-us", "0.5", 100, at=OLD, rates=rates).fee, Decimal("2.38"))
        r = fee("polymarket", "0.5", 100, category="Politics", at=OLD, rates=rates)
        self.assertEqual(r.fee, Decimal("1.00000"))

    def test_bad_rates_from_in_own_file(self) -> None:
        for platform in ("polymarket_us", "polymarket_global"):
            for value in ("2026-11-14", "soon", "2027-01-01T00:00:00Z"):  # the last: after a change
                d = data()
                d[platform]["rates_from"] = value
                with self.subTest(platform=platform, value=value), self.assertRaises(RatesError):
                    parse_rates(d)

    def test_rates_command_shows_limits_and_dates(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["rates"])
        text = out.getvalue()
        r = load_rates()
        for expected in (
            f"rates as of {r.kalshi.as_of}",
            f"rates as of {r.polymarket_us.schedule[-1].as_of}",
            f"rates as of {r.polymarket_global.schedule[-1].as_of}",
            f"from {US_FIRST}",
            f"from {PM_FIRST}",
        ):
            self.assertIn(expected, text)
        self.assertNotIn(f"Rates current as of {r.as_of}", text)


class RebateCategoryTest(unittest.TestCase):
    AT = "2026-12-01T00:00Z"

    def test_unknown_category_is_refused_like_in_fee(self) -> None:
        for category in ("Combo", "nonsense", ""):
            with self.subTest(category=category):
                with self.assertRaises(ValueError) as from_fee:
                    fee("polymarket", "0.5", 1, category=category, at=self.AT)
                for role in ("maker", "taker"):
                    with self.assertRaises(ValueError) as from_rebate:
                        polymarket_rebate(role, 100, category=category, weighted_volume_30d=10**9, at=self.AT)
                    self.assertEqual(str(from_rebate.exception), str(from_fee.exception))

    def test_known_categories(self) -> None:
        for category, expected in (("Combos", "0"), (" combos ", "0"), ("Sports", "15.00")):
            r = polymarket_rebate("maker", 100, category=category, tier="Tier 4", at=self.AT)
            self.assertEqual(r.rebate, Decimal(expected))
        r = polymarket_rebate("maker", 100, category="Other / General", tier="Tier 4", at=self.AT)
        self.assertEqual(r.rebate, Decimal("15.00"))


class KalshiPriceTest(unittest.TestCase):
    def test_more_than_four_decimals(self) -> None:
        for price in ("0.12345", "0.12340000000000000000000000000000001", "0.06999999999999995", 0.12345):
            with self.subTest(price=price):
                for call in (
                    lambda p=price: fee("kalshi", p, 100),
                    lambda p=price: break_even("kalshi", p, 100),
                    lambda p=price: fill_fees("kalshi", [(p, 100)]),
                ):
                    with self.assertRaisesRegex(ValueError, r"at most 4 decimals.*use fill_fees\(\)"):
                        call()

    def test_four_decimals_and_trailing_zeros(self) -> None:
        for price in ("0.1234", "0.123400000", "1234e-4"):
            self.assertEqual(fee("kalshi", price, 100).price, Decimal("0.1234"))
        fee("polymarket-us", "0.12345", 100)  # the limit is Kalshi's only

    def test_break_even_tick(self) -> None:
        with self.assertRaisesRegex(ValueError, "tick must be a multiple of 0.0001"):
            break_even("kalshi", "0.5", 100, tick="0.00015")


class FloatNoiseTest(unittest.TestCase):
    AT = "2026-12-01T00:00Z"
    PLATFORMS: tuple[tuple[str, dict[str, Any]], ...] = (
        ("kalshi", {}),
        ("polymarket-us", {"at": AT}),
        ("polymarket", {"at": AT, "category": "Sports"}),
    )

    def pairs(self) -> Iterator[tuple[float, str]]:
        """(float from arithmetic, the price it means) for every whole cent."""
        for c in range(1, 100):
            yield 1 - c / 100, str(Decimal(100 - c) / 100)
            if c < 99:
                yield c / 100 + 0.01, str(Decimal(c + 1) / 100)
                yield (c / 100 + (c + 1) / 100) / 2, str(Decimal(2 * c + 1) / 200)

    def test_same_fee_as_the_string(self) -> None:
        for platform, opts in self.PLATFORMS:
            for number, text in self.pairs():
                for contracts in (1, 200):
                    got = fee(platform, number, contracts, **opts)
                    want = fee(platform, text, contracts, **opts)
                    self.assertEqual(got, want, (platform, number, contracts))

    def test_only_noise_in_floats_is_removed(self) -> None:
        opts: Any = {"at": self.AT}
        for value in (0.12345, 0.07 + 2e-9, "0.06999999999999995", Decimal("0.06999999999999995")):
            r = fee("polymarket-us", value, 200, **opts)
            self.assertEqual(r.price, Decimal(str(value)))
        self.assertEqual(fee("kalshi", 1 - 0.9999, 100).price, Decimal("0.0001"))
        for value in (1e-12, 1 - 1e-12):  # next to 0 and 1, which are not prices
            with self.assertRaises(ValueError):
                fee("kalshi", value, 100)

    def test_fills_tick_and_weighted_volume(self) -> None:
        self.assertEqual(fill_fees("kalshi", [(1 - 0.93, 3)]).fee, fill_fees("kalshi", [("0.07", 3)]).fee)
        self.assertEqual(weighted_volume([(1 - 0.93, 1000)]), weighted_volume([("0.07", 1000)]))
        for number, text in ((1 - 0.99, "0.01"), (0.1 - 0.09, "0.01")):
            got = break_even("kalshi", "0.5", 100, tick=number)
            self.assertEqual(got, break_even("kalshi", "0.5", 100, tick=text))


class SeriesCheckTest(unittest.TestCase):
    def test_check_sees_a_changed_series_total(self) -> None:
        script = ROOT / "scripts" / "update_kalshi_series.py"
        spec = importlib.util.spec_from_file_location("update_kalshi_series", script)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        new = json.loads(module.TARGET.read_text(encoding="utf-8"))
        old = {**new, "series_total": new["series_total"] - 1}
        with tempfile.TemporaryDirectory() as tmp:
            target, api = Path(tmp) / "kalshi_series.json", Path(tmp) / "api.json"
            target.write_text(module.render(old), encoding="utf-8")
            api.write_text("{}", encoding="utf-8")
            out = io.StringIO()
            with (
                mock.patch.object(module, "TARGET", target),
                mock.patch.object(module, "build", lambda *_: new),
                mock.patch("sys.argv", ["x", "--check", "--input", str(api)]),
                contextlib.redirect_stdout(out),
            ):
                self.assertEqual(module.main(), 1)
        self.assertIn(f"series_total {old['series_total']} -> {new['series_total']}", out.getvalue())


class SdistTest(unittest.TestCase):
    def test_manifest_ships_the_script_the_tests_use(self) -> None:
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("recursive-include scripts *.py", manifest.splitlines())


if __name__ == "__main__":
    unittest.main()
