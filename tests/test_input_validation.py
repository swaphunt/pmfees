"""Category names as Polymarket writes them, clear errors for malformed numbers, bounds on inputs."""

from __future__ import annotations

import contextlib
import io
import re
import unittest
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pmfees
from pmfees.cli import main
from pmfees.rates import default_rates

ROOT = Path(__file__).resolve().parent.parent


def cli(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class CategoryLabelTest(unittest.TestCase):
    def test_official_label_is_an_alias(self) -> None:
        # Polymarket's fee page calls the category "Other / General"; the rates file keys it "Other".
        for at in ("2026-11-01T00:00Z", "2026-12-01T00:00Z"):  # before and after the 2026-11-20 change
            for name in ("Other / General", "other / general", "  Other / General "):
                r = pmfees.fee("polymarket", "0.5", 100, category=name, at=at)
                ref = pmfees.fee("polymarket", "0.5", 100, category="Other", at=at)
                self.assertEqual((r.fee, r.details["category"]), (ref.fee, "Other"), (at, name))

    def test_every_label_maps_to_its_category(self) -> None:
        g = default_rates().polymarket_global
        for period in g.schedule:
            at = period.effective.isoformat() if period.effective else None
            for key, label in period.rate_labels.items():
                r = pmfees.fee("polymarket", "0.5", 100, category=label, at=at)
                self.assertEqual(r.details["category"], key, label)

    def test_unknown_category_is_still_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown polymarket.com category"):
            pmfees.fee("polymarket", "0.5", 100, category="General", at="2026-12-01T00:00Z")

    def test_cli_accepts_the_label(self) -> None:
        code, out, err = cli(
            "polymarket",
            "--price",
            "0.5",
            "--contracts",
            "100",
            "--category",
            "Other / General",
            "--at",
            "2026-12-01T00:00Z",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("category: Other", out)


class NumberInputTest(unittest.TestCase):
    def test_thousands_separator_gives_a_clear_error(self) -> None:
        code, out, err = cli("kalshi", "--price", "0.50", "--contracts", "1,000")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("contracts must be a plain number", err)
        self.assertIn("'1,000'", err)
        self.assertNotIn("ConversionSyntax", err)

    def test_api_raises_value_error_for_text(self) -> None:
        for price, contracts in (("abc", "1"), ("0.5", "1 000")):
            with self.assertRaisesRegex(ValueError, "must be a plain number"):
                pmfees.fee("kalshi", price, contracts)

    def test_surrounding_spaces_are_fine(self) -> None:
        self.assertEqual(pmfees.fee("kalshi", " 0.50 ", " 100 ").fee, Decimal("1.75"))


class TickTest(unittest.TestCase):
    def test_tick_below_the_smallest_price_step_is_refused(self) -> None:
        for tick in ("1e-18", "0.00009", "0", "-0.01"):
            with self.assertRaisesRegex(ValueError, "tick must be at least 0.0001"):
                pmfees.break_even("kalshi", "0.50", 100, tick=tick)
        code, _, err = cli(
            "kalshi", "--price", "0.50", "--contracts", "100", "--break-even", "--tick", "1e-18"
        )
        self.assertEqual(code, 2)
        self.assertIn("tick must be at least 0.0001", err)

    def test_tick_of_one_or_more_is_refused(self) -> None:
        for tick in ("1", "1.5", "2"):
            with self.assertRaisesRegex(ValueError, "tick must be less than 1"):
                pmfees.break_even("kalshi", "0.50", 100, tick=tick)
        code, out, err = cli("kalshi", "--price", "0.50", "--contracts", "100", "--break-even", "--tick", "1")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("tick must be less than 1", err)

    def test_smallest_tick_still_works(self) -> None:
        b = pmfees.break_even("kalshi", "0.50", 100, tick="0.0001")
        self.assertEqual(b.tick, Decimal("0.0001"))
        self.assertIsNotNone(b.exit_price)


class AmountLimitTest(unittest.TestCase):
    def test_largest_amount_is_accepted(self) -> None:
        self.assertEqual(pmfees.fee("kalshi", "0.5", "1e15").fee, Decimal("17500000000000.0000"))
        self.assertEqual(pmfees.fee("polymarket-us", "0.5", "1e15").fee, Decimal("27500000000000.00"))
        self.assertEqual(
            pmfees.fee("polymarket", "0.5", "1e15", category="Crypto").fee, Decimal("2500000000000.00000")
        )
        self.assertEqual(pmfees.fill_fees("kalshi", [("0.33", "1e15")] * 2).contracts, Decimal("2e15"))
        self.assertEqual(pmfees.weighted_volume([(0.5, "1e15")]), Decimal("250000000000000.0"))
        self.assertEqual(
            pmfees.polymarket_rebate("maker", "1e15", tier="Tier 4", at="2026-11-21T00:00Z").rebate,
            Decimal("150000000000000.00"),
        )

    def test_amount_just_over_the_limit_is_refused(self) -> None:
        cases: list[tuple[str, Callable[[], object]]] = [
            ("contracts must be at most", lambda: pmfees.fee("kalshi", "0.5", "1000000000000000.01")),
            (
                "contracts must be at most",
                lambda: pmfees.fee("polymarket", "0.5", "1000000000000000.000001", category="Crypto"),
            ),
            ("contracts must be at most", lambda: pmfees.fee("kalshi", "0.5", "1e25")),
            ("contracts must be at most", lambda: pmfees.weighted_volume([(0.5, "1e16")])),
            (
                "volume_30d must be at most",
                lambda: pmfees.fee("polymarket-us", "0.5", 100, volume_30d="1e16"),
            ),
            (
                "weighted_volume_30d must be at most",
                lambda: pmfees.polymarket_rebate_tier("taker", "1e16", at="2026-11-21T00:00Z"),
            ),
            (
                "taker_fees must be at most",
                lambda: pmfees.polymarket_rebate("maker", "1e16", tier="Tier 4", at="2026-11-21T00:00Z"),
            ),
        ]
        for message, call in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                call()

    def test_huge_contracts_give_value_error_not_invalid_operation(self) -> None:
        with self.assertRaisesRegex(ValueError, "contracts must be at most 1,000,000,000,000,000"):
            pmfees.fee("kalshi", "0.5", "1e1000")
        code, out, err = cli("kalshi", "--price", "0.50", "--contracts", "1e30")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("contracts must be at most 1,000,000,000,000,000", err)
        self.assertNotIn("InvalidOperation", err)


class AtTest(unittest.TestCase):
    def test_extreme_iso_time_is_a_clear_value_error(self) -> None:
        for at in ("9999-12-31T23:59:59-01:00", "0001-01-01T00:00:00+01:00"):
            with self.subTest(at=at):
                with self.assertRaisesRegex(ValueError, "outside the range"):
                    pmfees.fee("polymarket", "0.5", 100, category="Crypto", at=at)
                with self.assertRaisesRegex(ValueError, "outside the range"):
                    pmfees.fill_fees("polymarket-us", [("0.5", 100)], at=at)
        code, out, err = cli(
            "polymarket",
            "--price",
            "0.5",
            "--contracts",
            "100",
            "--category",
            "Crypto",
            "--at",
            "9999-12-31T23:59:59-01:00",
        )
        self.assertEqual((code, out), (2, ""))
        self.assertIn("outside the range", err)


class EmptyFillsTest(unittest.TestCase):
    def test_empty_fills_is_a_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, r"^fills must not be empty$"):
            pmfees.fill_fees("kalshi", [])

    def test_readme_documents_empty_fills(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("empty `fills`", text)


class BuildTest(unittest.TestCase):
    def test_build_backend_is_pinned(self) -> None:
        # tomllib needs Python 3.11; the package supports 3.10.
        text = (ROOT / "pyproject.toml").read_text()
        requires = re.search(r"^\[build-system\]\s*\nrequires = \[([^\]]*)\]", text, re.M)
        assert requires is not None
        names = [r.strip().strip('"') for r in requires[1].split(",") if r.strip()]
        self.assertTrue(names and all("==" in n for n in names), names)


if __name__ == "__main__":
    unittest.main()
