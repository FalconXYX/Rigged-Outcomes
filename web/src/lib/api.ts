// The site's API (worker/: a Cloudflare Worker and its D1 database; the
// shapes below are the contract it shares with watchlist/sync.py and
// docs/BACKEND.md, and docs/DEPLOY.md sets it up). Visitors write three things
// through it: timeline markers, the site's one watchlist of open markets, and
// closed markets added to the main page. The site's own data that the backend
// publishes (the lists, the added markets) is read through lib/data.ts. A
// build without VITE_API_URL and
// VITE_TURNSTILE_SITEKEY makes no call at all, and an API that is down, over its
// free daily limit or slow reads the same: every control still works and
// remembers what this browser did. Nothing here throws.
import { BotError, botToken, type BotAction } from "./turnstile";

const API = (import.meta.env.VITE_API_URL ?? "").trim().replace(/\/+$/, "");
/** The API's base URL ("" when the build has none): lib/data.ts reads the published files from it (/api/data/...). */
export const API_BASE = API;
const SITEKEY = (import.meta.env.VITE_TURNSTILE_SITEKEY ?? "").trim();
/** false: no API in this build (no network calls; the controls keep what this browser did) */
export const apiConfigured = !!API && !!SITEKEY;

const GET_MS = 4000;
const SEND_MS = 15000;

/* ── The contract's shapes (worker/src; watchlist/sync.py mirrors them) ─── */

/**
 * approved: its add run (queued the moment it was added) is adding it; added: it is on the main page; failed: the
 * add run couldn't add it (a visitor may add it again); removed: taken off the main page
 */
export type RequestStatus = "approved" | "added" | "failed" | "removed";
export type PublicRequest = { status: RequestStatus; name: string | null; decided_at: number | null; done_at: number | null };
export type Marker = { id: string; t: number; label: string; source: "manual" | "ai"; created_at: number };

/**
 * A market pasted as a Polymarket link on the home page (GET /api/lookup, worker/src/public.ts lookup): resolved
 * (closed with a winner: Add to main page), open or closed with no result yet (Watch), or void (resolved 50-50).
 * `main`: its page name once on the main page; `story`: what its watch is kept under ("link:<slug>").
 */
export type LinkMarket = {
  slug: string;
  question: string;
  condition_id: string;
  state: "resolved" | "open" | "closed" | "void";
  winner: string | null;
  closed_at: number | null;
  main: string | null;
  request: PublicRequest | null;
  story: string;
  watching: boolean;
};
export type LinkLookup = { event: { slug: string; title: string | null } | null; pick: string | null; markets: LinkMarket[] };

/* ── Words ────────────────────────────────────────────────────────────── */

/**
 * What a visitor reads for each error code (the API's own `message` is never
 * shown to visitors). Anything else, or no answer at all, reads `other`.
 */
export const WORDS: Record<string, string> = {
  limit: "You've reached today's limit. Try again tomorrow.",
  busy: "The site has taken all it can today. Try again tomorrow.",
  bot_check: "The bot check didn't pass. Try again.",
  bot_script: "Couldn't load the bot check. Allow challenges.cloudflare.com and try again.",
  bad_label: "That label can't be used: plain words, no links, up to 40 characters.",
  bad_time: "Pick a time within this market's timeline.",
  full: "This timeline has as many markers as it can hold.",
  timeline_busy: "This timeline can't take more new markers today. Try again tomorrow.",
  duplicate: "That marker is already on this timeline.",
  not_yours: "Markers can only be removed by whoever added them, within 24 hours.",
  unknown_story: "This market has left the list, so it can't be watched.",
  not_listed: "This market is no longer on the list.",
  on_main: "It's already on the main page.",
  add_failed: "Couldn't add this market to the main page.",
  bad_link: "That isn't a link to a Polymarket market.",
  unknown_link: "Polymarket has no market at that link.",
  polymarket_down: "Couldn't reach Polymarket. Try again.",
  not_resolved: "This market hasn't closed with a winner yet.",
  resolved: "This market has closed with a winner. Add it to the main page instead.",
  other: "Couldn't send right now. Try again later.",
};

const wordsFor = (code: string) => WORDS[code] ?? WORDS.other;

/* ── Calls ────────────────────────────────────────────────────────────── */

export type Sent<T> = { ok: true; data: T } | { ok: false; code: string; words: string; message?: string };

type Raw = { status: number; body: unknown } | null;

/** One request: its status and parsed JSON body (null for none), or null when it never got an answer. */
async function call(method: string, path: string, body: unknown, headers: Record<string, string>, ms: number): Promise<Raw> {
  if (!apiConfigured) return null;
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), ms);
  try {
    const res = await fetch(`${API}${path}`, {
      method,
      headers: body === undefined ? headers : { "content-type": "application/json", ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
      credentials: "omit",
      cache: method === "GET" ? "no-cache" : "no-store",
    });
    const text = await res.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        // Cloudflare's own pages (error 1027 when the free daily limit is spent) are HTML
        return { status: res.ok ? 502 : res.status, body: null };
      }
    }
    return { status: res.status, body: parsed };
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

function result<T>(raw: Raw): Sent<T> {
  if (!raw) return { ok: false, code: "network", words: WORDS.other };
  if (raw.status >= 200 && raw.status < 300) return { ok: true, data: raw.body as T };
  const b = (raw.body ?? {}) as { error?: unknown; message?: unknown };
  const code = typeof b.error === "string" ? b.error : "server";
  return { ok: false, code, words: wordsFor(code), message: typeof b.message === "string" ? b.message : undefined };
}

/** GET a visitor endpoint: its JSON, or null on any failure (no API, down, slow, an error status, not JSON). */
export async function apiGet<T>(path: string): Promise<T | null> {
  const raw = await call("GET", path, undefined, {}, GET_MS);
  return raw && raw.status >= 200 && raw.status < 300 && raw.body != null ? (raw.body as T) : null;
}

/** GET a visitor endpoint whose refusals a visitor reads (a pasted link's lookup): its JSON, or the error's code and words. */
export async function apiRead<T>(path: string): Promise<Sent<T>> {
  if (!apiConfigured) return { ok: false, code: "off", words: WORDS.other };
  return result<T>(await call("GET", path, undefined, {}, SEND_MS));
}

/**
 * A visitor write. With `bot`, it first gets a bot-check token (shown in
 * `slot` if Cloudflare asks for a click) and sends it as `token`.
 */
export async function apiSend<T>(
  method: "POST" | "PUT" | "DELETE",
  path: string,
  body?: Record<string, unknown>,
  opts: { bot?: BotAction; slot?: HTMLElement | null; headers?: Record<string, string> } = {},
): Promise<Sent<T>> {
  if (!apiConfigured) return { ok: false, code: "off", words: WORDS.other };
  let payload = body;
  if (opts.bot) {
    try {
      payload = { ...body, token: await botToken(SITEKEY, opts.bot, opts.slot) };
    } catch (e) {
      const code = e instanceof BotError ? e.code : "bot_check";
      return { ok: false, code, words: wordsFor(code) };
    }
  }
  return result<T>(await call(method, path, payload, opts.headers ?? {}, SEND_MS));
}

/* ── What this browser remembers ──────────────────────────────────────── */
// The undo token for each marker this browser added (`ro-undo:<id>`, 24 hours),
// the watchlist as this browser last saw or set it (`ro-watch:<story>`) and a
// watch change it couldn't send yet (`ro-watch-send:<story>`), the closed
// markets on their way to the main page as far as it knows (`ro-req:<cid>`),
// and the markers it couldn't send yet (`ro-markers:<market>`). Storage can be
// off (a private window, blocked site data): then this tab's memory holds them.

const memory = new Map<string, string>();

function storage(kind: "local" | "session"): Storage | null {
  try {
    return kind === "local" ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

export function readKey(key: string, kind: "local" | "session" = "local"): string | null {
  try {
    const v = storage(kind)?.getItem(key);
    if (v != null) return v;
  } catch {
    /* fall through to memory */
  }
  return memory.get(`${kind}:${key}`) ?? null;
}

export function writeKey(key: string, value: string | null, kind: "local" | "session" = "local") {
  const k = `${kind}:${key}`;
  if (value == null) memory.delete(k);
  else memory.set(k, value);
  try {
    const s = storage(kind);
    if (value == null) s?.removeItem(key);
    else s?.setItem(key, value);
  } catch {
    /* memory has it */
  }
}

/** A visitor's own marker can be removed for this long after it was added (the API checks the same). */
export const UNDO_SECONDS = 24 * 3600;

export function saveUndo(id: string, token: string) {
  writeKey(`ro-undo:${id}`, JSON.stringify({ token, at: Math.floor(Date.now() / 1000) }));
}

/** The undo token for a marker this browser added, while it still works; null otherwise. */
export function undoOf(id: string): string | null {
  const raw = readKey(`ro-undo:${id}`);
  if (!raw) return null;
  try {
    const { token, at } = JSON.parse(raw) as { token?: unknown; at?: unknown };
    if (typeof token === "string" && typeof at === "number" && Date.now() / 1000 - at < UNDO_SECONDS) return token;
  } catch {
    /* unreadable: dropped below */
  }
  writeKey(`ro-undo:${id}`, null);
  return null;
}

export const dropUndo = (id: string) => writeKey(`ro-undo:${id}`, null);

export const watchedHere = (story: string) => readKey(`ro-watch:${story}`) === "1";
export const setWatchedHere = (story: string, on: boolean) => writeKey(`ro-watch:${story}`, on ? "1" : null);

/** A watch change made here that the API couldn't take yet (true: watch, false: stop), or null. */
export function watchToSend(story: string): boolean | null {
  const v = readKey(`ro-watch-send:${story}`);
  return v === "1" ? true : v === "0" ? false : null;
}
export const setWatchToSend = (story: string, on: boolean | null) =>
  writeKey(`ro-watch-send:${story}`, on === null ? null : on ? "1" : "0");

/**
 * A closed market on its way to the main page as far as this browser knows: added here (and kept when the API
 * couldn't take it, so it is sent once the API answers), or one the API said was on its way.
 */
export const requestedHere = (cid: string) => readKey(`ro-req:${cid}`) === "1";
export const setRequestedHere = (cid: string, on = true) => writeKey(`ro-req:${cid}`, on ? "1" : null);

/** A market's markers added in this browser that the API hasn't taken yet. */
export function localMarkers<T>(market: string): T[] {
  try {
    const v = JSON.parse(readKey(`ro-markers:${market}`) ?? "[]");
    return Array.isArray(v) ? (v as T[]) : [];
  } catch {
    return [];
  }
}
export const setLocalMarkers = (market: string, events: unknown[]) =>
  writeKey(`ro-markers:${market}`, events.length ? JSON.stringify(events) : null);

/** Answers that mean "the API can't take it right now", as opposed to a refusal a visitor should read. */
export const OFFLINE = new Set(["network", "off", "server", "other"]);
