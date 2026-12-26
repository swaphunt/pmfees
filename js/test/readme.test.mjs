// Every example in README.md that is followed by a ```text block must print exactly that.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const readme = readFileSync(root + "README.md", "utf8");
const examples = [...readme.matchAll(/```js\n((?:(?!```)[\s\S])*)```\n\n```text\n([\s\S]*?)```/g)];

test("README has tested examples", () => assert.ok(examples.length >= 4));

examples.forEach(([, code, output], i) => {
  test(`README example ${i + 1} prints what README says`, { skip: code.includes("require(") && !process.features.require_module }, () => {
    const type = code.includes("require(") ? "commonjs" : "module";
    const out = execFileSync(process.execPath, [`--input-type=${type}`, "--eval", code], { cwd: root, encoding: "utf8" });
    assert.equal(out, output);
  });
});
