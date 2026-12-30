import { useCallback, useEffect, useId, useRef, useSyncExternalStore, type ReactNode, type RefObject } from "react";
import { Button, LinkButton, Spinner } from "@primer/react";
import { ArrowRightIcon, CheckIcon, EyeIcon, PlusIcon } from "@primer/octicons-react";
import type { ClosedPick, OpenCard } from "../../types";
import { href } from "../../lib/router";
import { announce } from "../../lib/announce";
import { addedHere, onSite } from "../../lib/data";
import {
  OFFLINE,
  WORDS,
  apiConfigured,
  apiGet,
  apiSend,
  requestedHere,
  setRequestedHere,
  setWatchToSend,
  setWatchedHere,
  watchToSend,
  watchedHere,
  type PublicRequest,
} from "../../lib/api";
import { FRESH_MS, QUICK_MS, TICK_MS, askWait, pace, sitePace } from "../../lib/retry";
import { InlineError } from "../../components/ui";
import { duration, easing, useDelayed } from "../../lib/motion";
import "./controls.css";

// The Watchlist's two actions: "Add to main page" (closed card: the click
// queues an add run on the backend, which puts the market on the main page
// within minutes) and "Watch" (open card: the site has one watchlist, the same
// for everyone; a watched market that closes with a result is added to the
// main page by the daily run). Each shows in two places: on the card's face,
// beside "Details" (CardAdd, CardWatch), and in the card's details panel
// (AddToMain, WatchControl). Both places share one state per market, so they
// always agree. Until the API first answers, a market shows what this browser
// last saw of it (so a reload never offers "Watch" for a watched one, and a
// click then is kept, not lost). A market's state is asked of the API when its
// card shows, and again while the page is in view: a watch every minute
// (someone else's watch shows by itself), a market on its way to the main page
// every 3 seconds for two minutes after the click, then every 15 seconds (less
// often after ten minutes, and after an hour), and either one after asks the
// API didn't answer (less often for each); once the add run has added a
// market, the index is read past every cache instead, until it lists the
// market and its page is served. With no API in the build, or the API not
// answering, the controls work the same and keep what this browser did, and a
// click kept that way is sent once the API answers; only a refusal a visitor
// should read (a daily limit, a failed bot check, an add that couldn't be made)
// is shown. The home page's "Add a market" box (views/home/AddMarketBox.tsx)
// offers the same two controls for a market pasted as a Polymarket link: Add
// for one closed with a winner (sent with its slug, which the API looks up on
// Polymarket), Watch for one still open (its story "link:<slug>").

/**
 * Where the bot check shows if Cloudflare wants a click: a row of its own under the control, empty (and hidden)
 * otherwise. It opens to the widget's height once the widget takes up room.
 */
function TsSlot({ slot }: { slot: RefObject<HTMLSpanElement | null> }) {
  useEffect(() => {
    const el = slot.current;
    if (!el) return;
    let last = 0;
    const ro = new ResizeObserver(() => {
      const h = el.scrollHeight;
      const ms = duration("--ro-duration-expand");
      if (h > 0 && last === 0 && ms > 0)
        el.animate([{ height: "0px", opacity: 0 }, { height: `${h}px`, opacity: 1 }], { duration: ms, easing: easing("--motion-easing-move") });
      last = h;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [slot]);
  return <span className="ts-slot" ref={slot} />;
}

/** The market's question for a screen reader, after a card's button label. */
const named = (q: string) => <span className="visually-hidden">: {q}</span>;

/**
 * Moves focus to `ref` once `when` turns true, if the control's button had it (the button is gone). `state` is
 * what the control shows: a change kept in this browser swaps the button with `when` true throughout.
 */
function useFocusAfter(ref: RefObject<HTMLElement | null>, when: boolean, had: RefObject<boolean>, state?: unknown) {
  useEffect(() => {
    if (!when || !had.current) return;
    had.current = false;
    ref.current?.focus({ preventScroll: true });
  }, [when, ref, had, state]);
}

/** Tells a screen reader what a click on Watch or Stop watching did, once it is done (an error is read by its own alert). */
function sayWatch(k: string) {
  const s = watches.get(k);
  if (!s.busy && !s.error) announce(s.got.watching ? "Watching" : "Stopped watching");
}

/** The same for "Add to main page", unless focus moves to the "Adding" line, which then reads it. */
function sayAdd(k: string, focusMoves: boolean) {
  if (!focusMoves && onItsWay(requests.get(k).got.request)) announce(ADDING);
}

/* ── One state per market, shared by the card and its panel ──────────── */

type Where = "card" | "panel";

/**
 * A market's control state: what the API said (or, `local`, what this browser kept: before the API's first
 * answer, or while it doesn't answer), a write on its way, the last error with the place it was sent from (only
 * that place shows it; null: both do), when the API was last asked, and the asks in a row it didn't answer.
 */
type Shared<S> = { got: S; busy: boolean; error: string | null; by: Where | null; at: number; misses: number };

/** A state that may be the one kept in this browser (`local`). */
type Kept = { local?: boolean };

/**
 * `local(k)`: the state this browser keeps for `k`, shown until the API answers. `changed(before, after)`: a
 * change to the state's other fields when an answer moves `k` from one state to another.
 */
function makeStore<S extends Kept>(local: (k: string) => S, changed?: (before: S, after: S) => Partial<Shared<S>> | undefined) {
  const all = new Map<string, Shared<S>>();
  const subs = new Map<string, Set<() => void>>();
  const asking = new Set<string>();
  const get = (k: string) => {
    let s = all.get(k);
    if (!s) {
      s = { got: local(k), busy: false, error: null, by: null, at: 0, misses: 0 };
      all.set(k, s);
    }
    return s;
  };
  const set = (k: string, patch: Partial<Shared<S>>) => {
    all.set(k, { ...get(k), ...patch });
    subs.get(k)?.forEach((f) => f());
  };
  const subscribe = (k: string, f: () => void) => {
    const s = subs.get(k) ?? new Set();
    subs.set(k, s);
    s.add(f);
    return () => {
      s.delete(f);
    };
  };
  /**
   * Ask the API for `k`'s state, unless it is being asked or was asked within `every` (longer after asks
   * it didn't answer: askWait). `accept` reads the answer (null: the browser's state). With no answer the
   * state shown stays.
   */
  const ask = (k: string, path: string, accept: (r: unknown) => S | null, every = FRESH_MS) => {
    const s = get(k);
    // 1 s of slack: `at` is stamped when the answer comes back, so the tick after a 3 s wait must not skip
    if (!apiConfigured || asking.has(k) || Date.now() - s.at < askWait(s.misses, every) - 1000) return;
    asking.add(k);
    apiGet<unknown>(path).then((r) => {
      asking.delete(k);
      const now = get(k);
      // a write on its way has the newer answer
      if (now.busy) return;
      const got = r == null ? now.got : (accept(r) ?? local(k));
      set(k, { got, at: Date.now(), misses: r == null ? now.misses + 1 : 0, ...(changed?.(now.got, got) ?? {}) });
    });
  };
  return { get, set, subscribe, ask };
}

type Store<S extends Kept> = ReturnType<typeof makeStore<S>>;

function useShared<S extends Kept>(store: Store<S>, k: string): Shared<S> {
  const subscribe = useCallback((f: () => void) => store.subscribe(k, f), [store, k]);
  return useSyncExternalStore(subscribe, () => store.get(k));
}

/** A click on the card's action never opens the card's details. */
const stay = (e: { stopPropagation(): void }) => e.stopPropagation();

/** Runs `f` every `every` ms while the page is in view, and when it comes back into view or online; returns the stop. */
function whileShown(f: () => void, every = TICK_MS): () => void {
  const tick = () => {
    if (!document.hidden) f();
  };
  const timer = window.setInterval(tick, every);
  document.addEventListener("visibilitychange", tick);
  window.addEventListener("online", tick);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", tick);
    window.removeEventListener("online", tick);
  };
}

/* ── Add to main page (closed card) ─────────────────────────────────── */

/** `local`: kept in this browser (before the API answers, no API, or the API couldn't answer). */
type RequestState = { request: PublicRequest | null; local?: boolean };

const ADDED_HERE: PublicRequest = { status: "approved", name: null, decided_at: null, done_at: null };

/** A market on its way to the main page (or there); one its add run couldn't add (failed) offers the button again. */
const onItsWay = (r: PublicRequest | null) => r?.status === "approved" || r?.status === "added";

/** What a market taken off the main page reads, in place of its button. */
const REMOVED = "Taken off the main page";

const requests = makeStore<RequestState>(
  (k) => ({ request: requestedHere(k) ? ADDED_HERE : null, local: true }),
  // a market this page saw on its way that its add run then couldn't add: both places say so, until the next click
  (before, after) =>
    onItsWay(before.request) && after.request?.status === "failed" ? { error: WORDS.add_failed, by: null } : undefined,
);

/** What a market on its way to the main page reads until the site serves it (then "On the main page"). */
const ADDING = "Adding to the main page";

/** when each added market was last looked for on the site, so its card and its panel look once between them */
const looked = new Map<string, number>();

/** Look for an added market in the index, at most once every `every` ms (onSite: once it is there, its card gets `onMain`). */
function lookFor(slug: string, every: number) {
  if (Date.now() - (looked.get(slug) ?? 0) < every - 1000) return;
  looked.set(slug, Date.now());
  void onSite(slug);
}

/**
 * The markets pasted as links on the home page this tab has shown (condition id -> market slug): an add of one is
 * sent with its slug, which the API looks it up by (it is on no closed list), a click kept in this browser too.
 */
const pastedSlugs = new Map<string, string>();

/** The body of an add: the condition id, and a pasted market's slug. */
const addBody = (k: string) => (pastedSlugs.has(k) ? { condition_id: k, market: pastedSlugs.get(k) } : { condition_id: k });

/**
 * A market the home page's box looked up: its slug kept for its add, and its add and watch as the lookup read them
 * (unless a write is on its way, or this browser keeps a click the API hasn't taken yet), so the box shows them at
 * once and asks the API again only after FRESH_MS.
 */
export function notePasted(m: { condition_id: string; slug: string; story: string; request: PublicRequest | null; watching: boolean }) {
  pastedSlugs.set(m.condition_id, m.slug);
  const at = Date.now();
  const r = requests.get(m.condition_id);
  if (!r.busy && (m.request || !requestedHere(m.condition_id))) {
    if (m.request) setRequestedHere(m.condition_id, onItsWay(m.request));
    requests.set(m.condition_id, { got: { request: m.request }, at, misses: 0 });
  }
  const w = watches.get(m.story);
  if (!w.busy && watchToSend(m.story) === null) {
    setWatchedHere(m.story, m.watching);
    watches.set(m.story, { got: { watching: m.watching }, at, misses: 0 });
  }
}

/**
 * Reads the API's answer for closed market `k`, keeping what it says in this browser, and sends a click this
 * browser kept for it (it still reads "Adding") once the API answers.
 */
const readRequest = (k: string) => (r: unknown): RequestState | null => {
  const v = r as { listed?: boolean; request?: PublicRequest | null } | null;
  if (!v) return null;
  // a market on its way keeps its state even once its card has left the closed list
  if (v.request) {
    setRequestedHere(k, onItsWay(v.request));
    return { request: v.request };
  }
  // a pasted market is on no closed list: its slug lets the API look it up
  if (v.listed !== true && !pastedSlugs.has(k)) return null;
  if (!requestedHere(k)) return { request: null };
  queueMicrotask(() => void sendRequest(k, null, null));
  return { request: ADDED_HERE };
};

const requestPath = (k: string) => `/api/request?cid=${encodeURIComponent(k)}`;

/**
 * A closed market's state, while its card or panel shows (not once it is on the main page). The API is asked
 * when it shows, and again while the page is in view and the market waits for its add run (or the API didn't
 * answer). Once the run has added it, the index is read instead (past every cache), and its newer copy then
 * gives the card `onMain`.
 */
function useRequest(p: Pick<ClosedPick, "condition_id" | "slug">, onMain: string | null): Shared<RequestState> {
  const k = p.condition_id;
  const s = useShared(requests, k);
  const known = s.got.local ? null : s.got.request;
  const status = known?.status;
  const since = status === "approved" ? known?.decided_at : known?.done_at;
  const again = apiConfigured && (status === "approved" || s.misses > 0);
  const slug = p.slug;
  useEffect(() => {
    if (onMain || status === "added") return;
    const ask = () => requests.ask(k, requestPath(k), readRequest(k), pace(since));
    ask();
    return again ? whileShown(ask, QUICK_MS) : undefined;
  }, [k, onMain, status, since, again]);
  useEffect(() => {
    if (onMain || status !== "added") return;
    const look = () => lookFor(slug, sitePace(since));
    look();
    return whileShown(look);
  }, [slug, onMain, status, since]);
  return s;
}

/**
 * Add closed market `k` to the main page (a bot check first, shown in `slot` if Cloudflare asks for a click,
 * else in a corner box). With no answer the click is kept here and sent again once the API answers; a pasted
 * market's reads `other` and offers the button again (its slug, which the API needs, is gone once its box closes).
 */
async function sendRequest(k: string, by: Where | null, slot: HTMLElement | null) {
  const { got, busy } = requests.get(k);
  if (busy) return;
  const keepHere = () => {
    if (pastedSlugs.has(k)) {
      setRequestedHere(k, false);
      return requests.set(k, { busy: false, error: WORDS.other, by, got: { request: null } });
    }
    setRequestedHere(k);
    // asked again until the API answers, from a 2-minute wait
    requests.set(k, { busy: false, error: null, got: { request: ADDED_HERE, local: true }, misses: apiConfigured ? 1 : 0 });
  };
  if (got.local) {
    keepHere();
    // asked at once, so the answer sends this click
    requests.set(k, { misses: 0, at: 0 });
    return requests.ask(k, requestPath(k), readRequest(k), 0);
  }
  requests.set(k, { busy: true, error: null, by });
  const r = await apiSend<{ request: PublicRequest }>("POST", "/api/request", addBody(k), { bot: "request", slot });
  if (r.ok && r.data?.request) {
    setRequestedHere(k, onItsWay(r.data.request));
    if (onItsWay(r.data.request)) addedHere();
    requests.set(k, { busy: false, got: { request: r.data.request }, at: Date.now(), misses: 0 });
  } else if (r.ok || OFFLINE.has(r.code)) keepHere();
  else {
    setRequestedHere(k, false);
    requests.set(k, { busy: false, error: r.words, got: { request: null } });
  }
}

/**
 * "Add to main page" on a closed card's face (`by` "card", the card's question in hidden text) or in its details
 * panel or the Add a market box ("panel", with the bot-check slot under it); "Adding to the main page" once
 * clicked, until the add run has built the market's page; then the link to it.
 */
function AddControl({ p, onMain, by, name }: { p: Pick<ClosedPick, "condition_id" | "slug">; onMain: string | null; by: Where; name?: string }) {
  const id = useId();
  const { got, busy, error, by: from } = useRequest(p, onMain);
  const pending = useDelayed(busy && from === by);
  const slot = useRef<HTMLSpanElement>(null);
  const status = useRef<HTMLSpanElement>(null);
  const hadFocus = useRef(false);
  const clicked = useRef(false);
  const wasAdding = useRef(false);
  const adding = onItsWay(got.request);
  useFocusAfter(status, adding, hadFocus);
  useEffect(() => {
    if (adding) wasAdding.current = true;
  }, [adding]);
  const wrap = (children: ReactNode) => (
    <div className="wl-act" onClick={by === "card" ? stay : undefined}>
      {children}
    </div>
  );

  if (onMain)
    return wrap(
      <LinkButton size="small" href={href.market(onMain)} trailingVisual={ArrowRightIcon} className={wasAdding.current ? "ro-btn-key ro-flash" : "ro-btn-key"}>
        On the main page
        {name && named(name)}
      </LinkButton>,
    );

  if (adding || got.request?.status === "removed")
    return wrap(
      <span className={clicked.current ? "wl-act-state ro-result" : "wl-act-state"} ref={status} tabIndex={-1}>
        {adding && <Spinner size="small" srText={null} />}
        {adding ? ADDING : REMOVED}
      </span>,
    );

  const failed = error && from !== (by === "card" ? "panel" : "card") ? error : null;
  // the bot-check slot stays mounted while sending: Cloudflare may ask for its click there
  return (
    <>
      {wrap(
        <>
          <Button
            size="small"
            leadingVisual={PlusIcon}
            className="ro-btn-key"
            loading={pending}
            aria-describedby={failed ? id : undefined}
            onClick={() => {
              if (busy) return;
              const had = document.activeElement instanceof HTMLButtonElement;
              hadFocus.current = had;
              clicked.current = true;
              void sendRequest(p.condition_id, by, by === "card" ? null : slot.current).then(() => sayAdd(p.condition_id, had));
            }}
          >
            Add to main page
            {name && named(name)}
          </Button>
          {failed && <InlineError id={id}>{failed}</InlineError>}
        </>,
      )}
      {by === "panel" && <TsSlot slot={slot} />}
    </>
  );
}

/** "Add to main page" in the details panel and the Add a market box. */
export function AddToMain({ p, onMain }: { p: Pick<ClosedPick, "condition_id" | "slug">; onMain: string | null }) {
  return <AddControl p={p} onMain={onMain} by="panel" />;
}

/** "Add to main page" on a closed card's face. */
export function CardAdd({ p, onMain }: { p: ClosedPick; onMain: string | null }) {
  return <AddControl p={p} onMain={onMain} by="card" name={p.question} />;
}

/* ── Watch (open card) ──────────────────────────────────────────────── */

/** `watching`: on the site's watchlist, for everyone. `local`: kept in this browser (before the API answers, no API, or the API couldn't answer). */
type WatchState = { watching: boolean; local?: boolean };

/** What this browser keeps: a change it couldn't send yet, else what it last saw. */
const watches = makeStore<WatchState>((k) => ({ watching: watchToSend(k) ?? watchedHere(k), local: true }));

const watchPath = (k: string) => `/api/watch?story=${encodeURIComponent(k)}`;

/**
 * Reads the API's answer for open market `k`, keeping what it says in this browser, and sends a change this
 * browser kept for it (shown as made) once the API answers.
 */
const readWatch = (k: string) => (r: unknown): WatchState | null => {
  const w = r as { listed?: boolean; watching?: boolean } | null;
  if (!w || w.listed !== true || typeof w.watching !== "boolean") return null;
  const mine = watchToSend(k);
  if (mine === null || mine === w.watching) {
    setWatchToSend(k, null);
    setWatchedHere(k, w.watching);
    return { watching: w.watching };
  }
  queueMicrotask(() => void saveWatch(k, mine, null, null));
  return { watching: mine };
};

/** Asks the API whether an open market is on the site's watchlist while its card or panel shows, every minute while the page is in view. */
function useWatch(card: Pick<OpenCard, "id">): Shared<WatchState> {
  const k = card.id;
  const s = useShared(watches, k);
  useEffect(() => {
    const ask = () => watches.ask(k, watchPath(k), readWatch(k));
    ask();
    return apiConfigured ? whileShown(ask) : undefined;
  }, [k]);
  return s;
}

/**
 * Put it on the site's watchlist or take it off, for everyone (a bot check first, either way); kept here and sent
 * later when the API can't take it now, except a pasted market's ("link:"), which reads `other` (only its box sends
 * a kept change, and the box may be closed for good).
 */
async function saveWatch(k: string, on: boolean, by: Where | null, slot: HTMLElement | null) {
  const { got, busy } = watches.get(k);
  if (busy) return;
  const keepHere = () => {
    if (k.startsWith("link:")) {
      setWatchToSend(k, null);
      return watches.set(k, { busy: false, error: WORDS.other, by });
    }
    setWatchedHere(k, on);
    if (apiConfigured) setWatchToSend(k, on);
    watches.set(k, { busy: false, error: null, got: { watching: on, local: true } });
  };
  if (got.local) {
    keepHere();
    // asked at once, so the answer sends this click
    watches.set(k, { misses: 0, at: 0 });
    return watches.ask(k, watchPath(k), readWatch(k), 0);
  }
  watches.set(k, { busy: true, error: null, by });
  const r = on
    ? await apiSend<{ watching: boolean }>("POST", "/api/watch", { story: k }, { bot: "watch", slot })
    : await apiSend<{ watching: boolean }>("DELETE", watchPath(k), {}, { bot: "unwatch", slot });
  if (r.ok && typeof r.data?.watching === "boolean") {
    setWatchToSend(k, null);
    setWatchedHere(k, r.data.watching);
    watches.set(k, { busy: false, got: { watching: r.data.watching } });
  } else if (r.ok || OFFLINE.has(r.code)) keepHere();
  else {
    setWatchToSend(k, null);
    setWatchedHere(k, !on);
    watches.set(k, { busy: false, error: r.words, got: { watching: !on } });
    return r.code;
  }
}

const WATCH = "Watch";

/**
 * "Watch" on an open card's face (`by` "card", the card's question in hidden text) or in its details panel or the
 * Add a market box ("panel", with the bot-check slot under it); "Watching" and "Stop watching" once watched.
 */
function WatchButtons({ card, by, name, onResolved }: { card: Pick<OpenCard, "id">; by: Where; name?: string; onResolved?: () => void }) {
  const id = useId();
  const { got, busy: saving, error: err, by: from } = useWatch(card);
  const error = from !== (by === "card" ? "panel" : "card") ? err : null;
  const pending = useDelayed(saving && from === by);
  const slot = useRef<HTMLSpanElement>(null);
  const focusTo = useRef<HTMLButtonElement>(null);
  const hadFocus = useRef(false);
  // what the market read when it was clicked here: the other state is then that click's result
  const clickedFrom = useRef<boolean | null>(null);
  useFocusAfter(focusTo, !saving, hadFocus, got.watching);
  const fresh = clickedFrom.current !== null && clickedFrom.current !== got.watching;

  const save = (on: boolean) => {
    if (saving) return;
    hadFocus.current = document.activeElement instanceof HTMLButtonElement;
    clickedFrom.current = got.watching;
    void saveWatch(card.id, on, by, by === "card" ? null : slot.current).then((code) => {
      sayWatch(card.id);
      if (code === "resolved") onResolved?.();
    });
  };
  const described = error ? id : undefined;

  return (
    <>
      <div className={by === "card" ? "wl-act" : "wl-act op-watch"} onClick={by === "card" ? stay : undefined}>
        {got.watching ? (
          <>
            <span key="state" className={fresh ? "wl-act-state ro-result" : "wl-act-state"}>
              <CheckIcon className="wl-act-tick" />
              Watching
            </span>
            <Button key="stop" ref={focusTo} variant="invisible" size="small" loading={pending} aria-describedby={described} onClick={(e) => e.detail < 2 && save(false)}>
              Stop watching
              {name && named(name)}
            </Button>
          </>
        ) : (
          <Button
            key="watch"
            ref={focusTo}
            size="small"
            leadingVisual={EyeIcon}
            loading={pending}
            className={fresh ? "ro-btn-key ro-result" : "ro-btn-key"}
            aria-describedby={described}
            onClick={(e) => e.detail < 2 && save(true)}
          >
            {WATCH}
            {name && named(name)}
          </Button>
        )}
        {error && <InlineError id={id}>{error}</InlineError>}
      </div>
      {by === "panel" && <TsSlot slot={slot} />}
    </>
  );
}

/**
 * "Watch" in the details panel and the Add a market box. `onResolved`: Watch was refused because the market has
 * closed with a winner since it was shown (a pasted market's box looks it up again).
 */
export function WatchControl({ card, onResolved }: { card: Pick<OpenCard, "id">; onResolved?: () => void }) {
  return <WatchButtons card={card} by="panel" onResolved={onResolved} />;
}

/** "Watch" on an open card's face. */
export function CardWatch({ card }: { card: OpenCard }) {
  return <WatchButtons card={card} by="card" name={card.question} />;
}
