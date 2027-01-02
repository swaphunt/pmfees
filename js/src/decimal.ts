// The parts of Python's decimal module that pmfees uses, under its default context (28 significant
// digits, round half even). Results and their text match decimal.Decimal digit for digit, including
// trailing zeros ("1.7500") and exponent notation ("2.5E+12"). Follows CPython's _pydecimal.py.

const PREC = 28;
const EMAX = 999999;
const ETINY = -999999 - PREC + 1;
const ETOP = EMAX - PREC + 1;

export type Mode = "up" | "down" | "ceiling" | "floor" | "half_up" | "half_even";

export class Dec {
  constructor(
    readonly neg: boolean,
    readonly coef: bigint,
    readonly exp: number,
  ) {}

  /** Number of digits in the coefficient. */
  get digits(): number {
    return this.coef.toString().length;
  }

  /** Exponent of the most significant digit. */
  get adjusted(): number {
    return this.exp + this.digits - 1;
  }

  /** str(Decimal); with `grouped`, format(Decimal, ","). */
  toString(grouped = false): string {
    const text = this.coef.toString();
    const left = this.exp + text.length;
    const point = this.exp <= 0 && left > -6 ? left : 1;
    let int: string;
    let frac = "";
    if (point <= 0) {
      int = "0";
      frac = "." + "0".repeat(-point) + text;
    } else if (point >= text.length) {
      int = text + "0".repeat(point - text.length);
    } else {
      int = text.slice(0, point);
      frac = "." + text.slice(point);
    }
    if (grouped) int = int.replace(/\B(?=(\d{3})+$)/g, ",");
    const e = left === point ? "" : `E${left > point ? "+" : ""}${left - point}`;
    return (this.neg ? "-" : "") + int + frac + e;
  }
}

export const ZERO = new Dec(false, 0n, 0);
export const ONE = new Dec(false, 1n, 0);
export const HUNDRED = new Dec(false, 100n, 0);

/** Decimal(text): null when it is not a number, "nonfinite" for NaN and Infinity. */
export function parseDec(text: string): Dec | "nonfinite" | null {
  const t = text.replaceAll("_", "");
  if (/^[+-]?(inf(inity)?|s?nan\d*)$/i.test(t)) return "nonfinite";
  const m = /^([+-])?(?=\.?\d)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(t);
  if (!m) return null;
  const [, sign, int = "", frac = "", e = "0"] = m;
  const d = new Dec(sign === "-", BigInt(int + frac), Number(e) - frac.length);
  // CPython refuses exponents beyond about 10^18.
  return d.adjusted >= 1e18 || d.exp <= -2e18 ? null : d;
}

/** A number that is known to be valid, such as a string this module wrote itself. */
export function dec(text: string): Dec {
  const d = parseDec(text);
  if (!(d instanceof Dec)) throw new RangeError(`not a finite decimal number: ${text}`);
  return d;
}

/** coef without its last `drop` digits, rounded. */
function shorten(neg: boolean, coef: bigint, drop: number, mode: Mode): bigint {
  let q = 0n;
  let rest = coef;
  let unit: bigint;
  if (drop > coef.toString().length) {
    // All of it is far below half a unit: only "is it zero" still matters.
    rest = coef === 0n ? 0n : 1n;
    unit = 10n;
  } else {
    unit = 10n ** BigInt(drop);
    q = coef / unit;
    rest = coef % unit;
  }
  if (rest === 0n) return q;
  const twice = 2n * rest;
  const away =
    mode === "up" ||
    (mode === "ceiling" && !neg) ||
    (mode === "floor" && neg) ||
    (mode === "half_up" && twice >= unit) ||
    (mode === "half_even" && (twice > unit || (twice === unit && q % 2n === 1n)));
  return away ? q + 1n : q;
}

/** Round a result to the context, as every Python decimal operation does. */
function fix(neg: boolean, coef: bigint, exp: number): Dec {
  if (coef === 0n) return new Dec(neg, 0n, Math.min(Math.max(exp, ETINY), EMAX));
  let least = coef.toString().length + exp - PREC;
  if (least > ETOP) throw new RangeError("decimal overflow");
  least = Math.max(least, ETINY);
  if (exp >= least) return new Dec(neg, coef, exp);
  let q = shorten(neg, coef, least - exp, "half_even");
  if (q.toString().length > PREC) {
    q /= 10n;
    least += 1;
  }
  return new Dec(neg, q, least);
}

function rescale(a: Dec, exp: number, mode: Mode): Dec {
  if (a.coef === 0n) return new Dec(a.neg, 0n, exp);
  if (a.exp >= exp) return new Dec(a.neg, a.coef * 10n ** BigInt(a.exp - exp), exp);
  return new Dec(a.neg, shorten(a.neg, a.coef, exp - a.exp, mode), exp);
}

export function mul(a: Dec, b: Dec): Dec {
  return fix(a.neg !== b.neg, a.coef * b.coef, a.exp + b.exp);
}

export function add(a: Dec, b: Dec): Dec {
  const exp = Math.min(a.exp, b.exp);
  if (a.coef === 0n && b.coef === 0n) return fix(a.neg && b.neg, 0n, exp);
  if (a.coef === 0n || b.coef === 0n) {
    const other = a.coef === 0n ? b : a;
    const r = rescale(other, Math.max(exp, other.exp - PREC - 1), "half_even");
    return fix(r.neg, r.coef, r.exp);
  }
  const [high, low] = a.exp < b.exp ? [b, a] : [a, b];
  // An operand far below the other's last digit only decides the rounding, so it is replaced by
  // a single unit there instead of aligning the two over a huge distance.
  const floor = high.exp + Math.min(-1, high.digits - PREC - 2);
  const tiny = low.digits + low.exp - 1 < floor;
  const lowExp = tiny ? floor : low.exp;
  const lowCoef = tiny ? 1n : low.coef;
  const x = (high.neg ? -high.coef : high.coef) * 10n ** BigInt(high.exp - lowExp);
  const sum = x + (low.neg ? -lowCoef : lowCoef);
  return fix(sum < 0n, sum < 0n ? -sum : sum, lowExp);
}

/** -a. Zero stays positive. */
export function negate(a: Dec): Dec {
  return fix(a.coef !== 0n && !a.neg, a.coef, a.exp);
}

export function sub(a: Dec, b: Dec): Dec {
  return add(a, new Dec(!b.neg, b.coef, b.exp));
}

/** a / b for a non-zero b. */
export function div(a: Dec, b: Dec): Dec {
  const neg = a.neg !== b.neg;
  if (a.coef === 0n) return fix(neg, 0n, a.exp - b.exp);
  const shift = b.digits - a.digits + PREC + 1;
  let exp = a.exp - b.exp - shift;
  const top = shift >= 0 ? a.coef * 10n ** BigInt(shift) : a.coef;
  const bottom = shift >= 0 ? b.coef : b.coef * 10n ** BigInt(-shift);
  let q = top / bottom;
  if (top % bottom !== 0n) {
    if (q % 5n === 0n) q += 1n;
  } else {
    while (exp < a.exp - b.exp && q % 10n === 0n) {
      q /= 10n;
      exp += 1;
    }
  }
  return fix(neg, q, exp);
}

/** a.quantize(Decimal(1).scaleb(exp), rounding=mode). */
export function quantize(a: Dec, exp: number, mode: Mode): Dec {
  const fail = () => new RangeError(`cannot round to ${PREC} digits or fewer`);
  if (exp < ETINY || exp > EMAX) throw fail();
  if (a.coef === 0n) return fix(a.neg, 0n, exp);
  if (a.adjusted > EMAX || a.adjusted - exp + 1 > PREC) throw fail();
  const r = rescale(a, exp, mode);
  if (r.coef !== 0n && (r.adjusted > EMAX || r.digits > PREC)) throw fail();
  return fix(r.neg, r.coef, r.exp);
}

export function cmp(a: Dec, b: Dec): number {
  const sign = (d: Dec) => (d.coef === 0n ? 0 : d.neg ? -1 : 1);
  const s = sign(a);
  if (s !== sign(b)) return s < sign(b) ? -1 : 1;
  if (s === 0) return 0;
  if (a.adjusted !== b.adjusted) return a.adjusted > b.adjusted ? s : -s;
  const exp = Math.min(a.exp, b.exp);
  const x = a.coef * 10n ** BigInt(a.exp - exp);
  const y = b.coef * 10n ** BigInt(b.exp - exp);
  return x === y ? 0 : x > y ? s : -s;
}

/** a % step == 0, for positive a >= step. */
export function isMultiple(a: Dec, step: Dec): boolean {
  const exp = Math.min(a.exp, step.exp);
  return (a.coef * 10n ** BigInt(a.exp - exp)) % (step.coef * 10n ** BigInt(step.exp - exp)) === 0n;
}
