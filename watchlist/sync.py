"""
The daily job's side of the site's API (worker/: a Cloudflare Worker and its
D1 database; docs/DEPLOY.md). Visitors write there; the daily run on Vercel
(watchlist.steps) reads what they wrote, acts on it, and reports back. Here:

  Client   the API client (JSON, the job token in one header, retries)
  watched  each story on the site's watchlist, looked up on Polymarket: a
           watched market that closed with a result (watched_choice says
           which of a card's markets) is sent to the main page with POST
           /api/job/requests, recorded as approved as a visitor's add is;
           one without a clear result yet, or a date ladder with a later
           date still open, waits for the next day's look (send_watched)
  catalog  PUT /api/job/catalog: what visitors may write to (the main
           page's markets, markets.json's and the added ones, the closed
           list's picks, the cards of the open list's two newest days)

    python3 -m watchlist.sync catalog [--closed PATH] [--open PATH]

The API is WATCHLIST_API_URL with WATCHLIST_JOB_TOKEN (the environment
first, then ../.env, like the Gemini key). With neither, the command says
so and does nothing. A refused token stops the step (a setup problem); an
API that does not answer is an outside problem, and any other refusal (a
4xx: the job and the Worker disagree on a request) is the code's
(watchlist.problems). The token goes in one header and is never printed.

The shapes (worker/src, web/src/lib/api.ts):

  AddRequest {condition_id, slug, question, url, winner, closed, day, status, name, note, requested_at,
              decided_at, done_at}
  work       GET /api/job/work -> {now, requests: [AddRequest], watched: [{story}], added: [{condition_id, day}]}
  watched    POST /api/job/requests {requests: [{condition_id, slug, question, url, winner, closed, day}]}
             -> {requests: [AddRequest], skipped: [message]}
  catalog    PUT /api/job/catalog {markets: [{name, slug}], closed: [{condition_id, slug, question, url, winner,
             closed, day}], open: [{story, question, url}]}
  done       POST /api/job/done {requests: [{condition_id, status: "added" | "failed", name, note}],
             watched: [story], run: {mode, status, started_at, finished_at, summary, url}}
"""
import argparse
import json
import os
import re
import time
import traceback

import requests

from watchlist import ai, problems, store
from watchlist.common import ROOT, SITE_DATA_DIR, iso, local_day, local_iso, local_start, log, to_epoch

TIMEOUT = 20
RETRY_WAITS = (2, 8, 30)          # seconds before each retry of a 429, a 5xx or a network error
OPEN_DAYS = 2                     # open-list days whose cards visitors may watch
ADDED_PREFIX = "market:"          # the added markets' blobs (watchlist.blobs)
MARKETS_FILE = os.path.join(ROOT, "markets.json")
CLOSED_JSON = os.path.join(SITE_DATA_DIR, "closed.json")
OPEN_JSON = os.path.join(SITE_DATA_DIR, "open.json")
NO_API = "No API configured (WATCHLIST_API_URL, WATCHLIST_JOB_TOKEN): skipped"


class ApiError(Exception):
    """A failed API call: status None for a network error. The message never carries the token."""

    def __init__(self, status, code, message=""):
        super().__init__(f"{code}" + (f" (HTTP {status})" if status else "") + (f": {message}" if message else ""))
        self.status, self.code = status, code

    @property
    def refused(self):
        """The job token was not accepted (401, or 429 "locked": too many wrong tokens today)."""
        return self.status == 401 or (self.status == 429 and self.code == "locked")

    @property
    def outage(self):
        """The API is down or busy (a network error, a 429 or a 5xx), not refusing."""
        return not self.refused and (self.status is None or self.status == 429 or self.status >= 500)


def _env(name):
    """A setting from the environment, else from ../.env (the repo's parent), read the way ai.api_key reads
    the Gemini key. Never logged."""
    v = (os.environ.get(name) or "").strip()
    if v or not os.path.exists(ai.ENV_FILE):
        return v
    with open(ai.ENV_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line.startswith(f"{name}="):
                v = line.split("=", 1)[1].split(" #", 1)[0].strip().strip('"').strip("'")
    return v


class Client:
    """The job's API client: JSON in and out, the job token in one header, TIMEOUT a call, and a retry of a 429,
    a 5xx or a network error after each of retry_waits (default RETRY_WAITS). request() returns the parsed body
    (None for 204) or raises ApiError."""

    def __init__(self, base, token, session=None, sleep=time.sleep, timeout=TIMEOUT, retry_waits=RETRY_WAITS):
        self.base = str(base).rstrip("/")
        self._token = token
        self.session = session or requests.Session()
        self.sleep, self.timeout, self.retry_waits = sleep, timeout, tuple(retry_waits)

    def __repr__(self):
        return f"Client({self.base!r})"

    def request(self, method, path, body=None):
        err = None
        for attempt in range(len(self.retry_waits) + 1):
            if attempt:
                self.sleep(self.retry_waits[attempt - 1])
            try:
                r = self.session.request(method, self.base + path, json=body, timeout=self.timeout,
                                         headers={"Authorization": f"Bearer {self._token}",
                                                  "Accept": "application/json",
                                                  "User-Agent": "rigged-outcomes-job"})
            except requests.RequestException as e:
                err = ApiError(None, "network", type(e).__name__)
                continue
            if r.status_code < 300:
                if r.status_code == 204 or not (r.content or b"").strip():
                    return None
                try:
                    return r.json()
                except ValueError:
                    raise ApiError(r.status_code, "bad_response", "the answer was not JSON")
            try:
                payload = r.json()
                code, message = payload.get("error") or "error", payload.get("message") or ""
            except (ValueError, AttributeError):
                code, message = "error", ""
            err = ApiError(r.status_code, code, message)
            if not err.outage:                       # refused (a wrong token is locked out, not busy): no retry
                raise err
        raise err


def client(retry_waits=RETRY_WAITS):
    """The Client for WATCHLIST_API_URL and WATCHLIST_JOB_TOKEN, or None when either is unset."""
    url, token = _env("WATCHLIST_API_URL"), _env("WATCHLIST_JOB_TOKEN")
    return Client(url, token, retry_waits=retry_waits) if url and token else None


def _api_problem(e, what, keeps):
    """Record a call of the report that failed (an ApiError): a refused token raises (a setup problem: the step
    stops); an API that did not answer is an outside problem; any other refusal (a 4xx: the job and the Worker
    disagree on the request) is the code's."""
    if e.refused:
        raise e
    problems.note(f"{what} ({e}); {keeps}", problems.OUTSIDE if e.outage else problems.CRASH)


def _read(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _added_entries(c):
    """The entries ({name, slug, output, correct_outcome, topic}) of the markets added before, from the database's
    market:* heads. Raises ApiError."""
    from watchlist import blobs
    return [h["meta"]["entry"] for h in blobs.heads(c, ADDED_PREFIX)
            if isinstance(h.get("meta"), dict) and isinstance(h["meta"].get("entry"), dict)]


# ── the site's watchlist: a watched market that closed goes to the main page ─

LINK_PREFIX = "link:"
"""A watched market pasted as a link on the home page: its story is "link:<market slug>" (worker/src/polymarket.ts
linkStory), never an Open now card's (those are plain words, opennow.story_key)."""
LINK_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,249}$")


def link_slug(story):
    """The market slug of a link story ("link:<market slug>"), or None for an Open now card's story."""
    s = str(story or "")
    if not s.startswith(LINK_PREFIX):
        return None
    slug = s[len(LINK_PREFIX):]
    return slug if LINK_SLUG.match(slug) else None


def story_markets(conn, story, fetch_event=None, fetch_market=None):
    """The Polymarket markets a watched open card is about, as Gamma has them now (open and closed): every market
    of each event its cards asked about whole (a date ladder's every date, every outcome of an event where one
    wins), and the one market of each outcome split into its own story (a card's slug that is none of those
    events' own; store.open_story_idents). [] when the store has no card for it; an event or a market Gamma no
    longer has is left out. A link story (link_slug: a market pasted on the home page) is its one market, read by
    its slug with no card. Raises PolymarketAPIError when Polymarket does not answer."""
    from pipeline import polymarket_api
    from watchlist import filters, net
    fetch_event = fetch_event or net.fetch_event
    fetch_market = fetch_market or polymarket_api.fetch_market
    pasted = link_slug(story)
    if pasted is not None:
        try:
            m = fetch_market(pasted)
        except ValueError:                           # polymarket_api.fetch_market: not on Gamma any more
            log(f"  watched {story!r}: Polymarket no longer has its market {pasted}")
            return []
        return [m] if m.get("conditionId") else []
    ids, slugs = store.open_story_idents(conn, story)
    out, known = {}, set()
    for eid in ids:
        try:
            ev = fetch_event(eid)
        except polymarket_api.PolymarketAPIError as e:
            if e.status != 404:
                raise
            log(f"  watched {story!r}: Polymarket no longer has its event {eid}")
            continue
        head = {k: ev.get(k) for k in ("id", "slug", "title")}
        known.add(ev.get("slug"))
        for m in ev.get("markets") or []:
            known.add(m.get("slug"))
            out.setdefault(m.get("conditionId"), m if filters.event_of(m) else dict(m, events=[head]))
    for s in slugs:
        if s in known:
            continue
        try:
            m = fetch_market(s)
        except ValueError:                           # polymarket_api.fetch_market: not on Gamma any more
            log(f"  watched {story!r}: Polymarket no longer has its market {s}")
            continue
        out.setdefault(m.get("conditionId"), m)
    return [m for cid, m in out.items() if cid]


def watched_choice(markets):
    """The market a watched card sends to the main page, chosen from its markets (story_markets) as the closed
    list chooses its pick (watchlist.upsets), or None while it waits:
      - a market that resolved (filters.paid_out) the way that means the story happened (Yes; No on "continues
        through" and "will there be no"): of those that closed first (the earliest Toronto day; the closed list's
        $10,000 floor first, when one is over it), each event's shortest date (on a date ladder the real event: the later dates
        resolved on the same news; of an event where one outcome wins, the winner), then the most money traded
        (markets settled by the same news count once);
      - none did: once every one of them has closed (a date that passed with nothing happening waits while a
        later date is still open, so the card goes on), the last day's market with a clear result, the most
        traded; none with a clear result (a 50-50 resolution, or not resolved yet) waits."""
    from watchlist import filters, kinds, upsets

    def winner(m):
        w = filters.paid_out(m) if m.get("closed") else None
        return w[1] if w else None

    def day(m):
        ts = to_epoch(m.get("closedTime"))
        return None if ts is None else local_start(ts)

    def most_traded(ms):
        listed = [m for m in ms if filters.volume(m) >= upsets.MIN_VOLUME] or ms
        return max(listed, key=lambda m: (filters.volume(m), str(m.get("conditionId"))))

    resolved = [m for m in markets if winner(m) is not None and day(m) is not None]
    happened = [m for m in resolved if winner(m).strip().lower() == kinds.happened_side(m.get("question"))]
    if happened:
        happened = [m for m in happened if filters.volume(m) >= upsets.MIN_VOLUME] or happened
        first = min(day(m) for m in happened)
        events = {}
        for m in happened:
            if day(m) == first:
                events.setdefault(str(filters.event_of(m).get("id") or m.get("conditionId")), []).append(m)
        return most_traded([min(ms, key=lambda m: (to_epoch(m.get("endDate")) or 0, -filters.volume(m)))
                            for ms in events.values()])
    if not markets or any(not m.get("closed") for m in markets):
        return None
    days = [day(m) for m in markets if day(m) is not None]
    last = [m for m in resolved if days and day(m) == max(days)]
    return most_traded(last) if last else None


def watched_request(m):
    """A chosen market (watched_choice) as the closed list's pick gives it to an add: the catalog's closed
    entry's fields, its day the Toronto day it closed."""
    from watchlist import filters
    ts = to_epoch(m.get("closedTime"))
    ev = filters.event_of(m)
    return {"condition_id": str(m["conditionId"]).lower(), "slug": m.get("slug") or "", "question": m.get("question") or "",
            "url": f"https://polymarket.com/event/{ev.get('slug') or m.get('slug')}", "winner": filters.paid_out(m)[1],
            "closed": iso(ts), "day": local_day(ts)}


def main_page_slugs(added, markets_path=None):
    """The slugs on the main page, as add_market compares them (bare_slug): markets.json's and the added ones'."""
    from pipeline import add_market
    rows = (_read(markets_path or MARKETS_FILE, []) or []) + list(added or [])
    return {add_market.bare_slug(m.get("slug")) for m in rows if isinstance(m, dict) and m.get("slug")}


def send_watched(c, stories, on_main, markets_of):
    """The daily run's look at the site's watchlist: for each watched story, its market as Polymarket has it now
    (markets_of(story): story_markets) and the one it sends to the main page (watched_choice), recorded by
    POST /api/job/requests as approved, as a visitor's add is, so the add step adds it in the same run. One
    already on the main page (on_main: main_page_slugs) is not sent; one already sent (a request of any status)
    is kept as it is by the API. A story Polymarket did not answer for waits for the next daily run.
    Returns (rows, finished): the API's requests for the markets sent (AddRequest rows), and the stories done
    with (their market on the main page, or sent: it has a request now; a pasted market Polymarket no longer has,
    or resolved with no single winner), which the run's report takes off the watchlist once Open now no longer
    lists them. Raises ApiError for a refused token."""
    from pipeline import add_market
    from watchlist import filters
    sent, finished, waiting = {}, [], 0
    for story in stories:
        try:
            ms = markets_of(story)
            m = watched_choice(ms)
        except Exception as e:                       # one story never stops the others
            kind = problems.classify(e)
            if kind != problems.OUTSIDE:
                traceback.print_exc()
            problems.note(f"the watched market {story!r} could not be looked up ({problems.describe(e)}); it is "
                          f"looked up again next run", kind)
            continue
        if m is None and link_slug(story) is not None and (
                not ms or (ms[0].get("closed") and filters.resolved(ms[0]) and filters.paid_out(ms[0]) is None)):
            finished.append(story)                   # a pasted market gone, or resolved 50-50: it is never sent
            continue
        if m is None:
            waiting += 1
            continue
        req = watched_request(m)
        if add_market.bare_slug(req["slug"]) in on_main:
            finished.append(story)
            continue
        sent.setdefault(req["condition_id"], (req, []))[1].append(story)
    log(f"watchlist: {len(stories)} watched, {len(sent)} closed with a result to send to the main page, "
        f"{len(finished)} on it already or never to be sent, {waiting} still open or without a clear result")
    if not sent:
        return [], finished
    try:
        got = c.request("POST", "/api/job/requests", {"requests": [r for r, _ in sent.values()]}) or {}
    except ApiError as e:
        if e.refused:
            raise
        problems.note(f"the watched markets that closed were not sent to the main page ({e}); the next daily run "
                      f"sends them", problems.OUTSIDE if e.outage else problems.CRASH)
        return [], finished
    for why in got.get("skipped") or []:
        problems.note(f"the API refused a watched market as a bad request ({why}); the job's request must change",
                      problems.CRASH)
    rows = [r for r in got.get("requests") or [] if isinstance(r, dict) and r.get("condition_id")]
    have = {str(r["condition_id"]).lower() for r in rows}
    for cid, (req, who) in sent.items():
        if cid in have:
            finished += who
            log(f"  watched {req['question'][:80]!r} -> the main page")
    return rows, finished


# ── catalog, the run's summary ───────────────────────────────────────────────

def catalog_payload(markets_path=MARKETS_FILE, closed_path=CLOSED_JSON, open_path=OPEN_JSON, added=None):
    """What visitors may write to; a section whose file is missing is left out (the API keeps the last one).
    added: the entries of the markets added with "Add to main page" (the database's), after markets.json's."""
    out = {}
    markets = _read(markets_path)
    if isinstance(markets, list):
        out["markets"] = [{"name": m["name"], "slug": m["slug"]} for m in markets + list(added or [])
                          if m.get("name") and m.get("slug")]
    closed = _read(closed_path)
    if isinstance(closed, dict):
        seen, rows = set(), []
        for d in closed.get("days") or []:                      # newest day first
            for p in d.get("picks") or []:
                cid = p.get("condition_id")
                if not cid or not p.get("slug") or cid in seen:
                    continue
                seen.add(cid)
                rows.append({"condition_id": cid, "slug": p["slug"], "question": p.get("question") or "",
                             "url": p.get("url") or "", "winner": p.get("winner") or "",
                             "closed": p.get("closed") or "", "day": d.get("day")})
        out["closed"] = rows
    opened = _read(open_path)
    if isinstance(opened, dict):
        seen, rows = set(), []
        for d in (opened.get("days") or [])[:OPEN_DAYS]:
            for card in d.get("cards") or []:
                if card.get("id") and card["id"] not in seen:
                    seen.add(card["id"])
                    rows.append({"story": card["id"], "question": card.get("question") or "",
                                 "url": (card.get("polymarket") or {}).get("url") or ""})
        out["open"] = rows
    return out


def run_summary(conn, closed_path=CLOSED_JSON, started_at=None, added=0, failed=0):
    """One line for the run's report."""
    from watchlist import opennow
    parts = []
    day = opennow.latest_day(conn)
    if day:
        info = day.get("info") or {}
        parts.append(f"open list {day['day']}: {day['status']}, {len(day['cards'])} card(s), "
                     f"{int(info.get('new_today') or 0)} new")
    closed = _read(closed_path) or {}
    gen = closed.get("generated_at")
    parts.append("closed list: " + ("updated" if gen and started_at and (to_epoch(gen) or 0) >= int(started_at)
                                    else f"as of {local_iso(to_epoch(gen))[:16].replace('T', ' ')}" if gen
                                    else "none yet"))
    if added or failed:
        parts.append(f"{added} market(s) added" + (f", {failed} failed" if failed else ""))
    return "; ".join(parts)


CATALOG_KEEPS = "visitors' controls keep the last one"


def catalog(c, **paths):
    """PUT /api/job/catalog; its markets left out (the API keeps the last ones) when the added ones cannot be
    read. Nothing is sent when the API did not answer that read (its waits go to the report instead)."""
    if c is None:
        log(NO_API)
        return None
    try:
        added = _added_entries(c)
    except ApiError as e:
        _api_problem(e, "the markets added before could not be read", "the catalog's markets stay as they were")
        if e.outage:
            problems.note(f"the catalog was not sent (the API did not answer); {CATALOG_KEEPS}")
            return None
        added = None
    body = catalog_payload(added=added, **paths)
    if added is None:
        body.pop("markets", None)
    try:
        got = c.request("PUT", "/api/job/catalog", body)
        log(f"catalog: {got}")
        return got
    except ApiError as e:
        _api_problem(e, "the catalog was not sent", CATALOG_KEEPS)
        return None


# ── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="The catalog: what visitors may add, mark or watch.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("catalog")
    p.add_argument("--closed", default=CLOSED_JSON)
    p.add_argument("--open", default=OPEN_JSON)
    args = ap.parse_args()
    catalog(client(), closed_path=args.closed, open_path=args.open)
