// Open now waiting for a free model, through the whole stack (tests/end-to-end/stack.mjs). Before an Open now step
// sends its model its first real request, it sends one tiny request (the probe, "Reply with the word ok."); while
// the model is busy the step leaves the queue as a `waiting` later and comes back 10 minutes later, never pausing
// the model lane. The step readings only rank: a step model that never comes free leaves the list to be made without
// them; only the "already out" checks must finish, else the day keeps its last cards. The Gemini stand-in answers
// each model as the group's models file says (py/sitecustomize.py, stack.models()): Open now's probe and prompts by
// mode (free, busy, slow N, free-for N, refused), everything else (the closed list) as always. Each group's stack has
// the seed's Open now cards on yesterday's list, each filed with a person's names (seed.py --named), so the daily
// run has step readings and "already out" checks to ask. Nothing is run by hand after a click: the cron, the
// wake-ups and the Worker's clock do the work, the clock moved only where a group says so.
//
//   later     (base+0)   real time, about 45 min, wallet scores on: Gemma busy, flash-lite free. Recently closed
//                        publishes on time, its picks sent to the catalog before Open now's first check, and shows
//                        on the page left open; open.read waits outside Vercel (gate:open.read busy, 503 with
//                        Retry-After 30, its next check 600 s on, a `waiting` later, the model lane not paused, no
//                        step prompt while busy); "+ Add to main page" during the wait lands within 5 min and
//                        wallets.score runs in the background; "Watch this market" clicked in a second browser
//                        within a second of that add lands too; Vercel refusing the next 3 wake-ups does not lose
//                        the next check (within 15 min of its time); the page left open shows yesterday's list with
//                        no hedging words; Gemma free again: the next check (about 10 min on) reads, step prompts
//                        only after it, open.out checks flash-lite once, the run ends within 15 min; the page left
//                        open shows today's list by itself within 6 min of open.publish, a reload at once, "Updated"
//                        the run's start in Toronto time with the browser in Tokyo and in UTC; the report and
//                        backend.status say how long Open now waited
//   partway   (base+4)   clock moves, about 20 min: Gemma free for 2 prompts, then busy: 2 readings stored, the step
//                        waits ("busy part way"); the Worker down for 2 minutes during the wait; Gemma free and the
//                        clock at the next check: only the readings still missing are asked, none twice, and the
//                        day is "updated"
//   allday    (base+8)   clock moves, about 25 min: Gemma never answers within 30 s, so every check is busy; the
//                        clock at 5 minutes before the step stops waiting (2 hours after its first check, long
//                        before the 23:00 deadline: the step readings only rank): the next check is set for the
//                        stop; at the stop open.read gives up (gave_up, its steps_down WAITED_OUT); open.out runs on
//                        flash-lite; the day is "updated", made without a step reading (1 to 3 cards, at least one
//                        of them a seeded named candidate, no card's place a new step: only a step card of
//                        yesterday's list keeps its step);
//                        the reloaded page reads "Updated" the run's time, no hedging words; the report says "stayed
//                        busy from ... to" the stop and is partial; the next 04:00 makes a new daily run and leaves
//                        this one as it was
//   names     (base+12)  clock moves, about 20 min: flash-lite busy, Gemma free: open.name waits (gate:open.name)
//                        and asks no names, Recently closed publishes within 15 min, the model lane is never paused;
//                        flash-lite free and the clock at the next check: names are asked, open.news, open.read and
//                        open.out run, the day is "updated"
//   refused   (base+16)  real time, about 12 min a stack: Gemma's key refused (403): no `waiting` later, the day
//                        "updated" without step readings, the report "could not be used (probe: HTTP 403...)"; then,
//                        on a second stack
//                        on the same ports, both models on today's 429 "per day": no wait either
//   fallback  (base+20)  about 12 min, the clock moved to 04:00 only (nothing waits for a model, so there is no next
//                        check to move it to): Gemma busy, its fallback (kinds.STEP_FALLBACK_MODEL) free, flash-lite
//                        free. open.read's first claim checks Gemma (503), then the fallback (200), and reads on the
//                        fallback from its first request, with no `waiting` later; every step prompt goes to the
//                        fallback and none to Gemma; gate:open.read is "fallback"; the day is "updated", made with
//                        the fallback's step readings; the report says "Open now's step readings ran on <fallback>
//                        while <Gemma> was busy (from HH:MM)" with no "stayed busy" or "waited", and backend.status
//                        lists the run as done with no wait. (In the other groups the stand-in answers the fallback
//                        with today's 429 "per day", so they wait for Gemma as before.)
//
//   node tests/end-to-end/scenarios/wait.mjs --only later [--port-base 9800] [--shots DIR] [--state DIR]
//                                            [--headed] [--verbose] [--keep]
//
// One process per group (--only), side by side: groups in one process run one after another and share its 60-minute
// cap (lib/scenario.mjs), which later alone nearly fills. A group whose daily run has no step reading to ask fails
// loudly (it would prove nothing). A group's stack removes its state folder when the group passed (--keep keeps it).
// Prints a table (scenario | expected | what happened | PASS/FAIL/NOT RUN) and writes it as JSON next to the
// screenshots. Exit 0 when every scenario passed.

import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { launch } from "../lib/browser.mjs";
import { addGoesWrong, showsUnless } from "../lib/outcome.mjs";
import { listening, secs, sleep, until } from "../lib/proc.mjs";
import { HEDGE, Report, addButton, cardOf, faceOf, hedges, norm, onMainLink, openWatchlist, request, runLine, watch } from "../lib/scenario.mjs";
import { dayShift, toronto, torontoAt } from "../lib/toronto.mjs";
import { REPO, TERMINAL, parseArgs, stackOptions, startStack } from "../stack.mjs";

const args = parseArgs(process.argv.slice(2));
const BASE = Number(args["port-base"] ?? 9800);
const GROUPS = ["later", "partway", "allday", "names", "refused", "fallback"];
const ONLY = args.only ? String(args.only).split(",") : GROUPS;
const unknown = ONLY.filter((g) => !GROUPS.includes(g));
if (unknown.length) {
  console.error(`no group ${unknown.join(", ")} (there are ${GROUPS.join(", ")})`);
  process.exit(2);
}
const STATE = args.state ?? join(tmpdir(), "rigged-e2e-wait");
const report = new Report("wait", args.shots ?? join(tmpdir(), "e2e-shots", "wait"), ONLY.join("-"));
const say = (s) => report.say(s);
const MIN = 60_000;

// the models Open now asks (watchlist/kinds.py): the step readings', and the names' and "already out" one
const KINDS_PY = readFileSync(join(REPO, "watchlist", "kinds.py"), "utf8");
const GEMMA = /^STEP_MODEL\s*=\s*"([^"]+)"/m.exec(KINDS_PY)?.[1] ?? "gemma-4-31b-it";
const LITE = /^OPEN_MODEL\s*=\s*"([^"]+)"/m.exec(KINDS_PY)?.[1] ?? "gemini-3.5-flash-lite";
// the step readings' model while Gemma is busy (the step client's next model; the stand-in answers it with today's 429
// "per day" in every group but fallback, which gives it a line)
const FALLBACK = /^STEP_FALLBACK_MODEL\s*=\s*"([^"]+)"/m.exec(KINDS_PY)?.[1] ?? "gemini-3.1-flash-lite";
/** open.read:left's steps_down once the run stopped waiting for its model (watchlist/opennow.py WAITED_OUT) */
const WAITED_OUT = "the model was still busy when the run stopped waiting for it";
/** watch.mjs's hedging words (lib/scenario.mjs HEDGE is the other list the page is checked against) */
const WATCH_HEDGE = /not available|unavailable|coming soon|\bbeta\b|\btrial\b|paused|not updated|may take|up to a day|within a day|next (?:daily )?run|kept in this browser|saved locally|offline|couldn't send|try again|pending|queued|waiting for|will be added/gi;
const JOB_ENDED = ["done", "failed", "cancelled"];

// ---------- the stand-in's log and the run's records ----------

/** The stand-in's model calls ({at, model, mode, prompt, sha1, worker_at, status}, oldest first). */
const modelCalls = (stack) => stack.geminiCalls().filter((c) => c.kind === "model");
/** `model`'s calls of one of Open now's prompts ("probe", "names", "steps" or "out"). */
const callsOf = (stack, model, prompt) => modelCalls(stack).filter((c) => c.model === model && c.prompt === prompt);

/** A run's results under a key prefix ({key: value}), every page (GET /api/job/results). */
async function resultsOf(stack, run, prefix) {
  const out = {};
  let after = "";
  for (let i = 0; i < 50; i++) {
    const q = `/api/job/results?run=${encodeURIComponent(run)}&prefix=${encodeURIComponent(prefix)}${after ? `&after=${encodeURIComponent(after)}` : ""}`;
    const r = await stack.api("GET", q);
    if (r.status !== 200) throw new Error(`GET ${q} answered ${r.status}`);
    for (const x of r.body?.results ?? []) out[x.key] = x.value;
    if (!r.body?.next) break;
    after = r.body.next;
  }
  return out;
}
/** A gated step's record (watchlist/steps.py Gate: the result gate:<kind>), or null before its first check. */
const gateOf = async (stack, run, kind) => (await resultsOf(stack, run, `gate:${kind}`))[`gate:${kind}`] ?? null;
/** One line on a gate record, for a report. */
const gateLine = (r) =>
  r
    ? `${r.state}, ${r.checks} check(s) (${r.busy_checks ?? 0} busy), last ${r.last?.result} ${r.last?.status === null || r.last?.status === undefined ? "with no answer" : `HTTP ${r.last.status}`} in ${r.last?.seconds} s${r.last?.retry_after ? `, Retry-After ${r.last.retry_after}` : ""}${r.next_at ? `, next check ${hm(r.next_at)}` : ""}, stops waiting ${r.stop_at ? hm(r.stop_at) : "-"}`
    : "no record";
/** The step function's log (vercel.log). */
const stepLog = (stack) => {
  try {
    return readFileSync(join(stack.dirs.logs, "vercel.log"), "utf8");
  } catch {
    return "";
  }
};
/** The published Open now list. */
const openDoc = (stack) => fetch(`${stack.urls.api}/api/data/open.json`).then((r) => r.json(), () => ({}));
/** A daily run's report (job_runs, newest first in the status): the one that started at the run's own time. */
const reportOf = (st, startedAt) => (st?.reports ?? []).find((r) => r.mode === "full" && Math.abs((r.started_at ?? 0) - startedAt) <= 120) ?? null;
/** The add runs still going. */
const addsGoing = async (stack) => ((await stack.status())?.runs ?? []).filter((r) => r.kind === "add" && ["queued", "running"].includes(r.state));

/** fn() until it gives something (asked every `every` ms) or `ms` passes: its value, else null. */
const within = (ms, fn, every = 2000) =>
  until(
    async () => {
      try {
        return await fn();
      } catch {
        return null;
      }
    },
    { ms: Math.max(0, ms), every, what: "it" },
  ).catch(() => null);

// ---------- times ----------

/** "22:00": Toronto's clock at epoch seconds. */
const hm = (epoch) => {
  const m = toronto(epoch).minutes;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
};
/** "Nov 29": a calendar day, as the page writes it. */
const shortDay = (day) => new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" }).format(new Date(`${day}T12:00:00Z`));
/** "Nov 29, 17:05 ET": a moment on Toronto's clock, as the page writes it (lists.mjs). */
function stampET(epoch) {
  const f = new Intl.DateTimeFormat("en-US", { timeZone: "America/Toronto", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const p = Object.fromEntries(f.formatToParts(new Date(epoch * 1000)).map((x) => [x.type, x.value]));
  return `${p.month} ${p.day}, ${p.hour}:${p.minute} ET`;
}
const isoS = (iso) => Math.floor(Date.parse(iso) / 1000);
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * The Worker's clock moved to about `to` (epoch s), lined up with the cron's ticks (one each real minute) so they
 * land 2 s past `to` and each whole minute after it: a job due at `to` + n min is claimed on that tick, not a minute
 * later.
 */
async function clockAligned(stack, to) {
  const s = Math.floor(Date.now() / 1000) % 60;
  return stack.clock(to - 58 + s);
}

// ---------- what the person sees ----------

/** A fresh browser context's page on the Watchlist, Open now's list shown (timezoneId: the browser's zone). */
async function openPage(browser, stack, { timezoneId } = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, ...(timezoneId ? { timezoneId } : {}) });
  const page = await context.newPage();
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(String(e)));
  await page.goto(`${stack.urls.site}#/watchlist`);
  await page.locator(".wl-open .cl-meta").first().waitFor({ timeout: 60_000 });
  await sleep(1500);
  return page;
}
/** Open now's header line ("3 markets 3 new on Nov 29 Updated Nov 29, 17:05 ET"; its label style writes it in capitals). */
const openMeta = (page) =>
  page
    .locator(".wl-open .cl-meta")
    .first()
    .innerText({ timeout: 1500 })
    .then(norm, () => "(no Open now list)");
/** The words of the Open now section a person reads outside its cards (hidden parts and closed details left out). */
const openWords = (page) =>
  page
    .locator(".wl-open")
    .first()
    .evaluate((el) => {
      const out = [];
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const p = n.parentElement;
        if (!p || p.closest("article.cl-card") || !p.getClientRects().length || !n.textContent.trim()) continue;
        // a closed <details> shows only its summary; Chromium still gives its hidden content boxes (content-visibility)
        const d = p.closest("details");
        if (d && !d.open && !p.closest("summary")) continue;
        out.push(n.textContent.trim());
      }
      return out.join(" ");
    })
    .then(norm, () => "");
/** The hedging words in a text: lib/scenario.mjs's list and watch.mjs's. */
function hedging(text) {
  const all = [...(text.match(new RegExp(HEDGE.source, "gi")) ?? []), ...(text.match(WATCH_HEDGE) ?? [])];
  return [...new Set(all.map((s) => s.toLowerCase()))];
}
/** An Open now card by its question. */
const openCard = (page, card) => page.locator("article.op-card").filter({ has: page.locator("h3.cl-card-title", { hasText: card.question.slice(0, 80) }) }).first();
/** What an Open now card's action reads ("Watch this market", "Watching Stop watching"). */
const openFace = (card) =>
  card
    .locator(".cl-card-foot .wl-act, .wl-act")
    .first()
    .innerText({ timeout: 2000 })
    .then(norm, () => "(no action shown)");
/** Waits until an Open now card's action matches `re`: the ms it took, or null after `ms`. */
async function waitFace(card, re, ms) {
  const t = Date.now();
  while (Date.now() - t < ms) {
    if (re.test(await openFace(card))) return Date.now() - t;
    await sleep(250);
  }
  return null;
}

// ---------- the daily run ----------

/**
 * The daily run followed every 2 s while a group runs: when (real ms) each job first reached each state, its jobs
 * now, the lanes' pauses and failed wake-ups seen; a line each time the jobs change.
 */
function follow(stack, id, label) {
  const t = { first: {}, run: null, jobs: [], paused: new Set(), wakes: new Map() };
  let on = true;
  let last = "";
  const loop = (async () => {
    while (on) {
      const got = await stack.run(id).catch(() => null);
      if (got) {
        t.run = got.run;
        t.jobs = got.jobs;
        for (const j of got.jobs) t.first[`${j.kind} ${j.state}`] ??= Date.now();
        const line = got.jobs.map((j) => `${j.kind}:${j.state}${j.laters ? `(${j.laters} later)` : ""}`).join(" ");
        if (line !== last) say(`  ${label}: ${line}`);
        last = line;
      }
      const st = await stack.status().catch(() => null);
      for (const l of st?.lanes ?? []) {
        if ((l.paused_until ?? 0) > st.now) t.paused.add(`${l.lane} paused until ${l.paused_until} (seen at ${st.now})`);
        if (l.wake_error) t.wakes.set(`${l.lane}@${l.last_wake_at}`, { lane: l.lane, error: l.wake_error, at: Date.now() });
      }
      await sleep(2000);
    }
  })();
  return {
    t,
    job: (kind) => t.jobs.find((j) => j.kind === kind) ?? null,
    modelPaused: () => [...t.paused].filter((x) => x.startsWith("model ")),
    stop: async () => {
      on = false;
      await loop;
    },
  };
}

/** The day's daily run made now (dailyRun(): at 04:00 Toronto or later on the Worker's clock), the cron started. */
async function startDaily(g) {
  const { stack } = g;
  const { id, day, skew } = await stack.dailyRun();
  const at = Date.now();
  stack.cron.start();
  await stack.tick();
  const tr = follow(stack, id, g.label);
  g.cleanup.push(() => tr.stop());
  say(`${g.label}: the daily run ${id} is made${skew > 60_000 ? ` (the Worker's clock moved ${Math.round(skew / MIN)} min ahead, to 04:00 Toronto)` : ""}`);
  return { id, day, skew, at, tr };
}

/**
 * The next check of `model` (its probe in the stand-in's log) after `since` (real ms): {probe}, or {probe: null, why}
 * once the job of `kind` or the run ended first (nothing to ask) or `ms` passed.
 */
async function nextProbe(stack, tr, model, kind, ms, since = 0) {
  const end = Date.now() + Math.max(0, ms);
  const find = () => callsOf(stack, model, "probe").find((c) => c.at * 1000 > since) ?? null;
  for (;;) {
    const p = find();
    if (p) return { probe: p };
    const j = tr.job(kind);
    if ((j && JOB_ENDED.includes(j.state)) || (tr.t.run && TERMINAL.includes(tr.t.run.state))) {
      const late = find();
      return late ? { probe: late } : { probe: null, why: `${kind} ${j?.state ?? "never made"} with no check of ${model} (the run ${tr.t.run?.state})` };
    }
    if (Date.now() > end) return { probe: null, why: `no check of ${model} within ${Math.round(ms / MIN)} min (${kind} ${j?.state ?? "not made yet"})` };
    await sleep(1500);
  }
}

/**
 * A waiting record within `ms`: gate:<kind> busy, its next check set after its last check (a check saves the record
 * once, its wait again with the next check: a read between the two still has the one before).
 */
const busyRecord = (stack, id, kind, ms, checks = 1) =>
  within(ms, async () => {
    const r = await gateOf(stack, id, kind);
    return r?.state === "busy" && r.next_at > (r.last?.at ?? Infinity) && r.checks >= checks ? r : null;
  });

/** Waits until the job of `kind` is not leased (no claim of it going on), at most `ms`; the job, or null. */
const notLeased = (tr, kind, ms) => within(ms, () => {
  const j = tr.job(kind);
  return j && j.state !== "leased" ? j : null;
}, 1000);

/** The seed's Open now cards filed with a person's names (seed.py --named): without one the run has nothing to read. */
function namedCards(stack) {
  const cards = (stack.seed?.cards ?? []).filter((c) => c.names);
  if (!cards.length) throw new Error("the seed found no Open now card a daily run would read (seed.py --named), so this group would prove nothing");
  return cards;
}

// ---------- the groups ----------

/**
 * One group on a stack of its own: daily, the seed's 3 picks and 3 named Open now cards on yesterday's list. body(g)
 * gets {stack, browser, label, pages, cleanup}: cleanup runs before the stack stops, pages are checked for errors.
 */
async function group(name, offset, extra, body, label = name) {
  if (!ONLY.includes(name)) return;
  const opts = stackOptions({ "port-base": BASE + offset, daily: true, picks: 3, cards: 3, named: true, "open-days-ago": 1, quiet: !args.verbose, keep: args.keep, ...extra });
  opts.cron = false; // the group starts the cron itself, with the daily run
  opts.state = join(STATE, label);
  say(`${label}: starting a stack on ports ${opts.portBase}-${opts.portBase + 3}`);
  const from = report.rows.length;
  const g = { stack: null, browser: null, label, pages: [], cleanup: [] };
  try {
    // a group after another on the same ports (refused's second stack): the last one's processes let them go first
    const ports = [0, 1, 2, 3].map((i) => opts.portBase + i);
    await within(60_000, async () => !(await Promise.all(ports.map(listening))).some(Boolean) || null, 1000);
    g.stack = await startStack(opts);
    const s = g.stack.seed;
    say(`${label}: stack ready (state ${g.stack.state}); ${s.picks.length} closed pick(s), ${s.cards.length} Open now card(s): ${s.cards.map((c) => `"${c.question}" named ${c.names ?? "-"}`).join("; ")}`);
    g.browser = await launch({ headed: !!args.headed });
    await body(g);
    const errors = g.pages.flatMap((p) => p.errors ?? []);
    if (errors.length) report.row(`${label}: no page errors`, "none", errors.slice(0, 3).join(" | "), false);
  } catch (e) {
    report.row(`${label} (group)`, "the group runs", `stopped: ${e.stack ?? e.message}`.slice(0, 800), false);
  } finally {
    for (const f of g.cleanup.reverse()) await Promise.resolve(f()).catch(() => {});
    await g.browser?.close().catch(() => {});
    await g.stack?.stop({ keepState: report.failedSince(from) });
  }
}

// later: real time; Gemma busy, then free
await group("later", 0, { scores: "answer" }, async (g) => {
  const { stack, browser } = g;
  const cards = namedCards(stack);
  const pick = stack.seed.picks[0];
  if (!pick) throw new Error("the seed found no closed pick to add");
  stack.models({ [GEMMA]: "busy", [LITE]: "free" });
  const seeded = (await openDoc(stack)).days?.[0];
  if (!seeded) throw new Error("the seed's Open now list is missing (seed.py --open-days-ago 1)");
  // the page left open from before the run: the closed list, and yesterday's Open now list
  const A = await openPage(browser, stack);
  g.pages.push(A);
  const seenAt = Date.now();
  const seen = watch(seenAt, { open: () => openMeta(A) }, "left open", say);
  g.cleanup.push(() => seen.stop());
  const run = await startDaily(g);
  const { id, tr } = run;

  // Recently closed on time; Open now's first check of Gemma
  const closedAt = await within(run.at + 15 * MIN - Date.now(), () => tr.t.first["closed.publish done"] ?? null);
  const first = await nextProbe(stack, tr, GEMMA, "open.read", run.at + 40 * MIN - Date.now());
  if (!first.probe) throw new Error(`no step reading to wait for: ${first.why}. The seed's named cards gave open.read nothing to read, so this group proves nothing`);
  const rec1 = await busyRecord(stack, id, "open.read", 3 * MIN);
  {
    const log = stepLog(stack);
    const catalog = log.indexOf("catalog: the closed list's picks sent");
    const gate = log.search(/^gate open\.read: /m);
    const shown = await A.locator(".wl-closed article.cl-card").count().catch(() => 0);
    report.row(
      "Recently closed is on time while Open now waits",
      "closed.publish is done within 15 min of the run's start; vercel.log has \"catalog: the closed list's picks sent\" before open.read's first check; the page left open shows the closed list",
      `closed.publish done ${closedAt ? `${secs(run.at, closedAt)} s` : "not within 15 min"} after the run was made; vercel.log: the catalog line ${catalog < 0 ? "missing" : `at character ${catalog}`}, open.read's first "gate open.read:" line ${gate < 0 ? "missing" : `at character ${gate}`}; the page left open shows ${shown} closed card(s)`,
      !!closedAt && catalog >= 0 && gate > catalog && shown > 0,
    );
  }
  {
    const j = (await stack.run(id))?.jobs.find((x) => x.kind === "open.read");
    const st = await stack.status();
    const lane = st.lanes?.find((l) => l.lane === "model");
    const steps = callsOf(stack, GEMMA, "steps");
    const later = stepLog(stack).includes(`${id}|open.read|0: later (waiting)`);
    const gap = rec1 ? rec1.next_at - rec1.last?.at : null;
    report.row(
      "Open now waits outside Vercel",
      `gate:open.read is busy (its last check HTTP 503 with Retry-After 30) and its next check is 600-602 s after the last; open.read is queued with a later ("later (waiting)" in vercel.log); the model lane is not paused; ${GEMMA} gets no step prompt`,
      `gate:open.read ${gateLine(rec1)}, its next check ${gap ?? "-"} s after the last; open.read ${j?.state} with ${j?.laters} later(s)${later ? ', "later (waiting)" logged' : ", no \"later (waiting)\" in vercel.log"}; the model lane paused until ${lane?.paused_until ?? "-"} (the Worker's now ${st.now}); ${steps.length} step prompt(s) to ${GEMMA}`,
      !!rec1 && rec1.last?.status === 503 && rec1.last?.retry_after === 30 && gap >= 600 && gap <= 602 && j?.state === "queued" && j.laters >= 1 && later && (lane?.paused_until ?? 0) <= st.now && !steps.length,
    );
  }
  if (!rec1) throw new Error("open.read never recorded its wait (gate:open.read busy with a next check)");

  // an add during the wait, and a watch in a second browser within a second of it
  const B = await openWatchlist(browser, stack, pick);
  g.pages.push(B.page);
  const card = cards[0];
  const C = await openPage(browser, stack);
  g.pages.push(C);
  const watchBtn = openCard(C, card).getByRole("button", { name: "Watch this market" });
  await watchBtn.waitFor({ timeout: 30_000 });
  const addAt = Date.now();
  const w = watch(addAt, { card: () => faceOf(B.page, pick) }, "add", say);
  await addButton(B.page, pick).click();
  const addClicked = Date.now();
  await watchBtn.click();
  const watchClicked = Date.now();
  const landed = await showsUnless(onMainLink(B.page, pick), 5 * MIN, addGoesWrong(stack, cardOf(B.page, pick), addAt, pick.condition_id));
  const landedAt = landed.shown ? Date.now() : null;
  await sleep(1500);
  await w.stop();
  const watching = await waitFace(openCard(C, card), /^Watching/, 60_000);
  const apiWatch = await fetch(`${stack.urls.api}/api/watch?story=${encodeURIComponent(card.story)}`).then((r) => r.json(), () => null);
  const listed = ((await stack.api("GET", "/api/job/work")).body?.watched ?? []).some((x) => x.story === card.story);
  const req = await request(stack, pick);
  const during = (await stack.run(id))?.jobs.find((x) => x.kind === "open.read");
  report.row(
    "an add while Open now waits",
    '"+ Add to main page" on a closed pick reads "On the main page →" by itself within 5 min, no hedging, while open.read still waits',
    `the card: ${w.seen("card")}; ${landedAt ? `landed ${secs(addAt, landedAt)} s after the click` : `never landed (${landed.why})`}; the request ${req.request?.status ?? "none"}; open.read meanwhile ${during?.state} with ${during?.laters} later(s)`,
    !!landedAt && landedAt - addAt <= 5 * MIN && !hedges(w).length && req.request?.status === "added" && during?.state === "queued",
  );
  if (!landedAt) await report.shot(B.page, "later-add");
  report.row(
    "two actions close together",
    '"Watch this market" clicked on a seeded Open now card in a second browser within 1 s of the add\'s click: both land (the watch is listed, the add is done)',
    `the watch clicked ${watchClicked - addClicked} ms after the add's click; its card "${await openFace(openCard(C, card))}"${watching === null ? " (never \"Watching\")" : ` (Watching after ${(watching / 1000).toFixed(1)} s)`}; API watching=${apiWatch?.watching}, on the job's watchlist: ${listed}; the add ${req.request?.status ?? "none"}`,
    watchClicked - addClicked <= 1000 && watching !== null && apiWatch?.watching === true && listed && req.request?.status === "added",
  );
  if (watching === null) await report.shot(C, "later-watch");
  // the add's wallets.score, followed in the background
  const scoring = (async () => {
    const first = {};
    const end = Date.now() + 25 * MIN;
    while (Date.now() < end && !g.over) {
      const rid = await stack.runOf(pick.condition_id).catch(() => null);
      const got = rid ? await stack.run(rid).catch(() => null) : null;
      const j = got?.jobs.find((x) => x.kind === "wallets.score");
      if (j) {
        first[j.state] ??= Date.now();
        if (JOB_ENDED.includes(j.state)) return { job: j, first };
      } else if (got && TERMINAL.includes(got.run.state)) return { job: null, first, why: `the add's run ended ${got.run.state} with no wallets.score` };
      await sleep(3000);
    }
    return { job: null, first, why: "not done within 25 min of the add" };
  })();
  g.cleanup.push(() => {
    g.over = true;
  });

  // Vercel refusing the next 3 wake-ups: set once the add lane is idle (so they are the model lane's), at the latest
  // 30 s before the next check is due
  const nextReal = rec1.next_at * 1000 - run.skew;
  await within(nextReal - 30_000 - Date.now(), async () => (await addsGoing(stack)).length === 0 || null, 3000);
  const going = (await addsGoing(stack)).length;
  await stack.vercel.fault({ status: 503, count: 3 });
  const faultAt = Date.now();
  say(`Vercel refuses the next 3 wake-ups (503), ${Math.round((nextReal - faultAt) / 1000)} s before open.read's next check is due${going ? ` (${going} add run(s) still going)` : ""}`);
  const second = await nextProbe(stack, tr, GEMMA, "open.read", nextReal + 16 * MIN - Date.now(), first.probe.at * 1000);
  {
    const left = (await stack.vercel.state()).fault ?? {};
    const refused = [...tr.t.wakes.values()].filter((x) => x.at >= faultAt);
    const model = refused.filter((x) => x.lane === "model" && /503/.test(x.error));
    const late = second.probe ? second.probe.worker_at - rec1.next_at : null;
    report.row(
      "a service failing before the next check",
      "Vercel refuses the next 3 wake-ups (503): the model lane's wake-ups fail, and open.read's next check still comes by itself within 15 min of its time",
      `the fault set ${Math.round((nextReal - faultAt) / 1000)} s before the check was due; failed wake-ups seen: ${refused.map((x) => `${x.lane} ${x.error}`).join(", ") || "none"}; the fault ${Object.keys(left).length ? `still holds ${JSON.stringify(left)}` : "used up"}; the next check ${second.probe ? `came ${late} s after its time (HTTP ${second.probe.status})` : `never came (${second.why})`}`,
      !!second.probe && late >= 0 && late <= 15 * 60 && model.length > 0 && !Object.keys(left).length,
    );
  }
  if (!second.probe) throw new Error(`open.read's second check never came: ${second.why}`);

  // the page left open while Open now waits: yesterday's list, as the seed left it
  {
    const meta = await openMeta(A);
    const words = await openWords(A);
    const want = [`new on ${shortDay(seeded.day)}`, `Updated ${stampET(isoS(seeded.run_at))}`];
    const n = await A.locator("article.op-card").count().catch(() => 0);
    const h = hedging(words);
    // at least one card: an empty seeded list would make the count check true of nothing
    const ok = want.every((x) => meta.toUpperCase().includes(x.toUpperCase())) && n > 0 && n === Math.min(3, (seeded.cards ?? []).length) && !h.length;
    report.row(
      "the page left open while Open now waits",
      `yesterday's Open now list as the seed left it ("${want.join('", "')}", its ${(seeded.cards ?? []).length} card(s)), with no hedging words (lib/scenario.mjs's list and watch.mjs's)`,
      `Open now reads "${meta}" with ${n} card(s); its words outside the cards: "${words.slice(0, 300)}"; hedging: ${h.join(", ") || "none"}`,
      ok,
    );
    if (!ok) await report.shot(A, "later-left-open");
  }

  // Gemma free again, with no clock move
  stack.models({ [GEMMA]: "free", [LITE]: "free" });
  const switchAt = Date.now();
  const third = await nextProbe(stack, tr, GEMMA, "open.read", 14 * MIN, second.probe.at * 1000);
  const ended = await stack.waitRun(id, { ms: 22 * MIN }).catch(() => null);
  {
    const steps = callsOf(stack, GEMMA, "steps");
    const early = third.probe ? steps.filter((c) => c.at < third.probe.at) : steps;
    const probes = callsOf(stack, GEMMA, "probe");
    const gaps = probes.slice(1).map((c, i) => c.worker_at - probes[i].worker_at);
    const gap = third.probe ? third.probe.worker_at - second.probe.worker_at : null;
    const lite = callsOf(stack, LITE, "probe").filter((c) => c.at * 1000 >= switchAt);
    const outRec = await gateOf(stack, id, "open.out");
    const switchW = Math.floor((switchAt + run.skew) / 1000);
    const took = ended?.run.finished_at ? ended.run.finished_at - switchW : null;
    report.row(
      "Gemma free again: the next check reads",
      `the next check, about 10 min after the last (600-720 s), finds ${GEMMA} free; step prompts only after it; open.out checks ${LITE} once; the run ends within 15 min of the switch; ${GEMMA}'s checks never come sooner than 600 s apart`,
      `checks of ${GEMMA}: ${probes.map((c) => `${hm(c.worker_at)} HTTP ${c.status ?? "none"}`).join(", ")} (gaps ${gaps.join(", ")} s); ${steps.length} step prompt(s), ${early.length} before the free check${steps.length ? "" : " (none at all once Gemma was free: this group proves nothing)"}; ${lite.length} check(s) of ${LITE} since the switch, gate:open.out ${gateLine(outRec)}; the run ${ended ? `${ended.run.state} ${took} s after the switch` : "did not end within 22 min"}`,
      third.probe?.status === 200 && gap >= 600 && gap <= 720 && steps.length > 0 && !early.length && lite.length === 1 && outRec?.checks === 1 && !!ended && took !== null && took <= 15 * 60 && gaps.every((x) => x >= 600),
    );
  }

  // the page left open shows today's list by itself; a reload; Toronto time in Tokyo and in UTC
  {
    const doc = await openDoc(stack);
    const today = (doc.days ?? [])[0];
    const stamp = today?.run_at ? stampET(isoS(today.run_at)) : null;
    const todayRe = today?.day === run.day && stamp ? new RegExp(`\\bnew today\\b|Updated ${escapeRe(stamp)}`, "i") : /(?!)/;
    // the run can end a few seconds before the tracker's next poll records open.publish as done: wait for it
    const pubAt = await within(2 * MIN, () => tr.t.first["open.publish done"] ?? null, 1000);
    const shownAt = pubAt
      ? await within(pubAt + 7 * MIN - Date.now(), () => {
          const t = seen.first("open", todayRe);
          return t === null ? null : seenAt + t * 1000;
        }, 1000)
      : null;
    await seen.stop();
    const before = await openMeta(A);
    await A.reload();
    await A.locator(".wl-open .cl-meta").first().waitFor({ timeout: 30_000 }).catch(() => {});
    await sleep(1500);
    const reloaded = await openMeta(A);
    const zones = [];
    for (const tz of ["Asia/Tokyo", "UTC"]) {
      const p = await openPage(browser, stack, { timezoneId: tz });
      const meta = await openMeta(p);
      zones.push({ tz, updated: meta.match(/Updated ([A-Z][a-z]{2} \d{1,2}, \d{2}:\d{2} ET)/i)?.[1] ?? null, errors: p.errors });
      await p.context().close();
    }
    const started = ended?.run.started_at ?? null;
    const atStart = today?.run_at && started ? Math.abs(isoS(today.run_at) - started) <= 120 : false;
    const ok =
      !!shownAt &&
      shownAt - pubAt <= 6 * MIN &&
      todayRe.test(reloaded) &&
      atStart &&
      !!stamp &&
      zones.every((z) => z.updated && z.updated.toUpperCase() === stamp.toUpperCase()) &&
      !hedging(await openWords(A)).length;
    report.row(
      "the page left open shows today's list by itself",
      `the page left open shows today's list (${run.day}) by itself within 6 min of open.publish, with no reload; a reload shows it at once; "Updated" is the run's start in Toronto time with the browser in Tokyo and in UTC`,
      `open.publish done ${pubAt ? `${secs(run.at, pubAt)} s into the run` : "never"}; the page left open: ${seen.seen("open")}; today's list shown ${shownAt ? `${secs(pubAt, shownAt)} s after open.publish` : "never"}; after a reload "${reloaded}" (before it "${before}"); today's ${today?.day} ${today?.status}, run_at ${today?.run_at} (the run started ${started ? new Date(started * 1000).toISOString() : "-"}); "Updated" ${zones.map((z) => `in ${z.tz} ${z.updated}`).join(", ")} (want ${stamp})`,
      ok,
    );
    if (!ok) await report.shot(A, "later-today");
    g.pages.push(...zones.filter((z) => z.errors.length).map((z) => ({ errors: z.errors })));
  }

  // the report and backend.status
  {
    const st = await stack.status();
    const rep = ended ? reportOf(st, ended.run.started_at) : null;
    const waitRe = new RegExp(`Open now's step readings waited .+ for ${escapeRe(GEMMA)}`);
    const status = await stack.python(["-m", "backend.status"]);
    const line = status.out.split("\n").find((l) => l.includes(id)) ?? "";
    const suffix = new RegExp(`\\(Open now waited .+ for ${escapeRe(GEMMA)}\\)`);
    // the status is not checked: the stand-in answers the closed list's prompts with today's 429 "per day", so its
    // "daily allowance is spent" note makes every stack's report partial. A wait is no problem: no gate line is
    // among the problems
    const gateProblem = /stayed busy from|could not be used \(probe|naming stopped/.exec(rep?.summary ?? "");
    report.row(
      "the report says how long Open now waited",
      `the run's report (job_runs) says "Open now's step readings waited ... for ${GEMMA}", with no Open now problem ("stayed busy", "could not be used", "naming stopped"); python3 -m backend.status's line for the run ends "(Open now waited ... for ${GEMMA})"`,
      `report ${rep ? `${rep.status}: "${rep.summary}"` : "not found"}${gateProblem ? ` (Open now problem: "${gateProblem[0]}")` : ""}; backend.status (exit ${status.code}): "${norm(line)}"`,
      !!rep && waitRe.test(rep.summary ?? "") && !gateProblem && status.code === 0 && suffix.test(line),
    );
  }

  // wallets.score ran in the background
  {
    const sc = await scoring;
    const readDone = tr.t.first["open.read done"] ?? null;
    report.row(
      "wallets.score runs in the background",
      "the added market's wallets.score runs and is done, the add lane not held up by Open now's wait",
      sc.job
        ? `wallets.score ${sc.job.state}${sc.job.error ? ` (${sc.job.error})` : ""} ${sc.first[sc.job.state] && landedAt ? `${secs(landedAt, sc.first[sc.job.state])} s after the add landed` : ""}; open.read was done ${readDone && sc.first[sc.job.state] ? `${secs(sc.first[sc.job.state], readDone)} s after that` : "-"}`
        : `no wallets.score done: ${sc.why}`,
      sc.job?.state === "done",
    );
  }
});

// partway: clock moves; two readings, then busy; the API down; free again
await group("partway", 4, {}, async (g) => {
  const { stack } = g;
  namedCards(stack);
  stack.models({ [GEMMA]: "free-for 2", [LITE]: "free" });
  const run = await startDaily(g);
  const { id, tr } = run;
  const first = await nextProbe(stack, tr, GEMMA, "open.read", 40 * MIN);
  if (!first.probe) throw new Error(`no step reading to ask: ${first.why}. The seed's named cards gave open.read nothing to read, so this group proves nothing`);
  // the claim that reads: 2 readings answered, then busy answers, then the wait
  const rec = await within(8 * MIN, async () => {
    const r = await gateOf(stack, id, "open.read");
    if (r?.state === "busy" && r.next_at) return r;
    const j = tr.job("open.read");
    return j && JOB_ENDED.includes(j.state) ? { ended: j.state } : null;
  });
  const stored = Object.keys(await resultsOf(stack, id, "open.read:open_answers:"));
  const asked = callsOf(stack, GEMMA, "steps");
  if (!rec || rec.ended) {
    throw new Error(`open.read ${rec?.ended ?? "never waited"} after ${asked.length} step prompt(s) and ${stored.length} stored reading(s): free-for 2 needs 3 step readings or more to ask (the seed's named cards gave fewer), so this group proves nothing`);
  }
  {
    const partWay = /^gate open\.read: \S+ busy part way/m.test(stepLog(stack));
    const j = (await stack.run(id))?.jobs.find((x) => x.kind === "open.read");
    report.row(
      "busy part way keeps the readings",
      `${GEMMA} answers 2 step prompts, then busy: open.read keeps its 2 readings (open.read:open_answers: 2 rows), gate:open.read is busy, "busy part way" in vercel.log, and the job waits (queued, a later)`,
      `${asked.length} step prompt(s) (${asked.map((c) => c.status).join(", ")}); ${stored.length} stored reading(s); gate:open.read ${gateLine(rec)}; "busy part way" ${partWay ? "logged" : "not in vercel.log"}; open.read ${j?.state} with ${j?.laters} later(s)`,
      stored.length === 2 && rec.state === "busy" && partWay && j?.state === "queued" && j.laters >= 1,
    );
  }

  // the API down for 2 minutes during the wait
  await stack.stopApi();
  const downAt = Date.now();
  await sleep(2 * MIN);
  await stack.startApi();
  const upAt = Date.now();
  const back = (await stack.run(id))?.jobs.find((x) => x.kind === "open.read");
  const rec2 = await gateOf(stack, id, "open.read");

  // free again, the clock at the next check
  const answeredBefore = new Set(callsOf(stack, GEMMA, "steps").filter((c) => c.status === 200).map((c) => c.sha1));
  stack.models({ [GEMMA]: "free", [LITE]: "free" });
  const switchAt = Date.now();
  if ((rec2?.next_at ?? 0) > (await stack.workerNow())) await stack.clock(rec2.next_at);
  const free = await nextProbe(stack, tr, GEMMA, "open.read", 5 * MIN, switchAt);
  const ended = await stack.waitRun(id, { ms: 20 * MIN }).catch(() => null);
  const answered = callsOf(stack, GEMMA, "steps").filter((c) => c.status === 200);
  const twice = answered.length - new Set(answered.map((c) => c.sha1)).size;
  const after = callsOf(stack, GEMMA, "steps").filter((c) => c.at * 1000 >= switchAt);
  const again = after.filter((c) => answeredBefore.has(c.sha1));
  const rows = Object.keys(await resultsOf(stack, id, "open.read:open_answers:"));
  const today = ((await openDoc(stack)).days ?? [])[0];
  report.row(
    "the API down, then free again: only the missing readings are asked",
    `with the Worker down for 2 min during the wait open.read stays queued and its record busy; ${GEMMA} free and the clock at the next check: the next tick's claim checks it (free) and asks only the step prompts not answered before (none answered twice); the day is "updated"`,
    `the API down ${secs(downAt, upAt)} s; after it open.read ${back?.state} with ${back?.laters} later(s), gate:open.read ${gateLine(rec2)}; the next check ${free.probe ? `HTTP ${free.probe.status}` : `never (${free.why})`}; ${after.length} step prompt(s) since the switch, ${again.length} of them answered before; ${twice} prompt(s) answered twice; ${rows.length} stored reading(s); the run ${ended?.run.state ?? "did not end"}; today's list ${today?.day} ${today?.status}`,
    back?.state === "queued" && rec2?.state === "busy" && free.probe?.status === 200 && after.length > 0 && !again.length && !twice && rows.length > stored.length && !!ended && today?.day === run.day && today?.status === "updated",
  );
});

// allday: clock moves; never an answer within 30 s; the stop 2 hours after open.read's first check
await group("allday", 8, {}, async (g) => {
  const { stack, browser } = g;
  const named = new Set(namedCards(stack).map((c) => c.story));
  stack.models({ [GEMMA]: "slow 45", [LITE]: "free" });
  const seeded = (await openDoc(stack)).days?.[0];
  if (!seeded) throw new Error("the seed's Open now list is missing (seed.py --open-days-ago 1)");
  const run = await startDaily(g);
  const { id, tr } = run;
  const first = await nextProbe(stack, tr, GEMMA, "open.read", 40 * MIN);
  if (!first.probe) throw new Error(`no step reading to wait for: ${first.why}. The seed's named cards gave open.read nothing to read, so this group proves nothing`);
  const rec1 = await busyRecord(stack, id, "open.read", 3 * MIN);
  {
    const j = (await stack.run(id))?.jobs.find((x) => x.kind === "open.read");
    const gap = rec1 ? rec1.next_at - rec1.last?.at : null;
    report.row(
      "no answer within 30 s counts as busy",
      `${GEMMA} answers nothing for 45 s: its check gives up at 30 s (a read timeout), gate:open.read is busy with no answer and its next check 600-602 s on, and open.read waits (queued, a later)`,
      `the check gave up after ${first.probe.timed_out ?? "-"} s (HTTP ${first.probe.status ?? "none"}); gate:open.read ${gateLine(rec1)}, next check ${gap ?? "-"} s after the last; open.read ${j?.state} with ${j?.laters} later(s)`,
      first.probe.status === null && first.probe.timed_out >= 29 && first.probe.timed_out <= 30.5 && !!rec1 && (rec1.last?.status ?? null) === null && rec1.last?.result === "busy" && gap >= 600 && gap <= 602 && j?.state === "queued" && j.laters >= 1,
    );
  }
  if (!rec1) throw new Error("open.read never recorded its wait (gate:open.read busy with a next check)");

  // the clock 5 minutes before the stop: the next check is set for the stop, the earlier of 2 hours after the first
  // check and the run's deadline less 60 min (a run started at 04:00, as in production, stops at the 2 hours; one this
  // scenario starts in the evening has a deadline 2 hours after its start, so the deadline's stop comes first)
  const stopAt = rec1.stop_at;
  const deadline = (await stack.run(id))?.run.deadline;
  const twoHours = rec1.first_at + 7200;
  const which = twoHours <= deadline - 3600 ? "2 hours after open.read's first check" : "the run's deadline less 60 min";
  await clockAligned(stack, stopAt - 300);
  say(`the Worker's clock moved to ${hm(stopAt - 300)} Toronto, 5 minutes before open.read stops waiting (${hm(stopAt)}, ${which}; the run's deadline ${hm(deadline)})`);
  const second = await nextProbe(stack, tr, GEMMA, "open.read", 4 * MIN, first.probe.at * 1000);
  const rec2 = await busyRecord(stack, id, "open.read", 2 * MIN, 2);
  report.row(
    "the next check is set for the stop",
    `the due check (${hm(stopAt - 300)}) is busy and the next is set for the stop, ${hm(stopAt)}: the earlier of 2 hours after open.read's first check (${hm(rec1.first_at)}, so ${hm(twoHours)}) and the run's deadline less 60 min (${hm(deadline - 3600)}); here ${which}`,
    `the check at ${second.probe ? hm(second.probe.worker_at) : `- (${second.why})`}; gate:open.read ${gateLine(rec2)}; the deadline ${hm(deadline)}`,
    !!second.probe && rec2?.state === "busy" && rec2.next_at === stopAt && stopAt === Math.min(deadline - 3600, twoHours),
  );
  if (!second.probe) throw new Error(`the check after the clock move never came: ${second.why}`);

  // at the stop, open.read gives up
  const third = await nextProbe(stack, tr, GEMMA, "open.read", 7 * MIN, second.probe.at * 1000);
  const gaveUp = await within(3 * MIN, () => {
    const j = tr.job("open.read");
    return j && JOB_ENDED.includes(j.state) ? j : null;
  });
  const rec3 = await gateOf(stack, id, "open.read");
  const left = (await resultsOf(stack, id, "open.read:left"))["open.read:left"];
  report.row(
    "at the stop open.read gives up",
    `the check at ${hm(stopAt)} (no sooner, and never sooner than 60 s after the last) is busy: open.read is done, gate:open.read says gave_up, open.read:left's steps_down is "${WAITED_OUT}" and its down none`,
    `the last check at ${third.probe ? `${hm(third.probe.worker_at)} (${third.probe.worker_at - stopAt} s past the stop, ${third.probe.worker_at - second.probe.worker_at} s after the one before)` : `- (${third.why})`}; open.read ${gaveUp?.state ?? "not ended"}; gate:open.read ${gateLine(rec3)}; open.read:left steps_down "${left?.steps_down}" (busy ${left?.steps_down_busy}), down "${left?.down}"`,
    !!third.probe && third.probe.worker_at >= stopAt && third.probe.worker_at - second.probe.worker_at >= 60 && gaveUp?.state === "done" && rec3?.state === "gave_up" && left?.steps_down === WAITED_OUT && left?.steps_down_busy === true && !left?.down,
  );

  // open.out on flash-lite; the list is made without the step readings Gemma never gave
  const ended = await stack.waitRun(id, { ms: 15 * MIN }).catch(() => null);
  const doc = await openDoc(stack);
  const today = (doc.days ?? [])[0];
  {
    const out = ended?.jobs.find((x) => x.kind === "open.out");
    const outRec = await gateOf(stack, id, "open.out");
    const cards = today?.cards ?? [];
    const answered = callsOf(stack, GEMMA, "steps").filter((c) => c.status === 200);
    // at least one card, one of the seed's named candidates: every() over an empty list is true of nothing, and a
    // list made without step readings that shows none of them would prove nothing
    const seededShown = cards.filter((c) => named.has(c.id));
    // no step reading was made today, so no card takes a place by a new step; a step card of yesterday's list keeps
    // the step it showed while its market is open (watchlist/opennow.py Run.keep_step_cards, 2026-12-04)
    const stepBefore = new Set((seeded.cards ?? []).filter((c) => c.headline?.step).map((c) => c.id));
    const placed = (c) => ["deadline", "dated"].includes(c.place) || (c.place === "new step" && stepBefore.has(c.id) && !!c.headline?.step);
    report.row(
      "the list is made without the step readings",
      `open.out runs (it checks ${LITE}: free); the day is "updated" (not the last list kept), ${GEMMA} answered no step prompt, and the list holds 1 to 3 cards, at least one of them a seeded named candidate (${[...named].join(", ")}), no card's place a new step ("deadline" or "dated", or "new step" only for a step card of yesterday's list, its step on its face)`,
      `the run ${ended?.run.state ?? "did not end"}; open.out ${out?.state}, gate:open.out ${gateLine(outRec)}; today's list ${today?.day} ${today?.status} with ${cards.length} card(s) (${cards.map((c) => `${c.id}: ${c.place}${stepBefore.has(c.id) ? " (a step card yesterday)" : ""}`).join(", ") || "none"}), ${seededShown.length} of them seeded named candidate(s); ${answered.length} step prompt(s) answered`,
      out?.state === "done" && outRec?.state === "free" && today?.day === run.day && today?.status === "updated" && !answered.length && cards.length >= 1 && cards.length <= 3 && seededShown.length >= 1 && cards.every(placed),
    );
  }

  // the page, reloaded: today's list, no hedging
  {
    const P = await openPage(browser, stack);
    g.pages.push(P);
    await P.reload();
    await P.locator(".wl-open .cl-meta").first().waitFor({ timeout: 30_000 }).catch(() => {});
    await sleep(1500);
    const meta = await openMeta(P);
    const words = await openWords(P);
    const want = today?.run_at ? `Updated ${stampET(isoS(today.run_at))}` : null;
    const h = hedging(words);
    const ok = !!want && meta.toUpperCase().includes(want.toUpperCase()) && !h.length;
    report.row(
      "the page after a reload: today's list",
      `Open now's header reads "${want}" (today's run), with no hedging words`,
      `Open now reads "${meta}"; its words outside the cards: "${words.slice(0, 300)}"; hedging: ${h.join(", ") || "none"}`,
      ok,
    );
    if (!ok) await report.shot(P, "allday-today");
  }

  // the report
  {
    const rep = ended ? reportOf(await stack.status(), ended.run.started_at) : null;
    const m = rep?.summary?.match(/stayed busy from (\d\d:\d\d) to (\d\d:\d\d)/);
    // "to" is the last check's time: the first cron tick at or after the stop, so its minute can be the next one
    const ends = [hm(stopAt), ...(third.probe ? [hm(third.probe.worker_at)] : [])];
    report.row(
      "the report says Open now stayed busy",
      `the run's report is partial and says "${GEMMA} stayed busy from ... to ${[...new Set(ends)].join(" or ")}" (the stop, or the last check made at the first tick after it)`,
      `report ${rep ? `${rep.status}: "${rep.summary}"` : "not found"}; the run's problems: ${JSON.stringify(ended?.run.meta?.problems ?? [])}`,
      rep?.status === "partial" && !!m && ends.includes(m[2]) && rep.summary.includes(`${GEMMA} stayed busy`),
    );
  }

  // the next morning: a new daily run, the finished one left as it was
  {
    const before = (await stack.run(id))?.run;
    await stack.cron.stop();
    await stack.vercel.fault({ status: 503, error: "DEPLOYMENT_PAUSED" }); // the new run does no real work here
    const next = dayShift(run.day, 1);
    await stack.clock(torontoAt(next, "04:00"));
    await stack.tick();
    const made = await stack.run(`daily:${next}`);
    const after = (await stack.run(id))?.run;
    const same = !!before && !!after && ["state", "finished_at", "deadline", "started_at"].every((k) => before[k] === after[k]) && JSON.stringify(before.meta) === JSON.stringify(after.meta);
    report.row(
      "the next morning",
      `the clock at the next 04:00 Toronto: daily:${next} is made, and ${id} is left as it was`,
      `daily:${next} ${made?.run.state ?? "not made"}; ${id} ${before?.state} before, ${after?.state} after (finished_at ${before?.finished_at} → ${after?.finished_at})`,
      ["queued", "running"].includes(made?.run.state) && same,
    );
  }
});

// names: clock moves; flash-lite busy, then free
await group("names", 12, {}, async (g) => {
  const { stack } = g;
  namedCards(stack);
  stack.models({ [GEMMA]: "free", [LITE]: "busy" });
  const run = await startDaily(g);
  const { id, tr } = run;
  const first = await nextProbe(stack, tr, LITE, "open.name", 25 * MIN);
  if (!first.probe) throw new Error(`open.name never checked ${LITE}: ${first.why} (no unnamed story in the live pool), so this group proves nothing`);
  const rec = await busyRecord(stack, id, "open.name", 3 * MIN);
  const closedAt = await within(run.at + 15 * MIN - Date.now(), () => tr.t.first["closed.publish done"] ?? null);
  {
    const j = (await stack.run(id))?.jobs.find((x) => x.kind === "open.name");
    const names = callsOf(stack, LITE, "names");
    report.row(
      "names wait for a busy flash-lite",
      `open.name checks ${LITE} (busy: 503, Retry-After 30) and waits (gate:open.name busy, open.name queued with a later) with no names asked; Recently closed publishes within 15 min of the run's start; the model lane is never paused`,
      `gate:open.name ${gateLine(rec)}; open.name ${j?.state} with ${j?.laters} later(s); ${names.length} names prompt(s); closed.publish done ${closedAt ? `${secs(run.at, closedAt)} s` : "not within 15 min"} after the run was made; model lane pauses: ${tr.modelPaused().join("; ") || "none"}`,
      rec?.last?.status === 503 && rec.last?.retry_after === 30 && j?.state === "queued" && j.laters >= 1 && !names.length && !!closedAt && !tr.modelPaused().length,
    );
  }
  if (!rec) throw new Error("open.name never recorded its wait (gate:open.name busy with a next check)");

  // flash-lite free, the clock at the next check (once a check going on now, if any, has set it)
  stack.models({ [GEMMA]: "free", [LITE]: "free" });
  const switchAt = Date.now();
  await notLeased(tr, "open.name", 2 * MIN);
  const latest = await gateOf(stack, id, "open.name");
  if ((latest?.next_at ?? 0) > (await stack.workerNow())) await stack.clock(latest.next_at);
  const ended = await stack.waitRun(id, { ms: 30 * MIN }).catch(() => null);
  const names = callsOf(stack, LITE, "names").filter((c) => c.at * 1000 >= switchAt && c.status === 200);
  const steps = callsOf(stack, GEMMA, "steps").filter((c) => c.status === 200);
  const jobs = ended?.jobs ?? [];
  const states = ["open.name", "open.news", "open.read", "open.out"].map((k) => [k, jobs.find((x) => x.kind === k)?.state]);
  const today = ((await openDoc(stack)).days ?? [])[0];
  report.row(
    "flash-lite free again: names, then the rest, and the day is updated",
    `with ${LITE} free and the clock at the next check, names are asked, open.news, open.read (its step prompts answered) and open.out run, and the day is "updated"; the model lane is never paused`,
    `${names.length} names prompt(s) answered since the switch; ${steps.length} step prompt(s) answered${steps.length ? "" : " (none at all once Gemma was free: this group proves nothing)"}; ${states.map(([k, s]) => `${k} ${s}`).join(", ")}; the run ${ended?.run.state ?? "did not end"}; today's list ${today?.day} ${today?.status}; model lane pauses: ${tr.modelPaused().join("; ") || "none"}`,
    names.length > 0 && steps.length > 0 && states.every(([, s]) => s === "done") && today?.day === run.day && today?.status === "updated" && !tr.modelPaused().length,
  );
});

// refused: real time; Gemma's key refused (flash-lite free, so the "already out" checks finish and the day is made
// without step readings), then a stack on today's answers
await group("refused", 16, {}, async (g) => {
  const { stack } = g;
  namedCards(stack);
  stack.models({ [GEMMA]: "refused", [LITE]: "free" });
  const run = await startDaily(g);
  const { id, tr } = run;
  const ended = await stack.waitRun(id, { ms: 35 * MIN }).catch(() => null);
  const probes = callsOf(stack, GEMMA, "probe");
  if (!probes.length) throw new Error(`open.read never checked ${GEMMA} (it had nothing to read; the run ${ended?.run.state ?? tr.t.run?.state}), so this group proves nothing`);
  const rec = await gateOf(stack, id, "open.read");
  const jobs = ended?.jobs ?? (await stack.run(id))?.jobs ?? [];
  const waited = jobs.filter((j) => j.kind.startsWith("open.") && j.laters > 0);
  const today = ((await openDoc(stack)).days ?? [])[0];
  const rep = ended ? reportOf(await stack.status(), ended.run.started_at) : null;
  report.row(
    "a refused key never waits",
    `${GEMMA}'s check gets a 403: gate:open.read is unavailable (refused), no Open now job waits (no later), the day is "updated" (made without step readings) and the report says "could not be used (probe: HTTP 403...)"`,
    `${GEMMA}'s check HTTP ${probes[0].status}; gate:open.read ${gateLine(rec)} (${JSON.stringify(rec?.unavailable ?? null)}); laters: ${jobs.filter((j) => j.kind.startsWith("open.")).map((j) => `${j.kind} ${j.laters}`).join(", ")}; the run ${ended?.run.state ?? "did not end"}; today's list ${today?.day} ${today?.status}; report ${rep ? `${rep.status}: "${rep.summary}"` : "not found"}; the run's problems: ${JSON.stringify(ended?.run.meta?.problems ?? [])}`,
    probes[0].status === 403 && rec?.state === "unavailable" && rec.unavailable?.result === "refused" && !waited.length && !!ended && today?.day === run.day && today?.status === "updated" && /could not be used \(probe: HTTP 403/.test(rep?.summary ?? ""),
  );
});
await group(
  "refused",
  16,
  {},
  async (g) => {
    const { stack } = g;
    namedCards(stack);
    // the models file stays empty: every model request gets today's 429 "per day"
    const run = await startDaily(g);
    const { id, tr } = run;
    const ended = await stack.waitRun(id, { ms: 35 * MIN }).catch(() => null);
    const probes = modelCalls(stack).filter((c) => c.prompt === "probe");
    const recs = await resultsOf(stack, id, "gate:");
    const jobs = ended?.jobs ?? tr.t.jobs;
    const waited = jobs.filter((j) => j.kind.startsWith("open.") && j.laters > 0);
    const held = Object.entries(recs).filter(([, r]) => ["busy", "gave_up"].includes(r?.state));
    report.row(
      "today's answers never wait",
      `with no models file line every model request gets today's 429 "per day": each check finds the quota spent (unavailable), no Open now job waits, the run ends`,
      `checks: ${probes.map((c) => `${c.model} HTTP ${c.status}`).join(", ") || "none"}; records: ${Object.entries(recs).map(([k, r]) => `${k} ${r?.state}`).join(", ") || "none"}; laters: ${jobs.filter((j) => j.kind.startsWith("open.")).map((j) => `${j.kind} ${j.laters}`).join(", ")}; ${await runLine(stack, id, run.at + run.skew)}`,
      !!ended && probes.some((c) => c.model === GEMMA) && probes.every((c) => c.status === 429) && !held.length && !waited.length,
    );
  },
  "refused-default",
);

// fallback: Gemma busy and its fallback free: the step readings go to the fallback at once, with no wait
await group("fallback", 20, {}, async (g) => {
  const { stack } = g;
  const t0 = Date.now();
  namedCards(stack);
  stack.models({ [GEMMA]: "busy", [FALLBACK]: "free", [LITE]: "free" });
  const run = await startDaily(g);
  const { id, tr } = run;
  const first = await nextProbe(stack, tr, GEMMA, "open.read", 40 * MIN);
  if (!first.probe) throw new Error(`no step reading to ask: ${first.why}. The seed's named cards gave open.read nothing to read, so this group proves nothing`);
  // nothing here waits for a model: the run goes on from its first check, so there is no next check to move the clock to
  const ended = await stack.waitRun(id, { ms: 25 * MIN }).catch(() => null);
  const steps = modelCalls(stack).filter((c) => c.prompt === "steps");
  const fSteps = steps.filter((c) => c.model === FALLBACK);
  const gSteps = steps.filter((c) => c.model === GEMMA);
  const gProbe = callsOf(stack, GEMMA, "probe")[0];
  const fProbe = callsOf(stack, FALLBACK, "probe")[0];
  const job = (ended?.jobs ?? (await stack.run(id))?.jobs ?? []).find((x) => x.kind === "open.read");
  const waitedLog = stepLog(stack).includes(`${id}|open.read|0: later (waiting)`);
  const rec = await gateOf(stack, id, "open.read");
  const fb = rec?.fallback ?? {};
  // the readings open.read stored (its result rows), the code's own ("rule") aside
  const rows = Object.values(await resultsOf(stack, id, "open.read:open_answers:")).map((v) => v?.row).filter((r) => r && r.model !== "rule");
  const left = (await resultsOf(stack, id, "open.read:left"))["open.read:left"];
  const today = ((await openDoc(stack)).days ?? [])[0];
  {
    // the two checks one claim made (the same Worker minute, a few seconds apart: the client's spacing), then the step
    // prompts: the first of them to the fallback, after its check
    const s0 = steps[0];
    const oneClaim = !!gProbe && !!fProbe && fProbe.at >= gProbe.at && fProbe.at - gProbe.at <= 30 && fProbe.worker_at - gProbe.worker_at <= 30;
    report.row(
      "a busy Gemma hands the step readings to its fallback at once",
      `open.read's first claim checks ${GEMMA} (busy: 503), then ${FALLBACK} (free: 200), and its first step prompt goes to ${FALLBACK} after that check; open.read never waits (no later, no "later (waiting)" in vercel.log) and is done`,
      `${GEMMA}'s first check ${gProbe ? `HTTP ${gProbe.status} at ${hm(gProbe.worker_at)}` : "none"}; ${FALLBACK}'s first check ${fProbe ? `HTTP ${fProbe.status}, ${(fProbe.at - (gProbe?.at ?? fProbe.at)).toFixed(1)} s after it` : "none"}; the first step prompt ${s0 ? `to ${s0.model} (HTTP ${s0.status}), ${(s0.at - (fProbe?.at ?? s0.at)).toFixed(1)} s after ${FALLBACK}'s check` : "none"}; open.read ${job?.state ?? "not made"} with ${job?.laters ?? 0} later(s)${waitedLog ? ', "later (waiting)" in vercel.log' : ""}; the run ${ended?.run.state ?? "did not end within 25 min"}`,
      gProbe?.status === 503 && fProbe?.status === 200 && oneClaim && s0?.model === FALLBACK && s0.at >= fProbe.at && job?.state === "done" && !job.laters && !waitedLog,
    );
  }
  report.row(
    "the step prompts go to the fallback, none to Gemma",
    `every step prompt goes to ${FALLBACK} and is answered (200), none to ${GEMMA}; every step reading open.read stored is ${FALLBACK}'s`,
    `${fSteps.length} step prompt(s) to ${FALLBACK} (HTTP ${[...new Set(fSteps.map((c) => c.status))].join(", ") || "-"}), ${gSteps.length} to ${GEMMA}, ${steps.length} in all; ${rows.length} stored reading(s), by ${[...new Set(rows.map((r) => r.model))].join(", ") || "-"}`,
    fSteps.length > 0 && fSteps.every((c) => c.status === 200) && !gSteps.length && steps.length === fSteps.length && rows.length > 0 && rows.every((r) => r.model === FALLBACK),
  );
  report.row(
    'gate:open.read is "fallback"',
    `gate:open.read's state is "fallback": its model ${GEMMA}, its last check ${GEMMA}'s (busy, HTTP 503), its fallback ${FALLBACK} (free at its last check, used by a claim or more), and no busy spell (it never waited)`,
    `gate:open.read ${gateLine(rec)}; its fallback ${JSON.stringify(fb)}; busy since ${rec?.busy_since ?? "-"}, spells ${JSON.stringify(rec?.spells ?? [])}, waited ${rec?.waited_s ?? 0} s`,
    rec?.state === "fallback" && rec.model === GEMMA && rec.last?.result === "busy" && rec.last?.status === 503 && fb.model === FALLBACK && fb.uses >= 1 && fb.last?.result === "free" && !rec.busy_since && !(rec.spells ?? []).length && !(rec.waited_s > 0),
  );
  report.row(
    "the day is made with the fallback's step readings",
    `the day (${run.day}) is "updated", made with step readings (open.read:open_answers: rows), and the step readings were not given up (open.read:left's steps_down and down none)`,
    `today's list ${today?.day} ${today?.status} with ${today?.cards?.length ?? 0} card(s) (${(today?.cards ?? []).map((c) => `${c.id}: ${c.place}`).join(", ") || "none"}); ${rows.length} stored step reading(s); open.read:left steps_down ${JSON.stringify(left?.steps_down ?? null)}, down ${JSON.stringify(left?.down ?? null)}`,
    today?.day === run.day && today?.status === "updated" && rows.length > 0 && !!left && !left.steps_down && !left.down,
  );
  {
    const st = await stack.status();
    const rep = ended ? reportOf(st, ended.run.started_at) : null;
    const summary = rep?.summary ?? "";
    // the line daily.end writes for a gate whose fallback read (watchlist/steps.py _fallback_lines): from its first use
    const want = fb.first_at ? `Open now's step readings ran on ${FALLBACK} while ${GEMMA} was busy (from ${hm(fb.first_at)})` : null;
    report.row(
      "the report names the fallback",
      `the run's report (job_runs) says "Open now's step readings ran on ${FALLBACK} while ${GEMMA} was busy (from ${fb.first_at ? hm(fb.first_at) : "HH:MM"})", with no "stayed busy" or "waited" line`,
      `report ${rep ? `${rep.status}: "${summary}"` : "not found"}`,
      !!want && summary.includes(want) && !/stayed busy/.test(summary) && !/\bwaited\b/.test(summary),
    );
    const status = await stack.python(["-m", "backend.status"]);
    const line = status.out.split("\n").find((l) => l.includes(id)) ?? "";
    report.row(
      "backend.status shows the run",
      `python3 -m backend.status (exit 0) lists ${id} as done with no "(Open now waited ...)" note, and its report with the fallback's line`,
      `exit ${status.code}; the run's line "${norm(line)}"; the fallback's line ${want && status.out.includes(want) ? "among its reports" : "not among its reports"}`,
      status.code === 0 && /\bdone\b/.test(line) && !/Open now waited/.test(line) && !!want && status.out.includes(want),
    );
  }
  say(`fallback: the group took ${secs(t0)} s`);
});

report.finish(ONLY.join("-"));
