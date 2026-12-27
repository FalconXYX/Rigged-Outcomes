// npm test: src/views/timeline/stats.ts, the figures under the Timeline, in plain Node, which strips the file's types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { computeTimelineStats } from "../src/views/timeline/stats.ts";

const whale = (t, dollar, profit) => ({ t, dollar, profit });
const tl = { threshold: 1000, totalVolume: 4100, totalMarketWinnings: 1000, whales: [whale(10, 1000, 200), whale(20, 3000, 300)], crowdRows: { t: [10, 20, 30], d: [40, null, 60] }, winnerRows: { t: [10, 20, 30], p: [200, 300, 500] } };

test("computeTimelineStats: the whole market, and a span with both its ends in it", () => {
  const { whaleVolume, whaleCount, whaleSharePct, whaleWinPct, crowdCount, crowdAvgBet } = computeTimelineStats(tl, null);
  assert.deepEqual([whaleVolume, whaleCount, Math.round(whaleSharePct), whaleWinPct, crowdCount, crowdAvgBet], [4000, 2, 98, 50, 3, 50]);
  const part = computeTimelineStats(tl, { start: 20, end: 30 });
  assert.deepEqual([part.totalVolume, part.whaleCount, part.whaleWinPct, part.crowdCount, part.crowdAvgBet], [3060, 1, 37.5, 2, 60]);
});
