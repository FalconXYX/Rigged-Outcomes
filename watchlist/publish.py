"""
The Watchlist's two lists published to the site's data (docs/BACKEND.md):
site:closed.json and site:open.json in the database, byte for
byte, which the Worker serves at /api/data/closed.json and
/api/data/open.json. The daily run's publish steps (watchlist.steps) put
them as they make them; nothing is written to web/public/data and no site
build is needed.
"""
from watchlist.common import local_iso, log, now_epoch


def put_list(c, name, data, made_at=None, by="vercel"):
    """Publish a list's bytes as site:<name>.json (backend.site.put_list); returns the new head."""
    from backend import site
    head = site.put_list(c, name, data, {"by": by, "made_at": local_iso(made_at or now_epoch())})
    log(f"{name}.json published ({len(data):,} bytes, version {head['version'][:8]})")
    return head
