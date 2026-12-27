import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { Button, IconButton, Link } from "@primer/react";
import { ChevronDownIcon, ChevronUpIcon, LinkExternalIcon, XIcon } from "@primer/octicons-react";
import { calDate, fmtDayAt, fmtInt, httpsOnly, torontoDay } from "../../lib/format";
import { openSheet, setQuery } from "../../lib/router";
import { duration } from "../../lib/motion";
import { Explainer, useLitCard } from "../../components/ui";

// What the Watchlist page's two sections share: times in words, the cards'
// columns and hover, the cards' "Details" button, the details panel that opens
// under a card's row, the panel's plain list of headlines (folded when long),
// and "How these were picked".
// Every day and time is read on Toronto's clock (lib/format.ts).

export const ms = (iso: string) => Date.parse(iso);

/** Renders its section again once a minute, so a page left open past Toronto's midnight stops saying "today" and "so far". */
export function useMinute() {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => tick((n) => n + 1), 60_000);
    return () => window.clearInterval(timer);
  }, []);
}
export const DAY_MS = 864e5;
/** Calendar days from Toronto's day at `b` to Toronto's day at `a` (ISO stamps in any offset). */
export const daysBetween = (a: string, b: string) =>
  Math.round((calDate(torontoDay(a)).getTime() - calDate(torontoDay(b)).getTime()) / DAY_MS);

/**
 * A report the source dated but did not time: the news pipeline stamps those
 * midnight Pacific exactly (07:00 or 08:00 on the zero offset, 03:00 on
 * Toronto's). Read those as date-only; Toronto's day of the stamp is the
 * report's date. (Until upsets.py saves a "time known" flag, this is the only tell.)
 */
const DATE_ONLY = /(?:T0[78]:00:00(?:\.0+)?(?:Z|\+00:00)|T03:00:00(?:\.0+)?-0[45]:00)$/;
export const dateOnly = (iso: string) => DATE_ONLY.test(iso);

/**
 * Columns in a row of cards: 3, a whole list (the grid's in watchlist.css is the same number), and the most
 * either section shows: a longer list (one published before the cap, or an older copy kept in a browser) shows
 * its first 3.
 */
export const COLS = 3;

/** The cards' hover (useLitCard) in a list that also holds the open card's panel: over the panel no card is pointed at. */
export function useCardHover() {
  const { list, card } = useLitCard();
  const onPointerMove = (e: PointerEvent<HTMLElement>) =>
    (e.target as Element).closest(".wl-panel") ? list.onPointerLeave() : list.onPointerMove(e);
  return { list: { ...list, onPointerMove }, card };
}

/** The id of a card's details panel, from its `?open=` key. */
export const panelId = (key: string) => `wl-panel-${key}`;

/**
 * Open a card's details (`?open=key`) as a history step, so the browser's
 * Back closes them. Going from one open card straight to another swaps that
 * step in place, so Back still closes the details instead of reopening the
 * card before.
 */
export function openPanel(key: string) {
  const at = window.history.state?.roSheet;
  const shown = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("open");
  if (shown && shown !== key) {
    // a card that came open from a link has no step of its own (no `at`), and neither has the next one then
    if (at) window.history.replaceState({ ...window.history.state, roSheet: key }, "");
    setQuery({ open: key });
  } else openSheet(key);
}

/**
 * A card's "Details", which reads "Close" while its panel is open. The card's
 * own click opens it too; this is the one a keyboard reaches. `name` (the
 * card's question) tells a screen reader which market it is.
 */
export function MoreButton({
  id,
  open,
  panel,
  onToggle,
  name,
}: {
  id: string;
  open: boolean;
  panel: string;
  onToggle: () => void;
  name?: string;
}) {
  return (
    <Button
      id={id}
      variant="invisible"
      size="small"
      className="cl-card-more"
      trailingVisual={open ? ChevronUpIcon : ChevronDownIcon}
      aria-expanded={open}
      aria-controls={open ? panel : undefined}
      onClick={(e) => {
        e.stopPropagation();
        onToggle();
      }}
    >
      {open ? "Close" : "Details"}
      {name && <span className="visually-hidden">: {name}</span>}
    </Button>
  );
}

/**
 * "Polymarket" with the external-link icon: the market on Polymarket in a
 * new tab, as the market page links it. On a card's face it never opens the
 * card's details; `name` (the card's question) tells a screen reader which
 * market it is. An address that isn't https (httpsOnly) shows "Polymarket"
 * as plain text instead.
 */
export function PolymarketLink({ href, name, className }: { href: string; name?: string; className?: string }) {
  const url = httpsOnly(href);
  if (!url) return <span className={`cl-ext-plain${className ? ` ${className}` : ""}`}>Polymarket</span>;
  return (
    <Link
      className={`cl-ext${className ? ` ${className}` : ""}`}
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
    >
      Polymarket
      <LinkExternalIcon size={12} />
      <span className="visually-hidden">
        {name ? `: ${name}` : ""} (opens in a new tab)
      </span>
    </Link>
  );
}

/** px kept between the site header (or the screen's bottom) and what opening a panel scrolls to */
const EDGE_GAP = 12;

/**
 * How far to scroll the page when a panel opens: as little as shows the
 * whole panel, but never so far that the card's title goes under the site
 * header, so the card and its panel read together (on a laptop both fit,
 * or at least the card's title and the panel's actions under its story do).
 * When that would leave the actions off screen (a phone, the panel in one
 * column and taller than the screen), at least 60% of the screen goes to
 * the panel instead, its top always on screen.
 */
function scrollFor(panel: HTMLElement, card: Element | null): number {
  const header = document.querySelector(".site-header")?.getBoundingClientRect().bottom ?? 0;
  const box = panel.getBoundingClientRect();
  const foot = panel.querySelector(".wl-panel-foot")?.getBoundingClientRect().bottom ?? box.bottom;
  const title = card?.querySelector(".cl-card-title") ?? card;
  // the most it may scroll: the panel's own top just under the header, and while the card's title is on screen, that title
  const toTop = box.top - header - EDGE_GAP;
  if (toTop < 0) return toTop;
  const toTitle = title ? title.getBoundingClientRect().top - header - EDGE_GAP : -1;
  const cap = toTitle >= 0 ? Math.min(toTitle, toTop) : toTop;
  const by = Math.max(Math.min(box.bottom + EDGE_GAP - window.innerHeight, cap), 0);
  if (foot - by <= window.innerHeight - EDGE_GAP) return by;
  const room = window.innerHeight - header - 2 * EDGE_GAP;
  const least = box.top + Math.min(box.height, 0.6 * room) + EDGE_GAP - window.innerHeight;
  return Math.min(Math.max(by, least), toTop);
}

/** Focus back on the card's Details button, scrolled into view if the closing panel left it off screen. */
function refocus(returnTo: string) {
  const btn = document.getElementById(returnTo);
  if (!btn) return;
  btn.focus({ preventScroll: true });
  const r = btn.getBoundingClientRect();
  const h = document.querySelector(".site-header")?.getBoundingClientRect().bottom ?? 0;
  if (r.top < h || r.bottom > window.innerHeight) btn.scrollIntoView({ block: "center" });
}

/**
 * A card's details, in either section: a box of its own in the page, under
 * the row that holds the card (under the card on a phone), a clear gap
 * above it and nothing joining it to the card. It names its market in its
 * first line, and the card's "Details" reads "Close" meanwhile. The story on
 * the left, the evidence on the right (one column on a phone), the actions
 * under the story.
 *
 * It expands open (.ro-expand); once it has, the page scrolls as little as
 * shows it (scrollFor), and focus is on its first line. The close button,
 * Escape, the card's "Close" or the browser's Back closes it (it opens as a
 * history step: openPanel), and focus goes back to the card's button. A
 * parent that keeps it mounted through useExit passes `closing`, and it
 * collapses before it goes. `?open=` names the one open card, so only one
 * panel is ever open.
 */
export function Panel({
  id,
  question,
  returnTo,
  onClose,
  verdict,
  main,
  side,
  foot,
  closing = false,
}: {
  id: string;
  /** the card's question: the panel's first line, and its name for screen readers */
  question: string;
  /** the id of the card's Details / Close button */
  returnTo: string;
  onClose: () => void;
  /** a closed card's verdict: its colour marks the panel's label, checks and first report */
  verdict?: string;
  main: ReactNode;
  side: ReactNode;
  foot: ReactNode;
  /** useExit's `closing`: the panel is on its way out */
  closing?: boolean;
}) {
  const ref = useRef<HTMLElement>(null);
  const head = useRef<HTMLHeadingElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  // Escape closes it wherever focus is (a click on a card's face or on the
  // panel's text leaves focus on the page); a key something inside already
  // used is left alone, and a closing panel takes no second close
  useEffect(() => {
    if (closing) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      closeRef.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [closing]);

  // the closing panel turns inert, which would drop focus to the page: hand it
  // to the card's button, a frame later so a panel opened in its place takes focus first
  useEffect(() => {
    if (!closing) return;
    const raf = requestAnimationFrame(() => {
      const at = document.activeElement;
      if (!at || at === document.body || ref.current?.contains(at)) refocus(returnTo);
    });
    return () => cancelAnimationFrame(raf);
  }, [closing, returnTo]);

  useEffect(() => {
    const panel = ref.current;
    if (!panel) return;
    head.current?.focus({ preventScroll: true });
    const bring = (smooth: boolean) => {
      const by = scrollFor(panel, document.getElementById(returnTo)?.closest(".cl-card") ?? null);
      if (by !== 0) window.scrollBy({ top: by, behavior: smooth ? "smooth" : "auto" });
    };
    // measured once it has expanded to its full height
    const grown = window.setTimeout(
      () => bring(!window.matchMedia("(prefers-reduced-motion: reduce)").matches),
      duration("--ro-duration-expand"),
    );
    // Opened from a link, the page above it may still be loading (the open
    // list) and push it down: for a moment, while the panel moves, bring it
    // back into view, until the reader scrolls or types
    const docTop = () => panel.getBoundingClientRect().top + window.scrollY;
    let top = docTop();
    const watch = new ResizeObserver(() => {
      const now = docTop();
      if (Math.abs(now - top) < 1) return;
      top = now;
      bring(false);
    });
    watch.observe(panel.closest(".wl-page") ?? document.body);
    const stop = () => watch.disconnect();
    const timer = window.setTimeout(stop, 2000);
    const READER = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
    for (const e of READER) window.addEventListener(e, stop, { passive: true, once: true });
    return () => {
      stop();
      window.clearTimeout(grown);
      window.clearTimeout(timer);
      for (const e of READER) window.removeEventListener(e, stop);
      // once it is gone: focus back to the card's button, unless something
      // else has it (another card's panel, opened in its place)
      requestAnimationFrame(() => {
        const at = document.activeElement;
        if (!at || at === document.body) refocus(returnTo);
      });
    };
  }, [returnTo]);

  return (
    <section
      ref={ref}
      id={id}
      className={closing ? "wl-panel ro-expand is-closing" : "wl-panel ro-expand"}
      aria-labelledby={`${id}-name`}
      data-verdict={verdict}
      inert={closing || undefined}
    >
      <div className="wl-panel-in">
        <div className="wl-panel-top">
          <h3 ref={head} id={`${id}-name`} className="wl-panel-name" tabIndex={-1}>
            <span className="wl-panel-k">Details</span>
            <span className="visually-hidden">: </span> <span className="wl-panel-q" title={question}>{question}</span>
          </h3>
          <IconButton
            icon={XIcon}
            variant="invisible"
            size="small"
            className="wl-panel-x"
            aria-label="Close details"
            onClick={() => closeRef.current()}
          />
        </div>
        <div className="wl-panel-main">{main}</div>
        <div className="wl-panel-side">{side}</div>
        <div className="wl-panel-foot">{foot}</div>
      </div>
    </section>
  );
}

type Story = { title: string; source: string; published: string | null; url: string };

/** a source name longer than this may wrap (on a phone it would push the page wider) */
const NOWRAP = 24;

/** headlines shown while a list is folded; a list at most one longer shows whole */
const PREVIEW = 3;

/**
 * Headlines as a plain list, newest last, each on two lines: the headline,
 * then "Source · Nov 11" (a date-only report by its date alike, never a
 * clock time) and its mark ("First report", "On the card", "Step") in the
 * panel's colour. A long list starts folded to 3: the `pin`ned row (the
 * first report, the card's headline) always, then other marked rows, then
 * the newest; "Show all 12 headlines" opens the rest in place.
 */
export function NewsList<T extends Story>({
  id,
  items,
  mark,
  pin,
}: {
  id: string;
  items: T[];
  mark?: (h: T) => string | null;
  pin?: (h: T) => boolean;
}) {
  const [all, setAll] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const folded = useRef(false);
  const list = [...items].sort((a, b) => (a.published ?? "").localeCompare(b.published ?? ""));
  const fold = list.length > PREVIEW + 1;
  const shown = new Set<number>();
  if (fold && !all) {
    const newest = [...list.keys()].reverse();
    for (const keep of [(h: T) => !!pin?.(h), (h: T) => !!mark?.(h), () => true])
      for (const i of newest) if (shown.size < PREVIEW && keep(list[i])) shown.add(i);
  }
  // "Show fewer" can leave its button above the screen: bring it back
  useEffect(() => {
    if (!folded.current) return;
    folded.current = false;
    const btn = toggle.current;
    const header = document.querySelector(".site-header")?.getBoundingClientRect().bottom ?? 0;
    if (btn && btn.getBoundingClientRect().top < header) btn.scrollIntoView({ block: "center" });
  }, [all]);
  return (
    <>
      <ol className="wl-news" id={id}>
        {list.map((h, i) => {
          if (shown.size && !shown.has(i)) return null;
          const m = mark?.(h);
          const url = httpsOnly(h.url);
          return (
            <li key={`${i}-${h.url || h.title}`} data-mark={m || undefined}>
              {url ? (
                <a className="ro-ink-link" href={url} target="_blank" rel="noopener noreferrer">
                  {h.title}
                  <span className="visually-hidden"> (opens in a new tab)</span>
                </a>
              ) : (
                <span className="wl-news-plain">{h.title}</span>
              )}
              <span className="wl-news-src">
                {/* "Reuters · Nov 12" stays on one line; a long name ("ABC News - Breaking News, …") may wrap, its date kept with its last word */}
                <span className={h.source.length > NOWRAP ? undefined : "wl-nowrap"}>
                  {h.source}
                  {h.published && `\u00a0·\u00a0${fmtDayAt(h.published).replace(/ /g, "\u00a0")}`}
                </span>
                {m && (
                  <>
                    {" "}
                    · <b className="wl-news-mark wl-nowrap">{m}</b>
                  </>
                )}
              </span>
            </li>
          );
        })}
      </ol>
      {fold && (
        <Button
          ref={toggle}
          variant="invisible"
          size="small"
          className="wl-news-all"
          trailingVisual={all ? ChevronUpIcon : ChevronDownIcon}
          aria-expanded={all}
          aria-controls={id}
          onClick={(e) => {
            folded.current = all;
            const byKey = !all && e.currentTarget.matches(":focus-visible");
            const first = [...list.keys()].find((i) => !shown.has(i));
            flushSync(() => setAll(!all));
            // Tab goes on from the first headline that came, as home's Show all does
            if (byKey && first !== undefined) document.getElementById(id)?.children[first]?.querySelector("a")?.focus();
          }}
        >
          {all ? "Show fewer" : `Show all ${fmtInt(list.length)} headlines`}
        </Button>
      )}
    </>
  );
}

/** One row of "How these were picked": the figure or words it leads with, then the rest. */
type Row = [lead: string, rest: string];
export type Columns = [title: string, ...rows: Row[]][];

/** What neither list takes in. */
export const LEFT_OUT: Row = [
  "No",
  "games, prices, weather, elections, charts and view counts, words someone will say, or releases with a set time",
];

/** "How these were picked", the last row of a section: closed at first, then short rows in three columns (one on a phone). */
export function HowPicked({ columns }: { columns: Columns }) {
  return (
    <Explainer title="How these were picked" as="h3" className="wl-how">
      <div className="wl-how-cols">
        {columns.map(([title, ...rows]) => (
          <div key={title}>
            <h4>{title}</h4>
            <ul>
              {rows.map(([lead, rest]) => (
                <li key={lead}>
                  <b>{lead}</b> {rest}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Explainer>
  );
}
