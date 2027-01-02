"""Input that used to give a wrong fee or an undocumented exception is refused with a clear error."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from pmfees import (
    RatesError,
    break_even,
    fee,
    fill_fees,
    load_kalshi_series,
    load_rates,
    polymarket_rebate,
    polymarket_rebate_tier,
    weighted_volume,
)
from pmfees.cli import main

ROOT = Path(__file__).resolve().parents[1]
BEFORE, AFTER = "2026-11-20T12:00Z", "2026-11-21T00:00Z"  # polymarket.com changed 2026-11-20 23:59 UTC


def cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class SubcategoryTest(unittest.TestCase):
    def test_unknown_subcategory_is_refused(self) -> None:
        for name in ("Politics (election)", "Politics(elections)", "Crypto (BTC 5m)", "Sports (NFL)"):
            for at in (BEFORE, AFTER):
                with (
                    self.subTest(name=name, at=at),
                    self.assertRaisesRegex(ValueError, r"unknown .* use one of: .*Politics \(elections\)"),
                ):
                    fee("polymarket", "0.5", 1000, category=name, at=at)

    def test_known_subcategory_uses_the_parent_rate_before_the_change(self) -> None:
        for name, parent in (("Politics (elections)", "Politics"), ("crypto (btc 5m/15m UP/down)", "Crypto")):
            with self.subTest(name=name):
                r = fee("polymarket", "0.5", 1000, category=name, at=BEFORE)
                self.assertEqual(r.fee, fee("polymarket", "0.5", 1000, category=parent, at=BEFORE).fee)
                self.assertEqual(r.details["category"], parent)
                self.assertIn(
                    f"{name} uses the {parent} rate in this period (no separate rate).",
                    r.notes,
                )

    def test_cli_refuses_an_unknown_subcategory(self) -> None:
        args = ("polymarket", "--price", "0.5", "--contracts", "1000", "--at", AFTER, "--category")
        code, out, err = cli(*args, "Politics (election)")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Politics (elections)", err)


class BoolTest(unittest.TestCase):
    def test_only_real_bools_are_accepted(self) -> None:
        calls: list[tuple[str, Callable[[Any], object]]] = [
            ("maker", lambda v: fee("polymarket", "0.5", 100, category="Sports", maker=v)),
            ("maker", lambda v: break_even("kalshi", "0.5", 100, maker=v)),
            ("maker", lambda v: fill_fees("kalshi", [("0.5", 100)], maker=v)),
            # Refused even when every fill has its own maker.
            (
                "maker",
                lambda v: fill_fees("kalshi", [{"price": "0.5", "contracts": 1, "maker": False}], maker=v),
            ),
            ("same_order", lambda v: fill_fees("kalshi", [("0.5", 100)], same_order=v)),
        ]
        for i, (name, call) in enumerate(calls):
            for value in ("false", "true", "", 0, 1, None):
                with (
                    self.subTest(call=i, value=value),
                    self.assertRaisesRegex(ValueError, f"^{name} must be True or False"),
                ):
                    call(value)

    def test_maker_in_a_fill(self) -> None:
        with self.assertRaisesRegex(ValueError, "'maker' must be True or False"):
            fill_fees("kalshi", [{"price": "0.5", "contracts": 1, "maker": "false"}])

    def test_cli_maker_flag_is_unchanged(self) -> None:
        args = ("kalshi", "--price", "0.5", "--contracts", "100", "--multiplier", "1")
        self.assertIn("Kalshi taker fee: $1.75", cli(*args)[1])
        self.assertIn("Kalshi maker fee: $0.4375", cli(*args, "--maker")[1])


class TinyNumberTest(unittest.TestCase):
    def test_price_below_the_smallest_step_is_refused(self) -> None:
        for price in ("1e-30", "1e-999999", "0.00009"):
            with self.subTest(price=price):
                with self.assertRaisesRegex(ValueError, "price must be at least 0.0001"):
                    fee("kalshi", price, 1)
                with self.assertRaisesRegex(ValueError, "fill 0: price must be at least 0.0001"):
                    weighted_volume([(price, 1)])
                code, out, err = cli("kalshi", "--price", price, "--contracts", "1")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("price must be at least 0.0001", err)

    def test_smallest_and_largest_price_can_be_printed(self) -> None:
        for price in ("0.0001", "0.9999"):
            self.assertEqual(fee("kalshi", price, 1).breakdown()["price"], price)
        long = "0." + "9" * 40  # more decimals than Kalshi prices have
        self.assertEqual(fee("polymarket-us", long, 1).breakdown()["price"], long)

    def test_vanishing_contract_count_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "contracts must be a multiple of 0.01"):
            fee("kalshi", "0.5", "1e-999999999")


class TextLengthTest(unittest.TestCase):
    def test_text_over_200_characters_is_refused(self) -> None:
        long = "x" * 201
        number = "0." + "5" * 199
        pm: dict[str, Any] = {"category": "Sports", "at": AFTER}
        cases: list[tuple[str, Callable[[], object]]] = [
            ("platform", lambda: fee(long, "0.5", 1)),
            ("price", lambda: fee("kalshi", number, 1)),
            ("contracts", lambda: fee("kalshi", "0.5", number)),
            ("multiplier", lambda: fee("kalshi", "0.5", 1, multiplier=number)),
            ("series ticker", lambda: fee("kalshi", "0.5", 1, series=long)),
            ("tier", lambda: fee("polymarket-us", "0.5", 1, tier=long)),
            ("volume_30d", lambda: fee("polymarket-us", "0.5", 1, volume_30d=number)),
            ("at", lambda: fee("polymarket-us", "0.5", 1, at=long)),
            ("category", lambda: fee("polymarket", "0.5", 1, category=f"Politics ({long})")),
            ("tick", lambda: break_even("kalshi", "0.5", 1, tick=number)),
            ("fill 0: category", lambda: fill_fees("polymarket", [("0.5", 1)], category=long)),
            ("weighted_volume_30d", lambda: polymarket_rebate_tier("maker", number, at=AFTER)),
            ("tier", lambda: polymarket_rebate("maker", 1, tier=long, at=AFTER)),
            ("taker_fees", lambda: polymarket_rebate("maker", number, tier="Tier 4", at=AFTER)),
            ("category", lambda: polymarket_rebate("maker", 1, tier="Tier 4", at=AFTER, category=long)),
        ]
        for what, call in cases:
            with self.subTest(what=what), self.assertRaisesRegex(ValueError, f"^{what} is longer than 200"):
                call()
        self.assertGreater(fee("polymarket", "0." + "5" * 198, 1, **pm).fee, 0)  # exactly 200


class DeepJsonTest(unittest.TestCase):
    def test_deeply_nested_files_are_a_rates_error(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "deep.json"
            path.write_text("[" * 200_000, encoding="ascii")  # 200 KB
            for load in (load_rates, load_kalshi_series):
                with self.subTest(load=load.__name__), self.assertRaisesRegex(RatesError, "not valid JSON"):
                    load(path)
            code, out, err = cli("rates", "--rates", str(path))
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("pmfees: error: "), err)


def load_script() -> Any:
    spec = importlib.util.spec_from_file_location("update", ROOT / "scripts/update_kalshi_series.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UpdateScriptTest(unittest.TestCase):
    """Runs the script against a copy of the series file in a temporary directory."""

    def setUp(self) -> None:
        self.script = load_script()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.script.ROOT = Path(tmp.name)
        self.script.TARGET = Path(tmp.name) / "kalshi_series.json"
        self.assertEqual(self.run_script(100), 0)
        self.before = self.script.TARGET.read_bytes()

    def run_script(self, count: int, *flags: str, **extra: object) -> int:
        series = [{"ticker": f"KX{i}", "fee_type": "quadratic", "fee_multiplier": 0.5} for i in range(count)]
        response = self.script.ROOT / "response.json"
        response.write_text(json.dumps({"series": series, **extra}), encoding="utf-8")
        argv = ["update_kalshi_series.py", "--input", str(response), *flags]
        with mock.patch("sys.argv", argv), contextlib.redirect_stdout(io.StringIO()):
            code: int = self.script.main()
        return code

    def test_response_with_a_cursor_is_refused(self) -> None:
        for flags in ((), ("--check",), ("--allow-fewer-series",)):
            with self.subTest(flags=flags), self.assertRaisesRegex(SystemExit, "cursor"):
                self.run_script(100, *flags, cursor="more")
        self.assertEqual(self.script.TARGET.read_bytes(), self.before)

    def test_empty_cursor_is_fine(self) -> None:
        self.assertEqual(self.run_script(101, cursor=""), 0)
        self.assertNotEqual(self.script.TARGET.read_bytes(), self.before)

    def test_drop_of_more_than_ten_percent_needs_the_flag(self) -> None:
        for flags in ((), ("--check",)):
            with self.subTest(flags=flags), self.assertRaisesRegex(SystemExit, "--allow-fewer-series"):
                self.run_script(89, *flags)
        self.assertEqual(self.script.TARGET.read_bytes(), self.before)
        self.assertEqual(self.run_script(89, "--allow-fewer-series"), 0)
        self.assertEqual(json.loads(self.script.TARGET.read_bytes())["series_total"], 89)

    def test_drop_of_ten_percent_is_fine(self) -> None:
        self.assertEqual(self.run_script(90), 0)


if __name__ == "__main__":
    unittest.main()
