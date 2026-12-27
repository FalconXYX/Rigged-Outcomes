// Where the highlighted users' names stand: beside their dot when there is room, else up a thin line. No two names or
// lines touch, and a name keeps clear of the odds line and the events' labels, whose rows are picked here too. Pure, so
// test/timeline.mjs runs it in plain Node: no import here.

export interface Circle {
  x: number;
  y: number;
  r: number;
}

export interface Rect {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
}

export interface Name extends Circle {
  key: number;
  text: string;
  /** The text's width, px. */
  w: number;
}

export interface PlacedName {
  key: number;
  text: string;
  /** The text's start or end (`anchor`), and its baseline. */
  x: number;
  y: number;
  anchor: "start" | "end";
  /** From the dot's edge to the text, when the name stands away from its dot. */
  line: [number, number][] | null;
}

/** px between two lines. */
const GAP = 6;
/** px a name's text keeps from its line, and its box from the text. */
const OFF = 8;
const PAD = 3;
/** What a dot under a name costs, in px of line. In a low chart the names come before the dots they cover. */
const DOT_COSTS = [80, 20, 0];

const overlaps = (a: Rect, b: Rect) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;

/** Does a circle touch a rect? */
export function circleHitsRect(c: Circle, b: Rect): boolean {
  const nx = Math.max(b.x0, Math.min(c.x, b.x1));
  const ny = Math.max(b.y0, Math.min(c.y, b.y1));
  return (c.x - nx) ** 2 + (c.y - ny) ** 2 < c.r * c.r;
}

/** What the names keep clear of. */
export interface Around {
  /** The plot's width, px. */
  W: number;
  /** The dots without a name: covered only where nothing else is free. */
  dots: readonly Circle[];
  /** The events' labels. */
  labels: readonly Rect[];
  /** The odds line's highest and lowest px between two x; null while it is hidden. */
  odds: ((x0: number, x1: number) => [number, number] | null) | null;
}

/** The rows the events' labels may fill: visitors' markers would otherwise cover the chart. */
export const EVENT_ROWS = 3;

/**
 * Each event's label (`w` px wide, at `x`) in the first row where it touches none, inside 0 to `W`: the market's own
 * events first, then the ones visitors added. Row -1 where all are taken: its line stands without a label.
 */
export function placeEvents<E extends { x: number; w: number; added?: boolean }>(events: readonly E[], W: number): (E & { cx: number; row: number })[] {
  const rows = Array.from({ length: EVENT_ROWS }, (): { cx: number; w: number }[] => []);
  return [...events]
    .sort((a, b) => Number(!!a.added) - Number(!!b.added) || a.x - b.x)
    .map((e) => {
      const cx = Math.min(Math.max(e.x, e.w / 2), W - e.w / 2);
      const row = rows.findIndex((r) => r.every((o) => Math.abs(o.cx - cx) >= (o.w + e.w) / 2 + GAP));
      rows[row]?.push({ cx, w: e.w });
      return { ...e, cx, row };
    })
    .sort((a, b) => a.x - b.x);
}

/** Places the names. One that fits nowhere is left out: its dot keeps its ring and its tooltip. */
export function placeNames(names: readonly Name[], around: Around): PlacedName[] {
  let best: PlacedName[] = [];
  for (const cost of DOT_COSTS) {
    const placed = attempt(names, around, cost);
    if (placed.length > best.length) best = placed;
    if (best.length === names.length) break;
  }
  return best;
}

function attempt(names: readonly Name[], { W, dots, labels, odds }: Around, dotCost: number): PlacedName[] {
  const order = [...names].sort((a, b) => a.x - b.x || b.y - a.y);
  // Names stand left of their lines, each line at least GAP left of the next, so none crosses the dots after it.
  const lines = order.map((n) => n.x);
  for (let i = order.length - 2; i >= 0; i--) lines[i] = Math.min(lines[i], lines[i + 1] - GAP);
  // One without that room stands right of its line, and so do those whose name would reach back over that line.
  let wall = 0;
  const toRight = order.map((n, i) => {
    if (lines[i] - OFF - n.w - PAD >= wall || n.x + OFF + n.w + PAD > W) return false;
    lines[i] = i ? Math.max(n.x, lines[i - 1] + GAP) : n.x;
    wall = lines[i] + GAP;
    return true;
  });

  const all = [...dots, ...order];
  const taken: Rect[] = [...labels]; // and the names placed so far, with their lines
  const boxAt = (x0: number, y: number, w: number): Rect => ({ x0: x0 - PAD, x1: x0 + w + PAD, y0: y - 12, y1: y + 4 });
  const free = (b: Rect) => {
    if (b.x0 < 0 || b.x1 > W || b.y0 < 0 || taken.some((r) => overlaps(r, b))) return false;
    const line = odds?.(b.x0, b.x1);
    return !line || line[0] > b.y1 || line[1] < b.y0;
  };
  const covered = (b: Rect) => all.filter((d) => circleHitsRect(d, b)).length;

  const place = (i: number): PlacedName | null => {
    const n = order[i];
    const top = n.y - n.r;
    /** Whether a name here stands where another one's line may go up. */
    const inTheWay = (b: Rect) => order.some((o, j) => j !== i && lines[j] > b.x0 - PAD && lines[j] < b.x1 + PAD && b.y0 < o.y - o.r);
    const beside = [
      [n.x - n.w / 2, top - 6],
      [n.x + 6 - n.w, top - 6],
      [n.x - n.r - 5 - n.w, n.y + 4],
      [n.x + n.r + 5, n.y + 4],
    ].find(([x, y]) => {
      const b = boxAt(x, y, n.w);
      return free(b) && !inTheWay(b) && covered(b) === 0;
    });
    if (beside) {
      taken.push(boxAt(beside[0], beside[1], n.w));
      return { key: n.key, text: n.text, x: beside[0] + n.w, y: beside[1], anchor: "end", line: null };
    }
    const lx = lines[i];
    for (const right of [toRight[i], !toRight[i]]) {
      const x0 = right ? lx + OFF : lx - OFF - n.w;
      let best: { y: number; cost: number } | null = null;
      for (let y = top - 12; y > 14 && top - y < (best?.cost ?? Infinity); y -= 2) {
        const b = boxAt(x0, y, n.w);
        const run = { x0: lx - 1, x1: lx + 1, y0: y - 4, y1: top };
        if (!free(b) || taken.some((r) => overlaps(r, run)) || (right !== toRight[i] && inTheWay(b))) continue;
        const cost = covered(b) * dotCost + top - y;
        if (!best || cost < best.cost) best = { y, cost };
      }
      if (!best) continue;
      const { y } = best;
      taken.push(boxAt(x0, y, n.w), { x0: lx - 2, x1: lx + 2, y0: y - 4, y1: top });
      const bend = Math.max(y - 4, top - Math.abs(lx - n.x));
      const line: [number, number][] = [[n.x, top], [lx, bend], [lx, y - 4], [right ? x0 - PAD : x0 + n.w + PAD, y - 4]];
      return { key: n.key, text: n.text, x: right ? x0 : x0 + n.w, y, anchor: right ? "start" : "end", line };
    }
    return null;
  };

  // the first of each side stands lowest, and the next ones pass over it
  const turn = [...order.keys()];
  return [...turn.filter((i) => !toRight[i]), ...turn.filter((i) => toRight[i]).reverse()].map(place).filter((n) => n !== null);
}
