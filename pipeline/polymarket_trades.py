#!/usr/bin/env python3
"""
One row of the pipeline's raw trade CSV (format_row, from a v1-shaped fill: polymarket_api.as_v1), the shape
cleandata reads. add_market.Fills builds a market's rows with it.
"""
import json
from datetime import datetime, timezone


def get_win_status(market, outcome_index):
    if not market.get("closed"):
        return "UNRESOLVED"
    try:
        prices = json.loads(market.get("outcomePrices", "[]"))
        return "WIN" if prices[int(outcome_index)] == "1" else "LOSS"
    except (IndexError, ValueError, TypeError):
        return "UNRESOLVED"


def format_row(activity, market, eoa_address=""):
    ts = int(activity["timestamp"])
    return {
        "user_id":          activity["proxyWallet"],
        "eoa_address":      eoa_address,
        "side":             activity.get("side", ""),
        "market_id":        market.get("conditionId", ""),
        "market_title":     market.get("question", ""),
        "outcome":          activity.get("outcome", ""),
        "odds":             round(float(activity.get("price", 0)), 6),
        "contracts":        round(float(activity.get("size", 0)), 4),
        "dollar_amount":    round(float(activity.get("usdcSize", 0)), 4),
        "win_status":       get_win_status(market, activity.get("outcomeIndex", 0)),
        "timestamp":        datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
        "transaction_hash": activity.get("transactionHash", ""),
    }
