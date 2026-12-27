import { memo, useEffect, useMemo, useState, type CSSProperties, type RefObject } from "react";
import * as d3 from "d3";
import type { MarketIndexEntry, PreviewBet } from "../../types";
import { CROWD_PITCH, CROWD_PITCH_SMALL, byLayer, crowdDots } from "../../components/who";
import { fmtDate, fmtDay, fmtMoment, fmtOdds, fmtUSDCompact, timeTickFormat, toDate } from "../../lib/format";
import { cssVar, duration } from "../../lib/motion";
import { useSize } from "../../lib/useSize";
import { font, textWidth, useFontVersion } from "../traders/paint";
import { readAt, type Dot, type Readable, type Reading } from "./reading";

/*
 * The Timeline view's chart in small, on a home card: the crowd's dots along the bottom, the odds line over the full
 * height, whale bets as dots, events as dashed lines under their names, the dates at its two ends. It draws itself once
 * a visit and says what the pointer is on. The card's link lies over it, so the card passes the pointer in.
 */

const PAD_TOP = 12;
/** A market with events keeps two lines clear above the plot: the answer to the pointer, and the event names. */
const PAD_TOP_EVENTS = 34;
const PAD_BOTTOM = 22; // the dates
/** Crowd volume keeps to the bottom share of the plot. */
const CROWD_SHARE = 0.36;
/** Clear space between two dates, and beside the first and the last. */
const TICK_GAP = 4;
const END_GAP = 24;
/** Under two days the ends carry their time too, so a midnight tick can't repeat an end's date. */
const SHORT_SPAN = 48 * 3600;
const fmtDateTime = d3.utcFormat("%b %-d, %Y, %H:%M");

type Pt = [number, number];

interface Geometry extends Readable {
  guideY: number;
  odds: string;
  crowd: string;
  crowdEdge: string;
  ticks: { x: number; text: string; anchor: "start" | "middle" | "end" }[];
  events: { key: string; x: number; label: string; align: "start" | "center" | "end" }[];
}

function build(m: MarketIndexEntry, w: number, h: number): Geometry {
  const { preview: p, start, end } = m;
  const x = d3
    .scaleUtc()
    .domain([toDate(start), toDate(Math.max(end, start + 1))])
    .range([0, w]);
  const sx = (t: number) => x(toDate(t));
  const named = m.events.filter((e) => e.t >= start && e.t <= end);
  const top = named.length ? PAD_TOP_EVENTS : PAD_TOP;
  const bottom = h - PAD_BOTTOM;
  const plotH = bottom - top;
  const small = w < 420;

  // Odds: 0–100 % over the full plot height.
  const oy = d3.scaleLinear().domain([0, 100]).range([bottom, top]);
  const line = p.odds.map(([t, v]) => ({ x: sx(t), y: oy(v), t, odds: v }));
  const odds =
    d3
      .line<Reading>()
      .x((d) => d.x)
      .y((d) => d.y)
      .curve(d3.curveMonotoneX)(line) ?? "";

  // Crowd: sqrt so the quiet stretches keep some texture next to the spikes.
  const binW = p.crowd.length ? (end - start) / p.crowd.length : 0;
  const cMax = d3.max(p.crowd, (d) => d[1]) || 1;
  const cy = d3
    .scaleSqrt()
    .domain([0, cMax])
    .range([bottom, bottom - plotH * CROWD_SHARE]);
  const tops: Pt[] = p.crowd.map(([t, v]) => [sx(t + binW / 2), cy(v)]);
  if (tops.length) {
    tops.unshift([0, tops[0][1]]);
    tops.push([w, tops[tops.length - 1][1]]);
  }
  const crowdY = d3.scaleLinear(
    tops.map((d) => d[0]),
    tops.map((d) => d[1]),
  );

  // Whales: area ∝ stake; height on a log scale so small bets don't flatten.
  const vs = p.whales.map((d) => d.v).filter((v) => v > 0);
  const vMin = Math.max(1, d3.min(vs) ?? 1);
  const vMax = Math.max(vMin * 1.5, d3.max(vs) ?? 1);
  const rMax = small ? 7.5 : 9;
  const rs = d3.scaleSqrt().domain([0, vMax]).range([0, rMax]);
  const rOf = (v: number) => Math.max(2, rs(v));
  /** Highlighted users stay findable even when their stake is small. */
  const HI_MIN_R = 3.5;
  const wy = d3
    .scaleLog()
    .domain([vMin, vMax])
    .range([bottom - rOf(vMin) - 2, top + rMax])
    .clamp(true);
  const dot = (d: PreviewBet): Dot => ({
    ...d,
    x: sx(d.t),
    y: wy(Math.max(vMin, d.v)),
    r: d.hi ? Math.max(HI_MIN_R, rOf(d.v)) : rOf(d.v),
  });
  const dots = p.whales.map(dot).sort(byLayer((d) => d.flag ?? 0));

  // Dates: both ends, the last with its year; on all but a phone's card up to two round ones between them, measured so
  // none touch.
  const tickFont = font(500, parseFloat(cssVar("--ro-chart-text")) || 12);
  const half = (s: string) => textWidth(s, tickFont) / 2;
  const short = end - start < SHORT_SPAN;
  const first = short ? fmtMoment(start) : fmtDay(toDate(start));
  const last = (short ? fmtDateTime : fmtDate)(toDate(end));
  const lo = 2 * half(first) + END_GAP;
  const hi = w - 2 * half(last) - END_GAP;
  const inner = (small ? [] : x.ticks(4))
    .map((d) => ({ x: x(d), text: timeTickFormat(d) }))
    .filter((t) => t.text !== first && !last.startsWith(`${t.text},`) && t.x - half(t.text) > lo && t.x + half(t.text) < hi);
  const n = inner.length;
  const picked =
    n <= 2 ? inner : n === 3 ? [inner[1]] : [inner[Math.round((n - 1) / 3)], inner[Math.round(((n - 1) * 2) / 3)]];
  const keep = picked.filter(
    (t, k) => k === 0 || t.x - half(t.text) > picked[k - 1].x + half(picked[k - 1].text) + TICK_GAP,
  );

  return {
    width: w,
    bottom,
    guideY: oy(50),
    line,
    odds,
    crowd: tops.length ? crowdDots((px) => bottom - crowdY(px), w, bottom, small ? CROWD_PITCH_SMALL : CROWD_PITCH) : "",
    crowdEdge: d3.line().curve(d3.curveMonotoneX)(tops) ?? "",
    dots,
    ticks: [
      { x: 0, text: first, anchor: "start" },
      ...keep.map((t) => ({ ...t, anchor: "middle" as const })),
      { x: w, text: last, anchor: "end" },
    ],
    events: named.map((e) => {
      const ex = sx(e.t);
      // keyed by time, not pixels: a resize must not remount (and replay) the name
      return { key: `${e.t}-${e.label}`, x: ex, label: e.label, align: ex > w - 80 ? "end" : ex < 80 ? "start" : "center" };
    }),
  };
}

/* ── The first draw ───────────────────────────────────────────────────── */

/** The charts drawn in this visit. */
const drawn = new Set<string>();

/** "armed": waiting to come on screen for the first time, its marks hidden. "play": preview.css draws it. "static": at rest. */
function useDraw(name: string, ref: RefObject<HTMLElement | null>) {
  const [phase, setPhase] = useState<"armed" | "play" | "static">(() =>
    drawn.has(name) || !duration("--ro-duration-sweep") ? "static" : "armed",
  );
  useEffect(() => {
    if (phase === "armed") {
      const io = new IntersectionObserver(
        (entries) => {
          if (!entries.some((e) => e.isIntersecting)) return;
          drawn.add(name);
          setPhase("play");
        },
        { threshold: 0.35 },
      );
      io.observe(ref.current!);
      return () => io.disconnect();
    }
    if (phase === "play") {
      const done = () => setPhase("static"); // a click or a key finishes it at once
      const press = (e: PointerEvent) => e.pointerType !== "touch" && done(); // a finger may only be about to scroll: it counts once it has tapped
      const timer = window.setTimeout(done, duration("--ro-duration-sweep") + duration("--ro-duration-open"));
      window.addEventListener("pointerdown", press);
      window.addEventListener("click", done);
      window.addEventListener("keydown", done);
      return () => {
        window.clearTimeout(timer);
        window.removeEventListener("pointerdown", press);
        window.removeEventListener("click", done);
        window.removeEventListener("keydown", done);
      };
    }
  }, [phase, name, ref]);
  return phase;
}

/* ── Words ────────────────────────────────────────────────────────────── */

/** Every whale is on the side that won, so where No won, a bet says so. */
export const onNo = (m: MarketIndexEntry) => (m.correctOutcome === "No" ? " on No" : "");

/** " at *61%*", or nothing while the bet has no odds. */
export const atOdds = (bet: PreviewBet) => (bet.odds === undefined ? "" : ` at *${fmtOdds(bet.odds)}*`);

/** Words with the figures between asterisks in bold. */
export const bold = (words: string) => words.split("*").map((s, i) => (i % 2 ? <b key={i}>{s}</b> : s));

function said(m: MarketIndexEntry, { t, odds, bet }: Reading) {
  const what = bet
    ? `*${fmtUSDCompact(bet.v)}* ${bet.hi ? "bet by a highlighted user" : "whale bet"}${onNo(m)}${atOdds(bet)}`
    : `*${fmtOdds(odds)}* odds`;
  return `${fmtMoment(t)}, ${what}`;
}

/* ── The chart ────────────────────────────────────────────────────────── */

/** Where a mark stands along the chart, 0 to 1: the draw reaches it then. */
const along = (x: number, width: number) => ({ "--at": x / width }) as CSSProperties;

/** Memoized: the pointer moving over a chart draws only what it points at. */
const Bets = memo(function Bets({ dots, hi, width }: { dots: Dot[]; hi: boolean; width: number }) {
  return (
    <g data-s={hi ? "hi" : "whale"}>
      {dots.map(
        (d, k) =>
          d.hi === hi && (
            <g key={k} className={`mt-dot f${d.flag ?? 0}`} style={along(d.x, width)}>
              <circle className={hi ? "look-ring" : "look-halo"} cx={d.x} cy={d.y} r={d.r + (hi ? 3 : 1.25)} />
              <circle cx={d.x} cy={d.y} r={d.r} />
            </g>
          ),
      )}
    </g>
  );
});

export function MiniChart({
  m,
  label,
  pointer,
  hidden,
}: {
  m: MarketIndexEntry;
  /** The chart in words, for screen readers. */
  label: string;
  /** px from the chart's top left corner; null: not on the card. */
  pointer: Pt | null;
  hidden: ReadonlySet<string>;
}) {
  const [ref, { width, height }] = useSize<HTMLDivElement>();
  const phase = useDraw(m.name, ref);
  const fonts = useFontVersion();
  // `fonts` in the deps re-measures the dates once Montserrat has loaded.
  const geo = useMemo(() => (width > 40 && height > 60 ? build(m, width, height) : null), [m, width, height, fonts]);
  const at = geo && pointer && readAt(geo, ...pointer, hidden);

  return (
    <div className="mt" role="img" aria-label={label} data-phase={phase}>
      <div ref={ref} className="mt-plot">
        {geo && (
          <>
            <svg width={width} height={height} aria-hidden>
              <line className="mt-guide" x1={0} x2={width} y1={geo.guideY} y2={geo.guideY} />
              <g className="mt-ticks">
                {geo.ticks.map((t, k) => (
                  <text key={k} x={t.x} y={height - 7} textAnchor={t.anchor}>
                    {t.text}
                  </text>
                ))}
              </g>
            </svg>
            {/* on its own, so the draw can uncover it from left to right */}
            <svg className="mt-ink" width={width} height={height} aria-hidden>
              <g data-s="crowd">
                <path className="look-crowd" d={geo.crowd} />
                <path className="mt-crowd-edge" d={geo.crowdEdge} />
              </g>
              <path className="mt-odds" data-s="odds" d={geo.odds} />
            </svg>
            <svg width={width} height={height} aria-hidden>
              <line className="mt-base" x1={0} x2={width} y1={geo.bottom + 0.5} y2={geo.bottom + 0.5} />
              {geo.events.map((e) => (
                <line key={e.key} className="mt-event-line" x1={e.x} x2={e.x} y1={30} y2={geo.bottom} style={along(e.x, width)} />
              ))}
              {at && <line className="mt-cross" x1={at.x} x2={at.x} y1={PAD_TOP} y2={geo.bottom} />}
              <Bets dots={geo.dots} hi={false} width={width} />
              <Bets dots={geo.dots} hi width={width} />
              {at?.bet && (
                // drawn again over its neighbours; the ring clears the one a highlighted user has
                <g className={`mt-dot f${at.bet.flag ?? 0}`}>
                  <circle cx={at.x} cy={at.y} r={at.bet.r} />
                  <circle className="mt-ring" cx={at.x} cy={at.y} r={at.bet.r + (at.bet.hi ? 6 : 3)} />
                </g>
              )}
              {at && !at.bet && <circle className="mt-point" cx={at.x} cy={at.y} r={3.5} />}
            </svg>
            {geo.events.map((e) => (
              <span
                key={e.key}
                className="mt-event"
                data-align={e.align}
                style={{ left: e.align === "end" ? Math.min(width, e.x + 8) : e.align === "start" ? Math.max(0, e.x - 8) : e.x, ...along(e.x, width) }}
              >
                {e.label}
              </span>
            ))}
            {at && (
              // centred on the line, as far as the chart's edges let it
              <span className="mt-said tabular" style={{ left: at.x, translate: `clamp(${-at.x}px, -50%, ${width - at.x}px - 100%)` }}>
                {bold(said(m, at))}
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}
