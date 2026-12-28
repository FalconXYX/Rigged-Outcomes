"""
watchlist — the two lists on the site's Watchlist page (#/watchlist), published to the site's data and served by the
Worker at /api/data/.

  upsets   the Recently closed list (closed.json); judge: its check against the news
  opennow  the Open now list (open.json)
  steps    the daily run that makes them, one handler per job kind (docs/BACKEND.md)
  state    the job's memory between runs, saved in the site's database through blobs
  sync     the job's side of the site's API: its client, the watched markets that closed, the catalog
  publish  a list published to the site's data

Layers, bottom up (each imports only the ones above it):

  common   paths, time parsing, Toronto days, logging. No network.
  filters  pure functions on Gamma objects: exclusions, resolution, event grouping, the open pool.
  store    the sqlite tables the lists read and write.
  net      every Polymarket call the watchlist makes, behind one token bucket per endpoint family.
  kinds    the one vocabulary of both lists. Pure; it imports nothing from the package, so any module can use it.
"""

from watchlist import common as _common  # noqa: F401,E402  (puts the repo root on sys.path)
