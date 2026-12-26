import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, IconButton, Link, SkeletonBox, UnderlineNav } from "@primer/react";
import { ArrowLeftIcon, CheckIcon, LinkExternalIcon, LinkIcon } from "@primer/octicons-react";
import type { MarketData, MarketIndex, MarketIndexEntry } from "../types";
import { announce } from "../lib/announce";
import { loadIndex, loadMarket, useAsync, type Async } from "../lib/data";
import { duration } from "../lib/motion";
import { trackLoad } from "../lib/progress";
import { fmtDay, fmtInt, fmtSpan, polymarketMarket, smartQuotes, spanTitle, toDate } from "../lib/format";
import { href, onTabChange, replaceHash, useQuery, type MarketView, type Query } from "../lib/router";
import { ErrorNote, ResolvedChip, Underline } from "../components/ui";
import { useMedia } from "./timeline/hooks";
import { TimelineView } from "./timeline/TimelineView";
import { flushQuery } from "./timeline/urlState";
import { TradersView } from "./traders/TradersView";
import { ScoreView } from "./traders/ScoreView";
import { hasSpectrum } from "./traders/spectrum";
import { travel } from "./travel";
import { NotFound } from "./NotFound";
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
  flagged: number | null;
  /** The Insider score tab's label: present when the market's page carries the rubric. */
  score: string | null;
}

const fromEntry = (e: MarketIndexEntry): HeaderInfo => ({
  name: e.name,
  title: e.title,
  slug: e.slug,
  correctOutcome: e.correctOutcome,
  start: e.start,
  end: e.end,
  flagged: e.flaggedAccounts,
  score: e.spectrum && e.spectrum.bands.length > 0 ? e.spectrum.name : null,
});

const fromData = (d: MarketData): HeaderInfo => ({
  name: d.name,
  title: d.title,
  slug: d.slug,
  correctOutcome: d.correctOutcome,
  start: d.timeline.span.start,
  end: d.timeline.span.end,
  flagged: d.traders?.flaggedAccounts ?? null,
  score: hasSpectrum(d.traders) ? d.traders.rubric.name : null,
});

/* ── The one line over the title: the way back and the facts, then two links ── */

/** Copies the page's address, which carries the whole view, and says so for --ro-duration-confirm. */
function CopyLink({ wide }: { wide: boolean }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const copy = async () => {
    flushQuery();
    const url = window.location.href;
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(url);
      else {
        // a page not served over https has no clipboard of its own
        const field = document.createElement("textarea");
        field.value = url;
        field.setAttribute("readonly", "");
        field.style.position = "fixed";
        field.style.opacity = "0";
        document.body.appendChild(field);
        field.select();
        document.execCommand("copy");
        field.remove();
      }
      setCopied(true);
      announce("Link copied");
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), duration("--ro-duration-confirm"));
    } catch {
      setCopied(false);
    }
  };

  const icon = copied ? <CheckIcon className="ro-result" /> : <LinkIcon />;
  return wide ? (
    <Button size="small" className="ro-btn" leadingVisual={icon} onClick={copy}>
      {copied ? "Copied" : "Copy link"}
    </Button>
  ) : (
    <IconButton size="small" className="ro-btn" icon={icon} aria-label="Copy link" onClick={copy} />
  );
}

function Facts({ info, wide }: { info: HeaderInfo | null; wide: boolean }) {
  const narrow = useMedia("(max-width: 389.98px)");
  // on a phone the words of the links are for screen readers alone
  const words = wide ? undefined : "visually-hidden";
  return (
    <div className="market-facts">
      {/* Home restores its own scroll position, so this lands back where the visitor left the list. */}
      <Link muted href={href.home()}>
        <ArrowLeftIcon size={16} />
        <span className={words}>All markets</span>
      </Link>
      {info && (
        <>
          <ResolvedChip outcome={info.correctOutcome} />
          <span className="tabular" title={spanTitle(info.start, info.end)}>
            {narrow ? `${fmtDay(toDate(info.start))} – ${fmtDay(toDate(info.end))}` : fmtSpan(info.start, info.end, { compact: !wide })}
            <span className={words}> ET</span>
          </span>
          <span className="market-links">
            <CopyLink wide={wide} />
            <Link href={polymarketMarket(info.slug)} target="_blank" rel="noopener noreferrer">
              <span className={words}>Polymarket</span>
              <LinkExternalIcon size={16} />
              <span className="visually-hidden"> (opens in a new tab)</span>
            </Link>
          </span>
        </>
      )}
    </div>
  );
}

/* ── View tabs ──────────────────────────────────────────────────────────── */

function ViewTabs({
  name,
  view,
  flagged,
  score,
  wide,
  timelineQuery,
}: {
  name: string;
  view: View;
  flagged: number | null | undefined;
  score: string | null | undefined;
  wide: boolean;
  /** The timeline's last URL state, so the Timeline tab brings back its zoom, pin and paused replay. */
  timelineQuery: Query | undefined;
}) {
  const current = (v: View) => (view === v ? "page" : undefined);
  return (
    <div className="market-tabbar">
      <UnderlineNav aria-label="Market views" variant="flush" className="market-tabs">
        <UnderlineNav.Item href={href.market(name, "timeline", timelineQuery)} aria-current={current("timeline")}>
          Timeline
        </UnderlineNav.Item>
        <UnderlineNav.Item
          href={href.market(name, "traders")}
          aria-current={current("traders")}
          counter={wide && flagged != null ? fmtInt(flagged) : undefined}
          className={flagged ? "market-tab-flagged" : undefined}
        >
          Flagged traders
        </UnderlineNav.Item>
        {score && (
          <UnderlineNav.Item href={href.market(name, "score")} aria-current={current("score")}>
            {score}
          </UnderlineNav.Item>
        )}
      </UnderlineNav>
      <Underline />
    </div>
  );
}

/* ── Header ─────────────────────────────────────────────────────────────── */

function MarketHeader({
  name,
  view,
  info,
  failed,
}: {
  name: string;
  view: View;
  info: HeaderInfo | null;
  /** The load failed with no header to show: the skeleton goes, the Banner below says what happened. */
  failed: boolean;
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
  const wide = useMedia("(min-width: 768px)");

  return (
    <header className="market-head">
      <div className="container">
        <Facts info={info} wide={wide} />
        {info ? (
          <h1 className="market-title">{smartQuotes(info.title)}</h1>
        ) : (
          !failed && (
            <div className="market-sk-title" aria-hidden>
              <SkeletonBox delay="short" height="100%" width="min(36rem, 85%)" />
            </div>
          )
        )}
        <ViewTabs name={name} view={view} flagged={info?.flagged} score={info?.score} wide={wide} timelineQuery={timelineQuery} />
      </div>
    </header>
  );
}

/* ── Body skeletons, one per tab, at the final heights ─────────────────── */

/** One grey block, as high as what lands in its place (market.css, by name). */
function Block({ is, w }: { is: string; w?: string }) {
  return (
    <div className={`market-sk-${is}`} style={{ width: w }}>
      <SkeletonBox delay="short" height="100%" />
    </div>
  );
}

function BodySkeleton({ view }: { view: View }) {
  if (view === "timeline")
    return (
      <div className="market-sk is-timeline" aria-hidden>
        <Block is="bar" w="min(40rem, 100%)" />
        <div>
          <Block is="timeline" />
          <Block is="row" />
        </div>
        <div className="market-sk-figures">
          {[1, 5, 3].map((rows) => (
            <div key={rows}>
              <Block is="line" w="60%" />
              {Array.from({ length: rows }, (_, i) => (
                <Block key={i} is="line" />
              ))}
            </div>
          ))}
        </div>
      </div>
    );
  return (
    <div className={view === "score" ? "market-sk is-score" : "market-sk"} aria-hidden>
      <Block is="finding" w="min(44rem, 100%)" />
      <Block is="key" />
      {view === "score" && <Block is="strip" />}
      <div className="market-sk-cards">
        {[0, 1].map((i) => (
          <div key={i} className="card market-sk-card">
            <Block is="bar" w="min(14rem, 60%)" />
            <Block is="traders" />
          </div>
        ))}
      </div>
    </div>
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
  // The top bar runs only while nothing of this market is on screen; a version refresh keeps the old page up.
  const market = useAsync(
    () => (resolved.has(name) ? fetchMarket(name) : trackLoad(fetchMarket(name))),
    `${name}@${version}`,
  );

  // A market already seen this session renders at once; one that loads fades up when it lands.
  const [arrival, setArrival] = useState({ name, cached: resolved.has(name) });
  if (arrival.name !== name) setArrival({ name, cached: resolved.has(name) });

  if (market.status === "ready") resolved.set(name, market.data);
  const data = resolved.get(name);

  // Keep the last market on screen (dimmed, inert) while the next one loads: no layout jump.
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

  const stage = useRef<HTMLDivElement>(null);
  useEffect(() => onTabChange((change) => (stage.current ? travel(stage.current, change) : change())), []);

  // the live index decides (fetchMarket): the copy kept in this browser may predate a newly added market
  if (market.status === "error" && market.error instanceof MarketNotFound) {
    return (
      <NotFound title="Market not found">
        There’s no market called <code>{name}</code>.
      </NotFound>
    );
  }

  // The tabs follow the loaded page once it is here (it decides whether the Insider score tab shows).
  const base = entry ? fromEntry(entry) : data ? fromData(data) : null;
  const info = base && entry && data ? { ...base, score: fromData(data).score } : base;
  const failed = market.status === "error" && !data;

  let body: ReactNode;
  if (failed)
    body = (
      <ErrorNote error={market.error} title="Couldn’t load this market.">
        <Button
          onClick={() => {
            // Retry unmounts this button; park focus on main so it isn't lost to <body>.
            document.getElementById("main")?.focus({ preventScroll: true });
            market.retry();
          }}
        >
          Retry
        </Button>
      </ErrorNote>
    );
  else if (display)
    body = (
      <div
        key={display.name}
        className={`market-view${stale ? " ro-stale" : ""}${arrival.cached || display.name !== name ? "" : " ro-enter"}`}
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
  else body = <BodySkeleton view={view} />;

  return (
    <div className="market-page">
      <MarketHeader name={name} view={view} info={info} failed={failed} />
      <div className="container market-body">
        <div ref={stage} className="market-stage">
          {body}
        </div>
      </div>
    </div>
  );
}
