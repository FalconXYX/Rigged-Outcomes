// npm test: src/lib/format.ts, how the site writes odds, in plain Node, which strips the file's types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fmtOdds } from "../src/lib/format.ts";

test("fmtOdds: whole percents, a tenth only above 99 and under 1", () => {
  const said = { 94.4: "94%", 44.83: "45%", 98.6: "99%", 1.4: "1%", 99: "99%", 99.04: "99%", 99.93: "99.9%", 99.97: "100%", 1: "1%", 0.96: "1%", 0.44: "0.4%", 0: "0%" };
  for (const [v, words] of Object.entries(said)) assert.equal(fmtOdds(Number(v)), words, v);
  assert.equal(fmtOdds(null), "—");
});
