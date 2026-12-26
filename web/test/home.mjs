// npm test: the home page's own rules, in plain Node, which strips the files' types: src/views/home/ranking.ts, the
// markets a topic and the filters leave, and src/views/home/reading.ts, what a card's chart answers to the pointer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { filterMarkets, inTopic, parseTopic } from "../src/views/home/ranking.ts";
import { readAt } from "../src/views/home/reading.ts";

test("topics: a market is under its own, one without any under All alone, and the filters hold in both", () => {
  const markets = [
    { name: "a", topic: "tech", correctOutcome: "Yes", flaggedAccounts: 2 },
    { name: "b", topic: "tech", correctOutcome: "No", flaggedAccounts: 0 },
    { name: "c", topic: "world", correctOutcome: "Yes", flaggedAccounts: 1 },
    { name: "d", topic: null, correctOutcome: "Yes", flaggedAccounts: 0 },
    { name: "e", correctOutcome: "Yes", flaggedAccounts: null }, // from before the data had topics
  ];
  const names = (topic, filters = { resolved: "any", flagged: false }) => inTopic(filterMarkets(markets, filters), topic).map((m) => m.name).join("");
  assert.equal(names(null), "abcde");
  assert.equal(names("tech"), "ab");
  assert.equal(names("culture"), "");
  assert.equal(names(null, { resolved: "yes", flagged: true }), "ac");
  assert.equal(names("tech", { resolved: "no", flagged: false }), "b");
  assert.equal(parseTopic("tech"), "tech");
  for (const s of [undefined, "", "sports"]) assert.equal(parseTopic(s), null, String(s)); // All
});

test("readAt: the nearest bet within 12 px, the one on top of a tie, else the nearest odds point", () => {
  const bet = (id, x, y, hi = false) => ({ id, x, y, r: 4, t: x, v: 1, hi });
  const chart = {
    width: 100,
    bottom: 80,
    dots: [bet("left", 20, 20), bet("right", 30, 20), bet("under", 60, 60), bet("over", 60, 60, true)],
    line: [0, 40, 100].map((x) => ({ x, y: 30, t: x, odds: x / 2 })),
  };
  const at = (x, y, ...hidden) => readAt(chart, x, y, new Set(hidden));
  assert.equal(at(24, 20).bet.id, "left");
  assert.equal(at(26, 20).bet.id, "right");
  assert.equal(at(60, 50).bet.id, "over");
  assert.equal(at(60, 50, "hi").bet.id, "under"); // a hidden series doesn't answer
  assert.deepEqual(at(60, 47), chart.line[1]); // 13 px from the bets
  assert.deepEqual(at(24, 20, "whale"), chart.line[1]);
  assert.equal(at(60, 47, "odds"), null);
  for (const [x, y] of [[-13, 40], [113, 40], [50, -1], [50, 93]]) assert.equal(at(x, y), null, `${x}, ${y} is off the chart`);
});
