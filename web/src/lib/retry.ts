// When the Watchlist's controls ask the API again (views/watchlist/controls.tsx), and what happens to a timeline
// marker this browser keeps until the API takes it (views/timeline/events.tsx). Pure, so test/retry.mjs runs it
// in plain Node: only type imports here.
import type { AddedEvent } from "../types";

/* ── Asking again (controls.tsx) ──────────────────────────────────────── */

/** a state asked for less than this long ago is not asked for again */
export const FRESH_MS = 60_000;
/** each ask in a row the API doesn't answer doubles that wait, up to this */
export const BACKOFF_MS = 16 * 60_000;

/** How long after the last ask to ask again: `every`, longer after `misses` asks in a row the API didn't answer (twice FRESH_MS for each, up to BACKOFF_MS). */
export const askWait = (misses: number, every = FRESH_MS) =>
  misses ? Math.max(every, Math.min(BACKOFF_MS, FRESH_MS * 2 ** misses)) : every;

/** while a market waits (for its add run, or for the API to answer), how often its card checks whether it is time to ask again */
export const TICK_MS = 15_000;

/** for its first QUICK_FOR seconds after the click, a market on its way is asked about every QUICK_MS (an add often ends within a minute) */
export const QUICK_MS = 3_000;
const QUICK_FOR = 120;
/** then every FAST_MS until it has been on its way FAST_FOR seconds, then every minute */
const FAST_MS = 15_000;
const FAST_FOR = 600;
/** once a market has been on its way this long (seconds), it is asked about every SLOW_MS */
const SLOW_AFTER = 3600;
const SLOW_MS = 10 * 60_000;

/** How often to ask about a market on its way since `since` (epoch seconds). */
export function pace(since: number | null | undefined): number {
  const age = since ? Date.now() / 1000 - since : 0;
  return age > SLOW_AFTER ? SLOW_MS : since && age < QUICK_FOR ? QUICK_MS : age < FAST_FOR ? FAST_MS : FRESH_MS;
}

/** How often to look for an added market in the index since its add run added it (`since`): each tick at first. */
export const sitePace = (since: number | null | undefined) =>
  since && Date.now() / 1000 - since < FAST_FOR ? TICK_MS : pace(since);

/* ── Markers waiting to be sent (events.tsx) ──────────────────────────── */

/** A marker added here that the API hasn't taken yet ("ev_" id); `after`: a Toronto day before which it isn't sent again (a daily limit). */
export type Waiting = AddedEvent & { after?: string };

/** Refusals after which a kept marker can never be added (it is dropped); any other leaves it waiting. */
const NEVER = new Set(["duplicate", "bad_label", "bad_time", "bad_request", "full", "unknown_market", "too_large"]);
/** Refusals that last the day (the API's daily limits count Toronto days): the marker waits for the next one. */
const TODAY = new Set(["limit", "busy", "timeline_busy"]);

/** What a waiting marker the API didn't take does (`code`: the refusal's, null for an answer with no marker): dropped, waits for tomorrow, or is sent again on the next ask. */
export const unsent = (code: string | null): "drop" | "tomorrow" | "later" =>
  code !== null && NEVER.has(code) ? "drop" : code !== null && TODAY.has(code) ? "tomorrow" : "later";

export const byTime = (a: AddedEvent, b: AddedEvent) => a.t - b.t;
const shown = ({ id, t, label, source, created_at }: Waiting): AddedEvent => ({ id, t, label, source, created_at });

/** The API's markers and this browser's waiting ones (one the API already has, the same words within a minute, once). */
export function merged(api: AddedEvent[], mine: Waiting[]): AddedEvent[] {
  const same = (a: AddedEvent, b: AddedEvent) => Math.abs(a.t - b.t) <= 60 && a.label.toLowerCase() === b.label.toLowerCase();
  return [...api, ...mine.filter((e) => !api.some((m) => same(m, e))).map(shown)].sort(byTime);
}
