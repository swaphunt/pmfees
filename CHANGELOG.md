# Changelog

## 0.8.0 (2027-01-02)

No fee rates or rounding rules change. For current times, results differ only for float prices with
rounding noise (below). **Five changes can make a call fail that returned a number before:**

- **Breaking: a time before the oldest rates in the file raises `ValueError`** (old dates were priced
  with the oldest rates in the file, without a warning). The bundled file starts at 2026-11-14 00:00 ET
  (05:00 UTC) for Polymarket US and 2026-11-08 00:00 UTC for polymarket.com. A Polymarket US order at
  2025-12-25 got $2.38 for 100 contracts at $0.50, although the coefficient was not 0.095 then. This
  applies to `fee()`, `fill_fees()`, `break_even()`, `polymarket_rebate()`,
  `polymarket_rebate_tier()` and the CLI. The polymarket.com date is the day those rates were checked:
  the file has no evidence for them from earlier.
- **Breaking: an unknown category in `polymarket_rebate()` raises `ValueError`**, with the same message
  as in `fee()`. Before, `category="Combo"` or any other unknown name got the full maker rebate, while
  `Combos` earns none.
- **Breaking: a Kalshi price with more than 4 decimals raises `ValueError`**, as does a `break_even()`
  tick that is not a multiple of 0.0001 on Kalshi. Kalshi prices are in dollars with at most 4
  decimals. This refuses an average price over several fills: give the price of each fill to
  `fill_fees()`. A string such as `"0.06999999999999995"` is refused too; floats are handled as below.
- **Breaking: a rates file with an invalid `rates_from` raises `RatesError`.**
- **Breaking on Python 3.14: a time with hour 24 (`2026-11-21T24:00Z`) is refused**, in `at` and in a
  rates file, as on Python 3.10 to 3.13 and in JavaScript. Python 3.14 read it as 00:00 the next day.

Rates files have a new optional field, `rates_from`, on `polymarket_us` and `polymarket_global`: the
oldest time the file has rates for, in ISO 8601 with a timezone. A file of your own without it sets no
limit, as before. Add the field to have old times refused.

**Float noise in prices is removed, which changes some results.** A `float` price (a JavaScript
number), or `break_even()` tick, within 1e-9 of a multiple of 0.0001 now counts as that multiple, so
`1 - 0.93` is 0.07. Strings, `Decimal` and `int` are taken as written. This applies to all three
platforms and `weighted_volume()`. Before, the noise could move a rounded fee:

- Polymarket US, 200 contracts at `0.050000000000000044`: $1.05, now $1.04 as for `"0.05"`.
- polymarket.com (Sports), 1 contract at `0.06999999999999995`: $0.00325, now $0.00326 as for `"0.07"`.

A float such as `1 - 0.9999`, which was refused as below 0.0001, is now priced.

Other changes:

- `pmfees rates` shows the rates date of each platform and period and where the rates start, instead of
  one older date for the whole file. Its first line is now `Rates file: ...`.
- The README's first example shows the current output.
- A year before 1000 in a message or in `pmfees rates` has four digits (`0001`) on every Python version
  and in JavaScript.
- The source distribution includes `scripts/`, which the tests use.
- `scripts/update_kalshi_series.py --check` reports a changed `series_total`.
- The JavaScript package in `js/` has the same changes; it throws `RangeError` where Python raises
  `ValueError`.

## 0.7.0 (2026-12-25)

No rate or rounding changes. **One change can make a call fail that returned a number before:**

- **Breaking: a Kalshi combo series that is not in `kalshi_series.json` raises `ValueError` for makers.**
  Before, `series="KXMVE"` with `maker=True` was priced as a standard series: a fee of $0, while combo
  makers pay 0.5 × the taker fee ($0.875 on 100 contracts at $0.50). This applies to every unlisted
  ticker that starts with `KXMVE`, in `fee()`, `fill_fees()`, `break_even()` and the CLI. Pass the full
  series, e.g. `KXMVECROSSCATEGORY`. Takers and all other unlisted series are unchanged.

Other changes:

- `multiplier=2` is still refused; for makers the error now points to `series=` for combos.
- Kalshi "current as of" date 2026-12-25, with a note on combo maker fees in the rates file.

## 0.6.0 (2026-12-22)

No rate or rounding changes. **Two changes can make a call fail that returned a number before:**

- **Breaking: an unknown polymarket.com subcategory raises `ValueError`.** Before, any
  `Category (text)` got the parent category's rate, so the misspelled `Politics (election)` was
  priced at 0.01 instead of the 0.05 of `Politics (elections)`: a fee five times too low. The parent
  rate is now used only for a subcategory that the rates file has in another period, such as
  `Politics (elections)` before 2026-11-20 23:59 UTC. The error lists the valid names.
- **Breaking: `maker` and `same_order` must be a `bool`.** `fee()`, `break_even()` and `fill_fees()`
  raise `ValueError` for anything else, including `1`, `0` and `None`. Before, `maker="false"`
  counted as true and gave a fee of 0. The CLI is unchanged.

Other changes:

- Prices below 0.0001, the smallest price step on the platforms, raise `ValueError`. Before, `1e-30`
  gave a fee, and `breakdown()` and the CLI then failed with `decimal.InvalidOperation`.
- Text arguments (category, tier, platform, time) and numbers longer than 200 characters raise
  `ValueError`; series tickers already had this limit.
- A contract count too small for `decimal` arithmetic, such as `1e-999999999`, is refused like any
  other count below the platform's step.
- A rates or series file that is nested too deeply raises `RatesError` instead of `RecursionError`.
- `scripts/update_kalshi_series.py` stops without writing when the API response has a cursor, or has
  over 10 % fewer series than the current file. `--allow-fewer-series` accepts a real drop.
- Dependabot waits 7 days before it proposes a new version.
- The release workflow runs the tests in their own job, so the test dependencies never share a runner
  with the files that are published.

## 0.5.4 (2026-12-21)

No rate changes; Polymarket US "current as of" date 2026-12-21.

- Contract counts and USD amounts (`contracts`, `volume_30d`, `weighted_volume_30d`, `taker_fees`)
  are capped at 10^15; larger values raise `ValueError` instead of `decimal.InvalidOperation`.
- `break_even()` / `--tick` refuses a tick of 1 or more with `ValueError`.
- An ISO time whose UTC conversion overflows (e.g. `9999-12-31T23:59:59-01:00`) raises `ValueError`
  with a clear message instead of `OverflowError`.
- Documented that `fill_fees()` raises `ValueError("fills must not be empty")` for an empty `fills`
  list, with a regression test.
- Tests cover the `python -m pmfees` and `pmfees` entry points in subprocesses, and the README test
  no longer uses `eval()`.

## 0.5.3 (2026-12-15)

No rate changes. The bundled rates file and the README have new "current as of" dates:
Kalshi 2026-12-12, Polymarket US 2026-12-13 and polymarket.com 2026-12-07.

- The Polymarket US note on deposit fees describes them in full (2.00% by card, PayPal or Cash App
  Pay; free by ACH, Venmo, USDC or wire; first deposit free). Before, it pointed to a
  `deposit_fees` field that is not in this package's rates file. The 0.05% stablecoin deposit
  fee is no longer on Polymarket US's page.

## 0.5.2 (2026-12-12)

- The fee percent of trade value is now rounded half-up: 2 decimals in the CLI and 4 in
  `breakdown()["fee_pct_of_trade_value"]`. Before, an exact half went to the even digit, so
  1,000,000 Kalshi contracts at 20.5¢ (exactly 5.565 %) showed 5.56 % instead of 5.57 %.
  `FeeResult.fee_pct_of_trade_value` itself is unrounded, as before.

## 0.5.1 (2026-12-12)

- polymarket.com accepts Polymarket's own category names from the rates file's `rate_labels` as
  aliases, e.g. `Other / General` for `Other` (before, only the short key worked).
- A number that is not plain digits (e.g. `--contracts 1,000`) gives a clear `ValueError` /
  CLI error instead of `decimal.ConversionSyntax`.
- `break_even()` / `--tick` needs a tick of at least 0.0001, the smallest price step on the
  platforms (a tiny tick made the price walk practically endless).
- The build backend is pinned: `setuptools==84.2.1`, the version that built the published wheels.

## 0.5.0 (2026-12-01)

Fee rounding for multi-fill Polymarket US orders and for Kalshi sells and fractional contracts,
checked against the platforms' docs (#9).

- **Breaking: `fill_fees()` on Polymarket US with `same_order=True` (the default) raises
  `ValueError` for fills with different order times (`at`).** Fills with different order times
  are different orders, because the coefficient is set when an order is inserted. In 0.4.0 such
  fills were accepted. Pass `same_order=False` to get the 0.4.0 result:

  ```python
  fills = [
      {"price": "0.5", "contracts": 100, "at": "2026-11-25T20:00Z"},  # before the 26/11 tiers
      {"price": "0.5", "contracts": 100, "at": "2026-11-26T08:00Z"},  # after
  ]
  fill_fees("polymarket-us", fills)  # 0.5.0: ValueError
  fill_fees("polymarket-us", fills, same_order=False).fees  # (Decimal('2.38'), Decimal('2.75'))
  ```

- `fill_fees()` on Polymarket US: with `same_order=True` (the default) the fills are one
  aggressive order, and the order's total is capped at the banker's rounding of the cumulative
  exact fee, as in "Standard Fee Rules" ([Fee Schedule](https://docs.polymarket.us/fees)): each
  fill keeps its banker's-rounded fee unless that would take the total over the cap, and the
  cut shows in `rebates`. Four 1-contract Tier 1 fills at $0.50 now cost $0.11, as one fill of 4,
  not $0.12. `same_order=False` keeps rounding each fill on its own. Before, Polymarket US
  ignored `same_order` (#9).
- `fill_fees()` takes "now" once for all fills without `at`, not once per fill.
- Kalshi: `contracts` may be fractional in steps of 0.01, as markets with fractional trading
  accept ([Fixed-Point Representation](https://docs.kalshi.com/getting_started/fixed_point_migration)).
  Before, anything but whole contracts raised `ValueError` (#9).
- Kalshi sells: the fee follows [Fee Rounding](https://docs.kalshi.com/getting_started/fee_rounding).
  The balance change, proceeds − fee, is rounded down to the centicent. Before, the fee was rounded
  as for a buy (fee + position cost up). That differs only when contracts × price is not whole
  centicents (sub-cent prices, fractional contracts). Sell 1.55 at $0.1234: $0.011770, was $0.011830.
  Kalshi's fee accumulator in `fill_fees()` now uses the sell rounding fee too. Buys are unchanged (#9).
- `Rounding.apply()` takes `side` (default `"buy"`).

## 0.4.0 (2026-12-01)

Polymarket US taker tiers effective **2026-11-25 09:45 PM ET (2026-11-26 02:45 UTC)**
([Fee Schedule](https://docs.polymarket.us/fees), rates as of 2026-11-30).

- Dated rates for Polymarket US: the rates file has `polymarket_us.schedule`, and `fee()`,
  `fill_fees()` and `break_even()` take `at=` for `polymarket-us` as for polymarket.com (the order
  time; default now). Orders before the effective time use the earlier tiers, orders at or after it
  the new ones. In `fill_fees()` each fill mapping can carry its own `at`. `pmfees polymarket-us --at TIME`.
  **The default is now, so calls without `at=` give the new tiers.**
- New tiers for app and web traders by trailing 30-day taker volume: Tier 1 0.11 (below $10,000),
  Tier 2 0.10 (below $50,000), Tier 3 0.09 (below $250,000), Tier 4 0.0695. Before: 0.095 / 0.085 /
  0.075 / 0.0695. New accounts still pay 0.0695 for their first 7 days.
- API orders: `tier="api"` (`--tier api`) gives the flat API coefficient 0.0695 at any volume. Before
  the change the rates file has no separate API rate, and `tier="api"` raises `ValueError`.
- `fee()` details for Polymarket US now include `order_time` and `rate_period`; `source_url` and
  `rates_as_of` are those of the period the order falls in.
- `at=` on Kalshi still raises `ValueError`; the message now names both Polymarket platforms.
- `pmfees rates` lists the Polymarket US periods.
- The rates file loader rejects Polymarket US tiers that are not ordered by volume.

## 0.3.1 (2026-11-21)

README only; no change to the code or the rates file.

- The "Rates current as of" line now gives polymarket.com's rates in force since 2026-11-20 23:59 UTC
  (as of 2026-11-17) and the date of the earlier rates (2026-11-08), instead of only the earlier date.
- The formula and source tables label the earlier polymarket.com row "before 2026-11-20 23:59 UTC".

## 0.3.0 (2026-11-17)

polymarket.com fee and rebate changes effective **2026-11-20 23:59 UTC**
([Upcoming Fee and Rebate Changes](https://docs.polymarket.com/programs/fee-and-rebate-changes-november-2026)).

- Dated rates: the rates file has `polymarket_global.schedule`, and `fee()`, `fill_fees()` and
  `break_even()` take `at=` (fill time: an aware `datetime` or ISO 8601 with an offset; default now).
  Fills before the effective time use the old coefficients, fills at or after it the new ones. In
  `fill_fees()` each fill mapping can carry its own `at`. `pmfees polymarket --at TIME`.
  **The default is now, so from 2026-11-21 00:00 UTC on, calls without `at=` give the new rates.**
- New coefficients: Crypto 0.01 (BTC 5-/15-minute up/down 0.05 as `Crypto (BTC 5m/15m up/down)`),
  Politics 0.01 (elections 0.05 as `Politics (elections)`), Economics, Culture, Weather and Mentions
  0.01, Finance and Tech 0.05; Sports, Combos and Other 0.05, Geopolitics 0 as before. Before the
  change a subcategory uses its parent category's rate.
- Rebates from the change: `polymarket_rebate(role, taker_fees, tier= | weighted_volume_30d=)`,
  `polymarket_rebate_tier()` and `pmfees polymarket-rebate`. Taker tiers None/Gold/Platinum/Diamond/
  Obsidian/Onyx (0/10/25/40/50/60%), maker tiers None/Tier 1-4 (0/3/7/10/15% of the taker fees the
  maker fills generated); Combos and fee-free fills earn no maker rebate. Earlier rebate programs are
  not modelled (`ValueError` for an earlier `at`).
- `weighted_volume(fills)`: shares × price × (1 − price), the measure the tiers use.
- `fee()` details for polymarket.com now include `fill_time` and `rate_period`; `source_url` and
  `rates_as_of` are those of the period the fill falls in.

## 0.2.0 (2026-11-14)

- `fill_fees()`: the fee for a list of fills. By default (`same_order=True`) the fills are one
  Kalshi order: each fill is rounded up to a whole centicent, and Kalshi's per-order fee accumulator
  refunds that rounding in centicent steps, so the total converges to one equivalent fill
  ([Fee Rounding](https://docs.kalshi.com/getting_started/fee_rounding.md)). `same_order=False`
  rounds each fill on its own with no refund, for fills from different orders. Polymarket US and
  polymarket.com always round each fill on its own. Returns `FillFees` with per-fill results,
  rebates and a JSON-ready `breakdown()`.
- Kalshi per-series fees: `fee(..., series="KXMLBGAME")`, `break_even(..., series=...)` and
  `pmfees kalshi --series`. M and maker fees come from `src/pmfees/data/kalshi_series.json`, built
  from Kalshi's Get Series List (`fee_type`, `fee_multiplier`) on 2026-11-14: the 195 of 16,442
  series that differ from the standard. Event and market tickers resolve to their series; unlisted
  tickers are standard, with a note. `fee_type` follows the fee schedule (7.7.26, 2026-07-07):
  makers pay 0.25 × the taker fee on `quadratic_with_maker_fees`, 0.5 × on
  `quadratic_with_combo_maker_fees`, nothing on `quadratic`.
- `kalshi_series()`, `load_kalshi_series()` (or `PMFEES_KALSHI_SERIES_FILE`) and
  `scripts/update_kalshi_series.py` to rebuild or `--check` the series file.

## 0.1.1 (2026-11-11)

- `contracts` must match the platform's order size step: whole contracts on Kalshi, 0.01 on
  Polymarket US, at most 6 decimals on polymarket.com. Other sizes raise `ValueError`
  (0.1.0 computed a fee for e.g. 1.5 Kalshi contracts).
- README: limitations (Polymarket US futures that trade whole contracts only are not detected).

## 0.1.0 (2026-11-11)

First release.

- `fee()` and `break_even()` for Kalshi, Polymarket US and polymarket.com, with each platform's own
  formula and rounding (Kalshi: fee + position cost rounded up to a whole centicent).
- `pmfees` command line tool with `--json` and `--break-even`.
- Rates in `src/pmfees/data/prediction_market_fees.json`, with `as_of` and `source_url` per platform;
  results carry the platform's `rates_as_of`, and Kalshi results the fee schedule version.
