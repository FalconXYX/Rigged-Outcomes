# Rigged Outcomes

Shows who really wins on prediction markets: the few who knew first, and the few who bet big.

Live at **https://parthjain.ca/Rigged-Outcomes/**. Why things are built the way they are: [`docs/DECISIONS.md`](docs/DECISIONS.md). What runs where and how it connects: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## The Idea

Someone who knows how a prediction market will resolve before the public does can bet on the answer early. Rigged Outcomes finds those bets in a market's trades (big winning positions from new accounts, or from accounts that put almost everything on one market) and keeps a daily watchlist of markets where it could happen next. It also shows how few bettors take the winnings: how many made big winning bets (the whales), and their share of the profit.

---

## Quick Start

**Install dependencies** (Python 3.12, Node 24; run everything from the repo root):

```bash
pip install -r requirements.txt     # requests, pandas, numpy, tzdata
npm --prefix web install            # the site's packages
npm --prefix worker install         # the API's packages
```

**Run it locally** (each of the three servers in its own terminal):

```bash
cp worker/.dev.vars.example worker/.dev.vars   # once: the API's local settings (uncomment STEP_URL)
npm --prefix worker run migrate:local          # once: the local database's tables
npm --prefix worker run dev                    # the API at http://127.0.0.1:8788
WATCHLIST_API_URL=http://localhost:8788 WATCHLIST_JOB_TOKEN=dev-job-token WAKE_SECRET=dev-wake-secret \
  python3 -m backend.dev_server --port 9601    # the step function the API wakes
export WATCHLIST_API_URL=http://localhost:8788 WATCHLIST_JOB_TOKEN=dev-job-token
git fetch origin original-project:original-project   # once: the original markets' CSVs
python3 -m backend.site originals              # once: the original markets into the local database
python3 -m watchlist.sync catalog              # what visitors may add, mark or watch
VITE_API_URL=http://localhost:8788 VITE_TURNSTILE_SITEKEY=1x00000000000000000000AA \
  npm --prefix web run dev                     # the site at http://localhost:5173
```

**Add a market by hand** (sends it to the API in `WATCHLIST_API_URL`, and the backend adds it as "Add to main page" does):

```bash
python3 -m pipeline.add_market --condition-id 0x... --slug SLUG --outcome Yes [--dry-run]
python3 -m pipeline.add_market --slug TICKER --outcome Yes [--dry-run]   # a Kalshi market
```

**Test it** (no test calls Gemini or touches the live site):

```bash
for t in tests/test_*.py; do python3 "$t" || break; done   # the Python tests
npm --prefix worker test                                 # the API on a throwaway database (ports 8788 to 8792 must be free)
npm --prefix web test                                    # the site's figures, formats and timeline, when it asks the API again, and its kept markers
node tests/end-to-end/scenarios/smoke.mjs                # one add through the whole stack in a browser (setup and more in docs/BACKEND.md)
```

On an Apple silicon Mac, run `git config core.hooksPath .githooks` once: each push then runs the tests of the parts it changes, and a failing one stops it.

**Optional features** need `GEMINI_API_KEY`, in the environment or in `.env` in the folder above the repo: the [Watchlist](#watchlist), the [insider score](#insider-score) and [Kalshi](#kalshi)'s lists.

Every push to `main` publishes the site to GitHub Pages (`.github/workflows/deploy.yml`) and deploys the step function on Vercel, and the Worker too when it changes `worker/`. A new D1 migration is applied by hand before that push ([`docs/DEPLOY.md`](docs/DEPLOY.md)). The published page runs only its own scripts and Turnstile's (`web/vite.config.ts`).

---

## What It Does

1. **Fetches** every trade of a closed Polymarket market from Polymarket's Data API v2.
2. **Cleans** the trades into positions: one row per wallet, outcome and side.
3. **Identifies** suspicious whales: big winning bets from brand-new accounts, or from accounts that staked almost everything on this one market.
4. **Visualizes** each market: a bet timeline with replay and visitors' markers, the whales' share of the winnings, and the flagged traders. Regular bettors are blue with a person icon, whales yellow with a whale's tail, and suspicious accounts coral or red with a hat and glasses.
5. **Filters** the home page's markets by topic, result and flags, and sorts them by date, volume or how suspicious they are.
6. **Watches** for new cases: a daily list of open markets ending soon whose answer a few people will know first, and one of closed markets someone may have known early.
7. **Adds** a closed market to the main page in minutes: from the Watchlist, from a Polymarket link pasted on the home page, or by itself once a watched market closes. A pasted market with no result yet can be watched, and the daily run adds it once it has one.

---

## Engineering Highlights

- **Market readers** (`pipeline/polymarket_api.py`, `pipeline/kalshi_api.py`): Kalshi's markets and trades are turned into the form Polymarket's have, so the same rules, lists and page builder read both. A failed fetch raises instead of reading as "no trades", so a busy wallet is never scored as brand new.
- **Whale histories** (`pipeline/scrape_insiders.py`): each whale's earlier trades are summed page by page as they arrive, so ten wallets at once take a few MB.
- **Adds in steps** (`backend/add_steps.py`, `pipeline/add_market.py`): an add runs the pipeline in memory across Vercel calls under 300 s, checkpointing each whale, and saves the page in D1, so the market shows with no site build.
- **Job queue** (`worker/src/queue.ts`, `worker/src/cron.ts`): a Cloudflare Worker keeps every run and job in D1, an every-minute cron in Toronto time picks up any missed tick, and only the main lane saves the state, so saves never race.
- **Step function** (`api/step.py`, `backend/runtime.py`): checks the Worker's signed wake-up, then runs each job to the call's deadline and reports it done, partial or later.
- **Lists from the news** (`watchlist/opennow.py`, `watchlist/upsets.py`, `watchlist/steps.py`): word rules cut the markets before any model call, the models read only market text and headlines, and fixed rules check every answer and choose the cards. A busy model is waited out without blocking other work.
- **Home page animation** (`web/src/views/home/heroScene.ts`): plays the four steps (Fetch, Clean, Identify, Visualize) on a canvas, and pointing at a step plays it again. The picture depends only on the time, the window and the pointer, so its layout is tested without a browser.
- **End-to-end tests** (`tests/end-to-end/`): each scenario starts its own copy of the whole stack and clicks through it in a browser, with a stand-in for Gemini.

---

## Insider Score

Optional. Gemini's Decisions API gives every whale a 0–100 score and a band from its timing, the odds it paid, its size and its account's history ([`docs/WALLET_RUBRIC.md`](docs/WALLET_RUBRIC.md)). The rubric is one file, [`rubric/wallet_rubric.toml`](rubric/wallet_rubric.toml): edit it, run `python3 -m backend.rubric check`, then score again as [its guide](docs/WALLET_RUBRIC.md#scoring) shows.

**Setup:** `WALLET_SCORES=on` and `GEMINI_API_KEY` in the Vercel project's settings, or locally in the step function's environment.

---

## Watchlist

Two lists the backend's daily run makes with free Gemini and Gemma models, which read market text and Google News headlines and no prices, trades or wallets. **Open now** (`watchlist/opennow.py`) shows up to 3 open markets due soon whose answer a few people will know first, starting with any whose next step is in the news; "Watch" adds one to the main page once it closes. **Recently closed** (`watchlist/upsets.py`) shows up to 3 of yesterday's closed markets someone may have known early; "Add to main page" analyzes one.

**Setup:** `GEMINI_API_KEY` in the Vercel project's settings, or locally in the environment or in `.env` in the folder above the repo.

---

## Kalshi

Optional. The backend does the same for Kalshi's markets: after Polymarket's daily run it makes Kalshi's own Open now and Recently closed lists, and it adds and watches markets by their ticker. Kalshi never says who made a trade, so its markets have large purchases, picked by the [whale rule](#insider-detection-logic), instead of flagged traders and insider scores. The Worker serves its index and lists at `/api/data/kalshi/`.

**Setup:** `KALSHI = "on"` in `worker/wrangler.toml`, or `KALSHI=on` in `worker/.dev.vars` locally.

---

## Backend

A Cloudflare Worker and its D1 database (the API, job queue, schedule and everything published) wake a Vercel function that does the work in short steps, both on free plans; GitHub only builds the site ([`docs/BACKEND.md`](docs/BACKEND.md)). The daily run starts at 04:00 Toronto time, with a catch-up from 10:00 when work is left, and an add starts the moment it is clicked.

**Setup:** [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Data Flow

"Add to main page" (a Watchlist card or a pasted link) → the Worker queues an `add` run → the step function (`backend/add_steps.py`, through `pipeline/add_market.py`):

- `pipeline/polymarket_api.py` or `pipeline/kalshi_api.py` (every trade, page by page) → `pipeline/cleandata.py` (positions) → the clean CSV
- `pipeline/scrape_insiders.py` (each whale's history and flags, Polymarket only) → the insiders CSV
- `pipeline/export.py` → the market's page and index entry

all in memory, saved in D1 (`backend/site.py`: the page, the two CSVs, the index) and served by the Worker at `/api/data/`. The original markets (`markets.json`) are saved the same way, by `python3 -m backend.site originals`.

---

## markets.json Structure

Each market needs:

- `name`: Short identifier (the site's URL: `#/m/<name>`)
- `slug`: Polymarket market slug
- `output`: the CSVs' name prefix
- `correct_outcome`: "Yes" or "No" (what actually happened)
- `topic` (optional): The home page filter it stands under (`world`, `politics`, `business`, `tech` or `culture`)
- `timeRanges` (optional): Named periods the timeline can show, such as "Normal" and "Leadup" (`YYYY-MM-DD-HH:MM`, US/Eastern)
- `importantDates` (optional): Events drawn on the timeline
- `highlightedUsers` (optional): Named traders to track, always counted as whales

Example:

```json
{
  "name": "usiran",
  "slug": "us-strikes-iran-by-february-28-2026-...",
  "output": "USxIranStrikesFeb28",
  "correct_outcome": "Yes",
  "timeRanges": {
    "Leadup": { "start": "2026-02-26-00:00", "end": "2026-02-28-01:08" }
  }
}
```

---

## Key Columns

**Raw trades:** `user_id` (wallet address), `outcome` (Yes or No), `side` (BUY or SELL), `contracts`, `dollar_amount`, `odds` (price per contract), `timestamp`

**Clean CSV (`_clean.csv`):** one row per user/outcome/side, with `avg_odds`, `win_status` (WIN or LOSS), `first_trade` / `last_trade` and `num_trades`

**Insiders CSV (`_insiders.csv`):** `market_position` (USD on the winning outcome), `prior_bet_count`, `portfolio_concentration` and the flags below

---

## Insider Detection Logic

Whales are BUY positions on the winning outcome worth at least 0.1% of the market's volume (clamped to $1,000–$5,000), bought under 99¢. Flags whales who:

1. Are a new account (`is_first_x`): 10 or fewer trades before this market
2. Are concentrated (`Is_percent`): this bet is at least 80% the size of everything they staked before it

Either sets `is_suspicious`; both at once is *critical* on the site. Where `markets.json` names a "Leadup" period, the timeline shows who bet just before the answer.

---

## Routes

| Route | Page |
|---|---|
| `#/` | Home: every market as a card; `?topic=<topic>` shows one topic |
| `#/m/<name>` | Bet timeline with replay and visitors' markers; `/traders`: flagged traders; `/score`: their insider scores |
| `#/watchlist` | Open now and Recently closed |

---

## Tech Stack

- **Analysis:** Python 3.12, pandas, NumPy, requests
- **Site:** React 19, TypeScript, Vite, D3, Primer
- **API, queue and storage:** Cloudflare Workers, D1
- **Step function:** Vercel (Python)
- **Models:** Gemini and Gemma on the free Gemini API (the Interactions and Decisions APIs)
- **Bot check:** Cloudflare Turnstile
- **Hosting:** GitHub Pages
- **End-to-end tests:** Playwright with Chromium

---

## Credit

Market and trade data from [Polymarket](https://polymarket.com)'s Gamma and Data APIs and [Kalshi](https://kalshi.com)'s public API, and headlines from Google News. The interface uses GitHub's [Primer](https://primer.style) components and icons. Built on the original class project, whose Dash apps and CSVs are on the `original-project` branch.
