// JSON for the rate files. JSON.parse would turn 0.0695 into a binary float and forget how a number
// was written, so number literals are kept as exact decimals.

import { Dec, dec } from "./decimal.js";
import { repr } from "./text.js";

/** A rate file is missing a field or has a value the package cannot use. */
export class RatesError extends RangeError {
  override name = "RatesError";
}

/** A number literal from a rate file. */
export class JsonNumber {
  constructor(
    readonly value: Dec,
    /** Written without a fraction or exponent. */
    readonly integer: boolean,
  ) {}
}

export type Obj = Record<string, unknown>;

export function parseFile(text: string, label: string): Obj {
  let data: unknown;
  try {
    JSON.parse(text); // the text must be valid before numbers in it are rewritten
    const tagged = text.replace(/"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g, (token) =>
      token.startsWith('"') ? token : `{"\\u0000number":"${token}"}`,
    );
    data = JSON.parse(tagged, (_key, v) => {
      const literal = (v as Obj | null)?.["\0number"];
      if (typeof literal !== "string") return v;
      const integer = /^-?\d+$/.test(literal);
      // Python reads the integer -0 as 0, but keeps the sign of -0.0.
      return new JsonNumber(dec(integer && literal === "-0" ? "0" : literal), integer);
    });
  } catch (error) {
    throw new RatesError(`${label}: not valid JSON (${(error as Error).message})`);
  }
  if (!isObject(data)) throw new RatesError(`${label}: expected a JSON object`);
  return data;
}

function isObject(v: unknown): v is Obj {
  return typeof v === "object" && v !== null && !Array.isArray(v) && !(v instanceof JsonNumber);
}

export function object(v: unknown): Obj {
  if (!isObject(v)) throw new TypeError(`expected an object, got ${show(v)}`);
  return v;
}

export function list(v: unknown): unknown[] {
  if (!Array.isArray(v)) throw new TypeError(`expected a list, got ${show(v)}`);
  return v;
}

export function has(obj: Obj, key: string): boolean {
  return Object.hasOwn(obj, key);
}

export function get(obj: Obj, key: string, where: string): unknown {
  if (!has(obj, key)) throw new RatesError(`${where}: missing field ${repr(key)}`);
  return obj[key];
}

/** str(obj.get(key, "")) */
export function str(obj: Obj, key: string): string {
  return has(obj, key) ? show(obj[key]) : "";
}

export function show(v: unknown): string {
  if (v instanceof JsonNumber) return v.value.toString();
  if (typeof v === "object" && v !== null) throw new TypeError("expected a single value, got an object or a list");
  return String(v);
}

export function nonNegative(d: Dec | "nonfinite", where: string, shown: unknown): Dec {
  if (d === "nonfinite" || (d.neg && d.coef !== 0n)) {
    throw new RatesError(`${where}: must be a finite, non-negative number, got ${show(shown)}`);
  }
  return d;
}

export function number(v: unknown, where: string): Dec {
  if (!(v instanceof JsonNumber)) throw new RatesError(`${where}: expected a number, got ${repr(show(v))}`);
  return nonNegative(v.value, where, v);
}

/** Run a file parser so that any problem with the file's shape is a RatesError. */
export function guarded<T>(label: string, parse: () => T): T {
  try {
    return parse();
  } catch (error) {
    if (error instanceof RatesError) throw error;
    throw new RatesError(`${label}: missing or malformed field (${(error as Error).message})`);
  }
}

export function freeze<T>(value: T): T {
  if (typeof value === "object" && value !== null) Object.values(value).forEach(freeze);
  return Object.freeze(value);
}
