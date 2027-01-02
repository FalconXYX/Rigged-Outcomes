#!/usr/bin/env python3
"""
The main page's summary of a market (its index.json entry, which the market card shows) and the market's page
(markets/<name>.json, which the Timeline and Flagged traders tabs show) must never disagree. No network; a few
seconds.

    python3 tests/test_export_whale_set.py

Covers:
  - one whale set: the Timeline tab's "Whale bettors" (its dots), the Flagged traders tab's "Total whales" and the
    card's "Whales" are the same positions, scrape_insiders' rule (winning-side BUYs over the threshold, below 99
    cents, plus the highlighted wallets): no winning-side SELL exit and no near-certain buy on the timeline, and an
    early whale is not dropped from it; every position is a whale or the crowd, once;
  - the card's Flagged accounts and Flagged capital are the traders tab's, computed over that set;
  - an insiders file scored under the old whale rule (the 7 original markets' files also hold SELL exits and
    near-certain buys) shows only today's set, with the flagged figures over it;
  - a whale of the set with no score is refused, not shown as a whale the traders tab doesn't have;
  - the 7 original markets, built from their CSVs on the original-project branch as `backend.site originals`
    builds them: every number the card shows is the one the page computes.

The page's numbers are computed here the way the site computes them: the Timeline tab's stats as
web/src/views/timeline/stats.ts (the whole market), the Flagged traders tab's as
web/src/views/traders/model.ts, the card's figures as web/src/views/home/MarketCard.tsx.
"""
import json
import math
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from helpers import run_checks  # noqa: E402
import pandas as pd  # noqa: E402

from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from pipeline import scrape_insiders  # noqa: E402

ORIGINALS_REF = "original-project"      # backend.site.ORIGINALS_REF: the branch holding the 7 markets' CSVs
DAY = 86400
T0 = 1_790_000_000
TITLE = "Will the fixture happen?"


# ── what the site shows ──────────────────────────────────────────────────────

def card(entry):
    """The market card on the main page (web/src/views/home/MarketCard.tsx), from the index entry."""
    whales = entry["traderWhales"] if entry["traderWhales"] is not None else entry["whaleCount"]
    return {"volume": entry["totalVolume"], "whales": whales, "flagged": entry["flaggedAccounts"],
            "flagged_capital": entry["pctSuspicious"], "positions": entry["positions"], "start": entry["start"],
            "end": entry["end"], "events": entry["events"], "outcome": entry["correctOutcome"]}


def page_numbers(page):
    """What the market page computes from the full data: the Timeline tab's stats with no range (stats.ts
    computeTimelineStats) and the Flagged traders tab's tiles (model.ts computeTraderSummary)."""
    tl, tr = page["timeline"], page["traders"]
    whale_vol = sum(w["dollar"] or 0 for w in tl["whales"])
    crowd_vol = sum(d for d in tl["crowdRows"]["d"] if d is not None and math.isfinite(d))
    out = {"volume": tl["totalVolume"], "whale_bettors": len(tl["whales"]), "whale_volume": whale_vol,
           "crowd_volume": crowd_vol, "crowd_bettors": len(tl["crowdRows"]["t"]), "positions": tl["positions"],
           "start": tl["span"]["start"], "end": tl["span"]["end"], "events": tl["events"],
           "outcome": page["correctOutcome"]}
    if tr and tr["traders"]:
        total = sum(t["position"] for t in tr["traders"])
        susp = sum(t["position"] for t in tr["traders"] if t["suspicious"])
        out.update(total_whales=len(tr["traders"]), flagged=sum(1 for t in tr["traders"] if t["suspicious"]),
                   flagged_capital=susp / total * 100 if total > 0 else 0.0)
    return out


def assert_card_is_the_page(entry, page, where=""):
    c, p = card(entry), page_numbers(page)
    assert c["volume"] == p["volume"] and c["positions"] == p["positions"], where
    assert (c["start"], c["end"], c["events"], c["outcome"]) == (p["start"], p["end"], p["events"], p["outcome"]), where
    assert entry["whaleCount"] == p["whale_bettors"], (where, entry["whaleCount"], p["whale_bettors"])
    assert c["whales"] == p["whale_bettors"], (where, "card Whales", c["whales"], "Timeline Whale bettors",
                                               p["whale_bettors"])
    if page["traders"]:
        assert c["whales"] == p["total_whales"], (where, "card Whales", c["whales"], "Traders Total whales",
                                                  p["total_whales"])
        assert c["flagged"] == p["flagged"], (where, c["flagged"], p["flagged"])
        assert abs(c["flagged_capital"] - p["flagged_capital"]) < 0.005, (where, c["flagged_capital"],
                                                                         p["flagged_capital"])
        assert entry["flaggedWhaleCapitalPct"] == entry["pctSuspicious"], where
        # the same positions, not only as many: each timeline dot is a scored whale and the other way round
        dots = Counter((w["id"].lower(), round(w["dollar"], 4)) for w in page["timeline"]["whales"])
        rows = Counter((t["id"].lower(), round(t["position"], 4)) for t in page["traders"]["traders"])
        assert dots == rows, (where, dots - rows, rows - dots)
    # every position is a whale or the crowd, once (no position dropped from both, none counted twice)
    assert p["whale_bettors"] + p["crowd_bettors"] == p["positions"], (where, p["whale_bettors"], p["crowd_bettors"],
                                                                      p["positions"])
    assert abs(p["whale_volume"] + p["crowd_volume"] - p["volume"]) < 0.01 * max(1, p["positions"]), where
    # and the check `python3 -m backend.site check` runs on the live site finds nothing either
    assert export.card_problems(entry, page) == [], (where, export.card_problems(entry, page))


# ── a small market with every kind of big position ───────────────────────────

def wallet(i):
    return "0x" + f"{i:040x}"


def iso(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat()


def position(i, outcome, side, odds, dollars, t):
    return {"user_id": wallet(i), "eoa_address": "", "market_id": "0x" + "ab" * 32, "market_title": TITLE,
            "outcome": outcome, "side": side, "avg_odds": odds, "contracts": round(dollars / odds, 4),
            "dollar_amount": dollars, "win_status": "WIN" if outcome == "Yes" else "LOSS", "first_trade": iso(t),
            "last_trade": iso(t), "num_trades": 1}


EARLY, EXIT, SWEEP, LOSER = 50, 60, 70, 80
WHALES = list(range(41, 47))


def fixture_clean():
    """A clean frame (cleandata's columns) of a market that resolved Yes: 40 small positions, six whales late in
    the market, an early whale (an outlier in time), a winning-side SELL exit and a near-certain buy over the
    threshold, and a big bet on the losing side. The threshold is $1,000."""
    rows = []
    for i in range(1, 41):
        rows.append(position(i, "Yes" if i % 3 else "No", "SELL" if i % 4 == 0 else "BUY", 0.2 + (i % 7) / 10,
                             10.0 * i, T0 + (i % 9) * DAY + i * 60))
    for k, i in enumerate(WHALES):
        rows.append(position(i, "Yes", "BUY", 0.3 + k / 20, 2000.0 + 1000 * k, T0 + 7 * DAY + k * 7200))
    rows.append(position(EARLY, "Yes", "BUY", 0.33, 3000.0, T0 + 600))               # bought on the first day
    rows.append(position(EXIT, "Yes", "SELL", 0.9, 6000.0, T0 + 8 * DAY))             # sold Yes: no winning bet
    rows.append(position(SWEEP, "Yes", "BUY", 0.995, 9000.0, T0 + 9 * DAY))           # a resolution sweep
    rows.append(position(LOSER, "No", "BUY", 0.6, 5000.0, T0 + 8 * DAY + 3600))       # on the losing side
    rows.sort(key=lambda r: r["first_trade"])
    return A.frame(pd.DataFrame(rows).to_csv(index=False))


ENTRY = {"name": "fixture", "slug": "will-the-fixture-happen", "output": "Fixture", "correct_outcome": "Yes",
         "topic": "world"}


def totals_for(wallet_, cutoff):
    """A whale's history totals: wallets ending in an even digit are new accounts (flagged), the rest old ones."""
    new = int(wallet_[-1], 16) % 2 == 0
    return {"stake": 500.0 if new else 1_000_000.0, "txs": 2 if new else 400, "trades": 2 if new else 400,
            "capped": False}


def score_rows(clean, rows):
    """An insiders frame for the given clean rows, as scrape_insiders scores them."""
    out = [scrape_insiders.score_whale(row, totals_for(scrape_insiders.wallet_for(row),
                                                       scrape_insiders.whale_cutoff(row)))
           for _, row in rows.iterrows()]
    return A.frame(A.insiders_text(scrape_insiders.insiders_frame(out, TITLE)))


def build(clean, insiders):
    clean_csv = clean.to_csv(index=False)
    return A.build(ENTRY, clean_csv, A.insiders_text(insiders))


def ids(page_whales):
    return {w["id"] for w in page_whales}


# ── the tests ────────────────────────────────────────────────────────────────

def test_one_whale_set_for_the_card_the_timeline_and_the_traders():
    clean = fixture_clean()
    insiders = A.score(ENTRY, clean, totals_for)                       # what an add scores (add.export)
    index, page, _ = build(clean, insiders)
    assert_card_is_the_page(index, page, "fixture")
    on_timeline = ids(page["timeline"]["whales"])
    assert on_timeline == {wallet(i) for i in WHALES + [EARLY]}, sorted(on_timeline)
    assert wallet(EXIT) not in on_timeline and wallet(SWEEP) not in on_timeline and wallet(LOSER) not in on_timeline
    assert index["whaleCount"] == index["traderWhales"] == 7


def test_an_old_rule_insiders_file_shows_only_todays_whales():
    clean = fixture_clean()
    old = clean.copy()
    old_rule = (old["outcome"] == "Yes") & (old["dollar_amount"] >= 1000.0)  # the rule before November 2026
    insiders = score_rows(clean, clean[old_rule])
    assert len(insiders) == 9                                          # 6 whales, the early one, the exit, the sweep
    index, page, _ = build(clean, insiders)
    assert_card_is_the_page(index, page, "old rule")
    assert {t["id"] for t in page["traders"]["traders"]} == {wallet(i) for i in WHALES + [EARLY]}
    today = A.score(ENTRY, clean, totals_for)
    index2, page2, _ = build(clean, today)
    assert page2 == page and index2 == index                           # the same page as a file scored today


def test_a_whale_with_no_score_is_refused():
    clean = fixture_clean()
    insiders = A.score(ENTRY, clean, totals_for)
    short = insiders[insiders["user_id"] != wallet(WHALES[0])]
    try:
        build(clean, short)
    except ValueError as e:
        assert wallet(WHALES[0]) in str(e) and "fixture" in str(e), e
    else:
        raise AssertionError("a page with a whale its traders tab never scored was built")


def test_a_kalshi_card_carries_its_large_purchases():
    entry = dict(ENTRY, source="kalshi", url="https://kalshi.com/markets/kxfixture")
    clean = fixture_clean()
    header = A.insiders_text(A.score(ENTRY, clean, totals_for)).splitlines()[0] + "\n"
    index, page, _ = A.build(entry, clean.to_csv(index=False), header)
    assert_card_is_the_page(index, page, "kalshi")
    assert (index["source"], index["url"]) == (page["source"], page["url"]) == (entry["source"], entry["url"])
    whales = page["timeline"]["whales"]
    top = max(whales, key=lambda w: w["dollar"])
    assert index["topPurchase"] == {"dollars": 7000, "odds": top["odds"], "profit": top["profit"]}
    assert index["largePurchases"] == sum(w["dollar"] for w in whales) == 30000
    other = dict(index, topPurchase=dict(index["topPurchase"], profit=1))
    assert [p.split(":")[0] for p in export.card_problems(other, page)] == ["topPurchase"]
    none, _, _ = A.build(entry, clean[clean["dollar_amount"] < 1000].to_csv(index=False), header)
    assert none["topPurchase"] is None and none["largePurchases"] == 0
    assert not {"source", "url", "topPurchase", "largePurchases"} & set(build(clean, A.score(ENTRY, clean, totals_for))[0])


def git_text(ref, path):
    got = subprocess.run(["git", "-C", ROOT, "show", f"{ref}:{path}"], capture_output=True)
    return got.stdout.decode("utf-8") if got.returncode == 0 else None


def test_the_original_markets_card_is_their_page():
    markets = A.read_markets()
    if git_text(ORIGINALS_REF, f"data/{markets[0]['output']}_clean.csv") is None:
        print(f"SKIP test_the_original_markets_card_is_their_page: git has no {ORIGINALS_REF} branch")
        return
    for m in markets:
        clean, insiders = (git_text(ORIGINALS_REF, f"data/{m['output']}{s}.csv") for s in ("_clean", "_insiders"))
        index, page, _ = A.build(m, clean, insiders)                   # what backend.site originals builds
        index = json.loads(json.dumps(index))
        assert_card_is_the_page(index, page, m["name"])
        df = A.frame(clean)
        threshold = scrape_insiders.whale_threshold(df["dollar_amount"].sum())
        winner = df["outcome"].astype(str).str.lower() == m["correct_outcome"].lower()
        big = df[winner & (df["dollar_amount"] >= threshold) & ~df["user_id"].isin(m.get("highlightedUsers", {}))]
        exits = big[big["side"].astype(str).str.upper() != "BUY"]
        sweeps = big[(big["side"].astype(str).str.upper() == "BUY") & (big["avg_odds"] >= 0.99)]
        dots = Counter((w["id"].lower(), round(w["dollar"], 4)) for w in page["timeline"]["whales"])
        for _, r in pd.concat([exits, sweeps]).iterrows():
            assert dots[(r["user_id"].lower(), round(r["dollar_amount"], 4))] == 0 or \
                ((df["user_id"] == r["user_id"]) & (df["dollar_amount"] == r["dollar_amount"])).sum() > 1, \
                (m["name"], "a SELL exit or near-certain buy on the timeline", r["user_id"], r["dollar_amount"])


if __name__ == "__main__":
    run_checks(globals())
