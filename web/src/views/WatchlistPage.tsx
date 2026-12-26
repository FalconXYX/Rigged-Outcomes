import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import { Details as Disclosure, IconButton, SkeletonBox } from "@primer/react";
import { ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon, ClockIcon } from "@primer/octicons-react";
import type { ClosedData, ClosedDay, ClosedPick } from "../types";
import { bareSlug, useClosed, useIndex, useOpen } from "../lib/data";
import {
  calDate,
  fmtCalDay,
  fmtDayAt,
  fmtInt,
  fmtLongDate,
  fmtUSD,
  fmtWeekDay,
  plural,
  polymarketMarket,
  torontoClock,
  torontoDay,
} from "../lib/format";
import { closeSheet, setQuery, useQuery } from "../lib/router";
import { announce } from "../lib/announce";
import { duration, easing, useExit } from "../lib/motion";
import { Select } from "../components/ui";
import { useFlip } from "./home/useFlip";
import { OpenNow, isOpenKey } from "./watchlist/OpenNow";
import { AddToMain, CardAdd } from "./watchlist/controls";
import {
  COLS,
  HowPicked,
  LEFT_OUT,
  MoreButton,
  NewsList,
  Panel,
  PolymarketLink,
  dateOnly,
  daysBetween,
  ms,
  openPanel,
  panelId,
  useCardHover,
  useMinute,
  type Columns,
} from "./watchlist/shared";
import "./watchlist.css";

// The watchlist. On top, "Open now" (watchlist/OpenNow.tsx): open markets
// where a few people will know the answer first and the news shows them
// moving toward it. Below, the recently closed ones (watchlist/upsets.py):
// one list at a time, the best 3 markets worth a look as possible insider
// cases among those that closed in the 7 days ending on the list's day
// (fewer when fewer qualify, never padded), each a card under a rule in its
// verdict's colour. Only days with cards are offered. "Details" on a card in either section opens the rest in
// a panel of its own under the card's row (watchlist/shared.tsx), as a
// history step, so Back closes it. On each card, beside "Details", and again
// in its panel, a visitor can add a closed market to the main page, or put
// an open one on the site's watchlist (watchlist/controls.tsx, through the
// site's API). Older lists are a pick away. `?day=` (a list's day) and
// `?open=` hold the state (one card open on the whole page). Days and times
// are Toronto's (the backend counts Toronto days).

const shortId = (p: ClosedPick) => p.condition_id.slice(0, 12);
/** The market itself on Polymarket (its own slug); its event's page when it has none. */
const marketUrl = (p: ClosedPick) => (p.slug ? polymarketMarket(p.slug) : p.url);
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const dayShort = (day: string) => fmtWeekDay(calDate(day));

/** The group's title, when it says something the question doesn't (ladder placeholders "… by...?", "by ___?" never do). */
const groupOf = (p: ClosedPick) =>
  p.event_title && p.event_title !== p.question && !/\.\.\.|…|___/.test(p.event_title) ? p.event_title : null;

/**
 * The model's summaries end with the report's clock time ("… on November 11,
 * 2026 at 03:17:06Z", "…, as first reported at 03:17 UTC", "(WSJ,
 * 2026-10-04 07:00:00Z)", "on 2026-10-29T07:00:00Z"). The cards show no clock
 * times, and it is often the made-up midnight above, so drop it: a bracketed
 * stamp goes, a bare one becomes its date. (The prompt in judge.py should stop asking.)
 */
const CLOCK = /,?\s+(?:(?:as\s+)?(?:first\s+)?(?:reported|published)(?:\s+in\s+headlines(?:\s+published)?)?\s+)?at\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:Z|UTC)\b/g;
const STAMP_IN_BRACKETS = /\s*\((?:[^()]*?,\s*)?\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|\+00:00)?\)/g;
const STAMP = /\b(\d{4}-\d\d-\d\d)[T ]\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|\+00:00)?/g;
const longDate = (day: string) => fmtLongDate(calDate(day));
const clean = (s: string) =>
  s.replace(STAMP_IN_BRACKETS, "").replace(CLOCK, "").replace(STAMP, (_, day: string) => longDate(day));

/** The same, and a bare ISO date ("first reported on 2026-11-11") as the page writes dates in a sentence. */
const BARE_DAY = /\b(\d{4}-\d\d-\d\d)\b/g;
const words = (s: string) => clean(s).replace(BARE_DAY, (_, day: string) => longDate(day));

/**
 * When the news broke against the close, in words: "news broke 17 h before
 * the market closed" (a screen reader hears "17 hours"), "3 days before",
 * "the same hour". A report dated but not timed is counted in days. Null
 * with no first report.
 */
function broke(p: ClosedPick): ReactNode {
  if (!p.public_at) return null;
  const tail = "the market closed";
  if (dateOnly(p.public_at)) {
    const d = daysBetween(p.closed, p.public_at);
    if (d === 0) return `news broke the same day ${tail}`;
    if (Math.abs(d) === 1) return `news broke the day ${d > 0 ? "before" : "after"} ${tail}`;
    return `news broke ${plural(Math.abs(d), "day")} ${d > 0 ? "before" : "after"} ${tail}`;
  }
  const diff = ms(p.closed) - ms(p.public_at);
  const h = Math.abs(diff) / 36e5;
  const side = diff > 0 ? "before" : "after";
  if (h < 1) return `news broke the same hour ${tail}`;
  const n = Math.round(h);
  if (h < 47.5)
    return (
      <>
        news broke {fmtInt(n)}
        <span aria-hidden="true">{"\u00a0"}h</span>
        <span className="visually-hidden"> {n === 1 ? "hour" : "hours"}</span> {side} {tail}
      </>
    );
  return `news broke ${plural(Math.round(h / 24), "day")} ${side} ${tail}`;
}

const VERDICTS: ClosedPick["verdict"][] = ["potential case", "weak", "not a case"];
const VERDICT: Record<ClosedPick["verdict"], [one: string, many: string]> = {
  "potential case": ["Potential case", "potential cases"],
  weak: ["Weaker case", "weaker cases"],
  "not a case": ["Unlikely case", "unlikely cases"],
};

type CheckState = "met" | "part" | "unknown" | "no";
const STATE_WORD: Record<CheckState, string> = { met: "Yes", part: "Partly", unknown: "Can't tell", no: "No" };

/** The three things the check asks, each yes / partly / can't tell / no. */
function checks(p: ClosedPick): { state: CheckState; short: string; long: string; detail: string }[] {
  const who = p.who_knew_first.trim().toLowerCase();
  const nobody = who === "" || who === "nobody";
  const unsure = who === "unknown"; // the prompt's word where the news can't tell (judge.py reads it the same way)
  const surprise: Record<ClosedPick["surprise"], [CheckState, string]> = {
    yes: ["met", "Few expected it"],
    somewhat: ["part", "Real doubt either way"],
    unknown: ["unknown", "The news doesn't say"],
    no: ["no", "It was expected"],
  };
  const quiet: Record<ClosedPick["public_signals"], [CheckState, string]> = {
    none: ["met", "No public signs found"],
    some: ["part", "Some signs beforehand"],
    unknown: ["unknown", "The news doesn't say"],
    clear: ["no", "Clear signs beforehand"],
  };
  return [
    {
      state: nobody ? "no" : unsure ? "unknown" : "met",
      short: "Few knew first",
      long: "A small group could know first",
      detail: nobody ? "Nobody" : unsure ? "The news doesn't say" : cap(p.who_knew_first.trim()),
    },
    { state: surprise[p.surprise][0], short: "Surprise", long: "The outcome was a surprise", detail: surprise[p.surprise][1] },
    { state: quiet[p.public_signals][0], short: "Kept quiet", long: "Kept quiet until it came out", detail: quiet[p.public_signals][1] },
  ];
}

/** The first report: the headline the check named, if it is one of them. */
const firstReport = (p: ClosedPick) => (p.public_at ? p.headlines.find((h) => h.published === p.public_at) ?? null : null);

/** The three checks on the card face: each name with its answer in words. */
function Checks({ p }: { p: ClosedPick }) {
  return (
    <dl className="cl-checks">
      {checks(p).map((c) => (
        <div key={c.short} data-state={c.state} title={`${c.long}: ${STATE_WORD[c.state]} · ${c.detail}`}>
          <dt>{c.short}</dt>
          <dd>
            <span className="cl-glyph" aria-hidden />
            {STATE_WORD[c.state]}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const moreId = (p: ClosedPick) => `cl-more-${shortId(p)}`;

/** a list of the markets counted under one this long or longer starts folded */
const FOLD = 4;

type CardProps = {
  p: ClosedPick;
  open: boolean;
  onMain: string | null;
  onClose: () => void;
  /** the hover's marks (useCardHover) */
  lit: object;
  itemRef: (el: HTMLElement | null) => void;
  enter?: number;
};

/**
 * A closed card, top to bottom: the verdict in its colour (the card's top
 * rule is the same colour) and, across from it, the day the market closed;
 * the question, how it resolved and when the news broke against the close,
 * what happened (two lines), the three checks with their marks in the
 * verdict's colour; at the foot "Details", "Polymarket" (the market, in a
 * new tab) and "Add to main page" (watchlist/controls.tsx). `enter` staggers its
 * fade-up when the list arrives after its skeleton; a list kept in the browser shows at once.
 */
function Card({ p, open, onMain, onClose, lit, itemRef, enter }: CardProps) {
  const id = shortId(p);
  const when = broke(p);
  return (
    <article
      ref={itemRef}
      className={enter === undefined ? "card cl-card" : "card cl-card ro-enter"}
      style={enter === undefined ? undefined : ({ "--ro-i": enter } as CSSProperties)}
      data-verdict={p.verdict}
      data-open={open || undefined}
      {...lit}
      // while shut it opens from anywhere on it, unless the click ended a text selection
      onClick={() => !open && !window.getSelection()?.toString() && openPanel(id)}
    >
      <p className="cl-verdict label">
        <span>{VERDICT[p.verdict][0]}</span>
        <span className="visually-hidden">, </span>
        <time className="cl-closed" dateTime={torontoDay(p.closed)}>
          Closed {fmtDayAt(p.closed)}
        </time>
      </p>
      <h3 className={open ? "cl-card-title" : "cl-card-title ro-card-title"}>{p.question}</h3>
      <p className="cl-outcome">
        Resolved <b>{p.winner}</b>
        {when && <> · {when}</>}
      </p>
      <p className="cl-what">{words(p.what_happened)}</p>
      {/* the wrapper is the size container (on the card it would switch the subgrid off) */}
      <div className="cl-checks-box">
        <Checks p={p} />
      </div>
      <div className="cl-card-foot">
        <MoreButton
          id={moreId(p)}
          open={open}
          panel={panelId(id)}
          name={p.question}
          onToggle={() => (open ? onClose() : openPanel(id))}
        />
        <PolymarketLink href={marketUrl(p)} name={p.question} className="cl-card-pm" />
        <CardAdd p={p} onMain={onMain} />
      </div>
    </article>
  );
}

/** The opening words of the note's "why", naming the verdict. */
const RUN_IN: Record<ClosedPick["verdict"], string> = {
  "potential case": "Why it could be a case.",
  weak: "Why it's a weaker case.",
  "not a case": "Why it's unlikely.",
};

/**
 * The closed card's panel. On the left the story: what happened, large;
 * why (its opening words naming the verdict); the three checks, a line each
 * (mark, check, answer, what the news said); the open list's "who would
 * know first" when the market was on it; under them the actions: "Add to
 * main page" (watchlist/controls.tsx) and Polymarket. On the right the
 * news: the headlines as a plain list, newest last, folded when long, the
 * first report marked in the verdict's colour and always shown; under them
 * the markets counted under this one (settled by the same news), folded
 * when there are many; with no headlines that section is left out. With
 * fewer than 3 headlines the checks head the right column, so the two
 * columns end near each other.
 */
function Details({
  p,
  onMain,
  onClose,
  closing,
}: {
  p: ClosedPick;
  onMain: string | null;
  onClose: () => void;
  closing: boolean;
}) {
  const id = shortId(p);
  const group = groupOf(p);
  const first = firstReport(p);
  const all = checks(p);
  const yes = all.filter((c) => c.state === "met").length;
  const same = p.same_event;
  const sameTitle = `Counted under this one: ${plural(same.length, "other market")}`;
  // the three checks, a line each: a mark, the check, its answer, what the news said (under them on a phone);
  // with fewer than 3 headlines they head the right column instead, so the two columns end near each other
  const fewNews = p.headlines.length < 3;
  const checksSec = (
    <section className="wl-panel-sec" aria-labelledby={`cl-checks-${id}`}>
      <h4 className="cl-h" id={`cl-checks-${id}`}>
        The three checks{" "}
        <span className="cl-h-aside tabular">
          <span aria-hidden="true">· </span>yes on {fmtInt(yes)} of 3
        </span>
      </h4>
      <ul className="cl-ledger">
        {all.map((c) => (
          <li key={c.short} data-state={c.state}>
            <span className="cl-glyph" aria-hidden />
            <b title={c.long}>{c.short}</b>
            <span className="cl-ledger-ans">
              <span className="visually-hidden">: </span>
              {STATE_WORD[c.state]}
            </span>
            <span className="cl-ledger-why">{c.detail}</span>
          </li>
        ))}
      </ul>
    </section>
  );
  return (
    <Panel
      id={panelId(id)}
      question={p.question}
      returnTo={moreId(p)}
      onClose={onClose}
      verdict={p.verdict}
      closing={closing}
      main={
        <>
          <section className="wl-panel-sec">
            <h4 className="visually-hidden">What happened</h4>
            <p className="wl-panel-lead">{words(p.what_happened)}</p>
            {group && (
              <p className="cl-event">
                Part of <span>{group}</span>
              </p>
            )}
            <p className="wl-panel-text">
              <b>{RUN_IN[p.verdict]}</b> {words(p.reason)}
            </p>
          </section>

          {!fewNews && checksSec}

          {(p.who_knows || p.on_open_list_from) && (
            <section className="wl-panel-sec">
              {p.who_knows && <p className="wl-panel-text">{p.who_knows}</p>}
              {p.on_open_list_from && (
                <p className="cl-onlist">
                  On the open list from {fmtCalDay(p.on_open_list_from)}
                </p>
              )}
            </section>
          )}

        </>
      }
      side={
        <>
          {fewNews && checksSec}
          {p.headlines.length > 0 && (
            <section className="wl-panel-sec" aria-labelledby={`cl-news-${id}`}>
              <h4 className="cl-h" id={`cl-news-${id}`}>
                {plural(p.headlines.length, "headline")} checked
              </h4>
              <NewsList
                id={`cl-news-${id}-list`}
                items={p.headlines}
                mark={(h) => (h === first ? "First report" : null)}
                pin={(h) => h === first}
              />
            </section>
          )}

          {same.length > 0 &&
            (same.length >= FOLD ? (
              <Disclosure className="ro-details cl-more wl-panel-fold">
                <summary>
                  {sameTitle}
                  <ChevronDownIcon size={16} className="cl-chev" />
                </summary>
                <ul className="wl-plain">
                  {same.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </Disclosure>
            ) : (
              <section className="wl-panel-sec" aria-labelledby={`cl-same-${id}`}>
                <h4 className="cl-h" id={`cl-same-${id}`}>
                  {sameTitle}
                </h4>
                <ul className="wl-plain">
                  {same.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </section>
            ))}
        </>
      }
      foot={
        <>
          <AddToMain p={p} onMain={onMain} />
          <PolymarketLink href={marketUrl(p)} />
        </>
      }
    />
  );
}

/** Day before, the day, day after: among the days with cards, newest first in `days`. */
function DayPicker({ data, days, day }: { data: ClosedData; days: ClosedDay[]; day: ClosedDay }) {
  const i = days.indexOf(day);
  // a new day is a new history step, so Back returns to the day before; it
  // closes this section's open card, never the open section's
  const keep = isOpenKey(useQuery().open);
  const go = (d: ClosedDay | undefined) => d && setQuery({ day: d.day, ...(keep ? {} : { open: null }) }, { push: true });
  // an arrow that steps to the first or last day disables itself, which would drop the focus to the page:
  // from the keyboard (a click with no pointer, detail 0) it moves to the other arrow instead
  const before = useRef<HTMLButtonElement>(null);
  const after = useRef<HTMLButtonElement>(null);
  const stepped = useRef<"before" | "after" | null>(null);
  useEffect(() => {
    const s = stepped.current;
    stepped.current = null;
    if (s === "before" && i >= days.length - 1) after.current?.focus();
    if (s === "after" && i <= 0) before.current?.focus();
  }, [i, days.length]);
  const step = (s: "before" | "after", e: MouseEvent<HTMLButtonElement>) => {
    stepped.current = e.detail === 0 ? s : null;
    const to = days[s === "before" ? i + 1 : i - 1];
    go(to);
    // the arrows carry no date of their own: say the day they landed on
    if (to) announce(dayShort(to.day));
  };
  return (
    <div className="cl-daypick" role="group" aria-label="Day">
      <IconButton
        ref={before}
        icon={ChevronLeftIcon}
        variant="default"
        size="small"
        aria-label="Day before"
        onClick={(e: MouseEvent<HTMLButtonElement>) => step("before", e)}
        disabled={i >= days.length - 1}
      />
      <Select
        value={day.day}
        label="Day"
        options={days.map((d) => {
          const so = cutOf(data, d).short;
          // the chosen day shows just its date (the header has its counts); the others say if they hold a potential case
          if (d === day) return { value: d.day, label: `${dayShort(d.day)}${so && ` (${so})`}` };
          const n = d.picks.slice(0, COLS).filter((p) => p.verdict === "potential case").length;
          return { value: d.day, label: `${dayShort(d.day)}${so && ` (${so})`}${n ? ` · ${plural(n, "potential case")}` : ""}` };
        })}
        onChange={(v) => go(days.find((d) => d.day === v))}
      />
      <IconButton
        ref={after}
        icon={ChevronRightIcon}
        variant="default"
        size="small"
        aria-label="Day after"
        onClick={(e: MouseEvent<HTMLButtonElement>) => step("after", e)}
        disabled={i <= 0}
      />
    </div>
  );
}

const howPicked = (r: ClosedData["rules"]): Columns => [
  ["What goes in", [fmtUSD(r.min_volume), "or more traded, closed that day"], ["Something", "happened"], LEFT_OUT],
  [
    "What gets a place",
    [fmtInt(Math.min(r.per_day, COLS)), "at most, one per story"],
    ["First", "those on the main page or watched"],
    ["Then", "potential cases, then weaker ones, the biggest surprise first"],
  ],
  [
    "How it is read",
    ["A small group", "held the answer before the public"],
    ["One moment", "made it public"],
    ["Never", "prices or trades"],
  ],
];

const ClosedTitle = () => (
  <h2 className="wl-sec-title" id="wl-closed-title">
    <ClockIcon size={16} className="wl-sec-icon" />
    Recently closed
  </h2>
);

/** A list counted over a window of days (it has window_from): only ever counted once its last day was over. */
const isWindow = (d: ClosedDay) => typeof d.window_from === "string";

/**
 * The picks a list shows: 3 at most, whatever it holds. A list from before
 * windows (no window_days) was topped up with "not a case" picks; as the
 * backend now does, one shows only for a market on the main page or watched.
 */
function shownPicks(d: ClosedDay, mainSlugs: Map<string, string>): ClosedPick[] {
  const keep = (p: ClosedPick) => !!d.window_days || p.verdict !== "not a case" || !!p.watched || mainSlugs.has(p.slug);
  return d.picks.filter(keep).slice(0, COLS);
}

/**
 * A list's days in words: in the header "Nov 19–25" (across a month's end
 * "Oct 29 – Nov 4"), in a sentence "from Nov 19 to 25". A list from before
 * windows, or one whose window is its own day, is just that day: "Nov 25",
 * "on Nov 25".
 */
function spanOf(d: ClosedDay): { short: string; words: string } {
  const from = d.window_from && d.window_from < d.day ? d.window_from : null;
  if (!from) return { short: fmtCalDay(d.day), words: `on ${fmtCalDay(d.day)}` };
  const sameMonth = from.slice(0, 7) === d.day.slice(0, 7);
  const to = sameMonth ? String(Number(d.day.slice(8, 10))) : fmtCalDay(d.day);
  return { short: `${fmtCalDay(from)}${sameMonth ? "–" : " – "}${to}`, words: `from ${fmtCalDay(from)} to ${to}` };
}

/**
 * A day of a list from before windows that was counted before it was over
 * stops at the run that counted it: its counted_at (in a file from before
 * days carried one, the file's generated_at) falls on the day itself. While
 * that day lasts in Toronto its counts are "so far"; once it is over they say
 * where they stop, "by 04:17" (the run's time), so a partial count never
 * reads as a whole day. `short` goes in the day picker, `long` after
 * "closed" in a sentence. A window list is always whole.
 */
type Cut = { short: string; long: string };

function cutOf(data: ClosedData, d: ClosedDay): Cut {
  const run = d.counted_at ?? data.generated_at;
  // a window list, or a day counted on a later day than its own: the whole day
  if (isWindow(d) || !run || torontoDay(run) !== d.day) return { short: "", long: "" };
  if (d.day === torontoDay()) return { short: "so far", long: " so far" };
  const by = torontoClock(run);
  return { short: `by ${by}`, long: ` by ${by} ET` };
}

/**
 * The list shown, among the days with cards: `?day=`; else the newest list
 * holding the closed card `?open=` names (a shared link made before a newer
 * list came in still opens its card); else the newest list (in a file from
 * before windows, the newest whole day: one counted before it was over is a
 * step away).
 */
function chosenDay(
  data: ClosedData,
  days: ClosedDay[],
  mainSlugs: Map<string, string>,
  day: string | undefined,
  open?: string,
): ClosedDay | undefined {
  return (
    days.find((d) => d.day === day) ??
    (open ? days.find((d) => shownPicks(d, mainSlugs).some((p) => shortId(p) === open)) : undefined) ??
    days.find((d) => !cutOf(data, d).short) ??
    days[0]
  );
}

/** One closed card and, while it is open (and through its collapse), its panel under the row. */
function Entry(card: CardProps) {
  const { shown, closing } = useExit(card.open);
  return (
    <>
      <Card {...card} />
      {shown && <Details p={card.p} onMain={card.onMain} onClose={card.onClose} closing={closing} />}
    </>
  );
}

/**
 * The chosen day's cards. When the day changes, the ones that leave fade first; then the new ones fade in, and one on
 * both lists slides to its new place, as on home (useFlip).
 */
function ClosedCards({
  days,
  day,
  mainSlugs,
  waited,
  onClose,
}: {
  days: ClosedDay[];
  day: ClosedDay;
  mainSlugs: Map<string, string>;
  waited: boolean;
  onClose: (p: ClosedPick) => void;
}) {
  const { open } = useQuery();
  const hover = useCardHover();
  const list = useRef<HTMLDivElement>(null);
  // the day whose cards are on screen, and whether they are the first ones
  const [shown, setShown] = useState({ day: day.day, first: true });
  const { register, snapshot } = useFlip(shown.day);
  // 3 at most on screen, whatever a list holds (one an older count published with more, or a kept copy)
  const picks = shownPicks(days.find((d) => d.day === shown.day) ?? day, mainSlugs);
  // the day to show once they have faded: the last one picked, so stepping through days quickly never waits
  const next = useRef(day.day);
  next.current = day.day;
  const leaving = shown.day !== day.day;
  useLayoutEffect(() => {
    if (!leaving) return;
    hover.list.onPointerLeave(); // the card under a resting pointer goes, so none is pointed at
    const stay = new Set(shownPicks(day, mainSlugs).map(shortId));
    const fade = duration("--ro-duration-hover");
    const fades = [...list.current!.children]
      .filter((el) => !stay.has((el as HTMLElement).dataset.card ?? ""))
      .map((el) => el.animate({ opacity: 0 }, { duration: fade, easing: easing("--motion-easing-exit"), fill: "forwards" }));
    const timer = window.setTimeout(() => {
      snapshot();
      setShown({ day: next.current, first: false });
    }, fade);
    return () => {
      window.clearTimeout(timer);
      fades.forEach((f) => f.cancel());
    };
  }, [leaving]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    // a short row (1 or 2 cards): the cards share the row, no empty columns (watchlist.css)
    <div ref={list} className="cl-cards" data-cards={picks.length} {...hover.list}>
      {picks.map((p, i) => (
        <Entry
          key={p.condition_id}
          p={p}
          open={open === shortId(p)}
          onMain={mainSlugs.get(p.slug) ?? null}
          onClose={() => onClose(p)}
          lit={hover.card(shortId(p))}
          itemRef={register(p.condition_id)}
          enter={waited && shown.first ? i : undefined}
        />
      ))}
    </div>
  );
}

/** The section while its list loads: its heading and three cards' frames, at the heights they will have. */
function ClosedSkeleton() {
  return (
    <section className="wl-closed section-head" aria-labelledby="wl-closed-title" aria-busy="true">
      <header className="cl-top">
        <div className="cl-heading">
          <ClosedTitle />
          <div className="label cl-meta cl-skel-meta">
            <SkeletonBox height="100%" delay="short" />
          </div>
        </div>
        <div className="cl-daypick cl-skel-pick">
          <SkeletonBox height="100%" width="100%" delay="short" />
        </div>
      </header>
      <div className="cl-cards" data-cards={COLS} aria-hidden="true">
        {Array.from({ length: COLS }, (_, i) => (
          <div key={i} className="card cl-card cl-skel">
            <SkeletonBox height="var(--base-size-16)" width="40%" delay="short" />
            <SkeletonBox height="var(--base-size-48)" delay="short" />
            <SkeletonBox height="var(--base-size-40)" width="85%" delay="short" />
            <SkeletonBox height="var(--base-size-40)" delay="short" />
            <SkeletonBox height="var(--base-size-48)" delay="short" />
            <SkeletonBox height="var(--base-size-28)" width="60%" delay="short" />
          </div>
        ))}
      </div>
    </section>
  );
}

/** The section, once a list with at least one day of cards exists; nothing otherwise. */
function ClosedSection({
  data,
  mainSlugs,
  waited,
}: {
  data: ClosedData;
  mainSlugs: Map<string, string>;
  waited: boolean;
}) {
  const query = useQuery();
  useMinute();
  // the days the picker offers: only those with cards
  const days = data.days.filter((d) => shownPicks(d, mainSlugs).length > 0);
  const day = chosenDay(data, days, mainSlugs, query.day, query.open);
  if (!day) return null;
  const dayCut = cutOf(data, day).long;
  const span = spanOf(day);
  const picks = shownPicks(day, mainSlugs);
  // a card opened from a link that names no day, on a day other than the default: closing it stays on its day
  const keepDay = !days.some((d) => d.day === query.day) && day !== chosenDay(data, days, mainSlugs, undefined) ? day.day : null;
  const close = (p: ClosedPick) => closeSheet(shortId(p), { open: null, ...(keepDay ? { day: keepDay } : {}) });
  return (
    <section className="wl-closed section-head" aria-labelledby="wl-closed-title">
      <header className="cl-top">
        <div className="cl-heading">
          <ClosedTitle />
          <ul className="meta-line label cl-meta tabular">
            {VERDICTS.map((v) => {
              const k = picks.filter((p) => p.verdict === v).length;
              return k ? (
                <li key={v}>
                  <b>{fmtInt(k)}</b> {k === 1 ? VERDICT[v][0].toLowerCase() : VERDICT[v][1]}
                </li>
              ) : null;
            })}
            <li>
              <b>{fmtInt(day.closed_markets)}</b> markets closed{isWindow(day) ? ` ${span.short}` : dayCut}
            </li>
            <li>Times ET</li>
          </ul>
        </div>
        <DayPicker data={data} days={days} day={day} />
      </header>

      <ClosedCards days={days} day={day} mainSlugs={mainSlugs} waited={waited} onClose={close} />

      <HowPicked columns={howPicked(data.rules)} />
    </section>
  );
}

export function WatchlistPage() {
  // the lists and the index, each kept up to date while the page is open (lib/data.ts): a newly published day or a
  // market added to the main page shows without a reload
  const data = useClosed();
  const open = useOpen();
  const index = useIndex();
  // closed cards that arrive after the skeletons fade up; a list already kept in the browser shows at once
  const [waited] = useState(data.status === "loading");
  // markets already on the main page, by slug (index.json keeps the slug); a market added while the page is open
  // joins them once the site serves it
  const mainSlugs = useMemo(
    () => new Map((index.data?.markets ?? []).map((m) => [bareSlug(m.slug), m.name] as const)),
    [index.data],
  );
  // with neither list (the API down and nothing kept), the page is its title alone
  return (
    <div className="container wl-page">
      <h1 className="wl-title">Watchlist</h1>
      <OpenNow data={open.status === "loading" ? undefined : (open.data ?? null)} />
      {/* under Open now only once it has its height, so its cards never push this section down */}
      {open.status !== "loading" &&
        (data.status === "loading" ? (
          <ClosedSkeleton />
        ) : (
          data.data && <ClosedSection data={data.data} mainSlugs={mainSlugs} waited={waited} />
        ))}
    </div>
  );
}
