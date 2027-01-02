#!/usr/bin/env python3
"""
kalshi_api.py — Kalshi's markets in the form the Polymarket ones have, so the
title rules, the page builder and the lists read them unchanged.

Read API (no key): https://external-api-read.kalshi.com/trade-api/v2. Requests
go through polymarket_api.get_json (retries, waiting, a step's time limit), so
errors raise PolymarketAPIError; nothing here turns an error into an empty
list. All requests share one token bucket at 75% of Kalshi's allowance.

    python3 -m pipeline.kalshi_api closed 2026-12-28 | open | event <link> | trades <ticker>

Each prints what it found and saves the full answer in reports/kalshi/.

The archive (/historical/…) holds markets settled and trades made before the
date /historical/cutoff gives, and cannot be searched by date.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

from backend import outcomes
from pipeline import polymarket_api
from pipeline.polymarket_api import PolymarketAPIError
from watchlist import filters, kinds, net, upsets
from watchlist.common import MONTH, MONTH_NUM, ROOT, local_bounds, to_epoch

KALSHI_API = "https://external-api-read.kalshi.com/trade-api/v2"

# 75% of 200 tokens a second and 600 in reserve.
RATE, BURST = 150, 450
BUCKET = net.TokenBucket(RATE, burst=BURST)          # a command's (outside a step)

# A series category's tag slug where the site's topics know it by another name.
SLUGS = {"Economics": "economy", "Companies": "business", "Financials": "finance",
         "Entertainment": "pop-culture", "Science and Technology": "science"}
CATEGORIES_OUT = ("sports", "climate-and-weather", "commodities", "exotics")
CRYPTO_STAYS = ("custom", "one_off", "annual")
CRYPTO_PRICE = re.compile(r"\bprice (?:on|at)\b", re.I)       # "XRP price on Jan 1, 2027?"
WIDE_SPREAD = 0.5                                   # dollars between the best buy and sell offers
CLOSED_STATUSES = ("closed", "determined", "disputed", "amended", "finalized")
OUT_DIR = os.path.join(ROOT, "reports", "kalshi")
# A period a market's words name: "before Jan 1, 2027", "by June 30, 2027", "in 2026".
PERIOD = re.compile(rf"\b(?P<word>on or before|in or before|before|by|in)\s+"
                    rf"(?:(?P<month>{MONTH})\.?(?:\s+(?P<day>\d{{1,2}}))?,?\s+)?(?P<year>20\d\d)(?![-/]?\d)", re.I)
NEW_YORK = ZoneInfo("America/New_York")


def get(path, params=None, cost=100):
    """One answer of Kalshi's, taking `cost` tokens from the shared bucket."""
    outcomes.per_job("kalshi_bucket", lambda: net.TokenBucket(RATE, burst=BURST), default=BUCKET).acquire(cost)
    return polymarket_api.get_json(KALSHI_API + path, params=params)


def pages(path, params, key, cost=100, state=None):
    """Each page's rows of a cursor feed, from state["cursor"] when given; the
    next cursor is written there before each page is handed over. A feed that
    stops making progress (no list under `key`, a repeated cursor, empty pages
    that claim more) raises."""
    state = {} if state is None else state
    url, cursor, empty_run = KALSHI_API + path, state.get("cursor"), 0
    seen = {cursor} if cursor else set()
    while True:
        payload = get(path, {**params, "cursor": cursor} if cursor else params, cost)
        if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
            raise PolymarketAPIError(f"{path}: unexpected response shape: {str(payload)[:200]}", payload=payload,
                                     url=url)
        page, cursor = payload[key], payload.get("cursor")
        if cursor:
            if cursor in seen:
                raise PolymarketAPIError(f"{path}: repeated an earlier cursor; the feed is not advancing", url=url)
            seen.add(cursor)
            empty_run = empty_run + 1 if not page else 0
            if empty_run >= polymarket_api.MAX_EMPTY_PAGES:
                raise PolymarketAPIError(f"{path}: {empty_run} empty pages in a row that still carry a cursor",
                                         url=url)
        state["cursor"] = cursor or None
        yield page
        if not cursor:
            return


# ── one market ───────────────────────────────────────────────────────────────

def condition_id(ticker):
    return "0x" + hashlib.sha256(f"kalshi:{ticker}".encode()).hexdigest()


def is_kalshi(slug, cid):
    """True when `cid` is the condition id of the ticker `slug` names."""
    return condition_id(str(slug or "").upper()) == str(cid or "").lower()


def load_series(ticker=None):
    """{series ticker: {"title", "categories", "frequency"}}: every series, or the one asked for ({} when Kalshi
    has none)."""
    if ticker:
        found = _find(f"/series/{ticker}")
        rows = [found["series"]] if found else []
    else:
        rows = get("/series")["series"]
    return {s["ticker"]: {"title": s.get("title") or "", "categories": s.get("categories") or [],
                          "frequency": s.get("frequency")} for s in rows}


def load_events(tickers):
    """{event ticker: Kalshi's event}, 200 a request."""
    tickers, events = list(tickers), {}
    for i in range(0, len(tickers), 200):
        params = {"tickers": ",".join(tickers[i:i + 200]), "limit": 200}
        for page in pages("/events", params, "events"):
            events.update((e["event_ticker"], e) for e in page)
    return events


def _dashed(text):
    return "-".join(re.sub(r"[^\w\s-]", "", text.lower()).split())


def _prices(m):
    if m["status"] == "finalized":
        yes = float(m["settlement_value_dollars"])
    else:
        bid, ask = float(m["yes_bid_dollars"]), float(m["yes_ask_dollars"])
        # next to no offers: the middle would read about 50%
        yes = float(m["last_price_dollars"]) if ask - bid > WIDE_SPREAD else (bid + ask) / 2
    return json.dumps([f"{round(p, 4):g}" for p in (yes, 1 - yes)])


def _deadline(text, close=None, before_only=False):
    """The end, in New York time, of the latest period `text` names, or None. `close` (epoch seconds) drops an "in"
    period that ends more than 10 days before it: a report on a year comes out months later."""
    ends = []
    for found in PERIOD.finditer(text):
        word, day = found["word"].lower(), found["day"]
        month = MONTH_NUM[found["month"].lower()] if found["month"] else None
        if (before_only and word != "before") or (word == "in" and day) or (word not in ("before", "in") and not day):
            continue
        try:
            end = datetime(int(found["year"]), month or 1, int(day or 1), tzinfo=NEW_YORK)
        except ValueError:
            continue
        if word == "in":
            end = end.replace(year=end.year + (month in (None, 12)), month=month % 12 + 1 if month else 1)
            if close and close - end.timestamp() > 10 * 86400:
                continue
        elif word != "before":
            end += timedelta(days=1)
        ends.append(end)
    return max(ends, default=None)


def _step(m):
    """The limit of a number step, larger the harder it is to reach ("Above 20" 20, "Below 35" -35), or None."""
    kind, low, high = str(m.get("strike_type")), m.get("floor_strike"), m.get("cap_strike")
    if kind.startswith("greater"):
        return low
    return -high if kind.startswith("less") and high is not None else None


def as_market(m, event, series):
    """Kalshi's market as today's market fields. `event` is its event ({} when
    Kalshi returns none), `series` is load_series()'s answer."""
    ticker, event_ticker = m["ticker"], m["event_ticker"]
    series_ticker = event.get("series_ticker") or ""
    info = series.get(series_ticker) or {}
    tags = [{"id": slug, "slug": slug, "label": ""}
            for slug in (SLUGS.get(c) or _dashed(c) for c in info.get("categories") or [])]
    question = m.get("title") or event.get("title") or ""
    name = m.get("yes_sub_title") or ""
    # "Yes", or the title's own deadline again, tells a reader nothing
    repeats = name.lower() == "yes" or (PERIOD.fullmatch(name) and _deadline(name) is not None
                                        and _deadline(name) == _deadline(question))
    # whole words: "2" is not in "2026"
    if name and not repeats and not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.I):
        question = f"{question}: {name}"
    path = (series_ticker, _dashed(info.get("title") or ""), event_ticker)
    url = "https://kalshi.com/markets/" + "/".join(p.lower() for p in path if p)
    status = m["status"]
    closed = status in CLOSED_STATUSES
    # close_time becomes the real closing time when a market ends early
    end = (m.get("expected_expiration_time") if closed else None) or m.get("close_time")
    if not closed and end:
        # many open markets stay open long after the deadline their words name
        close = to_epoch(end)
        rules = html.unescape(m.get("rules_primary") or "").split(", then")[0]
        deadline = _deadline(question, close) or _deadline(rules, before_only=True)
        if deadline and deadline.timestamp() < close:
            end = deadline.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {
        "id": ticker, "ticker": ticker, "slug": ticker.lower(), "conditionId": condition_id(ticker),
        "question": question,
        "description": html.unescape(f"{m.get('rules_primary') or ''}\n\n{m.get('rules_secondary') or ''}").strip(),
        "outcomes": '["Yes", "No"]', "outcomePrices": _prices(m),
        "closed": closed, "active": status == "active",
        "volumeNum": float(m["volume_fp"]),
        "endDate": end,
        "startDate": m.get("open_time"), "createdAt": m.get("created_time"), "updatedAt": m.get("updated_time"),
        "groupItemTitle": name, "step": _step(m), "tags": tags,
        "source": "kalshi", "frequency": info.get("frequency"), "url": url,
        "events": [{"id": event_ticker, "slug": event_ticker.lower(), "title": event.get("title") or "",
                    "negRisk": bool(event.get("mutually_exclusive")), "seriesSlug": series_ticker.lower(),
                    "tags": tags, "source": "kalshi", "url": url}],
    }
    if status == "finalized":
        out.update(resolutionStatus="resolved", closedTime=m["settlement_ts"])
    return out


def left_out(market):
    """Why a translated market is left out (its category, else today's title rules), or None."""
    slugs = [t["slug"] for t in market["tags"]]
    for slug in CATEGORIES_OUT:
        if slug in slugs:
            return slug
    if "finance" in slugs and "business" not in slugs:
        return "financials"
    if slugs == ["crypto"] and market["frequency"] not in CRYPTO_STAYS:
        return "crypto"
    if "crypto" in slugs and CRYPTO_PRICE.search(market["question"]):
        return "price"
    hit = filters.exclusion(market)
    return hit[0] if hit else None


# ── the two lists ────────────────────────────────────────────────────────────

def closed_markets(since, until=None, min_volume=upsets.MIN_VOLUME, tally=None):
    """Kept markets settled in [since, until) with min_volume contracts or
    more, newest first. since/until: epoch seconds or ISO. A `since` before the
    archive date raises ValueError. `tally` (a Counter) counts the markets
    read and why each was dropped."""
    tally = Counter() if tally is None else tally
    lo = to_epoch(since)
    hi = to_epoch(until) if until is not None else None
    if lo is None:
        raise ValueError(f"closed_markets: unreadable since={since!r}")
    cutoff = get("/historical/cutoff", cost=10)["market_settled_ts"]
    if lo < to_epoch(cutoff):
        raise ValueError(f"closed_markets: markets settled before {cutoff} are in Kalshi's archive, "
                         f"which cannot be searched by date")
    params = {"status": "settled", "min_settled_ts": lo, "mve_filter": "exclude", "limit": 1000}
    if hi is not None:
        params["max_settled_ts"] = hi

    found, seen = [], set()
    for page in pages("/markets", params, "markets"):
        for m in page:
            if m["ticker"] in seen:
                continue
            seen.add(m["ticker"])
            tally["read"] += 1
            ts = to_epoch(m.get("settlement_ts"))
            if m.get("status") != "finalized":
                tally["not final"] += 1
            elif ts is None or ts < lo or (hi is not None and ts >= hi):
                continue
            elif float(m.get("volume_fp") or 0) < min_volume:
                tally["too small"] += 1
            else:
                found.append(m)

    events = load_events(sorted({m["event_ticker"] for m in found}))
    series = load_series()
    out = []
    for m in found:
        market = as_market(m, events.get(m["event_ticker"]) or {}, series)
        why = left_out(market)
        if why:
            tally[why] += 1
        else:
            out.append(market)
    out.sort(key=lambda m: -to_epoch(m["closedTime"]))
    return out


def open_events(min_volume=kinds.MIN_VOLUME, tally=None):
    """Every open event with at least one market that belongs in the pool, with
    all its markets. `tally` (a Counter) counts the markets read and why each
    was dropped."""
    tally = Counter() if tally is None else tally
    series = load_series()
    events, seen = [], set()
    params = {"status": "open", "with_nested_markets": "true", "limit": 200}
    for page in pages("/events", params, "events"):
        for e in page:
            if e["event_ticker"] in seen:
                continue
            seen.add(e["event_ticker"])
            markets = [as_market(m, e, series) for m in e.get("markets") or []]
            keep = False
            for market in markets:
                tally["read"] += 1
                why = filters.pool_reason(market, market["events"][0], min_volume) or left_out(market)
                if why:
                    tally["too small" if why == "volume" else why] += 1
                else:
                    keep = True
            if keep:
                events.append({**markets[0]["events"][0], "markets": markets})
    return events


# ── one event, one market ────────────────────────────────────────────────────

def _find(path):
    """A single item's answer, None when Kalshi has no such thing."""
    try:
        return get(path, cost=10)
    except PolymarketAPIError as e:
        if e.status != 404:
            raise
        return None


def fetch_event(link):
    """One open_events item for a kalshi.com link or an event ticker, with every
    market of the event, live and archived, none left out. ValueError when
    Kalshi has no such event."""
    ticker = re.split(r"[?#]", str(link))[0].strip().rstrip("/").split("/")[-1].upper()
    found = _find(f"/events/{quote(ticker, safe='')}") if ticker else None
    markets = {}
    if found:
        # both addresses, always: an event can have markets on each
        for path in ("/markets", "/historical/markets"):
            for page in pages(path, {"event_ticker": ticker, "limit": 1000}, "markets"):
                for m in page:
                    markets.setdefault(m["ticker"], m)
    if not markets:
        raise ValueError(f"Kalshi has no event {link!r}")
    event = found["event"]
    series = load_series(event["series_ticker"])
    out = [as_market(m, event, series) for m in markets.values()]
    return {**out[0]["events"][0], "markets": out}


def fetch_market(ticker):
    """as_market() of one market, live or archived; ValueError when Kalshi has none."""
    ticker = str(ticker).strip().upper()
    name = quote(ticker, safe="")
    found = (_find(f"/markets/{name}") or _find(f"/historical/markets/{name}")) if ticker else None
    if not found:
        raise ValueError(f"Kalshi has no market {ticker!r}")
    m = found["market"]
    event = (_find(f"/events/{quote(m['event_ticker'], safe='')}") or {}).get("event") or {}
    series_ticker = event.get("series_ticker")
    return as_market(m, event, load_series(series_ticker) if series_ticker else {})


# ── trades ───────────────────────────────────────────────────────────────────

def trade_pages(ticker, state):
    """Each page of a market's trades, Kalshi's own rows: the live address from
    the archive date on, then the archive. `state` ({} to start) is updated
    before each page is handed over and is JSON-ready; a caller that saves it
    and passes it back carries on from the next page."""
    ticker = str(ticker).strip().upper()
    if not ticker:                       # an empty ticker asks for every market's trades
        raise ValueError("no market ticker")
    if not state:
        cutoff = to_epoch(get("/historical/cutoff", cost=10)["trades_created_ts"])
        state.update(tier="live", cursor=None, cutoff=cutoff, pages=0, done=False)
    while not state["done"]:
        live = state["tier"] == "live"
        path, cost = ("/markets/trades", 50) if live else ("/historical/trades", 10)
        params = {"ticker": ticker, "limit": 1000}
        if live:                         # it also serves older trades the archive has
            params["min_ts"] = state["cutoff"]
        try:
            for page in pages(path, params, "trades", cost, state):
                state["pages"] += 1
                if not state["cursor"]:
                    state.update(tier="historical") if live else state.update(done=True)
                # the archive date moves on: a walk resumed later finds trades there that the live address gave
                yield page if live else [t for t in page if to_epoch(t["created_time"]) < state["cutoff"]]
        except PolymarketAPIError as e:
            if live or e.status != 404:
                raise
            raise ValueError(f"Kalshi has no market {ticker!r}") from e


def trades(ticker):
    """Every trade of a market, oldest first, each trade_id once."""
    rows = {t["trade_id"]: t for page in trade_pages(ticker, {}) for t in page}
    return sorted(rows.values(), key=lambda t: (datetime.fromisoformat(t["created_time"]), t["trade_id"]))


def _made_up_id(text):
    return "0x" + hashlib.sha256(text.encode()).hexdigest()[:40]


def _purchase_id(t):
    return _made_up_id(f"{t['ticker']}|{t['created_time']}|{t['taker_outcome_side']}")


def purchases(rows):
    """The trades made at one instant on one side, each group one purchase:
    {id, time, side, contracts, dollars, price (the average), trades}."""
    out = {}
    for t in rows:
        side = t["taker_outcome_side"]
        p = out.setdefault(_purchase_id(t), {"id": _purchase_id(t), "time": t["created_time"], "side": side,
                                             "contracts": 0.0, "dollars": 0.0, "trades": 0})
        count = float(t["count_fp"])
        p["contracts"] += count
        p["dollars"] += count * float(t[f"{side}_price_dollars"])
        p["trades"] += 1
    for p in out.values():
        p.update(contracts=round(p["contracts"], 2), dollars=round(p["dollars"], 4),
                 price=round(p["dollars"] / p["contracts"], 4))
    return list(out.values())


def fill_rows(market, rows):
    """Two rows for each trade, one per side, both BUY at their own side's
    price, as add_market.Fills.add_page reads them. A page's volume then equals
    Kalshi's contracts."""
    out = []
    for t in rows:
        taker = t["taker_outcome_side"]
        maker = "no" if taker == "yes" else "yes"
        ts = int(datetime.fromisoformat(t["created_time"]).timestamp())
        for side, wallet in ((taker, _purchase_id(t)), (maker, _made_up_id(f"{t['trade_id']}|maker"))):
            out.append({"proxy_wallet": wallet, "side": "BUY", "outcome": side.capitalize(),
                        "outcome_index": 0 if side == "yes" else 1, "price": float(t[f"{side}_price_dollars"]),
                        "size": float(t["count_fp"]), "timestamp": ts, "condition_id": market["conditionId"],
                        "transaction_hash": t["trade_id"]})
    return out


# ── the command ──────────────────────────────────────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(description="Read Kalshi's markets and trades.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("closed", help="markets settled on a Toronto day").add_argument("day")
    sub.add_parser("open", help="open events")
    sub.add_parser("event", help="one event and its markets").add_argument("link")
    sub.add_parser("trades", help="every trade of a market").add_argument("ticker")
    args = ap.parse_args(argv)

    tally, calls = Counter(), Counter()

    def count(resp, *_, **__):           # get_json retries a 429 without saying so
        calls["requests"] += 1
        calls["refused"] += resp.status_code == 429

    hooks = polymarket_api.SESSION.hooks["response"]
    hooks.append(count)
    started = time.monotonic()
    try:
        if args.command == "closed":
            answer = closed_markets(*local_bounds(args.day), tally=tally)
            name = f"closed-{args.day}"
            found = f"{len(answer)} markets in {len({m['events'][0]['id'] for m in answer})} events"
        elif args.command == "open":
            answer = open_events(tally=tally)
            name, found = "open", f"{len(answer)} events with {sum(len(e['markets']) for e in answer)} markets"
        elif args.command == "event":
            answer = fetch_event(args.link)
            name, found = f"event-{answer['id']}", f"{len(answer['markets'])} markets"
        else:
            ticker = args.ticker.strip().upper()
            rows = trades(ticker)
            answer = {"ticker": ticker, "trades": rows, "purchases": purchases(rows)}
            contracts = sum(float(t["count_fp"]) for t in rows)
            name = f"trades-{ticker}"
            found = f"{len(rows)} trades, {contracts:,.2f} contracts, {len(answer['purchases'])} purchases"
    except (PolymarketAPIError, ValueError) as e:
        print(f"kalshi_api {args.command}: {e}", file=sys.stderr)
        return 1
    finally:
        hooks.remove(count)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(answer, f)
    print(found)
    if tally:
        print("counts: " + ", ".join(f"{k} {v:,}" for k, v in tally.most_common()))
    print(f"{calls['requests']} requests, {calls['refused']} refused, {time.monotonic() - started:.0f} s")
    print(f"saved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
