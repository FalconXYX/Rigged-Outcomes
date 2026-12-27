import * as d3 from "d3";
import { useCallback, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import type { RubricDisplay, TradersData } from "../../types";
import { KeyButton, Tooltip } from "../../components/ui";
import { fmtInt, fmtUSDCompact, plural } from "../../lib/format";
import { useSize } from "../../lib/useSize";
import { groupOf, type Focus, type Grouping, type Pin } from "./groups";
import { bandColor, layoutSpectrum, scoreX } from "./spectrum";
import { GroupKey, WalletTipBody } from "./ScoreCard";
import "./spectrum.css";

/**
 * The insider-score spectrum: every scored whale on one 0–100 axis (a
 * beeswarm, area ∝ position, colour = band) and the bands as a rail under it.
 * With a `height`, each band's name, count and stake stand between its two
 * numbers of the scale and are the key: point to light a band, click to hide it.
 * Hover and keyboard focus light the wallet in the other two charts; a click
 * pins its card on the constellation.
 */

const HIT = 18;
const R_MIN = 2.5;
const R_MAX = 11;
const RAIL = 6;
/** Air over the highest dot, and between the lowest ones and the rail. */
const TOP = 6;
const GAP = 4;
/** The row under the rail that holds the numbers and the names; the numbers alone take less. */
const NAMES = 28;

interface Props {
  data: TradersData;
  rubric: RubricDisplay;
  grouping: Grouping;
  hidden: ReadonlySet<string>;
  focus: Focus;
  onFocus: (f: Focus) => void;
  onLeave: () => void;
  pin: Pin | null;
  onPin: (p: Pin | null) => void;
  restRows: Map<string, Set<number>>;
  walletRows: Map<string, number[]>;
  /** Each row's id for the tab change (views/travel.ts). */
  keys: string[];
  /** Tallest the strip may be (px), its band names included; without one it has no names and a swarm of up to 150. */
  height?: number;
  onToggle: (id: string) => void;
  onPoint: (id: string | null) => void;
}

export function SpectrumStrip({ data, rubric, grouping, hidden, focus, onFocus, onLeave, pin, onPin, restRows, walletRows, keys, height, onToggle, onPoint }: Props) {
  const [wrapRef, { width: W }] = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const lastIdx = useRef(0);
  const kbIdx = useRef(-1);
  const [svgFocused, setSvgFocused] = useState(false);

  const names = height !== undefined;
  const swarmMax = names ? height - TOP - GAP - RAIL - NAMES : 150;
  const pad = R_MAX + 2;
  const [lo, hi] = rubric.scale;

  const swarm = useMemo(
    () => (W > 0 ? layoutSpectrum(rubric, data.traders, W, { rMin: R_MIN, rMax: R_MAX, pad, maxHeight: swarmMax }) : null),
    [rubric, data, W, pad, swarmMax],
  );

  const bands = useMemo(() => {
    const by = d3.group(data.traders.keys(), (row) => groupOf(grouping, row).id);
    return rubric.bands.map((band) => {
      const rows = by.get(band.id) ?? [];
      return { band, x0: scoreX(rubric, band.min, W, pad), x1: scoreX(rubric, band.max, W, pad), n: rows.length, stake: d3.sum(rows, (row) => data.traders[row].position) };
    });
  }, [rubric, data, grouping, W, pad]);
  const filled = bands.filter((b) => b.n).map((b) => b.band);

  const swarmH = Math.ceil(Math.max(R_MAX * 2, swarm?.height ?? 0));
  const base = TOP + swarmH; // the baseline the dots rest on
  const railY = base + GAP;
  const tickY = railY + RAIL + (names ? NAMES / 2 + 4 : 13);
  const H = names ? railY + RAIL + NAMES : tickY + 6;

  const dots = useMemo(
    () =>
      (swarm?.dots ?? []).map((d) => ({
        ...d,
        sy: base - d.y,
        g: groupOf(grouping, d.row),
      })),
    [swarm, base, grouping],
  );
  const visible = useMemo(() => dots.filter((d) => !hidden.has(d.g.id)), [dots, hidden]);
  const byRow = useMemo(() => new Map(dots.map((d) => [d.row, d])), [dots]);
  /** Keyboard order: left to right along the scale. */
  const kbOrder = useMemo(() => [...visible].sort((a, b) => a.x - b.x || a.sy - b.sy), [visible]);
  const delaunay = useMemo(() => d3.Delaunay.from(visible, (d) => d.x, (d) => d.sy), [visible]);

  const pick = useCallback(
    (clientX: number, clientY: number) => {
      const svg = svgRef.current;
      if (!svg || visible.length === 0) return null;
      const rect = svg.getBoundingClientRect();
      const px = clientX - rect.left;
      const py = clientY - rect.top;
      const i = delaunay.find(px, py, Math.min(lastIdx.current, visible.length - 1));
      lastIdx.current = i;
      const d = visible[i];
      if (!d) return null;
      return Math.hypot(d.x - px, d.sy - py) <= Math.max(HIT, d.r + 4) ? d : null;
    },
    [delaunay, visible],
  );

  /** The band with whales under a point of the rail (for band hover). */
  const bandAt = (px: number, py: number) => {
    if (py < base) return null;
    return bands.find((it) => it.n && px >= it.x0 && px < it.x1) ?? null;
  };

  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    if (e.pointerType === "touch") return;
    const d = pick(e.clientX, e.clientY);
    if (d) return void onFocus({ kind: "wallet", row: d.row, source: "spectrum" });
    const rect = svgRef.current!.getBoundingClientRect();
    const b = bandAt(e.clientX - rect.left, e.clientY - rect.top);
    if (b && !hidden.has(b.band.id)) onFocus({ kind: "category", category: b.band.id, source: "spectrum" });
    else onLeave();
  };

  const onClick = (e: MouseEvent<SVGSVGElement>) => {
    const d = pick(e.clientX, e.clientY);
    if (d) onPin(pin?.row === d.row ? null : { row: d.row, source: "constellation" });
    else onPin(null);
  };

  const onKeyDown = (e: KeyboardEvent<SVGSVGElement>) => {
    if (!kbOrder.length) return;
    if (e.key === "ArrowRight" || e.key === "ArrowDown" || e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
      kbIdx.current = (kbIdx.current + step + kbOrder.length) % kbOrder.length;
      onFocus({ kind: "wallet", row: kbOrder[kbIdx.current].row, source: "spectrum" });
    } else if ((e.key === "Enter" || e.key === " ") && focus?.kind === "wallet" && focus.source === "spectrum") {
      e.preventDefault();
      onPin({ row: focus.row, source: "constellation" });
    }
  };

  /* ── Highlight ───────────────────────────────────────────────────── */

  const isOn = useMemo<((d: { row: number; g: { id: string } }) => boolean) | null>(() => {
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
  const one = focus?.kind === "wallet";
  const lights = one ? null : isOn;
  const dotsEl = useMemo(
    () =>
      dots.map((d) => (
        <g key={d.row} data-g={d.g.id} className={hidden.has(d.g.id) ? "off" : lights && !lights(d) ? "dim" : undefined} style={{ fill: d.g.color }}>
          <circle className="dot" data-w={keys[d.row]} cx={d.x} cy={d.sy} r={d.r} />
        </g>
      )),
    [dots, hidden, lights, keys],
  );
  const litBand = focus && focus.kind !== "wallet" ? focus.category : focus?.kind === "wallet" ? byRow.get(focus.row)?.g.id : undefined;

  const focusDot = focus?.kind === "wallet" ? byRow.get(focus.row) : undefined;
  const pinDot = pin ? byRow.get(pin.row) : undefined;
  const showTip = !!focusDot && focus?.source === "spectrum" && !hidden.has(focusDot.g.id);
  // The tooltip stays mounted (its live region must exist before the first arrow step) and keeps the last
  // wallet and footer while it fades out: other words there would be read out again.
  const lastTip = useRef<{ dot: NonNullable<typeof focusDot>; footer: string } | null>(null);
  if (showTip)
    lastTip.current = {
      dot: focusDot,
      footer: pin?.row === focusDot.row ? "Pinned · click again to unpin" : svgFocused ? "Enter to pin details" : "Click to pin details",
    };
  const tipDot = lastTip.current?.dot;

  const cuts = useMemo(() => {
    const s = new Set<number>([lo, hi]);
    for (const b of rubric.bands) s.add(b.min);
    return [...s].filter((v) => v >= lo && v <= hi).sort((a, b) => a - b);
  }, [rubric, lo, hi]);

  return (
    <div className="tr-spectrum">
      <div ref={wrapRef} className="chart tr-chart" style={{ height: W > 0 ? H : undefined }}>
        {W > 0 && swarm && (
          <>
            <svg
              ref={svgRef}
              width={W}
              height={H}
              className="tr-svg tr-sp"
              data-travel
              role="application"
              aria-label={`${rubric.name} of ${plural(data.traders.length, "whale")}, ${lo} to ${hi}. Arrow keys step through them, Enter pins one.`}
              tabIndex={0}
              style={{ cursor: focusDot && focus?.source === "spectrum" ? "pointer" : "default" }}
              onPointerMove={onPointerMove}
              onPointerLeave={onLeave}
              onClick={onClick}
              onKeyDown={onKeyDown}
              onFocus={(e) => setSvgFocused(e.currentTarget.matches(":focus-visible"))}
              onBlur={() => {
                setSvgFocused(false);
                if (focus?.source === "spectrum") onLeave();
              }}
            >
              <rect width={W} height={H} className="tr-bg" />

              {/* Band cut-offs: a hairline from the rail up through the swarm. */}
              <g className="sp-cuts">
                {cuts.slice(1, -1).map((c) => {
                  const x = scoreX(rubric, c, W, pad);
                  return <line key={c} x1={x} x2={x} y1={TOP} y2={railY + RAIL} />;
                })}
              </g>

              <g className={one ? "sp-dots dim" : "sp-dots"}>{dotsEl}</g>

              {/* The bands as one rail, 2px surface gaps at the cut-offs. */}
              <g className="sp-rail">
                {bands.map((it) => (
                  <rect
                    key={it.band.id}
                    x={it.x0 + (it.band.min > lo ? 1 : 0)}
                    y={railY}
                    width={Math.max(0, it.x1 - it.x0 - (it.band.min > lo ? 1 : 0) - (it.band.max < hi ? 1 : 0))}
                    height={RAIL}
                    className={hidden.has(it.band.id) ? "off" : litBand && litBand !== it.band.id ? "dim" : undefined}
                    style={{ fill: bandColor(it.band) }}
                  />
                ))}
              </g>

              <g className="sp-ticks">
                {cuts.map((c) => (
                  <text key={c} x={scoreX(rubric, c, W, pad)} y={tickY} textAnchor="middle">
                    {c}
                  </text>
                ))}
              </g>

              {/* Hover + pin overlays */}
              {[pinDot, focusDot !== pinDot ? focusDot : undefined].map((d) => {
                if (!d || hidden.has(d.g.id)) return null;
                const big = d.r * 1.15 + 1.5;
                return (
                  <g key={`ov-${d.row}`} data-g={d.g.id} className="sp-overlay" style={{ fill: d.g.color }}>
                    <circle className="look-halo" cx={d.x} cy={d.sy} r={big + 3} />
                    <circle className="dot" cx={d.x} cy={d.sy} r={big} />
                    <circle className="focus-ring" cx={d.x} cy={d.sy} r={big + 3} />
                  </g>
                );
              })}
            </svg>

            <Tooltip x={tipDot?.x ?? 0} y={tipDot?.sy ?? 0} visible={showTip} containerWidth={W} containerHeight={H}>
              {tipDot && data.traders[tipDot.row] && (
                <WalletTipBody
                  trader={data.traders[tipDot.row]}
                  group={tipDot.g}
                  rubric={rubric}
                  siblings={(walletRows.get(data.traders[tipDot.row].id)?.length ?? 1) - 1}
                  footer={lastTip.current?.footer}
                />
              )}
            </Tooltip>
          </>
        )}
      </div>
      {names && W > 0 && (
        <ul className="tr-bands" aria-label="Whales by band" style={{ paddingInline: pad, gridTemplateColumns: rubric.bands.map((b) => `minmax(0, ${b.max - b.min}fr)`).join(" ") }}>
          {bands.map(({ band, n, stake }) => {
            const name = (
              <>
                <GroupKey group={grouping.byId.get(band.id)!} />
                <span className="ro-key-name">{band.label}</span>
                <span className="ro-key-count">
                  {fmtInt(n)}
                  <span className="tr-stake"> · {fmtUSDCompact(stake)}</span>
                </span>
              </>
            );
            return (
              <li key={band.id} className={litBand && litBand !== band.id && !hidden.has(band.id) ? "dim" : undefined}>
                {/* a band with no whales is named on the scale, with nothing to light or hide */}
                {n ? (
                  <KeyButton id={band.id} all={filled} hidden={hidden} onToggle={onToggle} onPoint={onPoint}>
                    {name}
                  </KeyButton>
                ) : (
                  <span className="tr-band-empty">{name}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
