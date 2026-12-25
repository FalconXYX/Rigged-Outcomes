# Rigged Outcomes

Detects potential insider trading on Polymarket prediction markets by analyzing who traded profitably before major outcomes occurred.

Live at **https://parthjain.ca/Rigged-Outcomes/**. Why things are built the way they are: [`docs/DECISIONS.md`](docs/DECISIONS.md). What runs where and how it connects: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## The Idea

Someone who knows how a prediction market will resolve before the public does can bet on the answer early. Rigged Outcomes finds those bets in a market's trades (big winning positions from new accounts, or from accounts that put almost everything on one market) and keeps a daily watchlist of markets where it could happen next.

---

## Quick Start

**Install dependencies** (Python 3.12, Node 24; run everything from the repo root):

```bash
pip install -r requirements.txt     # requests, pandas, numpy, tzdata
npm --prefix web install            # the site's packages
npm --prefix worker install         # the API's packages
```

**Run it locally:**

```bash
cp worker/.dev.vars.example worker/.dev.vars   # once: the API's local settings (uncomment STEP_URL)
npm --prefix worker run migrate:local          # once: the local database's tables
npm --prefix worker run dev                    # the API at http://127.0.0.1:8788
python3 -m backend.dev_server --port 9601      # the step function the API wakes
export WATCHLIST_API_URL=http://localhost:8788 WATCHLIST_JOB_TOKEN=dev-job-token
python3 -m backend.site originals              # once: the original markets into the local database
python3 -m watchlist.sync catalog              # what visitors may add, mark or watch
VITE_API_URL=http://localhost:8788 VITE_TURNSTILE_SITEKEY=1x00000000000000000000AA \
  npm --prefix web run dev                     # the site at http://localhost:5173
```

**Add a market by hand** (what "Add to main page" does; it saves to the API in `WATCHLIST_API_URL`):

```bash
python3 -m pipeline.add_market --condition-id 0x... --slug SLUG --outcome Yes [--dry-run]
```

**Test it** (no test calls Gemini or touches the live site):

```bash
for t in tests/test_*.py; do python3 "$t" || break; done   # the Python tests
npm --prefix worker test                                 # the API on a throwaway database
npm --prefix web test                                    # when the site asks the API again, and its kept markers
node tests/end-to-end/scenarios/smoke.mjs                # one add through the whole stack in a browser (more in docs/BACKEND.md)
```

**Optional features** need `GEMINI_API_KEY`, in the environment or in `.env` in the folder above the repo: the [Watchlist](#watchlist) and the [insider score](#insider-score).

Every push to `main` publishes the site to GitHub Pages (`.github/workflows/deploy.yml`) and deploys the step function on Vercel, and the Worker too when it changes `worker/`. A new D1 migration is applied by hand before that push ([`docs/DEPLOY.md`](docs/DEPLOY.md)).

---

## What It Does

1. **Fetches** every trade of a closed Polymarket market from Polymarket's Data API v2.
2. **Cleans** the trades into positions: one row per wallet, outcome and side.
3. **Identifies** suspicious whales: big winning bets from brand-new accounts, or from accounts that staked almost everything on this one market.
4. **Visualizes** each market: a bet timeline with replay and visitors' markers, and the flagged traders.
5. **Watches** for new cases: a daily list of open markets ending soon whose answer a few people will know first, and one of closed markets someone may have known early.
6. **Adds** a closed market to the main page in minutes: from the Watchlist, from a Polymarket link pasted on the home page, or by itself once a watched market closes. A pasted market with no result yet can be watched, and the daily run adds it once it has one.

---

## Engineering Highlights

- **Polymarket client** (`pipeline/polymarket_api.py`): every fetch goes through Gamma and Data API v2, and a failed fetch raises instead of reading as "no trades", so a busy wallet is never scored as brand new.
- **Whale histories** (`pipeline/scrape_insiders.py`): each whale's earlier trades are summed page by page as they arrive, so ten wallets at once take a few MB.
- **Adds in steps** (`backend/add_steps.py`, `pipeline/add_market.py`): an add runs the pipeline in memory across Vercel calls under 300 s, checkpointing each whale, and saves the page in D1, so the market shows with no site build.
- **Job queue** (`worker/src/queue.ts`, `worker/src/cron.ts`): a Cloudflare Worker keeps every run and job in D1, an every-minute cron in Toronto time picks up any missed tick, and only the main lane saves the state, so saves never race.
- **Step function** (`api/step.py`, `backend/runtime.py`): checks the Worker's signed wake-up, then runs each job to the call's deadline and reports it done, partial or later.
- **Lists from the news** (`watchlist/opennow.py`, `watchlist/upsets.py`, `watchlist/steps.py`): word rules cut the markets before any model call, the models read only market text and headlines, and fixed rules check every answer and choose the cards. A busy model is waited out without blocking other work.
- **End-to-end tests** (`tests/end-to-end/`): each scenario starts its own copy of the whole stack and clicks through it in a browser, with a stand-in for Gemini.

---

## Insider Score

Optional. Gemini's Decisions API gives every whale a 0–100 score and a band from its timing, the odds it paid, its size and its account's history ([`docs/WALLET_RUBRIC.md`](docs/WALLET_RUBRIC.md)). The rubric is one file, [`rubric/wallet_rubric.toml`](rubric/wallet_rubric.toml): edit it, then run `python3 -m backend.rubric check` and `python3 -m backend.rubric score --all`.

**Setup:** `WALLET_SCORES=on` and `GEMINI_API_KEY` in the Vercel project's settings.

---

## Watchlist

Two lists the backend's daily run makes with free Gemini and Gemma models from market text and Google News headlines, with no prices, trades or wallets. **Open now** (`watchlist/opennow.py`) shows up to 3 open markets ending soonest whose answer a few people will know first; "Watch this market" adds one to the main page once it closes. **Recently closed** (`watchlist/upsets.py`) shows up to 3 of yesterday's closed markets someone may have known early; "Add to main page" analyzes one.

**Setup:** `GEMINI_API_KEY` in the Vercel project's settings, or locally in the environment or in `.env` in the folder above the repo.

---

## Backend

A Cloudflare Worker and its D1 database (the API, job queue, schedule and everything published) wake a Vercel function that does the work in short steps, both on free plans; GitHub only builds the site ([`docs/BACKEND.md`](docs/BACKEND.md)). The daily run starts at 04:00 Toronto time, with a catch-up from 10:00 when work is left, and an add starts the moment it is clicked.

**Setup:** [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Data Flow

"Add to main page" (a Watchlist card or a pasted link) → the Worker queues an `add` run → the step function (`backend/add_steps.py`, through `pipeline/add_market.py`):

- `pipeline/polymarket_api.py` (every fill, page by page) → `pipeline/cleandata.py` (positions) → the clean CSV
- `pipeline/scrape_insiders.py` (each whale's history and flags) → the insiders CSV
- `pipeline/export.py` → the market's page and index entry

all in memory, saved in D1 (`backend/site.py`: the page, the two CSVs, the index) and served by the Worker at `/api/data/`. The 7 original markets (`markets.json`) are saved the same way, by `python3 -m backend.site originals`.

---

## markets.json Structure

Each market needs:

- `name`: Short identifier (the site's URL: `#/m/<name>`)
- `slug`: Polymarket market slug
- `output`: the CSVs' name prefix
- `correct_outcome`: "Yes" or "No" (what actually happened)
- `timeRanges` (optional): Define "Normal" vs "Leadup" periods for analysis (`YYYY-MM-DD-HH:MM`, US/Eastern)
- `importantDates` (optional): Events drawn on the timeline
- `highlightedUsers` (optional): Named traders to track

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

Either sets `is_suspicious`; both at once is *critical* on the site. The "Leadup" period on the timeline shows who only appeared in the final hours.

---

## Routes

| Route | Page |
|---|---|
| `#/` | Home: every market as a card |
| `#/m/<name>` | Bet timeline with replay and visitors' markers; `/traders`: flagged traders; `/score`: their insider scores |
| `#/watchlist` | Open now and Recently closed |

---

## Tech Stack

- **Analysis:** Python 3.12, pandas, NumPy, requests
- **Site:** React 19, TypeScript, Vite, D3
- **API, queue and storage:** Cloudflare Workers, D1
- **Step function:** Vercel (Python)
- **Models:** Gemini and Gemma on the free Gemini API (the Interactions and Decisions APIs)
- **Bot check:** Cloudflare Turnstile
- **Hosting:** GitHub Pages
- **End-to-end tests:** Playwright with Chromium

---

## Credit

Market and trade data from [Polymarket](https://polymarket.com)'s Gamma and Data APIs, and headlines from Google News. Built on the original class project, whose Dash apps and CSVs are on the `original-project` branch.
