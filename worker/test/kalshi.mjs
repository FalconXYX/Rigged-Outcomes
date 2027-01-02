// A stand-in for Kalshi's API (KALSHI_URL) for the smoke test's pasted links (test/smoke.mjs kalshiLinks()): any
// prefix P (no dash) has the series P and the events P-ONE (one market settled Yes), P-MANY (dotted tickers: settled
// No, open, determined, settled at 0.5), P-OLD (one archived market, only under /historical) and P-BIG (120: 30
// settled No, 89 open, the last settled Yes; each traded more than the one before), each market's ticker its
// event's plus a suffix. Answers as Kalshi does: /events/<ticker> with its live markets, /markets/<ticker>,
// /historical/markets?event_ticker=, /historical/markets/<ticker> and /series/<ticker>; GET /__fail?on=1 makes it
// answer 503 to everything until /__fail?on=0, and GET /__busy?n=2 makes its next two answers 429.

import { createHash } from "node:crypto";
import { createServer } from "node:http";

export const SETTLED_AT = "2026-12-17T06:46:49.347041Z";
export const kalshiCidOf = (ticker) => `0x${createHash("sha256").update(`kalshi:${ticker}`).digest("hex")}`;

const SHAPES = {
  ONE: [["M", "yes"]],
  MANY: [
    ["T1.5", "no"],
    ["T2.5", "open"],
    ["T3.5", "determined"],
    ["T4.5", "half"],
  ],
  OLD: [["M", "yes"]],
  BIG: Array.from({ length: 120 }, (_, i) => [`M${i}`, i === 119 ? "yes" : i < 30 ? "no" : "open"]),
};
const VALUE = { yes: "1.0000", no: "0.0000", half: "0.5000" };

function market(event, suffix, kind, i) {
  const base = { volume_fp: `${i}.00`, ticker: `${event}-${suffix}`, event_ticker: event, title: `Will ${event} happen?`, yes_sub_title: suffix === "M" ? "Yes" : `Above ${suffix.slice(1)}` };
  if (VALUE[kind]) return { ...base, status: "finalized", settlement_value_dollars: VALUE[kind], settlement_ts: SETTLED_AT };
  return { ...base, status: kind === "open" ? "active" : "determined" };
}

/** The markets of an event ticker, or null when there is no such event. */
function marketsOf(event) {
  const m = /^[A-Z0-9]+-(ONE|MANY|OLD|BIG)$/.exec(event);
  return m ? SHAPES[m[1]].map(([s, kind], i) => market(event, s, kind, i)) : null;
}

export function fakeKalshi(port) {
  let failing = false;
  let busy = 0;
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://x");
    const send = (status, body) => res.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
    const none = () => send(404, { error: { code: "not_found" } });
    if (url.pathname === "/__fail") {
      failing = url.searchParams.get("on") === "1";
      return send(200, { failing });
    }
    if (url.pathname === "/__busy") {
      busy = Number(url.searchParams.get("n"));
      return send(200, { busy });
    }
    if (failing) return send(503, { error: "down" });
    if (busy > 0) {
      busy--;
      return send(429, { error: "too many requests" });
    }
    const old = url.pathname.startsWith("/historical/");
    const [kind, ticker, more] = url.pathname.slice(old ? "/historical/".length : 1).split("/").map(decodeURIComponent);
    if (more !== undefined) return none();
    // an archived event's markets are under /historical alone, every other's in its event and under /markets
    const here = (event) => (event.endsWith("-OLD") === old ? marketsOf(event) : null);
    if (kind === "series" && ticker) return send(200, { series: { ticker, title: "Series: Test?" } });
    if (kind === "events" && ticker) return marketsOf(ticker) ? send(200, { event: { event_ticker: ticker, series_ticker: ticker.split("-")[0], title: `Event ${ticker}?`, markets: here(ticker) ?? [] } }) : none();
    if (kind !== "markets") return none();
    if (!ticker) return old ? send(200, { markets: (here(url.searchParams.get("event_ticker") ?? "") ?? []).slice(0, Number(url.searchParams.get("limit") ?? 100)), cursor: "" }) : none();
    const m = here(ticker.replace(/-[^-]+$/, ""))?.find((x) => x.ticker === ticker);
    return m ? send(200, { market: m }) : none();
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}
