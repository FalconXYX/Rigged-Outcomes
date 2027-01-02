// npm run unit: the Worker's pure pieces, in a second and with no Worker running: the wake-up signature (the
// contract's test vector), the error retry waits, the budget levels, Toronto time across a
// change of clocks, the daily limits' day, the bot check's site and action, a visitor's address hashed, where wake-ups may go, and a pasted Polymarket or kalshi.com link read. src/ is bundled with the esbuild that
// comes with wrangler. Exits 1 on any failed check.

import { build } from "esbuild";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const entry = `
export { sign, wakeHeader, stepUrl } from "./src/wake";
export { levelOf, readBudget, blockedText, capsOf } from "./src/ledger";
export { retryDelay } from "./src/queue";
export { cleanLabel, limitDay, daysBefore, turnstile, visitorOf } from "./src/lib";
export { CONTRACT, toronto, torontoAt, hhmm } from "./src/contract";
export { watch, addRequest, pastedOf } from "./src/public";
export { parseKalshiLink, kalshiCid, settled, fetchKalshiMarket } from "./src/kalshi";
export { parseLink, linkSlug, linkStory, winnerOf, stateOf, gammaTime, isoUtc, readMarket } from "./src/polymarket";
`;
const out = await build({ stdin: { contents: entry, resolveDir: ROOT, loader: "ts" }, bundle: true, format: "esm", platform: "neutral", write: false });
const m = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString("base64")}`);

let passed = 0;
const failed = [];
const check = (name, ok, detail) => {
  if (ok) passed++;
  else {
    failed.push(name);
    console.log(`FAIL ${name}${detail === undefined ? "" : `\n     ${JSON.stringify(detail)}`}`);
  }
};

// the wake-up's signature: the same vector as tests/test_backend_contract.py
const sig = await m.sign("test-wake-secret", 1795078800, "main", "0123456789abcdef");
check("wake: the contract's test vector", sig === "20ef9719fc110b70bbb7dd2f327e5b4e0c3d07117b936549707287c366a7304a", sig);
const header = await m.wakeHeader("test-wake-secret", "news", 1795078800, "0123456789abcdef");
check("wake: the header is v1,<ts>,<lane>,<nonce>,<sig>", /^v1,1795078800,news,0123456789abcdef,[0-9a-f]{64}$/.test(header), header);
check("wake: another lane signs differently", header.split(",")[4] !== sig);

// an error's retry: min(30 × 2^(attempt−1), 1800) plus 0..15 s
const waits = (a) => Array.from({ length: 200 }, () => m.retryDelay(a));
const w1 = waits(1);
const w6 = waits(8);
check("retry: the first waits 30 to 45 s", w1.every((s) => s >= 30 && s <= 45) && new Set(w1).size > 5, [Math.min(...w1), Math.max(...w1)]);
check("retry: the fifth waits 480 to 495 s", waits(5).every((s) => s >= 480 && s <= 495));
check("retry: capped at 1800 + 15 s", w6.every((s) => s >= 1800 && s <= 1815), [Math.min(...w6), Math.max(...w6)]);

// budget levels: the share of the month, or today's own caps
const B = m.CONTRACT.budget;
check("budget: nothing used is ok", m.levelOf(0, 0, 0, 0, 0) === "ok");
check("budget: half the CPU is tight", m.levelOf(B.cpu_ms_month * 0.5, 0, 0, 0, 0) === "tight");
check("budget: 65% of the GB-hours is low", m.levelOf(0, B.gb_ms_month * 0.65, 0, 0, 0) === "low");
check("budget: 80% of the invocations is stop", m.levelOf(0, 0, B.invocations_month * 0.8, 0, 0) === "stop");
check("budget: 20 CPU-minutes in one day is stop", m.levelOf(0, 0, 0, 1_200_000, 0) === "stop" && m.levelOf(0, 0, 0, 1_199_999, 0) === "ok");
check("budget: 30 GB-hours in one day is stop", m.levelOf(0, 0, 0, 0, 108_000_000) === "stop");
check("budget: none saved reads as ok, computed at 0", m.readBudget(null).level === "ok" && m.readBudget("{bad").computed_at === 0);
check("budget: a saved one reads back", m.readBudget(JSON.stringify({ level: "low", cpu_ms_30d: 5 })).cpu_ms_30d === 5);
check("budget: an unknown level reads as ok", m.readBudget(JSON.stringify({ level: "panic" })).level === "ok");
check("budget: blocked kinds as the claim's text", m.blockedText("ok") === "" && m.blockedText("low").startsWith(",add.fetch,") && m.blockedText("stop") === null);
check("budget: caps per level", m.capsOf("ok").add_whales_day === 800 && m.capsOf("tight").open_reads === 15 && m.capsOf("low").catchup === false);

// Toronto time: 04:00 is 09:00 UTC in winter and 08:00 UTC in summer, and a day is 23 or 25 hours on a change
const utc = (s) => Date.parse(s) / 1000;
check("toronto: 04:00 in winter is 09:00 UTC", m.torontoAt("2026-11-20", "04:00") === utc("2026-11-20T09:00:00Z"));
check("toronto: 04:00 in summer is 08:00 UTC", m.torontoAt("2027-03-15", "04:00") === utc("2027-03-15T08:00:00Z"));
check("toronto: 09:30 the day clocks go forward", m.torontoAt("2027-03-14", "09:30") === utc("2027-03-14T13:30:00Z"));
check("toronto: 04:00 the day clocks go back", m.torontoAt("2026-11-01", "04:00") === utc("2026-11-01T09:00:00Z"));
const at = m.toronto(utc("2026-11-20T04:59:00Z"));
check("toronto: 04:59 UTC is still the day before, 23:59", at.day === "2026-11-19" && at.minutes === 23 * 60 + 59, at);
check("toronto: midnight Toronto starts the day", m.toronto(utc("2026-11-20T05:00:00Z")).day === "2026-11-20");
check("toronto: a Toronto day that is a UTC day later", m.toronto(utc("2027-07-01T03:30:00Z")).day === "2027-06-30");
check("days: the day before, across a month", m.daysBefore("2026-12-01", 1) === "2026-11-30" && m.daysBefore("2027-03-01", 29) === "2027-01-31");
check("days: hh:mm", m.hhmm("04:00") === 240 && m.hhmm("12:00") === 720);

// the daily limits count per Toronto day (X-Test-Day stands in only with DEV=on)
const req = (h = {}) => new Request("https://x/", { headers: h });
check("limits: the Toronto day", m.limitDay(req(), { DEV: "off" }, utc("2026-11-20T04:00:00Z")) === "2026-11-19");
check("limits: X-Test-Day with DEV=on", m.limitDay(req({ "x-test-day": "t-1" }), { DEV: "on" }, 0) === "t-1");
check("limits: X-Test-Day ignored with DEV off", m.limitDay(req({ "x-test-day": "t-1" }), { DEV: "off" }, utc("2026-11-20T12:00:00Z")) === "2026-11-20");

// the bot check as production runs it: the right site and action pass, another site's or another action's token does not
const strict = { TURNSTILE_SECRET: "s", TURNSTILE_STRICT: "on", TURNSTILE_HOSTNAMES: "parthjain.ca" };
const said = async (hostname, action) => {
  globalThis.fetch = async () => Response.json({ success: true, hostname, action });
  return m.turnstile(req(), strict, "token", "marker").then(() => "passes", (e) => e.code);
};
const bot = [await said("parthjain.ca", "marker"), await said("evil.example", "marker"), await said("parthjain.ca", "watch")];
check("bot check: this site and this action only", bot.join() === "passes,bot_check,bot_check", bot);
const who = await m.visitorOf(req({ "cf-connecting-ip": "203.0.113.7" }), { DEV: "off", VISITOR_SALT: "salt" });
check("visitors: an address is kept as a hash only", /^[0-9a-f]{32}$/.test(who), who);

// a marker's label: words in any language, nothing blank, stacked or wide enough to run over the chart
const refused = (s) => {
  try {
    m.cleanLabel(s);
    return false;
  } catch (e) {
    return e.code === "bad_label";
  }
};
const fine = ["Strikes reported", "Tiếng Việt: không kích", "ضَرَبَاتٌ", "न्यूज़ रिपोर्ट", "ข่าวที่นี่", "שָׁלוֹם", "日本語ニュース", "👨‍👩‍👧 fine", "❤️", "5️⃣", "🇨🇦", "50% off… 3½"];
check("labels: ordinary words pass", !fine.some(refused), fine.filter(refused));
const spoil = ["\u3164", "\u2800", "\uFE0F", "\u200D\u200D", "\uFDFD".repeat(40), "\u{12242}", "A" + "\u0335".repeat(39)];
check("labels: blank, stacked or very wide ones don't", spoil.every(refused), spoil.map(refused));

// where wake-ups go: https in production, only a local address with DEV=on, nowhere without a secret
const env = (url, dev, secret = "s") => ({ STEP_URL: url, DEV: dev, WAKE_SECRET: secret });
check("step: production https", m.stepUrl(env("https://rigged-outcomes.vercel.app/api/step", "off")) === "https://rigged-outcomes.vercel.app/api/step");
check("step: production never http", m.stepUrl(env("http://127.0.0.1:9601/api/step", "off")) === null);
check("step: DEV=on only a local one", m.stepUrl(env("http://127.0.0.1:9601/api/step", "on")) !== null && m.stepUrl(env("https://rigged-outcomes.vercel.app/api/step", "on")) === null);
check("step: no secret, no wake-ups", m.stepUrl(env("https://rigged-outcomes.vercel.app/api/step", "off", "")) === null);

// a pasted Polymarket link: the three shapes of a market's address on polymarket.com, nothing else
const L = (s) => JSON.stringify(m.parseLink(s));
const ev = "trump-vetoes-epstein-files-transparency-act-ii-by";
check("link: an event", L(`https://polymarket.com/event/${ev}`) === JSON.stringify({ event: ev, market: null }), L(`https://polymarket.com/event/${ev}`));
check("link: an event and its market", L(`https://polymarket.com/event/${ev}/some-market-2026`) === JSON.stringify({ event: ev, market: "some-market-2026" }));
check("link: a market", L("https://polymarket.com/market/some-market") === JSON.stringify({ event: null, market: "some-market" }));
check("link: www, no scheme, a query, a fragment, a trailing slash and capitals", [
  `https://www.polymarket.com/event/${ev}/`,
  `polymarket.com/event/${ev}?tid=1797`,
  `https://polymarket.com/event/${ev}#comments`,
  `  HTTPS://Polymarket.com/EVENT/${ev.toUpperCase()}  `,
].every((s) => m.parseLink(s)?.event === ev), [`polymarket.com/event/${ev}?tid=1797`].map(L));
check("link: anything else is no link", [
  "", "  ", null, 42, "https://polymarket.com/", "https://polymarket.com/event/", `https://evil.com/event/${ev}`,
  `https://polymarket.com.evil.com/event/${ev}`, `https://user:pw@polymarket.com/event/${ev}`, `https://polymarket.com:8443/event/${ev}`,
  `javascript:alert(1)//polymarket.com/event/${ev}`, `ftp://polymarket.com/event/${ev}`, `https://polymarket.com/profile/${ev}`,
  `https://polymarket.com/event/${ev}/a/b`, "https://polymarket.com/event/bad%20slug", "https://polymarket.com/event/-x",
  `https://polymarket.com/event/${"a".repeat(251)}`, `https://polymarket.com/event/a b`,
].every((s) => m.parseLink(s) === null), ["", "https://polymarket.com/event/-x"].map(L));
check("link: a story of its own", m.linkStory("some-market") === "link:some-market" && m.linkSlug("link:some-market") === "some-market");
check("link: an Open now story is no link story", m.linkSlug("trump meet with gadi eisenkot") === null && m.linkSlug("link:Bad Slug") === null && m.linkSlug("link:") === null);

// the winner, as the add run reads it (watchlist.filters.paid_out): UMA's record or a v2 market's own, one price of 1
const gm = (o) => ({ outcomes: '["Yes", "No"]', outcomePrices: '["1", "0"]', closed: true, ...o });
check("winner: UMA's record", m.winnerOf(gm({ umaResolutionStatus: "resolved" })) === "Yes");
check("winner: a v2 market's own record", m.winnerOf(gm({ resolutionStatus: "resolved", umaResolutionStatuses: [], version: "v2" })) === "Yes");
check("winner: No", m.winnerOf(gm({ umaResolutionStatus: "resolved", outcomePrices: ["0", "1"] })) === "No");
check("winner: none for 50-50, proposed, unreadable prices", [
  gm({ umaResolutionStatus: "resolved", outcomePrices: '["0.5", "0.5"]' }), gm({ umaResolutionStatus: "proposed" }), gm({}),
  gm({ resolutionStatus: "resolved", outcomePrices: "not json" }), gm({ resolutionStatus: "resolved", outcomePrices: '["x", "1"]' }),
].every((x) => m.winnerOf(x) === null));
check("state: resolved, open, closed, void", m.stateOf(gm({ resolutionStatus: "resolved" })) === "resolved" && m.stateOf(gm({ closed: false })) === "open" &&
  m.stateOf(gm({ umaResolutionStatus: "proposed" })) === "closed" && m.stateOf(gm({ umaResolutionStatus: "resolved", outcomePrices: '["0.5", "0.5"]' })) === "void");
check("time: Gamma's closedTime", m.gammaTime("2026-12-17 06:46:49.347041+00") === 1797490009, m.gammaTime("2026-12-17 06:46:49.347041+00"));
check("time: ISO, an offset, epoch, a bare date, nothing", m.gammaTime("2026-12-17T06:46:49Z") === 1797490009 && m.gammaTime("2026-12-17T01:46:49-05:00") === 1797490009 &&
  m.gammaTime(1797490009) === 1797490009 && m.gammaTime("1797490009") === 1797490009 && m.gammaTime("2026-12-17") === 1797465600 && m.gammaTime("soon") === null && m.gammaTime(null) === null);
check("time: written as the daily run writes it", m.isoUtc(1797490009) === "2026-12-17T06:46:49+00:00");
const cidV2 = "0x01e160b39dfd114b9a700c0df25eb5aa5a000000000000000000000000000000";
const read = m.readMarket({ slug: "Trump-Vetoes-X", conditionId: cidV2.toUpperCase().replace("0X", "0x"), question: " Trump vetoes it? ", closed: true, closedTime: "2026-12-17 06:46:49.347041+00",
  outcomes: '["Yes", "No"]', outcomePrices: '["1", "0"]', resolutionStatus: "resolved", events: [{ slug: "trump-vetoes-x-by", title: "Trump vetoes X by...?" }] });
check("market: read from Gamma, the new condition ids too", read?.slug === "trump-vetoes-x" && read.condition_id === cidV2 && read.question === "Trump vetoes it?" && read.state === "resolved" &&
  read.winner === "Yes" && read.closed_at === 1797490009 && read.event_slug === "trump-vetoes-x-by", read);
check("market: none without a condition id or a question", m.readMarket({ slug: "x", conditionId: "0x12", question: "Q?" }) === null && m.readMarket({ slug: "x", conditionId: cidV2, question: "" }) === null && m.readMarket(null) === null);

// a pasted kalshi.com link ends in the ticker; the condition id is kalshi_api.condition_id's
const K = (s) => m.parseKalshiLink(s);
check("kalshi link: an event's, a market's and a short one", [
  "https://kalshi.com/markets/kxfeddecision/fed-meeting/kxfeddecision-27jan", "kalshi.com/markets/kxfeddecision/KXFEDDECISION-27JAN?x=1#y", "https://www.kalshi.com/markets/kxfeddecision-27jan/",
].every((s) => K(s) === "kxfeddecision-27jan") && K("https://kalshi.com/markets/kxhighny/highest-temperature/kxhighny-26nov15-b51.5") === "kxhighny-26nov15-b51.5");
check("kalshi link: anything else is no link", [
  "", null, "https://kalshi.com/", "https://kalshi.com/markets", "https://kalshi.com/events/kxfed", "https://kalshi.com/markets/a/b/c/d", "https://evil.com/markets/kxfed",
  "https://kalshi.com.evil.com/markets/kxfed", "https://user@kalshi.com/markets/kxfed", "https://kalshi.com/markets/-x", "https://kalshi.com/markets/a%20b", "https://polymarket.com/markets/kxfed",
].every((s) => K(s) === null));
for (const [ticker, want] of [
  ["KXFEDDECISION-27JAN-C26", "0x0f7de3d9fdab2415145f5cf701529f1a63eb61de40d061785abb3b90f83ad93f"],
  ["KXHIGHNY-26NOV15-B51.5", "0xe74b6423043fb6b81359ef15e798513594dc916e7b1fb5ea190d9a670182d2df"],
  ["KXHIGHNY-26NOV15-T56", "0x87cd1e444cf5e88bfd2973aa77c705bb1fa18dee4e2540ea821bf4e08695eca3"],
]) check(`kalshi: ${ticker}'s condition id is python's`, (await m.kalshiCid(ticker)) === want);
const P = (s) => JSON.stringify(m.pastedOf(s));
check("pasted: whose market a story names", P("link:some-market") === '{"site":"Polymarket","slug":"some-market"}' && P("link:kalshi:kxa-1.5") === '{"site":"Kalshi","slug":"kxa-1.5"}');
check("pasted: a card's story is none", [P("kalshi:some story"), P("some story"), P("link:kalshi:Bad"), P("link:kalshi:")].every((x) => x === "null"));
const S = (status, value) => Object.values(m.settled({ status, settlement_value_dollars: value })).join();
check("kalshi state: finalized at 1, 0 or between", S("finalized", "1.0000") === "resolved,Yes" && S("finalized", "0.0000") === "resolved,No" && S("finalized", "0.5000") === "void,");
check("kalshi state: closed and not settled, and open", ["closed", "determined", "disputed", "amended"].every((s) => S(s) === "closed,") && S("finalized", "") === "closed," && S("active") === "open," && S("initialized") === "open,");

// a sub-title that only repeats the title's deadline is left off the question, as kalshi_api.as_market does
for (const [title, name, want] of [
  ["Out before Jan 1, 2027?", "Before 2027", "Out before Jan 1, 2027?"],
  ["Delivered before 2026?", "Before 2028", "Delivered before 2026?: Before 2028"],
  ["Will Above 5 happen?", "Above 5", "Will Above 5 happen?"],
  ["Who wins in 2026?", "2", "Who wins in 2026?: 2"],
]) {
  globalThis.fetch = async (url) => Response.json(String(url).includes("/markets/") ? { market: { ticker: "KXA", title, yes_sub_title: name } } : {});
  const q = (await m.fetchKalshiMarket({}, "kxa"))?.question;
  check(`kalshi question: "${title}" with "${name}"`, q === want, q);
}

// the site's two totals are refused before a lookup, a daily limit or a run is spent on the click
globalThis.fetch = async () => Response.json({ success: true });
const full = async (handler, body) => {
  const statement = (sql) => ({
    bind() {
      return this;
    },
    async first() {
      if (/count\(\*\).*FROM watches/.test(sql)) return 500;
      if (/count\(\*\).*FROM job_blobs/.test(sql)) return 200;
      if (/^SELECT 1 FROM watches/.test(sql)) return null;
      throw new Error(`past the limit: ${sql}`);
    },
  });
  const DB = { prepare: statement, batch: async (all) => all.map(() => ({ results: [] })) };
  const r = new Request("https://x/", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  return handler({ req: r, env: { DB, DEV: "off", VISITOR_SALT: "salt", TURNSTILE_SECRET: "s", TURNSTILE_STRICT: "off" } }).then(() => "passes", (e) => e.code ?? e.message);
};
const w = await full(m.watch, { story: "link:some-market", token: "t" });
check("watch: 500 pasted links is the most", w === "watchlist_full", w);
const a = await full(m.addRequest, { condition_id: `0x${"1".repeat(64)}`, token: "t" });
check("add: 200 added markets is the most", a === "main_full", a);

console.log(`${passed}/${passed + failed.length} checks passed (unit)`);
process.exit(failed.length ? 1 : 0);
