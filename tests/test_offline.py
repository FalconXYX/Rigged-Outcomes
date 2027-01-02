#!/usr/bin/env python3
"""
Offline unit tests for the v2 pipeline: no network, a few seconds.

    python3 -m pytest -q tests/test_offline.py     # or
    python3 tests/test_offline.py                  # same checks, exits 1 on failure

polymarket_api.get_json is replaced by a fake that serves scripted pages, so
these cover the client's guards (what a stalled or malformed feed does), a
wallet's prior history, the whale scorer's address fallback, the
empty-market insiders frame and export.py's handling of it, the
correct_outcome guard, and a failed history aborting the market.
"""
import contextlib
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from helpers import raises, run_checks  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pipeline import add_market  # noqa: E402
from pipeline import export  # noqa: E402
from pipeline import polymarket_api as api  # noqa: E402
from pipeline import scrape_insiders  # noqa: E402

WALLET = "0x7c3db723f1d4d8cb9c550095203b686cb11e5c6b"


@contextlib.contextmanager
def fake_feed(pages):
    """Serve `pages` (dicts, or callables taking the request params) from get_json, in order."""
    calls = []
    it = iter(pages)

    def get_json(url, params=None, timeout=30, retry=api.RETRY):
        calls.append(dict(params or {}))
        page = next(it)
        return page(params) if callable(page) else page

    orig = api.get_json
    api.get_json = get_json
    try:
        yield calls
    finally:
        api.get_json = orig


def page(rows, has_more, cursor):
    return {"data": rows, "pagination": {"limit": 1000, "offset": 0, "has_more": has_more, "next_cursor": cursor}}


# ── v2_pages ─────────────────────────────────────────────────────────────────

def walk(params):
    """Every page of a v2_pages walk, and its state at the end."""
    st = {}
    return list(api.v2_pages("trades", params, st)), st


def test_walk_follows_cursor_to_the_end():
    with fake_feed([page([{"a": 1}], True, "c1"), page([{"a": 2}], True, "c2"), page([], False, None)]) as calls:
        pages, st = walk({"limit": 1000})
    assert pages == [[{"a": 1}], [{"a": 2}], []] and st["done"] and st["rows"] == 2
    assert [c.get("cursor") for c in calls] == [None, "c1", "c2"]


def test_walk_empty_result_is_zero_state():
    with fake_feed([page([], False, None)]):
        assert walk({}) == ([[]], {"cursor": None, "pages": 1, "rows": 0, "seen": [], "empty_run": 0, "done": True})


def test_walk_raises_without_pagination():
    with fake_feed([{"data": [{"a": 1}]}]):
        e = raises(lambda: walk({}), api.PolymarketAPIError)
    assert "no pagination" in str(e)


def test_walk_raises_when_has_more_without_cursor():
    with fake_feed([page([{"a": 1}], True, None)]):
        e = raises(lambda: walk({}), api.PolymarketAPIError)
    assert "no next_cursor" in str(e)


def test_walk_raises_on_repeated_cursor():
    with fake_feed([page([{"a": 1}], True, "same")] * 5):
        e = raises(lambda: walk({}), api.PolymarketAPIError)
    assert "repeated" in str(e)


def test_walk_raises_on_empty_pages_that_claim_more():
    pages = [page([], True, f"c{i}") for i in range(10)]
    with fake_feed(pages) as calls:
        e = raises(lambda: walk({}), api.PolymarketAPIError)
    assert "empty pages" in str(e) and len(calls) == api.MAX_EMPTY_PAGES


# ── history_totals ───────────────────────────────────────────────────────────

def test_history_filters_type_client_side_and_cap_prints_once():
    rows = [{"proxy_wallet": WALLET, "timestamp": 1700000000, "type": "SPLIT", "size": 1, "price": 0.5, "transaction_hash": "s"},
            {"proxy_wallet": WALLET, "timestamp": 1699999999, "type": "TRADE", "size": 2, "price": 0.5, "usdc_size": 1.0,
             "transaction_hash": "t"},
            {"proxy_wallet": WALLET, "timestamp": 1700000001, "type": "TRADE", "size": 2, "price": 0.5, "transaction_hash": "late"}]
    with fake_feed([page(rows, True, "c1"), page([], False, None)]) as calls:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            hist = api.history_totals(WALLET, 1700000000, max_pages=1)
    assert hist == {"stake": 1.0, "txs": 1, "trades": 1, "capped": True}, hist
    assert calls[0]["type"] == "TRADE" and calls[0]["end"] == 1700000000 and calls[0]["start"] == 1
    assert buf.getvalue().count("capped") == 1, buf.getvalue()
    raises(lambda: api.history_totals("nan", 1), ValueError)
    raises(lambda: api.history_totals(float("nan"), 1), ValueError)


def test_error_payload_raises_not_empty():
    class Resp:
        status_code = 200
        ok = True
        text = '{"error":"boom"}'
        headers = {}

        def json(self):
            return {"error": "boom"}

    orig = api.SESSION.get
    api.SESSION.get = lambda *a, **k: Resp()
    try:
        e = raises(lambda: api.get_json("https://example.invalid/x"), api.PolymarketAPIError)
    finally:
        api.SESSION.get = orig
    assert "boom" in str(e)


def test_no_wait_after_the_last_try():
    class Resp:
        status_code, ok, text, headers = 503, False, "busy", {}

        def json(self):
            raise ValueError("not JSON")

    def get(*a, **k):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    ok = Resp()
    ok.status_code, ok.ok = 200, True                       # 200 with no JSON: the third way to try again
    orig, real = api.SESSION.get, api.outcomes.time.sleep
    slept = []
    api.SESSION.get, api.outcomes.time.sleep = get, slept.append
    try:
        for last in (api.requests.Timeout("slow"), Resp(), ok):
            answers = [last, last]
            slept.clear()
            raises(lambda: api.get_json("https://example.invalid/x", retry=2), api.PolymarketAPIError)
            assert len(slept) == 1 and not answers, slept
    finally:
        api.SESSION.get, api.outcomes.time.sleep = orig, real


# ── scrape_insiders ──────────────────────────────────────────────────────────

def test_wallet_for_falls_back_to_user_id():
    base = {"user_id": WALLET.upper(), "dollar_amount": 1, "first_trade": "2026-01-01T00:00:00+00:00"}
    assert scrape_insiders.wallet_for(pd.Series({**base, "eoa_address": np.nan})) == WALLET
    assert scrape_insiders.wallet_for(pd.Series({**base, "eoa_address": ""})) == WALLET
    assert scrape_insiders.wallet_for(pd.Series({**base, "eoa_address": " 0xABC "})) == "0xabc"
    assert scrape_insiders.wallet_for(pd.Series(base)) == WALLET
    # scored with its history from a scripted feed: NaN eoa no longer aborts
    row = pd.Series({**base, "eoa_address": np.nan, "dollar_amount": 1500.0, "first_trade": "2026-03-05T16:41:49+00:00"})
    rows = [{"proxy_wallet": WALLET, "timestamp": 1772728900 - i, "type": "TRADE", "size": 10, "price": 0.5,
             "usdc_size": 5.0, "transaction_hash": f"tx{i}"} for i in range(12)]
    with fake_feed([page(rows, False, None)]) as calls:
        got = scrape_insiders.score_whale(row, api.history_totals(scrape_insiders.wallet_for(row),
                                                                  scrape_insiders.whale_cutoff(row)))
    assert calls[0]["user"] == WALLET
    assert got["prior_bet_count"] == 12 and got["is_first_x"] is False
    assert got["lifetime_portfolio"] == 1500.0 and got["portfolio_concentration"] == 100.0 and got["Is_percent"] is True


def _clean_rows(outcome_win="Yes"):
    return pd.DataFrame([
        {"user_id": WALLET, "eoa_address": "", "market_id": "0x1", "market_title": "T?", "outcome": "Yes", "side": "BUY",
         "avg_odds": 0.5, "contracts": 10, "dollar_amount": 5.0, "win_status": "WIN" if outcome_win == "Yes" else "LOSS",
         "first_trade": "2026-01-01T00:00:00+00:00", "last_trade": "2026-01-01T00:00:00+00:00", "num_trades": 1},
        {"user_id": "0x" + "1" * 40, "eoa_address": "", "market_id": "0x1", "market_title": "T?", "outcome": "No", "side": "BUY",
         "avg_odds": 0.5, "contracts": 10, "dollar_amount": 5.0, "win_status": "LOSS" if outcome_win == "Yes" else "WIN",
         "first_trade": "2026-01-01T00:00:00+00:00", "last_trade": "2026-01-01T00:00:00+00:00", "num_trades": 1},
    ])


def test_correct_outcome_must_match_win_status():
    scrape_insiders.check_correct_outcome(_clean_rows("Yes"), "Yes", "m")
    scrape_insiders.check_correct_outcome(_clean_rows("Yes"), "yes", "m")
    scrape_insiders.check_correct_outcome(_clean_rows("Yes"), None, "m")
    e = raises(lambda: scrape_insiders.check_correct_outcome(_clean_rows("Yes"), "No", "superbowl"), ValueError)
    assert "superbowl" in str(e) and "losing side" in str(e)
    unresolved = _clean_rows("Yes").assign(win_status="UNRESOLVED")
    scrape_insiders.check_correct_outcome(unresolved, "No", "m")


def test_zero_whale_market_writes_full_header_and_exports():
    m = {"name": "tiny", "slug": "tiny-market", "output": "Tiny", "correct_outcome": "Yes"}
    text = add_market.insiders_text(add_market.score(m, _clean_rows("Yes"), None))      # no whale: no history asked
    assert text.strip() == ",".join(scrape_insiders.INSIDER_COLS), text
    assert list(add_market.frame(text).columns) == scrape_insiders.INSIDER_COLS
    with contextlib.redirect_stdout(io.StringIO()):
        # export.py: the header-only file (and the old lone-market_title shape) mean "no traders"
        assert export.load_insiders(m, add_market.frame(text)) is None
        assert export.load_insiders(m, add_market.frame("market_title\n")) is None
        idx, market = export.export_one(m, _clean_rows("Yes"), add_market.frame(text))
    assert idx["traderWhales"] is None and idx["flaggedAccounts"] is None
    assert market["traders"] is None and market["timeline"]["positions"] == 2


def test_scoring_a_wrong_sided_market_is_refused():
    m = {"name": "wrong", "slug": "wrong-side", "output": "Wrong", "correct_outcome": "No"}
    e = raises(lambda: add_market.score(m, _clean_rows("Yes"), None), ValueError)
    assert "correct_outcome='No'" in str(e)


if __name__ == "__main__":
    run_checks(globals())
