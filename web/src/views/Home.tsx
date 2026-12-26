import { useCallback, useEffect, useMemo, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import { Button, Link, SkeletonBox } from "@primer/react";
import { ArrowDownIcon, ArrowRightIcon } from "@primer/octicons-react";
import type { MarketIndex, MarketIndexEntry } from "../types";
import type { Async } from "../lib/data";
import { fmtDate, fmtDay, fmtDayYY, fmtInt, fmtPct, fmtT, fmtUSDCompact, plural, smartQuotes, toDate } from "../lib/format";
import { href, setQuery, useQuery } from "../lib/router";
import { announce } from "../lib/announce";
import { prefersReducedMotion } from "../lib/useSize";
import { ErrorNote, Legend, Segmented, Switch, Toolbar, ToolbarGroup, type LegendItem } from "../components/ui";
import { MiniTimeline } from "./home/MiniTimeline";
import { FlagMix } from "./home/FlagMix";
import { Pipeline } from "./home/Pipeline";
import { useReveal } from "./home/useReveal";
import { useFlip } from "./home/useFlip";
import {
  DEFAULT_VIEW,
  RESOLVED_OPTIONS,
  SORT_OPTIONS,
  filterMarkets,
  isDefaultView,
  readSavedView,
  saveView,
  sortMarkets,
  viewFrom,
  viewQuery,
  type HomeView,
  type MarketFilters,
  type ResolvedFilter,
  type SortKey,
} from "./home/ranking";
import "../components/shell.css";
import "./home.css";
import "./home/preview.css";

/* ── Shared market helpers (also used by MarketPage) ── */

const SHORT_TITLES: Record<string, string> = {
  usiran: "US strikes Iran",
  superbowl: "Super Bowl halftime opener",
  tarrif: "Supreme Court tariff ruling",
  fired: "Kristi Noem out",
  maduro: "Maduro out",
  openai: "OpenAI browser",
  oscars: "Oscars Best Actor",
};

/** Compact market name (loading labels); falls back to the full title. */
/** "Will Saudi Arabia take military action against Yemen on October 18?" → "Saudi Arabia take military action…" */
function compactTitle(title: string): string {
  let t = title.trim().replace(/^will\s+/i, "").replace(/\?$/, "");
  t = t.replace(/\s+(on|by|before|in|at)\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(,\s*\d{4})?$/i, "");
  t = t.replace(/\s+(by|before|in)\s+(the\s+end\s+of\s+)?\d{4}$/i, "");
  if (t.length <= 34) return t;
  const cut = t.slice(0, 34);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), 20)).replace(/[\s,;:–-]+$/, "")}…`;
}

export const shortTitle = (m: { name: string; title: string }) => SHORT_TITLES[m.name] ?? compactTitle(m.title);

/**
 * "Jan 19 – Feb 28, 2026" (year once when both ends share it). Across years:
 * "Sep 27, 2025 – Mar 16, 2026", or "Sep 27 ’25 – Mar 16 ’26" when `compact`
 * (cards, where the range shares a row with the Resolved mark).
 */
export function fmtSpan(start: number, end: number, { compact = false }: { compact?: boolean } = {}) {
  const a = toDate(start);
  const b = toDate(end);
  if (a.getUTCFullYear() === b.getUTCFullYear()) return `${fmtDay(a)} – ${fmtDate(b)}`;
  return compact ? `${fmtDayYY(a)} – ${fmtDayYY(b)}` : `${fmtDate(a)} – ${fmtDate(b)}`;
}

export const spanTitle = (start: number, end: number) => `First trade ${fmtT(start)} · last trade ${fmtT(end)}`;

/** "● Resolved · Yes": a key dot (teal Yes / red No, shell.css) and label text. No box. */
export function ResolvedChip({ outcome }: { outcome: string | null }) {
  if (!outcome) return null;
  return (
    <span className="resolved" data-outcome={outcome.toLowerCase()} title={`This market resolved ${outcome}`}>
      <span className="key-dot" aria-hidden />
      Resolved · <b>{outcome}</b>
    </span>
  );
}

/* ── Hero: copy on the left, the pipeline panel on the right ───────────── */

/** Scrolls to the Markets section and parks focus on its title. */
function exploreMarkets() {
  const section = document.getElementById("markets");
  if (!section) return;
  section.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  document.getElementById("markets-title")?.focus({ preventScroll: true });
}

/** The dataset figures live in the pipeline panel beside the copy, not here too. */
function Hero({ markets, loading }: { markets?: MarketIndexEntry[]; loading?: boolean }) {
  return (
    <section className="hero" aria-labelledby="hero-title">
      <div className="container hero-grid">
        <div className="hero-copy">
          <p className="hero-kicker">Insider trading and whale winnings</p>
          <h1 id="hero-title" className="hero-title">
            Rigged Outcomes
          </h1>
          <p className="hero-lede lede">
            Who really wins on prediction markets: the few who knew first, and the few who bet big.
          </p>
          <Button variant="primary" size="large" className="hero-cta" trailingVisual={ArrowDownIcon} onClick={exploreMarkets}>
            Explore markets
          </Button>
        </div>
        <Pipeline markets={markets} loading={loading} />
      </div>
    </section>
  );
}

/* ── Market cards ───────────────────────────────────────────────────────── */

function Figure({ label, value, keyColor }: { label: string; value: ReactNode; keyColor?: string }) {
  return (
    <div className="mc-fig">
      <dt className="label">
        {keyColor && <span className="key-dot" style={{ "--key": keyColor } as CSSProperties} aria-hidden />}
        {label}
      </dt>
      <dd className="tabular">{value}</dd>
    </div>
  );
}

/** A plain left click names the title for the view transition, so it glides into the market page's h1. */
function glideTitle(e: MouseEvent<HTMLAnchorElement>) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.currentTarget.style.viewTransitionName = "ro-title";
}

/**
 * The whole card links to the timeline through the title link's stretched ::after; the Flagged-traders link sits
 * above that overlay as its own link (never an <a> inside an <a>). "Timeline" is the title's destination, so it is
 * a visual affordance only.
 */
function MarketCard({
  m,
  i,
  intro,
  itemRef,
}: {
  m: MarketIndexEntry;
  i: number;
  intro: boolean;
  itemRef: (el: HTMLLIElement | null) => void;
}) {
  const [ref, phase] = useReveal<HTMLElement>(intro);
  const title = smartQuotes(m.title);
  return (
    <li ref={itemRef} className="mc-item">
      <article ref={ref} className={intro ? "card market-card ro-enter" : "card market-card"} style={{ "--ro-i": i } as CSSProperties} data-phase={phase} aria-labelledby={`mc-${m.name}-title`}>
        <div className="mc-top label">
          <ResolvedChip outcome={m.correctOutcome} />
          <span className="mc-dates tabular" title={spanTitle(m.start, m.end)}>
            {fmtSpan(m.start, m.end, { compact: true })}
          </span>
        </div>
        <h3 className="mc-title" id={`mc-${m.name}-title`}>
          <a className="mc-link" href={href.market(m.name)} title={title} onClick={glideTitle}>
            {title}
          </a>
        </h3>
        <MiniTimeline m={m} />
        <FlagMix mix={m.preview.flagMix} />
        <dl className="mc-figs">
          <Figure label="Volume" value={fmtUSDCompact(m.totalVolume)} />
          {/* The Traders tab's whale set: Flagged accounts and Flagged capital are computed over it. */}
          <Figure label="Whales" value={fmtInt(m.traderWhales ?? m.whaleCount)} keyColor="var(--c-whale)" />
          <Figure label="Flagged accounts" value={fmtInt(m.flaggedAccounts)} keyColor="var(--c-critical)" />
          {/* Same metric, label and key as the Traders tab's "Flagged capital" (export: flaggedWhaleCapitalPct). */}
          <Figure label="Flagged capital" value={fmtPct(m.pctSuspicious)} keyColor="var(--c-critical)" />
        </dl>
        <div className="mc-foot">
          <span className="mc-act" aria-hidden>
            Timeline
            <ArrowRightIcon size={16} />
          </span>
          <Link className="mc-act mc-act-alt" href={href.market(m.name, "traders")}>
            Flagged traders<span className="visually-hidden">: {shortTitle(m)}</span>
            <ArrowRightIcon size={16} />
          </Link>
        </div>
      </article>
    </li>
  );
}

/** The one key for every card preview (marks only; the series palette). */
const PREVIEW_KEY: LegendItem[] = [
  { key: "whale", label: "Whale bet", color: "var(--c-whale)", shape: "dot" },
  { key: "hi", label: "Highlighted user", color: "var(--c-highlight)", shape: "dot" },
  { key: "odds", label: "Odds", color: "var(--c-odds)", shape: "line" },
  { key: "crowd", label: "Crowd volume", color: "var(--c-crowd)", shape: "rect" },
  { key: "event", label: "Event", color: "var(--c-event)", shape: "dash" },
];

/** A skeleton bar in a box that already holds the line's final height, so nothing shifts when the bar shows. */
function Bone({ line, width = "100%", height = "100%" }: { line: string; width?: string; height?: string }) {
  return (
    <div className={`mc-bone mc-bone-${line}`}>
      <SkeletonBox delay="short" width={width} height={height} />
    </div>
  );
}

/** The card's anatomy at the card's heights. */
function SkeletonCard() {
  return (
    <li className="mc-item" aria-hidden>
      <div className="card market-card is-skeleton">
        <Bone line="label" width="160px" height="12px" />
        <Bone line="title" width="80%" height="16px" />
        <Bone line="preview" />
        <div className="fm">
          <Bone line="label" width="136px" height="12px" />
          <Bone line="bar" />
          <Bone line="legend" width="60%" height="12px" />
        </div>
        <div className="mc-figs">
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="mc-fig">
              <Bone line="label" width="64px" height="12px" />
              <Bone line="value" width="56px" height="20px" />
            </div>
          ))}
        </div>
        <div className="mc-foot">
          <Bone line="act" width="200px" height="14px" />
        </div>
      </div>
    </li>
  );
}

/** The card entrance plays once per visit, not on every return to home. */
let introPlayed = false;

export function Home({ index }: { index: Async<MarketIndex> }) {
  const markets = index.data?.markets;
  const [intro, setIntro] = useState(() => !introPlayed);
  useEffect(() => {
    if (markets) introPlayed = true;
  }, [markets]);

  const query = useQuery();
  // Read as home mounts, so a saved sort is the first order drawn.
  const [saved, setSaved] = useState(readSavedView);
  const { sort, resolved, flagged } = viewFrom(query, saved);
  const filters = useMemo<MarketFilters>(() => ({ resolved, flagged }), [resolved, flagged]);
  const active = !isDefaultView(sort, filters);
  // The address carries a sort or filter itself (a shared link, or Back to a changed view).
  const linked = query.sort != null || query.resolved != null || query.flagged != null;
  const ordered = useMemo(
    () => (markets ? sortMarkets(filterMarkets(markets, filters), sort) : null),
    [markets, sort, filters],
  );
  const orderKey = ordered ? ordered.map((m) => m.name).join("|") : "";
  const { register, snapshot } = useFlip(orderKey);

  // Every change shows the whole view: saved as the visitor's choice (the default view forgets it) and written to the address.
  // The new list is under the controls, so a screen reader is told how many markets it holds and in what order.
  const show = useCallback(
    (next: HomeView) => {
      snapshot();
      // A moved card would replay its entrance, and a card filtered back in arrives through useFlip's fade instead.
      setIntro(false);
      setSaved(saveView(next));
      setQuery(viewQuery(next));
      if (!markets) return;
      const n = filterMarkets(markets, next).length;
      const by = SORT_OPTIONS.find((o) => o.value === next.sort)?.label ?? "";
      announce(`${plural(n, "market")} shown, sorted by ${by}`);
    },
    [snapshot, markets],
  );
  const changeSort = useCallback(
    (s: SortKey) => {
      if (s !== sort) show({ sort: s, ...filters });
    },
    [sort, filters, show],
  );
  const changeResolved = useCallback((r: ResolvedFilter) => show({ sort, ...filters, resolved: r }), [sort, filters, show]);
  const changeFlagged = useCallback((v: boolean) => show({ sort, ...filters, flagged: v }), [sort, filters, show]);
  const clearTools = useCallback(() => show(DEFAULT_VIEW), [show]);

  const count =
    markets && ordered
      ? ordered.length === markets.length
        ? plural(markets.length, "market")
        : `${fmtInt(ordered.length)} of ${plural(markets.length, "market")}`
      : null;

  return (
    <div className="home">
      <Hero markets={markets} loading={index.status === "loading"} />
      <section
        id="markets"
        className="container markets"
        aria-labelledby="markets-title"
        aria-busy={index.status === "loading"}
      >
        <div className="section-head markets-head">
          <div className="markets-title-row">
            <h2 id="markets-title" className="section-title" tabIndex={-1}>
              Markets
            </h2>
            {count && <p className="markets-count tabular">{count}</p>}
          </div>
          <p className="markets-sub">Pick a market to see when the big winning bets landed and which accounts were flagged.</p>
          <Toolbar
            label="Sort & filter"
            active={active}
            defaultOpen={linked}
            onClear={clearTools}
            aria-label="Sort and filter markets"
          >
            <ToolbarGroup label="Sort">
              <Segmented value={sort} options={SORT_OPTIONS} onChange={changeSort} label="Sort markets by" narrow="dropdown" />
            </ToolbarGroup>
            <ToolbarGroup label="Resolved">
              <Segmented value={filters.resolved} options={RESOLVED_OPTIONS} onChange={changeResolved} label="Resolved outcome" />
            </ToolbarGroup>
            <ToolbarGroup>
              <Switch checked={filters.flagged} onChange={changeFlagged} label="Flagged only" />
            </ToolbarGroup>
          </Toolbar>
        </div>
        {index.status === "error" ? (
          <ErrorNote error={index.error}>
            <Button
              onClick={() => {
                // Retry unmounts this button; park focus on the section title so it isn't lost.
                document.getElementById("markets-title")?.focus();
                index.retry();
              }}
            >
              Retry
            </Button>
          </ErrorNote>
        ) : (
          <>
            <div className="preview-key" role="group" aria-label="How to read a preview">
              <Legend items={PREVIEW_KEY} />
            </div>
            <ul className="market-grid">
            {!ordered && (
              <li className="visually-hidden" role="status">
                Loading markets…
              </li>
            )}
            {ordered
              ? ordered.map((m, i) => <MarketCard key={m.name} m={m} i={i} intro={intro} itemRef={register(m.name)} />)
              : Array.from({ length: 6 }, (_, i) => <SkeletonCard key={i} />)}
            </ul>
          </>
        )}
      </section>
    </div>
  );
}
