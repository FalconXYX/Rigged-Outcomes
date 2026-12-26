import * as d3 from "d3";
import type { PreviewBet } from "../../types";

// What the pointer reads on a card's chart. test/home.mjs loads this file in plain Node, so it imports types and d3 only.

/** What a key lights or hides on every card. */
export type Series = "whale" | "odds" | "crowd" | "hi";

/** A bet as drawn: its middle and radius in px. */
export interface Dot extends PreviewBet {
  x: number;
  y: number;
  r: number;
}

/** A moment on the chart: where it stands, its time, the odds then, and the bet when it is one. */
export interface Reading {
  x: number;
  y: number;
  t: number;
  odds?: number;
  bet?: Dot;
}

/** What readAt needs of a chart. */
export interface Readable {
  width: number;
  /** The baseline's y. */
  bottom: number;
  /** In the order they are drawn. */
  dots: Dot[];
  /** The odds line's points, by time. */
  line: Reading[];
}

/** px from the pointer within which a bet answers. */
const REACH = 12;

/**
 * What a pointer at x, y is on: the nearest bet in reach (on a tie the one on top), else the nearest point of the odds.
 * Null off the chart, and where the series that would answer is hidden.
 */
export function readAt({ width, bottom, dots, line }: Readable, x: number, y: number, hidden: ReadonlySet<string>): Reading | null {
  if (x < -REACH || x > width + REACH || y < 0 || y > bottom + REACH) return null;
  let bet: Dot | undefined;
  let best = REACH;
  for (const d of dots) {
    const away = Math.hypot(d.x - x, d.y - y);
    if (away <= best && !hidden.has(d.hi ? "hi" : "whale")) [bet, best] = [d, away];
  }
  if (bet) return { x: bet.x, y: bet.y, t: bet.t, odds: bet.odds, bet };
  if (hidden.has("odds") || !line.length) return null;
  return line[d3.bisector((p: Reading) => p.x).center(line, x)];
}
