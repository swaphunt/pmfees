// Runs the cases of tests/js_parity.py in JavaScript: {rates, cases} on stdin, results on stdout.
import { readFileSync } from "node:fs";
import * as decimal from "../dist/decimal.js";
import * as pmfees from "../dist/index.js";

const failure = (e) => ({ error: e.constructor.name, message: e.message });

function attempt(run) {
  try {
    return run();
  } catch (e) {
    return failure(e);
  }
}

const { rates, cases } = JSON.parse(readFileSync(0, "utf8"));
const loaded = rates.map((text) => attempt(() => pmfees.parseRates(text)));

/** Undo the tags for values that JSON cannot carry. */
function decode(v) {
  if (Array.isArray(v)) return v.map(decode);
  if (typeof v !== "object" || v === null) return v;
  const { $: tag, ...rest } = v;
  if (tag === "nan") return NaN;
  if (tag === "inf") return Infinity;
  if (tag === "-inf") return -Infinity;
  if (tag === "bigint") return BigInt(rest.value);
  if (tag === "date") return new Date(rest.ms);
  if (tag === "rates") return loaded[rest.index];
  return Object.fromEntries(Object.entries(rest).map(([k, x]) => [k, decode(x)]));
}

function arithmetic(op, a, b, mode) {
  const x = decimal.dec(a);
  if (op === "str") return [x.toString(), x.toString(true)];
  if (op === "quantize") return decimal.quantize(x, b, mode).toString();
  const y = decimal.dec(b);
  if (op === "cmp") return decimal.cmp(x, y);
  return decimal[op](x, y).toString();
}

const run = ({ fn, args, opts }) =>
  attempt(() => {
    if (fn === "decimal") return arithmetic(...args);
    if (fn === "parseRates") return loaded[args[0]];
    if (fn === "parseKalshiSeries") return pmfees.parseKalshiSeries(args[0]);
    const values = decode(args);
    const options = opts && Object.keys(opts).length ? [decode(opts)] : [];
    if (options[0]?.rates?.error) return options[0].rates;
    return pmfees[fn](...values, ...options);
  });

process.stdout.write(JSON.stringify(cases.map(run)));
