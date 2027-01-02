#!/usr/bin/env python3
"""
What adding a closed market to the main page is made of, for the backend's add steps (backend/add_steps.py: add.fetch,
add.whales, add.export): Polymarket's market checked (check_gamma), its page name and entry (plan, page_name), its
fills read page by page (Fills), and its page and data record built in memory (clean_text, whale_list, score, build).
Nothing goes to git or to disk, and markets.json is never changed.

    python3 -m pipeline.add_market --condition-id 0x... --slug SLUG --outcome Yes [--dry-run]
    python3 -m pipeline.add_market --slug TICKER --outcome Yes [--dry-run]          (a Kalshi market)

The command checks the market on its site and sends it to the site's API (WATCHLIST_API_URL, WATCHLIST_JOB_TOKEN, as
watchlist.sync reads them) as an approved add, the way the daily run sends a watched market that closed: the backend
then adds it, as it does for a visitor. A market sent before keeps the request it has. --dry-run checks it only. A
failure says why in one line (exit 2).
"""
import argparse
import array
import base64
import io
import itertools
import json
import os
import re
import sys
from datetime import datetime, timezone

from pipeline.polymarket_api import bare_slug  # noqa: F401  (callers read it as add_market.bare_slug)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo root (markets.json)
MAX_FILLS = 400_000                                     # about twice US x Iran's, inside the 2 GB step (its clean: 377 MB)
MAX_PAGE_BYTES = 10_000_000                             # the exported page, as the site loads it
MAX_DATA_BYTES = 40_000_000                             # its clean and insiders CSVs
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")         # a page name (the site's API checks the same)
MARKET_FIELDS = ("conditionId", "question", "closed", "outcomePrices",
                 "source")                                       # what a fill's row and clean_text read of the market


class AddError(Exception):
    """Why a market could not be added, in plain words."""


def pascal(name):
    """The output name for a page name: "gemini-carbon" -> "GeminiCarbon"."""
    return "".join(p[:1].upper() + p[1:] for p in str(name).split("-") if p)


def _cut(name, n):
    """`name` cut to n characters, at the last dash when the cut would split a word (unless that leaves under 2)."""
    if len(name) <= n:
        return name
    head = name[:n]
    if name[n] != "-" and len(head.rsplit("-", 1)[0]) >= 2:
        head = head.rsplit("-", 1)[0]
    return head.strip("-")


def page_name(slug, markets):
    """A free page name for a slug: its market part in lower case, each run of other characters one dash, cut to
    32 characters at a word's end ("market-x" when that leaves one character); "-2", "-3"... when another entry
    has the name or its output name."""
    base = _cut(re.sub(r"[^a-z0-9]+", "-", bare_slug(slug).lower()).strip("-"), 32)
    if len(base) < 2:
        base = f"market-{base}".strip("-")
    names = {m.get("name") for m in markets}
    outputs = {str(m.get("output") or "").lower() for m in markets}
    for i in itertools.count(1):
        name = base if i == 1 else f"{_cut(base, 31 - len(str(i)))}-{i}"
        if name not in names and pascal(name).lower() not in outputs:
            return name


def site_name(m):
    """The site a market or its entry is from, as a reason names it."""
    return "Kalshi" if m.get("source") == "kalshi" else "Polymarket"


def check_gamma(market, condition_id, outcome):
    """The winner's name once Gamma's market is the one asked for: this condition id, closed, resolved to
    `outcome`. Raises AddError."""
    from watchlist import filters
    where = site_name(market)
    if str(market.get("conditionId") or "").lower() != str(condition_id).lower():
        raise AddError(f"{where}'s market for that slug has a different condition id")
    if not market.get("closed"):
        raise AddError(f"the market is not closed on {where}")
    win = filters.paid_out(market)
    if not win:
        raise AddError(f"the market has not resolved to one winner on {where}")
    if win[1].strip().lower() != str(outcome).strip().lower():
        raise AddError(f"it resolved {win[1]}, not {outcome}")
    return win[1]


def read_markets():
    with open(os.path.join(ROOT, "markets.json"), encoding="utf-8") as f:
        return json.load(f)


def plan(slug, name, winner, markets, added=()):
    """(entry, None) for a market to build, or (None, result) when it is on the main page already. markets:
    markets.json's entries; added: the markets added before. Raises AddError."""
    added = [m for m in added or () if isinstance(m, dict)]
    mine = bare_slug(slug)
    same = next((m for m in markets + added if bare_slug(m.get("slug")) == mine), None)
    if same is not None:
        return None, {"status": "added", "name": same.get("name"), "note": "already on the main page",
                      "changed": False}
    every = markets + added
    if name is None:
        name = page_name(mine, every)
    if not NAME.match(str(name)):
        raise AddError("the page name must be 2 to 32 lower-case letters, digits or dashes")
    if any(m.get("name") == name for m in every):
        raise AddError(f"the page name {name!r} is taken by another market")
    out = pascal(name)
    if any(str(m.get("output") or "").lower() == out.lower() for m in every):
        raise AddError(f"the output name {out!r} is taken by another market")
    return {"name": name, "slug": mine, "output": out, "correct_outcome": winner}, None


# ── the fills, page by page ──────────────────────────────────────────────────

def _iso(ts, cache):
    s = cache.get(ts)
    if s is None:
        s = cache[ts] = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return s


class Fills:
    """A market's fills as they come off /v2/trades: each one's numbers exactly as polymarket_trades.format_row
    rounds them, and its wallet, side, outcome and win status as one small index, so USxIran's 218,000 fills
    take about 8 MB where the feed's rows took 650. rows() gives them back as the raw CSV's rows, oldest first
    (ties in the feed's order), for cleandata.clean_rows.
    dump() and load() carry them from one step to the next."""

    def __init__(self, market):
        self.market = {k: market.get(k) for k in MARKET_FIELDS}
        self.kinds, self._index = [], {}
        self.kind, self.ts = array.array("i"), array.array("q")
        self.odds, self.contracts, self.dollars = array.array("d"), array.array("d"), array.array("d")

    @property
    def n(self):
        return len(self.ts)

    def add_page(self, rows):
        """A page of /v2/trades rows (polymarket_api.v2_pages); the CLOB operator's rows are left out."""
        from pipeline import polymarket_api
        from pipeline import polymarket_trades
        for r in rows:
            w = str(r.get("proxy_wallet") or "").lower()
            if not w or w in polymarket_api.OPERATORS:
                continue
            v1 = polymarket_api.as_v1(r)
            t = polymarket_trades.format_row(v1, self.market, eoa_address=w)
            key = (t["user_id"], t["eoa_address"], t["side"], t["outcome"], t["win_status"])
            i = self._index.get(key)
            if i is None:
                i = self._index[key] = len(self.kinds)
                self.kinds.append(key)
            self.kind.append(i)
            self.ts.append(int(v1["timestamp"]))
            self.odds.append(t["odds"])
            self.contracts.append(t["contracts"])
            self.dollars.append(t["dollar_amount"])

    def rows(self):
        """The raw CSV's rows (polymarket_trades.format_row's keys), oldest first; made one at a time."""
        mid, title = self.market.get("conditionId", "") or "", self.market.get("question", "") or ""
        cache = {}
        for i in sorted(range(self.n), key=self.ts.__getitem__):
            user, eoa, side, outcome, status = self.kinds[self.kind[i]]
            yield {"user_id": user, "eoa_address": eoa, "side": side, "market_id": mid, "market_title": title,
                   "outcome": outcome, "odds": self.odds[i], "contracts": self.contracts[i],
                   "dollar_amount": self.dollars[i], "win_status": status, "timestamp": _iso(self.ts[i], cache)}

    def dump(self):
        """A JSON-ready copy (load() reads it back)."""
        def b64(a):
            return base64.b64encode(a.tobytes()).decode("ascii")
        return {"market": self.market, "kinds": [list(k) for k in self.kinds], "byteorder": sys.byteorder,
                **{k: b64(getattr(self, k)) for k in ("kind", "ts", "odds", "contracts", "dollars")}}

    @classmethod
    def load(cls, doc):
        f = cls(doc["market"])
        f.kinds = [tuple(k) for k in doc["kinds"]]
        f._index = {k: i for i, k in enumerate(f.kinds)}
        for k in ("kind", "ts", "odds", "contracts", "dollars"):
            a = getattr(f, k)
            a.frombytes(base64.b64decode(doc[k]))
            if doc.get("byteorder", sys.byteorder) != sys.byteorder:
                a.byteswap()
        return f


def trade_params(condition_id):
    """/v2/trades' query for every fill of a market, maker and taker rows."""
    from pipeline import polymarket_api
    return {"condition": str(condition_id), "taker_only": "false", "limit": polymarket_api.PAGE_SIZE}


# ── clean, score, export, in memory ──────────────────────────────────────────

def clean_text(fills):
    """(the clean CSV's text, positions) of the fills."""
    from pipeline import cleandata
    clean, _ = cleandata.clean_rows(fills.rows())
    if not clean:
        raise AddError(f"{site_name(fills.market)} served no trades for it")
    return cleandata.to_text(clean), len(clean)


def frame(text):
    """A CSV's text as pandas reads the file."""
    import pandas as pd
    return pd.read_csv(io.StringIO(text))


def insiders_text(df):
    """The insiders frame as its CSV's text."""
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()


def saved_text(text):
    """A CSV's text as reading its file in text mode gives it (each line ending one "\\n"): what the data record
    keeps, as the add did when it read its files back."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def whale_list(entry, clean):
    """[[wallet, whale_cutoff]] of the whales to score, in scoring order, each pair once."""
    from pipeline import scrape_insiders
    whales, _ = scrape_insiders.select_whales(entry, clean.copy())
    out = []
    for _, row in whales.iterrows():
        pair = [scrape_insiders.wallet_for(row), scrape_insiders.whale_cutoff(row)]
        if pair not in out:
            out.append(pair)
    return out


def score(entry, clean, totals_for):
    """The insiders frame from the clean frame and each whale's history totals: totals_for(wallet, cutoff) ->
    {"stake", "txs", ...}, raising when it has none. Whales in the clean frame's order."""
    from pipeline import scrape_insiders
    whales, title = scrape_insiders.select_whales(entry, clean.copy())
    results = [scrape_insiders.score_whale(row, totals_for(scrape_insiders.wallet_for(row),
                                                           scrape_insiders.whale_cutoff(row)))
               for _, row in whales.iterrows()]
    return scrape_insiders.insiders_frame(results, title)


def build(entry, clean_csv, insiders_csv, max_page_bytes=MAX_PAGE_BYTES, max_data_bytes=MAX_DATA_BYTES, spectrum=None):
    """(index entry, page, data) from the clean and insiders CSVs' text: export.export_one's entry and page, and
    the data record ({"<Output>_clean.csv": text, "<Output>_insiders.csv": text}). spectrum: the wallet rubric's
    page part (backend/rubric/pipeline.page_part), carried by the page and the entry when given. Raises AddError
    over a cap, ValueError for a page the site could not read (NaN)."""
    from pipeline import export
    index, page = export.export_one(entry, clean=frame(clean_csv), insiders=frame(insiders_csv), spectrum=spectrum)
    size = len(export.page_bytes(page))
    if size > max_page_bytes:
        raise AddError(f"too large to add automatically: its page is {size / 1e6:.0f} MB, over the "
                       f"{max_page_bytes / 1e6:.0f} MB an automatic add may save")
    json.dumps(index, allow_nan=False)
    data = {f"{entry['output']}_clean.csv": saved_text(clean_csv),
            f"{entry['output']}_insiders.csv": saved_text(insiders_csv)}
    size = sum(len(v.encode("utf-8")) for v in data.values())
    if size > max_data_bytes:
        raise AddError(f"too large to add automatically: its data files are {size / 1e6:.0f} MB, over the "
                       f"{max_data_bytes / 1e6:.0f} MB an automatic add may save")
    return index, page, data


def main(argv=None):
    ap = argparse.ArgumentParser(description="Send one closed market to the main page: the backend adds it.")
    ap.add_argument("--condition-id", help="left out for a Kalshi market")
    ap.add_argument("--slug", required=True, help="a Polymarket market's slug, or a Kalshi ticker")
    ap.add_argument("--outcome", required=True, help="the outcome it resolved to, as its site names it")
    ap.add_argument("--dry-run", action="store_true", help="check it on its site and the main page only")
    args = ap.parse_args(argv)
    from backend import site
    from pipeline import kalshi_api, polymarket_api
    from watchlist import sync
    cid = args.condition_id or kalshi_api.condition_id(args.slug.strip().upper())
    kalshi = kalshi_api.is_kalshi(args.slug, cid)
    c = sync.client()
    if c is None and not args.dry_run:
        print("No API configured (WATCHLIST_API_URL, WATCHLIST_JOB_TOKEN): the site's backend adds the market",
              file=sys.stderr)
        return 2
    try:
        market = (kalshi_api if kalshi else polymarket_api).fetch_market(bare_slug(args.slug))
        winner = check_gamma(market, cid, args.outcome)
        slug = market["slug"] if kalshi else args.slug             # a ticker is typed in capitals, saved in lower case
        entry, there = plan(slug, None, winner, read_markets(), site.added_entries(c) if c is not None else ())
        if there is not None or args.dry_run:
            print(f"{there['name']}: {there['note']}" if there else f"it can be added, as {entry['name']}")
            return 0
        got = c.request("POST", "/api/job/requests", {"requests": [sync.watched_request(market)]})
        if not got["requests"]:
            raise AddError(f"the API refused it ({'; '.join(got['skipped'])})")
    except (AddError, ValueError, polymarket_api.PolymarketAPIError, sync.ApiError) as e:
        print(f"could not add {args.slug}: {e}", file=sys.stderr)
        return 2
    row = got["requests"][0]
    print(f"{args.slug}: {row['status']}" + (f" ({row['note']})" if row.get("note") else ""))
    return 2 if row["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
