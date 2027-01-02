// The fee rates, read from prediction_market_fees.json. Nothing in this package hardcodes a rate.
// Port of src/pmfees/rates.py. Every number is a decimal string, exactly as the file writes it.

import { RATES_JSON } from "./data.js";
import { Dec, type Mode, negate, parseDec, quantize, sub, ZERO, cmp, dec } from "./decimal.js";
import { freeze, get, guarded, has, list, number, nonNegative, object, parseFile, show, str } from "./json.js";
import { JsonNumber, type Obj, RatesError } from "./json.js";
import { repr, words } from "./text.js";
import { Instant, parseIso } from "./time.js";

export { RatesError };

const ROUNDING_WORDS = {
  up: "rounded up",
  half_even: "rounded half to even (banker's rounding)",
  half_up: "rounded half up",
} as const;
const BASIS = "fee_plus_position_cost";

export interface Rounding {
  readonly decimals: number;
  readonly mode: keyof typeof ROUNDING_WORDS;
  readonly note: string;
  /** `fee_plus_position_cost` (Kalshi): the balance change is rounded, not the fee alone. */
  readonly basis: typeof BASIS | null;
}

export interface UsTier {
  readonly number: number;
  readonly below: string | null;
  readonly theta: string;
}

/** A polymarket.com rebate tier by 30-day weighted volume (shares × price × (1 − price)). */
export interface RebateTier {
  readonly name: string;
  readonly minimum: string;
  readonly below: string | null;
  /** Share of the taker fees the tier pays back, e.g. "0.15" for 15%. */
  readonly rebate: string;
}

/** polymarket.com rates in force from `effective` (null: before the first dated change). */
export interface GlobalPeriod {
  readonly effective: string | null;
  readonly sourceUrl: string;
  readonly asOf: string;
  readonly rates: Readonly<Record<string, string>>;
  readonly notes: readonly string[];
  readonly rateLabels: Readonly<Record<string, string>>;
  readonly takerRebateTiers: readonly RebateTier[];
  readonly makerRebateTiers: readonly RebateTier[];
  readonly noMakerRebateCategories: readonly string[];
  readonly summary: string;
}

/** Polymarket US taker tiers in force from `effective` (null: before the first dated change). */
export interface UsPeriod {
  readonly effective: string | null;
  readonly sourceUrl: string;
  readonly asOf: string;
  readonly tiers: readonly UsTier[];
  readonly newAccountTheta: string;
  readonly newAccountNote: string;
  /** Flat taker coefficient for orders placed through the API (null: no separate API rate). */
  readonly apiTheta: string | null;
  readonly notes: readonly string[];
  readonly summary: string;
}

export interface PolymarketGlobal {
  readonly name: string;
  readonly sourceUrl: string;
  readonly formula: string;
  /** Rates before the first entry in `schedule`. */
  readonly rates: Readonly<Record<string, string>>;
  readonly rounding: Rounding;
  readonly makerRebateShare: Readonly<Record<string, string>>;
  readonly notes: readonly string[];
  /** Date these rates were last checked against `sourceUrl`. */
  readonly asOf: string;
  readonly schedule: readonly GlobalPeriod[];
  /** Oldest fill time the file has rates for (null: the file sets no limit). */
  readonly ratesFrom: string | null;
}

export interface PolymarketUs {
  readonly name: string;
  readonly sourceUrl: string;
  readonly effective: string;
  readonly formula: string;
  /** Tiers before the first entry in `schedule`. */
  readonly tiers: readonly UsTier[];
  readonly newAccountTheta: string;
  readonly newAccountNote: string;
  readonly makers: string;
  readonly rounding: Rounding;
  readonly notes: readonly string[];
  readonly asOf: string;
  readonly schedule: readonly UsPeriod[];
  /** Oldest order time the file has rates for (null: the file sets no limit). */
  readonly ratesFrom: string | null;
}

export interface Kalshi {
  readonly name: string;
  readonly sourceUrl: string;
  readonly sourceDate: string;
  readonly formula: string;
  readonly takerRate: string;
  readonly makerRate: string;
  readonly multipliers: readonly string[];
  readonly rounding: Rounding;
  readonly roundingSourceUrl: string | null;
  readonly notes: readonly string[];
  readonly asOf: string;
  /** Version of the Kalshi fee schedule, for example "7.7.26". */
  readonly version: string;
}

export interface Rates {
  readonly asOf: string;
  readonly polymarketGlobal: PolymarketGlobal;
  readonly polymarketUs: PolymarketUs;
  readonly kalshi: Kalshi;
}

/** `value` rounded by the platform's rule. `positionCost` and `side` matter for Kalshi's basis only. */
export function applyRounding(r: Rounding, value: Dec, positionCost: Dec = ZERO, side = "buy"): Dec {
  const mode: Mode = r.mode;
  if (r.basis !== BASIS) return quantize(value, -r.decimals, mode);
  // trade_fee = ceil_6dp(model_fee); aligned_change = floor(revenue - trade_fee);
  // fee = revenue - aligned_change, revenue negative on buys.
  const tradeFee = mode === "up" ? quantize(value, -6, "ceiling") : value;
  const revenue = side === "sell" ? positionCost : negate(positionCost);
  return sub(revenue, quantize(sub(revenue, tradeFee), -r.decimals, mode === "up" ? "floor" : mode));
}

export function describeRounding(r: Rounding): string {
  const unit =
    r.decimals === 2 ? "the cent" : r.decimals === 4 ? "a whole centicent ($0.0001)" : `${r.decimals} decimals`;
  if (r.basis === BASIS) {
    return `${ROUNDING_WORDS[r.mode]} so that fee + position cost (buy) or proceeds − fee (sell) is ${unit}`;
  }
  return `${ROUNDING_WORDS[r.mode]} to ${unit}`;
}

/** The last period in `schedule` that has started at `when`, else `base`. */
export function periodAt<P extends { effective: string | null }>(base: P, schedule: readonly P[], when: Instant): P {
  let current = base;
  for (const p of schedule) {
    if (p.effective !== null && when.us >= (parseIso(p.effective) as bigint)) current = p;
  }
  return current;
}

const amount = (v: unknown, where: string) => number(v, where).toString();
const notes = (obj: Obj) => (has(obj, "notes") ? list(obj.notes).map(show) : []);
const mapping = <T>(v: unknown, value: (x: unknown, key: string) => T): Record<string, T> =>
  Object.fromEntries(Object.entries(object(v)).map(([k, x]) => [k, value(x, k)]));

function effective(value: unknown, where: string): string {
  const text = show(value).trim();
  const us = parseIso(text);
  // Python's rate file reader takes "Z" but not "z".
  if (typeof us !== "bigint" || text.endsWith("z")) {
    throw new RatesError(`${where}: not an ISO 8601 time with a timezone: ${repr(text)}`);
  }
  return new Instant(us).iso();
}

function ordered(periods: { effective: string | null }[], when: string, where: string): void {
  const last = periods.at(-1)?.effective;
  if (last && (parseIso(when) as bigint) <= (parseIso(last) as bigint)) {
    throw new RatesError(`${where}: schedule must be ordered by effective time`);
  }
}

function ratesFrom(obj: Obj, where: string, schedule: readonly { effective: string | null }[]): string | null {
  const value = obj.rates_from ?? null;
  if (value === null) return null;
  const when = effective(value, `${where}.rates_from`);
  const first = schedule[0]?.effective;
  if (first && (parseIso(when) as bigint) > (parseIso(first) as bigint)) {
    throw new RatesError(`${where}.rates_from: must not be later than the first change in schedule`);
  }
  return when;
}

function rebateTiers(raw: unknown, where: string): RebateTier[] {
  if (raw === undefined || raw === null) return [];
  const items = list(raw);
  const tiers: RebateTier[] = [];
  let minimum = ZERO;
  items.forEach((item, i) => {
    const w = `${where}[${i}]`;
    const t = object(item);
    const below = get(t, "below", w);
    const b = below === null ? null : number(below, w);
    if (b !== null && cmp(b, minimum) <= 0) throw new RatesError(`${w}: tiers must be ordered by volume`);
    tiers.push({
      name: show(get(t, "name", w)),
      minimum: minimum.toString(),
      below: b === null ? null : b.toString(),
      rebate: amount(get(t, "rebate", w), w),
    });
    if (b === null && i !== items.length - 1) throw new RatesError(`${w}: only the last tier can have below = null`);
    minimum = b ?? minimum;
  });
  if (tiers.length && tiers.at(-1)?.below !== null) {
    throw new RatesError(`${where}: the last tier must have below = null`);
  }
  return tiers;
}

function usTiers(raw: unknown, where: string): UsTier[] {
  const tiers: UsTier[] = [];
  list(raw ?? []).forEach((item, i) => {
    const w = `${where}[${i}]`;
    const t = object(item);
    const below = get(t, "below", w);
    const b = below === null ? null : number(below, w);
    const previous = tiers.at(-1);
    if (previous && (previous.below === null || (b !== null && cmp(b, dec(previous.below)) <= 0))) {
      throw new RatesError(`${w}: tiers must be ordered by volume`);
    }
    tiers.push({ number: i + 1, below: b === null ? null : b.toString(), theta: amount(get(t, "theta", w), w) });
  });
  if (!tiers.length || tiers.at(-1)?.below !== null) {
    throw new RatesError(`${where}: the last tier must have below = null`);
  }
  return tiers;
}

/** The file states the coefficient as text, e.g. "Θ = 0.0695 for the first 7 days". */
function newAccountTheta(text: string, where: string): string {
  for (const word of words(text.replaceAll("=", " "))) {
    const d = parseDec(word);
    if (d !== null) return nonNegative(d, where, word).toString();
  }
  throw new RatesError(`${where}: no coefficient found in ${repr(text)}`);
}

function rounding(value: unknown, where: string): Rounding {
  const obj = object(value);
  const mode = get(obj, "mode", where);
  if (typeof mode !== "string" || !Object.hasOwn(ROUNDING_WORDS, mode)) {
    throw new RatesError(`${where}: unknown rounding mode ${repr(mode)}`);
  }
  const decimals = get(obj, "decimals", where);
  if (!(decimals instanceof JsonNumber) || !decimals.integer || cmp(decimals.value, ZERO) < 0) {
    throw new RatesError(`${where}: decimals must be a non-negative integer`);
  }
  const basis = obj.basis ?? null;
  if (basis !== null && basis !== BASIS) throw new RatesError(`${where}: unknown rounding basis ${repr(basis)}`);
  return {
    decimals: Number(decimals.value.toString()),
    mode: mode as Rounding["mode"],
    note: str(obj, "note"),
    basis,
  };
}

function globalSchedule(raw: unknown): GlobalPeriod[] {
  const periods: GlobalPeriod[] = [];
  list(raw ?? []).forEach((item, i) => {
    const w = `polymarket_global.schedule[${i}]`;
    const e = object(item);
    const when = effective(get(e, "effective", w), `${w}.effective`);
    ordered(periods, when, w);
    periods.push({
      effective: when,
      sourceUrl: show(get(e, "source_url", w)),
      asOf: str(e, "as_of"),
      rates: mapping(get(e, "rates", w), (r, c) => amount(r, `${w}.rates.${c}`)),
      notes: notes(e),
      rateLabels: mapping(e.rate_labels ?? {}, show),
      takerRebateTiers: rebateTiers(e.taker_rebate_tiers_30d_weighted_volume_usd, `${w}.taker_rebate_tiers`),
      makerRebateTiers: rebateTiers(e.maker_rebate_tiers_30d_weighted_volume_usd, `${w}.maker_rebate_tiers`),
      noMakerRebateCategories: list(e.no_maker_rebate_categories ?? []).map(show),
      summary: str(e, "summary"),
    });
  });
  return periods;
}

function usSchedule(raw: unknown, theta: string, note: string): UsPeriod[] {
  const periods: UsPeriod[] = [];
  list(raw ?? []).forEach((item, i) => {
    const w = `polymarket_us.schedule[${i}]`;
    const e = object(item);
    const when = effective(get(e, "effective", w), `${w}.effective`);
    ordered(periods, when, w);
    // A period without its own new_accounts keeps the earlier rule.
    if (has(e, "new_accounts")) {
      note = show(e.new_accounts);
      theta = newAccountTheta(note, `${w}.new_accounts`);
    }
    const api = e.api_taker_theta ?? null;
    periods.push({
      effective: when,
      sourceUrl: show(get(e, "source_url", w)),
      asOf: str(e, "as_of"),
      tiers: usTiers(get(e, "taker_tiers_30d_volume_usd", w), `${w}.taker_tiers_30d_volume_usd`),
      newAccountTheta: theta,
      newAccountNote: note,
      apiTheta: api === null ? null : amount(api, `${w}.api_taker_theta`),
      notes: notes(e),
      summary: str(e, "summary"),
    });
  });
  return periods;
}

function build(data: Obj): Rates {
  const g = object(get(data, "polymarket_global", "root"));
  const us = object(get(data, "polymarket_us", "root"));
  const k = object(get(data, "kalshi", "root"));
  const tiers = usTiers(
    get(us, "taker_tiers_30d_volume_usd", "polymarket_us"),
    "polymarket_us.taker_tiers_30d_volume_usd",
  );
  const newAccounts = show(get(us, "new_accounts", "polymarket_us"));
  const theta = newAccountTheta(newAccounts, "polymarket_us.new_accounts");
  const kalshiRounding = object(get(k, "rounding", "kalshi"));
  const asOf = show(get(data, "as_of", "root"));
  const globalPeriods = globalSchedule(g.schedule);
  const usPeriods = usSchedule(us.schedule, theta, newAccounts);
  const dated = (obj: Obj) => (obj.as_of ? show(obj.as_of) : asOf);
  const text = (obj: Obj, key: string, where: string) => show(get(obj, key, where));

  return {
    asOf,
    polymarketGlobal: {
      name: text(g, "name", "polymarket_global"),
      sourceUrl: text(g, "source_url", "polymarket_global"),
      formula: text(g, "formula", "polymarket_global"),
      rates: mapping(get(g, "rates", "polymarket_global"), (r, c) => amount(r, `polymarket_global.rates.${c}`)),
      rounding: rounding(get(g, "rounding", "polymarket_global"), "polymarket_global.rounding"),
      makerRebateShare: mapping(g.maker_rebate_share ?? {}, (r, c) =>
        amount(r, `polymarket_global.maker_rebate_share.${c}`),
      ),
      notes: notes(g),
      asOf: dated(g),
      schedule: globalPeriods,
      ratesFrom: ratesFrom(g, "polymarket_global", globalPeriods),
    },
    polymarketUs: {
      name: text(us, "name", "polymarket_us"),
      sourceUrl: text(us, "source_url", "polymarket_us"),
      effective: str(us, "effective"),
      formula: text(us, "formula", "polymarket_us"),
      tiers,
      newAccountTheta: theta,
      newAccountNote: newAccounts,
      makers: str(us, "makers"),
      rounding: rounding(get(us, "rounding", "polymarket_us"), "polymarket_us.rounding"),
      notes: notes(us),
      asOf: dated(us),
      schedule: usPeriods,
      ratesFrom: ratesFrom(us, "polymarket_us", usPeriods),
    },
    kalshi: {
      name: text(k, "name", "kalshi"),
      sourceUrl: text(k, "source_url", "kalshi"),
      sourceDate: str(k, "source_date"),
      formula: text(k, "formula", "kalshi"),
      takerRate: amount(get(k, "taker_rate", "kalshi"), "kalshi.taker_rate"),
      makerRate: amount(get(k, "maker_rate", "kalshi"), "kalshi.maker_rate"),
      multipliers: list(get(k, "multipliers", "kalshi")).map((m) => amount(m, "kalshi.multipliers")),
      rounding: rounding(kalshiRounding, "kalshi.rounding"),
      roundingSourceUrl: has(kalshiRounding, "source_url") ? show(kalshiRounding.source_url) : null,
      notes: notes(k),
      asOf: dated(k),
      version: str(k, "version"),
    },
  };
}

/**
 * Rates from the text of a `prediction_market_fees.json`, to use newer rates than the bundled ones:
 * pass the result as the `rates` option. It takes the text, not a parsed object, because
 * `JSON.parse` would turn the numbers into binary floating point.
 */
export function parseRates(json: string, label = "<memory>"): Rates {
  const data = parseFile(json, label);
  return guarded(label, () => freeze(build(data)));
}

let cached: Rates | undefined;

/** The bundled rates, used when no `rates` option is given. */
export function defaultRates(): Rates {
  cached ??= parseRates(RATES_JSON, "bundled prediction_market_fees.json");
  return cached;
}
