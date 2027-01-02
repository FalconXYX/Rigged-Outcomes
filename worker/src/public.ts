// What any visitor can do, with no sign-in: read and add timeline markers (and undo their own for 24
// hours), put an open market on the site's one watchlist or take it off, and add a closed one to the main
// page (which queues its add run and wakes the step function at once, queue.ts and wake.ts). A market pasted as
// a Polymarket or kalshi.com link on the home page is looked up on that site (polymarket.ts, kalshi.ts), then
// added or watched the same way; Kalshi's only with KALSHI on. Every write carries a Turnstile token (a marker's
// undo carries the token its add returned instead), checked before a daily limit is spent, and may only touch what
// the job listed in the catalog or what the site itself lists at a pasted link; the browser never supplies a
// market's text. The owner, with the job token, lists a market's markers and removes any of them (backend.markers).

import { MARKET_RANGES, MAX_MARKETS } from "./blobs";
import { CONTRACT, toronto } from "./contract";

import {
  BODY,
  CONDITION_ID,
  type Ctx,
  DAY,
  MARKERS_A_DAY_PER_MARKET,
  MARKET_NAME,
  cleanLabel,
  fail,
  json,
  kalshiOn,
  names,
  noContent,
  normSlug,
  now,
  quota,
  randomHex,
  readBody,
  safeEqual,
  sha256hex,
  text,
  turnstile,
  visitorOf,
} from "./lib";
import { TICKER, fetchKalshiMarket, kalshiCid, lookupKalshi, parseKalshiLink } from "./kalshi";
import { isBlocked, levelOf, readBudget } from "./ledger";
import { type GammaMarket, LINK_PREFIX, type Looked, SLUG, fetchMarket, isoUtc, linkSlug, linkStory, lookupLink, parseLink } from "./polymarket";
import { graphJobs, runId } from "./queue";
import { wakeReady } from "./wake";

/** Live markers a market's timeline holds at most. */
const MARKERS_MAX = 60;
/** Pasted-link watches at most, both sites' together: anyone can paste any open market, and the daily run asks about each. */
const LINK_WATCHES_MAX = 500;
const UNDO_TOKEN = /^[0-9a-f]{64}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** The story of a Kalshi market watched from a pasted link: "link:kalshi:<ticker>". */
const KALSHI_LINK = `${LINK_PREFIX}kalshi:`;

/** Whose pasted market a story names, or null for an Open now card's story. */
export function pastedOf(story: string): { site: "Polymarket" | "Kalshi"; slug: string } | null {
  if (story.startsWith(KALSHI_LINK)) {
    const slug = story.slice(KALSHI_LINK.length);
    return TICKER.test(slug) ? { site: "Kalshi", slug } : null;
  }
  const slug = linkSlug(story);
  return slug === null ? null : { site: "Polymarket", slug };
}

/** A story of Kalshi's, which with KALSHI off is as one the catalog does not hold. */
const kalshiStory = (s: string) => s.startsWith("kalshi:") || s.startsWith(KALSHI_LINK);

/**
 * An Open now card's story (up to 200 characters, after "kalshi:" for a Kalshi card), or a pasted market's.
 * Without `kalshi`, Kalshi's forms get no room of their own.
 */
function story(v: unknown, kalshi: boolean): string {
  const s = text(v, "story", (kalshi ? KALSHI_LINK.length : LINK_PREFIX.length) + 250);
  const max = kalshi && s.startsWith("kalshi:") ? 207 : 200;
  if (s.length > max && (kalshi ? pastedOf(s) : linkSlug(s)) === null) fail(400, "bad_request", "story must be a string of 1 to 200 characters.");
  return s;
}

/** A pasted market's slug, as the browser sends it back with its add (polymarket.ts SLUG), or 400. */
function marketSlug(v: unknown): string {
  if (typeof v !== "string" || !SLUG.test(v)) fail(400, "bad_request", "market must be a Polymarket market slug.");
  return v;
}

function conditionId(v: unknown): string {
  const cid = typeof v === "string" ? v.toLowerCase() : "";
  if (!CONDITION_ID.test(cid)) fail(400, "bad_request", "condition_id must be 0x and 64 hex characters.");
  return cid;
}

// ---------- timeline markers ----------

export async function getMarkers({ env, url }: Ctx): Promise<Response> {
  const market = url.searchParams.get("market") ?? "";
  if (!MARKET_NAME.test(market)) fail(400, "bad_request", "market must be a markets.json name.");
  const [listed, rows] = await env.DB.batch([
    env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'market' AND id = ?").bind(market),
    env.DB.prepare(
      "SELECT id, t, label, source, created_at FROM markers WHERE market = ? AND deleted_at IS NULL ORDER BY t, created_at LIMIT ?",
    ).bind(market, MARKERS_MAX),
  ]);
  const isListed = listed.results.length > 0;
  const body = JSON.stringify({ listed: isListed, markers: isListed ? rows.results : [] });
  return new Response(body, { headers: { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=15" } });
}

/**
 * Add a marker, in the order the contract fixes: body, shape (t: an integer from 1.4e9 to 400 days
 * ahead, in the site's US/Eastern-read-as-UTC seconds), label, bot check, catalog, room (60 live), duplicate
 * (the same label, any case, within 60 s of the same time), the daily limits (the visitor's, this market's 20
 * new markers a day from everyone, which is 429 timeline_busy, then the site's), then the insert. The undo
 * token comes back once; only its sha-256 is kept.
 */
export async function addMarker({ req, env }: Ctx): Promise<Response> {
  const body = await readBody(req, BODY.visitor);
  const market = body.market;
  if (typeof market !== "string" || !MARKET_NAME.test(market)) fail(400, "bad_request", "market must be a markets.json name.");
  const t = body.t;
  if (typeof t !== "number") fail(400, "bad_request", "t must be a number (seconds).");
  if (!Number.isInteger(t) || t < 1.4e9 || t > now() + 400 * DAY) fail(400, "bad_time", "t is outside the times a marker can have.");
  const label = cleanLabel(body.label);
  await turnstile(req, env, body.token, "marker");
  const visitor = await visitorOf(req, env);

  const [listed, live, near] = await env.DB.batch([
    env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'market' AND id = ?").bind(market),
    env.DB.prepare("SELECT count(*) AS n FROM markers WHERE market = ? AND deleted_at IS NULL").bind(market),
    env.DB.prepare("SELECT label FROM markers WHERE market = ? AND deleted_at IS NULL AND t BETWEEN ? AND ?").bind(
      market,
      t - 60,
      t + 60,
    ),
  ]);
  if (!listed.results.length) fail(404, "unknown_market", "That market is not on the main page.");
  if (((live.results[0] as { n: number }).n ?? 0) >= MARKERS_MAX) fail(409, "full", `This timeline holds ${MARKERS_MAX} markers.`);
  const lower = label.toLowerCase();
  if ((near.results as { label: string }[]).some((r) => r.label.toLowerCase() === lower)) {
    fail(409, "duplicate", "The same marker is already within a minute of that time.");
  }
  await quota(req, env, "marker", visitor, [
    {
      kind: `marker:${market}`,
      cap: MARKERS_A_DAY_PER_MARKET,
      code: "timeline_busy",
      message: `This timeline takes ${MARKERS_A_DAY_PER_MARKET} new markers a day.`,
    },
  ]);

  const id = crypto.randomUUID();
  const undo = randomHex(32);
  const at = now();
  // The room check again, inside the insert, so two adds at 59 can't both land.
  const added = await env.DB.prepare(
    `INSERT INTO markers (id, market, t, label, source, visitor, undo_sha, created_at)
     SELECT ?1, ?2, ?3, ?4, 'manual', ?5, ?6, ?7
     WHERE (SELECT count(*) FROM markers WHERE market = ?2 AND deleted_at IS NULL) < ?8`,
  )
    .bind(id, market, t, label, visitor, await sha256hex(undo), at, MARKERS_MAX)
    .run();
  if (!added.meta.changes) fail(409, "full", `This timeline holds ${MARKERS_MAX} markers.`);
  return json({ marker: { id, t, label, source: "manual", created_at: at }, undo }, 201);
}

/** Undo one's own marker (X-Undo: the token its add returned), within 24 hours. */
export async function undoMarker({ req, env, params }: Ctx): Promise<Response> {
  const id = params[0];
  const row = UUID.test(id)
    ? await env.DB.prepare("SELECT market, undo_sha, created_at, deleted_at FROM markers WHERE id = ?")
        .bind(id)
        .first<{ market: string; undo_sha: string | null; created_at: number; deleted_at: number | null }>()
    : null;
  if (!row || row.deleted_at !== null) fail(404, "not_found", "No such marker.");
  const token = req.headers.get("x-undo") ?? "";
  const mine =
    UNDO_TOKEN.test(token) && !!row.undo_sha && now() - row.created_at < DAY && (await safeEqual(await sha256hex(token), row.undo_sha));
  if (!mine) fail(403, "not_yours", "Only whoever added a marker can remove it, within 24 hours.");
  await env.DB.prepare("UPDATE markers SET deleted_at = ?, deleted_by = 'visitor' WHERE id = ? AND deleted_at IS NULL")
    .bind(now(), id)
    .run();
  return noContent();
}

/** The owner's list of a market's live markers, read fresh from D1 (job token: python3 -m backend.markers list). */
export async function ownerMarkers({ env, url }: Ctx): Promise<Response> {
  const market = url.searchParams.get("market") ?? "";
  if (!MARKET_NAME.test(market)) fail(400, "bad_request", "market must be a markets.json name.");
  const [listed, rows] = await env.DB.batch([
    env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'market' AND id = ?").bind(market),
    env.DB.prepare(
      "SELECT id, t, label, source, created_at FROM markers WHERE market = ? AND deleted_at IS NULL ORDER BY t, created_at LIMIT ?",
    ).bind(market, MARKERS_MAX),
  ]);
  return json({ market, listed: listed.results.length > 0, markers: rows.results });
}

/**
 * The owner removes any marker (job token: python3 -m backend.markers delete), whoever added it and however
 * long ago: the same as its author's undo, so it leaves the timeline for everyone; deleted_by records 'owner'.
 */
export async function removeMarker({ env, params }: Ctx): Promise<Response> {
  const id = params[0].toLowerCase();
  if (!UUID.test(id)) fail(400, "bad_request", "That is not a marker's id.");
  const row = await env.DB.prepare(
    "UPDATE markers SET deleted_at = ?, deleted_by = 'owner' WHERE id = ? AND deleted_at IS NULL RETURNING market, t, label",
  )
    .bind(now(), id)
    .first<{ market: string; t: number; label: string }>();
  if (!row) fail(404, "not_found", "No marker with that id is on a timeline.");
  return json({ marker: { id, market: row.market, t: row.t, label: row.label } });
}

// ---------- watch: one watchlist for the whole site ----------

const onWatchlist = (env: Ctx["env"], s: string) => env.DB.prepare("SELECT 1 FROM watches WHERE story = ?").bind(s);

/** Whether an open card's market is on the site's watchlist (the same answer for every visitor). */
export async function getWatch({ env, url }: Ctx): Promise<Response> {
  const s = story(url.searchParams.get("story") ?? "", kalshiOn(env));
  if (!kalshiOn(env) && kalshiStory(s)) return json({ listed: false, watching: false });
  const [listed, on] = await env.DB.batch([
    env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'open' AND id = ?").bind(s),
    onWatchlist(env, s),
  ]);
  // a pasted market can always be watched (its watch checked it on its site)
  return json({ listed: listed.results.length > 0 || pastedOf(s) !== null, watching: on.results.length > 0 });
}

/**
 * Put an open card's market on the site's watchlist, for everyone, or a market pasted as a link (its story
 * "link:<market slug>" or "link:kalshi:<ticker>", which its site must have, still without a result: the daily run sends it to the main page
 * once it closes with one, watchlist.sync.story_markets; a resolved one is Add's, 409 resolved). Already on it:
 * nothing changes and no limit is spent.
 */
export async function watch({ req, env }: Ctx): Promise<Response> {
  const body = await readBody(req, BODY.visitor);
  const s = story(body.story, kalshiOn(env));
  const off = !kalshiOn(env) && kalshiStory(s);
  const pasted = off ? null : pastedOf(s);
  await turnstile(req, env, body.token, "watch");
  const visitor = await visitorOf(req, env);
  if (pasted === null) {
    const listed = !off && (await env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'open' AND id = ?").bind(s).first());
    if (!listed) fail(404, "unknown_story", "That market has left the open list.");
  }
  if (await onWatchlist(env, s).first()) return json({ watching: true });
  if (pasted !== null) {
    const links = await env.DB.prepare("SELECT count(*) AS n FROM watches WHERE story LIKE 'link:%'").first<number>("n");
    if ((links ?? 0) >= LINK_WATCHES_MAX) fail(409, "watchlist_full", `The watchlist holds ${LINK_WATCHES_MAX} pasted markets.`);
    await quota(req, env, "lookup", visitor); // a made-up link asks its site too
    const m = await (pasted.site === "Kalshi" ? fetchKalshiMarket : fetchMarket)(env, pasted.slug);
    if (!m) unknownLink(pasted.site);
    // a resolved market comes in only through Add and its own daily limit; a 50-50 one is never added
    if (m.state === "resolved") fail(409, "resolved", "That market has closed with a winner: add it instead.");
    if (m.state === "void") fail(409, "void", "That market has closed with no single winner.");
  }
  await quota(req, env, pasted !== null ? "link_watch" : "watch", visitor);
  await env.DB.prepare("INSERT OR IGNORE INTO watches (story, created_at) VALUES (?, ?)").bind(s, now()).run();
  return json({ watching: true });
}

/**
 * Take a market off the site's watchlist, for everyone: DELETE /api/watch?story=…, with the bot check's token
 * in a JSON body ({"token"}), checked as watch checks its own (action "unwatch") before any limit is spent.
 * Already off: nothing changes and no limit is spent.
 */
export async function unwatch({ req, env, url }: Ctx): Promise<Response> {
  const raw = url.searchParams.get("story") ?? "";
  // Kalshi's forms even with KALSHI off: taking a story off still works
  const s = story(raw, kalshiOn(env) || kalshiStory(raw));
  const body = await readBody(req, BODY.visitor);
  await turnstile(req, env, body.token, "unwatch");
  const visitor = await visitorOf(req, env);
  if (!(await onWatchlist(env, s).first())) return json({ watching: false });
  await quota(req, env, "watch", visitor);
  await env.DB.prepare("DELETE FROM watches WHERE story = ?").bind(s).run();
  return json({ watching: false });
}

// ---------- "Add to main page" ----------

type RequestRow = { status: string; name: string | null; decided_at: number | null; done_at: number | null; note: string | null; slug?: string; winner?: string };

/** The note of an added market's request once it was taken off the main page (backend.site rm: blobs.deleteBlob). */
const TAKEN_OFF = "taken off the main page";
const takenOff = (r: RequestRow) => r.status === "failed" && r.note === TAKEN_OFF;

/**
 * What any visitor may see of a market sent to the main page: its state (approved, added, failed: the job
 * couldn't add it, or removed: taken off the main page) and when it changed.
 */
const publicRequest = (r: RequestRow) => ({ status: takenOff(r) ? "removed" : r.status, name: r.name, decided_at: r.decided_at, done_at: r.done_at });

const REQUEST_ROW = "SELECT status, name, decided_at, done_at, note, slug, winner FROM requests WHERE condition_id = ?";

/** The catalog's closed pick of a condition id; with ?2 = 0 (KALSHI off) a kalshi.com one is not held. */
const CLOSED_PICK = "FROM catalog WHERE kind = 'closed' AND id = ?1 AND (?2 OR json_extract(data, '$.url') NOT LIKE 'https://kalshi.com/%')";

/**
 * A closed market's state for a visitor's card, which open pages ask every 15 seconds while it is on its way.
 * Nothing is restarted from here: the queue retries a step, and the cron's watchdog mends an add left with no run.
 */
export async function getRequest({ env, url }: Ctx): Promise<Response> {
  const cid = conditionId(url.searchParams.get("cid"));
  const [listed, row] = await env.DB.batch([
    env.DB.prepare(`SELECT 1 ${CLOSED_PICK}`).bind(cid, kalshiOn(env) ? 1 : 0),
    env.DB.prepare(REQUEST_ROW).bind(cid),
  ]);
  const r = row.results[0] as RequestRow | undefined;
  return json({ listed: listed.results.length > 0, request: r ? publicRequest(r) : null });
}

function unknownLink(site: "Polymarket" | "Kalshi"): never {
  fail(404, site === "Kalshi" ? "kalshi_unknown_link" : "unknown_link", `${site} has no market at that link.`);
}

/**
 * A pasted market's request fields, from its site (the fields the catalog's closed picks hold, as the daily run
 * sends a watched market's: watchlist.sync.watched_request): it must be the market of `cid`, closed with a winner.
 */
function pastedPick(m: GammaMarket | null, cid: string, site: "Polymarket" | "Kalshi"): Record<string, string> {
  if (!m || m.condition_id !== cid) unknownLink(site);
  if (m.state !== "resolved" || !m.winner || !m.closed_at) fail(409, "not_resolved", "That market has not closed with a winner.");
  return {
    condition_id: cid,
    slug: m.slug,
    question: m.question,
    url: m.url ?? `https://polymarket.com/event/${m.event_slug ?? m.slug}`,
    winner: m.winner,
    closed: isoUtc(m.closed_at),
    day: toronto(m.closed_at).day,
  };
}

/**
 * Add a closed pick to the main page: it is recorded as approved at once and its add run is made in the same
 * batch (add.fetch, the whale batches, add.export: docs/BACKEND.md), then the add lane is woken after
 * the answer, so the market is on the main page within minutes with no site rebuild (the page name comes from
 * the slug there, add_market.page_name). One row per market: an existing one comes back as it is (200, spending
 * nothing and making nothing), except one the job could not add (failed, not one taken off the main
 * page), which is approved again with a run of its own, like a new add, unless it is too large to ever add (409
 * add_failed). While the month's share of the budget blocks adds a new one is 429 busy. The question, links and dates are
 * copied from the catalog's pick, or for a market pasted as a link (`market`: its slug, with its condition id) read
 * from its site (pastedPick): Kalshi's when the condition id is the hash of `market` in capitals.
 */
export async function addRequest({ req, env, waitUntil, clock }: Ctx): Promise<Response> {
  const body = await readBody(req, BODY.visitor);
  const cid = conditionId(body.condition_id);
  const ticker = kalshiOn(env) && typeof body.market === "string" && TICKER.test(body.market) ? body.market : null;
  const kalshi = ticker !== null && cid === (await kalshiCid(ticker.toUpperCase()));
  const pasted = body.market === undefined ? null : kalshi ? ticker : marketSlug(body.market);
  await turnstile(req, env, body.token, "request");
  const visitor = await visitorOf(req, env);

  const [existing, pick] = await env.DB.batch([
    env.DB.prepare(REQUEST_ROW).bind(cid),
    env.DB.prepare(`SELECT slug, data ${CLOSED_PICK}`).bind(cid, kalshiOn(env) ? 1 : 0),
  ]);
  const old = existing.results[0] as RequestRow | undefined;
  if (old && (old.status !== "failed" || takenOff(old))) return json({ request: publicRequest(old) });
  // over the add run's limits (backend/add_steps.py's notes): another try would only read it all again
  if (/^too (many|large) /.test(old?.note ?? "")) fail(409, "add_failed", "That market is too large to add.");
  // the save of a finished add refuses past this (blobs.commitBlob): say so before a run is spent on it
  const stored = await env.DB.prepare("SELECT count(*) AS n FROM job_blobs WHERE name > ? AND name < ?")
    .bind(...MARKET_RANGES.record)
    .first<number>("n");
  if ((stored ?? 0) >= MAX_MARKETS) fail(409, "main_full", `The main page holds ${MAX_MARKETS} added markets.`);
  const p = pick.results[0] as { slug: string; data: string } | undefined;
  let d: Record<string, string>;
  if (p) d = JSON.parse(p.data) as Record<string, string>;
  else if (pasted !== null) {
    await quota(req, env, "lookup", visitor, [], await clock()); // a made-up link asks its site too
    d = pastedPick(await (kalshi ? fetchKalshiMarket : fetchMarket)(env, pasted), cid, kalshi ? "Kalshi" : "Polymarket");
  } else fail(404, "not_listed", "That market is no longer on the closed list.");
  const onMain = await env.DB.prepare("SELECT 1 FROM catalog WHERE kind = 'market' AND slug = ?").bind(normSlug(d.slug)).first();
  if (onMain) fail(409, "on_main", "That market is already on the main page.");
  const at = await clock();
  // the month's share alone: it stays low for weeks, while a heavy day's stop ends at midnight and the add waits
  const used = readBudget(await env.DB.prepare("SELECT value FROM settings WHERE key = 'budget'").first<string>("value"));
  if (isBlocked(levelOf(used.cpu_ms_30d, used.gb_ms_30d, used.invocations_30d, 0, 0), "add.fetch")) fail(429, "busy", "The month's compute for adds is used up.");
  await quota(req, env, "request", visitor, [], at);

  const slot = `${cid}:${at}`;
  const run = runId("add", slot);
  const [added] = await env.DB.batch([
    old
      ? env.DB.prepare(
          `UPDATE requests SET status = 'approved', name = NULL, note = NULL, done_at = NULL, decided_at = ?2, run_id = ?4
           WHERE condition_id = ?1 AND status = 'failed' AND coalesce(note, '') != ?3`,
        ).bind(cid, at, TAKEN_OFF, run)
      : env.DB.prepare(
          `INSERT INTO requests (condition_id, slug, question, url, winner, closed, day, status, requested_at, decided_at, run_id)
           VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, 'approved', ?8, ?8, ?9) ON CONFLICT (condition_id) DO NOTHING`,
        ).bind(cid, d.slug, d.question, d.url, d.winner, d.closed, d.day, at, run),
    // the run only when this click made the request approved with it (a click racing this one makes none)
    env.DB.prepare(
      `INSERT INTO runs (id, kind, slot, state, meta, created_at, deadline)
       SELECT ?1, 'add', ?2, 'queued', json_object('condition_id', ?3), ?4, ?5
       WHERE EXISTS (SELECT 1 FROM requests WHERE condition_id = ?3 AND status = 'approved' AND run_id = ?1)
       ON CONFLICT DO NOTHING`,
    ).bind(run, slot, cid, at, at + CONTRACT.schedule.add_run_s),
    // the request row's slug and winner, so add.fetch needn't read the whole work list for them
    graphJobs(env, "add", [run], at, { slug: old?.slug ?? d.slug, winner: old?.winner ?? d.winner }),
  ]);
  if (added.meta.changes) waitUntil(wakeReady(env, at, { only: ["add"], handler: true }));
  const row = await env.DB.prepare(REQUEST_ROW).bind(cid).first<RequestRow>();
  return json({ request: publicRequest(row!) }, 201);
}

// ---------- a pasted link: "+ Add a market" on the home page ----------

/** Each link's answer from its site, kept 60 s in this isolate (a visitor's states are always read fresh from D1). */
const LOOKUP_CACHE = new Map<string, { at: number; got: Looked | null }>();
const LOOKUP_MS = 60_000;

/**
 * GET /api/lookup?link=<a Polymarket or kalshi.com link>: its event and markets as that site has them (polymarket.ts
 * lookupLink, kalshi.ts lookupKalshi; Kalshi's carry `source` and `url`),
 * each with what the site holds of it: `main`, its page name once on the main page; `request`, its add (the
 * public shape GET /api/request gives); `story` and `watching`, its watch. `pick` is the market the link names
 * (or an event's only market). 400 bad_link for anything but a market link on polymarket.com (or, with KALSHI on,
 * kalshi.com), 404 unknown_link (kalshi_unknown_link) when the site has nothing there, 502 polymarket_down
 * (kalshi_down) when it does not answer. Every answer spends one of the
 * day's lookups, a kept one too: it still reads the states of up to 100 markets from D1.
 */
export async function lookup({ req, env, url }: Ctx): Promise<Response> {
  // an <img> or script on another site would spend its visitors' lookups: browsers mark such requests themselves
  if (req.headers.has("sec-fetch-site") && !names(env.ALLOWED_ORIGINS).includes(req.headers.get("origin") ?? "")) fail(403, "bad_origin", "Lookups are for the site's own pages.");
  const raw = url.searchParams.get("link");
  const ticker = kalshiOn(env) ? parseKalshiLink(raw) : null;
  const link = ticker === null ? parseLink(raw) : null;
  if (ticker === null && !link) fail(400, "bad_link", "That is not a link to a market on polymarket.com.");
  await quota(req, env, "lookup", await visitorOf(req, env));
  // a Polymarket key always holds "|", which no ticker does
  const key = link ? `${link.event ?? ""}|${link.market ?? ""}` : `kalshi:${ticker}`;
  let hit = LOOKUP_CACHE.get(key);
  // fresh: the "+ Add a market" box after Watch was refused as resolved, which must not get the minute-old copy
  if (!hit || Date.now() - hit.at > LOOKUP_MS || url.searchParams.has("fresh")) {
    hit = { at: Date.now(), got: link ? await lookupLink(env, link) : await lookupKalshi(env, ticker!) };
    if (LOOKUP_CACHE.size > 200) LOOKUP_CACHE.clear();
    LOOKUP_CACHE.set(key, hit);
  }
  const got = hit.got;
  if (!got) unknownLink(link ? "Polymarket" : "Kalshi");
  const storyOf = (m: GammaMarket) => (m.source ? `${KALSHI_LINK}${m.slug}` : linkStory(m.slug));
  const each = (f: (m: GammaMarket) => string) => JSON.stringify(got.markets.map(f));
  const [reqs, watched, main] = await env.DB.batch([
    env.DB.prepare("SELECT condition_id, status, name, decided_at, done_at, note FROM requests WHERE condition_id IN (SELECT value FROM json_each(?))").bind(
      each((m) => m.condition_id),
    ),
    env.DB.prepare("SELECT story FROM watches WHERE story IN (SELECT value FROM json_each(?))").bind(each(storyOf)),
    env.DB.prepare("SELECT id, slug FROM catalog WHERE kind = 'market' AND slug IN (SELECT value FROM json_each(?))").bind(each((m) => m.slug)),
  ]);
  const rows = new Map((reqs.results as (RequestRow & { condition_id: string })[]).map((r) => [r.condition_id, r]));
  const on = new Set((watched.results as { story: string }[]).map((r) => r.story));
  const pages = new Map((main.results as { id: string; slug: string }[]).map((r) => [r.slug, r.id]));
  return json({
    event: got.event,
    pick: got.pick,
    markets: got.markets.map((m) => {
      const r = rows.get(m.condition_id);
      return {
        slug: m.slug,
        question: m.question,
        condition_id: m.condition_id,
        state: m.state,
        winner: m.winner,
        closed_at: m.closed_at,
        main: pages.get(m.slug) ?? null,
        request: r ? publicRequest(r) : null,
        story: storyOf(m),
        watching: on.has(storyOf(m)),
        ...(m.source && { source: m.source, url: m.url }),
      };
    }),
  });
}
