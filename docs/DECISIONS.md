# Decisions

Why Rigged Outcomes is built the way it is: one row per decision that still holds. How the backend works is in [BACKEND.md](BACKEND.md); setup is in [DEPLOY.md](DEPLOY.md).

## The analysis

| Decision | Why |
|---|---|
| Every fetch uses Data API v2 (`pipeline/polymarket_api.py`) | Polymarket retired Data API v1 and the subgraph in November 2026 |
| A failed fetch raises; it is never read as "no trades" | The old fetcher scored busy wallets as brand new |
| Buys at 99¢ or more are not whales | Paying 99¢ is collecting a payout, not an informed bet |
| `pipeline/scrape_insiders.py` refuses a `correct_outcome` that contradicts `win_status` | A wrong outcome once picked superbowl's whales from the losing side |
| One whale set per market, shared by its card, timeline and traders tab | Cards and pages disagreed on 10 of 12 markets |

## Both Watchlist lists

| Decision | Why |
|---|---|
| Models read market text and news headlines only: no prices, odds, trades or wallets | Price and whale ranking didn't work; wallet analysis is too heavy for a first pass |
| Everything is free: no paid keys, no billing | A hard requirement |
| The code fetches Google News RSS and hands Gemini the headlines, through the Interactions API | The free key has no web search, and `generateContent` returns 404 for it |
| Markets with $10,000+ traded ($5,000+ for Recently closed); word rules run before any model call | Enough markets a day, and election day cost 920 calls before the rules |
| Left out: games, prices, weather, elections, public counts, central banks, official statistics | Insider knowledge can't explain them, or they are under legal lock-up |
| Targets: answers held by a small, loose group, often on any day | Firings, strikes, launches, rulings; the 7 featured markets all fit |
| The code checks every model answer against what it gave the model | Models read; fixed rules choose the cards |

## Recently closed

| Decision | Why |
|---|---|
| A market's day is the Toronto day it closed, not its end date | 44% of large markets close before their end date |
| A case: a small group held the answer and it came out at one moment; surprise only ranks | Requiring surprise acted as the rejected long-shot rule |
| `gemini-3-flash-preview`, with `gemini-3.5-flash-lite` when busy | `gemini-3.8-flash` allows only 20 requests a day |
| Up to 3 of yesterday's closes, each checked 3+ hours after closing, made at 04:00; never padded | The user asked for three from the last 24 hours |
| A ban, firing or transfer counts even when tagged sports | Rulings and personnel picks are insider cases; games are not |
| Two news searches per market; code decides what is old news | One search missed reports, and the model misjudged old news |
| A date ladder, or markets settled by the same news, count once | One story never fills two places |

## Open now

| Decision | Why |
|---|---|
| The 3 target markets due soonest; a news step moves one up but isn't needed | The user asked for three ending soon; requiring a step left too few |
| A step needs a news agency, a national outlet or two outlets, and two readings that agree | Reposts and misreadings put the wrong cards first |
| One card per story, with Polymarket's own question and deadline | One story filled several places, and rewording changed meanings |
| One search, one step reading and one "already out" check per story, capped by the budget | Open now should cost little |
| Steps are read by `gemma-4-31b-it` | Its own free allowance, separate from Gemini's |
| The model decides the steps; no one approves a card | The user asked for no review step |
| A busy model is retried every 10 minutes; step readings wait 2 hours at most | A busy Gemma can't hold the list all day |
| Every card is re-checked each day; a released game, film, show, album or book counts as out, as does a called-off event | An answer already public must never show (GTA VI) |

## Data and the site

| Decision | Why |
|---|---|
| Everything the backend keeps is in D1, nothing in git | No data branch and no bot commits |
| D1 only, no R2 | R2 can bill past its free allowance; D1 Free never charges |
| Every market and both lists come from the Worker; the 7 original markets are saved there like added ones (`python3 -m backend.site originals`) | An add or a day's lists show with no site build, and the repository holds no data |
| Files are gzip in base64 text parts, with the pointer moved last | A reader never sees half a save; D1 returns a BLOB too slowly for 10 ms of CPU |
| The site reads with ETags, a market page by version, and keeps the last good copy | Polling costs almost nothing, and the site is never empty when the API is down |
| Visitor writes need Turnstile and fit daily limits, counted by a salted IP hash | No accounts, and no address is stored |

## Kalshi

| Decision | Why |
|---|---|
| Its own lists, state and index, made by the same code | A Kalshi problem can't touch Polymarket's lists, and a page can show either or both |
| Large purchases use Polymarket's rule; no flags, traders or insider score | Kalshi never says who made a trade |
| Of a number question ("at least 1", "at least 5"), the hardest step that came true counts | The easier ones came true with it |
| Its run waits for Polymarket's and skips the day past 50% of the allowance | Polymarket's lists come first |

## The backend

| Decision | Why |
|---|---|
| A Cloudflare Worker queues and schedules; a Vercel function computes. The GitHub Actions job is gone | Free on both with no card; GitHub keeps only the site build |
| One every-minute cron that decides in Toronto time; the daily run from 04:00 | Daylight saving is handled in code; 04:00 is just after Gemini's quota resets |
| Each add is its own run | A second click is never lost |
| Steps are deadline-driven and checkpoint each item | A step never runs into Vercel's 300 s limit, and, killed, loses at most the item in flight or 10 news searches |
| One live step per lane, one heavy step at a time; only the main lane saves the state | Saves never race, and several calls can share one 2 GB instance |
| `wallets.score` runs in the background: it waits for any job of another kind ready for its lane or the heavy slot and gives way at its next checkpoint | An add lands in its usual 15–50 s whatever is being scored (600 whales take about 53 minutes) |
| Wake-ups are signed, and a firewall rule denies the rest | Junk traffic never invokes the function |
| A 30-day ledger slows, then stops, work at 50%, 65% and 80% of the allowance | Going over pauses the Vercel project for 30 days |
| The daily run's deadline is 23:00 | Open now may wait all day for a busy model |

## Tried and rejected

| Tried | Why it went |
|---|---|
| Scout, wallet dossiers and a request system | Unexplained scores and made-up "evidence"; all deleted |
| Ranking open markets by similar ended ones | Replaced by the news-step list |
| "Could a small group know?" as its own filter | Yes 95% of the time, so it filtered nothing |
| Long-shot or price-level rules | "Making 40% at 70¢ is still insider trading" |
| An open list built on scheduled releases | They are under lock-up |
