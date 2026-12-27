// Run with `npm run a11y` in web/ while `npm run dev` is up (another site: `npm run a11y -- <url>`; `--json <file>` saves the results).
//
// axe-core (WCAG 2.2 A + AA and best practices) on every key page and state, light and dark, at 1280 and
// 390 px wide. Prints the violations by rule for each state and exits 1 when there is any. It only opens
// panels and switches views: it never presses Watch or Add.
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { launch } from "../../tests/end-to-end/lib/browser.mjs";

const args = process.argv.slice(2);
const jsonAt = args.indexOf("--json");
const jsonFile = jsonAt === -1 ? null : args.splice(jsonAt, 2)[1];
const SITE = (args[0] ?? "http://localhost:5173/").replace(/#.*$/, "");
const AXE = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

/** Loads a route and waits for its data and entry animations to finish. */
async function open(page, hash, ready) {
  await page.goto("about:blank"); // the same address again wouldn't reload: a pop-up would still be open
  await page.goto(`${SITE}#${hash}`, { waitUntil: "networkidle" });
  await page.locator(ready).first().waitFor({ timeout: 30_000 });
  await page.waitForTimeout(1200);
}

/** The first market on home with flagged accounts (the fullest market page), else the first one. */
async function pickMarket(page) {
  await open(page, "/", "article.market-card");
  return page.evaluate(() => {
    const cards = [...document.querySelectorAll("article.market-card")];
    const flagged = cards.find((c) => [...c.querySelectorAll(".mc-fig")].some((f) => /Flagged accounts/.test(f.textContent) && !/Flagged accounts\s*0$/.test(f.textContent.trim())));
    return (flagged ?? cards[0]).querySelector("a.mc-link").getAttribute("href").replace(/^#/, "");
  });
}

/** Every state checked: a name, and how to get the page into it. */
const states = (market) => [
  { name: "home", go: (p) => open(p, "/", "article.market-card") },
  {
    name: "home, Sort & filter open",
    go: async (p) => {
      await open(p, "/", "article.market-card");
      await p.getByRole("button", { name: /Sort & filter/ }).click();
      await p.waitForTimeout(500);
    },
  },
  {
    name: "home, Add a market open",
    go: async (p) => {
      await open(p, "/", "article.market-card");
      await p.getByRole("button", { name: "Add a market" }).click();
      await p.locator("#am-link").waitFor({ timeout: 20_000 });
      await p.waitForTimeout(500);
    },
  },
  { name: "market, Timeline", go: (p) => open(p, market, 'nav[aria-label="Market views"]') },
  { name: "market, Flagged traders", go: (p) => open(p, `${market}/traders`, 'nav[aria-label="Market views"]') },
  { name: "market, Insider score", go: (p) => open(p, `${market}/score`, 'nav[aria-label="Market views"]') },
  { name: "watchlist", go: (p) => open(p, "/watchlist", "h1") },
  {
    name: "watchlist, Details open",
    go: async (p) => {
      await open(p, "/watchlist", "h1");
      for (const section of ["Open now", "Recently closed"]) {
        const details = p.getByRole("region", { name: section }).getByRole("button", { name: /^Details/ }).first();
        if (await details.count()) await details.click();
      }
      await p.waitForTimeout(800);
    },
  },
  { name: "page not found", go: (p) => open(p, "/no-such-page", "h1") },
];

const browser = await launch();
const results = [];
let market = null;
for (const theme of ["light", "dark"]) {
  for (const width of [1280, 390]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
    await ctx.addInitScript((t) => window.localStorage.setItem("ro-theme", t), theme);
    const page = await ctx.newPage();
    market ??= await pickMarket(page);
    for (const state of states(market)) {
      await state.go(page);
      // from the top of the page: lower down, the sticky header covers part of whatever is under it
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(200); // a button the pointer was on fades back to its resting colours
      await page.evaluate(AXE);
      const { violations } = await page.evaluate((tags) => window.axe.run(document, { runOnly: { type: "tag", values: tags } }), TAGS);
      const where = `${state.name} · ${theme} · ${width}px`;
      results.push({ where, violations: violations.map((v) => ({ rule: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => ({ target: n.target.join(" "), summary: n.failureSummary })) })) });
      console.log(`${violations.length ? "FAIL" : "ok  "} ${where}`);
      for (const v of violations) {
        console.log(`       ${v.id} (${v.impact}) × ${v.nodes.length}: ${v.help}`);
        for (const n of v.nodes.slice(0, 4)) console.log(`         ${n.target.join(" ")}`);
      }
    }
    await ctx.close();
  }
}
await browser.close();
if (jsonFile) writeFileSync(jsonFile, JSON.stringify({ site: SITE, market, results }, null, 2));
const failed = results.filter((r) => r.violations.length).length;
console.log(failed ? `\n${failed} of ${results.length} states have violations.` : `\nAll ${results.length} states pass.`);
process.exit(failed ? 1 : 0);
