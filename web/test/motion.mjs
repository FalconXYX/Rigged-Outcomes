// npm test: src/lib/bezier.ts, the curve lib/motion.ts turns motion.css's easings into for d3 and timers, in plain
// Node, which strips the file's types.
import { test } from "node:test";
import assert from "node:assert/strict";
import { cubicBezier } from "../src/lib/bezier.ts";

// Primer's five easings (--base-easing-*)
const curves = [
  [0.25, 0.1, 0.25, 1],
  [0.7, 0.1, 0.75, 0.9],
  [0.3, 0.8, 0.6, 1],
  [0.6, 0, 0.2, 1],
  [0, 0, 1, 1],
];

test("cubicBezier: 0 maps to 0, 1 maps to 1, and it never runs backwards", () => {
  for (const c of curves) {
    const f = cubicBezier(...c);
    assert.equal(f(0), 0, String(c));
    assert.equal(f(1), 1, String(c));
    let last = 0;
    for (let i = 1; i <= 1000; i++) {
      const y = f(i / 1000);
      assert.ok(y >= last - 1e-9, `${c} falls at ${i / 1000}`);
      last = y;
    }
  }
});

test("cubicBezier: CSS ease at 0.5 is about 0.802, and linear is the identity", () => {
  assert.ok(Math.abs(cubicBezier(0.25, 0.1, 0.25, 1)(0.5) - 0.802) < 1e-3);
  assert.ok(Math.abs(cubicBezier(0, 0, 1, 1)(0.37) - 0.37) < 1e-6);
});
