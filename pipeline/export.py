#!/usr/bin/env python3
"""
Export the analysis behind VisualizeBetTiming.py and VisualizeInsiders.py (the
original Dash apps, on the original-project branch) as JSON for the web
dashboard (web/). Every calculation here mirrors the Dash apps line for line so
the numbers on the site match the Python output, except which positions are
whales (below).

    python3 -m pipeline.export   # data/*.csv -> web/public/data/ (CSVs from the original-project branch)

Outputs
    data/index.json              one entry per market (+ ranking fields)
    data/markets/<name>.json     timeline + traders for one market

Timestamps are exported as epoch seconds of the US/Eastern wall clock read as
if it were UTC (the Dash apps plot naive Eastern times). The frontend formats
them with UTC formatters so every viewer sees Eastern time.

One whale set per market (prepare_market, scrape_insiders.whale_set): the
timeline's whales, the traders panel's rows and the index entry's counts are
the same positions, so the main page's card and the market's page always show
the same numbers. Until November 2026 the timeline kept the Dash app's own
rule (every winning-side position over the threshold, SELL exits and
near-certain buys included, less the early ones an IQR filter on first-trade
time left out) while the traders panel showed whatever the insiders file
held; the card and the page disagreed on most markets.

export_one also takes a market's clean and insiders frames in memory (an
added market's steps, backend/add_steps.py), giving the same page as from
the files.
"""
import json
import math
import os
import time
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from pipeline import scrape_insiders

MARKETS_FILE = "markets.json"
OUT_DIR = os.path.join("web", "public", "data")

EASTERN = ZoneInfo("America/New_York")
EPOCH = pd.Timestamp("1970-01-01")

# Must match VisualizeInsiders.py / scrape_insiders.py
PERCENT_VOLUME = 80.0
FIRST_X_TRADES = 10
ODDS_ROLLING_WINDOW = 12

# Values are exported at the CSVs' own precision (4 dp). Rounding to cents
# here made the site round twice (and sums of ~34k cent-rounded rows drift
# across a whole-dollar boundary), so tiles and hovers differed from Dash by $1.
DP = 4


def to_secs(series):
    """Naive (Eastern wall clock) datetimes -> integer epoch seconds."""
    return ((series - EPOCH) // pd.Timedelta(seconds=1)).astype("int64")


def ts_secs(ts):
    return int((ts - EPOCH) // pd.Timedelta(seconds=1))


def page_time(when):
    """An ISO time (no offset: UTC) the way a page carries its times (a timeline whale's t): epoch seconds of its
    US/Eastern wall clock read as if it were UTC."""
    return ts_secs(pd.to_datetime(str(when), utc=True).tz_convert(EASTERN).tz_localize(None))


def r(x, nd=DP):
    """Round for JSON; NaN/inf -> None."""
    if x is None:
        return None
    x = float(x)
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd)


def js_fixed(x, digits):
    """What JS `x.toFixed(digits)` shows (Plotly's d3-format and the site's
    formatters): the exact binary value, ties away from zero."""
    return Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def rs(x, shown, nd=DP):
    """Round like r(), unless that would change the value as displayed with
    `shown` decimals; then keep full precision. Derived floats such as
    0.4015 * 100 = 40.150000000000006 show as 40.2 in Dash, but 40.15 shows
    as 40.1."""
    v = r(x, nd)
    if v is None or js_fixed(v, shown) == js_fixed(float(x), shown):
        return v
    return float(x)


def parse_market_time(s):
    return pd.to_datetime(s, format="%Y-%m-%d-%H:%M")


# ── Timeline (VisualizeBetTiming.py) ─────────────────────────────────────────

def get_net_profit(row):
    stake = float(row["dollar_amount"])
    if "contracts" in row and pd.notnull(row["contracts"]):
        payout = float(row["contracts"])
    else:
        implied_odds = float(row["avg_odds"])
        if implied_odds > 1:
            implied_odds = implied_odds / 100.0
        if implied_odds <= 0.001:
            implied_odds = 0.001
        payout = stake / implied_odds
    return max(0.0, payout - stake)


def prepare_market(m, data_dir="data", df=None):
    """Load one market's clean CSV (or take its frame, df: not changed) and
    compute everything the timeline, the traders panel and the ranking
    fields share: the whale threshold, the winner mask, the market's whale
    set (scrape_insiders.whale_set: the positions its insiders file scores,
    with the per-whale profit) and the crowd (every other position). Each
    position is a whale or the crowd, once."""
    if df is None:
        df = pd.read_csv(os.path.join(data_dir, f"{m['output']}_clean.csv"))
    else:
        df = df.copy()
    # Raw ISO strings: the join key back to _insiders.csv (target_trade_time).
    df["first_trade_raw"] = df["first_trade"].astype(str)
    for col in ("first_trade", "last_trade"):
        df[col] = (pd.to_datetime(df[col], utc=True)
                     .dt.tz_convert(EASTERN)
                     .dt.tz_localize(None))
    market_title = df["market_title"].iloc[0] if "market_title" in df.columns else m["name"]
    highlighted = m.get("highlightedUsers", {})

    # Whale / crowd split: the whales scrape_insiders scores (select_whales), no other rule
    total_vol = df["dollar_amount"].sum()
    threshold = scrape_insiders.whale_threshold(total_vol)

    correct_outcome = m.get("correct_outcome")
    if correct_outcome and "outcome" in df.columns and "win_status" in df.columns:
        # The clean file carries Gamma's resolution as win_status; a
        # correct_outcome that contradicts it would put the losing side on
        # the site (superbowl was configured that way once). scrape_insiders
        # refuses to score such a market; the export only warns.
        won = {str(o).lower() for o in df.loc[df["win_status"].astype(str).str.upper() == "WIN", "outcome"].unique()}
        if won and correct_outcome.lower() not in won:
            print(f"  ! {m['name']}: markets.json correct_outcome={correct_outcome!r} but the clean file marks "
                  f"{sorted(won)} as WIN; the whales below are on the losing side")
    df["is_winner"] = scrape_insiders.winner_mask(df, correct_outcome)
    in_set, _, _ = scrape_insiders.whale_set(df, threshold, highlighted)
    whales = df[in_set].copy()
    crowd = df[~in_set].copy()

    whales["display_dollar"] = whales.apply(
        lambda row: float(row["contracts"]) * float(row["avg_odds"])
        if row["user_id"] in highlighted and float(row["dollar_amount"]) == 0
        else float(row["dollar_amount"]),
        axis=1,
    ) if len(whales) else pd.Series(dtype=float)
    whales["win_amount"] = whales.apply(
        lambda row: get_net_profit(row) if row.get("is_winner", True) else 0.0,
        axis=1,
    ) if len(whales) else pd.Series(dtype=float)

    df_winners = df[df["is_winner"]]
    winner_profit = df_winners.apply(get_net_profit, axis=1) if len(df_winners) else pd.Series(dtype=float)
    total_market_winnings = float(winner_profit.sum())

    return SimpleNamespace(
        m=m,
        df=df,
        market_title=market_title,
        highlighted=highlighted,
        total_vol=total_vol,
        threshold=threshold,
        whales=whales,
        crowd=crowd,
        df_winners=df_winners,
        winner_profit=winner_profit,
        total_market_winnings=total_market_winnings,
    )


def build_timeline(prep):
    m, df = prep.m, prep.df
    market_title, highlighted = prep.market_title, prep.highlighted

    # Odds line: "No" trades flipped so everything is event probability
    odds_t, odds_pct = [], []
    if "avg_odds" in df.columns:
        p = pd.to_numeric(df["avg_odds"], errors="coerce")
        if p.max(skipna=True) and p.max(skipna=True) > 1.0:
            p = p / 100.0
        p = p.clip(lower=0.0, upper=1.0)
        if "outcome" in df.columns:
            out = df["outcome"].astype(str).str.strip().str.lower()
            is_no = out.eq("no") | out.str.startswith("no ")
            p = pd.Series(np.where(is_no, 1.0 - p, p), index=df.index)
        tmp = pd.DataFrame({
            "odds_time": df["first_trade"].dt.floor("min"),
            "odds_pct": p * 100.0,
        }).dropna(subset=["odds_time", "odds_pct"])
        if len(tmp):
            odds_line = (tmp.groupby("odds_time")["odds_pct"].median()
                            .reset_index().sort_values("odds_time"))
            odds_line["odds_pct"] = (odds_line["odds_pct"]
                                     .rolling(window=ODDS_ROLLING_WINDOW, min_periods=1, center=True)
                                     .median())
            odds_t = to_secs(odds_line["odds_time"]).tolist()
            odds_pct = [rs(v, 1) for v in odds_line["odds_pct"]]

    total_vol, threshold = prep.total_vol, prep.threshold
    whales, crowd = prep.whales, prep.crowd
    df_winners, winner_profit = prep.df_winners, prep.winner_profit
    total_market_winnings = prep.total_market_winnings

    crowd["hour"] = crowd["first_trade"].dt.floor("h")
    hourly = crowd.groupby("hour")["dollar_amount"].sum().reset_index(name="vol")
    hourly["avg"] = hourly["vol"].rolling(6, min_periods=1, center=True).mean()

    events = []
    for k, v in m.get("importantDates", {}).items():
        try:
            events.append({"t": ts_secs(parse_market_time(k)), "label": v})
        except Exception:
            pass
    events.sort(key=lambda e: e["t"])

    time_ranges = []
    for label, spec in m.get("timeRanges", {}).items():
        try:
            time_ranges.append({
                "label": label,
                "start": ts_secs(parse_market_time(spec["start"])),
                "end": ts_secs(parse_market_time(spec["end"])),
            })
        except Exception:
            continue
    labels = [tr["label"] for tr in time_ranges]
    default_range = "Total" if "Total" in labels else (labels[0] if labels else None)

    whale_rows = []
    if len(whales):
        wt = to_secs(whales["first_trade"])
        for (_, row), t in zip(whales.iterrows(), wt):
            uid = row["user_id"]
            whale_rows.append({
                "id": uid,
                "label": highlighted.get(uid),
                "t": int(t),
                "dollar": rs(row["dollar_amount"], 0),
                "display": rs(row["display_dollar"], 0),
                "odds": r(row["avg_odds"]),
                "profit": rs(row["win_amount"], 0),
                "contracts": rs(row["contracts"], 0),
                "outcome": str(row["outcome"]),
                "hedged": bool(uid in highlighted and float(row["dollar_amount"]) == 0),
            })

    return market_title, {
        "threshold": rs(threshold, 0),
        "totalVolume": rs(total_vol, 0),
        "totalMarketWinnings": rs(total_market_winnings, 0),
        "whales": whale_rows,
        "crowdHourly": {
            "t": to_secs(hourly["hour"]).tolist(),
            "vol": [rs(v, 0) for v in hourly["vol"]],
            "avg": [rs(v, 0) for v in hourly["avg"]],
        },
        "odds": {"t": odds_t, "pct": odds_pct},
        "events": events,
        "timeRanges": time_ranges,
        "defaultRange": default_range,
        "crowdRows": {
            "t": to_secs(crowd["first_trade"]).tolist(),
            "d": [r(v) for v in crowd["dollar_amount"]],
        },
        "winnerRows": {
            "t": to_secs(df_winners["first_trade"]).tolist(),
            "p": [r(v) for v in winner_profit],
        },
        "span": {
            "start": ts_secs(df["first_trade"].min()),
            "end": ts_secs(df["first_trade"].max()),
        },
        "positions": int(len(df)),
    }


# ── Traders (VisualizeInsiders.py) ───────────────────────────────────────────

CATEGORY_KEYS = ["normal", "newAccount", "concentration", "critical"]
CATEGORY_RANK = {k: i for i, k in enumerate(CATEGORY_KEYS)}


def categorize(row):
    if row["is_first_x"] and row["Is_percent"]:
        return "critical"
    if row["is_first_x"]:
        return "newAccount"
    if row["Is_percent"]:
        return "concentration"
    return "normal"


def load_insiders(m, data_dir="data", df=None):
    """One row per whale position scored by scrape_insiders.py (a wallet can
    have several rows in one market), from the file or its frame (df: not
    changed). None when it holds no whale rows (a small market scores
    nobody: the file is a header only, or, from older runs, a lone
    market_title column), so the market exports without a traders panel
    instead of failing the build."""
    path = os.path.join(data_dir, f"{m['output']}_insiders.csv")
    df = pd.read_csv(path) if df is None else df.copy()
    if "user_id" not in df.columns or df.empty:
        print(f"  ! {path}: no whale rows; exporting {m['name']} without traders")
        return None
    df["category"] = df.apply(categorize, axis=1)
    return df


def _position_keys(users, times, stakes):
    """One key per whale position, the same in the clean file and in the insiders file: the wallet (lower case),
    its first trade's epoch second (None when unreadable) and its stake to 6 dp (None when missing)."""
    when = pd.to_datetime(pd.Series(list(times), dtype=object), utc=True, format="ISO8601", errors="coerce")
    stake = pd.to_numeric(pd.Series(list(stakes), dtype=object), errors="coerce").round(6)
    return [(str(u).strip().lower(), None if pd.isna(t) else int(t.timestamp()), None if pd.isna(s) else float(s))
            for u, t, s in zip(users, when, stake)]


def scored_rows(prep, insiders):
    """The insiders rows of the market's whale set (prep.whales), in the insiders file's order: the traders panel
    and the ranking fields show the scores of exactly the whales the timeline plots. A file scored under an older
    whale rule (the 7 original markets' files also hold winning-side SELL rows and near-certain buys) keeps the
    rows of today's set only. A row is matched to its whale by wallet, first trade and stake. None when there are
    no insiders rows or none of them is a whale. Raises ValueError when a whale has no row: its page would count
    a whale the traders panel never scored."""
    if insiders is None:
        return None
    w = prep.whales
    want = Counter(_position_keys(w["user_id"], w["first_trade_raw"], w["dollar_amount"]))
    keep = []
    for k in _position_keys(insiders["user_id"], insiders["target_trade_time"], insiders["market_position"]):
        keep.append(want[k] > 0)
        if keep[-1]:
            want[k] -= 1
    missing = [k for k, n in want.items() for _ in range(n)]
    if missing:
        u, t, s = missing[0]
        first = f"{u} (first trade {pd.Timestamp(t, unit='s', tz='UTC').isoformat() if t is not None else '?'}, ${s})"
        raise ValueError(f"{prep.m['name']}: {len(missing)} of its {len(w)} whales have no row in its insiders file, "
                         f"{first} the first; score the market again before building its page")
    rows = insiders[keep]
    return rows if len(rows) else None


def spectrum_key(user_id, trade_time):
    """A whale row's key in a rubric page part (backend/rubric/pipeline.page_key): "<user_id>@<epoch>"."""
    return f"{str(user_id).lower()}@{int(pd.to_datetime(trade_time, utc=True).timestamp())}"


def build_traders(df, spectrum=None):
    """The traders panel. spectrum: the wallet rubric's page part (backend/rubric/pipeline.page_part:
    {"version", "rubric", "whales": {key: fields}}); with it the panel carries traders.rubric and each scored
    row its traders[i].spectrum, next to today's fields."""
    df = df.copy()

    # calculate_network_metrics — same seeded jitter as the Dash app
    vol_factor = (df["portfolio_concentration"] / 100.0) * 50
    history_factor = np.maximum(0, (10 - df["prior_bet_count"]) / 10.0) * 50
    df["risk_score"] = vol_factor + history_factor
    np.random.seed(42)
    base_radius = 110 - df["risk_score"]
    df["radius"] = base_radius + np.random.uniform(-4, 4, len(df))
    df["theta_rad"] = df["user_id"].apply(lambda x: int(x[2:8], 16) % 360) * (np.pi / 180)
    df["x"] = df["radius"] * np.cos(df["theta_rad"])
    df["y"] = df["radius"] * np.sin(df["theta_rad"])

    total_vol = df["market_position"].sum()
    suspicious_df = df[df["is_suspicious"] == True]  # noqa: E712 (matches Dash app)
    suspicious_vol = suspicious_df["market_position"].sum()
    pct_suspicious = (suspicious_vol / total_vol * 100) if total_vol > 0 else 0

    traders = []
    for _, row in df.iterrows():
        traders.append({
            "id": row["user_id"],
            "position": rs(row["market_position"], 0),
            "lifetime": rs(row["lifetime_portfolio"], 0),
            "priorBets": int(row["prior_bet_count"]),
            "concentration": rs(row["portfolio_concentration"], 1),
            "isFirstX": bool(row["is_first_x"]),
            "isPercent": bool(row["Is_percent"]),
            "suspicious": bool(row["is_suspicious"]),
            "category": row["category"],
            "riskScore": r(row["risk_score"], 3),
            "x": r(row["x"], 3),
            "y": r(row["y"], 3),
        })

    title = None
    if "market_title" in df.columns and pd.notnull(df["market_title"].iloc[0]):
        title = str(df["market_title"].iloc[0])

    out = {
        "totalVolume": rs(total_vol, 0),
        "suspiciousVolume": rs(suspicious_vol, 0),
        "pctSuspicious": rs(pct_suspicious, 1),
        "totalWhales": int(len(df)),
        "flaggedAccounts": int(len(suspicious_df)),
        "thresholds": {"firstX": FIRST_X_TRADES, "percentVolume": PERCENT_VOLUME},
        "traders": traders,
    }
    if spectrum and spectrum.get("whales"):
        scored = spectrum["whales"]
        for tr, (_, row) in zip(traders, df.iterrows()):
            got = scored.get(spectrum_key(row["user_id"], row["target_trade_time"]))
            if got is not None:
                tr["spectrum"] = got
        out["rubric"] = spectrum["rubric"]
    return title, out


def spectrum_summary(traders, prep=None):
    """The index entry's part of a scored market (the site's IndexSpectrum): the rubric's name and version, its
    bands lowest first with the scored whales' count and stake (USD) in each, and, with prep, the net profit of
    the timeline whales whose wallet sits in a flagged band (flaggedWinnings, like the index's own). None when
    no trader is scored."""
    rubric = (traders or {}).get("rubric")
    rows = [t for t in (traders or {}).get("traders") or [] if t.get("spectrum")]
    if not rubric or not rows:
        return None
    count = {b["id"]: 0 for b in rubric["bands"]}
    stake = {b["id"]: 0.0 for b in rubric["bands"]}
    for t in rows:
        band = t["spectrum"]["band"]
        if band in count:
            count[band] += 1
            stake[band] += t["position"] or 0.0
    out = {
        "name": rubric["name"],
        "version": rubric["version"],
        "bands": [{"id": b["id"], "label": b["label"], "color": b["color"], "flagged": bool(b.get("flagged")),
                   "count": count[b["id"]], "stake": rs(stake[b["id"]], 0)} for b in rubric["bands"]],
    }
    if prep is not None:
        flagged = {b["id"] for b in rubric["bands"] if b.get("flagged")}
        ids = {str(t["id"]).lower() for t in rows if t["spectrum"]["band"] in flagged}
        w = prep.whales
        won = float(w.loc[_lower_ids(w["user_id"]).isin(ids), "win_amount"].sum()) if len(w) else 0.0
        total = prep.total_market_winnings
        out["flaggedWinnings"] = rs(won, 0)
        out["flaggedWinningsPct"] = rs(won / total * 100.0, 1) if total > 0 else None
    return out


# ── Home-page card preview (downsampled; display only) ───────────────────────

PREVIEW_ODDS_BINS = 160
PREVIEW_CROWD_BINS = 72
PREVIEW_WHALES = 48


def _bin_index(t, start, end, n):
    if end <= start:
        return 0
    return min(n - 1, max(0, int((t - start) / (end - start) * n)))


def build_preview(timeline, traders):
    start, end = timeline["span"]["start"], timeline["span"]["end"]

    # Odds: median per equal-width time bin
    bins = [[] for _ in range(PREVIEW_ODDS_BINS)]
    for t, p in zip(timeline["odds"]["t"], timeline["odds"]["pct"]):
        if p is not None:
            bins[_bin_index(t, start, end, PREVIEW_ODDS_BINS)].append((t, p))
    odds = []
    for b in bins:
        if b:
            ts = [x[0] for x in b]
            odds.append([int(np.median(ts)), r(float(np.median([x[1] for x in b])), 1)])

    # Crowd: hourly volume summed per bin
    crowd = [0.0] * PREVIEW_CROWD_BINS
    for t, v in zip(timeline["crowdHourly"]["t"], timeline["crowdHourly"]["vol"]):
        crowd[_bin_index(t, start, end, PREVIEW_CROWD_BINS)] += v or 0.0
    width = (end - start) / PREVIEW_CROWD_BINS if end > start else 0
    crowd = [[int(start + i * width), r(v, 0)] for i, v in enumerate(crowd)]

    # Whales: the biggest positions plus every highlighted user
    whales = sorted(timeline["whales"], key=lambda w: w["display"] or 0, reverse=True)
    keep = whales[:PREVIEW_WHALES] + [w for w in whales[PREVIEW_WHALES:] if w["label"]]
    keep.sort(key=lambda w: w["display"] or 0)  # small first, big drawn on top
    whale_pts = [{"t": w["t"], "v": w["display"], "hi": bool(w["label"])} for w in keep]

    flag_mix = None
    if traders:
        flag_mix = {k: 0.0 for k in CATEGORY_KEYS}
        for tr in traders["traders"]:
            flag_mix[tr["category"]] += tr["position"] or 0.0
        flag_mix = {k: r(v) for k, v in flag_mix.items()}

    return {"odds": odds, "crowd": crowd, "whales": whale_pts, "flagMix": flag_mix}


# ── Ranking fields (home page "how suspicious does it look") ─────────────────

def _lower_ids(series):
    return series.astype(str).str.lower()


def build_ranking(prep, insiders, traders):
    """Per-market suspicion summary for index.json. insiders: the whale set's scored rows (scored_rows), traders:
    build_traders' panel of them."""
    named = len(prep.highlighted)
    if insiders is None:
        return {
            "flaggedWinnings": None,
            "flaggedWinningsPct": None,
            "flaggedWhaleCapitalPct": None,
            "namedWallets": named,
        }

    flagged_ids = set(_lower_ids(insiders.loc[insiders["is_suspicious"] == True, "user_id"]))  # noqa: E712

    # Net profit of the market's whales (the dots on the chart) that belong to
    # a flagged wallet — the same per-whale `profit` the site shows.
    w = prep.whales
    if len(w):
        flagged_win = float(w.loc[_lower_ids(w["user_id"]).isin(flagged_ids), "win_amount"].sum())
    else:
        flagged_win = 0.0
    total_win = prep.total_market_winnings
    pct = (flagged_win / total_win * 100.0) if total_win > 0 else None

    return {
        "flaggedWinnings": rs(flagged_win, 0),
        "flaggedWinningsPct": rs(pct, 1) if pct is not None else None,
        # the traders panel's own Flagged capital, not worked out a second time
        "flaggedWhaleCapitalPct": traders["pctSuspicious"],
        "namedWallets": named,
    }


# ── The card against the page (python3 -m backend.site check, the tests) ─────

def card_problems(entry, page):
    """Each thing a market's index entry (its card on the main page, its page header before the page loads, the
    home page's sort keys) says that its page (markets/<name>.json) doesn't, the page's figures computed the way
    the site computes them: the Timeline tab's whale bettors and crowd (web/src/views/timeline/stats.ts, no
    range), the Flagged traders tab's tiles (web/src/views/traders/model.ts), the card's preview (build_preview of
    the page's own timeline and traders), the flagged winnings (the net profit of the page's whales whose wallet is
    flagged) and, when scored, the Insider score's band counts. One line per difference; [] when they agree."""
    out = []
    tl, tr = page.get("timeline") or {}, page.get("traders")

    def differ(what, card, here):
        out.append(f"{what}: card {card!r}, page {here!r}")

    span = tl.get("span") or {}
    for what, key, here in (("title", "title", page.get("title")), ("outcome", "correctOutcome", page.get("correctOutcome")),
                            ("first trade", "start", span.get("start")), ("last trade", "end", span.get("end")),
                            ("volume", "totalVolume", tl.get("totalVolume")), ("positions", "positions", tl.get("positions")),
                            ("events", "events", tl.get("events"))):
        if entry.get(key) != here:
            differ(what, entry.get(key), here)
    dots = tl.get("whales") or []
    for key in ("whaleCount", "traderWhales"):
        if entry.get(key) is not None and entry[key] != len(dots):
            differ(f"{key} (the Timeline tab's whale bettors)", entry[key], len(dots))
    crowd = len((tl.get("crowdRows") or {}).get("t") or [])
    if len(dots) + crowd != tl.get("positions"):
        out.append(f"page: {len(dots)} whales and {crowd} crowd positions of {tl.get('positions')} positions")
    rows = (tr or {}).get("traders") or []
    if rows:
        whales = entry.get("traderWhales") if entry.get("traderWhales") is not None else entry.get("whaleCount")
        flagged = [t for t in rows if t.get("suspicious")]
        total = sum(t.get("position") or 0 for t in rows)
        capital = sum(t.get("position") or 0 for t in flagged) / total * 100 if total > 0 else 0.0
        ids = {str(t["id"]).lower() for t in flagged}
        won = sum(w.get("profit") or 0 for w in dots if str(w["id"]).lower() in ids)
        winnings = tl.get("totalMarketWinnings") or 0
        pct = won / winnings * 100 if winnings > 0 else None
        if whales != len(rows):
            differ("whales (the Flagged traders tab's total)", whales, len(rows))
        if entry.get("flaggedAccounts") != len(flagged):
            differ("flagged accounts", entry.get("flaggedAccounts"), len(flagged))
        for key in ("pctSuspicious", "flaggedWhaleCapitalPct"):
            if entry.get(key) is None or abs(entry[key] - capital) > 0.005:
                differ(f"flagged capital % ({key})", entry.get(key), round(capital, 4))
        if entry.get("flaggedWinnings") is None or abs(entry["flaggedWinnings"] - won) > 0.5:
            differ("flagged winnings", entry.get("flaggedWinnings"), round(won, 4))
        got = entry.get("flaggedWinningsPct")
        if (got is None) != (pct is None) or (pct is not None and abs(got - pct) > 0.05):
            differ("flagged winnings %", got, None if pct is None else round(pct, 4))
    else:
        for key in ("traderWhales", "flaggedAccounts", "pctSuspicious"):
            if entry.get(key) is not None:
                differ(key, entry[key], "no Flagged traders tab")
    if tl and entry.get("preview") != build_preview(tl, tr):
        out.append("preview: the card's chart is not drawn from the page's timeline")
    bands = {b["id"]: b["count"] for b in (entry.get("spectrum") or {}).get("bands") or [] if b.get("count")}
    scored = {}
    for t in rows:
        if t.get("spectrum"):
            scored[t["spectrum"]["band"]] = scored.get(t["spectrum"]["band"], 0) + 1
    if bands != scored:
        differ("Insider score whales by band", bands, scored)
    return out


# ── Main ─────────────────────────────────────────────────────────────────────

def export_one(m, data_dir="data", clean=None, insiders=None, spectrum=None):
    """One market's index.json entry and its markets/<name>.json payload, from
    <data_dir>/<Output>_clean.csv and, when it is there, _insiders.csv; or,
    with clean (a frame read from the clean CSV, as pd.read_csv reads it),
    from that and insiders (the insiders frame, None when it has none). "Add
    to main page" builds an added market's page this way (add_market.py).
    spectrum: the wallet rubric's page part for this market (build_traders);
    the index entry then carries "spectrum" (spectrum_summary). Raises
    ValueError when a whale of the market has no row in its insiders file
    (scored_rows)."""
    if clean is not None:
        prep = prepare_market(m, df=clean)
        insiders = load_insiders(m, data_dir, df=insiders) if insiders is not None else None
    else:
        prep = prepare_market(m, data_dir)
        insiders = None
        if os.path.exists(os.path.join(data_dir, f"{m['output']}_insiders.csv")):
            insiders = load_insiders(m, data_dir)
    insiders = scored_rows(prep, insiders)

    title, timeline = build_timeline(prep)
    traders = None
    if insiders is not None:
        t_title, traders = build_traders(insiders, spectrum)
        title = title or t_title
        if traders["totalWhales"] != len(timeline["whales"]):         # scored_rows makes them one set
            raise ValueError(f"{m['name']}: {traders['totalWhales']} scored whales but {len(timeline['whales'])} "
                             f"on the timeline")

    payload = {
        "name": m["name"],
        "title": str(title),
        "slug": m["slug"],
        "correctOutcome": m.get("correct_outcome"),
        "timeline": timeline,
        "traders": traders,
    }
    entry = {
        "name": m["name"],
        "title": str(title),
        "slug": m["slug"],
        "correctOutcome": m.get("correct_outcome"),
        "start": timeline["span"]["start"],
        "end": timeline["span"]["end"],
        "totalVolume": timeline["totalVolume"],
        "positions": timeline["positions"],
        # The market's whales (the timeline's dots, the Timeline tab's "Whale bettors").
        "whaleCount": len(timeline["whales"]),
        # The same whales as the traders panel scores them (its "Total whales"): the set flaggedAccounts and
        # pctSuspicious are computed over. Equal to whaleCount; None when the market has no scores.
        "traderWhales": traders["totalWhales"] if traders else None,
        "flaggedAccounts": traders["flaggedAccounts"] if traders else None,
        "pctSuspicious": traders["pctSuspicious"] if traders else None,
        "events": timeline["events"],
        "preview": build_preview(timeline, traders),
        **build_ranking(prep, insiders, traders),
    }
    summary = spectrum_summary(traders, prep)
    if summary is not None:
        entry["spectrum"] = summary
    return entry, payload


def page_bytes(payload):
    """A market's page as this script writes markets/<name>.json, byte for byte."""
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def main():
    t0 = time.perf_counter()
    with open(MARKETS_FILE) as f:
        markets = json.load(f)

    os.makedirs(os.path.join(OUT_DIR, "markets"), exist_ok=True)

    index = []
    for m in markets:
        clean_csv = f"data/{m['output']}_clean.csv"
        if not os.path.exists(clean_csv):
            print(f"  skip {m['name']}: {clean_csv} missing")
            continue
        entry, payload = export_one(m)
        path = os.path.join(OUT_DIR, "markets", f"{m['name']}.json")
        with open(path, "wb") as f:
            f.write(page_bytes(payload))
        index.append(entry)
        print(f"  ✓ {m['name']:<10} {os.path.getsize(path) / 1024:>7.0f} KB  {entry['title']}")

    with open(os.path.join(OUT_DIR, "index.json"), "w") as f:
        json.dump({"markets": index}, f, separators=(",", ":"), allow_nan=False)
    print(f"Exported {len(index)} market(s) to {OUT_DIR}/")

    print(f"Done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
