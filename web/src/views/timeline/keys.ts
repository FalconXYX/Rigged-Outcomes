import { useMemo, useState, type FocusEvent, type KeyboardEvent } from "react";
import type { TimelineData } from "../../types";
import { clampDomain, zoomDomain, type Domain } from "./domain";
import type { ReplayEngine } from "./replay";

/** What a screen reader is told about the keys below. */
export const keysHelp = (bets: boolean) =>
  bets
    ? "Left and right arrows pan, plus and minus zoom, 0 resets; up and down arrows step through whales, Enter pins one. Space plays or pauses the market replay."
    : "Arrow keys pan, plus and minus zoom, 0 resets. Space plays or pauses the market replay.";

/**
 * The keys of a focused chart, the laptop's and the phone's: ← → pan, + − zoom, 0 resets, ↑ ↓ step through the bets on
 * show by time, Enter pins the one stepped to (`at`, an index into tl.whales). Space, Escape and a replay's ← → go on
 * to the tab (TimelineView).
 */
export function useChartKeys({
  tl,
  dots,
  domain,
  full,
  pinned,
  onPin,
  onDomain,
  onReset,
  onStep,
  replay,
}: {
  tl: TimelineData;
  dots: readonly { i: number }[];
  domain: Domain;
  full: Domain;
  pinned: number | null;
  onPin: (i: number | null) => void;
  onDomain: (d: Domain) => void;
  onReset: () => void;
  /** A step was taken: what the pointer reads gives way. */
  onStep?: (i: number) => void;
  replay: ReplayEngine;
}) {
  const [at, setAt] = useState<number | null>(null);
  const order = useMemo(() => dots.map((d) => d.i).sort((a, b) => tl.whales[a].t - tl.whales[b].t || a - b), [dots, tl]);

  const step = (dir: 1 | -1) => {
    // during a replay only the bets the playhead has reached are there to step through
    const here = replay.active ? order.filter((i) => tl.whales[i].t <= replay.t) : order;
    if (!here.length) return;
    const from = at ?? pinned;
    let k = from != null ? here.indexOf(from) : -1;
    if (k >= 0) k = Math.min(here.length - 1, Math.max(0, k + dir));
    else if (from != null) {
      // the one stepped to has left the view: go on from its time
      const t = tl.whales[from].t;
      k = dir > 0 ? here.findIndex((i) => tl.whales[i].t >= t) : here.findLastIndex((i) => tl.whales[i].t <= t);
      if (k < 0) k = dir > 0 ? here.length - 1 : 0;
    } else k = dir > 0 ? 0 : here.length - 1;
    setAt(here[k]);
    onStep?.(here[k]);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.target !== e.currentTarget) return; // not while focus is inside the pinned card
    if (e.altKey || e.metaKey || e.ctrlKey) return; // the browser's own: Back, its zoom
    const { key } = e;
    // during a replay ← → nudge the playhead instead (TimelineView)
    if (replay.active && (key === "ArrowLeft" || key === "ArrowRight")) return;
    const pan = (domain[1] - domain[0]) * 0.1;
    if (key === "ArrowLeft") onDomain(clampDomain([domain[0] - pan, domain[1] - pan], full));
    else if (key === "ArrowRight") onDomain(clampDomain([domain[0] + pan, domain[1] + pan], full));
    else if (key === "+" || key === "=") onDomain(zoomDomain(domain, full, 2 / 3));
    else if (key === "-" || key === "_") onDomain(zoomDomain(domain, full, 3 / 2));
    else if (key === "0" || key === "Home") onReset();
    else if ((key === "ArrowDown" || key === "]") && order.length) step(1);
    else if ((key === "ArrowUp" || key === "[") && order.length) step(-1);
    else if ((key === "Enter" || key === " ") && at != null) onPin(at === pinned ? null : at);
    else {
      if (key === "Escape" && pinned == null) setAt(null);
      return;
    }
    e.preventDefault();
  };

  const onBlur = (e: FocusEvent<HTMLElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setAt(null);
  };

  return { at, leave: () => setAt(null), onKeyDown, onBlur };
}
