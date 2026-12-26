// npm test: src/views/traders/spectrum.ts, what the Insider score tab reads out of a page's own rubric, in plain Node,
// which strips the file's types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { bandColor, flaggedFrom, startingBands } from "../src/views/traders/spectrum.ts";

const bands = [
  ["Typical", "--c-normal"],
  ["Notable", "--c-notable"],
  ["Unusual", "--c-new"],
  ["Suspicious", "--c-highlight"],
  ["Highly suspicious", "--c-critical"],
].map(([label, color], i) => ({ id: label, label, color, min: 20 * i, max: 20 * i + 20, flagged: i > 2 }));
const rubric = (text) => ({ scale: [0, 100], bands, about: text && { heading: "", text } });

test("startingBands: where the about text starts an account, or nothing when it doesn't say", () => {
  const text =
    "Gemini's answers, weighted, give a base score from 0 to 100. A wallet meeting one cut-off on the Flagged traders tab starts at Unusual, one meeting both at Suspicious, if its full history confirms each (10 or fewer earlier trades). Wallets scoring 60 and up (Suspicious or Highly suspicious) are flagged here.";
  assert.deepEqual(startingBands(rubric(text)).map((b) => b.min), [40, 60]);
  assert.equal(startingBands(rubric("Gemini reads each whale's record.")), null);
  assert.equal(startingBands(rubric()), null);
});

test("the five bands take the site's five steps, and flagged starts at the first flagged one", () => {
  assert.deepEqual(bands.map(bandColor), [1, 2, 3, 4, 5].map((n) => `var(--c-band-${n})`));
  assert.equal(bandColor({ color: "--c-whale" }), "var(--c-whale)");
  assert.equal(flaggedFrom(rubric()), 60);
});
