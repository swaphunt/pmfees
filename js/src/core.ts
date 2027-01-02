// Fee and break-even calculations. Port of src/pmfees/core.py: the same checks in the same order,
// the same decimal operations in the same order. Change both together.

import { add, cmp, Dec, dec, div, HUNDRED, isMultiple, mul, negate, ONE, parseDec } from "./decimal.js";
import { quantize, sub, ZERO } from "./decimal.js";
import { freeze } from "./json.js";
import { applyRounding, defaultRates, describeRounding, periodAt } from "./rates.js";
import type { GlobalPeriod, Rates, RebateTier, Rounding, UsPeriod } from "./rates.js";
import { defaultKalshiSeries, type KalshiSeries } from "./series.js";
import { repr, short, strip } from "./text.js";
import { instant, type Instant } from "./time.js";

export type Platform = "kalshi" | "polymarket-us" | "polymarket";
export type Side = "buy" | "sell";
export type Role = "maker" | "taker";
/** A price, count or USD amount. A string is exact; a number means what `String(number)` shows. */
export type Amount = string | number | bigint;
/** A fill time: a Date, or an ISO 8601 string with an offset (`2026-11-21T08:00Z`). */
export type When = Date | string;

export const PLATFORMS: readonly Platform[] = Object.freeze(["kalshi", "polymarket-us", "polymarket"]);

const ALIASES = new Map<string, Platform>([
  ["kalshi", "kalshi"],
  ["polymarket-us", "polymarket-us"],
  ["polymarket_us", "polymarket-us"],
  ["pm-us", "polymarket-us"],
  ["polymarket", "polymarket"],
  ["polymarket.com", "polymarket"],
  ["polymarket-global", "polymarket"],
  ["polymarket_global", "polymarket"],
]);

const DISPLAY_NAMES = { kalshi: "Kalshi", "polymarket-us": "Polymarket US", polymarket: "polymarket.com" };
const MIN_TICK = dec("0.0001"); // smallest price step on any of the platforms
// A number closer than this to a multiple of MIN_TICK is that multiple: 1 - 0.93 is 0.07.
const FLOAT_NOISE = dec("1e-9");
const KALSHI_PRICE_STEP = dec("0.0001"); // Kalshi prices have at most 4 decimals
const MAX_AMOUNT = dec("1e15");
const DATED: readonly Platform[] = ["polymarket", "polymarket-us"];
const AT_KALSHI = "at only applies to polymarket and polymarket-us; Kalshi has one rate set";

/** Smallest order size step per platform; sources are in src/pmfees/core.py. */
const CONTRACT_STEP = {
  kalshi: [dec("0.01"), "steps of 0.01 contracts on markets with fractional trading, e.g. 1.55"],
  "polymarket-us": [dec("0.01"), "steps of 0.01 contracts, e.g. 153.84"],
  polymarket: [dec("0.000001"), "up to 6 decimals, e.g. 19.2307"],
} as const;

export interface FeeOptions {
  /** Changes the cash flow only; the fee formulas are symmetric. Default "buy". */
  side?: Side;
  /** polymarket-us: 1-4, "new" (first 7 days) or "api". Default: Tier 1, the highest. */
  tier?: number | string | null;
  /** Default false. */
  maker?: boolean;
  /** polymarket: the market category (required). */
  category?: string | null;
  /** kalshi: the multiplier M. Default 1 for takers, 0 for makers. */
  multiplier?: Amount | null;
  /** kalshi: a series, event or market ticker, or a `KalshiSeries`. Instead of `multiplier`. */
  series?: string | KalshiSeries | null;
  /** polymarket-us: trailing 30-day taker volume in USD. Instead of `tier`. */
  volume30d?: Amount | null;
  /** polymarket: the fill time. polymarket-us: the order time. Default now. */
  at?: When | null;
  /** Rates from `parseRates()`. Default: the bundled rates. */
  rates?: Rates | null;
}

export interface BreakEvenOptions extends FeeOptions {
  /** Price step of the exit price. Default "0.01". */
  tick?: Amount;
}

export interface FillOptions extends FeeOptions {
  /** Treat the fills as one order (Kalshi's fee accumulator, Polymarket US's cap). Default true. */
  sameOrder?: boolean;
}

/** A fill: `[price, contracts]`, or an object with optional `maker` and `at`. */
export type FillInput =
  | readonly [Amount, Amount]
  | { readonly price: Amount; readonly contracts: Amount; readonly maker?: boolean | null; readonly at?: When | null };

/** A fee in USD with everything that went into it. Money is in decimal strings. */
export interface FeeResult {
  readonly platform: Platform;
  readonly platformName: string;
  readonly side: Side;
  readonly role: Role;
  readonly price: string;
  readonly contracts: string;
  /** The coefficient in coefficient × C × p × (1 − p), multipliers included. */
  readonly coefficient: string;
  /** Exact fee before the platform's rounding. */
  readonly rawFee: string;
  /** Fee after the platform's rounding: what you pay. */
  readonly fee: string;
  readonly rounding: string;
  readonly formula: string;
  readonly sourceUrl: string;
  /** Date these rates were last checked against `sourceUrl`. */
  readonly ratesAsOf: string;
  readonly details: Readonly<Record<string, string>>;
  readonly notes: readonly string[];
  /** contracts × price, before fees. */
  readonly tradeValue: string;
  /** The fee as a percentage of the trade value, not rounded. */
  readonly feePctOfTradeValue: string;
  /** Signed cash for the trade including the fee: negative when you pay. */
  readonly cashFlow: string;
}

export interface BreakEven {
  readonly platformName: string;
  readonly side: Side;
  readonly contracts: string;
  readonly entryPrice: string;
  readonly entryFee: string;
  /** First price on the tick grid where the round trip is above 0 after fees (null: none). */
  readonly exitPrice: string | null;
  readonly exitFee: string | null;
  /** exitPrice − entryPrice (positive for a buy, negative for a sell). */
  readonly move: string | null;
  readonly moveCents: string | null;
  readonly profitAtExit: string | null;
  readonly tick: string;
}

export interface FillFees {
  readonly platformName: string;
  readonly side: Side;
  /** One result per fill; its `fee` is that fill rounded on its own. */
  readonly fills: readonly FeeResult[];
  /** Taken off each fill's rounded fee by the per-order rule. */
  readonly rebates: readonly string[];
  /** Net fee per fill. */
  readonly fees: readonly string[];
  /** True when a per-order rule was applied (Kalshi or Polymarket US). */
  readonly sameOrder: boolean;
  /** Kalshi: rounding still held in the accumulator after the last fill. */
  readonly unrebatedRounding: string;
  /** Total fee for all fills. */
  readonly fee: string;
  readonly rawFee: string;
  readonly contracts: string;
  readonly tradeValue: string;
  readonly cashFlow: string;
}

export interface Rebate {
  readonly role: Role;
  readonly tier: RebateTier;
  /** The tier's share of the taker fees. */
  readonly rate: string;
  readonly takerFees: string;
  /** Exact rebate in USD (Polymarket documents no rounding for rebates). */
  readonly rebate: string;
  readonly basis: string;
  readonly sourceUrl: string;
  readonly ratesAsOf: string;
  readonly notes: readonly string[];
}

/** A misspelled option would otherwise be ignored and give the fee for the default. */
function options<T>(value: T | undefined, allowed: readonly (keyof T & string)[]): Partial<T> {
  if (value === undefined) return {};
  const proto: unknown = typeof value === "object" && value !== null ? Object.getPrototypeOf(value) : "";
  if (proto !== null && Object.getPrototypeOf(proto) !== null) {
    throw new TypeError("options must be a plain object, e.g. { side: \"sell\" }");
  }
  for (const key of Object.keys(value as object)) {
    if (!(allowed as readonly string[]).includes(key)) {
      throw new TypeError(`unknown option ${repr(key)}; use: ${allowed.join(", ")}`);
    }
  }
  return value as Partial<T>;
}

const FEE_OPTIONS = [
  "side",
  "tier",
  "maker",
  "category",
  "multiplier",
  "series",
  "volume30d",
  "at",
  "rates",
] as const;

function flag(value: unknown, what: string): boolean {
  if (typeof value !== "boolean") {
    throw new RangeError(`${what} must be true or false, not ${value === null ? "null" : typeof value}`);
  }
  return value;
}

function num(value: unknown, what: string): Dec {
  if (value instanceof Dec) {
    short(value.toString(), what);
    return value;
  }
  if (typeof value === "boolean") throw new TypeError(`${what} must be a number`);
  if (typeof value === "object" && value !== null) {
    throw new TypeError(`${what} must be a string, number or bigint`);
  }
  const text = short(strip(String(value)), what);
  const d = parseDec(text);
  if (d === null) {
    const shown = [...text].slice(0, 40).join("");
    throw new RangeError(`${what} must be a plain number such as 1000 or 0.5, not ${repr(shown)}`);
  }
  if (d === "nonfinite") throw new RangeError(`${what} must be finite`);
  return d;
}

function amount(value: unknown, what: string): Dec {
  const d = num(value, what);
  if (cmp(d, MAX_AMOUNT) > 0) throw new RangeError(`${what} must be at most 1,000,000,000,000,000`);
  return d;
}

/** `d` (`value` as a decimal) on the price grid, if `value` is a number within noise of it. */
function withoutFloatNoise(value: unknown, d: Dec): Dec {
  const inside = (x: Dec) => cmp(x, ZERO) > 0 && cmp(x, ONE) < 0;
  if (typeof value !== "number" || !inside(d)) return d;
  const near = quantize(d, -4, "half_even");
  const noise = cmp(near, d) !== 0 && cmp(sub(d, near), FLOAT_NOISE) < 0 && cmp(sub(near, d), FLOAT_NOISE) < 0;
  // Without trailing zeros, as the shortest string: 0.07, not 0.0700.
  return noise && inside(near) ? dec(near.toString().replace(/0+$/, "")) : d;
}

function priceOf(value: unknown, what = "price"): Dec {
  const p = withoutFloatNoise(value, num(value, what));
  if (!(cmp(ONE, p) > 0 && cmp(p, ZERO) > 0)) {
    throw new RangeError(`${what} must be between 0 and 1 (exclusive), in dollars`);
  }
  if (cmp(p, MIN_TICK) < 0) {
    throw new RangeError(`${what} must be at least ${MIN_TICK} (the smallest price step on these platforms)`);
  }
  return p;
}

// Without this a time before the rates in the file would silently get the oldest ones.
function checkRatesFrom(ratesFrom: string | null, when: Instant, platform: Platform): void {
  if (ratesFrom !== null && when.us < instant(ratesFrom).us) {
    throw new RangeError(
      `the rates file has no ${DISPLAY_NAMES[platform]} rates before ${instant(ratesFrom).utcText()}; ` +
        `at is ${when.utcText()}`,
    );
  }
}

/** The canonical platform name for a name or alias, e.g. "polymarket.com" → "polymarket". */
export function platformKey(platform: string): Platform {
  if (typeof platform !== "string") throw new TypeError("platform must be a string");
  const key = ALIASES.get(strip(short(platform, "platform")).toLowerCase());
  if (key === undefined) {
    throw new RangeError(`unknown platform ${repr(platform)}; use one of: ${PLATFORMS.join(", ")}`);
  }
  return key;
}

function usTier(us: UsPeriod, tier: unknown, volume30d: unknown, firstChange: string | null): [Dec, string] {
  if (tier != null && volume30d != null) throw new RangeError("give either tier or volume30d, not both");
  if (volume30d != null) {
    const volume = amount(volume30d, "volume30d");
    if (cmp(volume, ZERO) < 0) throw new RangeError("volume30d must be >= 0");
    for (const t of us.tiers) {
      if (t.below === null || cmp(volume, dec(t.below)) < 0) {
        return [dec(t.theta), `Tier ${t.number} (30-day taker volume $${volume.toString(true)})`];
      }
    }
  }
  if (tier == null) {
    const first = us.tiers[0] as UsPeriod["tiers"][number];
    return [dec(first.theta), `Tier ${first.number} (default: the highest coefficient)`];
  }
  // String(["2"]) is "2", which would price an array as Tier 2.
  if (typeof tier === "object") throw new TypeError("tier must be a number or a string");
  const name = typeof tier === "string" ? strip(short(tier, "tier")).toLowerCase() : "";
  if (name === "new" || name === "new-account" || name === "new_account") {
    return [dec(us.newAccountTheta), `New account (${us.newAccountNote})`];
  }
  if (name === "api") {
    if (us.apiTheta === null) {
      const when = firstChange !== null && us.effective === null ? ` before ${instant(firstChange).utcText()}` : "";
      throw new RangeError(`the rates file has no separate Polymarket US API rate for orders${when}`);
    }
    return [dec(us.apiTheta), "API (flat, any volume)"];
  }
  const digits = strip(
    strip(String(tier))
      .toLowerCase()
      .replace(/^tier/, "")
      .replace(/^t/, ""),
  );
  const n = /^[+-]?\d+(_\d+)*$/.test(digits) ? Number(digits.replaceAll("_", "")) : 0;
  const found = us.tiers.find((t) => t.number === n);
  if (found) return [dec(found.theta), `Tier ${found.number}`];
  const valid = [...us.tiers.map((t) => String(t.number)), "new", ...(us.apiTheta !== null ? ["api"] : [])];
  throw new RangeError(`unknown Polymarket US tier ${repr(tier)}; use one of: ${valid.join(", ")}`);
}

const parentCategory = (name: string) => strip(name.split("(", 1)[0] as string);

/**
 * [category, rate, note]. A subcategory such as `Politics (elections)` falls back to its parent in a
 * period that does not list it, but only when `known` (every period's categories) has it.
 */
function globalCategory(
  period: GlobalPeriod,
  category: unknown,
  known: readonly string[],
  labels: ReadonlyMap<string, string>,
): [string, Dec, string | null] {
  const rates = new Map(Object.entries(period.rates));
  const subs = new Map(
    known.filter((n) => !rates.has(n) && rates.has(parentCategory(n))).map((n) => [n.toLowerCase(), n]),
  );
  const valid = [...rates.keys(), ...subs.values()].join(", ");
  if (category == null) throw new RangeError(`polymarket.com needs a category; one of: ${valid}`);
  if (typeof category !== "string") throw new TypeError("category must be a string");
  let wanted = strip(short(category, "category")).toLowerCase();
  for (const [name, label] of labels) {
    if (strip(label).toLowerCase() === wanted) {
      wanted = name.toLowerCase();
      break;
    }
  }
  for (const [name, rate] of rates) {
    if (name.toLowerCase() === wanted) return [name, dec(rate), null];
  }
  const sub = subs.get(wanted);
  if (sub !== undefined) {
    const parent = parentCategory(sub);
    const note = `${strip(category)} uses the ${parent} rate in this period (no separate rate).`;
    return [parent, dec(rates.get(parent) as string), note];
  }
  throw new RangeError(`unknown polymarket.com category ${repr(category)}; use one of: ${valid}`);
}

/** `globalCategory` with the names and labels of every period in the rates file. */
function categoryOf(r: Rates, period: GlobalPeriod, category: unknown): [string, Dec, string | null] {
  const { schedule } = r.polymarketGlobal;
  const labels = new Map([...schedule, period].flatMap((x) => Object.entries(x.rateLabels)));
  const known = [...new Set([basePeriods(r).global, ...schedule].flatMap((x) => Object.keys(x.rates)))];
  return globalCategory(period, category, known, labels);
}

function periodLabel(effective: string | null, first: string | null): string {
  if (effective !== null) return `from ${instant(effective).utcText()}`;
  return first !== null ? `before ${instant(first).utcText()}` : "current";
}

const basePeriods = (r: Rates) => {
  const g = r.polymarketGlobal;
  const us = r.polymarketUs;
  const global: GlobalPeriod = {
    effective: null,
    sourceUrl: g.sourceUrl,
    asOf: g.asOf,
    rates: g.rates,
    notes: g.notes,
    rateLabels: {},
    takerRebateTiers: [],
    makerRebateTiers: [],
    noMakerRebateCategories: [],
    summary: "",
  };
  const usPeriod: UsPeriod = {
    effective: null,
    sourceUrl: us.sourceUrl,
    asOf: us.asOf,
    tiers: us.tiers,
    newAccountTheta: us.newAccountTheta,
    newAccountNote: us.newAccountNote,
    apiTheta: null,
    notes: us.notes,
    summary: "",
  };
  return { global, us: usPeriod };
};

function isSeries(value: unknown): value is KalshiSeries {
  const s = value as Partial<KalshiSeries>;
  const texts = [s.ticker, s.feeType, s.multiplier, s.makerShare];
  return texts.every((text) => typeof text === "string") && typeof s.listed === "boolean";
}

/** Options inside the module: `at` may already be an `Instant`, and nothing is typed yet. */
type Resolved = Partial<Omit<FeeOptions, "at">> & { at?: unknown };

/** One priced order, before its numbers are written as strings. */
interface Priced {
  platform: Platform;
  side: Side;
  role: Role;
  price: Dec;
  contracts: Dec;
  coefficient: Dec;
  raw: Dec;
  fee: Dec;
  tradeValue: Dec;
  cashFlow: Dec;
  rounding: string;
  formula: string;
  sourceUrl: string;
  ratesAsOf: string;
  details: Record<string, string>;
  notes: string[];
}

function priced(platform: string, price: unknown, contracts: unknown, o: Resolved): Priced {
  const { side = "buy", tier, maker = false, category, multiplier, series, volume30d, at } = o;
  const r = o.rates ?? defaultRates();
  const key = platformKey(platform);
  const p = priceOf(price);
  if (key === "kalshi" && !isMultiple(p, KALSHI_PRICE_STEP)) {
    throw new RangeError(
      `price must have at most 4 decimals on kalshi (steps of ${KALSHI_PRICE_STEP}); ` +
        "give the price of each fill, and use fillFees() for several fills",
    );
  }
  const c = amount(contracts, "contracts");
  flag(maker, "maker");
  if (cmp(c, ZERO) <= 0) throw new RangeError("contracts must be > 0");
  const [step, stepText] = CONTRACT_STEP[key];
  if (cmp(c, step) < 0 || !isMultiple(c, step)) {
    throw new RangeError(`contracts must be a multiple of ${step} on ${key} (${stepText})`);
  }
  if (side !== "buy" && side !== "sell") throw new RangeError("side must be 'buy' or 'sell'");
  if (key !== "polymarket-us" && (tier != null || volume30d != null)) {
    throw new RangeError("tier and volume30d only apply to polymarket-us");
  }
  if (key !== "kalshi" && multiplier != null) throw new RangeError("multiplier only applies to kalshi");
  if (key !== "kalshi" && series != null) throw new RangeError("series only applies to kalshi");
  if (key !== "polymarket" && category != null) {
    throw new RangeError("category only applies to polymarket (polymarket.com)");
  }
  if (key === "kalshi" && at != null) throw new RangeError(AT_KALSHI);

  const role: Role = maker ? "maker" : "taker";
  const details: Record<string, string> = {};
  const notes: string[] = [];
  let coefficient: Dec;
  let rounding: Rounding;
  let formula: string;
  let sourceUrl: string;
  let asOf: string;

  if (key === "kalshi") {
    const k = r.kalshi;
    let s: KalshiSeries | null = null;
    let m: Dec;
    let base: Dec;
    if (series != null) {
      if (multiplier != null) throw new RangeError("give either series or multiplier, not both");
      const table = defaultKalshiSeries();
      if (typeof series !== "string" && !isSeries(series)) {
        throw new TypeError("series must be a ticker string or a KalshiSeries");
      }
      s = typeof series === "string" ? table.lookup(series) : series;
      if (maker && !s.listed && s.ticker.startsWith("KXMVE")) {
        throw new RangeError(
          `${s.ticker} is not in kalshi_series.json (${table.asOf}), and Kalshi combos (KXMVE...) ` +
            "have their own maker fee; pass the full series ticker, e.g. KXMVECROSSCATEGORY",
        );
      }
      m = dec(s.multiplier);
      base = maker ? mul(dec(k.takerRate), dec(s.makerShare)) : dec(k.takerRate);
      details.series = s.ticker;
      details.seriesFeeType = s.listed ? s.feeType : `${s.feeType} (not listed: standard)`;
      details.seriesAsOf = table.asOf;
      if (!s.listed) {
        notes.push(
          `${s.ticker} is not among the ${Object.keys(table.series).length} non-standard series in ` +
            `kalshi_series.json (${table.asOf}), so the standard structure ` +
            `(${s.feeType}, M = ${s.multiplier}) is assumed.`,
        );
      }
      if (maker && cmp(dec(s.makerShare), ZERO) === 0) {
        notes.push(`Series ${s.ticker} has no maker fees (fee_type ${s.feeType}).`);
      }
    } else {
      m = multiplier == null ? (maker ? ZERO : ONE) : num(multiplier, "multiplier");
      base = dec(maker ? k.makerRate : k.takerRate);
    }
    if (!k.multipliers.some((x) => cmp(m, dec(x)) === 0)) {
      const hint = maker ? "; for combo maker fees pass series, e.g. KXMVECROSSCATEGORY" : "";
      throw new RangeError(
        `unknown Kalshi series multiplier ${m}; the rates file lists: ${k.multipliers.join(", ")}${hint}`,
      );
    }
    coefficient = mul(m, base);
    details.baseRate = base.toString();
    details.multiplier = m.toString();
    if (k.version) details.feeScheduleVersion = k.version;
    if (maker && multiplier == null && s === null) {
      notes.push(
        "Kalshi maker multiplier defaults to 0; pass multiplier: 1 for markets with maker fees, " +
          "or series to look it up.",
      );
    }
    ({ rounding, formula, sourceUrl, asOf } = k);
  } else if (key === "polymarket-us") {
    const us = r.polymarketUs;
    const when = instant(at);
    checkRatesFrom(us.ratesFrom, when, key);
    const period = periodAt(basePeriods(r).us, us.schedule, when);
    const firstChange = us.schedule[0]?.effective ?? null;
    const [theta, label] = usTier(period, tier, volume30d, firstChange);
    details.tier = label;
    details.theta = theta.toString();
    details.orderTime = when.iso();
    details.ratePeriod = periodLabel(period.effective, firstChange);
    if (maker) {
      coefficient = ZERO;
      notes.push(`Makers: ${us.makers}. Maker rebates are not modelled.`);
    } else {
      coefficient = theta;
    }
    ({ rounding, formula } = us);
    sourceUrl = period.sourceUrl;
    asOf = period.asOf || us.asOf;
  } else {
    const g = r.polymarketGlobal;
    const when = instant(at);
    checkRatesFrom(g.ratesFrom, when, key);
    const period = periodAt(basePeriods(r).global, g.schedule, when);
    const [name, rate, note] = categoryOf(r, period, category);
    details.category = name;
    details.categoryRate = rate.toString();
    details.fillTime = when.iso();
    details.ratePeriod = periodLabel(period.effective, g.schedule[0]?.effective ?? null);
    if (note) notes.push(note);
    if (maker) {
      coefficient = ZERO;
      notes.push("polymarket.com: makers are never charged fees.");
    } else {
      coefficient = rate;
    }
    notes.push("Each market's own feeSchedule is authoritative; series can differ from the category rate.");
    ({ rounding, formula } = g);
    sourceUrl = period.sourceUrl;
    asOf = period.asOf || g.asOf;
  }

  const raw = mul(mul(mul(coefficient, c), p), sub(ONE, p));
  // Kalshi rounds the balance change (fee + position cost); the others round the fee alone.
  const fee = applyRounding(rounding, raw, mul(c, p), side);
  const tradeValue = mul(c, p);
  return {
    platform: key,
    side,
    role,
    price: p,
    contracts: c,
    coefficient,
    raw,
    fee,
    tradeValue,
    cashFlow: side === "buy" ? negate(add(tradeValue, fee)) : sub(tradeValue, fee),
    rounding: describeRounding(rounding),
    formula,
    sourceUrl,
    ratesAsOf: asOf || r.asOf,
    details,
    notes,
  };
}

function result(x: Priced): FeeResult {
  return freeze({
    platform: x.platform,
    platformName: DISPLAY_NAMES[x.platform],
    side: x.side,
    role: x.role,
    price: x.price.toString(),
    contracts: x.contracts.toString(),
    coefficient: x.coefficient.toString(),
    rawFee: x.raw.toString(),
    fee: x.fee.toString(),
    rounding: x.rounding,
    formula: x.formula,
    sourceUrl: x.sourceUrl,
    ratesAsOf: x.ratesAsOf,
    details: x.details,
    notes: x.notes,
    tradeValue: x.tradeValue.toString(),
    feePctOfTradeValue: mul(div(x.fee, x.tradeValue), HUNDRED).toString(),
    cashFlow: x.cashFlow.toString(),
  });
}

/**
 * Trading fee for one order. `price` is the price of the contract you trade, in dollars
 * (0 < price < 1). polymarket needs a `category`. Makers pay no fee on the Polymarket platforms.
 */
export function fee(platform: string, price: Amount, contracts: Amount, opts?: FeeOptions): FeeResult {
  return result(priced(platform, price, contracts, options<FeeOptions>(opts, FEE_OPTIONS)));
}

/**
 * The smallest price move that puts a round trip in profit after the fees on both orders: opens
 * `contracts` at `price` and closes them at a later price on the `tick` grid, with the same options.
 */
export function breakEven(platform: string, price: Amount, contracts: Amount, opts?: BreakEvenOptions): BreakEven {
  const { tick = "0.01", ...rest } = options<BreakEvenOptions>(opts, [...FEE_OPTIONS, "tick"]);
  const o: Resolved = { ...rest, rates: rest.rates ?? defaultRates() };
  // Both orders use the rates in force at one time.
  if (o.at == null && DATED.includes(platformKey(platform))) o.at = instant(undefined);
  const t = withoutFloatNoise(tick, num(tick, "tick"));
  if (cmp(t, MIN_TICK) < 0) {
    throw new RangeError(`tick must be at least ${MIN_TICK} (the smallest price step on these platforms)`);
  }
  if (cmp(t, ONE) >= 0) throw new RangeError("tick must be less than 1 (prices run from 0 to 1)");
  if (platformKey(platform) === "kalshi" && !isMultiple(t, KALSHI_PRICE_STEP)) {
    throw new RangeError(`tick must be a multiple of ${KALSHI_PRICE_STEP} on kalshi`);
  }

  const entry = priced(platform, price, contracts, o);
  const side = entry.side;
  const exitSide: Side = side === "buy" ? "sell" : "buy";
  const step = side === "buy" ? t : negate(t);
  const found = (exit: { q: Dec; fee: Dec; profit: Dec } | null): BreakEven => {
    const move = exit ? sub(exit.q, entry.price) : null;
    return freeze({
      platformName: DISPLAY_NAMES[entry.platform],
      side,
      contracts: entry.contracts.toString(),
      entryPrice: entry.price.toString(),
      entryFee: entry.fee.toString(),
      exitPrice: exit?.q.toString() ?? null,
      exitFee: exit?.fee.toString() ?? null,
      move: move?.toString() ?? null,
      moveCents: move ? mul(move, HUNDRED).toString() : null,
      profitAtExit: exit?.profit.toString() ?? null,
      tick: t.toString(),
    });
  };
  for (let q = add(entry.price, step); cmp(ONE, q) > 0 && cmp(q, ZERO) > 0; q = add(q, step)) {
    const exit = priced(platform, q, contracts, { ...o, side: exitSide });
    const profit = add(entry.cashFlow, exit.cashFlow);
    if (cmp(profit, ZERO) > 0) return found({ q, fee: exit.fee, profit });
  }
  return found(null);
}

function fill(item: unknown, i: number): { price: unknown; contracts: unknown; maker: boolean | null; at: unknown } {
  if (Array.isArray(item)) {
    if (item.length === 2) return { price: item[0], contracts: item[1], maker: null, at: null };
  } else if (typeof item === "object" && item !== null) {
    if (!("price" in item && "contracts" in item)) {
      throw new RangeError(`fill ${i}: needs 'price' and 'contracts'`);
    }
    const { price, contracts, maker = null, at = null } = item as Record<string, unknown>;
    if (maker !== null && typeof maker !== "boolean") {
      throw new RangeError(`fill ${i}: 'maker' must be true or false`);
    }
    return { price, contracts, maker, at };
  }
  throw new RangeError(`fill ${i}: expected [price, contracts] or an object with price and contracts`);
}

const total = (values: readonly Dec[]) => values.reduce(add, ZERO);
// Python's max() and min(): the first argument when the two are equal, which keeps its exponent.
const larger = (a: Dec, b: Dec) => (cmp(b, a) > 0 ? b : a);
const smaller = (a: Dec, b: Dec) => (cmp(b, a) < 0 ? b : a);

/**
 * Fee per fill, summed. By default the fills are one order: Kalshi's fee accumulator refunds the
 * per-fill rounding, and Polymarket US caps the total at the rounded cumulative fee. Pass
 * `sameOrder: false` for fills from different orders. polymarket.com has no per-order rule.
 */
export function fillFees(platform: string, fills: Iterable<FillInput>, opts?: FillOptions): FillFees {
  const { sameOrder = true, ...rest } = options<FillOptions>(opts, [...FEE_OPTIONS, "sameOrder"]);
  const r = rest.rates ?? defaultRates();
  const key = platformKey(platform);
  const maker = flag(rest.maker === undefined ? false : rest.maker, "maker");
  flag(sameOrder, "sameOrder");
  const accumulate = sameOrder && key === "kalshi";
  const capUs = sameOrder && key === "polymarket-us";
  if (rest.at != null && key === "kalshi") throw new RangeError(AT_KALSHI);
  const defaultAt: unknown = rest.at != null || !DATED.includes(key) ? rest.at : instant(undefined);
  const results: Priced[] = [];
  let i = 0;
  for (const item of fills) {
    const x = fill(item, i);
    if (x.at !== null && key === "kalshi") throw new RangeError(`fill ${i}: ${AT_KALSHI}`);
    try {
      results.push(
        priced(key, x.price, x.contracts, {
          ...rest,
          maker: x.maker ?? maker,
          at: x.at ?? defaultAt,
          rates: r,
        }),
      );
    } catch (error) {
      if (error instanceof RangeError) throw new RangeError(`fill ${i}: ${error.message}`, { cause: error });
      throw error;
    }
    i++;
  }
  const first = results[0];
  if (first === undefined) throw new RangeError("fills must not be empty");
  if (capUs && new Set(results.map((x) => x.details.orderTime)).size > 1) {
    throw new RangeError(
      "fills of one Polymarket US order share one order time (at); " +
        "pass sameOrder: false for fills from different orders",
    );
  }

  const rebates: Dec[] = results.map(() => ZERO);
  let held = ZERO;
  if (capUs) {
    // Each fill is charged its banker's-rounded fee, cut so the order's running total never exceeds
    // the banker's rounding of the cumulative exact fee.
    let cumulative = ZERO;
    let charged = ZERO;
    results.forEach((x, n) => {
      cumulative = add(cumulative, x.raw);
      const room = sub(applyRounding(r.polymarketUs.rounding, cumulative), charged);
      const rebate = larger(sub(x.fee, larger(room, ZERO)), ZERO);
      rebates[n] = rebate;
      charged = add(charged, sub(x.fee, rebate));
    });
  } else if (accumulate) {
    // Each fill's rounding goes into the order's accumulator, which is refunded in steps of the
    // balance precision, never more than the fill's fee.
    results.forEach((x, n) => {
      const tradeFee = quantize(x.raw, -6, "up");
      held = add(held, larger(sub(x.fee, tradeFee), ZERO));
      const rebate = quantize(smaller(held, x.fee), -r.kalshi.rounding.decimals, "down");
      rebates[n] = rebate;
      held = sub(held, rebate);
    });
  }
  const fees = results.map((x, n) => sub(x.fee, rebates[n] as Dec));
  const feeTotal = total(fees);
  const tradeValue = total(results.map((x) => x.tradeValue));
  const side = first.side;
  return freeze({
    platformName: DISPLAY_NAMES[key],
    side,
    fills: results.map(result),
    rebates: rebates.map(String),
    fees: fees.map(String),
    sameOrder: accumulate || capUs,
    unrebatedRounding: held.toString(),
    fee: feeTotal.toString(),
    rawFee: total(results.map((x) => x.raw)).toString(),
    contracts: total(results.map((x) => x.contracts)).toString(),
    tradeValue: tradeValue.toString(),
    cashFlow: sub(mul(tradeValue, side === "buy" ? negate(ONE) : ONE), feeTotal).toString(),
  });
}

/**
 * polymarket.com weighted volume: the sum of shares × price × (1 − price) over `fills`, which the
 * rebate tiers from 2026-11-20 23:59 UTC are measured in.
 */
export function weightedVolume(fills: Iterable<FillInput>): string {
  let sum = ZERO;
  let i = 0;
  for (const item of fills) {
    const x = fill(item, i);
    const p = priceOf(x.price, `fill ${i}: price`);
    const c = amount(x.contracts, `fill ${i}: contracts`);
    if (cmp(c, ZERO) <= 0) throw new RangeError(`fill ${i}: contracts must be > 0`);
    sum = add(sum, mul(mul(c, p), sub(ONE, p)));
    i++;
  }
  return sum.toString();
}

function rebatePeriod(role: unknown, at: unknown, rates: Rates): [GlobalPeriod, readonly RebateTier[]] {
  if (role !== "maker" && role !== "taker") throw new RangeError("role must be 'maker' or 'taker'");
  const when = instant(at);
  const schedule = rates.polymarketGlobal.schedule;
  checkRatesFrom(rates.polymarketGlobal.ratesFrom, when, "polymarket");
  const period = periodAt(basePeriods(rates).global, schedule, when);
  const tiers = role === "maker" ? period.makerRebateTiers : period.takerRebateTiers;
  if (!tiers.length) {
    const later = schedule
      .map((p) => instant(p.effective))
      .filter((effective) => effective.us > when.us);
    const since = later[0] ? ` from ${later[0].utcText()}` : "";
    throw new RangeError(
      `polymarket.com ${role} rebate tiers are only modelled${since}; at ${when.utcText()} ` +
        "Polymarket ran the older programs (category multipliers, daily maker rebate pools)",
    );
  }
  return [period, tiers];
}

function tierByVolume(tiers: readonly RebateTier[], weightedVolume30d: unknown): RebateTier {
  const volume = amount(weightedVolume30d, "weightedVolume30d");
  if (cmp(volume, ZERO) < 0) throw new RangeError("weightedVolume30d must be >= 0");
  return tiers.find((t) => t.below === null || cmp(volume, dec(t.below)) < 0) ?? (tiers.at(-1) as RebateTier);
}

/** The polymarket.com rebate tier for a 30-day weighted volume (see `weightedVolume()`). */
export function polymarketRebateTier(
  role: Role,
  weightedVolume30d: Amount,
  opts?: { at?: When | null; rates?: Rates | null },
): RebateTier {
  const o = options<{ at?: When | null; rates?: Rates | null }>(opts, ["at", "rates"]);
  const [, tiers] = rebatePeriod(role, o.at, o.rates ?? defaultRates());
  return tierByVolume(tiers, weightedVolume30d);
}

export interface RebateOptions {
  /** The tier by name, e.g. "Tier 4" or "Gold". Instead of `weightedVolume30d`. */
  tier?: string | null;
  weightedVolume30d?: Amount | null;
  /** "Combos" and "Geopolitics" earn no maker rebate. A name that `fee()` does not know throws. */
  category?: string | null;
  at?: When | null;
  rates?: Rates | null;
}

/**
 * polymarket.com rebate from 2026-11-20 23:59 UTC: the tier's share of `takerFees`. For `"taker"`
 * those are the fees you paid; for `"maker"` the taker fees your eligible maker fills generated.
 */
export function polymarketRebate(role: Role, takerFees: Amount, opts?: RebateOptions): Rebate {
  const o = options<RebateOptions>(opts, ["tier", "weightedVolume30d", "category", "at", "rates"]);
  const { tier, weightedVolume30d, category } = o;
  const r = o.rates ?? defaultRates();
  const [period, tiers] = rebatePeriod(role, o.at, r);
  if ((tier == null) === (weightedVolume30d == null)) {
    throw new RangeError("give either tier or weightedVolume30d");
  }
  let chosen: RebateTier;
  if (tier != null) {
    if (typeof tier !== "string") throw new TypeError("tier must be a string");
    const key = (name: string) => name.toLowerCase().replaceAll(" ", "");
    const wanted = key(short(tier, "tier"));
    const found = tiers.find((t) => key(t.name) === wanted);
    if (!found) {
      const names = tiers.map((t) => t.name).join(", ");
      throw new RangeError(`unknown ${role} rebate tier ${repr(tier)}; use one of: ${names}`);
    }
    chosen = found;
  } else {
    chosen = tierByVolume(tiers, weightedVolume30d);
  }
  const fees = amount(takerFees, "takerFees");
  if (cmp(fees, ZERO) < 0) throw new RangeError("takerFees must be >= 0");
  // The same names as in fee(): a misspelled one would otherwise get the full rebate.
  const name = category == null ? null : categoryOf(r, period, category)[0];
  const notes: string[] = [];
  let rebate = mul(fees, dec(chosen.rebate));
  const excluded = period.noMakerRebateCategories.map((c) => c.toLowerCase());
  if (role === "maker" && category != null && name !== null && excluded.includes(name.toLowerCase())) {
    rebate = ZERO;
    notes.push(`${strip(category)} fills earn no maker rebates.`);
  }
  let basis: string;
  if (role === "maker") {
    notes.push("Maker fills count only toward the maker tier.");
    basis = "share of the taker fees generated by your eligible maker fills";
  } else {
    notes.push("Taker fills count only toward the taker tier.");
    basis = "share of the taker fees you paid";
  }
  return freeze({
    role,
    tier: chosen,
    rate: chosen.rebate,
    takerFees: fees.toString(),
    rebate: rebate.toString(),
    basis,
    sourceUrl: period.sourceUrl,
    ratesAsOf: period.asOf,
    notes,
  });
}
