/**
 * pmfees: exact trading fees for Kalshi, Polymarket US and polymarket.com.
 *
 * All rates, tiers, multipliers and rounding rules come from the rate files bundled from the Python
 * package, or from your own copy through `parseRates()`.
 */
export { breakEven, fee, fillFees, platformKey, PLATFORMS, polymarketRebate, polymarketRebateTier } from "./core.js";
export { weightedVolume } from "./core.js";
export type { Amount, BreakEven, BreakEvenOptions, FeeOptions, FeeResult, FillFees, FillInput } from "./core.js";
export type { FillOptions, Platform, Rebate, RebateOptions, Role, Side, When } from "./core.js";
export { defaultRates, parseRates, RatesError } from "./rates.js";
export type { GlobalPeriod, Kalshi, PolymarketGlobal, PolymarketUs, Rates, RebateTier, Rounding } from "./rates.js";
export type { UsPeriod, UsTier } from "./rates.js";
export { defaultKalshiSeries, kalshiSeries, parseKalshiSeries } from "./series.js";
export type { KalshiSeries, KalshiSeriesTable } from "./series.js";
export { VERSION as version } from "./data.js";
