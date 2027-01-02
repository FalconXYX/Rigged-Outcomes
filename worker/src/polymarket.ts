// A Polymarket link pasted on the home page ("+ Add a market"): the link read (polymarket.com/event/<event>,
// /event/<event>/<market>, /market/<market>), its markets looked up on Gamma (GAMMA_URL, Polymarket's
// gamma-api by default) and read the way the add run and the daily run read them: closed with one winner
// (watchlist.filters.paid_out: UMA's record of the resolution, or a v2 market's own), and a market watched from a
// link is the story "link:<market slug>" (watchlist.sync.link_slug resolves it in the daily run). Every field a
// request records comes from Gamma here, never from the browser. A kalshi.com link is read the same way by
// kalshi.ts, into the same shapes.

import { CONDITION_ID, type Env, apiBase, apiGet, linkParts } from "./lib";

/** The story of a market watched from a pasted link (watchlist.sync.LINK_PREFIX). */
export const LINK_PREFIX = "link:";
/** A Polymarket slug as this Worker accepts one: lower case, digits and dashes (watchlist.sync.LINK_SLUG). */
export const SLUG = /^[a-z0-9][a-z0-9-]{0,249}$/;
const GAMMA = "https://gamma-api.polymarket.com";
/** The markets of one event a lookup lists at most (the link's own market is always among them). */
export const MAX_MARKETS = 100;

export type Link = { event: string | null; market: string | null };

/** A link's event and market slugs, or null for anything but a Polymarket market link. */
export function parseLink(raw: unknown): Link | null {
  const parts = linkParts(raw, ["polymarket.com", "www.polymarket.com"]);
  if (!parts) return null;
  if (!parts.every((p) => SLUG.test(p))) return null;
  if (parts[0] === "event" && (parts.length === 2 || parts.length === 3)) return { event: parts[1], market: parts[2] ?? null };
  if (parts[0] === "market" && parts.length === 2) return { event: null, market: parts[1] };
  return null;
}

/** The market slug of a link story ("link:<slug>"), or null for an Open now card's story. */
export function linkSlug(story: string): string | null {
  if (!story.startsWith(LINK_PREFIX)) return null;
  const slug = story.slice(LINK_PREFIX.length);
  return SLUG.test(slug) ? slug : null;
}

export const linkStory = (slug: string) => `${LINK_PREFIX}${slug}`;

/** A Gamma list field: a JSON-encoded list ("[\"Yes\", \"No\"]") or a list. */
function listOf(v: unknown): unknown[] {
  if (Array.isArray(v)) return v;
  if (typeof v !== "string") return [];
  try {
    const p = JSON.parse(v);
    return Array.isArray(p) ? p : [];
  } catch {
    return [];
  }
}

/** Whether Gamma records the market as resolved: UMA's record, or a v2 market's own (watchlist.filters.paid_out). */
export const isResolved = (m: Record<string, unknown>) =>
  [m.umaResolutionStatus, m.resolutionStatus].some((s) => typeof s === "string" && s.trim().toLowerCase() === "resolved");

/** The outcome a resolved market paid out on (one price of exactly 1), or null (watchlist.filters.paid_out). */
export function winnerOf(m: Record<string, unknown>): string | null {
  if (!isResolved(m)) return null;
  const names = listOf(m.outcomes).map(String);
  const prices = listOf(m.outcomePrices).map(Number);
  if (prices.some((p) => !Number.isFinite(p))) return null;
  const ones = prices.flatMap((p, i) => (p === 1 ? [i] : []));
  return ones.length === 1 && ones[0] < names.length ? names[ones[0]] : null;
}

/** Epoch seconds of a Gamma time ("2026-12-17 06:46:49.347041+00", ISO with Z or an offset, a bare date), or null. */
export function gammaTime(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) && v > 0 ? Math.floor(v) : null;
  if (typeof v !== "string" || !v.trim()) return null;
  let s = v.trim().replace(" ", "T");
  if (/^\d+(\.\d+)?$/.test(s)) return Math.floor(Number(s));
  if (/T\d/.test(s)) {
    s = s.replace(/(\.\d{3})\d+/, "$1").replace(/(T[\d:.]+[+-]\d\d)$/, "$1:00");
    if (/^\d{4}-\d\d-\d\dT[\d:.]+$/.test(s)) s += "Z";
  }
  const t = Date.parse(s);
  return Number.isFinite(t) ? Math.floor(t / 1000) : null;
}

/** "2026-12-17T06:46:49+00:00": the time as the daily run writes a request's `closed` (watchlist.common.iso). */
export const isoUtc = (t: number) => `${new Date(t * 1000).toISOString().slice(0, 19)}+00:00`;

/** What a pasted market is: closed with a winner (Add), still open or closed with no result yet (Watch), or resolved 50-50. */
export type MarketState = "resolved" | "open" | "closed" | "void";

export function stateOf(m: Record<string, unknown>): MarketState {
  if (m.closed !== true) return "open";
  if (winnerOf(m)) return "resolved";
  return isResolved(m) ? "void" : "closed";
}

/** One Gamma market as a lookup reads it, or null when it is no market a visitor can act on (no condition id or question). */
export type GammaMarket = {
  slug: string;
  question: string;
  condition_id: string;
  state: MarketState;
  winner: string | null;
  closed_at: number | null;
  event_slug: string | null;
  event_title: string | null;
  /** Kalshi's markets alone (kalshi.ts) */
  source?: "kalshi";
  url?: string;
};

export function readMarket(m: unknown, event?: { slug?: unknown; title?: unknown } | null): GammaMarket | null {
  if (!m || typeof m !== "object") return null;
  const r = m as Record<string, unknown>;
  const slug = typeof r.slug === "string" ? r.slug.toLowerCase() : "";
  const cid = typeof r.conditionId === "string" ? r.conditionId.toLowerCase() : "";
  const question = typeof r.question === "string" ? r.question.trim().slice(0, 1000) : "";
  if (!SLUG.test(slug) || !CONDITION_ID.test(cid) || !question) return null;
  const ev = event ?? (Array.isArray(r.events) && r.events[0] && typeof r.events[0] === "object" ? (r.events[0] as Record<string, unknown>) : null);
  const evSlug = typeof ev?.slug === "string" && SLUG.test(ev.slug.toLowerCase()) ? ev.slug.toLowerCase() : null;
  return {
    slug,
    question,
    condition_id: cid,
    state: stateOf(r),
    winner: winnerOf(r)?.slice(0, 200) ?? null,
    closed_at: r.closed === true ? gammaTime(r.closedTime) : null,
    event_slug: evSlug,
    event_title: typeof ev?.title === "string" ? ev.title.slice(0, 1000) : null,
  };
}

const gammaGet = (env: Env, path: string) => apiGet(apiBase(env, env.GAMMA_URL, GAMMA), path, "Polymarket");

const enc = encodeURIComponent;

/** A market by its slug, open or closed (as pipeline.polymarket_api.fetch_market asks), or null when Gamma has none. */
export async function fetchMarket(env: Env, slug: string): Promise<GammaMarket | null> {
  const one = await gammaGet(env, `/markets/slug/${enc(slug)}`);
  const own = readMarket(one);
  if (own) return own;
  for (const extra of ["", "&closed=true"]) {
    const list = await gammaGet(env, `/markets?slug=${enc(slug)}${extra}`);
    const m = Array.isArray(list) ? list.map((x) => readMarket(x)).find((x) => x?.slug === slug) : null;
    if (m) return m;
  }
  return null;
}

/** An event by its slug: its title and markets (Gamma's order), or null when Gamma has none. */
export async function fetchEvent(env: Env, slug: string): Promise<{ slug: string; title: string | null; markets: GammaMarket[] } | null> {
  const list = await gammaGet(env, `/events?slug=${enc(slug)}`);
  const ev = Array.isArray(list) ? (list.find((e) => e && typeof e === "object" && String((e as { slug?: unknown }).slug).toLowerCase() === slug) as Record<string, unknown> | undefined) : undefined;
  if (!ev) return null;
  const head = { slug, title: typeof ev.title === "string" ? ev.title : null };
  const markets = (Array.isArray(ev.markets) ? ev.markets : []).map((m) => readMarket(m, head)).filter((m): m is GammaMarket => m !== null);
  return { slug, title: head.title, markets };
}

/** A lookup's answer, from either site. */
export type Looked = {
  event: { slug: string; title: string | null; source?: "kalshi"; url?: string } | null;
  markets: GammaMarket[];
  pick: string | null;
};

/**
 * What a pasted link is about, from Gamma: its event (null for a /market/ link whose market has none) and its
 * markets (MAX_MARKETS at most, the link's own always among them), and the one the link names (`pick`: its
 * market, or an event's only market). null when Polymarket has no market there.
 */
export async function lookupLink(env: Env, link: Link): Promise<Looked | null> {
  if (link.event) {
    const ev = await fetchEvent(env, link.event);
    if (ev && ev.markets.length) {
      let markets = ev.markets.slice(0, MAX_MARKETS);
      let pick = link.market && ev.markets.some((m) => m.slug === link.market) ? link.market : null;
      if (link.market && !pick) {
        const own = await fetchMarket(env, link.market);
        if (own) {
          markets = [own, ...markets.filter((m) => m.slug !== own.slug)].slice(0, MAX_MARKETS);
          pick = own.slug;
        }
      } else if (pick && !markets.some((m) => m.slug === pick)) {
        markets = [ev.markets.find((m) => m.slug === pick)!, ...markets].slice(0, MAX_MARKETS);
      }
      if (!pick && ev.markets.length === 1) pick = ev.markets[0].slug;
      return { event: { slug: ev.slug, title: ev.title }, markets, pick };
    }
    // an event link that names no event Gamma has: it may be a market's own slug (or the market after it)
    const own = await fetchMarket(env, link.market ?? link.event);
    return own ? { event: own.event_slug ? { slug: own.event_slug, title: own.event_title } : null, markets: [own], pick: own.slug } : null;
  }
  const own = await fetchMarket(env, link.market!);
  return own ? { event: own.event_slug ? { slug: own.event_slug, title: own.event_title } : null, markets: [own], pick: own.slug } : null;
}
