import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { flushSync } from "react-dom";
import { Button } from "@primer/react";
import type { MarketIndex, Topic } from "../types";
import type { Async } from "../lib/data";
import { announce } from "../lib/announce";
import { readKey, writeKey } from "../lib/api";
import { fmtInt, plural } from "../lib/format";
import { setQuery, useQuery } from "../lib/router";
import { prefersReducedMotion } from "../lib/useSize";
import { ErrorNote, Key, useLitCard, type KeyItem } from "../components/ui";
import { RingMark, WhoIcon } from "../components/who";
import { Hero } from "./home/Hero";
import { MarketCard, SkeletonCard } from "./home/MarketCard";
import { SortFilter } from "./home/SortFilter";
import { Topics } from "./home/Topics";
import { useFlipList } from "./home/useFlip";
import {
  DEFAULT_VIEW,
  SORT_OPTIONS,
  TOPICS,
  filterMarkets,
  inTopic,
  parseTopic,
  readSavedView,
  saveView,
  sortMarkets,
  viewFrom,
  viewQuery,
  type HomeView,
} from "./home/ranking";
import type { Series } from "./home/reading";
import "../components/shell.css";
import "./home.css";
import "./home/preview.css";

/** The cards' legend and its control. Highlighted users comes and goes with its markets, so it stands last. */
const KEYS: (KeyItem & { id: Series })[] = [
  { id: "whale", label: "Whale bets", mark: <WhoIcon who="whale" size={20} />, color: "var(--c-whale)" },
  {
    id: "odds",
    label: "Odds",
    mark: (
      <svg viewBox="0 0 32 20" aria-hidden>
        <path className="mt-odds" d="M1 13C4 13 4 9.500 7 9.500S10.500 14.500 14 14.500S18 11 20.500 11S23 3 26 3H31" />
      </svg>
    ),
    color: "var(--c-odds)",
  },
  { id: "crowd", label: "Crowd", mark: <WhoIcon who="person" size={20} />, color: "var(--c-crowd)" },
  { id: "hi", label: "Highlighted", rest: " users", mark: <RingMark size={20} />, color: "var(--fgColor-default)" },
];

/** Where this browser keeps the series a visitor hid. */
const HIDDEN_KEY = "ro-home-series";
const NONE: ReadonlySet<string> = new Set();

/** How many cards All shows before its Show all button. */
const FIRST = 8;

/** Show all was pressed in this visit: coming back from a market finds the list, and the scroll position, as they were. */
let allShown = false;

const focusTitle = () => document.getElementById("markets-title")?.focus({ preventScroll: true });

const toTabs = () =>
  document.getElementById("markets")?.scrollIntoView({ behavior: prefersReducedMotion() ? "instant" : "smooth", block: "start" });

export function Home({ index }: { index: Async<MarketIndex> }) {
  const markets = index.data?.markets;
  const failed = index.status === "error";

  const query = useQuery();
  // Read as home mounts, so a saved sort is the first order drawn.
  const [saved, setSaved] = useState(readSavedView);
  const view = viewFrom(query, saved);
  const { sort, resolved, flagged } = view;
  const hasTopics = markets?.some((m) => m.topic) ?? false;
  const topic = hasTopics ? parseTopic(query.topic) : null;
  const [all, setAll] = useState(allShown);

  const found = useMemo(
    () => sortMarkets(filterMarkets(markets ?? [], { resolved, flagged }), sort),
    [markets, sort, resolved, flagged],
  );
  const list = inTopic(found, topic);
  const ends = !topic && list.length > FIRST;
  const { shown, settled, register } = useFlipList({
    keys: (ends && !all ? list.slice(0, FIRST) : list).map((m) => m.name),
    /** How many Show all shows; 0: no button. */
    total: ends ? list.length : 0,
  });
  const cards = shown.keys.flatMap((name) => markets?.find((m) => m.name === name) ?? []);

  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set(readKey(HIDDEN_KEY)?.split(" ")));
  const [spot, setSpot] = useState<string | null>(null);
  const keys = KEYS.filter((k) => k.id !== "hi" || cards.some((m) => m.preview.whales.some((w) => w.hi)));
  // Highlighted users can go while it is the only series on: then all show, since an empty chart says nothing.
  const off = keys.every((k) => hidden.has(k.id)) ? NONE : hidden;
  const lit = keys.find((k) => k.id === spot && !off.has(k.id))?.id ?? null;
  const toggle = (id: string) => {
    const next = new Set(off);
    if (!next.delete(id)) next.add(id);
    setHidden(next);
    writeKey(HIDDEN_KEY, [...next].join(" ") || null);
  };

  const hover = useLitCard();
  // the cards moved under a resting pointer
  useEffect(() => hover.list.onPointerLeave(), [shown]); // eslint-disable-line react-hooks/exhaustive-deps

  /** What `v` leaves of a topic: "22 markets", "13 of 22 markets", "3 of 5 Tech markets". */
  const count = (v: HomeView, t: Topic | null) => {
    if (!markets) return "";
    const of = inTopic(markets, t);
    const n = filterMarkets(of, v).length;
    const noun = t ? `${TOPICS.find((o) => o.id === t)!.label} market` : "market";
    return n === of.length ? plural(n, noun) : `${fmtInt(n)} of ${plural(of.length, noun)}`;
  };
  // The new list is under the controls, so a screen reader is told how many markets it holds and in what order.
  const say = (v: HomeView, t: Topic | null) => {
    if (markets) announce(`${count(v, t)}, sorted by ${SORT_OPTIONS.find((o) => o.value === v.sort)!.label}`);
  };

  // Every change shows the whole view: saved as the visitor's choice (the default view forgets it) and written to the address.
  const show = (v: HomeView) => {
    setSaved(saveView(v));
    setQuery(viewQuery(v));
    say(v, topic);
  };
  const pick = (t: Topic | null) => {
    setQuery({ topic: t }, { push: true });
    say(view, t);
  };
  const opened = useRef<Topic | null>(null);
  const openFromCard = (t: Topic) => {
    if (t === topic) toTabs();
    else pick((opened.current = t));
    focusTitle();
  };
  // The tabs come back into view once the topic's list is in: a page that gets shorter stops a scroll on its way.
  useEffect(() => {
    if (!settled || !opened.current || opened.current !== topic) return;
    opened.current = null;
    toTabs();
  });

  const toggleAll = (e: MouseEvent<HTMLElement>) => {
    const byKey = e.currentTarget.matches(":focus-visible");
    allShown = !all;
    flushSync(() => setAll(allShown));
    // Tab goes on from the first card that came, not from the button under the last.
    if (allShown && byKey) document.querySelectorAll<HTMLElement>("a.mc-link")[FIRST]?.focus({ preventScroll: true });
    // After a press, Space reads on instead of pressing the button again far below.
    else if (allShown) e.currentTarget.blur();
  };

  return (
    <div className="home">
      <Hero />
      <section id="markets" className="container markets" aria-labelledby="markets-title" aria-busy={index.status === "loading"}>
        <div className="mk-row">
          <h2 id="markets-title" className="section-title" tabIndex={-1}>
            Markets
          </h2>
          {!failed && (
            <>
              {hasTopics ? (
                <Topics topic={topic} markets={found} onPick={pick} />
              ) : (
                <p className="mk-topics tabular">{count(view, null)}</p>
              )}
              <SortFilter
                view={view}
                count={count(view, topic)}
                onChange={(v) => show({ ...view, ...v })}
                onClear={() => show(DEFAULT_VIEW)}
              />
            </>
          )}
        </div>
        {failed ? (
          <ErrorNote error={index.error}>
            <Button
              onClick={() => {
                // Retry unmounts this button; park focus on the section title so it isn't lost.
                focusTitle();
                index.retry();
              }}
            >
              Retry
            </Button>
          </ErrorNote>
        ) : (
          <>
            <div className="mk-keys">
              <Key size="large" items={keys} hidden={off} onToggle={toggle} onPoint={setSpot} label="What the charts show" />
            </div>
            <ul className="market-grid" data-spot={lit ?? undefined} data-hide={[...off].join(" ") || undefined} {...hover.list}>
              {!markets && (
                <li className="visually-hidden" role="status">
                  Loading markets…
                </li>
              )}
              {markets
                ? cards.map((m) => (
                    <MarketCard
                      key={m.name}
                      m={m}
                      hover={hover.card(m.name)}
                      spot={lit}
                      hidden={off}
                      onTopic={openFromCard}
                      itemRef={register(m.name)}
                    />
                  ))
                : Array.from({ length: FIRST }, (_, i) => <SkeletonCard key={i} />)}
            </ul>
            {markets && !cards.length && (
              <p className="mk-none">
                No market matches.
                {found.length < markets.length && (
                  <Button
                    size="small"
                    className="ro-btn"
                    onClick={() => {
                      focusTitle(); // this button goes with the line
                      show(DEFAULT_VIEW);
                    }}
                  >
                    Clear
                  </Button>
                )}
              </p>
            )}
            {shown.total > 0 && (
              <Button block size="large" className="mk-all ro-btn-key" onClick={toggleAll}>
                {cards.length < shown.total ? `Show all ${plural(shown.total, "market")}` : "Show fewer"}
              </Button>
            )}
          </>
        )}
      </section>
    </div>
  );
}
