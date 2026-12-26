// Geometry + data helpers for the Timeline view (no React).
import * as d3 from "d3";
import type { TimelineData, Whale } from "../../types";
import { timeTickFormat } from "../../lib/format";
import { cssVar } from "../../lib/motion";
import { fontSans } from "../../components/ui";
import { textWidth } from "../traders/paint";
import { HOUR, type Domain } from "./domain";
import { circleHitsRect, type Circle, type Rect } from "./names";

export { HOUR, clampDomain, sameDomain, zoomDomain, type Domain } from "./domain";

export type View = "whales" | "crowd" | "cmp";
export type SeriesKey = "whales" | "highlighted" | "crowd" | "crowdRaw" | "odds" | "events" | "threshold";
export type Visibility = Record<SeriesKey, boolean>;

/**
 * Union of every plotted timestamp. No time padding: the chart insets the
 * domain by a few pixels instead (see ChartBody), so the overview window
 * fills its strip at the default view.
 */
export function fullDomainOf(tl: TimelineData): Domain {
  let lo = tl.span.start;
  let hi = tl.span.end;
  const take = (t: number | undefined) => {
    if (t == null || !isFinite(t)) return;
    if (t < lo) lo = t;
    if (t > hi) hi = t;
  };
  const h = tl.crowdHourly.t;
  const o = tl.odds.t;
  take(h[0]);
  take(h[h.length - 1]);
  take(o[0]);
  take(o[o.length - 1]);
  for (const w of tl.whales) take(w.t);
  for (const e of tl.events) take(e.t);
  if (hi - lo < HOUR) {
    const c = (lo + hi) / 2;
    return [c - HOUR / 2, c + HOUR / 2];
  }
  return [lo, hi];
}

/** Index window [i0, i1) covering [d0, d1] plus one point on each side. */
export function visibleSlice(ts: number[], d0: number, d1: number): [number, number] {
  const i0 = Math.max(0, d3.bisectLeft(ts, d0) - 1);
  const i1 = Math.min(ts.length, d3.bisectRight(ts, d1) + 1);
  return [i0, i1];
}

/** Strictly-inside window [i0, i1). */
function insideSlice(ts: number[], d0: number, d1: number): [number, number] {
  return [d3.bisectLeft(ts, d0), d3.bisectRight(ts, d1)];
}

export function nearestIndex(ts: number[], t: number): number {
  if (!ts.length) return -1;
  const i = d3.bisectLeft(ts, t);
  if (i <= 0) return 0;
  if (i >= ts.length) return ts.length - 1;
  return t - ts[i - 1] <= ts[i] - t ? i - 1 : i;
}

type Lin = (v: number) => number;
const lineMono = d3.line().curve(d3.curveMonotoneX);
const lineLin = d3.line();

/**
 * Screen-space path for a time series, drawing only the visible slice. When
 * there are many more points than pixels, each pixel column keeps its first,
 * min, max and last value — visually identical, far fewer vertices.
 */
export function seriesPoints(
  ts: number[],
  vs: number[],
  d0: number,
  d1: number,
  sx: Lin,
  sy: Lin,
  width: number,
): { pts: [number, number][]; dense: boolean } {
  const [i0, i1] = visibleSlice(ts, d0, d1);
  const n = i1 - i0;
  const pts: [number, number][] = [];
  if (n <= 0) return { pts, dense: false };
  if (n <= width * 2) {
    for (let i = i0; i < i1; i++) pts.push([sx(ts[i]), sy(vs[i])]);
    return { pts, dense: false };
  }
  let col = NaN;
  let fy = 0;
  let ly = 0;
  let mn = 0;
  let mx = 0;
  let iMn = 0;
  let iMx = 0;
  const flush = () => {
    if (isNaN(col)) return;
    pts.push([col, fy]);
    if (iMn <= iMx) pts.push([col, mn], [col, mx]);
    else pts.push([col, mx], [col, mn]);
    pts.push([col, ly]);
  };
  for (let i = i0; i < i1; i++) {
    const px = Math.round(sx(ts[i]));
    const py = sy(vs[i]);
    if (px !== col) {
      flush();
      col = px;
      fy = ly = mn = mx = py;
      iMn = iMx = i;
    } else {
      if (py < mn) {
        mn = py;
        iMn = i;
      }
      if (py > mx) {
        mx = py;
        iMx = i;
      }
      ly = py;
    }
  }
  flush();
  return { pts, dense: true };
}

export function linePath(ts: number[], vs: number[], d0: number, d1: number, sx: Lin, sy: Lin, width: number) {
  const { pts, dense } = seriesPoints(ts, vs, d0, d1, sx, sy, width);
  if (pts.length < 2) return "";
  return (dense ? lineLin(pts) : lineMono(pts)) ?? "";
}

export function areaPath(
  ts: number[],
  vs: number[],
  d0: number,
  d1: number,
  sx: Lin,
  sy: Lin,
  width: number,
  baseline: number,
) {
  const { pts } = seriesPoints(ts, vs, d0, d1, sx, sy, width);
  if (pts.length < 2) return "";
  return (
    d3
      .area<[number, number]>()
      .x((p) => p[0])
      .y0(baseline)
      .y1((p) => p[1])(pts) ?? ""
  );
}

/** How high linePath's line stands over `baseline` at any x, 0 beside it: read off the curve itself, as d3 draws it. */
export function heightUnder(
  ts: number[],
  vs: number[],
  d0: number,
  d1: number,
  sx: Lin,
  sy: Lin,
  width: number,
  baseline: number,
): Lin {
  const { pts, dense } = seriesPoints(ts, vs, d0, d1, sx, sy, width);
  const runs: { x0: number; x1: number; y: [number, number, number, number] }[] = [];
  let [px, py] = [0, 0];
  const to = (x: number, y: number, y1: number, y2: number) => {
    runs.push({ x0: px, x1: x, y: [py, y1, y2, y] });
    [px, py] = [x, y];
  };
  // a monotone curve runs evenly along x, so each piece's heights are enough to read it
  const pen = {
    moveTo: (x: number, y: number) => void ([px, py] = [x, y]),
    lineTo: (x: number, y: number) => to(x, y, (2 * py + y) / 3, (py + 2 * y) / 3),
    bezierCurveTo: (_x1: number, y1: number, _x2: number, y2: number, x: number, y: number) => to(x, y, y1, y2),
    closePath: () => {},
  };
  d3.line().curve(dense ? d3.curveLinear : d3.curveMonotoneX).context(pen as unknown as CanvasRenderingContext2D)(pts);
  const find = d3.bisector((r: (typeof runs)[number]) => r.x1).left;
  return (x) => {
    const r = runs[find(runs, x)];
    if (!r || x < r.x0) return 0;
    const t = (x - r.x0) / (r.x1 - r.x0 || 1);
    const u = 1 - t;
    return baseline - (u ** 3 * r.y[0] + 3 * u * u * t * r.y[1] + 3 * u * t * t * r.y[2] + t ** 3 * r.y[3]);
  };
}

/** Max of `vs` over points strictly inside [d0, d1]; null when none. */
export function maxInside(ts: number[], vs: number[], d0: number, d1: number): number | null {
  const [i0, i1] = insideSlice(ts, d0, d1);
  let m = -Infinity;
  for (let i = i0; i < i1; i++) if (vs[i] > m) m = vs[i];
  return m === -Infinity ? null : m;
}

/* ── y autorange (plotly.js getAutoRange) ─────────────────────────── */

export interface PadPoint {
  v: number;
  /** px the mark reaches past its value (marker pad + 5% of the axis) */
  pad: number;
}

/**
 * Plotly's autorange: the tightest [lo, hi] for which every point, reaching
 * `pad` px beyond its value, still fits on an axis `len` px long. Same
 * pairwise search over undominated extremes as plotly.js. Null when the
 * values do not span a range.
 */
export function autorange(pts: PadPoint[], len: number): [number, number] | null {
  if (!pts.length || len <= 0) return null;
  const byV = [...pts].sort((a, b) => a.v - b.v);
  const mins: PadPoint[] = [];
  const maxs: PadPoint[] = [];
  // A point can only set the low end if nothing lower reaches further down
  // (and vice versa), which leaves a handful of candidates.
  let reach = -Infinity;
  for (const p of byV) {
    if (p.pad <= reach) continue;
    mins.push(p);
    reach = p.pad;
  }
  reach = -Infinity;
  for (let i = byV.length - 1; i >= 0; i--) {
    if (byV[i].pad <= reach) continue;
    maxs.push(byV[i]);
    reach = byV[i].pad;
  }
  let m = 0;
  let out: [number, number] | null = null;
  for (const a of mins) {
    for (const b of maxs) {
      const dv = b.v - a.v;
      if (dv <= 0) continue;
      const dp = len - a.pad - b.pad;
      if (dp > len / 4) {
        if (dv / dp > m) {
          m = dv / dp;
          out = [a.v - m * a.pad, b.v + m * b.pad];
        }
      } else if (dv / len > m) {
        // padding longer than the axis: fall back to the bare values
        m = dv / len;
        out = [a.v, b.v];
      }
    }
  }
  return out;
}

/**
 * The whale axis as Plotly autoranged it in the Dash app: markers (pad =
 * diameter / 1.6, min 3px) plus 5% of the axis at each end, over the
 * whales shown in [d0, d1].
 */
export function whaleAutorange(
  whales: Whale[],
  d0: number,
  d1: number,
  vis: Visibility,
  maxDisplay: number,
  scale: number,
  len: number,
): [number, number] | null {
  const extra = 0.05 * len;
  const pts: PadPoint[] = [];
  for (const w of whales) {
    if (w.t < d0 || w.t > d1) continue;
    if (w.label ? !vis.highlighted : !vis.whales) continue;
    if (!isFinite(w.display)) continue;
    pts.push({ v: w.display, pad: Math.max(1.25 * whaleRadius(w, maxDisplay, scale), 3) + extra });
  }
  if (!pts.length) return null;
  // One value (or all equal): anchor the range at $0 instead of Plotly's ±1.
  return autorange(pts, len) ?? autorange([...pts, { v: 0, pad: 0 }], len);
}

/* ── Tick labels ───────────────────────────────────────────────────── */

const usdFull = d3.format("$,.0f");

/**
 * One number format per axis: once the top tick reaches $10K every tick is
 * written in K/M/B with the same precision ($2K … $10K); below that, $1,234.
 */
export function usdTickFormat(ticks: number[]): (v: number) => string {
  const top = d3.max(ticks, (v) => Math.abs(v)) ?? 0;
  if (top < 1e4) return (v) => usdFull(v);
  const [unit, suffix] = top >= 1e9 ? [1e9, "B"] : top >= 1e6 ? [1e6, "M"] : [1e3, "K"];
  const step = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : top;
  const f = d3.format(`,.${d3.precisionFixed(step / unit)}f`);
  return (v) => (v === 0 ? "$0" : `${v < 0 ? "\u2212" : ""}$${f(Math.abs(v) / unit)}${suffix}`);
}

/** Linear ticks for a USD axis, never below $0 (the autorange can dip under it). */
export function usdTicks(lo: number, hi: number, n: number): number[] {
  return d3
    .scaleLinear()
    .domain([lo, hi])
    .ticks(n)
    .filter((v) => v >= 0);
}

/** Plotly marker diameters from VisualizeBetTiming.py, as radii. */
export function whaleRadius(w: Whale, maxDisplay: number, scale = 1): number {
  const f = Math.sqrt(Math.max(0, w.display) / (maxDisplay || 1));
  const d = w.label ? 8 + 36 * f : 9 + 38 * f;
  return (d / 2) * scale;
}

/* ── The bets on a chart ───────────────────────────────────────────── */

export interface Dot extends Circle {
  /** The bet: an index into tl.whales. */
  i: number;
  /** A highlighted user's. */
  hi: boolean;
}

/** The more flags the later, so red is never under yellow; within a colour big underneath, small on top. Highlighted users over all. */
export const inDrawOrder = (dots: Dot[], flags: readonly number[]) => {
  const layer = (d: Dot) => (d.hi ? 3 : flags[d.i]);
  return dots.sort((a, b) => layer(a) - layer(b) || b.r - a.r);
};

/** The bet at a point: the one seen there, which is the last drawn, else the nearest within `reach` px. `ring` is how far a highlighted user's stands out. */
export function dotAt(dots: readonly Dot[], x: number, y: number, ring: number, reach: (d: Dot) => number): Dot | null {
  let best: Dot | null = null;
  let near = Infinity;
  for (const d of dots) {
    const dist = Math.hypot(d.x - x, d.y - y);
    const off = dist <= d.r + (d.hi ? ring : 0) ? 0 : dist;
    if (off > reach(d) || off > near) continue;
    near = off;
    best = d;
  }
  return best;
}

/* ── Text measurement ──────────────────────────────────────────────── */

/** The canvas font string for chart text (--ro-chart-text) at the weight it is painted with. */
export const chartFont = (weight: 500 | 600) => `${weight} ${cssVar("--ro-chart-text")} ${fontSans()}`;

export { textWidth };

/** The width of a text drawn in tabular figures, which a canvas can't set: about a 0 for each. */
export const tabularWidth = (text: string, font: string) => textWidth(text.replace(/\d/g, "0"), font);

/**
 * Time ticks for a UTC scale, thinned so their (multi-scale) labels never
 * collide: ask d3 for ~one tick per `target` px, then keep every k-th.
 */
export function timeTicks(scale: d3.ScaleTime<number, number>, width: number, font: string, target = 110): Date[] {
  let ticks = scale.ticks(Math.max(3, Math.round(width / target)));
  if (ticks.length < 2) return ticks;
  let maxW = 0;
  for (const t of ticks) maxW = Math.max(maxW, textWidth(timeTickFormat(t), font));
  let minDx = Infinity;
  for (let i = 1; i < ticks.length; i++) minDx = Math.min(minDx, scale(ticks[i]) - scale(ticks[i - 1]));
  const k = Math.ceil((maxW + 16) / Math.max(1, minDx));
  if (k > 1) ticks = ticks.filter((_, i) => i % k === 0);
  return ticks;
}

/* ── The pinned card ───────────────────────────────────────────────── */

export type Corner = "tr" | "tl" | "br" | "bl";

/**
 * Which plot corner the pinned card sits in. A new pin starts on the side
 * away from its dot (top first), so the dot and its neighbours stay in view;
 * while the same pin pans or zooms (`keep`) the card stays put until it would
 * cover the dot. Falls back to the corner covering the dot least.
 */
export function pinCorner(
  prev: Corner,
  keep: boolean,
  dot: Circle | null,
  card: { w: number; h: number },
  W: number,
  H: number,
  inset = { x: 10, y: 8 },
): { corner: Corner; rect: Rect } {
  const rectOf = (c: Corner): Rect => {
    const x0 = c[1] === "l" ? inset.x : W - inset.x - card.w;
    const y0 = c[0] === "t" ? inset.y : H - inset.y - card.h;
    return { x0, x1: x0 + card.w, y0, y1: y0 + card.h };
  };
  const at = (c: Corner) => ({ corner: c, rect: rectOf(c) });
  if (!dot) return at(prev);
  const ring: Circle = { x: dot.x, y: dot.y, r: dot.r + 10 };
  const clearOf = (c: Corner) => !circleHitsRect(ring, rectOf(c));
  if (keep && clearOf(prev)) return at(prev);
  const away = dot.x > W / 2 ? "l" : "r";
  const near = away === "l" ? "r" : "l";
  const order = [`t${away}`, `b${away}`, `t${near}`, `b${near}`] as Corner[];
  const clear = order.find(clearOf);
  if (clear) return at(clear);
  const cover = (c: Corner) => {
    const r = rectOf(c);
    const ox = Math.max(0, Math.min(r.x1, dot.x + dot.r) - Math.max(r.x0, dot.x - dot.r));
    const oy = Math.max(0, Math.min(r.y1, dot.y + dot.r) - Math.max(r.y0, dot.y - dot.r));
    return ox * oy;
  };
  return at([...order].sort((a, b) => cover(a) - cover(b))[0]);
}
