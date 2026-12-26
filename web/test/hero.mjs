// npm test: src/views/home/heroScene.ts, where the hero's picture puts its big dots, in plain Node, which strips the
// file's types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { place } from "../src/views/home/heroScene.ts";

const WIDE = [[1012, 672], [1180, 772], [1280, 672], [1440, 852], [1512, 934], [1920, 1032], [2560, 1392]];
// the canvas on phones upright and on their side, and on tablets
const NARROW = [[320, 263], [360, 255], [360, 340], [375, 244], [390, 303], [390, 340], [430, 340], [498, 246], [639, 340], [768, 440], [1011, 320]];

/** How far a dot's middle is from the piece of line between a and b. */
function away({ x, y }, a, b) {
  const [u, v] = [b.x - a.x, b.y - a.y];
  const k = Math.max(0, Math.min(1, ((x - a.x) * u + (y - a.y) * v) / (u * u + v * v)));
  return Math.hypot(a.x + u * k - x, a.y + v * k - y);
}

function check(W, H, env) {
  const g = place({ W, H, ramp: () => "", ...env });
  assert.equal(g.yb, H - env.foot, `${W} × ${H}: the picture stands at ${g.yb}`);
  const left = Math.max(g.chart, g.stops[3]); // where the chart starts, or the window at rest
  g.bets.forEach((q, i) => {
    const at = `${W} × ${H}, the dot at ${q.x}, ${q.y}`;
    assert.ok(q.r >= 11, `${at} is too small for its icon`);
    assert.ok(q.x - q.r > left && q.x + q.r < g.W && q.y + q.r < g.yb, `${at} leaves the picture`);
    assert.ok(q.y > g.line.find((p) => p.x >= q.x).y, `${at} is above the odds`);
    assert.ok(g.line.every((p, k) => !k || away(q, g.line[k - 1], p) > q.r + 1.5), `${at} touches the odds`); // a 3 px line
    for (const o of g.bets.slice(0, i)) assert.ok(Math.hypot(q.x - o.x, q.y - o.y) > q.r + o.r, `${at} touches another`);
  });
  return g;
}

test("no big dot crosses the odds, touches another or leaves the picture", () => {
  for (const [W, H] of WIDE) {
    const copy = { x: Math.max(24, W / 2 - 696), bottom: Math.min(0.11 * H, 120) + 203 };
    const g = check(W, H, { narrow: false, foot: 92, copy });
    assert.equal(g.W, W);
    assert.ok(g.bets.length > 10, `${W} × ${H}: ${g.bets.length} big dots`);
  }
});

test("nor on a narrow window, which has the whole chart in it at rest", () => {
  for (const [W, H] of NARROW) {
    const g = check(W, H, { narrow: true, foot: 0, copy: { x: 0, bottom: 0 } });
    assert.ok(g.bets.length > 7, `${W} × ${H}: ${g.bets.length} big dots`);
    assert.ok(g.stops[3] < g.chart && g.stops[3] + W === g.W, `${W} × ${H}: the window rests at ${g.stops[3]}`);
  }
});
