// A kalshi.com link pasted on the home page, read as polymarket.ts reads a Polymarket one and into the same shapes:
// its event and markets looked up on Kalshi (KALSHI_URL, Kalshi's public API by default). Question, address, state
// and winner follow pipeline/kalshi_api.as_market and watchlist.filters.paid_out, which the add run and the daily
// run read them with. A market's slug is its ticker in lower case; its condition id the hash of the ticker.

import { type Env, apiBase, apiGet, linkParts, sha256hex } from "./lib";
import { type GammaMarket, type Looked, MAX_MARKETS, type MarketState, gammaTime } from "./polymarket";

/** A Kalshi ticker in lower case, as a link, a slug and a watched story hold it: dots allowed. */
export const TICKER = /^[a-z0-9][a-z0-9.-]{0,249}$/;
const KALSHI = "https://external-api-read.kalshi.com/trade-api/v2";

/** The ticker a link ends in (its event's, or its market's), or null for anything but a kalshi.com market link. */
export function parseKalshiLink(raw: unknown): string | null {
  const parts = linkParts(raw, ["kalshi.com", "www.kalshi.com"]);
  if (!parts || parts[0] !== "markets" || parts.length < 2 || parts.length > 4) return null;
  const last = parts[parts.length - 1];
  return TICKER.test(last) ? last : null;
}

/** A Kalshi market's condition id (kalshi_api.condition_id): the ticker as Kalshi returns it. */
export const kalshiCid = async (ticker: string) => `0x${await sha256hex(`kalshi:${ticker}`)}`;

type Row = Record<string, unknown>;

/** A period a market's words name: "before Jan 1, 2027", "by June 30, 2027", "in 2026" (kalshi_api.PERIOD). */
const MONTH = "january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec";
const PERIOD = new RegExp(`\\b(on or before|in or before|before|by|in)\\s+(?:(${MONTH})\\.?(?:\\s+(\\d{1,2}))?,?\\s+)?(20\\d\\d)(?![-/]?\\d)`, "gi");
const ONE_PERIOD = new RegExp(`^(?:${PERIOD.source})$`, "i");
const MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");

/** The end of the latest period `text` names, or null (kalshi_api._deadline, in plain dates). */
function deadline(text: string): number | null {
  const ends: number[] = [];
  for (const [, word, month, day, year] of text.matchAll(PERIOD)) {
    const w = word.toLowerCase();
    if (w === "in" ? day : w !== "before" && !day) continue;
    const mon = month ? MONTHS.indexOf(month.slice(0, 3).toLowerCase()) + 1 : 0;
    const d = Number(day ?? 1);
    const at = Date.UTC(Number(year), (mon || 1) - 1, d);
    if (new Date(at).getUTCDate() !== d) continue; // no such day
    // "in" ends as the next month or year starts; "by" and "on or before" take the day in
    ends.push(w === "in" ? Date.UTC(Number(year), mon || 12) : w === "before" ? at : at + 86_400_000);
  }
  return ends.length ? Math.max(...ends) : null;
}

const str = (v: unknown) => (typeof v === "string" ? v : "");

/** The object under `key` in Kalshi's answer at `path`, or null when Kalshi has none. */
async function one(env: Env, path: string, key: string): Promise<Row | null> {
  const got = (await apiGet(apiBase(env, env.KALSHI_URL, KALSHI), path, "Kalshi")) as Row | null;
  const v = got?.[key];
  return v && typeof v === "object" ? (v as Row) : null;
}

async function seriesOf(env: Env, event: Row | null): Promise<Row | null> {
  const s = str(event?.series_ticker);
  return s ? one(env, `/series/${encodeURIComponent(s)}`, "series") : null;
}

/** The market's page on kalshi.com, as kalshi_api.as_market writes it. */
function pageUrl(eventTicker: string, event: Row | null, series: Row | null): string {
  const title = str(series?.title).toLowerCase().replace(/[^\p{L}\p{N}_\s-]/gu, "").split(/\s+/).filter(Boolean).join("-");
  return "https://kalshi.com/markets/" + [str(event?.series_ticker), title, eventTicker].filter(Boolean).map((p) => p.toLowerCase()).join("/");
}

/** Finalized at 1 or 0 is a winner, at another value none; closed and not yet settled waits; the rest are open. */
export function settled(m: Row): { state: MarketState; winner: string | null } {
  const status = str(m.status);
  const value = str(m.settlement_value_dollars);
  if (status === "finalized" && value && Number.isFinite(Number(value))) {
    const yes = Math.round(Number(value) * 1e4) / 1e4;
    return yes === 1 || yes === 0 ? { state: "resolved", winner: yes ? "Yes" : "No" } : { state: "void", winner: null };
  }
  return { state: ["closed", "determined", "disputed", "amended", "finalized"].includes(status) ? "closed" : "open", winner: null };
}

async function readKalshi(m: Row, event: Row | null, series: Row | null): Promise<GammaMarket | null> {
  const ticker = str(m.ticker);
  const slug = ticker.toLowerCase();
  let question = str(m.title) || str(event?.title);
  const name = str(m.yes_sub_title);
  // "Yes", or the title's own deadline again, tells a reader nothing
  const repeats = name.toLowerCase() === "yes" || (ONE_PERIOD.test(name) && deadline(name) !== null && deadline(name) === deadline(question));
  // whole words: "2" is not in "2026"
  const said = new RegExp(`(?<![\\p{L}\\p{N}_])${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_])`, "iu");
  if (name && !repeats && !said.test(question)) question = `${question}: ${name}`;
  question = question.trim().slice(0, 1000);
  if (!TICKER.test(slug) || !question) return null;
  const eventTicker = str(m.event_ticker);
  return {
    slug,
    question,
    condition_id: await kalshiCid(ticker),
    ...settled(m),
    closed_at: str(m.status) === "finalized" ? gammaTime(m.settlement_ts) : null,
    event_slug: eventTicker.toLowerCase() || null,
    event_title: str(event?.title).slice(0, 1000) || null,
    source: "kalshi",
    url: pageUrl(eventTicker, event, series),
  };
}

/** A market by its slug, live or archived, or null when Kalshi has none. */
export async function fetchKalshiMarket(env: Env, slug: string): Promise<GammaMarket | null> {
  const name = encodeURIComponent(slug.toUpperCase());
  const m = (await one(env, `/markets/${name}`, "market")) ?? (await one(env, `/historical/markets/${name}`, "market"));
  if (!m) return null;
  const event = await one(env, `/events/${encodeURIComponent(str(m.event_ticker))}`, "event");
  return readKalshi(m, event, await seriesOf(env, event));
}

/** Archived markets one lookup asks for: far more than an event has, and still under the answer's size limit. */
const ARCHIVED = 500;

/** Which of a large event's markets a lookup keeps: the winners first, then those still without a result. */
const rank = (m: Row) => {
  const { state, winner } = settled(m);
  return winner === "Yes" ? 0 : state === "open" || state === "closed" ? 1 : 2;
};
const traded = (m: Row) => Number(m.volume_fp) || 0;

/**
 * What a pasted Kalshi link is about, as polymarket.ts lookupLink: the event the ticker names with its markets, or
 * else the market it names, which is then the pick. A link names no market of its event, so past MAX_MARKETS the
 * ones to add or watch are kept (rank), the most traded first. null when Kalshi has neither.
 */
export async function lookupKalshi(env: Env, slug: string): Promise<Looked | null> {
  const name = encodeURIComponent(slug.toUpperCase());
  const event = await one(env, `/events/${name}?with_nested_markets=true`, "event");
  let markets: GammaMarket[] = [];
  if (event) {
    // the archive, always: an event can have markets in both places
    const [old, series] = await Promise.all([
      apiGet(apiBase(env, env.KALSHI_URL, KALSHI), `/historical/markets?event_ticker=${name}&limit=${ARCHIVED}`, "Kalshi"),
      seriesOf(env, event),
    ]);
    const byTicker = new Map<string, Row>();
    for (const list of [event.markets, (old as Row | null)?.markets]) {
      for (const m of Array.isArray(list) ? (list as Row[]) : []) if (!byTicker.has(str(m?.ticker))) byTicker.set(str(m?.ticker), m);
    }
    const rows = [...byTicker.values()];
    if (rows.length > MAX_MARKETS) rows.sort((x, y) => rank(x) - rank(y) || traded(y) - traded(x));
    const read = await Promise.all(rows.slice(0, MAX_MARKETS).map((m) => readKalshi(m, event, series)));
    markets = read.filter((m): m is GammaMarket => m !== null);
  }
  const own = markets.length ? null : await fetchKalshiMarket(env, slug);
  if (own) markets = [own];
  const first = markets[0];
  if (!first) return null;
  return {
    event: first.event_slug ? { slug: first.event_slug, title: first.event_title, source: "kalshi", url: first.url } : null,
    markets,
    pick: markets.length === 1 ? first.slug : null,
  };
}
