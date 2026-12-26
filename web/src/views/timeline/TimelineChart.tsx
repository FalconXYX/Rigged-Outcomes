import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as RMouseEvent,
  type PointerEvent as RPointerEvent,
} from "react";
import * as d3 from "d3";
import type { TimelineData } from "../../types";
import { useSize } from "../../lib/useSize";
import { fmtOdds, fmtT, fmtUSD, plural, timeTickFormat, toDate } from "../../lib/format";
import { duration } from "../../lib/motion";
import { TipRow, Tooltip, ZoomHint, moved, useZoomHint } from "../../components/ui";
import { crowdDots } from "../../components/who";
import { useFontVersion } from "../traders/paint";
import {
  HOUR,
  areaPath,
  chartFont,
  clampDomain,
  dotAt,
  heightUnder,
  inDrawOrder,
  linePath,
  maxInside,
  nearestIndex,
  pinCorner,
  sameDomain,
  textWidth,
  timeTicks,
  usdTickFormat,
  usdTicks,
  whaleAutorange,
  whaleRadius,
  zoomDomain,
  type Corner,
  type Domain,
  type Dot,
  type View,
  type Visibility,
} from "./model";
import { useScrollDrop, useSettled, useTweened } from "./hooks";
import { keysHelp, useChartKeys } from "./keys";
import { placeNames } from "./names";
import { ReplayBar } from "./ReplayBar";
import { PinnedWhale, WhaleTip } from "./WhaleCard";
import { useReplayFrames, useReplaySnapshot, type ReplayEngine } from "./replay";

/** What the laptop's chart and the phone's both draw from. */
export interface ChartProps {
  tl: TimelineData;
  view: View;
  vis: Visibility;
  /** The series a key points at, which keeps its strength while the rest steps back. */
  lit: string | null;
  domain: Domain;
  /** Where the x-domain is heading (animation target) — y axes fit to this. */
  fitDomain: Domain;
  full: Domain;
  pinned: number | null;
  onPin: (i: number | null) => void;
  onDomain: (d: Domain) => void;
  onReset: () => void;
  /** Market replay: while it is active the chart reveals marks up to its playhead. */
  replay: ReplayEngine;
  /** Per bet: how many flags its account has (0 to 2), and its id on the way to another tab (travel.ts). */
  flags: readonly number[];
  keys: readonly string[];
}

/** Margin widths, desktop / mobile. */
const DESKTOP = { rNone: 18, bottom: 30 };
const MOBILE = { rNone: 10, bottom: 28 };
/** px between two of the crowd's dots, as on the cards. */
const CROWD_PITCH = 6;

/** The odds line's highest and lowest px between two x positions. */
function oddsBetween(
  tl: TimelineData,
  plot: { v0: number; kx: number; oy: (v: number) => number },
  x0: number,
  x1: number,
): [number, number] | null {
  const { t: ts, pct } = tl.odds;
  const i0 = Math.max(0, d3.bisectLeft(ts, plot.v0 + x0 / plot.kx) - 1);
  const i1 = Math.min(ts.length, d3.bisectRight(ts, plot.v0 + x1 / plot.kx) + 1);
  let lo = Infinity;
  let hi = -Infinity;
  for (let i = i0; i < i1; i++) {
    const y = plot.oy(pct[i]);
    if (y < lo) lo = y;
    if (y > hi) hi = y;
  }
  return i1 > i0 ? [lo, hi] : null;
}

/** A highlighted user's ink ring stands this far outside the dot, and the ring on the bet one points at or pins outside both. */
const INK_RING = 3.5;
const ringOf = (d: Dot) => d.r + (d.hi ? 6 : 3.5);

/** An event marker's place on the plot: its label's centre and row. */
interface Chip {
  e: { t: number; label: string };
  x: number;
  w: number;
  cx: number;
  row: number;
}

const chipKey = (c: Chip) => `${c.e.t}|${c.e.label}`;
/** The middle of its label: the first row stands over the plot, `top` px high, the next ones in it. */
const chipY = (c: Chip, top: number) => (c.row === 0 ? 16 - top : 12 + c.row * 20);

interface Hover {
  px: number;
  py: number;
  t: number;
  dot: Dot | null;
}

/** `height` is what the window leaves the chart (lib/useSize.ts's useRoom). */
export function TimelineChart(props: ChartProps & { height: number }) {
  const [ref, { width }] = useSize<HTMLDivElement>();
  return (
    <div ref={ref} className="chart tl-chart">
      {width > 0 && <ChartBody {...props} width={width} />}
    </div>
  );
}

function ChartBody({
  tl,
  view,
  vis,
  lit,
  domain,
  fitDomain,
  full,
  pinned,
  onPin,
  onDomain,
  onReset,
  replay,
  flags,
  keys,
  width,
  height,
}: ChartProps & { width: number; height: number }) {
  const fontsReady = useFontVersion();
  // Chart text is 12px (--ro-chart-text): labels, event names, titles and time tags at 600, ticks at 500 (the CSS paints the same).
  const { labelFont, tickFont } = useMemo(() => ({ labelFont: chartFont(600), tickFont: chartFont(500) }), []);
  const clipId = "tl-clip-" + useId().replace(/[^a-zA-Z0-9_-]/g, "");
  // Discrete replay changes (start / pause / checkpoint / end) re-render; the
  // playhead itself moves through DOM writes (see applyReplay below).
  const rp = useReplaySnapshot(replay);
  const replayOn = rp.active;
  const mobile = width < 640;
  const M = mobile ? MOBILE : DESKTOP;
  const hasOdds = tl.odds.t.length > 1;
  const showOdds = vis.odds && hasOdds;
  const hasEvents = tl.events.length > 0;
  const sizeScale = mobile ? 0.74 : 1;
  const topTarget = hasEvents ? 34 : 16;
  const plotHTarget = Math.max(80, height - topTarget - M.bottom);

  /* ── x padding: the domain is inset so edge dots are never cut in half ─ */
  const maxDisplay = useMemo(() => d3.max(tl.whales, (w) => w.display) || 1, [tl]);
  const maxR = useMemo(() => d3.max(tl.whales, (w) => whaleRadius(w, maxDisplay, sizeScale)) ?? 0, [tl, maxDisplay, sizeScale]);
  const padTarget = view === "crowd" || !tl.whales.length ? 0 : Math.ceil(maxR + 3);

  /* ── y fitting (to the settled / target x-domain) ─────────────────── */
  const maxAvg = useMemo(() => d3.max(tl.crowdHourly.avg) || 1, [tl]);
  const settled = useSettled(fitDomain, 110, sameDomain);
  const lastFit = useRef<{ w: [number, number]; c: number } | null>(null);
  const fit = useMemo(() => {
    const [s0, s1] = settled;
    // Whales drawn in the side padding count too (plot width estimated, to avoid a layout loop).
    const ext = padTarget > 0 ? ((s1 - s0) * padTarget) / Math.max(120, width - 140) : 0;
    const w =
      whaleAutorange(tl.whales, s0 - ext, s1 + ext, vis, maxDisplay, sizeScale, plotHTarget) ??
      lastFit.current?.w ??
      ([0, maxDisplay * 1.1] as [number, number]);
    const c = maxInside(tl.crowdHourly.t, tl.crowdHourly.avg, s0, s1) ?? lastFit.current?.c ?? maxAvg;
    return { w, c: c > 0 ? c : maxAvg };
  }, [tl, settled, vis, maxDisplay, maxAvg, sizeScale, plotHTarget, padTarget, width]);
  useEffect(() => {
    lastFit.current = fit;
  }, [fit]);
  // Dash: whale y autoranged by Plotly (markers + 5%); crowd y = [0, 1.1 × max(avg)]
  // in the crowd view and autoranged to the filled line (top = max / 0.95) in the comparison.
  const cTopTarget = view === "crowd" ? fit.c * 1.1 : fit.c / 0.95;
  const [wLo, wHi, cTop] = useTweened([fit.w[0], fit.w[1], cTopTarget]);

  /* ── margins sized from the tick labels they must hold ────────────── */
  const nY = Math.max(3, Math.round(plotHTarget / (mobile ? 70 : 82)));
  const gutter = mobile ? 28 : 32; // tick padding + rotated title + gaps
  const tickW = useMemo(() => {
    void fontsReady;
    const widest = (ticks: number[]) => {
      const f = usdTickFormat(ticks);
      return d3.max(ticks, (v) => textWidth(f(v), tickFont)) ?? 30;
    };
    return {
      w: widest(usdTicks(fit.w[0], fit.w[1], nY)),
      c: widest(usdTicks(0, cTopTarget, nY)),
      odds: textWidth("100%", tickFont),
    };
  }, [fit, cTopTarget, nY, tickFont, fontsReady]);
  const leftTarget = Math.ceil((view === "whales" ? tickW.w : tickW.c) + gutter);
  const rWhale = Math.ceil(tickW.w + gutter);
  const rOdds = Math.ceil(tickW.odds + gutter);
  const rightTarget = view === "cmp" ? rWhale + (showOdds ? rOdds : 0) : showOdds ? rOdds : M.rNone;
  const [mL, mR, mT, rW, padX] = useTweened([leftTarget, rightTarget, topTarget, rWhale, padTarget]);
  const mB = M.bottom;
  const plotW = Math.max(40, width - mL - mR);
  const plotH = Math.max(80, height - mT - mB);
  const pad = Math.max(0, Math.min(padX, (plotW - 20) / 2));
  const innerW = plotW - 2 * pad;

  /* ── scales ───────────────────────────────────────────────────────── */
  const plot = useMemo(() => {
    const [d0, d1] = domain;
    // The domain maps to [pad, plotW - pad]; [v0, v1] is what the plot shows.
    const kx = innerW / (d1 - d0);
    const v0 = d0 - pad / kx;
    const v1 = d1 + pad / kx;
    const sx = (t: number) => (t - v0) * kx;
    const xUtc = d3.scaleUtc().domain([toDate(v0), toDate(v1)]).range([0, plotW]);
    const wy = d3.scaleLinear().domain([wLo, wHi]).range([plotH, 0]);
    const cy = d3.scaleLinear().domain([0, cTop]).range([plotH, 0]);
    const oy = d3.scaleLinear().domain([0, 100]).range([plotH, 0]);
    return { d0, d1, v0, v1, kx, pad, innerW, sx, xUtc, wy, cy, oy, plotW, plotH };
  }, [domain, plotW, plotH, innerW, pad, wLo, wHi, cTop]);

  const wTicks = useMemo(() => usdTicks(wLo, wHi, nY), [wLo, wHi, nY]);
  const cTicks = useMemo(() => usdTicks(0, cTop, nY), [cTop, nY]);
  const leftScale = view === "whales" ? plot.wy : plot.cy;
  const leftTicks = view === "whales" ? wTicks : cTicks;

  /* ── marks ────────────────────────────────────────────────────────── */
  const paths = useMemo(() => {
    const { v0, v1, sx } = plot;
    const h = tl.crowdHourly;
    return {
      odds: showOdds ? linePath(tl.odds.t, tl.odds.pct, v0, v1, sx, plot.oy, plotW) : "",
      crowdAvg: view !== "whales" ? linePath(h.t, h.avg, v0, v1, sx, plot.cy, plotW) : "",
      crowdDots:
        view !== "whales" ? crowdDots(heightUnder(h.t, h.avg, v0, v1, sx, plot.cy, plotW, plotH), plotW, plotH, CROWD_PITCH) : "",
      crowdRaw: view === "crowd" ? areaPath(h.t, h.vol, v0, v1, sx, plot.cy, plotW, plotH) : "",
    };
  }, [plot, view, showOdds, tl, plotW, plotH]);

  const dots = useMemo(() => {
    const out: Dot[] = [];
    if (view === "crowd") return out;
    tl.whales.forEach((w, i) => {
      const hi = !!w.label;
      if (hi ? !vis.highlighted : !vis.whales) return;
      const r = whaleRadius(w, maxDisplay, sizeScale);
      const x = plot.sx(w.t);
      if (x < -r || x > plot.plotW + r) return;
      out.push({ i, x, y: plot.wy(w.display), r, hi });
    });
    return inDrawOrder(out, flags);
  }, [tl, plot, vis.whales, vis.highlighted, view, maxDisplay, sizeScale, flags]);

  const chips = useMemo((): Chip[] => {
    void fontsReady;
    if (!vis.events) return [];
    const list = tl.events
      .map((e) => ({ e, x: plot.sx(e.t), w: textWidth(e.label, labelFont) + 8 }))
      .filter((c) => c.x >= -0.5 && c.x <= plot.plotW + 0.5)
      .sort((a, b) => a.x - b.x);
    const rowsEnd: number[] = [];
    return list.map((c) => {
      const cx = Math.min(Math.max(c.x, c.w / 2), plot.plotW - c.w / 2);
      let row = rowsEnd.findIndex((end) => end + 6 <= cx - c.w / 2);
      if (row < 0) {
        row = rowsEnd.length;
        rowsEnd.push(0);
      }
      rowsEnd[row] = cx + c.w / 2;
      return { ...c, cx, row };
    });
  }, [tl, plot, vis.events, fontsReady, labelFont]);

  const names = useMemo(() => {
    void fontsReady;
    const own = dots
      .filter((d) => d.hi && d.x >= 0 && d.x <= plot.plotW)
      .map((d) => {
        const text = tl.whales[d.i].label ?? "";
        return { key: d.i, x: d.x, y: d.y, r: d.r + INK_RING + 0.5, text, w: textWidth(text, labelFont) };
      });
    return placeNames(own, {
      W: plot.plotW,
      dots: dots.filter((d) => !d.hi),
      labels: chips.map((c) => ({ x0: c.cx - c.w / 2, x1: c.cx + c.w / 2, y0: chipY(c, mT) - 8, y1: chipY(c, mT) + 8 })),
      odds: showOdds ? (x0, x1) => oddsBetween(tl, plot, x0, x1) : null,
    });
  }, [dots, chips, plot, mT, tl, fontsReady, labelFont, showOdds]);

  // A marker taken off the market (removed, or refused after its optimistic add) fades out where it stood.
  const [leaving, setLeaving] = useState<Chip[]>([]);
  const prevChips = useRef(chips);
  useLayoutEffect(() => {
    const prev = prevChips.current;
    prevChips.current = chips;
    // Chips also drop out on a pan, a zoom or the events toggle; only markers gone from the data fade.
    const kept = new Set(tl.events.map((e) => `${e.t}|${e.label}`));
    const gone = prev.filter((c) => !kept.has(chipKey(c)));
    if (!gone.length) return;
    setLeaving((l) => [...l, ...gone]);
    window.setTimeout(() => setLeaving((l) => l.filter((c) => !gone.includes(c))), duration("--ro-duration-close"));
  }, [chips, tl.events]);

  /* ── axes (d3 renders into refs) ──────────────────────────────────── */
  const xAxisRef = useRef<SVGGElement>(null);
  const leftAxisRef = useRef<SVGGElement>(null);
  const whaleRightRef = useRef<SVGGElement>(null);
  const oddsAxisRef = useRef<SVGGElement>(null);

  useLayoutEffect(() => {
    if (xAxisRef.current) {
      d3.select(xAxisRef.current).call(
        d3
          .axisBottom(plot.xUtc)
          // no date before the first trade or after the last
          .tickValues(timeTicks(plot.xUtc, plot.plotW, tickFont, mobile ? 85 : 140).filter((d) => +d >= full[0] * 1000 && +d <= tl.span.end * 1000))
          .tickSizeOuter(0)
          .tickSize(5)
          .tickPadding(7)
          .tickFormat((d) => timeTickFormat(d as Date)),
      );
    }
    const yAxis = (node: SVGGElement | null, axis: d3.Axis<d3.NumberValue>) => {
      if (!node) return;
      d3.select(node)
        .call(axis.tickSize(0).tickPadding(8))
        .call((g) => g.select(".domain").remove());
    };
    const leftFmt = usdTickFormat(leftTicks);
    yAxis(
      leftAxisRef.current,
      d3
        .axisLeft(leftScale)
        .tickValues(leftTicks)
        .tickFormat((v) => leftFmt(+v)),
    );
    if (view === "cmp") {
      const wFmt = usdTickFormat(wTicks);
      yAxis(
        whaleRightRef.current,
        d3
          .axisRight(plot.wy)
          .tickValues(wTicks)
          .tickFormat((v) => wFmt(+v)),
      );
    }
    if (showOdds) {
      yAxis(
        oddsAxisRef.current,
        d3
          .axisRight(plot.oy)
          .tickValues([0, 25, 50, 75, 100])
          .tickFormat((v) => `${+v}%`),
      );
    }
  }, [plot, leftScale, leftTicks, wTicks, view, showOdds, mobile, tickFont, full, tl]);

  /* ── interaction ──────────────────────────────────────────────────── */
  const overlayRef = useRef<SVGRectElement>(null);
  const zoomRef = useRef<d3.ZoomBehavior<SVGRectElement, unknown> | null>(null);
  const syncing = useRef(false);
  const dragRef = useRef(false);
  const lastPtr = useRef<{ px: number; py: number } | null>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const [dragging, setDragging] = useState(false);
  const [zoomHint, hintZoom] = useZoomHint();
  const stepped = useChartKeys({ tl, dots, domain, full, pinned, onPin, onDomain, onReset, replay, onStep: () => setHover(null) });

  const live = useRef({ plot, dots, domain, full, onDomain, replay });
  live.current = { plot, dots, domain, full, onDomain, replay };

  const hitTest = useCallback(
    (px: number, py: number): Dot | null => {
      const { dots, replay } = live.current;
      // Dots the replay has not reached yet are not there to hit.
      const here = replay.active ? dots.filter((d) => tl.whales[d.i].t <= replay.t) : dots;
      return dotAt(here, px, py, INK_RING, (d) => Math.max(d.r + 8, 20));
    },
    [tl],
  );

  const computeHover = useCallback(
    (px: number, py: number): Hover => {
      const { plot } = live.current;
      const dot = hitTest(px, py);
      const t = dot ? tl.whales[dot.i].t : Math.round((plot.v0 + px / plot.kx) / 60) * 60;
      return { px, py, t, dot };
    },
    [hitTest, tl],
  );

  // Keep the readout live while the domain moves under a still pointer.
  useEffect(() => {
    if (lastPtr.current && !dragRef.current) setHover(computeHover(lastPtr.current.px, lastPtr.current.py));
  }, [plot, dots, computeHover]);
  useScrollDrop(() => onPointerLeave());

  // Layout effect (declared before the sync below) so d3.zoom exists before
  // its transform is first mirrored from the domain. The overlay sits in a
  // group shifted by `pad`, so d3.zoom works in domain pixels [0, innerW].
  useLayoutEffect(() => {
    const el = overlayRef.current;
    if (!el) return;
    const z = d3
      .zoom<SVGRectElement, unknown>()
      .filter((ev: Event) => {
        const type = ev.type;
        if (type === "wheel" || type === "dblclick") return false; // handled below
        if (type.startsWith("touch")) return ((ev as TouchEvent).touches?.length ?? 0) >= 2; // pinch only
        const me = ev as MouseEvent;
        return !me.ctrlKey && !me.button;
      })
      .on("zoom", (ev: d3.D3ZoomEvent<SVGRectElement, unknown>) => {
        if (syncing.current) return;
        const src = ev.sourceEvent as Event | null;
        if (src && (src.type === "mousemove" || src.type === "touchmove") && !dragRef.current) {
          dragRef.current = true;
          setDragging(true);
          setHover(null);
        }
        const { full, plot, onDomain } = live.current;
        const t = ev.transform;
        const fw = full[1] - full[0];
        const d0 = full[0] + (t.invertX(0) / plot.innerW) * fw;
        const d1 = full[0] + (t.invertX(plot.innerW) / plot.innerW) * fw;
        onDomain(clampDomain([d0, d1], full));
      })
      .on("end", () => {
        if (syncing.current) return;
        if (dragRef.current) {
          dragRef.current = false;
          setDragging(false);
        }
      });
    zoomRef.current = z;
    d3.select(el).call(z).on("dblclick.zoom", null);

    // Same wheel contract as the traders constellation: a plain vertical wheel
    // scrolls the page; ⌘/Ctrl + wheel (and trackpad pinch, which arrives as
    // ctrl + wheel) zooms; a horizontal wheel or Shift + wheel pans.
    const onWheel = (ev: WheelEvent) => {
      const { domain, full, plot, onDomain } = live.current;
      const unit = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? plot.plotH : 1;
      const dx = ev.deltaX * unit;
      const dy = ev.deltaY * unit;
      const rect = el.getBoundingClientRect();
      const px = Math.min(Math.max(ev.clientX - rect.left, 0), plot.plotW);
      const zoom = ev.ctrlKey || ev.metaKey;
      // Shift + wheel: Chromium/WebKit already deliver it as deltaX; Firefox keeps deltaY.
      const pan = !zoom && (Math.abs(dx) > Math.abs(dy) || (ev.shiftKey && dy !== 0));
      let next: Domain;
      if (pan) {
        // Always claimed: a stray horizontal swipe would otherwise navigate back.
        const shift = (Math.abs(dx) > Math.abs(dy) ? dx : dy) / plot.kx;
        next = [domain[0] + shift, domain[1] + shift];
      } else if (zoom) {
        // Pinch sends small ctrl + wheel deltas; a ⌘/Ctrl mouse notch is ~100px.
        const pinch = ev.ctrlKey && ev.deltaMode === 0 && Math.abs(ev.deltaY) < 40;
        const factor = Math.pow(2, Math.max(-0.8, Math.min(0.8, dy * (pinch ? 0.012 : 0.0022))));
        next = zoomDomain(domain, full, factor, (px - plot.pad) / plot.innerW); // the time under the pointer stays put
      } else {
        hintZoom(); // the page scrolls; the chart says once how to zoom
        return;
      }
      // Claimed even at a zoom limit: ctrl + wheel would otherwise zoom the browser.
      ev.preventDefault();
      const c = clampDomain(next, full);
      if (!sameDomain(c, domain, 0.5)) onDomain(c);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      d3.select(el).on(".zoom", null);
      el.removeEventListener("wheel", onWheel);
    };
  }, []);

  // Mirror the domain into d3.zoom's stored transform (full → [0, innerW]).
  useLayoutEffect(() => {
    const z = zoomRef.current;
    const el = overlayRef.current;
    if (!z || !el) return;
    const fw = full[1] - full[0];
    const k = fw / (domain[1] - domain[0]);
    const tx = -k * ((domain[0] - full[0]) / fw) * innerW;
    z.extent([
      [0, 0],
      [innerW, plotH],
    ])
      .translateExtent([
        [0, -1e9],
        [innerW, 1e9],
      ])
      .scaleExtent([1, Math.max(1, fw / HOUR)]);
    syncing.current = true;
    d3.select(el).call(z.transform, d3.zoomIdentity.translate(tx, 0).scale(k));
    syncing.current = false;
  }, [domain, full, innerW, plotH]);

  const onPointerMove = (e: RPointerEvent<SVGRectElement>) => {
    if (!moved(e)) return;
    const r = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - r.left;
    const py = e.clientY - r.top;
    lastPtr.current = { px, py };
    if (stepped.at != null) stepped.leave();
    if (dragRef.current) return;
    setHover(computeHover(px, py));
  };
  const onPointerLeave = () => {
    lastPtr.current = null;
    setHover(null);
  };
  const onClick = (e: RMouseEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const dot = hitTest(e.clientX - r.left, e.clientY - r.top);
    onPin(dot ? dot.i : null);
  };

  /* ── hover readouts ───────────────────────────────────────────────── */
  // A keyboard focus the playhead has since been scrubbed back past is dropped (nothing is drawn there).
  const kbDot =
    stepped.at != null && !(replayOn && tl.whales[stepped.at].t > replay.t) ? (dots.find((d) => d.i === stepped.at) ?? null) : null;
  const active: Hover | null =
    hover ?? (kbDot ? { px: kbDot.x, py: kbDot.y, t: tl.whales[kbDot.i].t, dot: kbDot } : null);
  // The tooltip fades out where it last was (with what it last said).
  const lastTip = useRef<Hover | null>(null);
  if (active) lastTip.current = active;
  const tip = active ?? lastTip.current;

  const focusIdx = active?.dot?.i ?? null;
  const replayVersion = rp.version;
  const readout = useMemo(() => {
    if (!tip || tip.dot) return null;
    const t = tip.t;
    // Past the playhead there is nothing drawn to read out yet.
    void replayVersion;
    if (replay.active && t > replay.t) return null;
    const out: { odds?: { t: number; v: number }; avg?: { t: number; v: number }; raw?: { hour: number; v: number } } = {};
    if (showOdds) {
      const i = nearestIndex(tl.odds.t, t);
      if (i >= 0) out.odds = { t: tl.odds.t[i], v: tl.odds.pct[i] };
    }
    if (view !== "whales" && vis.crowd) {
      const h = tl.crowdHourly;
      const i = nearestIndex(h.t, t);
      if (i >= 0) out.avg = { t: h.t[i], v: h.avg[i] };
    }
    if (view === "crowd" && vis.crowdRaw) {
      const hour = Math.floor(t / HOUR) * HOUR;
      const h = tl.crowdHourly;
      const i = d3.bisectLeft(h.t, hour);
      out.raw = { hour, v: h.t[i] === hour ? h.vol[i] : 0 };
    }
    return out;
  }, [tip, showOdds, view, vis.crowd, vis.crowdRaw, tl, replay, replayVersion]);

  const hasRows = !!(readout && (readout.odds || readout.avg || readout.raw));

  /* ── memoised layers (unchanged by pointer moves) ─────────────────── */
  const gridEl = useMemo(
    () => (
      <g className="grid" aria-hidden>
        {leftTicks.map((v) => (
          <line key={v} x1={0} x2={plot.plotW} y1={Math.round(leftScale(v)) + 0.5} y2={Math.round(leftScale(v)) + 0.5} />
        ))}
      </g>
    ),
    [leftTicks, leftScale, plot.plotW],
  );

  // `data-i` keys each mark to its whale; the replay reveals marks by setting
  // `data-on` on them directly (React never writes that attribute).
  const dotsEl = useMemo(
    () => (
      <g key="whales" className={`tl-layer tl-dots${focusIdx != null ? " dim" : ""}`}>
        {dots.map((d) => (
          <g key={d.i} data-i={d.i} className={`tl-dot f${flags[d.i]}${d.hi ? " hi" : ""}${d.i === focusIdx || d.i === pinned ? " on" : ""}`}>
            <circle className={d.hi ? "look-ring" : "look-halo"} cx={d.x} cy={d.y} r={d.r + (d.hi ? INK_RING : 1.25)} />
            <circle data-w={keys[d.i]} cx={d.x} cy={d.y} r={d.r} />
          </g>
        ))}
      </g>
    ),
    [dots, focusIdx, pinned, keys, flags],
  );

  // Highlighted users get a pulse ring when the replay reaches them.
  const pulsesEl = useMemo(
    () =>
      replayOn ? (
        <g className="tl-pulses" aria-hidden>
          {dots
            .filter((d) => d.hi)
            .map((d) => (
              <circle key={d.i} data-i={d.i} className="tl-pulse" cx={d.x} cy={d.y} r={d.r + 2} />
            ))}
        </g>
      ) : null,
    [dots, replayOn],
  );

  /* ── replay: marks reveal up to the playhead, through DOM writes per frame ── */
  const svgRef = useRef<SVGSVGElement>(null);
  const revealRef = useRef<SVGRectElement>(null);
  const headRef = useRef<SVGGElement>(null);
  const chipRef = useRef<SVGGElement>(null);
  const chipRectRef = useRef<SVGRectElement>(null);
  const chipTextRef = useRef<SVGTextElement>(null);
  const marks = useRef<{ els: Map<number, Element[]>; state: Uint8Array; evs: { el: Element; t: number }[] } | null>(null);

  const applyReplay = useCallback(
    (t: number, bulk: boolean) => {
      const { plot, replay } = live.current;
      const on = replay.active;
      const x = plot.sx(t);
      // the reveal clip: every line / area is drawn only up to the playhead
      revealRef.current?.setAttribute("width", String(Math.max(0, Math.min(plot.plotW, x))));
      // the playhead and its time chip (kept inside the plot)
      const head = headRef.current;
      if (head) {
        const inside = x >= -0.5 && x <= plot.plotW + 0.5;
        head.style.display = inside ? "" : "none";
        head.setAttribute("transform", `translate(${x},0)`);
        const label = fmtT(t);
        const w = textWidth(label, labelFont) + 14;
        const cx = Math.min(Math.max(x - w / 2, 0), Math.max(0, plot.plotW - w)) - x;
        chipRef.current?.setAttribute("transform", `translate(${cx},6)`);
        chipRectRef.current?.setAttribute("width", String(w));
        const text = chipTextRef.current;
        if (text) {
          text.setAttribute("x", String(w / 2));
          if (text.textContent !== label) text.textContent = label;
        }
      }
      const m = marks.current;
      if (!m) return;
      if (on) {
        for (const [i, els] of m.els) {
          const v = tl.whales[i].t <= t ? 1 : 0;
          if (m.state[i] === v) continue;
          m.state[i] = v;
          for (const el of els) {
            if (!v) el.removeAttribute("data-on");
            else {
              el.setAttribute("data-on", "");
              // a bulk pass (zoom, seek) places marks; only playback pulses them
              if (bulk) el.setAttribute("data-quiet", "");
              else el.removeAttribute("data-quiet");
            }
          }
        }
      }
      for (const ev of m.evs) {
        ev.el.setAttribute("data-state", !on ? "" : replay.checkpoint === ev.t ? "now" : ev.t > t ? "future" : "past");
      }
    },
    [tl, labelFont],
  );

  // Marks are re-collected whenever React may have created new ones.
  useLayoutEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const els = new Map<number, Element[]>();
    svg.querySelectorAll<SVGElement>("[data-i]").forEach((el) => {
      const i = Number(el.dataset.i);
      const list = els.get(i);
      if (list) list.push(el);
      else els.set(i, [el]);
    });
    const evs: { el: Element; t: number }[] = [];
    svg.querySelectorAll<SVGElement>("[data-t]").forEach((el) => evs.push({ el, t: Number(el.dataset.t) }));
    marks.current = { els, state: new Uint8Array(tl.whales.length).fill(2), evs };
    applyReplay(replay.t, true);
  }, [dots, names, chips, pinned, replayOn, rp.checkpoint, tl, replay, applyReplay]);

  useReplayFrames(replay, (t) => applyReplay(t, !replay.playing), [applyReplay, replay, plot]);

  const thresholdY = plot.wy(tl.threshold);
  const showThreshold = view === "whales" && vis.threshold && thresholdY >= 0 && thresholdY <= plot.plotH;
  // Which right axes exist, and where.
  const whaleAxisX = plot.plotW;
  const oddsAxisX = view === "cmp" ? plot.plotW + rW : plot.plotW;

  const leftTitle =
    view === "whales"
      ? { text: "Position size (USD)", shape: "dot" as const, color: "var(--c-whale)" }
      : view === "crowd"
        ? { text: "Volume per hour (USD)", shape: "line" as const, color: "var(--c-crowd)" }
        : { text: "Crowd volume / hr", shape: "line" as const, color: "var(--c-crowd)" };

  const activeDot = active?.dot ?? null;
  const tipDot = tip?.dot ?? null;
  const tipWhale = tipDot ? tl.whales[tipDot.i] : null;
  const crossX = active ? plot.sx(active.t) : null;

  /* ── pinned card: floats in the corner away from its dot; docks below on phones ── */
  const pinnedWhale = pinned != null ? tl.whales[pinned] : null;
  const pinnedDot = pinned != null ? (dots.find((d) => d.i === pinned) ?? null) : null;
  const docked = mobile;
  const pinRef = useRef<HTMLDivElement>(null);
  const [pinBox, setPinBox] = useState({ w: 300, h: 300 });
  useLayoutEffect(() => {
    const el = pinRef.current;
    if (!el || docked) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    if (Math.abs(w - pinBox.w) > 0.5 || Math.abs(h - pinBox.h) > 0.5) setPinBox({ w, h });
  });
  const cornerRef = useRef<{ corner: Corner; pin: number | null }>({ corner: "tr", pin: null });
  const pinPlace = useMemo(
    () =>
      pinCorner(cornerRef.current.corner, cornerRef.current.pin === pinned, pinnedDot, pinBox, plot.plotW, plot.plotH),
    [pinned, pinnedDot, pinBox, plot.plotW, plot.plotH],
  );
  useEffect(() => {
    cornerRef.current = { corner: pinPlace.corner, pin: pinned };
  }, [pinPlace.corner, pinned]);

  const ariaLabel =
    view === "whales"
      ? `Scatter of ${plural(dots.length, "whale position")} over time${showOdds ? ", with market odds" : ""}.`
      : view === "crowd"
        ? `Crowd volume per hour over time${showOdds ? ", with market odds" : ""}.`
        : `Comparison of crowd volume, whale positions${showOdds ? " and market odds" : ""} over time.`;
  const reveal = replayOn ? `url(#${clipId}-r)` : undefined;

  return (
    <div
      className={`tl-chart-body${dragging ? " is-dragging" : ""}${activeDot ? " is-over-dot" : ""}${replayOn ? " is-replay" : ""}${rp.drawing ? " is-drawing" : ""}${lit ? ` lit lit-${lit}` : ""}`}
      tabIndex={0}
      role="application"
      aria-label={`${ariaLabel} ${keysHelp(view !== "crowd")}`}
      onKeyDown={stepped.onKeyDown}
      onBlur={stepped.onBlur}
    >
      <svg ref={svgRef} width={width} height={height} className="tl-svg" data-travel role="img" aria-label={ariaLabel}>
        <defs>
          <clipPath id={clipId}>
            <rect x={0} y={-4} width={plot.plotW} height={plot.plotH + 6} />
          </clipPath>
          <clipPath id={clipId + "-x"}>
            <rect x={0} y={0} width={plot.plotW} height={plot.plotH} />
          </clipPath>
          {/* replay reveal: its width follows the playhead (set by applyReplay, never by React) */}
          <clipPath id={clipId + "-r"}>
            <rect ref={revealRef} x={0} y={-4} height={plot.plotH + 6} />
          </clipPath>
        </defs>
        <g transform={`translate(${mL},${mT})`}>
          {gridEl}

          {/* events: dashed hairline from the label to the baseline */}
          <g className="tl-events" aria-hidden>
            {/* keyed by place as well as time: two markers can share a time */}
            {chips.map((c, i) => (
              <line
                key={`${c.e.t}-${i}`}
                data-t={c.e.t}
                className="tl-event-line"
                x1={Math.round(c.x) + 0.5}
                x2={Math.round(c.x) + 0.5}
                y1={chipY(c, mT) + (c.row === 0 ? 10 : 6)}
                y2={plot.plotH}
              />
            ))}
            {leaving.map((c, i) => (
              <line
                key={`gone-${chipKey(c)}-${i}`}
                className="tl-event-line is-leaving"
                x1={Math.round(c.x) + 0.5}
                x2={Math.round(c.x) + 0.5}
                y1={chipY(c, mT) + (c.row === 0 ? 10 : 6)}
                y2={plot.plotH}
              />
            ))}
          </g>

          <g clipPath={`url(#${clipId})`}>
            <g clipPath={reveal}>
              {view === "crowd" && vis.crowdRaw && (
                <path key="crowdRaw" className="tl-layer tl-crowd-raw" d={paths.crowdRaw} clipPath={`url(#${clipId}-x)`} />
              )}
              {view !== "whales" && vis.crowd && <path key="crowdDots" className="tl-layer tl-crowd-dots look-crowd" d={paths.crowdDots} />}
              {view !== "whales" && vis.crowd && <path key="crowdAvg" className="tl-layer tl-crowd-line" d={paths.crowdAvg} />}
            </g>
            {showThreshold && (
              <line key="threshold" className="tl-layer tl-threshold" x1={0} x2={plot.plotW} y1={thresholdY} y2={thresholdY} />
            )}
            {view !== "crowd" && dotsEl}
            {view !== "crowd" && pulsesEl}
            <g clipPath={reveal}>{showOdds && <path key="odds" className="tl-layer tl-odds" d={paths.odds} />}</g>
          </g>

          {/* direct labels for highlighted users */}
          {view !== "crowd" && (
            <g className="tl-labels" aria-hidden>
              {names.map((n) => (
                <g key={n.key} data-i={n.key} className={focusIdx != null && focusIdx !== n.key ? "dim" : undefined}>
                  {n.line && <polyline className="tl-leader" points={n.line.map((p) => p.join(",")).join(" ")} />}
                  <text className="tl-label" x={n.x} y={n.y} textAnchor={n.anchor}>
                    {n.text}
                  </text>
                </g>
              ))}
            </g>
          )}

          {/* replay playhead: an ink hairline with a time chip, moved by applyReplay */}
          {replayOn && (
            <g ref={headRef} className="tl-playhead" aria-hidden>
              <line className="tl-playhead-line" x1={0} x2={0} y1={-2} y2={plot.plotH} />
              <g ref={chipRef} className="tl-playhead-chip">
                <rect ref={chipRectRef} height={18} rx={2} />
                <text ref={chipTextRef} y={9} textAnchor="middle" dominantBaseline="central" />
              </g>
            </g>
          )}

          {/* hover layer */}
          {crossX != null && crossX >= 0 && crossX <= plot.plotW && (
            <g className="tl-hover" aria-hidden>
              <line className="crosshair" x1={Math.round(crossX) + 0.5} x2={Math.round(crossX) + 0.5} y1={0} y2={plot.plotH} />
              {readout?.avg && (
                <circle className="tl-focus-pt" cx={plot.sx(readout.avg.t)} cy={plot.cy(readout.avg.v)} r={4.5} style={{ fill: "var(--c-crowd)" }} />
              )}
              {readout?.odds && (
                <circle className="tl-focus-pt" cx={plot.sx(readout.odds.t)} cy={plot.oy(readout.odds.v)} r={4.5} style={{ fill: "var(--c-odds)" }} />
              )}
            </g>
          )}
          {/* keyed like its dot, so a replay reveals the ring with the bet (data-on, see applyReplay) */}
          {pinnedDot && <circle className="tl-ring pinned" data-i={pinnedDot.i} cx={pinnedDot.x} cy={pinnedDot.y} r={ringOf(pinnedDot)} />}
          {activeDot && activeDot.i !== pinned && <circle className="tl-ring" cx={activeDot.x} cy={activeDot.y} r={ringOf(activeDot)} />}

          {/* axes */}
          <g ref={xAxisRef} className="axis tl-x-axis" transform={`translate(0,${plot.plotH})`} />
          <g ref={leftAxisRef} className="axis" />
          {view === "cmp" && <g ref={whaleRightRef} className="axis" transform={`translate(${whaleAxisX},0)`} />}
          {showOdds && <g ref={oddsAxisRef} className="axis" transform={`translate(${oddsAxisX},0)`} />}

          <AxisTitle x={-mL + (mobile ? 10 : 12)} y={plot.plotH / 2} font={labelFont} {...leftTitle} />
          {view === "cmp" && (
            <AxisTitle x={whaleAxisX + rW - (mobile ? 10 : 12)} y={plot.plotH / 2} font={labelFont} text="Whale position" shape="dot" color="var(--c-whale)" />
          )}
          {showOdds && (
            <AxisTitle x={oddsAxisX + rOdds - (mobile ? 10 : 12)} y={plot.plotH / 2} font={labelFont} text="Odds (%)" shape="line" color="var(--c-odds)" />
          )}

          {/* event labels: plain small text on a surface knockout */}
          <g className="tl-events-labels" aria-hidden>
            {chips.map((c, i) => (
              <text
                key={`${c.e.t}-${i}`}
                data-t={c.e.t}
                className="tl-event-label"
                x={c.cx}
                y={chipY(c, mT)}
                textAnchor="middle"
                dominantBaseline="central"
              >
                {c.e.label}
              </text>
            ))}
            {leaving.map((c, i) => (
              <text
                key={`gone-${chipKey(c)}-${i}`}
                className="tl-event-label is-leaving"
                x={c.cx}
                y={chipY(c, mT)}
                textAnchor="middle"
                dominantBaseline="central"
              >
                {c.e.label}
              </text>
            ))}
          </g>

          {/* time pill on the x axis */}
          {active && crossX != null && crossX >= 0 && crossX <= plot.plotW && <TimePill x={crossX} y={plot.plotH} t={active.t} plotW={plot.plotW} font={labelFont} />}

          <g transform={`translate(${plot.pad},0)`}>
            <rect
              ref={overlayRef}
              className="tl-overlay"
              x={-plot.pad}
              width={plot.plotW}
              height={plot.plotH}
              onPointerMove={onPointerMove}
              onPointerLeave={onPointerLeave}
              onPointerCancel={onPointerLeave}
              onClick={onClick}
              onDoubleClick={() => onReset()}
            />
          </g>
        </g>
      </svg>

      <ReplayBar engine={replay} right={width} tl={tl} full={full} domain={domain} left={mL} width={plot.plotW} showOdds={showOdds} onDomain={onDomain} />

      <Tooltip
        x={tipDot ? mL + tipDot.x : mL + (tip?.px ?? 0)}
        y={tipDot ? mT + tipDot.y - tipDot.r : mT + (tip?.py ?? 0)}
        visible={!!active && !dragging && !rp.drawing && (activeDot ? activeDot.i !== pinned : hasRows)}
        containerWidth={width}
        containerHeight={height}
      >
        {tipWhale ? (
          <WhaleTip w={tipWhale} flags={flags[tipDot!.i]} hint={kbDot && !hover ? "Enter to pin" : "click to pin"} />
        ) : tip ? (
          <>
            <div className="tip-title">{fmtT(tip.t)}</div>
            {readout?.odds && <TipRow color="var(--c-odds)" value={fmtOdds(readout.odds.v)} label="Odds" />}
            {readout?.avg && <TipRow color="var(--c-crowd)" value={`${fmtUSD(readout.avg.v)}/hr`} label="Crowd, 6-hr avg" />}
            {readout?.raw && (
              <TipRow
                color="color-mix(in oklab, var(--c-crowd) 35%, transparent)"
                shape="rect"
                value={fmtUSD(readout.raw.v)}
                label={`Crowd, ${d3.utcFormat("%H:%M")(toDate(readout.raw.hour))} hour`}
              />
            )}
          </>
        ) : null}
      </Tooltip>

      <ZoomHint shown={zoomHint} style={{ left: mL, width: plot.plotW, height }} />

      {pinnedWhale && (
        <PinnedWhale
          ref={pinRef}
          w={pinnedWhale}
          flags={flags[pinned!]}
          docked={docked}
          onClose={() => onPin(null)}
          style={docked ? undefined : { left: mL + pinPlace.rect.x0, top: mT + pinPlace.rect.y0 }}
        />
      )}
    </div>
  );
}

function AxisTitle({
  x,
  y,
  text,
  shape,
  color,
  font,
}: {
  x: number;
  y: number;
  text: string;
  shape: "dot" | "line";
  color: string;
  font: string;
}) {
  const tw = textWidth(text, font);
  const keyW = 14;
  const gap = 6;
  const start = -(keyW + gap + tw) / 2;
  return (
    <g className="tl-axis-title" transform={`translate(${x},${y}) rotate(-90)`} aria-hidden>
      {shape === "dot" ? (
        <circle className="look-dot" cx={start + keyW / 2} cy={0} r={4.5} style={{ fill: color }} />
      ) : (
        <line x1={start + 1} x2={start + keyW - 1} y1={0} y2={0} strokeWidth={2.5} strokeLinecap="round" style={{ stroke: color }} />
      )}
      <text className="axis-title" x={start + keyW + gap} y={0} dominantBaseline="central" style={{ font }}>
        {text}
      </text>
    </g>
  );
}

function TimePill({ x, y, t, plotW, font }: { x: number; y: number; t: number; plotW: number; font: string }) {
  const label = fmtT(t);
  const w = textWidth(label, font) + 14;
  const cx = Math.min(Math.max(x, w / 2), plotW - w / 2);
  return (
    <g className="tl-pill" transform={`translate(${cx - w / 2},${y + 4})`} aria-hidden>
      <rect width={w} height={18} rx={2} />
      <text x={w / 2} y={9} textAnchor="middle" dominantBaseline="central">
        {label}
      </text>
    </g>
  );
}
