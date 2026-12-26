import * as d3 from "d3";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import type { Trader, TradersData } from "../../types";
import { TipRow, Tooltip } from "../../components/ui";
import { Glyph } from "../../components/who";
import { fmtInt, fmtPct, fmtUSD, fmtUSDCompact } from "../../lib/format";
import { cssVar, duration, ease } from "../../lib/motion";
import { useSize } from "../../lib/useSize";
import {
  groupOf,
  type ChartCard,
  type Focus,
  type Group,
  type Grouping,
  type Pin,
  type TreemapCategory,
  type TreemapLeaf,
  type TreemapNode,
  type TreemapRoot,
  type TreemapWallet,
  tint,
} from "./groups";
import { font, headerMix, inkOn, restMix, subInkOn, textWidth, tileName, useFontVersion, usePalette } from "./paint";
import { GroupKey } from "./ScoreCard";
import "./treemap.css";

const HEADER = 20; // category header band height
const GAP = 2; // surface gap between tiles
const TILE_RX = 2; // tile corners: the system's 2px, not pills
/** Ordinary whales fill the biggest tiles, so theirs are a step quieter and the flagged ones lead. */
const QUIET: Record<string, string> = { normal: "var(--look-tile-2)", typical: "var(--look-tile-1)", notable: "var(--look-tile-2)" };
const tileColor = (g: Group) => QUIET[g.id] ?? g.color;
/** Least wallet-area depth a header band may leave its category (below this the band moves aside or goes). */
const MIN_LEAF = 16;
/** A header's icon: its diameter, and the gap on either side of it. */
const ICON = 14;
const ICON_GAP = 3;
/** The least room a header keeps after its text. */
const HDR_PAD = 7;

interface Rect {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/**
 * Where a category's header band sits. "top" is the usual band over the
 * wallets; a block too short for that (a full-width strip of a small
 * category) gets a "side" band at its left instead; a block too small for
 * either shows only its wallets ("none"), named by the key and the tooltip.
 */
type HeaderMode = { mode: "top" } | { mode: "side"; width: number } | { mode: "none" };

interface Placed {
  key: string;
  kind: "header" | "wallet" | "rest";
  category: string;
  node: TreemapCategory | TreemapLeaf;
  rect: Rect;
  opacity: number;
  /** Header placement (header items only). */
  band?: "top" | "side";
}

type Layout = Map<string, Placed>;

interface Props {
  data: TradersData;
  tree: TreemapRoot;
  grouping: Grouping;
  /** Tooltip body and pinned card for a wallet. */
  card: ChartCard;
  focus: Focus;
  onFocus: (f: Focus) => void;
  onLeave: () => void;
  pin: Pin | null;
  onPin: (p: Pin | null) => void;
  zoomCat: string | null;
  onZoom: (c: string | null) => void;
  walletRows: Map<string, number[]>;
  /** Tallest the chart may be (px); it is never shorter than 260. */
  maxHeight: number;
}

const childrenOf = (n: TreemapNode) => (n.kind === "root" || n.kind === "category" ? (n.children as TreemapNode[]) : undefined);

/**
 * Largest-first, except each category's "N more accounts" remainder, which goes
 * last: named wallets lead the reading (and Tab) order, and walletTile lays
 * the remainder out after them, at its full, honest area.
 */
function hierarchy(node: TreemapNode) {
  return d3
    .hierarchy<TreemapNode>(node, childrenOf)
    .sum((n) => (n.kind === "wallet" || n.kind === "rest" ? Math.max(0, n.value) : 0))
    .sort((a, b) => Number(a.data.kind === "rest") - Number(b.data.kind === "rest") || (b.value ?? 0) - (a.value ?? 0));
}

type RNode = d3.HierarchyRectangularNode<TreemapNode>;
const sq = d3.treemapSquarify.ratio(1.25);

/**
 * Squarify, except a block holding a remainder tile: there the named wallets
 * get one band (top or left, squarified inside) and the remainder the other,
 * cut whichever way gives both the squarer shapes. Plain squarify with the
 * remainder sorted last would close a row on the 15th wallet alone, leaving
 * it a full-width sliver. A remainder too small for a slab of its own is
 * squarified among the wallets by value.
 */
function walletTile(node: RNode, x0: number, y0: number, x1: number, y1: number) {
  const kids = node.children ?? [];
  const rest = kids.find((k) => k.data.kind === "rest");
  const total = node.value ?? 0;
  if (!rest || kids.length < 2 || !(total > 0)) return sq(node, x0, y0, x1, y1);
  const f = 1 - (rest.value ?? 0) / total;
  const w = x1 - x0;
  const h = y1 - y0;
  const asp = (a: number, b: number) => (a > 0 && b > 0 ? Math.max(a / b, b / a) : Infinity);
  const across = Math.max(asp(w * f, h), asp(w * (1 - f), h)); // named left, remainder right
  const down = Math.max(asp(w, h * f), asp(w, h * (1 - f))); // named top, remainder below
  if (Math.min(across, down) > 4 && f > 0.5) {
    // A remainder this small can't dominate: squarify it in plain value order (no sliver row).
    // (A large remainder keeps its own slab below, or the value order would put it first.)
    const byValue = [...kids].sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
    return sq({ children: byValue, value: total } as unknown as RNode, x0, y0, x1, y1);
  }
  const named = { children: kids.filter((k) => k !== rest), value: total - (rest.value ?? 0) } as unknown as RNode;
  // Prefer named wallets on top: a full-width band keeps their tiles wide enough to label.
  if (down <= across * 1.35) {
    const ym = y0 + h * f;
    sq(named, x0, y0, x1, ym);
    Object.assign(rest, { x0, y0: ym, x1, y1 });
  } else {
    const xm = x0 + w * f;
    sq(named, x0, y0, xm, y1);
    Object.assign(rest, { x0: xm, y0, x1, y1 });
  }
}

const squarify = (W: number, H: number) =>
  d3
    .treemap<TreemapNode>()
    .tile(walletTile)
    .size([W, H])
    .paddingInner((n) => (n.depth === 0 ? GAP + 2 : GAP));

/* ── Header labels ─────────────────────────────────────────────────── */

interface HeaderLabel {
  /** Category name (bold), or null for the percentage alone. */
  name: string | null;
  /** Share of the total stake, or null for the name or the icon alone. */
  pct: string | null;
  /** Category volume, right-aligned. */
  money: string | null;
}

/** Width a header needs for its icon, name and percentage, with the room around them. */
function labelWidth(name: string | null, pct: string | null, fs: number) {
  return (
    ICON_GAP +
    ICON +
    ICON_GAP +
    (name ? textWidth(name, font(600, fs)) : 0) +
    (name && pct ? 5 : 0) +
    (pct ? textWidth(pct, font(500, fs)) : 0) +
    (name || pct ? HDR_PAD : 0)
  );
}

const pctText = (cat: TreemapCategory) => `${cat.pctOfTotal.toFixed(1)}%`;

/**
 * The richest header that fits `w`. The $ goes first, then the %, the name last, since two categories share a colour:
 * full name + % + $ → short name + % + $ → short name + % → short name → % → icon.
 */
function headerLabel(cat: TreemapCategory, w: number, fs: number, withMoney = true): HeaderLabel | null {
  const pct = pctText(cat);
  const money = fmtUSDCompact(cat.value);
  const moneyW = 14 + textWidth(money, font(500, fs));
  const ladder: [string | null, string | null, boolean][] = [
    [cat.name, pct, true],
    [cat.short, pct, true],
    [cat.short, pct, false],
    [cat.short, null, false],
    [null, pct, false],
    [null, null, false],
  ];
  for (const [name, p, m] of ladder) {
    if (m && !withMoney) continue;
    if (labelWidth(name, p, fs) + (m ? moneyW : 0) + 1 <= w) return { name, pct: p, money: m ? money : null };
  }
  return null;
}

/** Pick each category's header band from its (header-less) block. */
function headerMode(cat: TreemapCategory, w: number, h: number, fs: number): HeaderMode {
  const topLeaf = h - HEADER - GAP;
  const topOK = topLeaf >= MIN_LEAF && w >= labelWidth(null, null, fs);
  const topShare = topOK ? topLeaf / h : 0;
  if (topShare >= 0.6) return { mode: "top" };
  // Short block: a band at the left keeps the wallets the block's full height.
  let side: number | null = null;
  if (h >= ICON) {
    const pct = pctText(cat);
    const options: [string | null, string | null][] = [
      [cat.short, pct],
      [cat.short, null],
      [null, pct],
      [null, null],
    ];
    for (const [name, p] of options) {
      const bandW = Math.ceil(labelWidth(name, p, fs) + 1);
      if (w - bandW - GAP >= Math.max(32, w * 0.4)) {
        side = bandW;
        break;
      }
    }
  }
  const sideShare = side != null ? (w - side - GAP) / w : 0;
  if (side != null && sideShare > topShare) return { mode: "side", width: side };
  return topOK ? { mode: "top" } : { mode: "none" };
}

/** Overview: categories with a header band (top, side or none), wallets inside. */
function layoutAll(tree: TreemapRoot, W: number, H: number, fs: number): { placed: Layout; leafAreas: Map<string, Rect> } {
  // Pass 1: category blocks. A node's own padding never moves the node, so
  // these are the blocks pass 2 lays out too.
  const blocks = squarify(W, H)(hierarchy(tree));
  const modes = new Map<string, HeaderMode>();
  for (const c of blocks.children ?? []) {
    const cat = c.data as TreemapCategory;
    modes.set(cat.key, headerMode(cat, c.x1 - c.x0, c.y1 - c.y0, fs));
  }
  // Pass 2: wallets inside each block, under (or beside) its band.
  const root = squarify(W, H)
    .paddingTop((n) => (n.depth === 1 && modes.get(n.data.key)?.mode === "top" ? HEADER + GAP : 0))
    .paddingLeft((n) => {
      const m = n.depth === 1 ? modes.get(n.data.key) : undefined;
      return m?.mode === "side" ? m.width + GAP : 0;
    })(hierarchy(tree));

  const placed: Layout = new Map();
  const leafAreas = new Map<string, Rect>();
  for (const c of root.children ?? []) {
    const cat = c.data as TreemapCategory;
    const m = modes.get(cat.key) ?? { mode: "none" };
    // The wallets' area (block minus header band) is what a zoom maps onto the full chart.
    leafAreas.set(cat.category, {
      x0: m.mode === "side" ? Math.min(c.x1, c.x0 + m.width + GAP) : c.x0,
      y0: m.mode === "top" ? Math.min(c.y1, c.y0 + HEADER + GAP) : c.y0,
      x1: c.x1,
      y1: c.y1,
    });
    if (m.mode !== "none") {
      placed.set(cat.key, {
        key: cat.key,
        kind: "header",
        category: cat.category,
        node: cat,
        rect:
          m.mode === "top"
            ? { x0: c.x0, y0: c.y0, x1: c.x1, y1: Math.min(c.y1, c.y0 + HEADER) }
            : { x0: c.x0, y0: c.y0, x1: Math.min(c.x1, c.x0 + m.width), y1: c.y1 },
        opacity: 1,
        band: m.mode,
      });
    }
    for (const l of c.children ?? []) {
      const leaf = l.data as TreemapLeaf;
      placed.set(leaf.key, {
        key: leaf.key,
        kind: leaf.kind,
        category: cat.category,
        node: leaf,
        rect: { x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1 },
        opacity: 1,
      });
    }
  }
  return { placed, leafAreas };
}

type AllLayout = ReturnType<typeof layoutAll>;

/** A category's wallets re-squarified to fill the chart. */
function layoutLeaves(tree: TreemapRoot, W: number, H: number, cat: string): Layout {
  const out: Layout = new Map();
  const node = tree.children.find((c) => c.category === cat);
  if (!node) return out;
  const root = d3.treemap<TreemapNode>().tile(walletTile).size([W, H]).paddingInner(GAP)(hierarchy(node));
  for (const l of root.children ?? []) {
    const leaf = l.data as TreemapLeaf;
    out.set(leaf.key, { key: leaf.key, kind: leaf.kind, category: cat, node: leaf, rect: { x0: l.x0, y0: l.y0, x1: l.x1, y1: l.y1 }, opacity: 1 });
  }
  return out;
}

const lerp = (a: number, b: number, e: number) => a + (b - a) * e;

/** Remainder-tile hatch: one pattern per category (pattern content can't inherit the tile's color). */
const HATCH = 7;
const hatchId = (c: string) => `tr-hatch-${c.replace(/[^A-Za-z0-9_-]/g, "_")}`;

/**
 * The overview under a partial zoom (e = 0 → overview, 1 → the category's
 * wallet area fills the chart). One affine map for every tile, so nothing
 * overlaps; tiles outside the category fade as they slide off.
 */
function zoomedOverview(all: AllLayout, cat: string, W: number, H: number, e: number): Layout {
  const a = all.leafAreas.get(cat);
  if (!a) return all.placed;
  const kx = W / Math.max(1e-6, a.x1 - a.x0);
  const ky = H / Math.max(1e-6, a.y1 - a.y0);
  const fx = (x: number) => lerp(x, (x - a.x0) * kx, e);
  const fy = (y: number) => lerp(y, (y - a.y0) * ky, e);
  const out: Layout = new Map();
  for (const [k, p] of all.placed) {
    const inside = p.category === cat && p.kind !== "header";
    out.set(k, {
      ...p,
      rect: { x0: fx(p.rect.x0), y0: fy(p.rect.y0), x1: fx(p.rect.x1), y1: fy(p.rect.y1) },
      opacity: inside ? 1 : 1 - e,
    });
  }
  return out;
}

/** Static layout for a zoom state (every key present, so hit-testing and highlights can look anything up). */
function staticLayout(tree: TreemapRoot, all: AllLayout, W: number, H: number, cat: string | null): Layout {
  if (!cat || !all.leafAreas.has(cat)) return all.placed;
  const out = zoomedOverview(all, cat, W, H, 1);
  for (const [k, p] of out) if (p.category === cat && p.kind !== "header") out.set(k, { ...p, opacity: 0 });
  for (const [k, p] of layoutLeaves(tree, W, H, cat)) out.set(k, p);
  return out;
}

interface Frame {
  base: Layout;
  overlay: Layout | null;
  overlayOpacity: number;
}

/**
 * Category zoom transition. In: affine zoom of the overview, then the
 * re-squarified wallets dissolve in on top. Out: the reverse. A resize or new
 * data snaps; a category shown or hidden fades in CSS. `onSettle` runs once
 * the new zoom level is on screen, animated or not.
 */
function useZoomTransition(tree: TreemapRoot, all: AllLayout | null, W: number, H: number, zoomCat: string | null, onSettle: () => void) {
  const [frame, setFrame] = useState<Frame | null>(null);
  const latest = useRef({ tree, all, W, H });
  const prevCat = useRef(zoomCat);

  useLayoutEffect(() => {
    latest.current = { tree, all, W, H };
  });

  useLayoutEffect(() => {
    const from = prevCat.current;
    prevCat.current = zoomCat;
    if (from === zoomCat) return;
    const cat = zoomCat ?? from;
    const total = duration("--ro-duration-chart-zoom");
    if (!cat || (from && zoomCat) || total <= 0 || !latest.current.all) {
      setFrame(null);
      onSettle();
      return;
    }
    const move = ease("--motion-easing-move");
    const enter = ease("--motion-easing-enter");
    const exit = ease("--motion-easing-exit");
    const zoomIn = zoomCat !== null;
    const SPLIT = 0.64; // share of the time spent on the affine zoom
    const at = (t: number): Frame | null => {
      const L = latest.current;
      if (!L.all) return null;
      const leaves = () => layoutLeaves(L.tree, L.W, L.H, cat);
      if (zoomIn) {
        if (t < SPLIT) return { base: zoomedOverview(L.all, cat, L.W, L.H, move(t / SPLIT)), overlay: null, overlayOpacity: 0 };
        return {
          base: zoomedOverview(L.all, cat, L.W, L.H, 1),
          overlay: leaves(),
          overlayOpacity: enter((t - SPLIT) / (1 - SPLIT)),
        };
      }
      const fade = 1 - SPLIT;
      if (t < fade) return { base: zoomedOverview(L.all, cat, L.W, L.H, 1), overlay: leaves(), overlayOpacity: 1 - exit(t / fade) };
      return { base: zoomedOverview(L.all, cat, L.W, L.H, 1 - move((t - fade) / SPLIT)), overlay: null, overlayOpacity: 0 };
    };
    setFrame(at(0));
    const timer = d3.timer((elapsed) => {
      const t = Math.min(1, elapsed / total);
      if (t >= 1) {
        timer.stop();
        setFrame(null);
        onSettle();
      } else setFrame(at(t));
    });
    return () => {
      timer.stop();
      setFrame(null);
    };
  }, [zoomCat]);

  return frame;
}

/* ── Label fitting ─────────────────────────────────────────────────── */

const PAD = 6;

function fit(text: string, f: string, maxW: number) {
  return textWidth(text, f) + 1 <= maxW;
}

interface LeafLabel {
  lines: { text: string; cls: string; size: number; f: string }[];
}

function leafLabel(p: Placed, fs: number): LeafLabel | null {
  const w = p.rect.x1 - p.rect.x0;
  const h = p.rect.y1 - p.rect.y0;
  const s1 = fs;
  const s2 = fs;
  const f1 = font(600, s1);
  const f2 = font(500, s2);
  const maxW = w - PAD * 2;
  const leaf = p.node as TreemapLeaf;
  const L1 = (text: string) => ({ text, cls: "l1", size: s1, f: f1 });
  const L2 = (text: string) => ({ text, cls: "l2", size: s2, f: f2 });

  // Candidate layouts, most complete first. The same text may wrap over more
  // lines; when nothing fits, the $ line goes first, then the whole label.
  let candidates: ReturnType<typeof L1>[][];
  const money = fmtUSD(leaf.value);
  if (leaf.kind === "wallet") {
    const addr = `${leaf.id.slice(0, 6)}…`;
    const share = `(${leaf.pctOfTotal.toFixed(1)}%)`;
    candidates = [
      [L1(leaf.label), L2(money)],
      [L1(addr), L1(share), L2(money)],
      [L1(leaf.label)],
      [L1(addr), L1(share)],
    ];
  } else {
    const n = `${leaf.count} more account${leaf.count === 1 ? "" : "s"}`;
    candidates = [
      [L1(leaf.label)],
      [L1(n), L2(money)],
      [L1(`${leaf.count} more`), L1(leaf.count === 1 ? "account" : "accounts"), L2(money)],
      [L1(`+${fmtInt(leaf.count)}`), L2(money)],
      [L1(`+${fmtInt(leaf.count)}`)],
    ];
  }
  for (const lines of candidates) {
    const need = PAD * 2 - 3 + lines.reduce((a, l) => a + l.size * (l.cls === "l1" ? 1.25 : 1.3), 0);
    if (h >= need && lines.every((l) => fit(l.text, l.f, maxW))) return { lines };
  }
  return null;
}

/* ── Component ─────────────────────────────────────────────────────── */

export function Treemap({ data, tree, grouping, card, focus, onFocus, onLeave, pin, onPin, zoomCat, onZoom, walletRows, maxHeight }: Props) {
  const [wrapRef, { width: W }] = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const pal = usePalette();
  const mix = restMix(pal.surface);
  const hdrMix = headerMix(pal.surface);
  // Label ink per fill, from the colors the browser actually paints in this
  // theme: light or dark ink, whichever contrasts more (every category clears
  // 4.5:1 that way in both themes). Re-resolved when the theme changes.
  const inks = useMemo(() => {
    const out: Record<string, { solid: string; rest: string; hdr: string; hdrSub: string }> = {};
    for (const g of grouping.groups) {
      const band = pal.color(tint(g.color, hdrMix));
      out[g.id] = {
        solid: inkOn(pal.color(tileColor(g)), pal),
        rest: inkOn(pal.color(tint(g.color, mix)), pal),
        hdr: inkOn(band, pal),
        hdrSub: subInkOn(band, pal),
      };
    }
    return out;
  }, [pal, mix, hdrMix, grouping]);
  const groupFor = useCallback((id: string): Group => grouping.byId.get(id) ?? grouping.groups[0], [grouping]);
  const [tip, setTip] = useState<{ key: string; x: number; y: number } | null>(null);
  const [kbKey, setKbKey] = useState<string | null>(null);
  // Roving tabindex: the treemap is one Tab stop (this tile), arrow keys walk
  // the tiles. Survives blur so Shift+Tab back lands where the visitor left.
  const [rovingKey, setRovingKey] = useState<string | null>(null);

  const H = W > 0 ? Math.round(Math.max(260, Math.min(W, maxHeight))) : 0; // on a short window the score tab's three charts still fit
  const fs = useMemo(() => parseFloat(cssVar("--ro-chart-text")) || 12, []);

  const traderAt = useCallback((row: number): Trader | undefined => data.traders[row], [data]);
  const siblingsOf = (tr: Trader) => (walletRows.get(tr.id)?.length ?? 1) - 1;

  const fontVersion = useFontVersion();
  const all = useMemo(() => {
    void fontVersion; // side-band widths are measured text
    return W > 0 ? layoutAll(tree, W, H, fs) : null;
  }, [tree, W, H, fs, fontVersion]);
  const display = useMemo<Layout>(() => (all ? staticLayout(tree, all, W, H, zoomCat) : new Map()), [all, tree, W, H, zoomCat]);
  const [settled, setSettled] = useState(0);
  const onSettle = useCallback(() => setSettled((n) => n + 1), []);
  const frame = useZoomTransition(tree, all, W, H, zoomCat, onSettle);
  const animating = frame !== null;

  // Labels fade in only as a zoom settles. Any other remount (resize, font
  // swap) shows them at full ink at once — never a half-faded label.
  const [labelsFade, setLabelsFade] = useState(false);
  const wasAnimating = useRef(false);
  useLayoutEffect(() => {
    const ended = wasAnimating.current && !animating;
    wasAnimating.current = animating;
    if (!ended) return;
    setLabelsFade(true);
    const id = window.setTimeout(() => setLabelsFade(false), duration("--ro-duration-chart"));
    return () => window.clearTimeout(id);
  }, [animating]);

  // Leaving a category that vanished (e.g. new data) falls back to the overview.
  useEffect(() => {
    if (zoomCat && !tree.children.some((c) => c.category === zoomCat)) onZoom(null);
  }, [zoomCat, tree, onZoom]);

  const items = useMemo(() => [...(frame?.base ?? display).values()], [frame, display]);
  const overlayItems = useMemo(() => (frame?.overlay ? [...frame.overlay.values()] : null), [frame]);

  /** Keyboard order: every tile that is drawn and interactive, in layout order (category by category). */
  const kbOrder = useMemo(
    () => items.filter((p) => p.opacity > 0.5 && p.rect.x1 - p.rect.x0 >= 0.5 && p.rect.y1 - p.rect.y0 >= 0.5).map((p) => p.key),
    [items],
  );
  const tabStop = rovingKey && kbOrder.includes(rovingKey) ? rovingKey : (kbOrder[0] ?? null);

  /* ── Highlight ───────────────────────────────────────────────────── */

  const onKey = useMemo<((p: Placed) => boolean) | null>(() => {
    if (!focus) return null;
    if (focus.kind === "category") {
      const c = focus.category;
      return (p) => p.category === c;
    }
    if (focus.kind === "rest") {
      const k = `rest:${focus.category}`;
      return (p) => p.key === k || (p.kind === "header" && p.category === focus.category);
    }
    const tr = traderAt(focus.row);
    if (!tr) return null;
    const gid = groupOf(grouping, focus.row).id;
    const wk = `w:${focus.row}`;
    const target = display.has(wk) ? wk : `rest:${gid}`;
    return (p) => p.key === target || (p.kind === "header" && p.category === gid);
  }, [focus, traderAt, display, grouping]);

  const outlineKey = useMemo(() => {
    if (focus?.kind === "wallet") {
      const tr = traderAt(focus.row);
      if (!tr) return null;
      return display.has(`w:${focus.row}`) ? `w:${focus.row}` : `rest:${groupOf(grouping, focus.row).id}`;
    }
    if (focus?.kind === "rest") return `rest:${focus.category}`;
    return null;
  }, [focus, traderAt, display, grouping]);

  /* ── Events (delegated) ──────────────────────────────────────────── */

  const placedAt = (el: EventTarget | null): Placed | null => {
    const g = (el as Element | null)?.closest?.("[data-key]");
    const k = g?.getAttribute("data-key");
    return k ? (display.get(k) ?? null) : null;
  };

  const focusFor = useCallback(
    (p: Placed): Focus => {
      if (p.kind === "header") return { kind: "category", category: p.category, source: "treemap" };
      if (p.kind === "rest") return { kind: "rest", category: p.category, source: "treemap" };
      return { kind: "wallet", row: (p.node as TreemapWallet).row, source: "treemap" };
    },
    [],
  );

  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    if (animating) return;
    const p = placedAt(e.target);
    if (!p || p.opacity < 0.5) {
      setTip(null);
      onLeave();
      return;
    }
    const rect = svgRef.current!.getBoundingClientRect();
    if (e.pointerType !== "touch") setTip({ key: p.key, x: e.clientX - rect.left, y: e.clientY - rect.top });
    onFocus(focusFor(p));
  };

  const activate = (p: Placed) => {
    if (p.kind === "header") onZoom(zoomCat === p.category ? null : p.category);
    else if (p.kind === "rest") {
      if (!zoomCat) onZoom(p.category);
    } else {
      const row = (p.node as TreemapWallet).row;
      onPin(pin?.row === row ? null : { row, source: "treemap" });
    }
  };

  const onClick = (e: MouseEvent<SVGSVGElement>) => {
    if (animating) return;
    const p = placedAt(e.target);
    if (!p || p.opacity < 0.5) {
      onPin(null);
      return;
    }
    setTip(null);
    activate(p);
  };

  const focusTile = (key: string, opts?: FocusOptions) => {
    svgRef.current?.querySelector<SVGGElement>(`[data-key="${CSS.escape(key)}"]`)?.focus(opts);
  };

  // A zoom re-lays the tiles and drops the focused one (or the crumb that started it): focus returns to a tile.
  useEffect(() => {
    if (!settled) return;
    const a = document.activeElement;
    if ((!a || a === document.body) && tabStop) focusTile(tabStop, { preventScroll: true });
  }, [settled]); // eslint-disable-line react-hooks/exhaustive-deps

  const onKeyDown = (e: KeyboardEvent<SVGGElement>, p: Placed) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      activate(p);
      return;
    }
    if (animating || !kbOrder.length) return;
    const i = kbOrder.indexOf(p.key);
    let next: string | undefined;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = kbOrder[(i + 1) % kbOrder.length];
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = kbOrder[(i - 1 + kbOrder.length) % kbOrder.length];
    else if (e.key === "Home") next = kbOrder[0];
    else if (e.key === "End") next = kbOrder[kbOrder.length - 1];
    if (next === undefined) return;
    e.preventDefault();
    focusTile(next);
  };

  /* ── Render ──────────────────────────────────────────────────────── */

  const pinnedKey = pin ? `w:${pin.row}` : null;
  const tipPlaced = tip ? display.get(tip.key) : undefined;
  const kbPlaced = kbKey ? display.get(kbKey) : undefined;
  const docked = W > 0 && W < 520;
  const pinTrader = pin ? traderAt(pin.row) : undefined;
  const pinPlaced = pinnedKey ? display.get(pinnedKey) : undefined;
  const showPin = !!pinTrader && pin?.source === "treemap" && (docked || (!!pinPlaced && pinPlaced.opacity > 0.5 && !animating));

  const tipFor = (p: Placed) => {
    if (p.kind === "header") {
      const c = p.node as TreemapCategory;
      return (
        <>
          <div className="tip-title tr-tip-title tr-tip-cat-title">
            <GroupKey group={groupFor(c.category)} />
            {c.name}
          </div>
          <TipRow value={fmtUSD(c.value)} label="Volume" />
          <TipRow value={fmtPct(c.pctOfTotal)} label="of total whale stake" />
          <TipRow value={fmtInt(c.count)} label={c.count === 1 ? "account" : "accounts"} />
          <div className="tip-sub">{zoomCat === c.category ? "Click to zoom out" : "Click to zoom in"}</div>
        </>
      );
    }
    const leaf = p.node as TreemapLeaf;
    if (leaf.kind === "rest") {
      return (
        <>
          <div className="tip-title tr-tip-title">
            {fmtInt(leaf.count)} more account{leaf.count === 1 ? "" : "s"}
          </div>
          <div className="tr-tip-cat">
            <GroupKey group={groupFor(leaf.category)} />
            {groupFor(leaf.category).label}
          </div>
          <TipRow value={fmtUSD(leaf.value)} label="Combined position" />
          <TipRow value={fmtPct(leaf.pctOfTotal)} label="of total whale stake" />
          <TipRow value={fmtPct(leaf.pctOfCategory)} label={`of ${grouping.noun}`} />
          <div className="tip-sub">
            Smaller than the top 15 in this {grouping.noun}
            {zoomCat ? "" : " · click to zoom in"}
          </div>
        </>
      );
    }
    const tr = traderAt(leaf.row);
    if (!tr) return null;
    return (
      <card.TipBody
        trader={tr}
        group={groupFor(leaf.category)}
        extra={
          <>
            <TipRow value={fmtPct(leaf.pctOfTotal)} label="of total whale stake" />
            <TipRow value={fmtPct(leaf.pctOfCategory)} label={`of ${grouping.noun}`} />
          </>
        }
        siblings={siblingsOf(tr)}
        footer={pin?.row === leaf.row ? "Pinned · click again to unpin" : "Click to pin details"}
      />
    );
  };

  const tileEl = (p: Placed, keyPrefix = "") => {
    const { x0, y0, x1, y1 } = p.rect;
    const w = x1 - x0;
    const h = y1 - y0;
    if (w < 0.5 || h < 0.5 || p.opacity <= 0.01) return null;
    const cat = p.category;
    const group = groupFor(cat);
    const ink = inks[cat] ?? inks[grouping.groups[0].id];
    const node = p.node;
    const hiddenCat = node.hidden;
    const dim = onKey && !onKey(p);
    const op = p.opacity * (hiddenCat ? 0.2 : 1);
    const interactive = p.opacity > 0.5;
    // React wants `key` on the element itself, never inside a spread.
    const key = keyPrefix + p.key;
    const common = {
      "data-key": p.key,
      className: `tile tile-${p.kind}${dim ? " dim" : ""}${p.key === outlineKey ? " hl" : ""}${p.key === pinnedKey ? " pinned" : ""}`,
      style: { opacity: op },
      // One tile per treemap is in the Tab order; the base layer only (the zoom overlay repeats keys).
      tabIndex: interactive && !keyPrefix && p.key === tabStop ? 0 : -1,
      role: "button",
      onKeyDown: (e: KeyboardEvent<SVGGElement>) => onKeyDown(e, p),
      onFocus: (e: FocusEvent<SVGGElement>) => {
        setRovingKey(p.key);
        // Keyboard focus only: a mouse click also focuses the tile, but the pointer tooltip covers that.
        if (!e.currentTarget.matches(":focus-visible")) return;
        setKbKey(p.key);
        onFocus(focusFor(p));
      },
      onBlur: () => {
        setKbKey(null);
        onLeave();
      },
    };

    if (p.kind === "header") {
      const c = node as TreemapCategory;
      const lab = !animating && !zoomCat && h >= ICON ? headerLabel(c, w, fs, p.band !== "side") : null;
      const cy = y0 + h / 2;
      const r = ICON / 2;
      const says = tileName([lab?.name, lab?.pct, lab?.money], [lab?.name ? "" : c.name, lab?.pct ? "" : pctText(c), lab?.money ? "" : fmtUSD(c.value)]);
      return (
        <g key={key} {...common} aria-label={`${says}. ${zoomCat === cat ? "Zoom out" : "Zoom in"}`}>
          <rect x={x0} y={y0} width={w} height={h} rx={Math.min(TILE_RX, h / 2, w / 2)} style={{ fill: tint(group.color, hdrMix) }} />
          {lab && (
            <g className="hdr-label">
              {/* Identity comes from the icon and its colour, the text stays ink. */}
              <circle cx={x0 + ICON_GAP + r} cy={cy} r={r} style={{ fill: group.color }} />
              <Glyph who={group.flagged ? "spy" : "whale"} x={x0 + ICON_GAP + r} y={cy} r={r} />
              {(lab.name || lab.pct) && (
                <text x={x0 + ICON_GAP + ICON + ICON_GAP} y={cy} dy="0.35em" style={{ fontSize: fs }}>
                  {lab.name && (
                    <tspan className="hdr-l" style={{ fill: ink.hdr }}>
                      {lab.name}
                    </tspan>
                  )}
                  {/* a space with no width: the label reads "Normal whale 96.9%" to a screen reader, drawn as before */}
                  {lab.name && lab.pct && <tspan style={{ fontSize: 0 }}> </tspan>}
                  {lab.pct && (
                    <tspan className="hdr-p" dx={lab.name ? 5 : 0} style={{ fill: ink.hdrSub }}>
                      {lab.pct}
                    </tspan>
                  )}
                </text>
              )}
              {lab.money && (
                <text x={x1 - HDR_PAD} y={cy} dy="0.35em" textAnchor="end" className="hdr-r" style={{ fontSize: fs, fill: ink.hdrSub }}>
                  {lab.money}
                </text>
              )}
            </g>
          )}
        </g>
      );
    }

    const leaf = node as TreemapLeaf;
    const rest = leaf.kind === "rest";
    // The remainder is many wallets, not one: a hatched wash, never a solid wallet fill.
    const fill = rest ? `url(#${hatchId(cat)})` : tileColor(group);
    const leafInk = rest ? ink.rest : ink.solid;
    const lab = !animating ? leafLabel(p, fs) : null;
    const rx = Math.min(TILE_RX, Math.min(w, h) / 3);
    const s1 = lab?.lines[0]?.size ?? 12;
    const shown = lab?.lines.map((l) => l.text) ?? [];
    return (
      <g
        key={key}
        {...common}
        aria-label={
          leaf.kind === "wallet"
            ? `${tileName(shown, [`account ${leaf.id}`, fmtUSD(leaf.value), [`${fmtPct(leaf.pctOfTotal)} of total`, fmtPct(leaf.pctOfTotal)]])}. Pin details`
            : tileName(shown, [[`${leaf.count} more account${leaf.count === 1 ? "" : "s"}`, " more"], fmtUSD(leaf.value)])
        }
      >
        <rect x={x0} y={y0} width={w} height={h} rx={rx} style={{ fill }} />
        {lab && (
          <text className={`leaf-text${rest ? " on-hatch" : ""}`} style={rest ? { fill: leafInk, stroke: tint(group.color, mix) } : { fill: leafInk }}>
            {lab.lines.map((l, i) => {
              let y = y0 + PAD + s1 * 0.95;
              for (let j = 0; j < i; j++) y += lab.lines[j + 1].size * (lab.lines[j + 1].cls === "l1" ? 1.25 : 1.3);
              return (
                <tspan key={i} className={l.cls} x={x0 + PAD} y={y} style={{ fontSize: l.size }}>
                  {/* the space keeps two lines from reading as one word; each line has its own x, so nothing moves */}
                  {l.text}{" "}
                </tspan>
              );
            })}
          </text>
        )}
      </g>
    );
  };

  // The ring on a tile (drawn last so neighbours never cover it), with a hairline of the page inside it, as a dot's has.
  const outline = (key: string | null) => {
    const p = key ? display.get(key) : undefined;
    if (!p || p.opacity < 0.5) return null;
    const { x0, y0, x1, y1 } = p.rect;
    const inset = (by: number) => ({ x: x0 + by, y: y0 + by, width: Math.max(0, x1 - x0 - 2 * by), height: Math.max(0, y1 - y0 - 2 * by), rx: TILE_RX });
    return (
      <>
        <rect className="tile-gap" {...inset(2.5)} />
        <rect className="tile-outline" {...inset(1)} />
      </>
    );
  };

  const tipKey = tip?.key ?? null;
  const tipAnchor = tipPlaced
    ? tip!
    : kbPlaced
      ? { x: (kbPlaced.rect.x0 + kbPlaced.rect.x1) / 2, y: (kbPlaced.rect.y0 + kbPlaced.rect.y1) / 2 }
      : null;
  const tipItem = tipPlaced ?? kbPlaced;
  const tipShown = !!tipItem && !!tipAnchor && !animating && !!(tipKey || kbKey);
  // The tooltip stays mounted so its live region is in place before the first readout; hidden, it keeps the last one while it fades.
  const lastTip = useRef<{ x: number; y: number; body: ReactNode }>({ x: 0, y: 0, body: null });
  if (tipShown) lastTip.current = { x: tipAnchor!.x, y: tipAnchor!.y, body: tipFor(tipItem!) };

  return (
    <div className="tr-treemap">
      <div ref={wrapRef} className="chart tr-chart" style={{ height: H || undefined }}>
        {W > 0 && (
          <>
            <svg
              ref={svgRef}
              width={W}
              height={H}
              className={`tr-svg tr-tm${animating ? " animating" : ""}${labelsFade ? " labels-fade" : ""}`}
              onPointerMove={onPointerMove}
              onPointerLeave={() => {
                setTip(null);
                onLeave();
              }}
              onClick={onClick}
            >
              <defs>
                {tree.children.map((c) => (
                  <pattern
                    key={c.category}
                    id={hatchId(c.category)}
                    width={HATCH}
                    height={HATCH}
                    patternUnits="userSpaceOnUse"
                    patternTransform="rotate(45)"
                  >
                    <rect width={HATCH} height={HATCH} style={{ fill: tint(groupFor(c.category).color, mix) }} />
                    <line x1={HATCH / 2} y1={0} x2={HATCH / 2} y2={HATCH} className="hatch-line" style={{ stroke: groupFor(c.category).color }} />
                  </pattern>
                ))}
              </defs>
              <rect width={W} height={H} className="tr-bg" />
              <g
                role="group"
                aria-label={`Whale positions by ${grouping.noun}. Arrow keys move between tiles; Enter pins an account or zooms a ${grouping.noun}.`}
              >
                {items.map((p) => tileEl(p))}
              </g>
              {overlayItems && <g style={{ opacity: frame?.overlayOpacity ?? 0 }}>{overlayItems.map((p) => tileEl(p, "o:"))}</g>}
              {!animating && outline(outlineKey !== pinnedKey ? outlineKey : null)}
              {/* Keyboard focus on a header or "N more" tile has no hover outline of its own: draw one. */}
              {!animating && kbKey !== outlineKey && kbKey !== pinnedKey && outline(kbKey)}
              {!animating && outline(pinnedKey)}
            </svg>
            <Tooltip x={lastTip.current.x} y={lastTip.current.y} visible={tipShown} containerWidth={W} containerHeight={H}>
              {lastTip.current.body}
            </Tooltip>
            {showPin && !docked && pinPlaced && (
              <card.PinCard
                trader={pinTrader!}
                group={groupOf(grouping, pin!.row)}
                totalVolume={tree.value}
                anchor={{ x: (pinPlaced.rect.x0 + pinPlaced.rect.x1) / 2, y: (pinPlaced.rect.y0 + pinPlaced.rect.y1) / 2 }}
                container={{ width: W, height: H }}
                onClose={() => onPin(null)}
              />
            )}
          </>
        )}
      </div>
      {showPin && docked && (
        <card.PinCard
          trader={pinTrader!}
          group={groupOf(grouping, pin!.row)}
          totalVolume={tree.value}
          docked
          onClose={() => onPin(null)}
        />
      )}
    </div>
  );
}
