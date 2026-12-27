// Timeline view — port of VisualizeBetTiming.py (Dash) to React + D3.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as RKeyboardEvent } from "react";
import * as d3 from "d3";
import { Button } from "@primer/react";
import { GearIcon } from "@primer/octicons-react";
import type { MarketData } from "../../types";
import { DataTable, Key, PopUp, Segmented, Select, SwitchRow, type KeyItem } from "../../components/ui";
import { RingMark, WhoIcon } from "../../components/who";
import { fmtInt, fmtOdds, fmtT, fmtUSD } from "../../lib/format";
import { announce } from "../../lib/announce";
import { duration } from "../../lib/motion";
import { useRoute } from "../../lib/router";
import { useRoom } from "../../lib/useSize";
import { whaleKeys, whalesArrive } from "../travel";
import { EventsEditor, useAddedEvents, withAddedEvents, type AddedEvents } from "./events";
import { Figures } from "./Figures";
import { useMedia, useSpan, useThrottled } from "./hooks";
import { BarsMark, LineMark } from "./marks";
import { HOUR, clampDomain, fullDomainOf, sameDomain, type Domain, type SeriesKey, type View, type Visibility } from "./model";
import { PhoneChart } from "./PhoneChart";
import { ReplayEngine, useReplaySnapshot } from "./replay";
import { TimelineChart, type ChartProps } from "./TimelineChart";
import { ToolButton } from "./ToolButton";
import { TOGGLE_KEYS, readTimelineQuery, timelineQueryPatch, useQueryWriter, type TimelinePrefs } from "./urlState";
import "./timeline.css";

const VIEWS: { value: View; label: string }[] = [
  { value: "whales", label: "Whale timing" },
  { value: "crowd", label: "Crowd volume" },
  { value: "cmp", label: "Comparison" },
];

/** What stands under the chart on its first screen: the row with Play and the strip, and the page's own edge. */
const BELOW = 64;

/**
 * The session's last view / odds / stats choice. Arriving at a bare market
 * URL (no timeline keys — a home card, the Timeline tab) opens with these, so
 * moving between markets keeps the way you were looking at them; a link that
 * spells out any state starts from the defaults for the rest.
 */
let sessionPrefs: TimelinePrefs | null = null;

/** The markets whose chart has drawn itself in this visit: each does so once, the first time it is on screen. */
const drawn = new Set<string>();

export function TimelineView({ market }: { market: MarketData }) {
  // The view reads its state from the URL once, on mount. Its own query
  // writes use replaceState (no popstate); a real navigation that stays on
  // this market (a pasted link, Back) remounts it so the new query is read.
  // Not hashchange: that comes a moment after popstate, so the tab change
  // that has just mounted this view would mount it a second time.
  const [gen, setGen] = useState(0);
  useEffect(() => {
    const onNavigate = () => {
      const m = /^#\/m\/([^/?#]+)(?:\/timeline)?(?:\?|$)/.exec(window.location.hash);
      if (!m) return;
      let name = m[1];
      try {
        name = decodeURIComponent(name);
      } catch {
        /* keep raw */
      }
      if (name === market.name) setGen((g) => g + 1);
    };
    window.addEventListener("popstate", onNavigate);
    return () => window.removeEventListener("popstate", onNavigate);
  }, [market.name]);
  // A pin and the bet stepped to are places in the list of bets: a newer page with another list reads the address again,
  // which names the pin by its wallet.
  const bets = useMemo(() => market.timeline.whales.map((w) => w.id).join(), [market]);
  // markers visitors added (lib/api.ts) join the ones from markets.json, inside the market's own span
  const added = useAddedEvents(market.name);
  const bounds = useMemo(() => fullDomainOf(market.timeline), [market]);
  const merged = useMemo(() => withAddedEvents(market, added.events, bounds), [market, added.events, bounds]);
  return (
    <TimelineInner
      key={`${market.name}:${gen}:${bets}`}
      prefs={gen === 0 ? sessionPrefs : null}
      market={merged}
      fixedEvents={market.timeline.events}
      added={added}
      bounds={bounds}
    />
  );
}

function TimelineInner({
  prefs,
  market,
  fixedEvents,
  added,
  bounds,
}: {
  /** What the last market was looked at with, on arrival; null when the address of this one is read again. */
  prefs: TimelinePrefs | null;
  market: MarketData;
  fixedEvents: MarketData["timeline"]["events"];
  added: AddedEvents;
  bounds: readonly [number, number];
}) {
  const tl = market.timeline;
  const ranges = tl.timeRanges;
  const full = useMemo(() => fullDomainOf(tl), [tl]);
  const defaultRange =
    tl.defaultRange && ranges.some((r) => r.label === tl.defaultRange) ? tl.defaultRange : (ranges[0]?.label ?? null);

  const presetDomain = useCallback(
    (label: string | null): Domain => {
      const r = ranges.find((x) => x.label === label);
      if (!r) return full;
      // A preset covering (nearly) everything is the full view, so there is no
      // sliver of zoom-out left over (a scroll there would only show Reset).
      // The figures still use the preset's exact range.
      if (r.end - r.start >= 0.995 * (full[1] - full[0])) return full;
      const d: Domain = [r.start, r.end];
      return r.end - r.start >= HOUR && r.start >= full[0] && r.end <= full[1] ? d : clampDomain(d, full);
    },
    [ranges, full],
  );

  /* ── initial state: the URL's query, validated (see urlState.ts) ──── */
  const route = useRoute();
  const { query } = route;
  const [init] = useState(() => readTimelineQuery(query, tl, full, presetDomain, defaultRange, prefs));

  const [view, setView] = useState<View>(init.view);
  const [rangeLabel, setRangeLabel] = useState<string | null>(init.range);
  const [follow, setFollow] = useState(init.filter);
  const [vis, setVis] = useState<Visibility>(() => {
    const v: Visibility = { whales: true, highlighted: true, crowd: true, crowdRaw: true, events: true, threshold: true, odds: init.odds };
    for (const k of init.hidden) v[k] = false;
    return v;
  });
  const toggle = (k: string) => setVis((v) => ({ ...v, [k]: !v[k as SeriesKey] }));
  const [lit, setLit] = useState<string | null>(null);
  const [pinned, setPinned] = useState<number | null>(init.pin);

  useEffect(() => {
    sessionPrefs = { view, odds: vis.odds, filter: follow };
  }, [view, vis.odds, follow]);

  /* ── the span on screen ───────────────────────────────────────────── */
  const base = useMemo(() => presetDomain(rangeLabel), [presetDomain, rangeLabel]);
  const { domain, heading, put, glideTo } = useSpan(init.domain ?? base);
  const isZoomed = !sameDomain(heading, base, 1);
  const reset = useCallback(() => glideTo(base, "--ro-duration-chart"), [glideTo, base]);
  const onRange = (label: string) => {
    setRangeLabel(label);
    glideTo(presetDomain(label), "--ro-duration-chart-zoom");
  };

  /* ── replay engine (one per market; the chart and its row subscribe) ── */
  const [replay] = useState(() => new ReplayEngine(domain, [], init.t));
  useEffect(() => () => replay.destroy(), [replay]);
  // Zooming / brushing / a new preset while playing pauses (setDomain does).
  useLayoutEffect(() => replay.setDomain(domain), [replay, domain]);
  // the event times it rests on: none while their lines are hidden
  useEffect(() => replay.setEvents(vis.events ? tl.events.map((e) => e.t) : []), [replay, tl, vis.events]);
  const rp = useReplaySnapshot(replay);
  const replayT = rp.active && !rp.playing ? rp.t : null;

  // The chart draws itself, unless its whales travel in from another tab or the link holds a moment of a replay.
  const [opens] = useState(() => !drawn.has(market.name) && !whalesArrive() && init.t === null);
  useLayoutEffect(() => {
    drawn.add(market.name);
    const ms = duration("--ro-duration-sweep"); // 0 under reduced motion
    if (!opens || ms === 0) return;
    replay.draw(ms);
    // A press or a key ends it at once. A finger may be about to scroll, which doesn't, so it counts once it has tapped.
    const end = (e: Event) => {
      const scrolls = e.type === "pointerdown" && (e as PointerEvent).pointerType === "touch";
      if (replay.drawing && !scrolls) replay.reset();
    };
    const presses = ["pointerdown", "click", "keydown"];
    for (const e of presses) window.addEventListener(e, end, true);
    return () => {
      replay.pause(); // StrictMode mounts twice, and the second draw() starts the clock again
      for (const e of presses) window.removeEventListener(e, end, true);
    };
  }, [replay, opens, market.name]);

  /* ── URL: the query mirrors what is on screen (throttled, replaceState) ── */
  const writeQuery = useQueryWriter(150);
  const hiddenKeys = TOGGLE_KEYS.filter((k) => !vis[k]);
  const queryPatch = JSON.stringify(
    timelineQueryPatch(
      { view, odds: vis.odds, filter: follow, range: rangeLabel, defaultRange, domain: heading, base, pin: pinned, hidden: hiddenKeys, t: replayT },
      tl,
    ),
  );
  // while the next market loads, this one stays up, dimmed, under the next one's address
  const mine = route.page === "market" && route.name === market.name;
  useEffect(() => {
    if (mine) writeQuery(JSON.parse(queryPatch) as Record<string, string | null>);
  }, [queryPatch, writeQuery, mine]);

  /* ── keyboard, anywhere in the tab: Space plays, ← → nudge, Esc stops ── */
  const onKeyDown = (e: RKeyboardEvent<HTMLElement>) => {
    if (e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey) return;
    const el = e.target as HTMLElement;
    if (el.closest(".ro-popup")) return; // a pop-up's keys are its own
    const tag = el.tagName;
    const scrubber = el instanceof HTMLInputElement && el.type === "range";
    if (e.key === " ") {
      if (tag === "BUTTON" || tag === "A") return;
      e.preventDefault();
      replay.toggle();
    } else if (e.key === "Escape") {
      // A pinned card closes first (its own window listener); the next Esc stops the replay.
      if (pinned != null || !replay.active) return;
      e.preventDefault();
      replay.reset();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (scrubber || !replay.active) return;
      e.preventDefault();
      replay.nudge(e.key === "ArrowRight" ? 1 : -1, e.shiftKey);
      announce(fmtT(replay.t));
    }
  };

  /* ── pinning (Escape is the card's own, so it can play its exit) ───── */
  useEffect(() => {
    if (pinned == null) return;
    const w = tl.whales[pinned];
    if (!w || view === "crowd" || !(w.label ? vis.highlighted : vis.whales)) setPinned(null);
  }, [pinned, view, vis, tl]);

  /* ── the figures' span; null is the whole market ──────────────────── */
  // While a preset animates, the figures jump straight to where it is heading.
  const shown = useThrottled(heading, 140, sameDomain);
  const span = useMemo(() => {
    if (!follow) return null;
    const preset = ranges.find((r) => r.label === rangeLabel);
    if (preset && rangeLabel !== defaultRange && sameDomain(shown, base, 1)) return { start: preset.start, end: preset.end };
    return sameDomain(shown, full, 1) ? null : { start: Math.round(shown[0]), end: Math.round(shown[1]) };
  }, [follow, ranges, rangeLabel, defaultRange, shown, base, full]);

  /* ── the bets ─────────────────────────────────────────────────────── */
  const keys = useMemo(() => whaleKeys(tl.whales, (w) => w.dollar), [tl]);
  // How many flags each bet's account has, from the page's own trader rows: with several rows the highest, as on a card.
  const flags = useMemo(() => {
    const of = new Map<string, number>();
    for (const t of market.traders?.traders ?? []) {
      const id = t.id.toLowerCase();
      of.set(id, Math.max(of.get(id) ?? 0, Number(t.isFirstX) + Number(t.isPercent)));
    }
    return tl.whales.map((w) => of.get(w.id.toLowerCase()) ?? 0);
  }, [tl, market.traders]);

  /* ── the key: home's order, the series only some markets have last ── */
  const wide = useMedia("(min-width: 480px)");
  const items: KeyItem[] = [];
  if (view !== "crowd") {
    // coral for one flag, red for both: the dots carry no icon, so their key does
    const flagged = ["var(--look-flag)", "var(--look-5)"].filter((_, i) => flags.includes(i + 1));
    const also = flagged.length > 0 && (
      <>
        {flagged.map((c) => (
          <WhoIcon key={c} who="spy" color={c} />
        ))}{" "}
        flagged
      </>
    );
    items.push({ id: "whales", label: "Whales", mark: <WhoIcon who="whale" />, also, color: "var(--c-whale)" });
  }
  if (tl.odds.t.length > 1) items.push({ id: "odds", label: "Odds", mark: <LineMark color="var(--c-odds)" />, color: "var(--c-odds)" });
  if (view !== "whales") items.push({ id: "crowd", label: "Crowd", mark: <WhoIcon who="person" />, color: "var(--c-crowd)" });
  if (view === "crowd" && wide) items.push({ id: "crowdRaw", label: "Hourly", mark: <BarsMark color="var(--c-crowd)" />, color: "var(--c-crowd)" });
  if (view !== "crowd" && tl.whales.some((w) => w.label))
    items.push({ id: "highlighted", label: "Highlighted", rest: " users", mark: <RingMark />, color: "var(--fgColor-default)" });
  const hidden = new Set(items.filter((it) => !vis[it.id as SeriesKey]).map((it) => it.id));
  // one series at least stays on, on a view whose keys were all hidden on another too
  const empty = items.length > 0 && hidden.size === items.length;
  useEffect(() => {
    if (empty) setVis((v) => ({ ...v, [items[0].id]: true }));
  }, [empty]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ── the chart for screen readers: the odds and events in words, every whale position as a row ── */
  const dataTable = useMemo(() => {
    const { pct } = tl.odds;
    const busiest = d3.maxIndex(tl.crowdHourly.vol);
    const rows = [...tl.whales]
      .sort((a, b) => a.t - b.t)
      .map((w, i) => ({
        key: `${w.id}-${i}`,
        cells: [w.label ?? w.id, fmtT(w.t), fmtUSD(w.dollar), fmtOdds(w.odds * 100), fmtUSD(w.profit), w.hedged ? `${w.outcome}, hedged` : w.outcome],
      }));
    return (
      <DataTable
        caption={`Whale positions, earliest first (${fmtInt(rows.length)})`}
        summary={
          <>
            {pct.length > 1 && (
              <p>
                Odds moved from {fmtOdds(pct[0])} to {fmtOdds(pct[pct.length - 1])}. Total volume {fmtUSD(tl.totalVolume)}.
              </p>
            )}
            {busiest >= 0 && (
              <p>
                Busiest crowd hour: {fmtUSD(tl.crowdHourly.vol[busiest])} at {fmtT(tl.crowdHourly.t[busiest])}.
              </p>
            )}
            {tl.events.length > 0 && (
              <ul aria-label="Events">
                {tl.events.map((e, i) => (
                  <li key={i}>
                    {fmtT(e.t)}: {e.label}
                  </li>
                ))}
              </ul>
            )}
          </>
        }
        columns={["Account", "First trade", "Bet", "Odds", "Net profit", "Outcome"]}
        rows={rows}
      />
    );
  }, [tl]);

  const body = useRef<HTMLDivElement>(null);
  const height = useRoom(body, BELOW, 300);
  const chart: Omit<ChartProps, "onReset"> = { tl, view, vis, lit, domain, fitDomain: heading, full, pinned, onPin: setPinned, onDomain: put, replay, flags, keys };

  const views = <Segmented value={view} options={VIEWS} onChange={setView} label="Chart view" />;
  const key = <Key items={items} hidden={hidden} onToggle={toggle} onPoint={setLit} label="Series" />;
  const buttons = (
    <div className="ro-toolbar-end">
      {isZoomed && wide && (
        <Button
          size="small"
          className="ro-btn tl-reset"
          onClick={() => {
            // the button goes with the zoom, so the focus goes to the chart
            body.current?.querySelector<HTMLElement>(".tl-chart-body")?.focus({ preventScroll: true });
            reset();
          }}
        >
          Reset
        </Button>
      )}
      <EventsEditor fixed={fixedEvents} api={added} bounds={bounds} playhead={() => replay.t} />
      <PopUp
        title="Settings"
        trigger={(p) => (
          <ToolButton icon={GearIcon} {...p}>
            Settings
          </ToolButton>
        )}
      >
        {wide && ranges.length > 0 && (
          <div className="ro-popup-row">
            <span>Range</span>
            <Select value={rangeLabel ?? ""} options={ranges.map((r) => ({ value: r.label, label: r.label }))} onChange={onRange} label="Range" />
          </div>
        )}
        <SwitchRow label="Event lines" checked={vis.events} onChange={() => toggle("events")} />
        {wide && <SwitchRow label="Whale threshold" checked={vis.threshold} onChange={() => toggle("threshold")} />}
        <SwitchRow label="Stats follow the zoom" checked={follow} onChange={setFollow} />
      </PopUp>
    </div>
  );

  return (
    <section className={wide ? "tl" : "tl is-phone"} aria-labelledby="tl-heading" onKeyDown={onKeyDown}>
      <h2 id="tl-heading" className="visually-hidden">
        Timeline
      </h2>
      {wide ? (
        <div className="ro-toolbar">
          {views}
          {key}
          {buttons}
        </div>
      ) : (
        <>
          <PhoneChart {...chart} onReset={() => glideTo(full, "--ro-duration-chart")} onRange={(d) => glideTo(d, "--ro-duration-chart-zoom")} />
          <div className="tl-views">{views}</div>
          <div className="ro-toolbar">
            {key}
            {buttons}
          </div>
        </>
      )}
      <div ref={body} className="tl-body">
        {wide && <TimelineChart {...chart} onReset={reset} height={height} />}
        <Figures tl={tl} span={span} />
      </div>
      {dataTable}
    </section>
  );
}
