# pmfees

Exact trading fees for the prediction market platforms **Kalshi**, **Polymarket US** and
**polymarket.com** (international), for Node and the browser. It does the same calculations as the
[Python package pmfees](https://github.com/swaphunt/pmfees).

Node 20 or newer, or a current browser. No dependencies.

```js
import { fee } from "pmfees";

const r = fee("kalshi", "0.50", 100);
console.log(r.fee, r.tradeValue, r.feePctOfTradeValue);
```

```text
1.7500 50.00 3.500
```

Not modelled: Polymarket US combo fees and rebates, polymarket.com per-market `feeSchedule`
exceptions, polymarket.com rebate programs before 2026-11-20 23:59 UTC, and Kalshi's `flat` fee
type. There is no command line tool. The Python package has one.

## Numbers

Money comes out as decimal strings, so `"1.7500"` stays exact. All arithmetic is decimal, with no
floating point.

Prices and counts can be a string, a number or a bigint. A number means the digits `String(number)`
shows, which is how the Python package reads a float. `0.07` is exactly 0.07.

A number given as a price (or `tick`) within 1e-9 of a multiple of 0.0001, the finest price step,
counts as that multiple, so `1 - 0.93` is 0.07 and not 0.06999999999999995. Strings are taken as
written.

## Use

```js
import { breakEven, fee, fillFees } from "pmfees";

const at = "2026-11-26T08:00Z";
console.log(fee("polymarket-us", "0.50", 100, { at }).fee);
console.log(fee("polymarket-us", "0.50", 100, { tier: "api", at }).fee);
console.log(fee("polymarket", "0.25", 100, { category: "Crypto", at: "2026-11-21T00:00Z" }).fee);
console.log(fee("kalshi", "0.50", 100, { maker: true, series: "KXMLBGAME" }).fee);

const b = breakEven("polymarket-us", "0.40", 500, { tier: 2, at });
console.log(b.exitPrice, b.moveCents);

// One Kalshi order filled one contract at a time: the fee accumulator refunds the rounding.
console.log(fillFees("kalshi", Array(5).fill(["0.33", 1])).fee);
```

```text
2.75
1.74
0.18750
0.2188
0.45 5.00
0.0774
```

The platform names are `kalshi`, `polymarket-us` and `polymarket`.

| Option | Platforms | Meaning |
|---|---|---|
| `side` | all | `"buy"` (default) or `"sell"`. It changes the cash flow only. |
| `maker` | all | Maker order. On Kalshi the multiplier then defaults to 0. The Polymarket platforms charge makers no fee. |
| `multiplier` | `kalshi` | Fee multiplier M: 1, 0.5 or 0. |
| `series` | `kalshi` | Series, event or market ticker. Gives M and the maker fee. Use it instead of `multiplier`. |
| `tier` | `polymarket-us` | 1 to 4, `"new"` (first 7 days) or `"api"`. Default 1, the highest coefficient. |
| `volume30d` | `polymarket-us` | 30-day taker volume in USD. Use it instead of `tier`. |
| `category` | `polymarket` | Required, for example `"Crypto"`, `"Sports"` or `"Politics (elections)"`. |
| `at` | `polymarket`, `polymarket-us` | Fill time (polymarket.com) or order time (Polymarket US). It picks the rates in force then. Default now. |
| `rates` | all | Rates from `parseRates()`. |

`breakEven()` also takes `tick`, the price step of the exit price (default `"0.01"`). `fillFees()`
also takes `sameOrder` (default `true`). Pass `false` for fills from different orders.

A fill is `[price, contracts]` or an object with `price`, `contracts` and optionally `maker` and
`at`. Other fields of the object are ignored, so you can pass your own trade records. A misspelled
`maker` or `at` is ignored too.

`at` is a `Date` or an ISO 8601 string with an offset: `YYYY-MM-DDTHH:MM`, optionally seconds and a
fraction, then `Z`, `±HH`, `±HHMM` or `±HH:MM`.

The other functions are `weightedVolume()`, `polymarketRebate()`, `polymarketRebateTier()`,
`kalshiSeries()`, `platformKey()`, `defaultRates()`, `parseRates()`, `defaultKalshiSeries()` and
`parseKalshiSeries()`. The formulas and rounding rules are described in the
[Python README](https://github.com/swaphunt/pmfees#the-formulas).

```js
import { polymarketRebate, weightedVolume } from "pmfees";

console.log(weightedVolume([["0.4", 1000]]));
console.log(polymarketRebate("maker", 100, { tier: "Tier 4", at: "2026-11-21T00:00Z" }).rebate);
```

```text
240.00
15.00
```

## Errors

Input that cannot be priced throws. There is no fallback fee. A bad value throws `RangeError`,
including a `maker` or `sameOrder` that is not `true` or `false`. A price or count of the wrong type
and a misspelled option throw `TypeError`. A broken rate file throws `RatesError`, which is a
`RangeError`.

An `at` before the oldest rates in the file (`rates_from`) throws `RangeError`: with the bundled rates,
before 2026-11-14 05:00 UTC on Polymarket US and before 2026-11-08 00:00 UTC on polymarket.com. A rate
file of your own without `rates_from` sets no limit. A Kalshi price with more than 4 decimals also
throws. For an average price over several fills, give the price of each fill to `fillFees()`.

## CommonJS, TypeScript and browsers

The package is an ES module. CommonJS code can `require()` it on Node 20.19 or newer in the 20 line,
and on 22.12 or newer. On older versions use `await import("pmfees")`.

```js
const { fee } = require("pmfees");

console.log(fee("kalshi", "0.50", 1).fee);
```

```text
0.0175
```

Types are included. A TypeScript project that compiles to CommonJS needs TypeScript 5.8 or newer
with `"module": "nodenext"`.

In a browser, use it with a bundler or an import map. It reads no files and uses no Node modules.

## Differences from the Python package

- Names are camelCase, options are an object, and results are plain objects with strings. There is
  no `breakdown()` or `usd`.
- Only ASCII digits are read.
- `at` accepts the formats above. Python also accepts other ISO 8601 forms, such as week dates.
- `PMFEES_RATES_FILE` is not read. Use `parseRates()`.

## Rates

The rates are bundled in the package. Every result has `ratesAsOf`, and `defaultRates()` and
`defaultKalshiSeries()` give the dates and sources. The newest rates in this release:

| Platform | Rates current as of | Source |
|---|---|---|
| Kalshi | 2026-12-25 | <https://kalshi.com/docs/kalshi-fee-schedule.pdf> (version 7.7.26) |
| Kalshi series | 2026-11-14 | [Get Series List](https://docs.kalshi.com/api-reference/market/get-series-list) |
| Polymarket US | 2026-12-21 | <https://docs.polymarket.us/fees> |
| polymarket.com | 2026-12-07 | <https://docs.polymarket.com/programs/fee-and-rebate-changes-november-2026> |

To use newer rates without waiting for a release, download
[`prediction_market_fees.json`](https://github.com/swaphunt/pmfees/blob/main/src/pmfees/data/prediction_market_fees.json)
and pass its text to `parseRates()`:

```js
import { readFileSync } from "node:fs";
import { fee, parseRates } from "pmfees";

const rates = parseRates(readFileSync("prediction_market_fees.json", "utf8"));
fee("kalshi", "0.50", 100, { rates });
```

For a quick check in a browser there is the
[SwapHunt Kalshi vs Polymarket fee calculator](https://swaphunt.dev/tools/kalshi-vs-polymarket-fee-calculator).

## Disclaimer

Fee estimates for information only. The platform's own confirmation is what you pay.

## License

MIT.
