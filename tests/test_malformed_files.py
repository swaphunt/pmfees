"""Rates and series files with non-finite, negative or malformed values are refused with a clear error."""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from pmfees import RatesError, load_kalshi_series, load_rates
from pmfees.cli import main

ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / "src/pmfees/data/kalshi_series.json"
RATES = ROOT / "src/pmfees/data/prediction_market_fees.json"
SCRIPT = ROOT / "scripts/update_kalshi_series.py"
# The module; `pmfees.kalshi_series` is also the name of a function in the package namespace.
kalshi_series = importlib.import_module("pmfees.kalshi_series")


def cli(*args: str) -> tuple[int, str]:
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, err.getvalue()


class TempFile:
    """A JSON text written to a temporary file, removed afterwards."""

    def __init__(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "file.json"

    def write(self, text: str) -> Path:
        self.path.write_text(text, encoding="utf-8")
        return self.path


class SeriesFileValuesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempFile()
        self.addCleanup(self.tmp.dir.cleanup)
        self.text = SERIES.read_text(encoding="utf-8")

    def with_maker_share(self, value: str) -> Path:
        data = json.loads(self.text)
        data["fee_types"]["quadratic"]["maker_share"] = "__V__"
        return self.tmp.write(json.dumps(data).replace('"__V__"', value))

    def with_multiplier(self, value: str) -> Path:
        data = json.loads(self.text)
        data["series"] = {"KXTEST": {"fee_type": "quadratic", "multiplier": "__V__"}}
        return self.tmp.write(json.dumps(data).replace('"__V__"', value))

    def test_non_finite_and_negative_numbers_are_refused(self) -> None:
        for value in ("NaN", "Infinity", "-Infinity", "-0.5", '"NaN"', '"Infinity"', '"-1"'):
            for build in (self.with_maker_share, self.with_multiplier):
                with self.subTest(value=value, field=build.__name__):
                    path = build(value)
                    with self.assertRaisesRegex(RatesError, "finite, non-negative"):
                        load_kalshi_series(path)

    def test_text_that_is_not_a_number_is_a_rates_error(self) -> None:
        with self.assertRaisesRegex(RatesError, "KXTEST.multiplier"):
            load_kalshi_series(self.with_multiplier('"abc"'))
        data = json.loads(self.text)
        data["series_total"] = "abc"
        with self.assertRaisesRegex(RatesError, "malformed"):
            load_kalshi_series(self.tmp.write(json.dumps(data)))

    def test_valid_values_still_load(self) -> None:
        t = load_kalshi_series(self.with_multiplier("0"))
        self.assertEqual(str(t.lookup("KXTEST").multiplier), "0")

    def test_cli_reports_a_bad_series_file(self) -> None:
        path = self.with_multiplier('"abc"')
        with (
            mock.patch.dict(os.environ, {kalshi_series.ENV_VAR: str(path)}),
            mock.patch.object(kalshi_series, "_default", None),
        ):
            code, err = cli("kalshi", "--price", "0.5", "--contracts", "1", "--series", "KXTEST")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("pmfees: error: "), err)
        self.assertIn(str(path), err)


class RatesFileValuesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempFile()
        self.addCleanup(self.tmp.dir.cleanup)
        self.data: dict[str, Any] = json.loads(RATES.read_text(encoding="utf-8"))

    def test_infinite_new_account_coefficient_is_refused(self) -> None:
        self.data["polymarket_us"]["new_accounts"] = "Θ = Infinity for the first 7 days"
        with self.assertRaisesRegex(RatesError, "finite, non-negative"):
            load_rates(self.tmp.write(json.dumps(self.data)))

    def test_malformed_structure_is_a_rates_error(self) -> None:
        self.data["polymarket_global"]["rates"] = ["Crypto"]
        with self.assertRaisesRegex(RatesError, "malformed"):
            load_rates(self.tmp.write(json.dumps(self.data)))

    def test_cli_reports_a_malformed_rates_file(self) -> None:
        cases: list[tuple[str, Any]] = [
            ("rates", ["Crypto"]),
            ("notes", 5),
        ]
        for key, value in cases:
            with self.subTest(key=key):
                data = json.loads(json.dumps(self.data))
                data["polymarket_global"][key] = value
                path = self.tmp.write(json.dumps(data))
                code, err = cli("kalshi", "--price", "0.5", "--contracts", "1", "--rates", str(path))
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("pmfees: error: "), err)
                self.assertNotIn("Traceback", err)


class SeriesTickerLengthTest(unittest.TestCase):
    def test_long_ticker_is_refused_quickly(self) -> None:
        start = time.perf_counter()
        with self.assertRaisesRegex(ValueError, "longer than 200"):
            kalshi_series.kalshi_series("-".join(["X"] * 100_000))
        self.assertLess(time.perf_counter() - start, 0.1)

    def test_ticker_at_the_limit_is_looked_up(self) -> None:
        s = kalshi_series.kalshi_series("KXMLBGAME-" + "X" * 190)
        self.assertEqual(s.ticker, "KXMLBGAME")

    def test_cli_reports_a_long_ticker(self) -> None:
        code, err = cli("kalshi", "--price", "0.5", "--contracts", "1", "--series", "X" * 201)
        self.assertEqual(code, 2)
        self.assertIn("pmfees: error: series ticker is longer than 200", err)


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("update_kalshi_series", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UpdateScriptTest(unittest.TestCase):
    def test_non_finite_negative_and_boolean_multipliers_are_refused(self) -> None:
        script = _script()
        for m in (float("nan"), float("inf"), float("-inf"), -2, -0.5, True):
            with self.subTest(m=m):
                api = {"series": [{"ticker": "T1", "fee_type": "quadratic", "fee_multiplier": m}]}
                with self.assertRaises(SystemExit) as cm:
                    script.build(api, "2026-12-21")
                self.assertIn("T1", str(cm.exception.code))

    def test_valid_response_still_builds(self) -> None:
        script = _script()
        api = {"series": [{"ticker": "T1", "fee_type": "quadratic", "fee_multiplier": 0.5, "title": "x"}]}
        out = script.build(api, "2026-12-21")
        self.assertEqual(out["series"]["T1"]["multiplier"], 0.5)

    def test_render_never_writes_non_finite_numbers(self) -> None:
        script = _script()
        with self.assertRaises(ValueError):
            script.render({"series": {"T1": {"multiplier": float("nan")}}})


if __name__ == "__main__":
    unittest.main()
