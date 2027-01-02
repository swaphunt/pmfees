"""The README's date and worked examples must match the code and the bundled rates."""

from __future__ import annotations

import ast
import contextlib
import io
import re
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

from pmfees import fee, fill_fees, load_rates, polymarket_rebate, polymarket_rebate_tier, weighted_volume
from pmfees.cli import main

README = Path(__file__).resolve().parents[1] / "README.md"


def cli(*args: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(list(args))
    return out.getvalue()


class _ReadmeExpr:
    """Evaluates a README example without eval(): only calls, public attributes, constants,
    lists, tuples and list repetition by an integer, with names looked up in ``env``."""

    def __init__(self, env: dict[str, Any]) -> None:
        self.env = env

    def run(self, expr: str) -> Any:
        return self.visit(ast.parse(expr, mode="eval").body)

    def visit(self, node: ast.AST) -> Any:
        match node:
            case ast.Call(func=ast.Name(id=name), args=args, keywords=keywords):
                fn = self.env.get(name)
                if not callable(fn):
                    raise ValueError(f"README example calls unknown name {name!r}")
                return fn(
                    *(self.visit(a) for a in args),
                    **{k.arg: self.visit(k.value) for k in keywords if k.arg is not None},
                )
            case ast.Attribute(value=value, attr=attr):
                if attr.startswith("_"):
                    raise ValueError("README example uses a private attribute")
                return getattr(self.visit(value), attr)
            case ast.Name(id=name):
                return self.env[name]
            case ast.Constant(value=value):
                return value
            case ast.List(elts=elts):
                return [self.visit(e) for e in elts]
            case ast.Tuple(elts=elts):
                return tuple(self.visit(e) for e in elts)
            case ast.BinOp(left=left, op=ast.Mult(), right=right):
                a = self.visit(left)
                b = self.visit(right)
                if isinstance(a, list) and isinstance(b, int):
                    return a * b
                if isinstance(b, list) and isinstance(a, int):
                    return b * a
                raise ValueError("README example multiplies only a list by an integer")
            case _:
                raise ValueError(f"README example uses unsupported syntax: {type(node).__name__}")


def run_readme_expr(expr: str, env: dict[str, Any]) -> Any:
    return _ReadmeExpr(env).run(expr)


@unittest.skipUnless(README.exists(), "README not shipped with the sdist tests")
class ReadmeTest(unittest.TestCase):
    text = README.read_text(encoding="utf-8") if README.exists() else ""

    def test_rates_dates_match_bundled_file(self) -> None:
        r = load_rates()
        g = r.polymarket_global
        # polymarket.com: the headline gives the latest dated period (the rates in force now) and
        # the date of the rates before it, so it does not go stale after a scheduled change.
        latest = g.schedule[-1] if g.schedule else None
        pm = (
            f"polymarket.com {latest.as_of} (in force from {latest.effective:%Y-%m-%d %H:%M} UTC; earlier "
            f"fills use the rates as of\n{g.as_of})"
            if latest
            else f"polymarket.com {g.as_of}"
        )
        # Polymarket US in the same form: the latest dated period, then the date of the rates before it.
        us = r.polymarket_us
        us_latest = us.schedule[-1] if us.schedule else None
        us_text = (
            f"Polymarket US {us_latest.as_of} (in force from {us_latest.effective:%Y-%m-%d %H:%M} UTC; "
            f"earlier orders use the rates as of\n{us.as_of})"
            if us_latest
            else f"Polymarket US {us.as_of}"
        )
        kalshi = f"Kalshi {r.kalshi.as_of} (fee schedule {r.kalshi.version})"
        self.assertIn(f"Rates current as of: {kalshi}, {us_text},\n{pm}.", self.text)
        dates = [r.kalshi.as_of, us.as_of, g.as_of]
        dates += [p.as_of for p in g.schedule] + [p.as_of for p in us.schedule]
        for as_of in dates:
            self.assertIn(f"| {as_of} |", self.text)

    def test_sources_rows_per_polymarket_us_period(self) -> None:
        us = load_rates().polymarket_us
        if not us.schedule:
            self.assertIn(f"| Polymarket US | <{us.source_url}> | {us.as_of} |", self.text)
            return
        first = us.schedule[0].effective
        self.assertIn(
            f"| Polymarket US before {first:%Y-%m-%d %H:%M} UTC | <{us.source_url}> | {us.as_of} |", self.text
        )
        for p in us.schedule:
            row = f"| Polymarket US from {p.effective:%Y-%m-%d %H:%M} UTC | <{p.source_url}> | {p.as_of} |"
            self.assertIn(row, self.text)

    def test_first_example_is_the_real_output(self) -> None:
        found = re.search(r"```bash\n(pmfees kalshi [^\n]*)\n```\n\n```text\n(.*?)```", self.text, re.S)
        assert found is not None
        self.assertEqual(found[2], cli(*found[1].split()[1:]))

    def test_cli_examples(self) -> None:
        examples = [
            ("kalshi --price 0.50 --contracts 100", "Kalshi taker fee: $1.75 (3.50% of trade value at 50¢)"),
            (
                "polymarket-us --price 0.50 --contracts 100 --at 2026-11-26T08:00Z",
                "Polymarket US taker fee: $2.75 (5.50% of trade value at 50¢)",
            ),
            (
                "polymarket-us --price 0.50 --contracts 100 --tier api --at 2026-11-26T08:00Z",
                "Polymarket US taker fee: $1.74 (3.48% of trade value at 50¢)",
            ),
            (
                "polymarket --price 0.25 --contracts 100 --category Crypto --at 2026-11-20T12:00Z",
                "polymarket.com taker fee: $1.3125 (5.25% of trade value at 25¢)",
            ),
            (
                "polymarket --price 0.25 --contracts 100 --category Crypto --at 2026-11-21T00:00Z",
                "polymarket.com taker fee: $0.1875 (0.75% of trade value at 25¢)",
            ),
            (
                "polymarket-rebate --role maker --taker-fees 100 --tier Tier4 --at 2026-11-21T00:00Z",
                "polymarket.com maker rebate: $15.00",
            ),
            (
                "kalshi --price 0.25 --contracts 100 --multiplier 0.5",
                "Kalshi taker fee: $0.6563 (2.63% of trade value at 25¢)",
            ),
            (
                "kalshi --price 0.50 --contracts 100 --break-even",
                "Break-even: the price must rise 4¢ to 54¢ (tick 1¢); entry fee $1.75 + exit fee $1.7388, "
                "profit at that price $0.5112",
            ),
        ]
        for args, line in examples:
            with self.subTest(args=args):
                self.assertIn(f"pmfees {args}", self.text)
                self.assertIn(line, self.text)
                self.assertIn(line, cli(*args.split()))

    def test_library_examples(self) -> None:
        """Every `fee(...).fee  # Decimal('x')` line in the README runs and gives x."""
        pattern = re.compile(r"^(fee\(.*\)\.fee)\s+# Decimal\('([0-9.]+)'\)", re.M)
        found = pattern.findall(self.text)
        self.assertGreaterEqual(len(found), 10)
        for expr, expected in found:
            with self.subTest(expr=expr):
                self.assertEqual(run_readme_expr(expr, {"fee": fee}), Decimal(expected))

    def test_coefficient_examples(self) -> None:
        """Every `fee(...).coefficient  # Decimal('x')` line in the README runs and gives x."""
        pattern = re.compile(r"^(fee\(.*\)\.coefficient)\s+# Decimal\('([0-9.]+)'\)", re.M)
        found = pattern.findall(self.text)
        self.assertGreaterEqual(len(found), 3)
        for expr, expected in found:
            with self.subTest(expr=expr):
                self.assertEqual(run_readme_expr(expr, {"fee": fee}), Decimal(expected))
        self.assertIn("https://docs.polymarket.us/fees", self.text)

    def test_fill_fees_examples(self) -> None:
        """Every `fill_fees(...).fee  # Decimal('x')` line in the README runs and gives x."""
        pattern = re.compile(r"^(fill_fees\(.*\)\.fee)\s+# Decimal\('([0-9.]+)'\)", re.M)
        found = pattern.findall(self.text)
        self.assertGreaterEqual(len(found), 3)
        env = {"fee": fee, "fill_fees": fill_fees, "fills": [(0.33, 1)] * 5}
        for expr, expected in found:
            with self.subTest(expr=expr):
                self.assertEqual(run_readme_expr(expr, env), Decimal(expected))

    def test_polymarket_rebate_examples(self) -> None:
        """The rebate and weighted-volume lines in the README run and give what they say."""
        env = {
            "polymarket_rebate": polymarket_rebate,
            "polymarket_rebate_tier": polymarket_rebate_tier,
            "weighted_volume": weighted_volume,
            "t": "2026-11-21T00:00Z",
        }
        pattern = re.compile(
            r"^((?:polymarket_rebate|weighted_volume)\(.*\)(?:\.rebate)?)\s+# Decimal\('([0-9.]+)'\)", re.M
        )
        found = pattern.findall(self.text)
        self.assertGreaterEqual(len(found), 2)
        for expr, expected in found:
            with self.subTest(expr=expr):
                self.assertEqual(run_readme_expr(expr, env), Decimal(expected))
        self.assertIn('r = polymarket_rebate("maker", 100, tier="Tier 4", at="2026-11-21T00:00Z")', self.text)
        r = polymarket_rebate("maker", 100, tier="Tier 4", at="2026-11-21T00:00Z")
        self.assertEqual(r.rebate, Decimal("15.00"))
        tier_line = 'polymarket_rebate_tier("taker", 1_500_000, at="2026-11-21T00:00Z").name  # \'Platinum\''
        self.assertIn(tier_line, self.text)
        self.assertEqual(polymarket_rebate_tier("taker", 1_500_000, at="2026-11-21T00:00Z").name, "Platinum")
        self.assertIn("https://docs.polymarket.com/programs/fee-and-rebate-changes-november-2026", self.text)

    def test_quotes_kalshi_fee_rounding_page(self) -> None:
        self.assertIn("https://docs.kalshi.com/getting_started/fee_rounding.md", self.text)
        quote = (
            "The **fee accumulator** applies across all fills of an order so that the total fee "
            "converges to what a single equivalent fill would cost."
        )
        quoted = " ".join(
            line.removeprefix("> ").strip() for line in self.text.splitlines() if line.startswith("> ")
        )
        self.assertIn(quote, quoted)

    def test_series_cli_example(self) -> None:
        args = "kalshi --price 0.50 --contracts 100 --series KXMLBGAME"
        line = "Kalshi taker fee: $0.875 (1.75% of trade value at 50¢)"
        self.assertIn(f"pmfees {args}", self.text)
        self.assertIn(line, self.text)
        self.assertIn(line, cli(*args.split()))

    def test_says_platforms_not_exchanges(self) -> None:
        self.assertNotIn("exchange", self.text.lower())


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(README.exists(), "README not shipped with the sdist tests")
class ReadmeOrderTest(unittest.TestCase):
    """Install and one CLI example first, "Not modelled" on the first screen,
    the paid endpoint after the free library."""

    text = README.read_text(encoding="utf-8") if README.exists() else ""

    def test_install_and_example_come_first(self) -> None:
        t = self.text
        self.assertLess(t.index("pip install pmfees"), t.index("pmfees kalshi --price 0.50 --contracts 100"))
        self.assertLess(t.index("pmfees kalshi --price 0.50 --contracts 100"), t.index("## What it covers"))
        self.assertLess(t.index("Not modelled:"), t.index("## What it covers"))
        self.assertLess(len(t[: t.index("Not modelled:")].splitlines()), 40)

    def test_paid_endpoint_after_library(self) -> None:
        self.assertLess(self.text.index("## Library"), self.text.index("x402.swaphunt.dev"))
