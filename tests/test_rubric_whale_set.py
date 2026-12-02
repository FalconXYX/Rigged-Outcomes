#!/usr/bin/env python3
"""
The wallet rubric works on the same whales as the market's page (tests/test_export_whale_set.py: one whale set).
No network, no model; a few seconds.

    python3 tests/test_rubric_whale_set.py

Covers:
  - the facts' whales (fact_sources.from_frames, which the facts CLI and the wallets.score step build them from)
    are the page's whales, in the page's order: an insiders file scored under the old whale rule (the 7 original
    markets' files) gives no facts to its SELL exits and near-certain buys, and they are not counted as another
    whale (whales_same_window) or in the market's whale count the model reads;
  - backend.rubric pages (store.merge_page) gives each row of a page the score of its own position, the one the
    backend's build gives it (export.build_traders, by wallet and first trade), also when a wallet's SELL exit,
    left off the page, comes before its whale in the scored result, at another stake or at the same one.
"""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402

import test_export_whale_set as W  # noqa: E402

from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from backend.rubric import fact_sources, spec, store, wallet_facts as wf  # noqa: E402
from backend.rubric import pipeline as rp  # noqa: E402

EXIT_FIRST, SAME_STAKE = 90, 91          # wallets whose SELL exit comes before their whale


def clean_frame():
    """The whale-set fixture market, plus two wallets that sold Yes before they bought it: one at another stake
    than its whale, one at the same stake (a round trip, as usiran's 0xf880... and tarrif's 0xcea8... made)."""
    rows = W.fixture_clean().to_dict("records")
    rows += [W.position(EXIT_FIRST, "Yes", "SELL", 0.85, 6000.0, W.T0 + 5 * W.DAY),
             W.position(EXIT_FIRST, "Yes", "BUY", 0.4, 4000.0, W.T0 + 7 * W.DAY + 1800),
             W.position(SAME_STAKE, "Yes", "SELL", 0.9, 2500.0, W.T0 + 6 * W.DAY),
             W.position(SAME_STAKE, "Yes", "BUY", 0.5, 2500.0, W.T0 + 8 * W.DAY + 600)]
    rows.sort(key=lambda r: r["first_trade"])
    return A.frame(pd.DataFrame(rows).to_csv(index=False))


def old_rule_insiders(clean):
    """The insiders file as it was scored before November 2026 (the 7 original markets'): every winning-side
    position over the threshold, SELL exits and near-certain buys too, in the clean file's order."""
    return W.score_rows(clean, clean[(clean["outcome"] == "Yes") & (clean["dollar_amount"] >= 1000.0)])


def build(clean, insiders, spectrum=None):
    return A.build(W.ENTRY, clean.to_csv(index=False), A.insiders_text(insiders), spectrum=spectrum)[1]


def scored(insiders, rubric):
    """A scored result (pipeline.score_market's shape, as `backend.rubric score` writes it) for every insiders row,
    each with a score of its own: 10, 11, 12, ... in the file's order."""
    band = rubric["bands"][0]["id"]
    whales = []
    for i, r in enumerate(insiders.to_dict("records")):
        user = str(r["user_id"]).lower()
        first = datetime.fromtimestamp(rp.epoch(r["target_trade_time"]), tz=timezone.utc).isoformat()
        whales.append({"key": rp.page_key(user, first), "item": f"{user}@{first}", "wallet": user, "user_id": user,
                       "first_buy": first, "side": "BUY", "current_rules": None, "score": 10.0 + i, "band": band,
                       "tier": None, "base": None, "evidence": [], "answers": {},
                       "facts": {"position_usd": round(float(r["market_position"]), 2)}, "flags": {}})
    return {"market": W.ENTRY["name"], "version": rubric["version"], "rubric": spec.display(rubric),
            "scorer": "decisions", "stats": {}, "whales": whales}


def raw_fills(clean):
    """One fill per position at its first trade (polymarket_trades.format_row's columns)."""
    return pd.DataFrame({"user_id": clean["user_id"], "side": clean["side"], "outcome": clean["outcome"],
                         "odds": clean["avg_odds"], "contracts": clean["contracts"],
                         "dollar_amount": clean["dollar_amount"], "timestamp": clean["first_trade"]})


def history(first_buy_ts):
    """A wallet_facts.wallet_history result: an old, busy wallet."""
    return {"prior_rows": 400, "prior_txs": 400, "prior_markets": 40, "prior_volume": 1_000_000.0,
            "last_prior_ts": first_buy_ts - W.DAY, "first_trade_ts": first_buy_ts - 400 * W.DAY, "join_ts": None,
            "closed": 30, "closed_wins": 15, "closed_pnl": 0.0, "capped": False}


def test_the_facts_whales_are_the_pages():
    clean = clean_frame()
    insiders = old_rule_insiders(clean)
    page = build(clean, insiders)
    rows = page["traders"]["traders"]
    assert len(insiders) == 13 and len(rows) == 9                     # 6 whales, the early one, 90's and 91's buys
    market = fact_sources.from_frames(W.ENTRY, raw_fills(clean), clean, insiders)
    assert [w["user_id"] for w in market.whales] == [t["id"].lower() for t in rows], \
        [w["user_id"][-2:] for w in market.whales]
    assert sorted((w["user_id"], export.page_time(w["first_trade"])) for w in market.whales) == \
        sorted((d["id"].lower(), d["t"]) for d in page["timeline"]["whales"])
    doc = wf.market_facts(market, histories=[history(w["first_buy_ts"]) for w in market.whales])
    assert doc["market"]["whales"] == len(page["timeline"]["whales"]) == 9
    first = [w["first_buy_ts"] for w in market.whales]
    for i, w in enumerate(doc["whales"]):            # another whale = another of the page's, 6 hours either side
        near = sum(1 for j, t in enumerate(first) if j != i and abs(t - first[i]) <= wf.CLUSTER_S)
        assert w["facts"]["whales_same_window"] == near, (w["user_id"][-2:], w["facts"]["whales_same_window"], near)
    buy91 = next(w for w in doc["whales"] if w["user_id"] == W.wallet(SAME_STAKE))
    assert buy91["facts"]["whales_same_window"] == 0                   # the SELL exit 10 minutes before it is no whale


def test_pages_gives_each_row_its_own_score():
    rubric = spec.load_rubric()
    clean = clean_frame()
    insiders = old_rule_insiders(clean)
    res = scored(insiders, rubric)
    page = build(clean, insiders)
    want = build(clean, insiders, spectrum=rp.page_part(res, rubric))  # what the backend publishes
    got, n = store.merge_page(page, res, rubric)
    rows, wanted = got["traders"]["traders"], want["traders"]["traders"]
    assert n == len(rows) == len(wanted) == 9
    assert [t["id"] for t in rows] == [t["id"] for t in wanted]
    for t, w in zip(rows, wanted):
        assert t.get("spectrum") == w.get("spectrum"), (t["id"][-2:], t.get("spectrum", {}).get("score"),
                                                         w.get("spectrum", {}).get("score"))
    assert got["traders"]["rubric"] == want["traders"]["rubric"]
    own = {str(r["user_id"]).lower(): 10.0 + i for i, r in enumerate(insiders.to_dict("records"))
           if r["user_id"] in (W.wallet(EXIT_FIRST), W.wallet(SAME_STAKE))}   # each wallet's last row: its buy
    for t in rows:
        if t["id"] in (W.wallet(EXIT_FIRST), W.wallet(SAME_STAKE)):
            assert t["spectrum"]["score"] == own[t["id"]], (t["id"][-2:], t["spectrum"]["score"], own[t["id"]])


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
