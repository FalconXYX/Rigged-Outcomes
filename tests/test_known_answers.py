#!/usr/bin/env python3
"""
Small markets worked out by hand: the dollars, whales, flags, odds and hourly crowd their pages must show. No network.

    python3 tests/test_known_answers.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402

import test_add_pipeline as P  # noqa: E402

from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from pipeline import scrape_insiders as S  # noqa: E402

T = 1_790_000_000                                      # 10:13:20 in Toronto, four hours behind UTC
W = {k: "0x" + k * 40 for k in "abcdef"}
FILLS = [("a", "BUY", "Yes", 10_000, 0.50, 300), ("a", "SELL", "No", 8_000, 0.50, 240),    # stake 5,000 - 4,000
         ("b", "BUY", "Yes", 4_000, 0.50, 360), ("b", "SELL", "Yes", 1_000, 0.50, 420),    # its own sale: another row
         ("c", "BUY", "Yes", 4_000, 0.40, 480),
         ("d", "BUY", "Yes", 2_000, 0.97, 540), ("e", "BUY", "Yes", 9_000, 0.99, 600),     # e: collecting a payout
         ("f", "BUY", "Yes", 1_000, 0.50, 660), ("f", "SELL", "No", 3_000, 0.50, 720),     # sold more than it bought: 0
         ("f", "BUY", "No", 1_000, 0.25, 0)]
HISTORY = {"a": (10, 1e6), "b": (11, 1e6), "c": (50, 2_400), "d": (50, 2_000)}    # trades before its first bet, dollars


def history(who):
    """The trades before the first bet, then the first bet itself: the feed has it too."""
    n, dollars = HISTORY[who]
    first = T + min(t for w, *_, t in FILLS if w == who)
    return [{"type": "TRADE", "timestamp": at, "usdc_size": usd, "transaction_hash": f"0x{at:064x}"}
            for at, usd in [(first, 5_000)] + [(first - 60 * k, dollars / n) for k in range(1, n + 1)]]


def test_a_market_worked_out_by_hand():
    rows = [{"proxy_wallet": W[w], "side": side, "outcome": o, "outcome_index": int(o == "No"), "size": size, "price": p,
             "timestamp": T + t} for w, side, o, size, p, t in FILLS]
    fx = {"market": P.fixture()["market"], "trades": [rows], "histories": {W[w]: [history(w)] for w in HISTORY}}
    w, _ = P.steps_run(fx, name="q-test")
    page = json.loads(P.page_of(w, "q-test")[1])
    tl = page["timeline"]
    got = {x["id"][2]: (x["dollar"], x["profit"], x["t"] - T + 4 * 3600) for x in tl["whales"]}
    assert got == {"a": (1_000, 9_000, 240), "b": (2_000, 2_000, 360), "c": (1_600, 2_400, 480), "d": (1_940, 60, 540)}, got
    # b's sale of the winning side (500), e's (90) and f's (1,000) count in the winnings with the whales' 13,460
    assert (tl["totalVolume"], tl["threshold"], tl["totalMarketWinnings"]) == (16_200, 1_000, 15_050), tl
    traders = page["traders"]["traders"]
    flags = {x["id"][2]: (x["priorBets"], x["isFirstX"], x["isPercent"], x["suspicious"]) for x in traders}
    assert flags == {"a": (10, True, False, True), "b": (11, False, False, False), "c": (50, False, False, False),
                     "d": (50, False, True, True)}, flags
    assert [S.whale_threshold(v) for v in (1e5, 3e6, 1e8)] == [1_000, 3_000, 5_000]
    assert A.trade_params("0x1")["taker_only"] == "false"


def timeline(winner, bets):
    """The timeline of bets (outcome, price, dollars, hours after 10:00 in Toronto)."""
    rows = [{"user_id": f"0x{i}", "market_title": "T?", "outcome": o, "side": "BUY", "avg_odds": p, "contracts": usd / p,
             "dollar_amount": usd, "win_status": "WIN" if o == winner else "LOSS", "num_trades": 1,
             **dict.fromkeys(("first_trade", "last_trade"), (pd.Timestamp("2026-10-01T14:00Z") + pd.Timedelta(hours=h)).isoformat())}
            for i, (o, p, usd, h) in enumerate(bets)]
    m = {"name": "t", "slug": "t", "correct_outcome": winner}
    return export.export_one(m, pd.DataFrame(rows))[1]["timeline"]


def test_the_odds_line_is_the_winners():
    for winner, other in (("Alpha", "Beta"), ("Beta", "Alpha")):
        assert timeline(winner, [(winner, 0.8, 100, 0)])["odds"]["pct"] == [80]
        assert timeline(winner, [(winner, 0.8, 100, 0), (other, 0.25, 100, 0)])["odds"]["pct"] == [77.5]
    # Yes and No: always the chance of Yes, whoever won
    assert timeline("No", [("No", 0.25, 100, 0)])["odds"]["pct"] == [75]
    assert timeline("Yes", [("No", 0.25, 100, 0), ("Yes", 0.75, 100, 0)])["odds"]["pct"] == [75]


def test_silent_hours_count_in_the_crowds_average():
    crowd = timeline("Yes", [("Yes", 0.5, 600, 0), ("No", 0.5, 300, 10)])["crowdHourly"]
    assert crowd["vol"] == [600] + [0] * 9 + [300]
    assert (crowd["avg"][0], crowd["avg"][5], crowd["avg"][-1]) == (200, 0, 75), crowd["avg"]     # 600/3, 0/6, 300/4
    assert [b - a for a, b in zip(crowd["t"], crowd["t"][1:])] == [3600] * 10


if __name__ == "__main__":
    checks = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = []
    for fn in checks:
        try:
            fn()
            print(f"PASS {fn.__name__}", flush=True)
        except Exception as e:
            failed.append(fn.__name__)
            import traceback
            traceback.print_exc()
            print(f"FAIL {fn.__name__}: {e}", flush=True)
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
    sys.exit(1 if failed else 0)
