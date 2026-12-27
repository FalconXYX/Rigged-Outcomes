// npm test: src/views/timeline/domain.ts, how the chart zooms, and names.ts, where the highlighted users' names stand,
// in plain Node, which strips the files' types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { HOUR, zoomDomain } from "../src/views/timeline/domain.ts";
import { EVENT_ROWS, placeEvents, placeNames } from "../src/views/timeline/names.ts";

const full = [0, 1000 * HOUR];

test("zoomDomain: two fingers keep the moment between them, down to an hour and out to the whole market", () => {
  const [a, b] = zoomDomain([200 * HOUR, 400 * HOUR], full, 0.5, 0.25, 0.5); // opened to twice as wide, moved right
  assert.equal(b - a, 100 * HOUR);
  assert.equal(a + 0.5 * (b - a), 250 * HOUR); // what was a quarter in stands in the middle now
  const near = zoomDomain([200 * HOUR, 210 * HOUR], full, 0.001, 0.25);
  assert.deepEqual(near, [202.25 * HOUR, 203.25 * HOUR]);
  assert.deepEqual(zoomDomain([200 * HOUR, 400 * HOUR], full, 99, 0.1), full);
  assert.deepEqual(zoomDomain([0, 100 * HOUR], full, 0.5, 0, 0.5), [0, 50 * HOUR]); // never past the market's ends
});

test("placeNames: no name touches another, the odds line, an event's label or the plot's edge, wherever the dots crowd", () => {
  const W = 700;
  const labels = [{ x0: 280, x1: 420, y0: 215, y1: 231 }];
  for (const at of [2, 60, 350, 640, 698]) {
    const names = Array.from({ length: 6 }, (_, i) => ({ key: i, text: `name ${i}`, x: at + (i % 3), y: 300 + 18 * i, r: 9, w: 60 + 16 * i }));
    const dots = Array.from({ length: 40 }, (_, i) => ({ x: (i * 97) % W, y: 260 + ((i * 31) % 140), r: 8 }));
    const placed = placeNames(names, { W, dots, labels, odds: () => [180, 186] });
    assert.equal(placed.length, 6, `at ${at}: ${placed.length} names`);
    const boxes = placed.map((p) => {
      const { w } = names[p.key];
      const x0 = p.anchor === "end" ? p.x - w : p.x;
      return { x0, x1: x0 + w, y0: p.y - 9, y1: p.y + 3 };
    });
    boxes.forEach((b, i) => {
      assert.ok(b.x0 >= 0 && b.x1 <= W && b.y0 >= 0, `at ${at}: name ${i} leaves the plot`);
      assert.ok(b.y1 < 180 || b.y0 > 186, `at ${at}: name ${i} lies on the odds line`);
      for (const o of [...labels, ...boxes.slice(0, i)]) assert.ok(b.x0 >= o.x1 || o.x0 >= b.x1 || b.y0 >= o.y1 || o.y0 >= b.y1, `at ${at}: name ${i} touches another or the label`);
    });
  }
});

test("placeEvents: a crowd of visitors' markers fills three rows at most, and the market's own keeps its place", () => {
  const crowd = Array.from({ length: 20 }, (_, i) => ({ x: 300 + i * 0.1, w: 140, added: true }));
  const placed = placeEvents([...crowd, { x: 302, w: 90 }], 800);
  assert.equal(placed.find((e) => !e.added).row, 0);
  assert.equal(placed.filter((e) => e.row >= 0).length, EVENT_ROWS);
  assert.deepEqual(placed.map((e) => e.x), placed.map((e) => e.x).sort((a, b) => a - b));
  const apart = placeEvents([{ x: 0, w: 100 }, { x: 400, w: 100, added: true }, { x: 800, w: 100 }], 800);
  assert.deepEqual(apart.map((e) => [e.cx, e.row]), [[50, 0], [400, 0], [750, 0]]); // inside the plot, all in the first row
});
