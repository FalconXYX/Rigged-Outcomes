// A stand-in for Polymarket's Gamma API (GAMMA_URL) for the smoke test's pasted links (test/smoke.mjs links()):
// any prefix p has the events p-one (one market that resolved Yes the way a v2 market records it), p-onmain (the
// same, for a market already on the main page), p-open (one open market), p-many (resolved No under UMA's record,
// open, closed with no result yet, resolved 50-50) and p-big (120 open markets), each market's slug its event's
// plus a suffix, its condition id a new-style one (34 hex characters, then zeros) made from its slug. Answers as
// Gamma does: /events?slug=, /markets/slug/<slug> (404 when none) and /markets?slug=; GET /__fail?on=1 makes it
// answer 503 to everything until /__fail?on=0, and GET /__asked counts what it was asked.

import { createHash } from "node:crypto";
import { createServer } from "node:http";

export const CLOSED_AT = "2026-12-17 06:46:49.347041+00";
export const cidOf = (slug) => `0x${createHash("sha256").update(slug).digest("hex").slice(0, 34)}${"0".repeat(30)}`;

const SHAPES = {
  one: [["m", "yes"]],
  onmain: [["m", "yes"]],
  open: [["m", "open"]],
  many: [
    ["a", "no"],
    ["b", "open"],
    ["c", "pending"],
    ["v", "void"],
  ],
  big: Array.from({ length: 120 }, (_, i) => [`m${i}`, "open"]),
};

function market(slug, kind) {
  const base = { slug, conditionId: cidOf(slug), question: `Will ${slug} happen?`, outcomes: '["Yes", "No"]', volumeNum: 82815.6 };
  const closed = { closed: true, closedTime: CLOSED_AT };
  if (kind === "yes") return { ...base, ...closed, outcomePrices: '["1", "0"]', resolutionStatus: "resolved", umaResolutionStatuses: [], version: "v2" };
  if (kind === "no") return { ...base, ...closed, outcomePrices: '["0", "1"]', umaResolutionStatus: "resolved" };
  if (kind === "pending") return { ...base, ...closed, outcomePrices: '["0.97", "0.03"]', umaResolutionStatus: "proposed" };
  if (kind === "void") return { ...base, ...closed, outcomePrices: '["0.5", "0.5"]', umaResolutionStatus: "resolved" };
  return { ...base, closed: false, outcomePrices: '["0.4", "0.6"]' };
}

/** The stand-in's event for a slug (its markets carry no events list, as in Gamma's /events), or null. */
export function eventOf(slug) {
  const m = /^(.+)-(one|onmain|open|many|big)$/.exec(slug);
  if (!m) return null;
  return { id: "1", slug, title: `Event ${slug}?`, markets: SHAPES[m[2]].map(([s, kind]) => market(`${slug}-${s}`, kind)) };
}

/** The stand-in's market for a slug (with its event, as in Gamma's /markets), or null. */
export function marketOf(slug) {
  const m = /^(.+)-([a-z0-9]+)$/.exec(slug);
  const ev = m && eventOf(m[1]);
  const x = ev?.markets.find((y) => y.slug === slug);
  return x ? { ...x, events: [{ id: ev.id, slug: ev.slug, title: ev.title }] } : null;
}

export function fakeGamma(port) {
  let failing = false;
  const asked = [];
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://x");
    const send = (status, body) => res.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
    if (url.pathname === "/__fail") {
      failing = url.searchParams.get("on") === "1";
      return send(200, { failing });
    }
    if (url.pathname === "/__asked") return send(200, asked);
    asked.push(`${url.pathname}${url.search}`);
    if (failing) return send(503, { error: "down" });
    const slug = url.searchParams.get("slug") ?? "";
    if (url.pathname === "/events") return send(200, eventOf(slug) ? [eventOf(slug)] : []);
    const one = /^\/markets\/slug\/([^/]+)$/.exec(url.pathname);
    if (one) {
      const m = marketOf(decodeURIComponent(one[1]));
      return m ? send(200, m) : send(404, { type: "not found error", error: "id not found" });
    }
    if (url.pathname === "/markets") return send(200, marketOf(slug) ? [marketOf(slug)] : []);
    return send(404, { error: "not found" });
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}
