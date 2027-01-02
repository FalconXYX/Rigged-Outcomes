#!/usr/bin/env python3
"""
pipeline.kalshi_api, offline: no network, saved Kalshi answers cut down to the fields used.

    python3 tests/test_kalshi_api.py
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from helpers import raises, run_checks  # noqa: E402
from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from pipeline import kalshi_api as K  # noqa: E402
from watchlist import filters  # noqa: E402
from watchlist.common import local_bounds  # noqa: E402


@contextlib.contextmanager
def fake(answer):
    """K.get replaced by answer(path, params); yields the calls made."""
    calls, real = [], K.get

    def get(path, params=None, cost=100):
        calls.append((path, dict(params or {})))
        return answer(path, params or {})

    K.get = get
    try:
        yield calls
    finally:
        K.get = real


def series_row(ticker, category="Politics", frequency="custom", title="Who will it be?"):
    return {"ticker": ticker, "title": title, "categories": [category] if category else [], "frequency": frequency}


def kmarket(ticker="KXA-27-B", **kw):
    m = {"ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": "Who will the next Pope be?",
         "yes_sub_title": "Pizzaballa", "rules_primary": "If &quot;X&quot; then Yes.", "rules_secondary": "More.",
         "status": "active", "result": "", "volume_fp": "20000.00", "yes_bid_dollars": "0.0600",
         "yes_ask_dollars": "0.0800", "last_price_dollars": "0.3000", "open_time": "2026-12-01T00:00:00Z",
         "created_time": "2026-12-01T00:00:00Z", "updated_time": "2026-12-28T00:00:00Z",
         "close_time": "2027-03-01T00:00:00Z", "expected_expiration_time": "2027-03-02T00:00:00Z"}
    m.update(kw)
    return m


def settled(ticker, result="yes", value="1.0000", at="2026-12-28T12:00:00.5Z", **kw):
    return kmarket(ticker, status="finalized", result=result, settlement_value_dollars=value, settlement_ts=at, **kw)


def kevent(ticker="KXA-27", series="KXA", title="Next Pope"):
    return {"event_ticker": ticker, "series_ticker": series, "title": title, "mutually_exclusive": True}


def translate(m, category="Politics", frequency="custom"):
    return K.as_market(m, kevent(), {"KXA": {"title": "Who will it be?", "categories": [category],
                                             "frequency": frequency}})


# ── one market ───────────────────────────────────────────────────────────────

def test_pages():
    def feed(*answers):
        it = iter(answers)
        return fake(lambda path, params: next(it))

    def blamed(state=None):                              # the address a run's report names the site from
        return raises(lambda: list(K.pages("/markets", {}, "markets", state=state)), K.PolymarketAPIError).url

    with feed({"markets": [1], "cursor": "a"}, {"markets": [2], "cursor": ""}) as calls:
        assert list(K.pages("/markets", {}, "markets")) == [[1], [2]]
        assert calls[1][1] == {"cursor": "a"}
    with feed({"markets": [1], "cursor": "a"}, {"markets": [2], "cursor": "a"}):
        assert "kalshi.com" in blamed()
    with feed(*[{"markets": [], "cursor": c} for c in "abc"]):
        assert "kalshi.com" in blamed()
    with feed({"cursor": ""}):
        assert "kalshi.com" in blamed()
    with feed({"markets": [2], "cursor": "a"}):          # resumed, and answered with the same cursor
        assert "kalshi.com" in blamed({"cursor": "a"})


def test_pacing():
    urls, costs = [], []
    real = K.polymarket_api.get_json

    def get_json(url, params=None):
        urls.append(url)
        if url.endswith("/cutoff"):
            return {"trades_created_ts": "2026-11-25T00:00:00Z"}
        return {"trades": [], "cursor": ""}

    K.polymarket_api.get_json, K.BUCKET.acquire = get_json, costs.append
    try:
        K.get("/series")
        list(K.trade_pages("KXA-27-B", {}))
    finally:
        K.polymarket_api.get_json = real
        del K.BUCKET.acquire
    paths = ("/series", "/historical/cutoff", "/markets/trades", "/historical/trades")
    assert urls == [K.KALSHI_API + p for p in paths] and costs == [100, 10, 50, 10]


def test_series():
    with fake(lambda path, params: {"series": [series_row("EUEXIT", "World"),
                                               series_row("KXEUEXIT", frequency="one_off", title="EU exit")]}):
        series = K.load_series()
    m = K.as_market(kmarket("EUEXIT-A"), kevent("EUEXIT", "KXEUEXIT"), series)
    assert [t["slug"] for t in m["tags"]] == ["politics"] and m["tags"][0]["label"] == ""
    assert m["frequency"] == "one_off" and m["url"] == "https://kalshi.com/markets/kxeuexit/eu-exit/euexit"
    missing = K.as_market(kmarket(), kevent(), {})
    assert missing["tags"] == [] and missing["events"][0]["tags"] == []
    with fake(lambda path, params: {"series": series_row("KXA")}) as calls:
        assert list(K.load_series("KXA")) == ["KXA"] and calls[0][0] == "/series/KXA"
    with single(fail=NOT_FOUND):
        assert K.load_series("KXGONE") == {}


def test_events_200_at_a_time():
    def answer(path, params):
        return {"events": [kevent(t) for t in params["tickers"].split(",")], "cursor": ""}
    with fake(answer) as calls:
        assert len(K.load_events(f"KXA-{i}" for i in range(201))) == 201 and len(calls) == 2


def test_question():
    a, b = translate(kmarket()), translate(kmarket("KXA-27-C", yes_sub_title="Parolin"))
    assert a["question"] != b["question"]
    assert a["question"].endswith(": Pizzaballa") and b["question"].endswith(": Parolin")
    held = translate(kmarket(title="Will PIZZABALLA be Pope?"))
    assert held["question"] == "Will PIZZABALLA be Pope?"
    assert translate(kmarket(title=""))["question"] == "Next Pope: Pizzaballa"
    assert translate(kmarket(title="Cuts in 2026?", yes_sub_title="2"))["question"] == "Cuts in 2026?: 2"
    assert translate(kmarket(title="", yes_sub_title=""))["question"] == "Next Pope"


def test_settled_market():
    m = translate(settled("KXA-27-B"))
    assert m["outcomePrices"] == '["1", "0"]' and filters.paid_out(m) == (0, "Yes")
    assert m["closed"] and not m["active"] and m["closedTime"] == "2026-12-28T12:00:00.5Z"
    assert m["endDate"] == "2027-03-02T00:00:00Z" and m["description"] == 'If "X" then Yes.\n\nMore.'
    assert filters.paid_out(translate(settled("KXA-27-B", "no", "0.0000"))) == (1, "No")
    assert filters.paid_out(translate(settled("KXA-27-B", "scalar", "0.5000"))) is None
    early = translate(kmarket(status="determined", result="yes"))
    assert filters.paid_out(early) is None and "closedTime" not in early and early["closed"]


def test_open_market():
    m = translate(kmarket())
    assert m["outcomePrices"] == '["0.07", "0.93"]' and m["active"] and not m["closed"]
    assert m["endDate"] == "2027-03-01T00:00:00Z" and m["volumeNum"] == 20000.0 and m["events"][0]["negRisk"]
    several = K.as_market(kmarket(), {**kevent(), "mutually_exclusive": False}, {})
    assert several["events"][0]["negRisk"] is False
    none = translate(kmarket(yes_bid_dollars="0.0000", yes_ask_dollars="1.0000"))
    assert none["outcomePrices"] == '["0.3", "0.7"]'
    few = translate(kmarket(yes_bid_dollars="0.0000", yes_ask_dollars="0.9600", last_price_dollars="0.0900"))
    assert few["outcomePrices"] == '["0.09", "0.91"]'
    assert translate(kmarket(yes_bid_dollars="0.2000", yes_ask_dollars="0.7000"))["outcomePrices"] == '["0.45", "0.55"]'


def test_deadline():
    def end(text):
        found = K._deadline(text)
        return found and found.strftime("%Y-%m-%d")

    assert end("before Jan 1, 2027") == end("before Jan 2027") == end("Before 2027?") == "2027-01-01"
    assert end("Before March, 2027") == "2027-03-01"
    for text in ("by June 30, 2027", "on or before June 30, 2027", "In or before June 30, 2027"):
        assert end(text) == "2027-07-01", text
    assert end("in 2026") == end("in Dec 2026") == end("in December 2026") == "2027-01-01"
    assert end("in Jan 2027") == "2027-02-01" and end("before 2027, or by Mar 1, 2027") == "2027-03-02"
    assert end("before Feb 30, 2027") is None and end("by 2027") is None and end("in 2026-27") is None


def test_open_deadline():
    def ends(title, close, **kw):
        return translate(kmarket(title=title, yes_sub_title="", close_time=close, **kw))["endDate"]

    millennium = "Will all remaining Millennium Prize Problems be solved before 2028?"
    assert ends(millennium, "2028-01-07T15:00:00Z") == "2028-01-01T05:00:00Z"
    album = "Will Frank Ocean release a new album in 2026?"
    assert ends(album, "2027-01-01T15:00:00Z") == "2027-01-01T05:00:00Z"
    report = "Will Amazon.com, Inc. report above 1575000 Employees in 2026?"
    assert ends(report, "2028-03-31T15:00:00Z") == "2028-03-31T15:00:00Z"
    rules = "If Alphabet announces a layoff after Issuance and before Jan 1, 2027, then the market resolves to Yes."
    assert ends("Will Alphabet issue layoffs this year?", "2027-01-08T15:00:00Z",
                rules_primary=rules) == "2027-01-01T05:00:00Z"
    powell = "Will Jerome Powell leave before Jan 31, 2028?"
    assert ends(powell, "2028-01-31T04:59:00Z") == "2028-01-31T04:59:00Z"
    assert translate(settled("KXA-27-B", title=millennium))["endDate"] == "2027-03-02T00:00:00Z"


def test_label_left_off():
    def question(title, label):
        m = translate(kmarket(title=title, yes_sub_title=label))
        assert m["groupItemTitle"] == label
        return m["question"]

    maxwell = "Will Ghislaine Maxwell be released from custody before Jan 1, 2027?"
    assert question(maxwell, "Before 2027") == maxwell
    winds = "Winds of Winter release date announced?"
    assert question(winds, "Before Jan 1, 2027") == f"{winds}: Before Jan 1, 2027"
    assert question("Will it pass?", "YES") == "Will it pass?"
    assert question("Who will recognize Palestine?", "Finland") == "Who will recognize Palestine?: Finland"


def test_ids():
    a, b = K.condition_id("KXTRUMPMEETING-27JAN01-GEIS"), K.condition_id("KXTRUMPMEETING-27JAN01-PUTI")
    assert re.fullmatch(r"0x[0-9a-f]{64}", a) and a == K.condition_id("KXTRUMPMEETING-27JAN01-GEIS")
    assert a[:12] != b[:12]
    assert translate(kmarket())["conditionId"] == K.condition_id("KXA-27-B")


def test_left_out():
    def why(category, frequency="custom", **kw):
        series = {"KXA": {"title": "t", "categories": category.split(","), "frequency": frequency}}
        return K.left_out(K.as_market(kmarket(**kw), kevent(), series))

    assert why("Sports")
    assert why("Companies,Financials") is None
    assert why("Financials") and why("Economics,Financials")
    assert why("Commodities,Economics")
    assert why("Crypto", "daily") and why("Crypto", "one_off") is None
    assert why("Crypto", "annual", title="XRP price on Jan 1, 2027?") == "price"
    assert why("Crypto", "annual", title="Will Satoshi move any Bitcoin before 2028?") is None
    assert why("Economics", title="Will gold hit $5,000?", yes_sub_title="") == "price"


# ── the two lists ────────────────────────────────────────────────────────────

DAY = "2026-12-28"
SERIES = {"series": [series_row("KXA"), series_row("KXS", "Sports")]}


def lists(markets=(), events=(), cutoff="2026-11-25T00:00:00Z"):
    def answer(path, params):
        if path == "/historical/cutoff":
            return {"market_settled_ts": cutoff}
        if path == "/series":
            return SERIES
        if path == "/markets":
            return {"markets": list(markets), "cursor": ""}
        assert path == "/events"
        wanted = params.get("tickers")
        return {"events": [e for e in events if not wanted or e["event_ticker"] in wanted.split(",")], "cursor": ""}

    return fake(answer)


def test_closed_markets():
    since, until = local_bounds(DAY)
    kept = settled("KXA-27-B", title="")
    rows = [kept, settled("KXA-27-C", volume_fp="4999.00"), settled("KXS-27-A"),
            kmarket("KXA-27-D", status="determined", result="yes"),
            settled("KXA-27-E", at="2026-12-29T05:00:01Z"), kept]
    tally = Counter()
    with lists(rows, [kevent(), kevent("KXS-27", "KXS")]) as calls:
        out = K.closed_markets(since, until, tally=tally)
    assert [m["ticker"] for m in out] == ["KXA-27-B"] and out[0]["question"] == "Next Pope: Pizzaballa"
    assert tally == {"read": 5, "too small": 1, "sports": 1, "not final": 1}
    asked = dict(calls)["/markets"]
    assert asked["status"] == "settled" and asked["mve_filter"] == "exclude"
    assert asked["min_settled_ts"] == since and asked["max_settled_ts"] == until


def test_closed_newest_first_and_no_event():
    since, until = local_bounds(DAY)
    rows = [settled("KXA-27-B"), settled("KXZ-27-A", at="2026-12-28T13:00:00Z", title="Alone?")]
    with lists(rows, [kevent()]):
        out = K.closed_markets(since, until)
    assert [m["ticker"] for m in out] == ["KXZ-27-A", "KXA-27-B"] and out[0]["question"] == "Alone?: Pizzaballa"


def test_closed_too_old():
    with lists():
        err = raises(lambda: K.closed_markets("2026-11-20T00:00:00Z"), ValueError)
    assert "2026-11-25" in str(err)


def test_open_events():
    events = [
        {**kevent(), "markets": [kmarket("KXA-27-B"), kmarket("KXA-27-C", volume_fp="10.00")]},
        {**kevent("KXA-28"), "markets": [kmarket("KXA-28-A", status="closed"),
                                         kmarket("KXA-28-B", volume_fp="10.00")]},
        {**kevent("KXA-29"), "markets": [kmarket("KXA-29-A", yes_bid_dollars="0.9900", yes_ask_dollars="0.9900")]},
    ]
    tally = Counter()
    with lists(events=events + events[:1]) as calls:
        out = K.open_events(tally=tally)
    assert [e["id"] for e in out] == ["KXA-27", "KXA-29"]
    assert [m["ticker"] for m in out[0]["markets"]] == ["KXA-27-B", "KXA-27-C"]
    assert set(out[0]) >= {"id", "slug", "title", "negRisk", "tags", "source", "url", "markets"}
    assert tally == {"read": 5, "too small": 2, "closed": 1}
    assert dict(calls)["/events"] == {"status": "open", "with_nested_markets": "true", "limit": 200}


# ── one event and its trades ────────────────────────────────────────────────

NOT_FOUND = K.PolymarketAPIError("HTTP 404", status=404)


def single(live=(), archived=(), fail=None):
    def answer(path, params):
        if fail:
            raise fail
        if path.startswith("/events/"):
            return {"event": kevent()}
        if path.startswith("/series/"):
            return {"series": series_row("KXA")}
        rows = archived if path.startswith("/historical/") else live
        if path.endswith("/markets"):
            return {"markets": list(rows), "cursor": ""}
        found = [m for m in rows if m["ticker"] == path.rsplit("/", 1)[1]]
        if not found:
            raise NOT_FOUND
        return {"market": found[0]}

    return fake(answer)


def test_event_link():
    live, archived = [kmarket()], [kmarket(volume_fp="1.00"), kmarket("KXA-27-C")]
    for link in ("https://kalshi.com/markets/kxfeddecision/fed-meeting/kxfeddecision-27jan?x=1#y",
                 "KXFEDDECISION-27JAN"):
        with single(live, archived) as calls:
            event = K.fetch_event(link)
        assert calls[0][0] == "/events/KXFEDDECISION-27JAN"
        assert [(m["ticker"], m["volumeNum"]) for m in event["markets"]] == [("KXA-27-B", 20000.0),
                                                                            ("KXA-27-C", 20000.0)]
        assert event["id"] == "KXA-27" and event["source"] == "kalshi"
    with single():
        raises(lambda: K.fetch_event("KXA-27"), ValueError)
    with single(fail=NOT_FOUND):
        raises(lambda: K.fetch_event("KXNOPE"), ValueError)
    with single(fail=K.PolymarketAPIError("HTTP 500", status=500)):
        raises(lambda: K.fetch_event("KXA-27"), K.PolymarketAPIError)


def test_one_market():
    with single(archived=[kmarket()]):
        m = K.fetch_market("kxa-27-b")
    assert m["ticker"] == "KXA-27-B" and m["tags"][0]["slug"] == "politics" and m["events"][0]["title"] == "Next Pope"
    with single():
        raises(lambda: K.fetch_market("KXA-27-B"), ValueError)


def trade(trade_id, at, side="yes", count="10.00", yes="0.4000", ticker="KXA-27-B"):
    return {"trade_id": trade_id, "ticker": ticker, "created_time": at, "taker_outcome_side": side,
            "count_fp": count, "yes_price_dollars": yes, "no_price_dollars": f"{1 - float(yes):.4f}"}


OLD = trade("t1", "2026-11-20T00:00:00Z")
MID = trade("t2", "2026-12-01T00:00:00.5Z")
NEW = trade("t3", "2026-12-02T00:00:00.123456Z")


def feeds(live, archived, missing=False):
    """live: the live address's pages; archived: the archive's one page."""
    def answer(path, params):
        if path == "/historical/cutoff":
            return {"trades_created_ts": "2026-11-25T00:00:00Z"}
        if path == "/historical/trades":
            if missing:
                raise NOT_FOUND
            return {"trades": archived, "cursor": ""}
        i = int(params.get("cursor") or 0)
        return {"trades": live[i], "cursor": str(i + 1) if i + 1 < len(live) else ""}

    return fake(answer)


def test_is_kalshi():
    cid = K.condition_id("KXFOO-27JAN01-T3.5")
    assert K.is_kalshi("kxfoo-27jan01-t3.5", "0x" + cid[2:].upper())
    assert not K.is_kalshi("kxfoo-27jan01-t3", cid) and not K.is_kalshi("", None)


def test_trade_pages():
    with feeds([[NEW], [MID]], [OLD]) as calls:
        whole = list(K.trade_pages("KXA-27-B", {}))
        state = {}
        first = next(K.trade_pages("KXA-27-B", state))
        rest = list(K.trade_pages("KXA-27-B", json.loads(json.dumps(state))))
    assert whole == [[NEW], [MID], [OLD]] == [first, *rest]
    state = {}
    with feeds([[NEW, MID]], [MID, OLD]):                # MID went to the archive after the live page was read
        assert [next(K.trade_pages("KXA-27-B", state)) for _ in range(2)] == [[NEW, MID], [OLD]]
    asked = dict(calls)
    assert asked["/markets/trades"]["min_ts"] == K.to_epoch("2026-11-25T00:00:00Z")
    assert "min_ts" not in asked["/historical/trades"]


def test_trades_once():
    with feeds([[NEW, MID]], [MID, OLD]) as calls:
        assert K.trades("kxa-27-b") == [OLD, MID, NEW]
    assert dict(calls)["/markets/trades"]["ticker"] == "KXA-27-B"
    with feeds([[]], [], missing=True):
        raises(lambda: K.trades("KXNOPE"), ValueError)
    raises(lambda: K.trades(" "), ValueError)


AT = "2026-12-28T10:00:00.25Z"
BOUGHT = [trade("a", AT, count="3000.00"), trade("b", AT, count="1000.00", yes="0.4100")]


def test_purchases():
    rows = BOUGHT + [trade("c", AT, "no", "200.00", "0.5500")]
    got = K.purchases(rows)
    assert [(p["side"], p["contracts"], p["dollars"], p["trades"]) for p in got] == [("yes", 4000, 1610, 2),
                                                                                    ("no", 200, 90, 1)]
    assert got[0]["time"] == AT and got[0]["price"] == 0.4025
    assert all(re.fullmatch(r"0x[0-9a-f]{40}", p["id"]) for p in got) and got[0]["id"] != got[1]["id"]
    assert K.purchases(rows) == got


def test_page():
    rows = BOUGHT + [trade("c", "2026-12-28T11:00:00Z", "no", "200.00", "0.5500"),
                     trade("d", "2026-12-28T11:30:00Z", count="100.00", yes="0.6000")]
    market = translate(settled("KXA-27-B"))
    fills = A.Fills(market)
    fills.add_page(K.fill_rows(market, rows))
    text, positions = A.clean_text(fills)
    entry, _ = A.plan(market["slug"], None, "Yes", [])
    _, page = export.export_one(entry, clean=A.frame(text))
    timeline = page["timeline"]
    assert positions == 7 and timeline["positions"] == 7 and timeline["totalVolume"] == 4300
    assert [w["dollar"] for w in timeline["whales"]] == [1610] and page["traders"] is None
    assert timeline["whales"][0]["id"] == K.purchases(rows)[0]["id"]


# ── the command ─────────────────────────────────────────────────────────────

@contextlib.contextmanager
def refusal():
    """The first K.get also shows the session's response hooks a 429."""
    get, sent = K.get, []

    def refused(*args, **kw):
        if not sent:
            sent.append(True)
            for hook in K.polymarket_api.SESSION.hooks["response"]:
                hook(SimpleNamespace(status_code=429))
        return get(*args, **kw)

    K.get = refused
    try:
        yield
    finally:
        K.get = get


def test_command():
    real = K.OUT_DIR
    with tempfile.TemporaryDirectory() as tmp:
        K.OUT_DIR = tmp
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
                with feeds([[NEW, MID]], [OLD]), refusal():
                    ok = K.main(["trades", "kxa-27-b"])
                with feeds([[]], [], missing=True):
                    bad = K.main(["trades", "KXNOPE"])
            assert os.listdir(tmp) == ["trades-KXA-27-B.json"]
            with open(os.path.join(tmp, "trades-KXA-27-B.json"), encoding="utf-8") as f:
                saved = json.load(f)
        finally:
            K.OUT_DIR = real
    assert (ok, bad) == (0, 1) and len(saved["trades"]) == 3 and len(saved["purchases"]) == 3
    assert "3 trades" in out.getvalue() and "1 requests, 1 refused" in out.getvalue() and "KXNOPE" in out.getvalue()


if __name__ == "__main__":
    run_checks(globals())
