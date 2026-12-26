/**
 * A CSS cubic-bezier() timing curve as a function of progress t (0–1), evaluated the way browsers do, so d3
 * transitions and timers move on the same curves as motion.css. No imports: test/motion.mjs loads it in plain Node.
 */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number): (t: number) => number {
  // B(s) = 3(1−s)²s·p1 + 3(1−s)s²·p2 + s³ per axis, as a polynomial in s
  const cx = 3 * x1;
  const bx = 3 * (x2 - x1) - cx;
  const ax = 1 - cx - bx;
  const cy = 3 * y1;
  const by = 3 * (y2 - y1) - cy;
  const ay = 1 - cy - by;
  const x = (s: number) => ((ax * s + bx) * s + cx) * s;
  const y = (s: number) => ((ay * s + by) * s + cy) * s;
  const slope = (s: number) => (3 * ax * s + 2 * bx) * s + cx;

  // The s whose x is t: Newton's method, then bisection where the curve is too flat for it (x rises on 0–1).
  const solve = (t: number) => {
    let s = t;
    for (let i = 0; i < 8; i++) {
      const err = x(s) - t;
      if (Math.abs(err) < 1e-7) return s;
      const d = slope(s);
      if (Math.abs(d) < 1e-6) break;
      s -= err / d;
    }
    let lo = 0;
    let hi = 1;
    s = t;
    for (let i = 0; i < 40; i++) {
      const err = x(s) - t;
      if (Math.abs(err) < 1e-7) break;
      if (err > 0) hi = s;
      else lo = s;
      s = (lo + hi) / 2;
    }
    return s;
  };

  return (t) => (t <= 0 ? 0 : t >= 1 ? 1 : y(solve(t)));
}
