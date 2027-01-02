// What the Python comparison (tests/js_parity.py) cannot cover: behaviour that only JavaScript has.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as pmfees from "pmfees";

const { breakEven, defaultKalshiSeries, defaultRates, fee, fillFees, parseRates, polymarketRebate } = pmfees;
const root = fileURLToPath(new URL("..", import.meta.url));
const read = (path) => readFileSync(root + path, "utf8");

test("a misspelled option is refused, not ignored", () => {
  for (const call of [
    () => fee("polymarket-us", "0.5", 100, { volume_30d: 60000 }),
    () => fee("kalshi", "0.5", 100, { Maker: true }),
    () => breakEven("kalshi", "0.5", 100, { ticks: "0.01" }),
    () => fillFees("kalshi", [["0.5", 1]], { same_order: false }),
    () => polymarketRebate("maker", 100, { tier: "Tier 4", weighted_volume_30d: 1 }),
  ]) {
    assert.throws(call, { name: "TypeError", message: /^unknown option/ });
  }
});

test("options must be a plain object", () => {
  for (const options of ["sell", null, [], 1, new Map([["maker", true]])]) {
    assert.throws(() => fee("kalshi", "0.5", 100, options), { name: "TypeError" });
  }
  assert.equal(fee("kalshi", "0.5", 100, Object.assign(Object.create(null), { side: "sell" })).side, "sell");
});

test("money is decimal strings, and a result is plain frozen data", () => {
  const r = fee("kalshi", "0.33", 7);
  assert.equal(r.fee, "0.1084");
  assert.equal(r.rawFee, "0.108339");
  assert.deepEqual(JSON.parse(JSON.stringify(r)), r);
  assert.ok(Object.isFrozen(r) && Object.isFrozen(r.details) && Object.isFrozen(r.notes));
});

test("a number means the digits String() shows, a bigint is an integer", () => {
  assert.deepEqual(fee("kalshi", 0.07, 100n), fee("kalshi", "0.07", 100));
  assert.equal(fee("kalshi", 0.5, 100.0).contracts, "100");
});

test("float noise in a number is removed, a string is taken as written", () => {
  const at = "2026-12-01T00:00Z";
  const platforms = [["kalshi", {}], ["polymarket-us", { at }], ["polymarket", { at, category: "Sports" }]];
  const pairs = [];
  for (let c = 1; c < 100; c++) {
    pairs.push([1 - c / 100, String((100 - c) / 100)]);
    if (c < 99) {
      pairs.push([c / 100 + 0.01, String((c + 1) / 100)]);
      pairs.push([(c / 100 + (c + 1) / 100) / 2, String((2 * c + 1) / 200)]);
    }
  }
  for (const [platform, opts] of platforms) {
    for (const [number, text] of pairs) {
      for (const count of [1, 200]) {
        assert.deepEqual(fee(platform, number, count, opts), fee(platform, text, count, opts), `${platform} ${number}`);
      }
    }
  }
  assert.equal(fee("polymarket-us", 0.12345, 100, { at }).price, "0.12345");
  assert.equal(fee("polymarket-us", "0.06999999999999995", 100, { at }).price, "0.06999999999999995");
  for (const price of ["0.06999999999999995", 0.12345]) {
    assert.throws(() => fee("kalshi", price, 100), { name: "RangeError", message: /use fillFees\(\)/ });
  }
  assert.deepEqual(pmfees.breakEven("kalshi", 0.5, 100, { tick: 1 - 0.99 }), pmfees.breakEven("kalshi", "0.5", 100));
});

test("a Date picks the same rates as its ISO text", () => {
  const at = "2026-11-26T02:45:00Z";
  assert.deepEqual(fee("polymarket-us", "0.5", 100, { at: new Date(at) }), fee("polymarket-us", "0.5", 100, { at }));
  assert.throws(() => fee("polymarket-us", "0.5", 100, { at: new Date("never") }), { name: "RangeError" });
});

test("a tier or series of the wrong shape is refused, not guessed at", () => {
  const at = "2026-12-01T00:00Z";
  for (const tier of [["2"], [2], [[4]], {}]) {
    assert.throws(() => fee("polymarket-us", "0.5", 10, { tier, at }), { name: "TypeError" });
  }
  for (const series of [{ ticker: "KXMLBGAME", multiplier: "1" }, ["KXMLBGAME"], 5]) {
    assert.throws(() => fee("kalshi", "0.5", 10, { series }), { name: "TypeError" });
  }
});

test("a time before the rates in the file and an unknown rebate category are refused", () => {
  const at = "2025-12-25T12:00:00Z";
  assert.throws(() => fee("polymarket-us", "0.5", 100, { at }), { name: "RangeError", message: /2026-11-14 05:00 UTC/ });
  const pm = { category: "Politics", at };
  assert.throws(() => fee("polymarket", "0.5", 100, pm), { name: "RangeError", message: /2026-11-08 00:00 UTC/ });
  const rebate = { tier: "Tier 4", category: "Combo", at: "2026-12-01T00:00Z" };
  assert.throws(() => pmfees.polymarketRebate("maker", 100, rebate), { name: "RangeError", message: /unknown/ });
});

test("a year before 1000 has four digits in an error", () => {
  for (const year of ["0001", "0999"]) {
    const at = `${year}-01-01T00:00Z`;
    const message = new RegExp(`; at is ${year}-01-01 00:00 UTC$`);
    assert.throws(() => fee("polymarket-us", "0.5", 100, { at }), { name: "RangeError", message });
  }
});

test("only ASCII digits are read", () => {
  assert.throws(() => fee("kalshi", "0.５", 100), { name: "RangeError" });
  assert.throws(() => fee("polymarket-us", "0.5", 100, { tier: "٢" }), { name: "RangeError" });
});

test("other rates come from parseRates(), and the bundled ones cannot be changed", () => {
  const text = read("../src/pmfees/data/prediction_market_fees.json");
  const rates = parseRates(text.replace(/"taker_rate": [\d.]+/, '"taker_rate": 0.05'));
  assert.equal(fee("kalshi", "0.50", 100, { rates }).fee, "1.2500");
  assert.throws(() => parseRates("{}"), pmfees.RatesError);
  assert.throws(() => {
    defaultRates().kalshi.takerRate = "0";
  }, TypeError);
});

test("the dates of the rates are readable", () => {
  const r = defaultRates();
  const dates = [r.kalshi.asOf, r.polymarketUs.asOf, r.polymarketGlobal.asOf, defaultKalshiSeries().asOf];
  for (const date of dates) assert.match(date, /^\d{4}-\d{2}-\d{2}$/);
  assert.equal(fee("kalshi", "0.5", 1).ratesAsOf, r.kalshi.asOf);
});

test("version matches package.json", () => {
  assert.equal(pmfees.version, JSON.parse(read("package.json")).version);
});

// Node 20.19 and 22.12 are the first versions where require() loads ES modules without a flag.
const [major, minor] = process.versions.node.split(".").map(Number);
const requireEsm = major >= 23 || (major === 22 && minor >= 12) || (major === 20 && minor >= 19);

test("CommonJS can require() it", { skip: !requireEsm }, () => {
  const out = execFileSync(
    process.execPath,
    ["--input-type=commonjs", "--eval", 'console.log(require("pmfees").fee("kalshi", "0.50", 1).fee)'],
    { cwd: root, encoding: "utf8" },
  );
  assert.equal(out, "0.0175\n");
});
