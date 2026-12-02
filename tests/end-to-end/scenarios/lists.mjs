// The Watchlist's two lists after a real daily run, through the whole stack (tests/end-to-end/stack.mjs): the Worker's
// cron makes today's daily run (at any hour: before 04:00 Toronto the Worker's clock is moved to 04:00 first), the
// local Vercel runs its steps (live Polymarket and Google News; Gemini is the harness's stand-in, which answers no
// model request), and the site reads what it publishes from the Worker.
//
// Before the run the stack holds the seed's Recently closed lists (window lists of the closed list's
// upsets.WINDOW_DAYS days, which the seed prints, each holding the closes of its days; one list a day up to
// yesterday's, one of them as an older count published it with 5 picks, on the newest day before yesterday's window
// whose window has 5: seed.py --crowd), the weak picks in yesterday's window first, two at most, so yesterday's list
// has room for a final "not a case" check of one more market of that window, on no list (seed.py --unlikely), and
// yesterday's Open now list with its cards (seed.py --open-days-ago 1), as the site always has an earlier list, so
// today's list shows its "Updated" time even with no card. Then:
//
//   three       Recently closed: every list the run published is a window list (window_days the seed's
//               WINDOW_DAYS, window_from WINDOW_DAYS - 1 days before its day: the day itself for one-day lists) of
//               at most 3 picks, none an unlikely case ("not a case"), and none for today; the run made
//               yesterday's list, with room left, and the unlikely market is on no list; the list an older count
//               published with 5 now has 3 (the page shows 3 cards for it); the page opens on the newest list, its
//               header names the list's days ("markets closed Nov 25", "Nov 23–25" for a longer window); every card
//               of it and of the crowded list shows its close date, a day of its list
//   links       every card the page opens with, Recently closed and Open now, links to its market on Polymarket in
//               a new tab (lib/scenario.mjs polymarketLinks)
//   toronto     with the browser in Tokyo and in UTC, every page (home, a market, the Watchlist)
//               shows Toronto days and times ("ET") and never "UTC"; Open now's "Updated" time is the run's in
//               Toronto; the daily run's day is Toronto's
//
//   node tests/end-to-end/scenarios/lists.mjs [--port-base 9560] [--state DIR] [--shots DIR] [--wait MIN]
//                                             [--headed] [--verbose] [--keep]
//
// The daily run takes a while (its Open now walk and news searches are real). Prints a table and exits 0 when
// every scenario passed.

import { tmpdir } from "node:os";
import { join } from "node:path";
import { launch } from "../lib/browser.mjs";
import { secs, sleep } from "../lib/proc.mjs";
import { Report, norm, polymarketLinks, runLine } from "../lib/scenario.mjs";
import { dayShift, toronto } from "../lib/toronto.mjs";
import { parseArgs, stackOptions, startStack } from "../stack.mjs";

const args = parseArgs(process.argv.slice(2));
// the crowded list is on a day before yesterday's window, whose two weak picks at most leave its list room; 12 days
// give the seed room to find a day whose window has 5 markets it can use
const opts = stackOptions({ "port-base": 9560, picks: 2, cards: 2, crowd: 5, days: 12, unlikely: true, "open-days-ago": 1, daily: true, ...args, quiet: !args.verbose });
opts.cron = false; // the scenario starts the cron itself, just before the daily run
const WAIT_MS = Number(args.wait ?? 30) * 60_000; // the daily run took about 6 min in watch and score on 2026-11-21
const report = new Report("lists", args.shots ?? join(tmpdir(), "e2e-shots", "lists"));
const say = (s) => report.say(s);

/** The page's text has no "UTC"; returns the lines that have it. */
async function utcLines(page) {
  const t = await page.locator("body").innerText().catch(() => "");
  return t.split("\n").filter((l) => /\bUTC\b/.test(l)).map(norm);
}

/** A list's days as the page's header writes them (WatchlistPage's spanOf): "Nov 25" for a list of one day, "Nov 23–25"
 * for a longer window, "Oct 30 – Nov 1" across a month's end. */
function spanText(d) {
  const f = (x) => new Date(`${x}T12:00:00Z`).toLocaleString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  const from = d.window_from && d.window_from < d.day ? d.window_from : null;
  if (!from) return f(d.day);
  return from.slice(0, 7) === d.day.slice(0, 7) ? `${f(from)}–${Number(d.day.slice(8, 10))}` : `${f(from)} – ${f(d.day)}`;
}

/** "Nov 19, 04:31 ET" for epoch seconds, as the site writes Toronto stamps. */
function stampET(epoch) {
  const f = new Intl.DateTimeFormat("en-US", { timeZone: "America/Toronto", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const p = Object.fromEntries(f.formatToParts(new Date(epoch * 1000)).map((x) => [x.type, x.value]));
  return `${p.month} ${p.day}, ${p.hour}:${p.minute} ET`;
}

let stack;
let browser;
const t0 = Date.now();
try {
  say(`starting a stack on ports ${opts.portBase}-${opts.portBase + 3}`);
  stack = await startStack(opts);
  const crowd = stack.seed.picks.filter((p) => p.crowd);
  const crowdDay = crowd[0]?.day;
  say(`stack ready in ${secs(t0)} s; crowded day ${crowdDay ?? "none"} (${crowd.length} picks)`);

  browser = await launch({ headed: !!args.headed });
  const tokyo = await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "Asia/Tokyo" });
  const page = await tokyo.newPage();
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(String(e)));

  // the daily run: the Worker's clock at 04:00 Toronto or later, then the cron from now on, as Cloudflare fires it
  const { id: daily, day, skew } = await stack.dailyRun();
  const runAt = Date.now();
  stack.cron.start();
  await stack.tick();
  say(`the daily run ${daily} is made${skew > 60_000 ? ` (the Worker's clock moved ${Math.round(skew / 60_000)} min ahead, to 04:00 Toronto)` : ""}; waiting for it to end (up to ${WAIT_MS / 60_000} min)`);
  let last = "";
  const progress = setInterval(async () => {
    const got = await stack.run(daily).catch(() => null);
    const line = got ? got.jobs.map((j) => `${j.kind}:${j.state}`).join(" ") : "";
    if (line !== last) say(`  ${line}`);
    last = line;
  }, 15_000);
  let why = "";
  const end = await stack.waitRun(daily, { ms: WAIT_MS }).catch((e) => ((why = e.message), null));
  clearInterval(progress);
  const runText = await runLine(stack, daily, runAt + skew); // the run's times are the Worker's
  say(runText);
  if (!end) throw new Error(`the daily run did not end (${why}): ${runText}`);

  // three: window lists of at most 3 picks, never an unlikely case, yesterday's made, the crowded one cut to 3
  {
    const closed = await fetch(`${stack.urls.api}/api/data/closed.json`).then((r) => r.json());
    const lists = closed.days ?? [];
    const yesterday = dayShift(day, -1); // a run makes the list of its day's day before (today's closes wait)
    const W = stack.seed.window_days; // the closed list's upsets.WINDOW_DAYS, as seed.py printed it
    const firstOf = (d) => dayShift(d, -(W - 1)); // a list's window_from: the first day it holds
    const wrong = [];
    if (!Number.isInteger(W) || W < 1) wrong.push(`the seed gave no window length (${W})`);
    if (closed.rules?.window_days !== W) wrong.push(`the published rules say ${closed.rules?.window_days ?? "?"} day(s), the closed list ${W}`);
    for (const d of lists) {
      const n = (d.picks ?? []).length;
      if (n > 3) wrong.push(`${d.day} has ${n} picks`);
      if (d.window_days !== W || d.window_from !== firstOf(d.day)) wrong.push(`${d.day} covers ${d.window_from ?? "?"} (${d.window_days ?? "?"} days)`);
      const unlikely = (d.picks ?? []).filter((p) => p.verdict === "not a case" && !p.watched).length;
      if (unlikely) wrong.push(`${d.day} shows ${unlikely} unlikely case(s)`);
      if (d.day >= day) wrong.push(`a list for ${d.day}, not over yet`);
    }
    const made = lists.find((d) => d.day === yesterday);
    const madeOn = made?.counted_at ? toronto(Date.parse(made.counted_at) / 1000).day : null;
    // the seed's "not a case" market of yesterday's window: a list padded with unlikely cases would show it, as
    // yesterday's has room (two weak picks at most in its window)
    const unlikely = stack.seed.unlikely;
    const unlikelyOn = unlikely ? lists.filter((d) => (d.picks ?? []).some((p) => p.condition_id === unlikely.condition_id)).map((d) => d.day) : [];
    const weakIn = stack.seed.picks.filter((p) => p.day >= firstOf(yesterday) && p.day <= yesterday).length;
    const room = !!made && (made.picks ?? []).length < 3 && weakIn <= 2;
    const crowded = lists.find((d) => d.day === crowdDay)?.picks?.length ?? null;
    // the page as a person opens it: the newest list, its window in the header, each card's close date
    await page.goto(`${stack.urls.site}#/watchlist`);
    await page.reload(); // a fresh load, so the page reads the lists the run published
    await page.locator(".wl-closed article.cl-card, .wl-closed .cl-empty").first().waitFor({ timeout: 60_000 });
    await sleep(1500);
    const picker = await page.locator(".wl-closed select[aria-label=Day]").inputValue().catch(() => null);
    const header = norm(await page.locator(".wl-closed .cl-meta").innerText().catch(() => ""));
    // the header's days, compared case-blind (the label's style writes them in capitals): "Nov 25" for a one-day
    // list, "Nov 23–25" (across a month's end "Oct 30 – Nov 1") for a longer window
    const span = header.match(/markets closed ([A-Z][a-z]{2} \d{1,2}(?:–\d{1,2}| – [A-Z][a-z]{2} \d{1,2})?)/i)?.[1] ?? null;
    const dates = await page.locator(".wl-closed article.cl-card:not(.op-card) time.cl-closed").evaluateAll((ts) => ts.map((t) => t.getAttribute("datetime")));
    const cards = await page.locator(".wl-closed article.cl-card:not(.op-card)").count();
    const newest = lists[0];
    const spanOk = !!span && !!newest && span.toUpperCase() === spanText(newest).toUpperCase();
    const within = (d, xs) => !!d && xs.every((x) => x >= d.window_from && x <= d.day);
    const inWindow = !!newest && dates.length === cards && within(newest, dates);
    let shown = null;
    let crowdDates = [];
    if (crowdDay) {
      await page.goto(`${stack.urls.site}#/watchlist?day=${crowdDay}`);
      await page.locator("article.cl-card:not(.op-card)").first().waitFor({ timeout: 60_000 });
      await sleep(1500);
      shown = await page.locator("article.cl-card:not(.op-card)").count();
      crowdDates = await page.locator("article.cl-card:not(.op-card) time.cl-closed").evaluateAll((ts) => ts.map((t) => t.getAttribute("datetime")));
    }
    // the crowded list's cards too, so the close dates are checked on a list with cards whatever yesterday held
    const crowdIn = crowdDates.length === shown && within(lists.find((d) => d.day === crowdDay), crowdDates);
    report.row(
      "Recently closed: window lists of at most 3",
      `every published list is a window list of the closed list's ${W ?? "?"} day(s) with at most 3 picks and no unlikely case, none for today; the run made yesterday's, with room left, and the seeded "not a case" market of its window is on no list; the list an older count published with 5 has 3 (3 cards on the page); the page opens on the newest list and names its days; each card of it and of the crowded list shows a close date of its list`,
      `published: ${lists.map((d) => `${d.day} (${d.window_from ?? "?"} on) ${(d.picks ?? []).length}`).join(", ")}${wrong.length ? `; wrong: ${wrong.join("; ")}` : ""}; ` +
        `yesterday's (${yesterday}) ${made ? `made on ${madeOn}, ${(made.picks ?? []).length} pick(s), ${weakIn} weak pick(s) seeded in its window` : "missing"}; ` +
        `the unlikely market ${unlikely ? `${unlikely.slug} (closed ${unlikely.day}) on ${unlikelyOn.join(", ") || "no list"}` : "not seeded"}; crowded ${crowdDay}: ${crowded} published, ${shown} on the page with close dates ${crowdDates.join(", ") || "none"}; ` +
        `the page opened on ${picker}, header "${header}" (its days ${newest ? `"${spanText(newest)}"` : "?"}), ${cards} card(s) with close dates ${dates.join(", ") || "none"}`,
      lists.length > 0 && !wrong.length && !!made && madeOn === day && !!unlikely && room && !unlikelyOn.length && crowded === 3 && shown === 3 &&
        picker === newest?.day && spanOk && inWindow && crowdIn,
    );
    if (shown !== 3 || !inWindow || !crowdIn || !spanOk) await report.shot(page, "three");
  }

  // links: each card of both lists links to its market on Polymarket, in a new tab (the page as it opens, and the
  // crowded list, which has 3 closed cards whatever yesterday's holds)
  {
    const seen = [];
    let closedCards = 0;
    const wrong = [];
    for (const [what, hash] of [["the page as it opens", "#/watchlist"], ...(crowdDay ? [[crowdDay, `#/watchlist?day=${crowdDay}`]] : [])]) {
      await page.goto(`${stack.urls.site}${hash}`);
      await page.reload();
      await page.locator(".wl-closed article.cl-card, .wl-closed .cl-empty").first().waitFor({ timeout: 60_000 });
      await sleep(1500);
      const got = await polymarketLinks(page, stack);
      closedCards += got.closed;
      seen.push(`${what}: ${got.closed} closed and ${got.open} open card(s), ${got.market} open on a market's own page`);
      wrong.push(...got.wrong.map((w) => `${what}: ${w}`));
    }
    report.row(
      "every card links to its market on Polymarket",
      'each Recently closed and Open now card shows "Polymarket ↗", opening in a new tab: a closed pick\'s own market, an open card\'s market its question names (its event\'s page for a whole event or a card from before)',
      `${seen.join("; ")}; ${wrong.length ? `wrong: ${wrong.join("; ")}` : "every link right"}`,
      closedCards > 0 && !wrong.length,
    );
    if (wrong.length) await report.shot(page, "links");
  }

  // toronto: no UTC anywhere, times in ET, in Tokyo and in UTC
  {
    const notes = [];
    let ok = true;
    const open = await fetch(`${stack.urls.api}/api/data/open.json`).then((r) => r.json());
    const days = open.days ?? [];
    notes.push(`open.json held ${days.length} day(s)${days.length ? `: ${days.map((d) => `${d.day} ${d.status} with ${(d.cards ?? []).length} card(s)`).join(", ")}` : ""}`);
    // the list's day was updated at its run_at (a day not updated today shows the newest updated day's, as
    // OpenNow.tsx does; or, when the day is older, the last run's time): Toronto's clock
    const shown = days[0]?.status === "not updated today" ? (days.find((d) => d.status === "updated") ?? days[0]) : days[0];
    const stamps = [shown?.run_at, open.generated_at].filter(Boolean).map((x) => stampET(Date.parse(x) / 1000));
    for (const tz of ["Asia/Tokyo", "UTC"]) {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: tz });
      const p = await ctx.newPage();
      const pages = [
        ["home", "#/", "a.mc-link"],
        ["market", "#/m/fired", "h1.market-title"],
        ["watchlist", "#/watchlist", "article.cl-card"],
      ];
      for (const [what, hash, sel] of pages) {
        await p.goto(`${stack.urls.site}${hash}`);
        await p.locator(sel).first().waitFor({ timeout: 60_000 });
        await sleep(1500);
        const bad = await utcLines(p);
        notes.push(`${tz} ${what}: ${bad.length ? `UTC in "${bad.slice(0, 2).join(" | ")}"` : "no UTC"}`);
        ok &&= !bad.length;
      }
      const body = norm(await p.locator("body").innerText());
      // the label's style writes it in capitals: compared case-blind
      const updated = body.match(/Updated ([A-Z][a-z]{2} \d{1,2}, \d{2}:\d{2} ET)/i)?.[1] ?? null;
      notes.push(`${tz} Open now "Updated ${updated}" (the run's Toronto time: ${stamps.join(" or ")})`);
      ok &&= !!updated && stamps.map((x) => x.toUpperCase()).includes(updated.toUpperCase());
      await ctx.close();
    }
    const runDay = (await stack.run(daily))?.run;
    const torontoDay = runDay ? toronto(runDay.created_at).day : null;
    notes.push(`the daily run's day ${day}, the Toronto day it was made on ${torontoDay}`);
    ok &&= torontoDay === day;
    report.row("days and times on screen are Toronto time with no UTC", 'a browser in Tokyo or in UTC sees Toronto days and times ("ET") on every page and never "UTC"; the run\'s day is Toronto\'s', notes.join("; "), ok);
  }
  if (page.errors.length) report.row("no page errors", "none", page.errors.slice(0, 3).join(" | "), false);
} catch (e) {
  report.row("lists (setup)", "the stack and the daily run", `stopped: ${e.stack ?? e.message}`.slice(0, 800), false);
} finally {
  await browser?.close().catch(() => {});
  if (args.keep && stack) {
    report.uncap();
    say(`the stack keeps running (site ${stack.urls.site}); Ctrl-C stops it`);
  } else await stack?.stop({ keepState: report.rows.some((r) => !r.pass) });
}
if (!args.keep) report.finish();
