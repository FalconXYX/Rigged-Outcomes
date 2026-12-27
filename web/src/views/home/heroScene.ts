import type { Who } from "../../components/who";

/*
 * The hero's picture: a pure function of time, apart from the pointer. Loose bets come in under the text (Fetch) and
 * line up in one row per account (Clean), all in one colour. A magnifier runs down the rows, the others making room for
 * it, and turns every account's icon over: a person, a whale or a suspicious one (Identify). From there each account has
 * its colour, and they all run on to where the odds start (Visualize). Under the odds stands everyone who bet, on one
 * strict grid: regular people are its small dots, coming up where the line has passed, and the bets of the whales and the
 * suspicious accounts are big ones that swell out of them and take whole dots' places; most of the suspicious ones huddle
 * right before the news. Then the news breaks and the odds jump. It plays once and settles to a slow drift. heroStage.ts
 * runs it; test/hero.mjs loads it in plain Node, so it imports types only.
 */

/** What the stage gives the scene for each frame. */
export interface Env {
  ctx: CanvasRenderingContext2D;
  /** The window's size in CSS pixels, and how much of its bottom the step labels take. */
  W: number;
  H: number;
  foot: number;
  /** Under 1012 px wide the window shows a part of a wider scene, and glides along it with the story. */
  narrow: boolean;
  /** The hero text's left edge and bottom: the scene keeps off it. */
  copy: { x: number; bottom: number };
  /** The story's second, and the seconds since the last frame: 0 for a picture on its own, with nothing to ease from. */
  t: number;
  dt: number;
  dark: boolean;
  pointer: { x: number; y: number; inside: boolean; touch: boolean };
  /** How strongly each step's part shows, and the seconds since each was last asked to play again. */
  fade: number[];
  since: number[];
  /** A colour token, see-through by alpha. */
  rgba: (token: string, alpha?: number) => string;
  /** The hero's blues as one gradual change, 0 the lightest to 1 the deepest. */
  ramp: (t: number, alpha?: number) => string;
  font: (weight: number, px: number) => string;
}

interface Account {
  who: Who;
  /** how much it has bet, 0–1 */
  size: number;
  /**
   * where its bets stand: when, along the time axis (0–1), how far up to the odds (0–1), and, for the big ones, about how
   * many px in radius on a 1440 × 900 window
   */
  bets: [when: number, up: number, radius?: number][];
  /** the big ones on a narrow window, with their radius on a chart 320 px wide and 306 high */
  few?: [when: number, up: number, radius: number][];
}

/** A point of the odds, s px along the line, which gets there at second t. */
interface Point {
  x: number;
  y: number;
  s: number;
  t: number;
}

/**
 * A whale's or a suspicious account's bet: row i's, r px in radius in a hole of R px, swelling from second t; `on` is how
 * far.
 */
interface Bet {
  i: number;
  who: Who;
  x: number;
  y: number;
  r: number;
  R: number;
  t: number;
  on: number;
}

/** A dot of the crowd, d px from the line, coming up at second t. Row i's own bet, or -1 for anybody's. */
interface Dot {
  y: number;
  r: number;
  d: number;
  t: number;
  /** its blue on the ramp, its alpha, and the two as one colour */
  tone: number;
  a: number;
  ink: string;
  i: number;
  /** the big dot that will stand here, and how far its middle is */
  under?: Bet;
  far: number;
}

// the odds of "US strikes Iran", smoothed, in tenths of a percent, evenly spaced up to just before the news
const ODDS = [
  401, 403, 436, 472, 496, 505, 501, 484, 455, 436, 436, 454, 494, 536, 557, 549, 497, 411, 327, 282, 254, 249, 255, 262,
  263, 254, 239, 227, 224, 226, 222, 209, 190, 168, 148, 131, 123, 123, 129, 141, 158, 181, 211, 241, 259, 258, 241, 217,
  195, 184, 182, 179, 165, 142, 118, 103, 96, 93, 96, 112, 141, 173, 177, 165, 148,
];
/** Where on the time axis the news breaks. */
const NEWS = 0.866;

const ROWS: Account[] = [
  { who: "person", size: 0.25, bets: [[0.12, 0.8], [0.35, 0.3], [0.6, 0.8], [0.97, 0.45]] },
  { who: "whale", size: 1, bets: [[0.162, 0.632, 39.4], [0.395, 0.207, 23.5], [0.954, 0.655, 23.5]], few: [[0.16, 0.7, 23.4], [0.95, 0.35, 13.4]] },
  { who: "spy", size: 0.6, bets: [[0.215, 0.22, 18.3], [0.744, 0.19, 15]], few: [[0.25, 0.22, 11.4], [0.715, 0.62, 13.4]] },
  { who: "whale", size: 0.85, bets: [[0.093, 0.272, 23.5], [0.581, 0.591, 29.6]], few: [[0.07, 0.36, 13.4], [0.496, 0.45, 17.4]] },
  { who: "spy", size: 0.5, bets: [[0.761, 0.593, 18.3], [0.686, 0.331, 15]], few: [[0.655, 0.235, 11.4]] },
  { who: "whale", size: 0.75, bets: [[0.314, 0.68, 29.6], [0.93, 0.341, 29.6]], few: [[0.385, 0.68, 13.4]] },
  { who: "spy", size: 0.55, bets: [[0.476, 0.607, 15], [0.808, 0.704, 18.3], [0.826, 0.381, 15]], few: [[0.803, 0.43, 11.4]] },
  { who: "person", size: 0.35, bets: [[0.13, 0.25], [0.25, 0.75], [0.5, 0.75], [0.93, 0.8]] },
  { who: "person", size: 0.2, bets: [[0.18, 0.4], [0.51, 0.3], [0.71, 0.8], [0.94, 0.1]] },
];
const N = ROWS.length;
/** The row the magnifier rests on. */
const REST = 4;

/** Each account's own line, px. */
const WIDTH: Record<Who, number> = { person: 2, spy: 3, whale: 4 };
const COLOUR = { whale: "--look-2", spy: "--look-5" };
/**
 * The roundest holes a square grid can have for a big dot: the distance, in dots and squared, from their middle (on a
 * dot, or between four for the halves) to the nearest dot left.
 */
const HOLES = [6.5, 8, 10, 12.5, 16, 18.5, 25, 30.5, 36.5, 40.5, 50, 58, 68.5, 80];
/** The story, in seconds. */
const T = { rows: 1, icons: 1.8, lens: 2.2, check: 2.45, step: 0.15, odds: 4.9, news: 5.4, jump: 5.8, edge: 6.7, end: 7.2 };
/** Seconds the crowd takes to come up the whole height. */
const RISE = 0.48;

export const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
/** 0 → 1 while t runs a → b. */
const seg = (t: number, a: number, b: number) => clamp((t - a) / (b - a));
export const smooth = (t: number) => clamp(t) ** 2 * (3 - 2 * clamp(t));
const easeOut = (t: number, p = 3) => 1 - (1 - clamp(t)) ** p;
const rng = (seed: number) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;

/** px the bets have travelled after s seconds: quick at first, then a slow drift. */
const drift = (s: number) => 9 * s + 95 * (1 - Math.exp(-s / 3.2));

/** When the magnifier reaches row i. */
const seenAt = (i: number) => T.check + i * T.step;
const again = ({ since: [, , s], t }: Env) => (s < 2.6 && t - s > T.end ? s : Infinity);
/** How far row i's icon has turned over: 0 a person, 1 what it really is. */
function turned(env: Env, i: number) {
  const s = again(env);
  if (s === Infinity) return seg(env.t, seenAt(i), seenAt(i) + 0.32);
  return s < 0.5 ? 1 - seg(s, i * 0.02, 0.25 + i * 0.02) : seg(s, 0.65 + i * 0.17, 0.97 + i * 0.17);
}

function circle(ctx: CanvasRenderingContext2D, x: number, y: number, r: number) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 2 * Math.PI);
}

/** The magnifier, just larger than one enlarged icon, and how far the rows above and below it move apart. */
const lensR = (r: number) => r * 1.5 + 8;
const apart = (r: number, gap: number) => lensR(r) + 10 + r - gap;

/** Where the stages stand under the text of a wide window, and the chart's proportions there. */
function wideStage({ W, H, foot, copy }: Env) {
  const col = W - 2 * copy.x;
  const yb = Math.round(H - foot); // the line everything stands on, whole pixels for a sharp one
  const gate = copy.x + Math.max(col * 0.158, 180);
  const icons = Math.max(copy.x + col * 0.335, gate + 212);
  const chart = Math.max(copy.x + col * 0.52, icons + 262);
  const room = yb - copy.bottom;
  const gap = clamp(room * 0.081, 25, 38);
  const c0 = copy.bottom + 24 + (room - 24) * 0.62;
  const r = clamp(gap * 0.46, 11.5, 17);
  // the last icon stays clear of the line under it
  const c1 = Math.min(c0 - clamp(room * 0.13, 26, 60), yb - 14 - r - apart(r, gap) - ((N - 1) / 2) * gap);
  return {
    W, yb, gate, icons, chart, gap, c0, c1, r,
    // how far the loose bets reach up and down, and how many seconds sooner they come in
    up: (c0 - copy.bottom - 26) / 1.2, down: (yb - 16 - c0) / 1.2, early: 0,
    // the chart: its top, the odds' height in it (low + rise × odds), when the news breaks, over how many px its left edge
    // dissolves, how wide the lines are against these ones, and the news line's top and text
    top: 96, low: 0.13, rise: 0.8, news: NEWS, soft: 45, thin: 1, mark: 44, label: 13,
    // its dots: at least so many rows, columns and px between them, and the chart on which the big ones have their full size
    rows: 71, cols: 83, least: 7, tall: 624, broad: 692,
  };
}

/**
 * A narrow window has the picture to itself, on a scene wider than the window: at rest the chart fills a phone but for
 * the last part of the accounts' lines, and from 640 px on the icons fit in as well.
 */
function narrowStage({ W: view, H }: Env) {
  const phone = view < 640;
  const wide = Math.round(phone ? view * 0.82 : clamp(view * 0.55, 340, 430));
  const gate = 200;
  const icons = gate + 205;
  const chart = icons + Math.round(phone ? 160 : clamp(view * 0.33, 200, 262));
  const gap = clamp((H / 2 - 24) / 4.61, 20, 38); // the nine rows still fit once they have moved apart for the magnifier
  const c1 = H / 2;
  const c0 = c1 + H * 0.05;
  const r = clamp(gap * 0.46, 9.5, 17);
  // room for "News breaks", and for a whale after it
  const news = 1 - clamp(56 / wide, 0.134, 0.4);
  return {
    W: chart + wide, yb: H, gate, icons, chart, gap, c0, c1, r,
    up: (c0 - 8) / 1.2, down: (H - 10 - c0) / 1.2, early: 0.35,
    top: 36, low: 0.17, rise: 0.76, news, soft: 24, thin: 0.8, mark: 22, label: phone ? 12 : 13,
    rows: 57, cols: 60, least: 6, tall: 306, broad: 320,
  };
}

/** Where everything stands in a window of W × H. */
export function place(env: Env) {
  const { dark, ramp, narrow } = env;
  const stage = narrow ? narrowStage(env) : wideStage(env);
  const { W, yb, gate, icons, chart, gap, c0, c1, up, down, top, news, thin } = stage;
  const random = rng(11);
  /** Row i's height at x. */
  const rowY = (x: number, i: number) => {
    const s = smooth(seg(x, gate, icons));
    return lerp(c0, c1, s) + (i - (N - 1) / 2) * gap * lerp(0.74, 1, s);
  };

  const cloud = Array.from({ length: Math.round((gate * (up + down)) / 215) }, () => ({
    p: random(),
    i: Math.floor(random() * N),
    off: (random() + random() + random() - 1.5) / 1.5,
    w: random() * 6.3,
    s: 1.5 + 3.4 * random() ** 2.4,
    k: random(),
    d: random(),
  }));
  // each row's pattern starts somewhere else, so no gap lines up across the rows
  const dashes = ROWS.map(({ size }) => {
    const list: { x: number; len: number; k: number }[] = [];
    let x = random() * 30;
    while (x < 420) {
      const len = 8 + (14 + 46 * size) * random() ** 1.3;
      list.push({ x, len, k: random() });
      x += len + 15 + 14 * random();
    }
    return { list, total: x, w: (3.4 + 5.2 * size) * thin, from: random() * x };
  });

  // the grid: a small dot every p px, with whole ones up to the right edge and air between them and the line or a big
  // one; the news falls between two columns
  const wide = W - chart;
  const p = clamp(Math.floor(Math.min((yb - top) / stage.rows, wide / stage.cols)), stage.least, 10);
  const air = 0.27 * p;
  const big = 0.33 * p;
  const nx = W - Math.round(((1 - news) * wide) / p) * p;
  // the top row lies right under the odds after the news
  const roof = yb - (Math.round((0.94 * (yb - top)) / p) - 0.5) * p - big - air - 1.5;

  // the odds: a curve through the points without corners, then the jump
  const knot = (i: number) => ODDS[clamp(i, 0, ODDS.length - 1)] / 1000;
  const odds = (u: number) => {
    const at = clamp(u / (news - 0.006)) * (ODDS.length - 1);
    const i = Math.floor(at);
    const f = at - i;
    return (
      (knot(i - 1) * (1 - f) ** 3 +
        knot(i) * (3 * f ** 3 - 6 * f * f + 4) +
        knot(i + 1) * (1 + 3 * f + 3 * f * f - 3 * f ** 3) +
        knot(i + 2) * f ** 3) /
      6
    );
  };
  const line: Point[] = [];
  for (let x = chart, s = 0; x <= W + 140; x += 0.5) {
    const jump = 1 / (1 + Math.exp((nx + 0.018 * wide - x) / (0.0062 * wide)));
    const y = lerp(yb - (yb - top) * (stage.low + stage.rise * odds((x - chart) / wide)), roof, jump);
    const q = line.at(-1);
    if (q) s += Math.hypot(x - q.x, y - q.y);
    line.push({ x, y, s, t: 0 });
  }
  const at = (x: number) => line[Math.max(0, Math.round((x - chart) * 2))];
  /** How far a point is from the line. */
  const away = (x: number, y: number) => {
    let d = Infinity;
    for (let i = 4; i < line.length; i += 4) {
      const a = line[i - 4];
      const b = line[i];
      const u = b.x - a.x;
      const v = b.y - a.y;
      const k = clamp(((x - a.x) * u + (y - a.y) * v) / (u * u + v * v));
      d = Math.min(d, (a.x + u * k - x) ** 2 + (a.y + v * k - y) ** 2);
    }
    return Math.sqrt(d);
  };

  // how long each account's way from its icon to the odds is
  const strands = ROWS.map((_, i) => {
    const on = (q: number) => [lerp(icons, chart, q), lerp(rowY(icons, i), line[0].y, smooth(q))];
    let s = 0;
    for (let k = 1; k <= 44; k++) {
      const [a, b] = on((k - 1) / 44);
      const [c, d] = on(k / 44);
      s += Math.hypot(c - a, d - b);
    }
    return s;
  });

  const toNews = at(nx - p).s;
  const toEnd = line[line.length - 1].s;
  /** How far account i has come at second t, past the point where the odds start; negative while it is still on its way there. */
  const reach = (i: number, t: number) =>
    t < T.jump
      ? lerp(-strands[i], toNews, smooth(seg(t, seenAt(i) + 0.2, T.odds)))
      : lerp(toNews, toEnd, easeOut(seg(t, T.jump, T.edge), 2));
  const front = (t: number) => Math.max(...ROWS.map((_, i) => reach(i, t)));
  let t = T.check;
  for (const q of line) {
    while (t < T.edge && front(t) < q.s) t += 0.005;
    q.t = t;
  }
  const rise = (y: number) => (RISE * (yb - y)) / (yb - top);

  // the big dots: each takes the free place nearest to where it wants to be, in the hole nearest to its size or, where
  // the window leaves no room, a smaller one; at least one small dot stands between it and anything else, and no two
  // suspicious ones stand right above each other
  const scale = Math.min((yb - top) / stage.tall, wide / stage.broad);
  const bets: Bet[] = [];
  const radius = (hole: number) => Math.sqrt(hole) * p - big - air;
  const wanted = ROWS.flatMap(({ who, bets: all, few = [] }, i) =>
    who === "person" ? [] : (narrow ? few : all).map(([u, high, size = 0]) => ({ i, who, u, high, size })),
  );
  // the biggest first, and from the right, as it is tightest at the news
  for (const { i, who, u, high, size } of wanted.sort((a, b) => b.size - a.size || b.u - a.u)) {
    const X = chart + wide * (u < NEWS ? (u / NEWS) * news : 1 - ((1 - u) / (1 - NEWS)) * (1 - news));
    const Y = yb - high * (yb - at(X).y);
    // on a small window the chart shrinks more than an icon may
    const want = narrow ? Math.max(11.7, size * scale) : size * Math.max(scale, who === "spy" ? 0.87 : 0.78);
    let best: Bet | undefined;
    let nearest = Infinity;
    for (const hole of [...HOLES].sort((a, b) => Math.abs(radius(a) - want) - Math.abs(radius(b) - want))) {
      const r = radius(hole);
      if (best || r > want * 1.2) continue;
      const half = 0.5 - (hole % 1);
      for (let a = -6; a <= 6; a++) {
        for (let b = -6; b <= 6; b++) {
          const x = W - (Math.round((W - X) / p - half) + half + a) * p;
          const y = yb - (Math.round((yb - Y) / p - half) + half + b) * p;
          const far = Math.hypot(x - X, y - Y);
          if (
            far < nearest &&
            x - r > chart &&
            x + r < W - 0.9 * p &&
            y + r < yb - 0.9 * p &&
            y > at(x).y &&
            x < nx === X < nx &&
            Math.abs(x - nx) > r + 0.4 * p &&
            bets.every((q) => Math.hypot(q.x - x, q.y - y) > q.r + r + 1.19 * p) &&
            !(who === "spy" && bets.some((q) => q.who === who && Math.abs(q.x - x) < 1.5 * p)) &&
            away(x, y) > r + 1.2 * p + 1.5
          ) {
            best = { i, who, x, y, r, R: r + big + air - 0.01, t: at(x).t + rise(y), on: 0 };
            nearest = far;
          }
        }
      }
    }
    if (best) bets.push(best);
  }

  // the small ones, in columns from the bottom up: how high between the baseline and the line decides size and colour
  const fit = (x: number, y: number) => {
    const d = away(x, y);
    const h = yb - y;
    const k = Math.min(h / (h + d), lerp(0.12, 1, h / (yb - at(x).y)));
    const r = lerp(0.12 * p, big, k ** 0.8);
    return { d, k, r, clear: y > at(x).y ? (d - r - 1.5) / air : -1 };
  };
  const crowd: { x: number; high: number; dots: Dot[] }[] = [];
  for (let x = W - p / 2; x > chart; x -= p) {
    const end = at(x);
    const seen = smooth(seg(x, chart - 5, chart + stage.soft));
    const dots: Dot[] = [];
    for (let y = yb - p / 2; y > end.y; y -= p) {
      const { d, k, r, clear } = fit(x, y);
      // closer to the line only where the row would miss a single dot
      if (clear < 0.6 && !(clear > 0.4 && fit(x - p, y).clear > 0.6 && fit(x + p, y).clear > 0.6)) continue;
      const [tone, a] = dark ? [0.45, seen * lerp(0.45, 1, k)] : [0.05 + 0.47 * k * seen, seen * lerp(0.75, 1, k)];
      const under = bets.find((q) => Math.hypot(q.x - x, q.y - y) < q.R);
      const far = under ? Math.hypot(under.x - x, under.y - y) : 0;
      dots.push({ y, r, d, t: end.t - 0.06 + rise(y), tone, a, ink: ramp(tone, a), i: -1, under, far });
    }
    crowd.push({ x, dots, high: yb - end.y });
  }
  // no dot stands alone on top of a broad shoulder
  const tall = (i: number) => crowd[i]?.dots.length ?? 0;
  crowd.forEach(({ dots }, i) => {
    const n = tall(i);
    if (tall(i - 1) < n && tall(i + 1) < n && [-2, -1, 1, 2].every((k) => tall(i + k) > n - 2)) dots.pop();
  });
  // a person's bets: the nearest dots with room around them to be a little bigger
  ROWS.forEach(({ who, bets: list }, i) => {
    if (who !== "person") return;
    for (const [u, high] of list) {
      const c = crowd[Math.floor(((1 - u) * wide) / p)];
      if (!c) continue;
      const open = c.dots.filter((d) => d.d > 1.3 * p && bets.every((q) => Math.hypot(q.x - c.x, q.y - d.y) > q.r + 1.6 * p));
      const Y = yb - high * c.high;
      if (open.length) open.reduce((a, d) => (Math.abs(d.y - Y) < Math.abs(a.y - Y) ? d : a)).i = i;
    }
  });

  // where the window's left edge is to show each step: always 0 on a wide one, which shows the whole scene
  const stops = [0, (gate + icons - env.W) / 2, icons - 0.42 * env.W, W - env.W].map((x) => clamp(x, 0, W - env.W));

  return {
    ...stage, R: lensR(stage.r), apart: apart(stage.r, gap), rowY, stops, // the rows
    p, nx, roof, // the chart
    cloud, dashes, line, bets, crowd, strands, reach, front,
  };
}

/** The scene, with the three marks (components/who.tsx) as the canvas draws them. */
export function createScene(marks: Record<Who | "sea", Path2D>) {
  let g: ReturnType<typeof place>;
  let lens = REST;
  let picked = -1;
  const near = { x: 0, y: 0, k: 0 };
  const lit = ROWS.map(() => 1);
  let quiet = 1;
  const runs = [0, 0];
  const last = [Infinity, Infinity];
  // Identify and Visualize as one picture, what it shows, and what they looked like in the last frame
  const picture = document.createElement("canvas");
  let kept = "";
  let look = "";
  picture.addEventListener("contextrestored", () => (kept = "")); // emptied when the graphics card restarts

  /**
   * An account's icon in its disc: an ellipse, as Chrome redraws the edge of a big arc a little differently from frame to
   * frame. The crowd's dots are arcs, as ellipses that small come out lopsided.
   */
  function badge(env: Env, who: Who, x: number, y: number, r: number, flip = 1, rim = Math.max(2, r * 0.15)) {
    const { ctx, rgba } = env;
    const a = ctx.globalAlpha;
    const disc = (r: number) => {
      ctx.beginPath();
      ctx.ellipse(0, 0, r, r, 0, 0, 2 * Math.PI);
    };
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(flip, 1);
    ctx.globalAlpha = Math.min(1, a * 8);
    ctx.fillStyle = rgba("--bgColor-default");
    disc(r + rim);
    ctx.fill();
    ctx.globalAlpha = Math.max(a, Math.min(a * 8, 0.3)); // a faded icon still hides the lines under it
    disc(r);
    if (who === "person") {
      ctx.fillStyle = rgba("--look-person-disc");
      ctx.fill();
      ctx.strokeStyle = rgba("--look-person-edge");
      ctx.lineWidth = Math.max(1.2, r * 0.075);
      ctx.stroke();
      ctx.fillStyle = rgba("--look-person");
      ctx.scale((r * 1.12) / 16, (r * 1.12) / 16);
      ctx.translate(-8, -8.4);
      ctx.fill(marks.person);
    } else {
      ctx.fillStyle = rgba(COLOUR[who]);
      ctx.fill();
      if (who === "spy" && !env.dark) ctx.globalAlpha = Math.min(1, a * 8);
      ctx.fillStyle = rgba(who === "whale" ? "--look-on-yellow" : "--look-on-red");
      ctx.scale((r * 1.42) / 24, (r * 1.42) / 24);
      ctx.translate(-12, who === "whale" ? -12.4 : -12.3);
      ctx.fill(marks[who], "evenodd");
      if (who === "whale") {
        ctx.strokeStyle = rgba("--look-on-yellow");
        ctx.lineWidth = 1.9;
        ctx.lineCap = "round";
        ctx.stroke(marks.sea);
      }
    }
    ctx.restore();
  }

  /** The chart's own second of the story: playing its step again runs it back to where the odds start, then on once more. */
  function clock({ t, since }: Env) {
    const s = since[3];
    if (s >= 3.6 || t - s <= T.end) return t;
    const start = g.line[0].t;
    return s < 0.6 ? lerp(T.end, start, smooth(s / 0.6)) : lerp(start, T.end, seg(s, 0.6, 3.6));
  }

  const lensIn = (env: Env) => smooth(seg(env.t, T.lens, T.lens + 0.4));
  /**
   * How far row i has moved aside for the magnifier, and how much of that shows at x: all of it at the icons, less and
   * less towards either end.
   */
  const aside = (env: Env, i: number) => g.apart * lensIn(env) * Math.tanh((i - lens) * 1.8);
  const part = (x: number) => smooth(x < g.icons ? seg(x, lerp(g.gate, g.icons, 0.45), g.icons) : seg(x, g.chart, g.icons));
  const iconY = (env: Env, i: number) => g.rowY(g.icons, i) + aside(env, i);
  /** Where account i runs at x: along its row to its icon, then along its line to where the odds start. */
  const track = (env: Env, i: number, x: number) =>
    lerp(g.rowY(x, i), g.line[0].y, smooth(seg(x, g.icons, g.chart))) + aside(env, i) * part(x);

  /**
   * The pointer: dots make way for it, and pointing at a row, a line or one of an account's bets brings the magnifier to
   * that account and fades the others.
   */
  function point(env: Env) {
    const { pointer: p, dt, t } = env;
    const ease = (n: number) => (dt > 0 ? 1 - Math.exp(-dt * n) : 1);
    const k = ease(8);
    const done = t > T.end;
    const s = again(env);
    const held = picked < 0 && Math.abs(p.x - g.icons) < 2 * g.R ? REST : picked;
    near.k += ((p.inside ? 1 : 0) - near.k) * k;
    if (p.inside) {
      const m = near.k < 0.05 ? 1 : k;
      near.x += (p.x - near.x) * m;
      near.y += (p.y - near.y) * m;
    }
    picked = -1;
    if (p.inside && done && s === Infinity) {
      let best = 20; // px
      const offer = (i: number, d: number) => {
        if (d >= best) return;
        best = d;
        picked = i;
      };
      if (p.x > g.gate && p.x < lerp(g.icons, g.chart, 0.85)) {
        // rows and lines count from where they are drawn, and the one under the glass, or about to be, keeps the room it
        // moves in, so it never slips away from the pointer
        ROWS.forEach((_, i) => offer(i, Math.abs(p.y - track(env, i, p.x)) - (i === held ? g.apart * part(p.x) : 0)));
      } else {
        for (const q of g.bets) {
          if (clock(env) > q.t + 0.2) offer(q.i, (p.touch ? 1.6 : 4) * (Math.hypot(p.x - q.x, p.y - q.y) - q.r));
        }
      }
    }
    for (let i = 0; i < N; i++) lit[i] += ((picked < 0 || picked === i ? 1 : 0.14) - lit[i]) * k;
    quiet = lerp(0.35, 1, (Math.min(...lit) - 0.14) / 0.86);
    let to = picked >= 0 ? picked : REST;
    if (!done) to = lerp(clamp((t - T.check - 0.16) / T.step, 0, N - 1), REST, smooth(seg(t, seenAt(N) + 0.1, seenAt(N) + 1)));
    else if (s < Infinity) to = lerp(clamp((s - 0.81) / 0.17, 0, N - 1), REST, smooth(seg(s, 2.35, 2.6)));
    lens += (to - lens) * (done && (s === Infinity || s < 0.8) ? ease(9) : 1); // it runs back up while the icons turn back
  }
  const warm = (x: number, y: number, size: number) =>
    near.k * Math.exp(-((x - near.x) ** 2 + (y - near.y) ** 2) / (2 * size * size));

  /** Clean: the rows, each on its way into its icon. */
  function rows(env: Env) {
    const { ctx, t, ramp, fade } = env;
    const surge = 130 * runs[1] - 130 * (1 - smooth(seg(last[1], 0, 1.3))) * Math.min(1, runs[1]);
    const wait = (g.icons - g.gate + 110) * (1 - easeOut(seg(t, T.rows, T.rows + 1.7), 2.4));
    const gone = drift(t) + surge;
    const stop = g.icons - g.r + 2;
    ctx.lineCap = ctx.lineJoin = "round";
    for (let i = 0; i < N; i++) {
      const { list, total, w, from } = g.dashes[i];
      ctx.globalAlpha = fade[1] * lit[i];
      ctx.lineWidth = w;
      for (const b of list) {
        for (let at = ((b.x + from + gone) % total) + g.gate - 70; at < stop + 40; at += total) {
          const a = Math.max(g.gate + 4, at - wait);
          const z = Math.min(stop, at - wait + b.len);
          if (z - a < 0.5) continue;
          ctx.strokeStyle = ramp(0.24 + 0.4 * seg(a, g.gate, g.icons) + 0.2 * (b.k - 0.5));
          ctx.beginPath();
          for (let x = a; ; x = Math.min(z, x + 7)) {
            ctx.lineTo(x, track(env, i, x));
            if (x >= z) break;
          }
          ctx.stroke();
        }
      }
    }
  }

  /** Identify: the icons, the magnifier, and every account's own line on its way to the others. */
  function accounts(env: Env) {
    const { ctx, t, ramp, rgba, fade } = env;
    for (let i = 0; i < N; i++) {
      const { who } = ROWS[i];
      const q1 = seg(g.reach(i, t), -g.strands[i], 0);
      if (q1 <= 0) continue;
      const y0 = iconY(env, i);
      const tone = (a: number) => (who === "person" ? ramp(0.42, a) : rgba(COLOUR[who], a));
      const paint = ctx.createLinearGradient(g.icons, 0, g.chart, 0);
      paint.addColorStop(0, tone(fade[2]));
      paint.addColorStop(0.58, tone((fade[2] + fade[3]) / 2));
      paint.addColorStop(0.9, rgba("--look-odds", fade[3] ** 2.2));
      ctx.globalAlpha = lit[i];
      ctx.fillStyle = paint;
      ctx.beginPath();
      const far = g.chart - g.icons;
      const rise = g.line[0].y - y0;
      // there along its upper edge and back along the lower one, as its width changes on the way
      for (let k = 0; k < 82; k++) {
        const q = (q1 * Math.min(k, 81 - k)) / 40;
        const w = g.thin * lerp(WIDTH[who], 3, smooth(seg(q, 0.45, 0.95)));
        const slope = (rise * 6 * q * (1 - q)) / far;
        const h = ((k < 41 ? 0.5 : -0.5) * w) / Math.hypot(1, slope);
        ctx.lineTo(g.icons + far * q - slope * h, y0 + rise * smooth(q) + h);
      }
      ctx.fill();
    }

    const show = lensIn(env);
    const nearest = Math.round(lens);
    const ring = g.rowY(g.icons, lens);
    const icon = (i: number) => {
      const a = easeOut(seg(t, T.icons + i * 0.05, T.icons + 0.45 + i * 0.05));
      if (a <= 0) return;
      const { who } = ROWS[i];
      const person = who === "person";
      const f = turned(env, i);
      const big = 1 + 0.5 * show * Math.exp(-(((i - lens) / 0.42) ** 2));
      const r = g.r * lerp(0.6, 1, a) * big * (person ? 0.92 : 1);
      ctx.globalAlpha = a * fade[2] * lit[i];
      badge(env, f < 0.5 ? "person" : who, g.icons, iconY(env, i), r, person ? 1 : Math.max(0.04, Math.abs(Math.cos(Math.PI * f))));
    };
    const R = g.R * lerp(0.7, 1, show);
    const { who } = ROWS[nearest];
    const found = who !== "person" && turned(env, nearest) > 0.5 && Math.abs(nearest - lens) < 0.3;
    const rim = found ? rgba(COLOUR[who]) : ramp(0.62);
    const handle = (a: number, b: number, w: number) => {
      ctx.lineWidth = w;
      ctx.beginPath();
      ctx.moveTo(g.icons + (R + a) * 0.72, ring + (R + a) * 0.694);
      ctx.lineTo(g.icons + (R + b) * 0.72, ring + (R + b) * 0.694);
      ctx.stroke();
    };
    if (show > 0) {
      // the glass and its handle, under the icons
      ctx.globalAlpha = show * fade[2];
      ctx.strokeStyle = rim;
      ctx.lineCap = "round";
      handle(5, 21, 6.5);
      handle(0, 6, 3);
      ctx.globalAlpha = show;
      circle(ctx, g.icons, ring, R);
      ctx.fillStyle = rgba("--bgColor-default");
      ctx.fill();
      ctx.fillStyle = ramp(0.3, 0.14 * fade[2]);
      ctx.fill();
    }
    for (let i = 0; i < N; i++) if (i !== nearest) icon(i);
    icon(nearest);
    if (show > 0) {
      ctx.globalAlpha = show * fade[2];
      ctx.strokeStyle = rim;
      ctx.lineWidth = 3;
      circle(ctx, g.icons, ring, R);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  function draw(env: Env) {
    const { ctx, t, ramp, rgba, font, fade, since } = env;
    for (const i of [0, 1]) {
      if (since[i] < last[i]) runs[i]++;
      last[i] = since[i];
    }
    point(env);

    // the line under everything; on the right it is the time axis. A narrow window's picture stands on its steps' lines
    if (!env.narrow) {
      ctx.strokeStyle = rgba("--borderColor-default");
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, g.yb + 0.5);
      ctx.lineTo(lerp(0, g.W, smooth(seg(t, 0, 3))), g.yb + 0.5);
      ctx.stroke();
    }

    // Fetch
    const len = g.gate + 60;
    const run = runs[0] - (1 - smooth(seg(last[0], 0, 1.3))) * Math.min(1, runs[0]);
    const pushed = (drift(t) * 0.9 + len * 0.5 * run) / len - 1.02 * (1 - easeOut(seg(t + g.early, -0.25, 1.9), 2));
    const late = 0.45 * (1 - easeOut(seg(t, 0, 2.3), 2));
    for (const d of g.cloud) {
      const q = d.p + pushed - d.d * late;
      if (q < 0) continue;
      const p = q % 1;
      const free = 1 - smooth(seg(p, 0.35, 0.985));
      const loose = g.c0 + d.off * (d.off < 0 ? g.up : g.down) * (0.72 + 0.48 * (1 - p)) + Math.sin(t * 0.45 + d.w) * 5 * free;
      let x = lerp(-60, g.gate, p);
      let y = g.rowY(g.gate, d.i) * (1 - free) + loose * free;
      const w = warm(x, y, 46) * free;
      if (w > 0.01) {
        const dx = x - near.x;
        const dy = y - near.y;
        const m = Math.hypot(dx, dy) || 1;
        x += (dx / m) * 28 * w;
        y += (dy / m) * 28 * w;
      }
      ctx.globalAlpha = (0.55 + 0.45 * d.k) * fade[0] * quiet;
      ctx.fillStyle = ramp(0.02 + 0.52 * d.d + 0.12 * p);
      circle(ctx, x, y, lerp(d.s, g.dashes[d.i].w / 2, smooth(seg(p, 0.6, 1))) * smooth(seg(1 - p, 0, 0.04)));
      ctx.fill();
    }
    rows(env);
    ctx.globalAlpha = 1;

    // the rest is one picture for as long as nothing in it changes: drawing it anew is most of the work, and its edges
    // would flicker. It is copied pixel for pixel, so not while a narrow window glides
    const was = look;
    const times = [Math.min(t, T.end), Math.min(clock(env), T.end), again(env)];
    const pointer = near.x > g.chart - 160 ? [near.x, near.y, near.k] : [];
    look = [...times, lens, ...lit, ...fade, ...pointer].map((v) => v.toFixed(3)).join();
    const { a: scale, e: left } = ctx.getTransform();
    if (look !== was || left % 1) story(env);
    else {
      if (look !== kept) {
        picture.width = Math.ceil(g.W * scale);
        picture.height = ctx.canvas.height;
        const c = picture.getContext("2d")!;
        c.scale(scale, scale);
        story({ ...env, ctx: c });
        kept = look;
      }
      ctx.drawImage(picture, 0, 0, picture.width / scale, picture.height / scale);
    }

    // not in the picture: a canvas outside the page smooths type in another way
    ctx.globalAlpha = told(env) * Math.max(0.62, fade[3] * quiet); // 4.5:1 even while something else is pointed at
    ctx.font = font(600, g.label);
    ctx.textAlign = "center";
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = rgba("--fgColor-default");
    const news = "News breaks";
    const edge = g.W - 12 - ctx.measureText(news).width / 2; // the words stay clear of it in a small window
    ctx.fillText(news, Math.min(g.nx, edge), g.mark - 10);
  }

  /** How far the news has come out. */
  const told = (env: Env) => smooth(seg(clock(env), T.news, T.news + 0.45));

  /**
   * Identify and Visualize: the odds, the crowd coming up under them, the big dots swelling out of it; then the news, then
   * the jump.
   */
  function story(env: Env) {
    const { ctx, t, ramp, rgba, fade } = env;
    const now = clock(env);
    const head = g.front(now);
    const some = (1 - quiet) / 0.65;
    for (const q of g.bets) q.on = smooth(seg(now, q.t, q.t + 0.45));
    ctx.globalAlpha = fade[3];
    ctx.lineWidth = 1;
    const rule = ctx.createLinearGradient(g.chart, 0, g.chart + 180, 0);
    rule.addColorStop(0, rgba("--borderColor-default", 0));
    rule.addColorStop(1, rgba("--borderColor-default", 0.8 * smooth(seg(t, 3.1, 3.7))));
    ctx.strokeStyle = rule;
    for (const k of [0.5, 0.75, 1]) {
      const y = Math.floor(lerp(g.yb, g.roof, k)) + 0.5;
      ctx.beginPath();
      let above = false;
      for (const q of g.line) {
        const on = q.x < g.W + 2 && (q.y > y + 1 || q.s > head);
        if (on === above) continue;
        above = on;
        if (on) ctx.moveTo(q.x, y);
        else ctx.lineTo(q.x, y);
      }
      ctx.stroke();
    }
    for (const c of g.crowd) {
      for (const d of c.dots) {
        const on = smooth(seg(now, d.t, d.t + 0.28));
        if (on <= 0) break;
        const lights = d.i < 0 ? 0 : (lit[d.i] - 0.14) / 0.86;
        const own = some * lights;
        let r = on * lerp(d.r + 0.09 * g.p * warm(c.x, d.y, 50), 0.54 * g.p, own);
        if (d.under) r = Math.min(r, d.far - d.under.R * d.under.on); // it makes room as the big one swells
        if (r <= 0) continue;
        ctx.globalAlpha = fade[3] * lerp(quiet, 1, lights);
        ctx.fillStyle = own > 0 ? ramp(lerp(d.tone, 0.68, own), lerp(d.a, 1, own)) : d.ink;
        circle(ctx, c.x, d.y, r);
        ctx.fill();
      }
    }
    if (told(env) > 0) {
      ctx.globalAlpha = fade[3] * quiet;
      ctx.lineCap = "butt";
      ctx.strokeStyle = rgba("--fgColor-muted");
      ctx.lineWidth = 1.25;
      ctx.setLineDash([3, 4]);
      ctx.beginPath();
      ctx.moveTo(g.nx, g.mark);
      ctx.lineTo(g.nx, lerp(g.mark, g.yb, told(env)));
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (head > 0) {
      const paint = ctx.createLinearGradient(g.chart, 0, g.chart + 140, 0); // the account pointed at runs on into the odds
      paint.addColorStop(0, rgba("--look-odds"));
      paint.addColorStop(1, rgba("--look-odds", 1 - 0.3 * some));
      ctx.globalAlpha = fade[3];
      ctx.strokeStyle = paint;
      ctx.lineWidth = 3 * g.thin;
      ctx.lineCap = ctx.lineJoin = "round";
      ctx.beginPath();
      ctx.moveTo(g.chart - 1, g.line[0].y);
      for (const q of g.line) {
        if (q.s > head) break;
        ctx.lineTo(q.x, q.y);
      }
      ctx.stroke();
    }

    accounts(env);

    for (const q of g.bets) {
      if (q.on <= 0) continue;
      ctx.globalAlpha = fade[3] * lit[q.i];
      badge(env, q.who, q.x, q.y, q.r * q.on, 1, 0);
    }
    ctx.globalAlpha = 1;
  }

  return {
    /** When each step begins and, last, when the story is told: the line of a step under a narrow window fills in between. */
    begins: [0, T.rows + 0.3, T.check + 0.05, seenAt(N - 1) + 0.15, T.end],
    /** The second at which the picture has settled: reduced motion shows that. */
    rest: 12,
    /** When each step's label comes in on a wide window, and how long its part takes to play again, in seconds. */
    labelAt: [0.3, 1, 2, 3.6],
    replay: [1.3, 1.3, 2.6, 3.6],
    /** How long a narrow window stays at a step that plays again. */
    stay: [2.2, 2.2, 2.9, 3.6],
    /**
     * Measures for a new size or theme. Returns where each step's label starts, where a narrow window's left edge is to
     * show each step, and from where on nothing that drifts is in it.
     */
    layout(env: Env) {
      g = place(env);
      look = kept = "";
      // 17 is an icon's largest radius: a start that went with the height of the steps would lay the scene out for ever
      return { starts: [env.copy.x, g.gate, g.icons - 17, g.chart], stops: g.stops, clear: g.icons + g.R + 12 };
    },
    /** A narrow window's left edge at second t: slowly off to the icons, and on with the odds as they run. */
    pan(t: number) {
      const [, , look, rest] = g.stops;
      return look * smooth(seg(t, 0.8, 3.3)) + (rest - look) * smooth(seg(t, 2.7, T.odds));
    },
    draw,
    /** The next frame is the story's first again. */
    reset: () => runs.fill(0),
  };
}
