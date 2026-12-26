// Per-series Kalshi fee structure (kalshi_series.json). Port of src/pmfees/kalshi_series.py.

import { KALSHI_SERIES_JSON } from "./data.js";
import { parseDec } from "./decimal.js";
import { freeze, get, guarded, has, JsonNumber, nonNegative, object, type Obj, parseFile } from "./json.js";
import { RatesError, show, str } from "./json.js";
import { repr, short, strip } from "./text.js";

/** Fee structure of one Kalshi series. */
export interface KalshiSeries {
  readonly ticker: string;
  readonly feeType: string;
  /** The series' fee multiplier M ("1", "0.5" or "0"). */
  readonly multiplier: string;
  /** Maker fee as a share of the taker fee before M: "0", "0.25" or "0.5" (combos). */
  readonly makerShare: string;
  readonly title: string;
  /** False when the ticker is not in the file and the standard structure was assumed. */
  readonly listed: boolean;
}

export interface KalshiSeriesTable {
  /** Date of the Get Series List response the file was built from. */
  readonly asOf: string;
  readonly sourceUrl: string;
  readonly sourceDocUrl: string;
  readonly feeScheduleUrl: string;
  readonly feeScheduleVersion: string;
  readonly feeScheduleDate: string;
  /** Number of series in that response, standard ones included. */
  readonly seriesTotal: number;
  readonly defaultFeeType: string;
  readonly defaultMultiplier: string;
  readonly makerShares: Readonly<Record<string, string>>;
  /** The series that are not standard, by ticker. */
  readonly series: Readonly<Record<string, KalshiSeries>>;
  /**
   * Fee structure for a series, event or market ticker: the longest listed prefix ending at a `-`
   * wins. A ticker that matches nothing gets the standard structure with `listed: false`.
   */
  lookup(ticker: string): KalshiSeries;
}

function amount(value: unknown, where: string): string {
  const d =
    value instanceof JsonNumber ? value.value : typeof value === "string" ? parseDec(strip(value)) : null;
  if (d === null) throw new RatesError(`${where}: expected a number, got ${repr(show(value))}`);
  return nonNegative(d, where, value).toString();
}

function count(value: unknown): number {
  if (value instanceof JsonNumber) return Math.trunc(Number(value.value.toString()));
  if (typeof value === "string" && /^\s*[+-]?\d+(_\d+)*\s*$/.test(value)) return Number(value.replaceAll("_", ""));
  throw new TypeError(`series_total: expected an integer, got ${show(value)}`);
}

function build(data: Obj, label: string): KalshiSeriesTable {
  const makerShares = Object.fromEntries(
    Object.entries(object(data.fee_types)).map(([name, ft]) => [
      name,
      amount(object(ft).maker_share, `${label}: fee_types.${name}`),
    ]),
  );
  const fallback = object(data.default);
  const defaultFeeType = show(get(fallback, "fee_type", label));
  if (!Object.hasOwn(makerShares, defaultFeeType)) {
    throw new RatesError(`${label}: default fee_type ${repr(defaultFeeType)} is not in fee_types`);
  }
  const series = new Map<string, KalshiSeries>();
  for (const [ticker, value] of Object.entries(object(data.series))) {
    const s = object(value);
    const feeType = show(get(s, "fee_type", label));
    if (!Object.hasOwn(makerShares, feeType)) {
      throw new RatesError(`${label}: ${ticker}: fee_type ${repr(feeType)} is not in fee_types`);
    }
    series.set(ticker.toUpperCase(), {
      ticker: ticker.toUpperCase(),
      feeType,
      multiplier: amount(s.multiplier, `${label}: ${ticker}.multiplier`),
      makerShare: makerShares[feeType] as string,
      title: str(s, "title"),
      listed: true,
    });
  }
  const text = (key: string) => show(get(data, key, label));
  const defaultMultiplier = amount(fallback.multiplier, `${label}: default.multiplier`);
  return {
    asOf: text("as_of"),
    sourceUrl: text("source_url"),
    sourceDocUrl: str(data, "source_doc_url"),
    feeScheduleUrl: text("fee_schedule_url"),
    feeScheduleVersion: str(data, "fee_schedule_version"),
    feeScheduleDate: str(data, "fee_schedule_date"),
    seriesTotal: has(data, "series_total") ? count(data.series_total) : 0,
    defaultFeeType,
    defaultMultiplier,
    makerShares,
    series: Object.fromEntries(series),
    lookup(ticker: string): KalshiSeries {
      if (typeof ticker !== "string") throw new TypeError("series ticker must be a string");
      const t = strip(ticker).toUpperCase();
      if (!t) throw new RangeError("series ticker must not be empty");
      short(t, "series ticker");
      for (let probe = t; ; probe = probe.slice(0, probe.lastIndexOf("-"))) {
        const hit = series.get(probe);
        if (hit) return hit;
        if (!probe.includes("-")) break;
      }
      return Object.freeze({
        ticker: t,
        feeType: defaultFeeType,
        multiplier: defaultMultiplier,
        makerShare: makerShares[defaultFeeType] as string,
        title: "",
        listed: false,
      });
    },
  };
}

/** A series table from the text of a `kalshi_series.json`. */
export function parseKalshiSeries(json: string, label = "kalshi_series.json"): KalshiSeriesTable {
  const data = parseFile(json, label);
  return guarded(label, () => freeze(build(data, label)));
}

let cached: KalshiSeriesTable | undefined;

/** The bundled series table, used for the `series` option. */
export function defaultKalshiSeries(): KalshiSeriesTable {
  cached ??= parseKalshiSeries(KALSHI_SERIES_JSON, "bundled kalshi_series.json");
  return cached;
}

/** Fee structure for a Kalshi series, event or market ticker (see `KalshiSeriesTable.lookup`). */
export function kalshiSeries(ticker: string, table?: KalshiSeriesTable): KalshiSeries {
  return (table ?? defaultKalshiSeries()).lookup(ticker);
}
