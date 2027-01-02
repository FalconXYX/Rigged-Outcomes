#!/usr/bin/env python3
"""
Offline tests for add_market.py: what the add's steps are made of, and the command that sends a market to the API. No
network (tests/test_add_pipeline.py runs the steps themselves).

    python3 tests/test_add_market.py

Covers the page name made from the slug and its PascalCase output, avoiding the names and outputs of markets.json's
and added markets; Polymarket's market having to match (condition id, closed, winner); a slug already on the main page
(markets.json's, or added before); a name or output already taken; the caps on the page's and the data's size, and a
page the site could not read; the command: what it sends, a dry run, and what stops it.
"""
import contextlib
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from helpers import run_checks  # noqa: E402
import test_add_pipeline as P  # noqa: E402

from pipeline import add_market as A  # noqa: E402

CID = "0x" + "ab" * 32
MARKET = {"conditionId": CID, "closed": True, "umaResolutionStatus": "resolved", "question": "Will Gemini Carbon ship?",
          "slug": "gemini-carbon-ship", "closedTime": "2026-12-02 03:10:00+00", "events": [{"slug": "gemini-carbon"}],
          "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]'}


def read(path, mode="rb"):
    with open(path, mode) as f:
        return f.read()


def raises(fn, words, exc=A.AddError):
    try:
        fn()
    except exc as e:
        assert words in str(e), (words, str(e))
        return
    raise AssertionError(f"not raised: {words}")


def test_names():
    assert A.pascal("gemini-carbon") == "GeminiCarbon" and A.pascal("us-iran-2") == "UsIran2"
    assert A.pascal("x") == "X" and A.pascal("a--b") == "AB"
    for ok in ("gemini-carbon", "ab", "a1", "9-lives"):
        assert A.NAME.match(ok), ok
    for bad in ("a", "-ab", "Gemini", "gemini_carbon", "a" * 33, "gemini carbon", ""):
        assert not A.NAME.match(bad), bad
    assert A.bare_slug("event/market-1#123") == "market-1" and A.bare_slug("m?x=1") == "m"


def test_page_name_from_the_slug():
    markets = json.loads(read(os.path.join(ROOT, "markets.json")))
    assert A.page_name("event/Gemini_Carbon-Ship#9", markets) == "gemini-carbon-ship"
    cut = A.page_name("will-tit-me-pregunt-be-played-first-at-the-super-bowl", markets)
    assert cut == "will-tit-me-pregunt-be-played" and A.NAME.match(cut)         # cut at a word's end
    assert A.page_name("will-iran-target-oman-by-november-30-2026", markets) == "will-iran-target-oman-by"
    assert A.page_name("usiran", markets) == "usiran-2"                          # another entry has the name
    assert A.page_name("x", markets) == "market-x" and A.page_name("--", markets) == "market"
    assert A.page_name("gemini-carbon", markets + [{"name": "o", "output": "GeminiCarbon"}]) == "gemini-carbon-2"
    long = A.page_name("a" * 40, markets + [{"name": "a" * 32, "output": "A"}])
    assert long == "a" * 30 + "-2" and A.NAME.match(long)


def test_the_entry_of_a_new_market():
    markets = A.read_markets()
    entry = {"name": "gemini-carbon", "slug": "gemini-carbon-ship", "output": "GeminiCarbon", "correct_outcome": "Yes"}
    assert A.plan("event/gemini-carbon-ship#9", "gemini-carbon", "Yes", markets) == (entry, None)
    got, _ = A.plan("event/gemini-carbon-ship#9", None, "Yes", markets)
    assert (got["name"], got["output"]) == ("gemini-carbon-ship", "GeminiCarbonShip")
    # on the main page already: added before (the database's entries), or markets.json's
    there = {"status": "added", "note": "already on the main page", "changed": False}
    assert A.plan("gemini-carbon-ship", "other-name", "Yes", markets, [entry]) == (None, dict(there, name="gemini-carbon"))
    usiran = next(m for m in markets if m["name"] == "usiran")
    assert A.plan(usiran["slug"], None, "Yes", markets) == (None, dict(there, name="usiran"))
    # the names and outputs of markets added before are taken too
    before = [dict(got, slug="elsewhere"), {"name": "gemini-carbon-ship-2", "slug": "s2", "output": "Q"},
              {"name": "x9", "slug": "s9", "output": "OtherShip2"}]
    assert A.plan("gemini-carbon-ship", None, "Yes", markets, before)[0]["output"] == "GeminiCarbonShip3"
    raises(lambda: A.plan("new-slug", "x9", "Yes", markets, before), "page name 'x9' is taken")
    raises(lambda: A.plan("new-slug", "other-ship2", "Yes", markets, before), "output name 'OtherShip2' is taken")
    raises(lambda: A.plan("new-slug", "usiran", "Yes", markets), "taken")
    raises(lambda: A.plan("new-slug", "Bad_Name", "Yes", markets), "page name")


def test_polymarket_must_match():
    for change, words in (({"conditionId": "0x" + "cd" * 32}, "different condition id"), ({"closed": False}, "not closed"),
                          ({"outcomePrices": '["0.5", "0.5"]'}, "one winner"),
                          ({"outcomePrices": '["0", "1"]'}, "it resolved No, not Yes"),
                          ({"umaResolutionStatus": None}, "one winner")):
        raises(lambda: A.check_gamma(dict(MARKET, **change), CID, "Yes"), words)
    assert A.check_gamma(MARKET, CID.upper().replace("0X", "0x"), "yes") == "Yes"
    # a v2 market's own record of its resolution (no UMA record) passes Polymarket's check, as UMA's does
    assert A.check_gamma(dict(MARKET, umaResolutionStatus=None, resolutionStatus="resolved", version="v2"), CID,
                         "yes") == "Yes"


def test_the_caps_of_a_page():
    new = P.new_result(P.fixture())
    out = new["entry"]["output"]
    csvs = new["data"][f"{out}_clean.csv"], new["data"][f"{out}_insiders.csv"]
    assert A.build(new["entry"], *csvs)[1] == new["market"]
    # each note starts as worker/src/public.ts refuses another try: /^too (many|large) /
    for cap, what in (({"max_page_bytes": 1_000}, "its page is 0 MB, over the 0 MB"),
                      ({"max_data_bytes": 10}, "its data files are 0 MB, over the 0 MB")):
        raises(lambda: A.build(new["entry"], *csvs, **cap), f"too large to add automatically: {what}")
    assert (A.MAX_PAGE_BYTES, A.MAX_DATA_BYTES) == (10_000_000, 40_000_000)
    raises(lambda: A.clean_text(A.Fills(MARKET)), "no trades")
    # a page the site could not read (NaN) fails here, not on the site
    from pipeline import export
    orig = export.export_one
    export.export_one = lambda entry, **kw: ({"name": entry["name"]}, {"name": entry["name"], "x": float("nan")})
    try:
        raises(lambda: A.build(new["entry"], *csvs), "", ValueError)
    finally:
        export.export_one = orig


def test_the_command_sends_the_market():
    from pipeline import polymarket_api
    from watchlist import sync

    class Api(P.fake_api.FakeApi):
        def request(self, method, path, body=None):
            got = super().request(method, path, body)
            return answer if path == "/api/job/requests" else got

    def run(market=MARKET, *more):
        api = Api()
        saved = sync.client, polymarket_api.fetch_market
        sync.client, polymarket_api.fetch_market = lambda: api, lambda slug: market
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
                code = A.main(["--condition-id", CID, "--slug", "gemini-carbon-ship", "--outcome", "Yes", *more])
        finally:
            sync.client, polymarket_api.fetch_market = saved
        return code, out.getvalue(), api.other

    answer = {"requests": [{"condition_id": CID, "status": "approved", "note": None}], "skipped": []}
    code, out, sent = run()
    assert (code, out) == (0, "gemini-carbon-ship: approved\n"), out
    assert sent == [("POST", "/api/job/requests", {"requests": [{
        "condition_id": CID, "slug": "gemini-carbon-ship", "question": "Will Gemini Carbon ship?", "winner": "Yes",
        "url": "https://polymarket.com/event/gemini-carbon", "closed": "2026-12-02T03:10:00+00:00",
        "day": "2026-12-01"}]})], sent
    answer = {"requests": [{"condition_id": CID, "status": "failed", "note": "too many trades"}], "skipped": []}
    assert run()[:2] == (2, "gemini-carbon-ship: failed (too many trades)\n")            # sent before: its own request
    answer = {"requests": [], "skipped": ["url must be a link"]}
    code, out, _ = run()
    assert code == 2 and "url must be a link" in out
    code, out, sent = run(MARKET, "--dry-run")
    assert (code, sent) == (0, []) and "gemini-carbon-ship" in out
    code, out, sent = run(dict(MARKET, closed=False))
    assert (code, sent) == (2, []) and "not closed" in out


def test_the_command_takes_a_kalshi_ticker():
    from backend import site
    from pipeline import kalshi_api
    from watchlist import sync
    ticker = "KXFOO-27JAN01-T3.5"
    market = {"slug": ticker.lower(), "conditionId": kalshi_api.condition_id(ticker), "source": "kalshi", "closed": True,
              "resolutionStatus": "resolved", "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]'}
    asked, added = [], []
    saved = sync.client, kalshi_api.fetch_market, site.added_entries
    sync.client, site.added_entries = lambda: object(), lambda c: added
    kalshi_api.fetch_market = lambda t: asked.append(t) or market
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = A.main(["--slug", ticker, "--outcome", "Yes", "--dry-run"])
            added.append({"name": "kxfoo-27jan01-t3-5", "slug": ticker.lower()})
            assert A.main(["--slug", ticker, "--outcome", "Yes", "--dry-run"]) == 0
    finally:
        sync.client, kalshi_api.fetch_market, site.added_entries = saved
    assert (code, asked) == (0, [ticker] * 2) and out.getvalue().splitlines() == [
        "it can be added, as kxfoo-27jan01-t3-5", "kxfoo-27jan01-t3-5: already on the main page"], out.getvalue()


def test_the_command_needs_the_api():
    from watchlist import ai
    old = (os.environ.pop("WATCHLIST_API_URL", None), os.environ.pop("WATCHLIST_JOB_TOKEN", None), ai.ENV_FILE)
    ai.ENV_FILE = os.path.join(tempfile.gettempdir(), "no-such-dir-rigged", ".env")
    try:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            assert A.main(["--condition-id", CID, "--slug", "s", "--outcome", "Yes"]) == 2
        assert "No API configured" in err.getvalue()
    finally:
        ai.ENV_FILE = old[2]
        for k, v in zip(("WATCHLIST_API_URL", "WATCHLIST_JOB_TOKEN"), old[:2]):
            if v is not None:
                os.environ[k] = v


if __name__ == "__main__":
    run_checks(globals())
