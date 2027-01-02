# Deploying Rigged Outcomes

Everything here runs on free plans.

| Piece | Where | What it does |
|---|---|---|
| The site | GitHub Pages | Static pages that read every market from the API. Rebuilt when you push `main` |
| The API | Cloudflare Worker + D1 database | Visitor actions, the job queue, the schedule (every minute, in Toronto time), and the data the site reads |
| The job | Vercel (Python function) | Builds the lists and adds markets, in short steps the API starts |
| Bot check | Cloudflare Turnstile | Runs before any visitor write |

## Before you start

- Accounts: Cloudflare, Vercel (Hobby), GitHub, and a Gemini API key from https://aistudio.google.com/apikey.
- On your computer: Node 24, Python 3.12, and the GitHub CLI (`gh`).
- Keep your secrets in a `.env` file in the folder **above** the repo, so it is never committed. The Python tools read `WATCHLIST_API_URL`, `WATCHLIST_JOB_TOKEN` and `GEMINI_API_KEY` from there.

Make random values with `openssl rand -hex 32`.

## 1. Cloudflare (the API)

Run these from `worker/`:

1. Sign in: `npx wrangler login`.
2. Create the database: `npx wrangler d1 create rigged-outcomes`. Copy the id it prints into `database_id` in `wrangler.toml`.
3. Create the tables: `npx wrangler d1 migrations apply rigged-outcomes --remote`.
4. Make the bot check. In the Cloudflare dashboard, go to **Turnstile → Add widget**. Add your site's domain as the hostname, choose **Managed**, and keep the **Site key** and **Secret key**.
5. Set the secrets. Run `npx wrangler secret put NAME` for each one and paste the value when asked:

   | Name | Value |
   |---|---|
   | `TURNSTILE_SECRET` | Turnstile's Secret key |
   | `JOB_TOKEN` | A random value: the job's key to the API |
   | `VISITOR_SALT` | A random value |
   | `WAKE_SECRET` | A random value: signs the API's calls to Vercel |
   | `WAKE_GATE` | A random value: the header the Vercel firewall lets through |

6. In `wrangler.toml`, set `ALLOWED_ORIGINS` and `TURNSTILE_HOSTNAMES` to your site's domain.
7. Deploy: `npx wrangler deploy`. It prints the API's address, for example `https://rigged-outcomes-api.<you>.workers.dev`.
8. Connect the repository, so pushes to `main` deploy the API. In the Cloudflare dashboard, open the Worker and go to **Settings → Builds**. Connect the repository with branch `main` and root directory `worker`.

## 2. Vercel (the job)

Run these from the repository root:

1. Sign in and link: `npx vercel login`, then `npx vercel link` (create a project, directory `./`).
2. Add four settings. Run `npx vercel env add NAME production --sensitive` for each one and paste the value:

   | Name | Value |
   |---|---|
   | `GEMINI_API_KEY` | Your Gemini key |
   | `WATCHLIST_API_URL` | The API's address from step 1.7 |
   | `WATCHLIST_JOB_TOKEN` | The same value as `JOB_TOKEN` |
   | `WAKE_SECRET` | The same value as the Worker's `WAKE_SECRET` |

3. Connect the repository: `npx vercel git connect`, so every push to `main` deploys the job (no other branch deploys; `vercel.json` sets that). Then deploy once now: `npx vercel deploy --prod`. It prints the production address, for example `https://rigged-outcomes.vercel.app`.
4. Put that address plus `/api/step` into `STEP_URL` in `worker/wrangler.toml`, then run `npx wrangler deploy` again from `worker/`.
5. Add the firewall rule, so only your API can start the job. In the Vercel dashboard, open the project and go to **Firewall → Configure → New Rule**:
   - **Name:** `only the Worker`
   - **If** `Request Path` `equals` `/api/step`
   - **And** `Request Header` with key `x-ro-gate` `does not equal` the `WAKE_GATE` value itself. That's the long random string, not the word "WAKE_GATE".
   - **Then:** `Deny`

   Click **Save Rule**, then **Review Changes → Publish**.
6. Check it: `curl -X POST https://<your-project>.vercel.app/api/step` should answer `403`.

## 3. GitHub (the site)

1. In the repo, go to **Settings → Secrets and variables → Actions → Variables** and add two variables:
   - `API_URL`: the API's address
   - `TURNSTILE_SITEKEY`: Turnstile's Site key
2. Go to **Settings → Pages** and set **Source** to **GitHub Actions**.
3. Put the 7 original markets in the database, from the repository root: `python3 -m backend.site originals`. It builds their pages from the CSVs on the `original-project` branch (on a fresh clone, run `git fetch origin original-project` first). Running it again changes nothing. Then run `python3 -m watchlist.sync catalog`, so visitors can add markers to them.
4. Push `main`. The "Deploy dashboard to GitHub Pages" action builds the site.

## After a code change

Pushing `main` rebuilds the site and deploys the Python job on Vercel by itself, and the Worker too when the push changes `worker/` (Cloudflare Workers Builds runs `npx wrangler deploy` in `worker/`). Only a new D1 migration is applied by hand:

| You changed | Run |
|---|---|
| `web/` | Push `main` |
| `worker/` | Push `main`. If there's a new file in `worker/migrations/`, run `cd worker && npx wrangler d1 migrations apply rigged-outcomes --remote` before the push |
| The Python job: `api/`, `backend/`, `watchlist/`, `pipeline/` | Push `main` |
| Both `worker/` and the Python job | Push `main`, after any new migration |

Run `git config core.hooksPath .githooks` once. Git then tests the parts that changed before each push, and a failing test stops the push. Run `cd worker && npm test` and the end-to-end scenarios the change can reach by hand ([BACKEND.md](BACKEND.md#run-and-test-it-locally)).

## Day to day

- **The daily run:** at 4 AM Toronto time. If a step couldn't finish, a catch-up runs at 10 AM.
- **How it's going:** `python3 -m backend.status` prints recent runs, failed steps and how much of Vercel's free allowance is used.
- **The free allowance:** new adds are turned away when Vercel use reaches 65% of the free monthly allowance, and all work stops at 80%. That keeps the account from being paused.
- **Kalshi:** set `KALSHI = "on"` in `worker/wrangler.toml` and push. `"off"` stops its daily run and refuses its links; markets already added stay.

## If something breaks

| Problem | Fix |
|---|---|
| See recent runs, failed steps and the budget | `python3 -m backend.status` |
| A run's report says "the Worker runs an older contract" | `cd worker && npx wrangler deploy` |
| See the API's errors | `cd worker && npx wrangler tail` |
| See the job's log | `npx vercel logs --deployment <your-project>.vercel.app` |
| Stop all work on Vercel | Set the Worker's `WAKE_SECRET` to a new random value. Set it back to resume |
| Take a market off the main page | `python3 -m backend.site rm NAME` |
| Rebuild every market page with the current code | `python3 -m backend.site migrate` |
| Check every card matches its market page | `python3 -m backend.site check` |
| Undo a bad save of a list | `python3 -m watchlist.blobs versions site:closed.json`, then `python3 -m watchlist.blobs restore site:closed.json <version>`. The same works for `site:open.json` and `state` |
| Undo a bad save of a Kalshi list | The same two commands with `site:kalshi/closed.json`, `site:kalshi/open.json` or `state:kalshi` |
| Kalshi cards show on the main page after a rollback | Go back to the current code, then `python3 -m backend.site index` |
| Put the database back to an earlier time (up to 7 days) | `cd worker && npx wrangler d1 time-travel restore rigged-outcomes --timestamp <time>` |
| A push broke the job | `npx vercel rollback` puts the previous deployment back. After a rollback, new pushes don't go live until you promote a good deployment with `npx vercel promote <url>` |
| A push broke the API | `cd worker && npx wrangler rollback` puts the previous version back. Then `git revert <commit>` and push, or the next push to `worker/` brings the bad code back |
| A push broke the site | `git revert <commit>` and push |
