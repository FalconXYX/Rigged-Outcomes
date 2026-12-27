import { useId, useMemo, useRef, useState, type PointerEvent } from "react";
import * as d3 from "d3";
import { IconButton } from "@primer/react";
import { fmtDay, fmtMoment, fmtOdds, fmtT, fmtUSD, shortAddr, toDate } from "../../lib/format";
import { announce } from "../../lib/announce";
import { useSize } from "../../lib/useSize";
import { moved, useScrollDrop } from "../../components/ui";
import { CROWD_PITCH_SMALL, WhoIcon, byLayer, crowdDots } from "../../components/who";
import { useFontVersion } from "../traders/paint";
import { usePinch, useSettled, useTweened } from "./hooks";
import { keysHelp, useChartKeys } from "./keys";
import { LineMark, PauseGlyph, PlayGlyph } from "./marks";
import {
  HOUR,
  chartFont,
  dotAt,
  nearestIndex,
  sameDomain,
  tabularWidth,
  textWidth,
  usdTickFormat,
  usdTicks,
  whaleAutorange,
  type Domain,
  type Dot,
} from "./model";
import { useReplayFrames, useReplaySnapshot } from "./replay";
import type { ChartProps } from "./TimelineChart";
import { PinnedWhale } from "./WhaleCard";

const TOP = 24;
const PLOT_H = 248;
const BOTTOM = 28;
/** The odds' scale, right of the plot. */
const SCALE_W = 44;
/** The finger is followed this far past the plot, so it reaches both ends. */
const EDGE = 9;
/** px a finger moves sideways before it reads the line; less is a tap, which opens the nearest bet within REACH. */
const SLOP = 6;
const REACH = 24;
/** As on TimelineChart: how far a highlighted user's ink ring, and the ring on the pinned bet, stand outside the dot. */
const INK_RING = 2.5;
const ringOf = (d: Dot) => d.r + (d.hi ? 5 : 3);

const DAY = 24 * HOUR;
const RANGES: [string, number][] = [
  ["1H", HOUR],
  ["6H", 6 * HOUR],
  ["1D", DAY],
  ["1W", 7 * DAY],
  ["1M", 30 * DAY],
];

/** $900/hr, $68K/hr, $1.5M/hr: what the value row has room for. The unit is picked as the number will round. */
const perHour = (v: number) => {
  if (v >= 999.5e3) return `$${(v / 1e6).toFixed(1)}M/hr`;
  return v >= 999.5 ? `$${Math.round(v / 1e3)}K/hr` : `$${Math.round(v)}/hr`;
};
/** The last sample at or before t. */
const lastAt = (ts: number[], t: number) => Math.max(0, d3.bisectRight(ts, t) - 1);
const oy = (pct: number) => PLOT_H * (1 - pct / 100);

/** The Timeline under 480 px, as a trading app draws it: the value, one clean line on one scale, the ranges and Play. */
export function PhoneChart({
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
  onRange,
  replay,
  flags,
  keys,
}: ChartProps & { onRange: (d: Domain) => void }) {
  const [box, { width: W }] = useSize<HTMLDivElement>();
  const fontsReady = useFontVersion();
  const clipId = `tl-ph-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const rp = useReplaySnapshot(replay);
  const PW = Math.max(1, W - SCALE_W);
  const [d0, d1] = domain;
  const x = useMemo(() => (t: number) => ((t - d0) / (d1 - d0)) * PW, [d0, d1, PW]);

  /* ── marks ────────────────────────────────────────────────────────── */
  /** The odds: one real sample every 2 px, the last one in each, which holds until the next trade. No `end` without odds. */
  const line = useMemo(() => {
    const { t, pct } = tl.odds;
    const pts: [number, number][] = [];
    const n = t.length > 1 ? Math.ceil(PW / 2) : -1;
    let drawn = -1;
    for (let k = 0; k <= n; k++) {
      const i = lastAt(t, d0 + ((d1 - d0) * k) / n);
      const px = Math.max(0, x(t[i]));
      const to = px > drawn ? px : (PW * k) / n;
      if (to <= drawn) continue; // the market's first trade is still ahead
      pts.push([to, oy(pct[i])]);
      drawn = to;
    }
    return { d: d3.line()(pts) ?? "", end: pts[pts.length - 1] ?? null };
  }, [tl, x, d0, d1, PW]);

  const maxDisplay = useMemo(() => d3.max(tl.whales, (w) => w.display) || 1, [tl]);
  const settled = useSettled(fitDomain, 110, sameDomain);
  const fit = useMemo(
    () => whaleAutorange(tl.whales, settled[0], settled[1], vis, maxDisplay, 0.38, PLOT_H) ?? [0, maxDisplay * 1.1],
    [tl, settled, vis, maxDisplay],
  );
  const [w0, w1] = useTweened(fit);
  const wy = useMemo(() => (v: number) => PLOT_H * (1 - (v - w0) / (w1 - w0)), [w0, w1]);

  const dots = useMemo(() => {
    if (view === "crowd") return [];
    const all = tl.whales.map((w, i): Dot => ({ i, x: x(w.t), y: wy(w.display), r: 2 + 7 * Math.sqrt(w.display / maxDisplay), hi: !!w.label }));
    return all.filter((d) => (d.hi ? vis.highlighted : vis.whales) && d.x > -d.r && d.x < PW + d.r).sort(byLayer((d) => flags[d.i]));
  }, [tl, view, vis.highlighted, vis.whales, x, wy, PW, maxDisplay, flags]);

  const crowd = useMemo(() => {
    const { t, avg } = tl.crowdHourly;
    if (view === "whales" || !vis.crowd || !t.length) return null;
    // one step every 4 px, the mean of its hours, so the crowd reads as one shape
    const n = Math.ceil(PW / 4);
    const step = (d1 - d0) / n;
    const steps = d3.range(n + 1).map((k): [number, number] => {
      const mid = d0 + k * step;
      const hours = avg.slice(d3.bisectLeft(t, mid - step / 2), d3.bisectRight(t, mid + step / 2));
      return [x(mid), d3.mean(hours) ?? avg[nearestIndex(t, mid)]];
    });
    const top = d3.max(steps, (s) => s[1]) || 1;
    const height = d3.scaleLinear([0, top], [0, PLOT_H * (view === "crowd" ? 0.96 : 0.36)]);
    const pts = steps.map(([px, v]): [number, number] => [px, height(v)]);
    const at = d3.scaleLinear(pts.map((p) => p[0]), pts.map((p) => p[1])).clamp(true);
    return {
      dots: crowdDots(at, PW, PLOT_H, CROWD_PITCH_SMALL),
      edge: d3.line().curve(d3.curveMonotoneX)(pts.map(([px, h]) => [px, PLOT_H - h])) ?? "",
    };
  }, [tl, view, vis.crowd, x, d0, d1, PW]);

  /** The bets' own scale: the laptop's lowest and highest dollar, at their heights or just off them, where they hide no bet. */
  const dollars = useMemo(() => {
    void fontsReady;
    const ticks = usdTicks(fit[0], fit[1], 6);
    if (view === "crowd" || !dots.length || ticks.length < 2) return [];
    const text = usdTickFormat(ticks);
    return [ticks[0], ticks[ticks.length - 1]].map((v, i) => {
      // the lowest under its height, clear of the bets on it, but not down in the dates
      const at = i ? wy(v) : Math.min(wy(v) + 8, PLOT_H - 6);
      const w = tabularWidth(text(v), chartFont(600)) + 2;
      const hides = (y: number) => d3.sum(dots, (d) => Math.max(0, d.r - Math.hypot(Math.max(0, d.x - w, -d.x), Math.max(0, Math.abs(d.y - y) - 6.5))));
      const off = [at - 8, at + 8, at - 16, at + 16].filter((y) => y >= 6 && y <= PLOT_H - 6);
      return { text: text(v), y: d3.least([at, ...off], hides)! };
    });
  }, [view, dots, fit, wy, fontsReady]);

  /** The events in view; a name that would touch the one before it is left to its line. */
  const events = useMemo(() => {
    void fontsReady;
    let end = -Infinity;
    return (vis.events ? tl.events : [])
      .filter((e) => e.t >= d0 && e.t <= d1)
      .map((e) => {
        const half = textWidth(e.label, chartFont(600)) / 2;
        const cx = Math.max(half, Math.min(x(e.t), PW - half));
        const named = cx - half > end + 8;
        if (named) end = cx + half;
        return { ...e, x: x(e.t), cx, named };
      });
  }, [tl, vis.events, x, d0, d1, PW, fontsReady]);

  /** First, middle and last date; without the middle one where the three would touch. */
  const dates = useMemo(() => {
    void fontsReady;
    const text = (t: number) => (d1 - d0 < 2 * DAY ? fmtMoment(t) : fmtDay(toDate(t)));
    const [first, mid, last] = [text(d0), text((d0 + d1) / 2), text(d1)];
    const wide = (s: string) => tabularWidth(s, chartFont(500));
    const room = PW / 2 - wide(mid) / 2 - Math.max(wide(first), wide(last));
    return [
      { x: 0, text: first, anchor: "start" as const },
      ...(room > 8 ? [{ x: PW / 2, text: mid, anchor: "middle" as const }] : []),
      { x: PW, text: last, anchor: "end" as const },
    ];
  }, [d0, d1, PW, fontsReady]);

  /* ── reading: the moment under the finger, or of the bet the keys stepped to ── */
  const [finger, setFinger] = useState<number | null>(null);
  useScrollDrop(() => setFinger(null));
  const stepped = useChartKeys({
    tl,
    dots,
    domain,
    full,
    pinned,
    onPin,
    onDomain,
    onReset,
    replay,
    onStep: (i) => {
      const w = tl.whales[i];
      setFinger(null);
      announce(`${w.label ?? shortAddr(w.id)}, ${fmtUSD(w.dollar)} at ${fmtOdds(w.odds * 100)}, ${fmtT(w.t)}`);
    },
  });
  const steppedDot = dots.find((d) => d.i === stepped.at) ?? null;
  const read = finger ?? (steppedDot ? tl.whales[steppedDot.i].t : null);
  const reads = read !== null || (rp.active && !rp.drawing);

  // the value row and the reveal follow a replay through DOM writes, so playback never re-renders React
  const oddsText = useRef<HTMLElement>(null);
  const crowdText = useRef<HTMLElement>(null);
  useReplayFrames(
    replay,
    (now) => {
      const { t: ts, pct } = tl.odds;
      const t = read ?? now;
      const value = fmtOdds(pct[lastAt(ts, t)]);
      // at rest the range's whole move; the opening draw runs along it
      if (oddsText.current) oddsText.current.textContent = reads ? value : `${fmtOdds(pct[lastAt(ts, d0)])} to ${value}`;
      const h = tl.crowdHourly;
      if (crowdText.current) crowdText.current.textContent = perHour(h.avg[nearestIndex(h.t, t)] ?? 0);
    },
    [replay, tl, read, reads, d0, view],
  );
  const reveal = useRef<SVGRectElement>(null);
  const tip = useRef<SVGCircleElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  useReplayFrames(
    replay,
    (t) => {
      const on = replay.active;
      reveal.current?.setAttribute("width", String(on ? Math.max(0, x(t)) : PW + 4));
      if (tip.current && line.end) {
        tip.current.setAttribute("cx", String(on ? x(t) : line.end[0]));
        tip.current.setAttribute("cy", String(on ? oy(tl.odds.pct[lastAt(tl.odds.t, t)]) : line.end[1]));
      }
      svg.current?.querySelectorAll<SVGGElement>("[data-t]").forEach((g) => g.classList.toggle("ahead", on && Number(g.dataset.t) > t));
    },
    [replay, tl, line, dots, events, x, PW, vis.odds],
  );

  /* ── one finger ───────────────────────────────────────────────────── */
  const press = useRef<{ x: number; y: number; reads: boolean } | null>(null);
  const at = (e: PointerEvent<SVGRectElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    return [e.clientX - r.left - EDGE, e.clientY - r.top - TOP];
  };
  const readAt = (px: number) => {
    if (stepped.at != null) stepped.leave();
    setFinger(d0 + (Math.min(PW, Math.max(0, px)) / PW) * (d1 - d0));
  };
  const drop = () => {
    press.current = null;
    setFinger(null);
  };
  const onPointerDown = (e: PointerEvent<SVGRectElement>) => {
    if (!e.isPrimary) return;
    const [px, py] = at(e);
    press.current = { x: px, y: py, reads: false };
  };
  const onPointerMove = (e: PointerEvent<SVGRectElement>) => {
    const p = press.current;
    const [px] = at(e);
    if (!p) {
      if (e.pointerType === "mouse" && moved(e)) readAt(px);
      return;
    }
    if (!p.reads && Math.abs(px - p.x) < SLOP) return;
    if (!p.reads && replay.active) replay.reset();
    p.reads = true;
    readAt(px);
  };
  const onPointerUp = (e: PointerEvent<SVGRectElement>) => {
    const p = press.current;
    press.current = null;
    if (e.pointerType !== "mouse") setFinger(null);
    if (!p || p.reads) return;
    const here = replay.active ? dots.filter((d) => tl.whales[d.i].t <= replay.t) : dots;
    const bet = dotAt(here, p.x, p.y, INK_RING, () => REACH)?.i ?? null;
    if (replay.active) replay.reset();
    onPin(bet === pinned ? null : bet);
  };

  usePinch(box, {
    domain,
    full,
    width: PW,
    onStart: () => {
      drop();
      if (replay.active) replay.reset();
    },
    onDomain,
  });

  /* ── the ranges, all ending with the market ───────────────────────── */
  const span = full[1] - full[0];
  const ranges = [...RANGES.filter(([, s]) => s < span).slice(-4), ["All", span] as [string, number]];
  const rangeOf = (s: number): Domain => [full[1] - s, full[1]];
  const go = (d: Domain) => {
    if (replay.active) replay.reset();
    onRange(d);
  };
  const play = () => {
    replay.setSpeed("4"); // ten seconds, whatever the phone was left at on its side
    replay.play();
  };

  /* ── layers a moving finger leaves alone ──────────────────────────── */
  const scale = useMemo(
    () => (
      <>
        {[0, 25, 50, 75, 100].map((v) => (
          <g key={v}>
            <line className="tl-ph-grid" x1={0} x2={PW} y1={oy(v)} y2={oy(v)} />
            <text className="tl-ph-tick" x={W} y={oy(v)} dy="0.35em" textAnchor="end">
              {v}%
            </text>
          </g>
        ))}
        {dates.map((d) => (
          <text key={d.anchor} className="tl-ph-tick" x={d.x} y={PLOT_H + 20} textAnchor={d.anchor}>
            {d.text}
          </text>
        ))}
      </>
    ),
    [W, PW, dates],
  );
  const bets = useMemo(
    () => (
      <g className="tl-ph-dots">
        {dots.map((d) => (
          <g key={d.i} data-t={tl.whales[d.i].t} className={`tl-dot f${flags[d.i]}${d.hi ? " hi" : ""}`}>
            <circle className={d.hi ? "look-ring" : "look-halo"} cx={d.x} cy={d.y} r={d.r + (d.hi ? INK_RING : 1)} />
            <circle data-w={keys[d.i]} cx={d.x} cy={d.y} r={d.r} />
          </g>
        ))}
      </g>
    ),
    [dots, flags, keys, tl],
  );

  const pinnedWhale = pinned != null ? tl.whales[pinned] : null;
  const pinnedDot = dots.find((d) => d.i === pinned) ?? null;
  const stamp = read === null ? "" : `${fmtMoment(read)} ET`;
  const half = tabularWidth(stamp, chartFont(600)) / 2;
  const label = view === "whales" ? "Whale bets and odds over time." : view === "crowd" ? "Crowd volume and odds over time." : "Crowd volume, whale bets and odds over time.";

  return (
    <>
      <div className={`tl-value${view === "whales" ? "" : " two"}${reads ? " reads" : ""}`}>
        {line.end && (
          <span>
            <b ref={oddsText} className="tabular" />
            <i>
              <LineMark color="var(--c-odds)" /> <span>odds</span>
            </i>
          </span>
        )}
        {view !== "whales" && (
          <span className="tl-value-crowd">
            <b ref={crowdText} className="tabular" />
            <i>
              <WhoIcon who="person" />
            </i>
          </span>
        )}
      </div>

      <div
        ref={box}
        className={`tl-ph chart${rp.drawing ? " is-drawing" : ""}${lit ? ` lit lit-${lit}` : ""}`}
        tabIndex={0}
        role="application"
        aria-label={`${label} ${keysHelp(view !== "crowd")}`}
        onKeyDown={stepped.onKeyDown}
        onBlur={stepped.onBlur}
      >
        {W > 0 && (
          <svg ref={svg} width={W} height={TOP + PLOT_H + BOTTOM} data-travel role="img" aria-label={label}>
            <defs>
              {/* its width follows a replay's playhead */}
              <clipPath id={clipId}>
                <rect ref={reveal} x={-2} y={-TOP} height={PLOT_H + TOP + 4} />
              </clipPath>
            </defs>
            <g transform={`translate(0,${TOP})`}>
              {scale}
              <g clipPath={`url(#${clipId})`}>
                {crowd && (
                  <g className="tl-ph-crowd">
                    <path className="look-crowd" d={crowd.dots} />
                    <path className="edge" d={crowd.edge} />
                  </g>
                )}
              </g>
              {events.map((e, i) => (
                <g key={`${e.t}-${i}`} data-t={e.t} className="tl-ph-event">
                  <line x1={e.x} x2={e.x} y1={0} y2={PLOT_H} />
                  {e.named && read === null && (
                    <text x={e.cx} y={-11} textAnchor="middle">
                      {e.label}
                    </text>
                  )}
                </g>
              ))}
              {bets}
              {vis.odds && line.end && (
                <g className="tl-ph-odds">
                  <g clipPath={`url(#${clipId})`}>
                    <path className="halo" d={line.d} />
                    <path className="line" d={line.d} />
                  </g>
                  <circle ref={tip} className="end" r={4} />
                </g>
              )}
              {/* over the marks, or a dot at the left edge hides a figure */}
              {dollars.map((d, i) => (
                <text key={i} className="tl-ph-usd" x={0} y={d.y} dy="0.35em">
                  {d.text}
                </text>
              ))}
              {read !== null && (
                <g className="tl-ph-read">
                  <rect className="veil" x={x(read)} y={-2} width={Math.max(0, PW + EDGE - x(read))} height={PLOT_H + 4} />
                  <line x1={x(read)} x2={x(read)} y1={-2} y2={PLOT_H} />
                  {vis.odds && line.end && <circle className="end" cx={x(read)} cy={oy(tl.odds.pct[lastAt(tl.odds.t, read)])} r={4.5} />}
                  <text x={Math.min(Math.max(x(read), half), W - half)} y={-11} textAnchor="middle">
                    {stamp}
                  </text>
                </g>
              )}
              {pinnedDot && <circle className="tl-ring pinned" cx={pinnedDot.x} cy={pinnedDot.y} r={ringOf(pinnedDot)} />}
              {steppedDot && steppedDot.i !== pinned && <circle className="tl-ring" cx={steppedDot.x} cy={steppedDot.y} r={ringOf(steppedDot)} />}
              <rect
                className="tl-ph-touch"
                x={-EDGE}
                y={-TOP}
                width={PW + 2 * EDGE}
                height={PLOT_H + TOP}
                onPointerDown={onPointerDown}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerUp}
                onPointerCancel={drop}
                onPointerLeave={drop}
              />
            </g>
          </svg>
        )}
      </div>

      <div className="tl-ranges">
        <div role="group" aria-label="Range">
          {ranges.map(([name, s]) => (
            <button key={name} type="button" aria-pressed={sameDomain(fitDomain, rangeOf(s), 60)} onClick={() => go(rangeOf(s))}>
              {name}
            </button>
          ))}
        </div>
        <IconButton
          icon={rp.playing && !rp.drawing ? PauseGlyph : PlayGlyph}
          size="large"
          className="ro-btn tl-play"
          aria-label={rp.playing && !rp.drawing ? "Stop" : "Play this range"}
          tooltipDirection="w"
          onClick={() => (rp.playing ? replay.reset() : play())}
        />
      </div>
      {pinnedWhale && <PinnedWhale w={pinnedWhale} flags={flags[pinned!]} docked onClose={() => onPin(null)} />}
    </>
  );
}
