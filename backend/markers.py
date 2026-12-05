"""
Visitors' markers on the main page's timelines, for the owner: a market's markers with their ids, and one removed
for everyone, the way its author's undo removes it, whoever added it and however long ago (the Worker's
GET /api/job/markers and DELETE /api/job/markers/<id>, behind the job token). It reads WATCHLIST_API_URL and
WATCHLIST_JOB_TOKEN as the job does (the environment, then ../.env), like backend.status.

    python3 -m backend.markers list MARKET     MARKET's markers by time: id, time (Eastern), label, when added
    python3 -m backend.markers delete ID       remove marker ID from its timeline, for everyone

MARKET is the market's name in markets.json, as its page's address names it (#/m/usiran).
"""
import argparse
import re
import sys
import urllib.parse
from datetime import datetime, timezone

from backend import contract as C
from watchlist import sync

MARKET = re.compile(r"^[a-z0-9_-]{1,40}$")                                          # the Worker's MARKET_NAME
MARKER_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def when(t):
    """A marker's time as its timeline shows it: t is the US/Eastern wall clock read as UTC ("Feb 28 2026 01:15 ET")."""
    return datetime.fromtimestamp(int(t), timezone.utc).strftime("%b %d %Y %H:%M") + " ET"


def lines(doc):
    """GET /api/job/markers's answer as lines of plain text: a heading, then one line per marker."""
    ms = doc.get("markers") or []
    head = f"{doc.get('market')}: {len(ms)} marker{'' if len(ms) == 1 else 's'}"
    if not doc.get("listed"):
        head += " (not a market on the main page)"
    added = lambda e: C.toronto(e).strftime("%b %d %H:%M") if e else "-"  # noqa: E731
    return [head] + [f"  {m['id']}  {when(m['t'])}  \"{m['label']}\"  (added {added(m.get('created_at'))})" for m in ms]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Visitors' markers on the main page's timelines.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="a market's markers, with their ids").add_argument(
        "market", help="the market's name in markets.json")
    sub.add_parser("delete", help="remove one marker for everyone").add_argument(
        "id", help="the marker's id, from list")
    args = ap.parse_args(argv)
    if args.cmd == "list" and not MARKET.fullmatch(args.market):
        print(f"markers list: {args.market!r} is not a market's name (lowercase letters, digits, - and _)",
              file=sys.stderr)
        return 2
    marker_id = args.id.strip().lower() if args.cmd == "delete" else None
    if args.cmd == "delete" and not MARKER_ID.fullmatch(marker_id):
        print(f"markers delete: {args.id!r} is not a marker's id (python3 -m backend.markers list MARKET shows them)",
              file=sys.stderr)
        return 2
    c = sync.client()
    if c is None:
        print(sync.NO_API, file=sys.stderr)
        return 1
    try:
        if args.cmd == "list":
            doc = c.request("GET", "/api/job/markers?" + urllib.parse.urlencode({"market": args.market}))
            print("\n".join(lines(doc)))
        else:
            m = c.request("DELETE", f"/api/job/markers/{marker_id}")["marker"]
            print(f"Removed \"{m['label']}\" ({when(m['t'])}) from {m['market']}'s timeline, for everyone.")
    except sync.ApiError as e:
        print(f"markers {args.cmd}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
