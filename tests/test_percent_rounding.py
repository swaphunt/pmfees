"""The fee percent is rounded half-up, in the CLI (2 decimals) and in breakdown() (4 decimals)."""

from __future__ import annotations

import contextlib
import io
import unittest
from decimal import ROUND_HALF_UP, Decimal

import pmfees
from pmfees.cli import main


def cli(*args: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        main(list(args))
    return out.getvalue()


class PercentHalfUpTest(unittest.TestCase):
    def test_cli_rounds_an_exact_half_up(self) -> None:
        # 0.07 x 1,000,000 x 0.205 x 0.795 = $11,408.25 on $205,000: exactly 5.565 %
        r = pmfees.fee("kalshi", "0.205", 1_000_000)
        self.assertEqual(r.fee_pct_of_trade_value, Decimal("5.565"))
        out = cli("kalshi", "--price", "0.205", "--contracts", "1000000")
        self.assertIn("(5.57% of trade value at 20.5¢)", out)

    def test_cli_percent_is_of_the_fee_charged(self) -> None:
        # one contract at 7¢: $0.0046 charged on $0.07, not the raw 0.004557
        out = cli("kalshi", "--price", "0.07", "--contracts", "1")
        self.assertIn("$0.0046 (6.57% of trade value at 7¢)", out)

    def test_breakdown_rounds_an_exact_half_up(self) -> None:
        # one contract at 32¢: $0.0153 on $0.32 = 4.78125 %; three at 96¢: 0.28125 %
        for price, contracts, want in (("0.32", 1, "4.7813"), ("0.96", 3, "0.2813")):
            r = pmfees.fee("kalshi", price, contracts)
            self.assertEqual(r.breakdown()["fee_pct_of_trade_value"], want)

    def test_breakdown_matches_decimal_half_up(self) -> None:
        for p in range(1, 100):
            for c in (1, 7, 100, 12345):
                r = pmfees.fee("kalshi", Decimal(p) / 100, c)
                pct = r.fee_pct_of_trade_value
                assert pct is not None
                want = str(pct.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
                self.assertEqual(r.breakdown()["fee_pct_of_trade_value"], want)


if __name__ == "__main__":
    unittest.main()
