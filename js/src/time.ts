// Fill and order times. Held in microseconds, as Python's datetime does: a Date only has
// milliseconds, and a fill just before a dated change must not move onto it.

import { repr, short, strip } from "./text.js";

const DATE = String.raw`(\d{4})-(\d\d)-(\d\d)`;
const TIME = String.raw`(\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?`;
const OFFSET = String.raw`([Zz]|([+-])(\d\d)(?::?(\d\d))?)`;
const ISO = new RegExp(`^${DATE}(?:[Tt ]${TIME}${OFFSET}?)?$`);

/** Epoch microseconds of a UTC time, or null for a date that does not exist. */
function micros(y: number, mo: number, d: number, h: number, mi: number, s: number, us: number): bigint | null {
  const date = new Date(0);
  date.setUTCFullYear(y, mo - 1, d); // Date.UTC() would read the years 0-99 as 1900-1999
  date.setUTCHours(h, mi, s, 0);
  const real = y >= 1 && date.getUTCMonth() === mo - 1 && date.getUTCDate() === d && h < 24 && mi < 60 && s < 60;
  return real ? BigInt(date.getTime()) * 1000n + BigInt(us) : null;
}

const FIRST = micros(1, 1, 1, 0, 0, 0, 0) as bigint;
const LAST = micros(9999, 12, 31, 23, 59, 59, 999999) as bigint;
const inRange = (us: bigint) => us >= FIRST && us <= LAST;
const outOfRange = (text: string) =>
  new RangeError(`at ${text} is outside the range that can be converted to UTC (years 0001 to 9999)`);

/**
 * Epoch microseconds of an ISO 8601 time, "naive" when it has no offset, or null when `text` is not
 * a time. Accepted: `YYYY-MM-DD`, then `T` or a space, `HH:MM`, optionally `:SS` and a fraction,
 * then `Z`, `±HH`, `±HHMM` or `±HH:MM`.
 */
export function parseIso(text: string): bigint | "naive" | null {
  const m = ISO.exec(text);
  if (!m) return null;
  const [, y, mo, d, h = "00", mi = "00", s = "00", frac = "", zone, sign = "+", offH = "00", offM = "00"] = m;
  const us = Number(frac.slice(0, 6).padEnd(6, "0"));
  const local = micros(Number(y), Number(mo), Number(d), Number(h), Number(mi), Number(s), us);
  if (local === null || Number(offH) > 23 || Number(offM) > 59) return null;
  if (zone === undefined) return "naive";
  const offset = BigInt(Number(offH) * 60 + Number(offM)) * 60_000_000n;
  const utc = sign === "-" ? local + offset : local - offset;
  if (!inRange(utc)) {
    const fraction = us ? "." + String(us).padStart(6, "0") : "";
    throw outOfRange(`${y}-${mo}-${d}T${h}:${mi}:${s}${fraction}${sign}${offH}:${offM}`);
  }
  return utc;
}

export class Instant {
  constructor(readonly us: bigint) {}

  private split(): [Date, bigint] {
    const fraction = ((this.us % 1_000_000n) + 1_000_000n) % 1_000_000n;
    return [new Date(Number((this.us - fraction) / 1000n)), fraction];
  }

  /** 2026-11-26T08:00:00Z, with six decimals when there is a fraction. */
  iso(): string {
    const [date, fraction] = this.split();
    const dot = fraction ? "." + String(fraction).padStart(6, "0") : "";
    return `${date.toISOString().slice(0, 19)}${dot}Z`;
  }

  /** 2026-11-26 02:45 UTC */
  utcText(): string {
    const [date] = this.split();
    return `${date.getUTCFullYear()}-${date.toISOString().slice(5, 16).replace("T", " ")} UTC`;
  }
}

/** `at` as an instant; null and undefined are now. */
export function instant(at: unknown): Instant {
  if (at === undefined || at === null) return new Instant(BigInt(Date.now()) * 1000n);
  if (at instanceof Instant) return at;
  if (typeof at === "string") {
    const text = short(strip(at), "at");
    const us = parseIso(text);
    if (us === null) {
      throw new RangeError(`at must be an ISO 8601 time, e.g. 2026-11-21T08:00:00Z; got ${repr(text)}`);
    }
    if (us === "naive") {
      throw new RangeError("at needs a timezone (e.g. 2026-11-21T08:00:00Z); naive times are ambiguous");
    }
    return new Instant(us);
  }
  if (!(at instanceof Date)) throw new TypeError("at must be a Date or an ISO 8601 string");
  if (Number.isNaN(at.getTime())) throw new RangeError("at is an invalid Date");
  const us = BigInt(at.getTime()) * 1000n;
  if (!inRange(us)) throw outOfRange(at.toISOString());
  return new Instant(us);
}
