# Architecture

```mermaid
flowchart LR
  browser["Visitor's browser"]
  subgraph gh["GitHub Pages"]
    site["Static site: parthjain.ca/Rigged-Outcomes"]
  end
  subgraph cf["Cloudflare"]
    cron["Cron Trigger, every minute"]
    worker["Worker API (worker/)"]
    d1[("D1 database")]
  end
  subgraph vc["Vercel"]
    step["Python step function (api/step.py)"]
  end
  subgraph out["Outside services"]
    turnstile["Cloudflare Turnstile"]
    gamma["Polymarket Gamma API"]
    dataapi["Polymarket Data API v2"]
    kalshi["Kalshi API"]
    news["Google News RSS"]
    gemini["Gemini API: gemini-3.5-flash-lite, gemini-3.1-flash-lite, gemini-3-flash-preview, gemma-4-31b-it, gemini-decision-1"]
  end
  browser -->|"page and scripts"| site
  browser -->|"bot-check widget"| turnstile
  browser -->|"data files /api/data/, and add, watch, markers + token"| worker
  cron -->|"tick: schedule, watchdog"| worker
  worker -->|"verify token"| turnstile
  worker -->|"look up a pasted link"| gamma
  worker -->|"look up a pasted link"| kalshi
  worker -->|"runs, jobs, files, visitors' rows"| d1
  worker -->|"wake: POST /api/step signed with WAKE_SECRET"| step
  step -->|"claim job / report result, read and save files (JOB_TOKEN)"| worker
  step -->|"markets, events"| gamma
  step -->|"trades, wallet histories"| dataapi
  step -->|"markets, events, trades"| kalshi
  step -->|"headline searches"| news
  step -->|"labels, verdicts, readings, scores"| gemini
```

## What Runs Where

| Host | What it does | How it deploys |
|---|---|---|
| GitHub Pages | The static site (`web/`), built with the Worker's address and the Turnstile site key | Itself, on a push to `main` or by hand (`.github/workflows/deploy.yml`) |
| Cloudflare Worker, D1, Cron | The API, the job queue, the every-minute schedule in Toronto time, all storage, and serving `/api/data/` | Itself, on a push to `main` that changes `worker/` (Cloudflare Workers Builds). A new migration is applied by hand before that push: `cd worker && npx wrangler d1 migrations apply rigged-outcomes --remote` |
| Vercel (Python) | Every job's work, in calls under 300 s, one job at a time in each lane (`main`, `news`, `model`, `add`) | Itself, on a push to `main` only (`vercel.json`) |

## Add to Main Page

1. A visitor presses "+ Add to main page" on a Recently closed card, or pastes a Polymarket link into "+ Add a market" on the home page (`GET /api/lookup`: the Worker reads the link's markets from Gamma).
2. `POST /api/request` with a Turnstile token: the Worker checks the token and the daily limit, records the request `approved`, makes an `add` run with its jobs, and wakes the `add` lane.
3. `add.fetch` checks the market on Gamma, reads every trade from Data API v2, cleans them into positions, lists the whales and spawns `add.whales` batches of 40, which sum each whale's earlier trades.
4. `add.export` flags the whales, saves `site:markets/<name>.json`, `market:<name>` and `site:index.json`, sends the catalog and marks the request `added`. The open page, asking `GET /api/request`, then shows "On the main page →" with no site rebuild.

## Watch

1. "Watch" on an Open now card, or on a pasted link with no result yet, sends `POST /api/watch` (token and daily limit). The market goes on the one watchlist for the whole site (`watches`).
2. In each daily run, `watch.check` looks each watched market up on Polymarket and sends one closed with one winner to `POST /api/job/requests`: the Worker records it `approved`, makes its `add` run and wakes the `add` lane. `daily.end`'s report takes it off the watchlist once it is on the main page or its add has failed for good, and Open now no longer lists it.

## The Daily Lists

- **04:00 Toronto:** the cron makes the `daily` run of 15 jobs and cancels any older unfinished daily or catch-up run. Its deadline is 23:00; past it no new job starts and the final jobs publish what is there.
  1. `daily.begin` loads and prunes the state and rebuilds any main-page market whose page is out of date or has no topic yet.
  2. **Recently closed:** `closed.scan` (Gamma) → `closed.label` → `closed.query` → `closed.news` (Google News) → `closed.judge` → `closed.publish` saves `site:closed.json` (`/api/data/closed.json`), up to 3 of yesterday's closed markets.
  3. **Open now:** `open.walk` (Gamma) → `open.name` → `open.news` → `open.read` (step readings) → `open.out` ("already out") → `open.publish` saves `site:open.json` (`/api/data/open.json`), up to 3 open markets ending soonest.
  4. `daily.end` sends the catalog (`PUT /api/job/catalog`: what visitors may add, mark or watch) and the run's report (`POST /api/job/done`).
- **10:00 to 12:00:** a `catchup` run, only when the daily run left Open now readings and the budget level is `ok`: `open.read` → `open.out` → `open.publish` → `daily.end` (catalog only), deadline 3 h.
- **Kalshi:** its own `daily` run (slot `kalshi-<day>`) and `catchup`, described below.

| Step | Models, first choice first |
|---|---|
| `closed.label`, `closed.query` | gemini-3.5-flash-lite, gemini-3.1-flash-lite, gemini-3-flash-preview, gemini-flash-latest, gemini-3.8-flash |
| `closed.judge` | gemini-3-flash-preview, gemini-3.5-flash-lite |
| `open.name`, `open.out` | gemini-3.5-flash-lite |
| `open.read` | gemma-4-31b-it, gemini-3.1-flash-lite |

## Kalshi

`KALSHI = "on"` in `worker/wrangler.toml` turns it on. The same jobs and code handle both sites; `pipeline/kalshi_api.py` and `worker/src/kalshi.ts` turn Kalshi's markets and trades into the form Polymarket's have.

- **Daily run:** slot `kalshi-<day>`, the same 15 jobs. The cron makes it once Polymarket's run has ended, from 04:00 to 20:00, only at budget level `ok`. Open now gets half of Polymarket's daily searches and readings.
- **Add:** `add.fetch` reads the market and every trade from Kalshi, and `add.export` saves the page. Kalshi never says who made a trade, so there is no `add.whales` and no `wallets.score`: the page shows large purchases, picked by the whale rule.
- **Watch and pasted links:** a pasted market is watched as `link:kalshi:<ticker>` and an Open now card as `kalshi:<story>`. `watch.check` in Kalshi's run looks them up.
- **Files:** `state:kalshi` and `site:kalshi/index.json`, `closed.json` and `open.json`, served at `/api/data/kalshi/`. Market pages sit with Polymarket's at `/api/data/markets/`.
- **Same story:** a Kalshi pick or card whose story is on Polymarket's lists too names it in `same_story`.

## The Insider Score

1. For a Polymarket market, `add.export` spawns `wallets.score` when Vercel's settings have `WALLET_SCORES=on` and `GEMINI_API_KEY`, and `rubric/wallet_rubric.toml` has `score_on_add = true`. It runs in the background on the `add` lane and gives way when another job is ready for that lane or the heavy slot.
2. It reads the add's saved trades, fetches each whale's history from Data API v2, builds the facts and asks the rubric's questions on gemini-decision-1 (Decisions API). When the Decisions quota is spent for the day, the step waits for the reset.
3. It saves the answers in `rubric:<name>` and publishes the market's page and index entry again with the scores (`#/m/<name>/score`).

## Where the Data Lives (D1)

| Job | Tables |
|---|---|
| Queue | `runs`, `jobs`: each run and job with its lane, lease and cursor; `job_results`: what a step hands to later steps; `news_cache`: the latest Google News search per query; `job_runs`: run reports |
| Budget | `usage`: Vercel use per Toronto day and job kind; `lanes`: pauses and wake-up back-off; `settings`: the budget level and small flags |
| Files | `job_blobs`, `job_blob_parts`, `job_blob_versions`: each site's state, the `site:*` files, `market:<name>`, `rubric:<name>`, scratch, gzipped |
| Visitors | `requests`: adds and their status; `watches`; `markers`; `quota`: the daily limits; `catalog`: what visitors may write to |
| Unused | `open_queue`, `open_decisions` |
