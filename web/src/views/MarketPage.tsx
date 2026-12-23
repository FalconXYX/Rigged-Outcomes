import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import type { MarketData, MarketIndex, MarketIndexEntry } from "../types";
import { loadIndex, loadMarket, useAsync, type Async } from "../lib/data";
import { fmtInt, polymarketMarket, smartQuotes } from "../lib/format";
import { href, replaceHash, useQuery, type MarketView, type Query } from "../lib/router";
import { ErrorNote, Loading } from "../components/ui";
import { TimelineView } from "./timeline/TimelineView";
import { TradersView } from "./traders/TradersView";
import { ScoreView } from "./traders/ScoreView";
import { flaggedBands, flaggedCount, hasSpectrum, indexFlaggedCount } from "./traders/spectrum";
import { NotFound } from "./NotFound";
import { ResolvedChip, fmtSpan, shortTitle, spanTitle } from "./Home";
import "../components/shell.css";
import "./market.css";

type View = MarketView;

class MarketNotFound extends Error {}

/** Resolved market payloads, so revisiting a market renders without a loading frame. */
const resolved = new Map<string, MarketData>();

async function fetchMarket(name: string): Promise<MarketData> {
  // loadMarket asks for the page only once the index is in (it holds the
  // page's version), and the index decides: a missing JSON file can come back
  // as an HTML fallback page.
  const [idx, data] = await Promise.all([
    loadIndex().catch(() => null),
    loadMarket(name).then(
      (d) => ({ ok: true as const, d }),
      (e: unknown) => ({ ok: false as const, e }),
    ),
  ]);
  if (idx && !idx.markets.some((m) => m.name === name))
    throw new MarketNotFound(name);
  if (!data.ok) throw data.e;
  return data.d;
}

interface HeaderInfo {
  name: string;
  title: string;
  slug: string;
  correctOutcome: string | null;
  start: number;
  end: number;
  positions: number;
  flagged: number | null;
  /** The Insider score tab: present when the market's page carries the rubric. `cut`: the score its count starts at
   *  (the page's rubric; the index has no cut-offs, so null until the page is here). */
  score: { label: string; flagged: number | null; cut: number | null } | null;
}

const fromEntry = (e: MarketIndexEntry): HeaderInfo => ({
  name: e.name,
  title: e.title,
  slug: e.slug,
  correctOutcome: e.correctOutcome,
  start: e.start,
  end: e.end,
  positions: e.positions,
  flagged: e.flaggedAccounts,
  score: e.spectrum && e.spectrum.bands.length > 0 ? { label: e.spectrum.name, flagged: indexFlaggedCount(e.spectrum), cut: null } : null,
});

const fromData = (d: MarketData): HeaderInfo => ({
  name: d.name,
  title: d.title,
  slug: d.slug,
  correctOutcome: d.correctOutcome,
  start: d.timeline.span.start,
  end: d.timeline.span.end,
  positions: d.timeline.positions,
  flagged: d.traders?.flaggedAccounts ?? null,
  score: hasSpectrum(d.traders)
    ? { label: d.traders.rubric.name, flagged: flaggedCount(d.traders), cut: flaggedBands(d.traders.rubric).from }
    : null,
});

/** The flagged count's key: critical red, as a dot beside the (ink) number. */
const CRITICAL_KEY = { "--key": "var(--c-critical)" } as CSSProperties;

/* ── View tabs (real links, text + sliding underline) ───────────────────── */

/** The ids that tie each tab to the panel under it (the page's one tablist). */
const tabId = (view: View) => `market-tab-${view}`;
const PANEL_ID = "market-panel";

/**
 * A tablist of links: each tab keeps its address (open in a new tab, copy,
 * Back), and the keys are a tablist's. Tab reaches the selected tab only; the
 * arrow keys, Home and End move focus along the row; Enter or Space opens the
 * focused one.
 */
function ViewTabs({
  name,
  view,
  flagged,
  score,
  timelineQuery,
}: {
  name: string;
  view: View;
  flagged: number | null | undefined;
  score: HeaderInfo["score"] | undefined;
  /** The timeline's last URL state, so the Timeline tab brings back its zoom, pin and paused replay. */
  timelineQuery: Query | undefined;
}) {
  const ref = useRef<HTMLElement>(null);
  const [ind, setInd] = useState<{ x: number; w: number } | null>(null);

  useLayoutEffect(() => {
    const nav = ref.current;
    if (!nav) return;
    const measure = () => {
      const a = nav.querySelector<HTMLElement>('[aria-selected="true"]');
      if (!a) return;
      const next = { x: a.offsetLeft, w: a.offsetWidth };
      setInd((p) => (p && p.x === next.x && p.w === next.w ? p : next));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(nav);
    nav.querySelectorAll("a").forEach((a) => ro.observe(a));
    document.fonts?.ready.then(measure).catch(() => {});
    return () => ro.disconnect();
  }, [view, flagged, score?.label, score?.flagged]);

  // `counted`: what the count's tooltip calls the wallets ("120 flagged accounts"; on the score tab "123 scored 60+")
  const tabs: { key: View; label: string; count?: number | null; counted?: string }[] = [
    { key: "timeline", label: "Timeline" },
    { key: "traders", label: "Flagged traders", count: flagged, counted: "flagged accounts" },
  ];
  if (score)
    tabs.push({ key: "score", label: score.label, count: score.flagged, counted: score.cut != null ? `scored ${score.cut}+` : undefined });

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const all = [...(ref.current?.querySelectorAll<HTMLElement>('[role="tab"]') ?? [])];
    const at = all.indexOf(e.target as HTMLElement);
    if (at < 0 || e.altKey || e.metaKey || e.ctrlKey) return;
    let to = -1;
    if (e.key === "ArrowRight") to = (at + 1) % all.length;
    else if (e.key === "ArrowLeft") to = (at - 1 + all.length) % all.length;
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = all.length - 1;
    else if (e.key === " ") {
      e.preventDefault();
      all[at].click();
      return;
    } else return;
    e.preventDefault();
    all[to].focus();
  };

  return (
    <nav
      ref={ref}
      className={`view-tabs${ind ? " measured" : ""}`}
      role="tablist"
      aria-label="Market views"
      onKeyDown={onKeyDown}
    >
      {ind && (
        <span
          className="view-tabs-ind"
          style={{ width: ind.w, transform: `translateX(${ind.x}px)` }}
          aria-hidden
        />
      )}
      {tabs.map((t) => (
        <a
          key={t.key}
          className="view-tab"
          href={href.market(
            name,
            t.key,
            t.key === "timeline" ? timelineQuery : undefined,
          )}
          role="tab"
          id={tabId(t.key)}
          aria-selected={view === t.key}
          aria-controls={PANEL_ID}
          tabIndex={view === t.key ? 0 : -1}
        >
          {t.label}
          {t.count != null && (
            <span
              className="tab-count tabular"
              title={t.counted ? `${fmtInt(t.count)} ${t.counted}` : undefined}
            >
              {t.count > 0 && (
                <span className="key-dot" style={CRITICAL_KEY} aria-hidden />
              )}
              {fmtInt(t.count)}
            </span>
          )}
        </a>
      ))}
    </nav>
  );
}

/* ── Header ─────────────────────────────────────────────────────────────── */

function MarketHeader({
  name,
  view,
  info,
}: {
  name: string;
  view: View;
  info: HeaderInfo | null;
}) {
  // The timeline keeps its state (zoom, pin, toggles, paused replay) in the
  // query string and unmounts on the traders view. Remember its last query
  // while it is on screen so the Timeline tab links straight back to it; a
  // different market starts clean.
  const query = useQuery();
  const lastTimeline = useRef<{ name: string; query: Query } | null>(null);
  useEffect(() => {
    if (view === "timeline") lastTimeline.current = { name, query };
  }, [name, view, query]);
  const timelineQuery =
    view === "timeline"
      ? query
      : lastTimeline.current?.name === name
        ? lastTimeline.current.query
        : undefined;

  return (
    <header className="market-head">
      <div className="container">
        {/* Home restores its own scroll position, so this lands back where the visitor left the list. */}
        <a className="market-back label" href={href.home()}>
          <span aria-hidden>←</span> All markets
        </a>
        {info ? (
          <>
            <h1 className="market-title">{smartQuotes(info.title)}</h1>
            <div className="market-meta meta-line label">
              <ResolvedChip outcome={info.correctOutcome} />
              <span className="tabular" title={spanTitle(info.start, info.end)}>
                {fmtSpan(info.start, info.end)} ET
              </span>
              <span title="Every position in the market, whales and crowd">
                <b className="tabular">{fmtInt(info.positions)}</b> positions
              </span>
              <a
                href={polymarketMarket(info.slug)}
                target="_blank"
                rel="noopener noreferrer"
              >
                Polymarket ↗
                <span className="visually-hidden"> (opens in a new tab)</span>
              </a>
            </div>
          </>
        ) : (
          <div className="market-head-sk" aria-hidden>
            <span className="msk msk-title" />
            <span className="msk msk-meta" />
          </div>
        )}

        <div className="market-toolbar">
          <ViewTabs
            name={name}
            view={view}
            flagged={info?.flagged}
            score={info?.score}
            timelineQuery={timelineQuery}
          />
        </div>
      </div>
    </header>
  );
}

/* ── Page ───────────────────────────────────────────────────────────────── */

export function MarketPage({
  name,
  view,
  index,
}: {
  name: string;
  view: View;
  index: Async<MarketIndex>;
}) {
  const entry = index.data?.markets.find((m) => m.name === name);
  // A newer version of the page (the index, read again while the page is open, names it: the scores published)
  // loads in the old one's place; the old one stays on screen meanwhile.
  const version = (entry as { v?: string } | undefined)?.v ?? "";
  const market = useAsync(() => fetchMarket(name), `${name}@${version}`);
  if (market.status === "ready") resolved.set(name, market.data);
  const data = resolved.get(name);

  // Keep the last market on screen (dimmed) while the next one loads: no layout jump.
  const [shown, setShown] = useState<MarketData | null>(data ?? null);
  if (data && data !== shown) setShown(data);
  const display = data ?? shown;
  const stale = !data && display != null;

  // The Insider score tab exists only for a page that carries the rubric: an
  // old link to it on any other market opens Flagged traders instead.
  const noScore = view === "score" && !!data && !hasSpectrum(data.traders);
  useEffect(() => {
    if (noScore) replaceHash(href.market(name, "traders"));
  }, [noScore, name]);

  // the live index decides (fetchMarket): the copy kept in this browser may predate a newly added market
  const unknown = market.status === "error" && market.error instanceof MarketNotFound;
  if (unknown) {
    return (
      <NotFound title="Market not found">
        There’s no market called <code>{name}</code> here. Pick one of the
        analyzed markets from the home page.
      </NotFound>
    );
  }

  // The tabs follow the loaded page once it is here (it decides whether the Insider score tab shows).
  const base = entry ? fromEntry(entry) : data ? fromData(data) : null;
  const info = base && entry && data ? { ...base, score: fromData(data).score } : base;
  const loadingLabel = `Loading ${info ? shortTitle(info) : "market"}…`;

  let body: ReactNode;
  if (market.status === "error" && !data)
    body = <ErrorNote error={market.error} />;
  else if (display)
    body = (
      <div
        className={`market-view${stale ? " is-stale" : ""}`}
        aria-busy={stale || undefined}
        inert={stale || undefined}
      >
        {view === "score" && hasSpectrum(display.traders) ? (
          <ScoreView key={display.name} market={display} />
        ) : view === "traders" || view === "score" ? (
          <TradersView key={display.name} market={display} />
        ) : (
          <TimelineView key={display.name} market={display} />
        )}
      </div>
    );
  else body = <Loading label={loadingLabel} />;

  return (
    <div className="market-page">
      <MarketHeader name={name} view={view} info={info} />
      <div className="container market-body" id={PANEL_ID} role="tabpanel" aria-labelledby={tabId(view)}>
        {stale && (
          <div className="stale-note" role="status">
            <span className="stale-pill">
              <span className="spinner" aria-hidden />
              {loadingLabel}
            </span>
          </div>
        )}
        {body}
      </div>
    </div>
  );
}
