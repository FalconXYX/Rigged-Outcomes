import * as d3 from "d3";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import type { RubricDisplay, Trader, TradersData } from "../../types";
import { Button } from "@primer/react";
import { Tooltip, ZoomHint, useZoomHint } from "../../components/ui";
import { useSize } from "../../lib/useSize";
import { cssVar, duration, ease } from "../../lib/motion";
import { plural } from "../../lib/format";
import { markerDiameter, ringRadius } from "./model";
import { groupOf, type ChartCard, type Focus, type Group, type Grouping, type Pin, type RingGuide } from "./groups";
import { font, textWidth, useFontVersion } from "./paint";
import "./constellation.css";

const HIT = 24;
const MAX_ZOOM = 8;

interface Dot {
  /** Row index into data.traders (the identity — one wallet can have several rows). */
  row: number;
  tr: Trader;
  /** The row's group (category or band). */
  g: Group;
  /** Base (unzoomed) screen position. */
  bx: number;
  by: number;
  /** Base marker radius. */
  r0: number;
}

interface Props {
  data: TradersData;
  grouping: Grouping;
  /** Rings and ring labels for this view. */
  guide: RingGuide;
  /** The Insider score tab's rubric; without one the chart shows risk categories. */
  rubric?: RubricDisplay;
  /** Tooltip body and pinned card for a wallet. */
  card: ChartCard;
  hidden: ReadonlySet<string>;
  focus: Focus;
  onFocus: (f: Focus) => void;
  onLeave: () => void;
  pin: Pin | null;
  onPin: (p: Pin | null) => void;
  restRows: Map<string, Set<number>>;
  /** Rows per wallet address, for the "other positions" note. */
  walletRows: Map<string, number[]>;
  totalVolume: number;
  /** Tallest the chart may be (px); it stays square up to this. */
  maxHeight: number;
  /** Each row's id for the tab change, on the chart the whales travel to (views/travel.ts). */
  keys?: string[];
}

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

/** Pointy-top hexagon (Plotly "hexagon") of circumradius r. */
function hexPath(r: number) {
  const h = (r * Math.sqrt(3)) / 2;
  return `M${h},${-r / 2}V${r / 2}L0,${r}L${-h},${r / 2}V${-r / 2}L0,${-r}Z`;
}

/** Angles tried for the ring labels' shared bearing (degrees clockwise from 12 o'clock): every 5, the nearest to 12 first. */
const RING_ANGLES = Array.from({ length: 73 }, (_, i) => (i % 2 ? 1 : -1) * Math.ceil(i / 2) * 5);
/** Degrees one label may then step along its own ring. */
const RING_STEPS = [0, 2, -2, 4, -4, 6, -6, 8, -8, 10, -10, 13, -13, 16, -16, 20, -20, 25, -25];

interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

const overlapArea = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));

/** How much of the dots a box would cover (≈ px², full weight when the center is inside). */
function dotCover(b: Box, dots: readonly { x: number; y: number; r: number }[]) {
  let s = 0;
  for (const d of dots) {
    const r = d.r + 1.5;
    if (d.x + r < b.x0 || d.x - r > b.x1 || d.y + r < b.y0 || d.y - r > b.y1) continue;
    const dist = Math.hypot(d.x - clamp(d.x, b.x0, b.x1), d.y - clamp(d.y, b.y0, b.y1));
    if (dist < r) s += Math.PI * r * r * (dist === 0 ? 1 : 1 - dist / r);
  }
  return s;
}

export function Constellation({
  data,
  grouping,
  guide,
  rubric,
  card,
  hidden,
  focus,
  onFocus,
  onLeave,
  pin,
  onPin,
  restRows,
  walletRows,
  totalVolume,
  maxHeight,
  keys,
}: Props) {
  const [wrapRef, { width: W }] = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const zoomRef = useRef<d3.ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const prevSize = useRef<{ W: number; H: number } | null>(null);
  const lastIdx = useRef(0);
  const kbIdx = useRef(-1);
  const [t, setT] = useState<d3.ZoomTransform>(d3.zoomIdentity);
  const [dragging, setDragging] = useState(false);
  const [svgFocused, setSvgFocused] = useState(false);
  const [hintShown, hintZoom] = useZoomHint();
  const fontVersion = useFontVersion();
  /** Chart text size (px), the same token constellation.css paints with. */
  const fs = useMemo(() => parseFloat(cssVar("--ro-chart-text")) || 12, []);
  /** The last wallet the tooltip showed: it stays mounted with that text while hidden, so the first step is announced (a11y #28). */
  const tipShown = useRef<{ row: number; footer: string } | null>(null);

  const side = Math.min(W, maxHeight);
  const H = side;
  const narrow = W < 480;
  const margin = narrow ? 6 : 10;
  const cx = W / 2;
  const cy = H / 2;
  // Dash's 8 + 40·√(pos/max) on a chart of ~580px; smaller charts shrink the 40 (down to 24), larger ones keep it.
  const spread = 40 * clamp(side / 580, 0.6, 1);
  const hexR = side < 480 ? 10 : 17.5;
  // Under 480 px the whole dot shrinks with the chart, the 8 too.
  const shrink = side < 480 ? side / 580 : 1;

  const maxPos = useMemo(() => d3.max(data.traders, (d) => d.position) ?? 1, [data]);
  /** The outer (dashed) ring: the lowest score the guide draws. */
  const outer = useMemo(() => ringRadius(Math.min(...guide.rings)), [guide]);

  // Pixels per data unit: the largest scale that keeps the risk-0 ring and every
  // dot (centre plus marker radius and stroke) inside the square, so the
  // constellation fills the box instead of a fixed ±130 domain.
  const ppu = useMemo(() => {
    const room = side / 2 - margin;
    let k = room / outer;
    for (const tr of data.traders) {
      const dist = Math.hypot(tr.x, tr.y);
      if (dist > 0) k = Math.min(k, (room - (shrink * markerDiameter(tr.position, maxPos, spread)) / 2 - 1) / dist);
    }
    return Math.max(0, k);
  }, [data, side, margin, maxPos, spread, shrink, outer]);

  /** All dots, in the grouping's draw order (lowest tier first, Dash's normal → critical); big under small within a group. */
  const dots: Dot[] = useMemo(() => {
    const rank = new Map(grouping.groups.map((g, i) => [g.id, i]));
    return data.traders
      .map((tr, row) => ({
        row,
        tr,
        g: groupOf(grouping, row),
        bx: cx + tr.x * ppu,
        by: cy - tr.y * ppu,
        r0: (shrink * markerDiameter(tr.position, maxPos, spread)) / 2,
      }))
      .sort((a, b) => rank.get(a.g.id)! - rank.get(b.g.id)! || b.tr.position - a.tr.position);
  }, [data, grouping, cx, cy, ppu, maxPos, spread, shrink]);

  const byCat = useMemo(() => {
    const m = new Map<string, Dot[]>();
    for (const g of grouping.groups) m.set(g.id, []);
    for (const d of dots) m.get(d.g.id)!.push(d);
    return m;
  }, [dots, grouping]);

  const byRow = useMemo(() => new Map(dots.map((d) => [d.row, d])), [dots]);

  const visible = useMemo(() => dots.filter((d) => !hidden.has(d.g.id)), [dots, hidden]);
  /** Keyboard order: largest positions first. */
  const kbOrder = useMemo(() => [...visible].sort((a, b) => b.tr.position - a.tr.position), [visible]);

  const rScale = t.k ** 0.3;
  const sx = useCallback((d: Dot) => t.x + t.k * d.bx, [t]);
  const sy = useCallback((d: Dot) => t.y + t.k * d.by, [t]);

  const delaunay = useMemo(
    () => d3.Delaunay.from(visible, (d) => t.x + t.k * d.bx, (d) => t.y + t.k * d.by),
    [visible, t],
  );

  /* ── d3.zoom ─────────────────────────────────────────────────────── */

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || W <= 0) return;
    const sel = d3.select(svg);
    const zoom = d3
      .zoom<SVGSVGElement, unknown>()
      .scaleExtent([1, MAX_ZOOM])
      .extent([
        [0, 0],
        [W, H],
      ])
      .translateExtent([
        [0, 0],
        [W, H],
      ])
      .filter((event: Event) => {
        // A plain wheel scrolls the page; ⌘/Ctrl + wheel (and trackpad pinch, which arrives as ctrl + wheel) zooms.
        if (event.type === "wheel") {
          const we = event as globalThis.WheelEvent;
          const zooms = we.ctrlKey || we.metaKey;
          if (!zooms) hintZoom();
          return zooms;
        }
        // One finger always scrolls the page (touch-action: pan-y); two fingers pinch and pan.
        if (event.type === "touchstart") return (event as TouchEvent).touches.length >= 2;
        const me = event as globalThis.MouseEvent;
        return !me.ctrlKey && !me.button;
      })
      .wheelDelta((event: globalThis.WheelEvent) => {
        const unit = event.deltaMode === 1 ? 0.05 : event.deltaMode ? 1 : 0.002;
        // Pinch sends small ctrl + wheel deltas and needs d3's 10× boost; a ⌘/Ctrl mouse notch (~100px) does not.
        const pinch = event.ctrlKey && event.deltaMode === 0 && Math.abs(event.deltaY) < 40;
        return clamp(-event.deltaY * unit * (pinch ? 10 : 1), -0.6, 0.6);
      })
      .on("start", (e: d3.D3ZoomEvent<SVGSVGElement, unknown>) => {
        const type = (e.sourceEvent as Event | null)?.type;
        if (type === "mousedown" || type === "touchstart") setDragging(true);
      })
      .on("zoom", (e: d3.D3ZoomEvent<SVGSVGElement, unknown>) => {
        setT(e.transform);
      })
      .on("end", () => setDragging(false));
    sel.call(zoom).on("dblclick.zoom", null);
    // A resize keeps the current zoom: rescale the pan with the chart, then re-constrain.
    const prev = prevSize.current;
    const cur = d3.zoomTransform(svg);
    prevSize.current = { W, H };
    if (prev && prev.W > 0 && prev.H > 0 && cur.k > 1.001) {
      zoom.transform(sel, d3.zoomIdentity.translate((cur.x * W) / prev.W, (cur.y * H) / prev.H).scale(cur.k));
      zoom.translateBy(sel, 0, 0);
    } else {
      zoom.transform(sel, d3.zoomIdentity);
    }
    zoomRef.current = zoom;
    return () => {
      sel.on(".zoom", null);
    };
  }, [W, H]);

  /** A view change (zoom, Reset, keyboard pan) on the chart's timing; null before d3.zoom is wired. */
  const glide = useCallback(() => {
    const svg = svgRef.current;
    const zoom = zoomRef.current;
    if (!svg || !zoom) return null;
    // Queued behind a running zoom or reset, which reads its scale at start and would otherwise be cut short.
    const busy = d3.active<SVGSVGElement, unknown, null, undefined>(svg);
    const tr = (busy ? busy.transition() : d3.select(svg).transition()).duration(duration("--ro-duration-chart")).ease(ease("--motion-easing-move"));
    return { zoom, tr };
  }, []);

  const zoomBy = useCallback(
    (factor: number | null) => {
      const g = glide();
      if (!g) return;
      if (factor == null) g.tr.call(g.zoom.transform, d3.zoomIdentity);
      else g.tr.call(g.zoom.scaleBy, factor);
    },
    [glide],
  );

  /* ── Hit testing ─────────────────────────────────────────────────── */

  const pick = useCallback(
    (clientX: number, clientY: number): Dot | null => {
      const svg = svgRef.current;
      if (!svg || visible.length === 0) return null;
      const rect = svg.getBoundingClientRect();
      const px = clientX - rect.left;
      const py = clientY - rect.top;
      const i = delaunay.find(px, py, Math.min(lastIdx.current, visible.length - 1));
      lastIdx.current = i;
      // The dot one sees under the pointer answers (the last one drawn), else the nearest.
      const d = visible.findLast((o) => Math.hypot(sx(o) - px, sy(o) - py) <= o.r0 * rScale) ?? visible[i];
      if (!d) return null;
      const dist = Math.hypot(sx(d) - px, sy(d) - py);
      return dist <= Math.max(HIT, d.r0 * rScale + 4) ? d : null;
    },
    [delaunay, visible, sx, sy, rScale],
  );

  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    if (e.pointerType === "touch" || dragging) return;
    const d = pick(e.clientX, e.clientY);
    if (d) onFocus({ kind: "wallet", row: d.row, source: "constellation" });
    else onLeave();
  };

  const onClick = (e: MouseEvent<SVGSVGElement>) => {
    const d = pick(e.clientX, e.clientY);
    if (d) onPin(pin?.row === d.row ? null : { row: d.row, source: "constellation" });
    else onPin(null);
  };

  const onKeyDown = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key === "+" || e.key === "=") return void zoomBy(1.6);
    if (e.key === "-" || e.key === "_") return void zoomBy(1 / 1.6);
    if (e.key === "0") return void zoomBy(null);
    if (!kbOrder.length) return;
    if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
      kbIdx.current = (kbIdx.current + step + kbOrder.length) % kbOrder.length;
      const d = kbOrder[kbIdx.current];
      onFocus({ kind: "wallet", row: d.row, source: "constellation" });
      // Zoomed in, the view follows the keyboard the way a drag follows the mouse (a11y #27).
      if (t.k > 1.001) {
        const g = glide();
        g?.tr.call(g.zoom.translateTo, d.bx, d.by);
      }
    } else if ((e.key === "Enter" || e.key === " ") && focus?.kind === "wallet" && focus.source === "constellation") {
      e.preventDefault();
      onPin({ row: focus.row, source: "constellation" });
    }
  };

  /* ── Highlight state ─────────────────────────────────────────────── */

  const isOn = useMemo<((d: Dot) => boolean) | null>(() => {
    if (!focus) return null;
    if (focus.kind === "wallet") {
      const row = focus.row;
      return (d) => d.row === row;
    }
    const cat = focus.category;
    if (focus.kind === "category") return (d) => d.g.id === cat;
    const rows = restRows.get(cat);
    return (d) => d.g.id === cat && !!rows?.has(d.row);
  }, [focus, restRows]);

  const focusDot = focus?.kind === "wallet" ? byRow.get(focus.row) : undefined;
  const pinDot = pin ? byRow.get(pin.row) : undefined;
  const showTip = !!focusDot && focus?.source === "constellation" && !dragging && !hidden.has(focusDot.g.id);
  if (showTip)
    tipShown.current = {
      row: focusDot.row,
      footer: pin?.row === focusDot.row ? "Pinned · click again to unpin" : svgFocused ? "Enter to pin details" : "Click to pin details",
    };
  const tipDot = tipShown.current ? byRow.get(tipShown.current.row) : undefined;

  /* ── Static layers in base coordinates (zoomed with one transform) ─ */

  // Each category's spokes come in two groups — its top-15 wallets and the
  // wallets folded into the treemap's "N more" tile — so hovering that tile
  // lights exactly the spokes of the dots it lights.
  const spokes = useMemo(
    () =>
      grouping.groups.map((g) => {
        const c = g.id;
        const rest = restRows.get(c);
        const line = (d: Dot) => <line key={d.row} x1={cx} y1={cy} x2={d.bx} y2={d.by} />;
        const all = byCat.get(c) ?? [];
        return {
          c,
          color: g.color,
          top: all.filter((d) => !rest?.has(d.row)).map(line),
          rest: rest ? all.filter((d) => rest.has(d.row)).map(line) : [],
        };
      }),
    [grouping, byCat, restRows, cx, cy],
  );

  const spokeClass = (c: string, part: "top" | "rest") => {
    if (!focus) return "";
    if (focus.kind === "wallet") return "dim";
    if (focus.kind === "rest") return focus.category === c && part === "rest" ? "on" : "dim";
    return focus.category === c ? "on" : "dim";
  };

  const zoomed = t.k > 1.001;
  const gT = `translate(${t.x},${t.y}) scale(${t.k})`;
  const csx = t.applyX(cx);
  const csy = t.applyY(cy);

  /* ── Label placement (base geometry, so nothing jumps while zooming) ── */

  /** The axis labels drawn: all of them, or only the outer two on a narrow score chart. */
  const ringLabelSet = useMemo(() => (rubric && W > 0 && W < 520 ? guide.labels.slice(0, 2) : guide.labels), [W, guide, rubric]);

  const placement = useMemo(() => {
    if (W <= 0) return null;
    void fontVersion;
    const pts = visible.map((d) => ({ x: d.bx, y: d.by, r: d.r0 }));
    const hex: Box = { x0: cx - hexR, y0: cy - hexR, x1: cx + hexR, y1: cy + hexR };
    // Where the Reset button sits once zoomed.
    const controls: Box = { x0: W - 104, y0: 0, x1: W, y1: 40 };
    // One bearing for all ring labels (a numeric axis), clear of the dots where possible.
    const labels = ringLabelSet.map((l) => ({ R: ringRadius(l.score) * ppu, w: textWidth(l.text, font(500, fs)) + 8 }));
    const boxAt = (l: { R: number; w: number }, th: number, out: number): Box => {
      const x = cx + (l.R + out) * Math.sin(th);
      const y = cy - (l.R + out) * Math.cos(th);
      return { x0: x - l.w / 2, y0: y - fs / 2 - 2, x1: x + l.w / 2, y1: y + fs / 2 + 2 };
    };
    const cost = (l: { R: number; w: number }, th: number, out: number) => {
      const b = boxAt(l, th, out);
      const off = b.x0 < 2 || b.x1 > W - 2 || b.y0 < 2 || b.y1 > H - 2 ? 1e4 : 0;
      return off + dotCover(b, pts) + 40 * (overlapArea(b, hex) + overlapArea(b, controls));
    };
    const angle = (d3.least(RING_ANGLES, (deg) => Math.abs(deg) * 0.1 + d3.sum(labels, (l) => cost(l, (deg * Math.PI) / 180, 0))) ?? 0) * (Math.PI / 180);
    // Each label may step a little along its ring, and the outer one just outside it, where no whale and no other label is.
    const taken: Box[] = [];
    return labels.map((l, i) => {
      const places = (i === 0 && !narrow ? [0, 8, 14] : [0]).flatMap((out) => RING_STEPS.map((step) => ({ out, step, th: angle + (step * Math.PI) / 180 })));
      const best = d3.least(places, (p) => {
        const b = boxAt(l, p.th, p.out);
        return cost(l, p.th, p.out) + 40 * d3.sum(taken, (o) => overlapArea(b, o)) + Math.abs(p.step) + p.out;
      })!;
      taken.push(boxAt(l, best.th, best.out));
      return best;
    });
  }, [W, H, cx, cy, ppu, hexR, visible, fs, fontVersion, ringLabelSet, narrow]);

  /* ── Render ─────────────────────────────────────────────────────── */

  const docked = W > 0 && W < 520;
  const pinTrader = pinDot?.tr;
  const anyHover = !!focusDot && !dragging;
  const cursor = anyHover ? "pointer" : zoomed ? (dragging ? "grabbing" : "grab") : "default";

  const dotEl = (d: Dot, cls: string) => {
    const r = d.r0 * rScale;
    const x = sx(d);
    const y = sy(d);
    return (
      <g key={d.row} className={cls}>
        <circle className="look-halo" cx={x} cy={y} r={r + 1.25} />
        <circle className="dot" data-w={keys?.[d.row]} cx={x} cy={y} r={r} />
      </g>
    );
  };

  // One account pointed at: the whole layer steps back at once, and the overlay below draws that account over it.
  const one = focus?.kind === "wallet";
  const lights = one ? null : isOn;
  const dotsEl = useMemo(
    () =>
      grouping.groups.map((g) => (
        <g key={g.id} data-g={g.id} className={`dot-cat${hidden.has(g.id) ? " off" : ""}`} style={{ fill: g.color }}>
          {(byCat.get(g.id) ?? []).map((d) => dotEl(d, lights && !lights(d) ? "dim" : ""))}
        </g>
      )),
    [grouping, hidden, byCat, sx, sy, rScale, keys, lights], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const ringLabels = ringLabelSet.map((l, i) => {
    const { th: ringAngle, out } = placement?.[i] ?? { th: 0, out: 0 };
    const R = ringRadius(l.score) * ppu * t.k + out;
    const x = csx + R * Math.sin(ringAngle);
    const y = csy - R * Math.cos(ringAngle);
    if (y < 8 || y > H - 8 || x < 20 || x > W - 20) return null;
    return (
      <text key={`${l.score}:${l.text}`} className="ring-label" x={x} y={y} dy="0.35em" textAnchor="middle">
        {l.text}
      </text>
    );
  });

  return (
    <div className="tr-constellation">
      <div ref={wrapRef} className="chart tr-chart" style={{ height: H || undefined }}>
        {W > 0 && (
          <>
            <svg
              ref={svgRef}
              width={W}
              height={H}
              className="tr-svg"
              data-travel={keys ? "" : undefined}
              role="application"
              aria-label={`${rubric ? "Score" : "Threat"} constellation of ${plural(data.traders.length, "whale")}. Arrow keys step through them, Enter pins one, plus and minus zoom.`}
              tabIndex={0}
              style={{ cursor }}
              onPointerMove={onPointerMove}
              onPointerLeave={() => !dragging && onLeave()}
              onClick={onClick}
              onKeyDown={onKeyDown}
              onFocus={(e) => setSvgFocused(e.currentTarget.matches(":focus-visible"))}
              onBlur={() => {
                setSvgFocused(false);
                if (focus?.source === "constellation") onLeave();
              }}
            >
              <rect width={W} height={H} className="tr-bg" />

              <g transform={gT}>
                <g className="rings">
                  {guide.rings.map((score) => (
                    <circle key={score} cx={cx} cy={cy} r={ringRadius(score) * ppu} />
                  ))}
                </g>
                <g className={`spoke-layer${focus ? " has-focus" : ""}`}>
                  {spokes.map(({ c, color, top, rest }) => (
                    <g key={c} data-cat={c} className={`spokes${hidden.has(c) ? " off" : ""}`} style={{ stroke: color }}>
                      <g className={`spoke-cat ${spokeClass(c, "top")}`}>{top}</g>
                      {rest.length > 0 && <g className={`spoke-cat ${spokeClass(c, "rest")}`}>{rest}</g>}
                    </g>
                  ))}
                </g>
              </g>

              {/* Highlighted spokes for the hovered / pinned wallet */}
              {[focusDot, pinDot !== focusDot ? pinDot : undefined].map(
                (d) =>
                  d &&
                  !hidden.has(d.g.id) && (
                    <line
                      key={`hl-${d.row}`}
                      className="spoke-hl"
                      x1={csx}
                      y1={csy}
                      x2={sx(d)}
                      y2={sy(d)}
                      style={{ stroke: d.g.color }}
                    />
                  ),
              )}

              <g className={one ? "dots-layer dim" : "dots-layer"}>{dotsEl}</g>

              <g className="ring-labels">{ringLabels}</g>

              {/* The market, at the core */}
              <g className="market" transform={`translate(${csx},${csy})`}>
                <path d={hexPath(hexR)} className="market-hex" />
              </g>

              {/* Hover + pin overlays (on top) */}
              {[pinDot, focusDot !== pinDot ? focusDot : undefined].map((d) => {
                if (!d || hidden.has(d.g.id)) return null;
                const r = d.r0 * rScale;
                const big = r * 1.18 + 2;
                const x = sx(d);
                const y = sy(d);
                return (
                  <g key={`ov-${d.row}`} data-g={d.g.id} className="dot-overlay" style={{ fill: d.g.color }}>
                    <circle className="look-halo" cx={x} cy={y} r={big + 3.5} />
                    <circle className="dot" cx={x} cy={y} r={big} />
                    <circle className="focus-ring" cx={x} cy={y} r={big + 3.5} />
                  </g>
                );
              })}
            </svg>

            {/* Wheel / pinch / keyboard do the zooming; the one control is the way back. */}
            {zoomed && (
              <div className="tr-zoom">
                <Button size="small" className="ro-btn tr-reset" onClick={() => { svgRef.current?.focus(); zoomBy(null); }} aria-label={`Reset ${t.k.toFixed(1)}× zoom`}>
                  Reset <span className="tabular">{t.k.toFixed(1)}×</span>
                </Button>
              </div>
            )}

            <Tooltip x={tipDot ? sx(tipDot) : 0} y={tipDot ? sy(tipDot) : 0} visible={showTip} containerWidth={W} containerHeight={H}>
              {tipDot && (
                <card.TipBody
                  trader={tipDot.tr}
                  group={tipDot.g}
                  siblings={(walletRows.get(tipDot.tr.id)?.length ?? 1) - 1}
                  footer={tipShown.current?.footer}
                />
              )}
            </Tooltip>

            <ZoomHint shown={hintShown} style={{ left: 0, width: W, height: H }} />

            {pinTrader && pinDot && pin?.source === "constellation" && !docked && !hidden.has(pinDot.g.id) && (
              <card.PinCard
                trader={pinTrader}
                group={pinDot.g}
                totalVolume={totalVolume}
                anchor={{ x: sx(pinDot!), y: sy(pinDot!) }}
                container={{ width: W, height: H }}
                onClose={() => onPin(null)}
              />
            )}
          </>
        )}
      </div>
      {pinTrader && pinDot && pin?.source === "constellation" && docked && (
        <card.PinCard
          trader={pinTrader}
          group={pinDot.g}
          totalVolume={totalVolume}
          docked
          onClose={() => onPin(null)}
        />
      )}
    </div>
  );
}
