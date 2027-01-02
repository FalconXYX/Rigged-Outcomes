"""
What the backend publishes for the site, saved as blobs in D1 (watchlist.blobs) and served by the Worker at
/api/data/ (docs/BACKEND.md). The site reads every market from here (web/src/lib/data.ts): the 7 original
markets (markets.json's) and the ones added with "Add to main page", stored the same way.

  site:closed.json, site:open.json   the published lists, byte for byte          put_list
  site:markets/<name>.json           a market's page, as export.py writes it
  market:<name>                      its data record: {"entry", "index", "data"} (the clean and insiders CSVs)
  rubric:<name>                      its whales' insider scores (backend/rubric/store.py); every page built here
                                     carries them
  site:index.json                    the markets' index: {"markets": [index entry + "added_at", "v"], "updated_at"}
  site:kalshi/index.json             the same for Kalshi's markets (an entry whose "source" is "kalshi")

put_market saves the page, then the record, then the index entry carrying "v", the page's version (the site
asks for /api/data/markets/<name>.json?v=<v>, cached for good). Before it saves anything it checks the card
against the page (export.card_problems) and refuses one that disagrees, so a card never says what its page
doesn't. The record's meta carries the fingerprint of the code that built the page (fingerprint(): PAGE_CODE's
source); repair, which the daily run calls first (watchlist.steps.daily_begin), builds again every market saved
under another fingerprint or none, or whose card disagrees with its page, so a deploy needs no migrate by hand.
A market saved without a topic (watchlist.filters.topic; null is one that fits none) gets it there, from Polymarket.
The index is built here and saved with compare-and-swap (expect the version read), read again and rebuilt when
another save came first, so two adds never lose each other. Entries stay oldest added first; the originals carry
added_at 1 to 7 (markets.json's order), so they come first.

    python3 -m backend.site ls                 the markets in the index
    python3 -m backend.site originals          the 7 original markets, from the original-project branch's CSVs
    python3 -m backend.site migrate            every market's page built again from its market:* record with this
                                               export.py, saved with its record and index entry one market at a
                                               time; exit 1 naming any market left as it was (run it again)
    python3 -m backend.site repair             only the markets the daily run's repair would build again; exit 1
                                               naming any it could not
    python3 -m backend.site index              build site:index.json again from the market:* records
    python3 -m backend.site rm NAME            take a market off the main page (also: remove NAME)
    python3 -m backend.site check [--api URL | --dir DIR]
                                               every market card on the main page against its page, from the
                                               public data (GET only, no token); exit 1 when any card disagrees

The API is WATCHLIST_API_URL with WATCHLIST_JOB_TOKEN, as for watchlist.sync (check needs neither).
"""
import argparse
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import time

from backend import outcomes
from backend.contract import toronto_iso

INDEX = "site:index.json"
KALSHI_INDEX = "site:kalshi/index.json"
LISTS = ("closed", "open", "kalshi/closed", "kalshi/open")
INDEX_TRIES = 6
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGINALS_REF = "original-project"      # the branch holding the original class project and its data/*.csv
PUBLIC_API = "https://rigged-outcomes-api.parthkj6.workers.dev"     # the Worker serving /api/data/ to the site
# What turns a market's record into its page and its card: export.py builds both; scrape_insiders.py holds the whale
# set export.py plots and counts (whale_set, whale_threshold, winner_mask); add_market.py reads the record's CSVs
# into the frames export.py gets (build, frame). The code that made those CSVs (the trade feed, cleandata.py, the
# scoring) is left out: a rebuild reads the CSVs as saved and could not apply a change there anyway. The rubric is
# in: every page shows its words of today (backend.rubric.store.page_part), whatever they were when it was scored.
PAGE_CODE = ("pipeline/export.py", "pipeline/scrape_insiders.py", "pipeline/add_market.py",
             "rubric/wallet_rubric.toml")
REPAIR_NEED_S = 60      # repair starts a market only with this long left (read, built, saved: the largest, usiran,
                        # is 10 MB of CSVs, built in under a second on a Mac)
TOPIC_S = 10            # the longest repair waits for Polymarket to give a market's topic, retries included
NO_TOPIC = "it has no topic yet"


class NameTaken(Exception):
    """The page name is another market's (its market:<name> record has another condition id)."""


class CardMismatch(ValueError):
    """A market's card (its index entry) says what its page doesn't (export.card_problems); nothing was saved."""


def fingerprint():
    """A short hash of PAGE_CODE's source: the code that built a page. put_market stamps it on the record."""
    h = hashlib.sha256()
    for rel in PAGE_CODE:
        with open(os.path.join(ROOT, rel), "rb") as f:
            h.update(rel.encode("utf-8") + b"\0" + f.read() + b"\0")
    return h.hexdigest()[:12]


def page_blob(name):
    return f"site:markets/{name}.json"


def record_blob(name):
    return f"market:{name}"


def index_blob(entry):
    """The index a market's card belongs in, by its entry's "source"."""
    return KALSHI_INDEX if (entry or {}).get("source") == "kalshi" else INDEX


def _moved(e):
    return getattr(e, "status", None) == 409 and getattr(e, "code", None) == "moved"


def _now(now):
    return int(time.time() if now is None else now)


def put_list(c, name, data, meta=None):
    """Publish a list: name "closed" or "open" ("closed.json" works too); data its bytes (a str is UTF-8 encoded, a
    dict or list is dumped compact), saved byte for byte as site:<name>.json. Returns the new head."""
    from watchlist import blobs
    name = str(name).removesuffix(".json")
    if name not in LISTS:
        raise ValueError(f"no list {name!r}: closed or open")
    if isinstance(data, (dict, list)):
        data = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if isinstance(data, str):
        data = data.encode("utf-8")
    return blobs.put(c, f"site:{name}.json", bytes(data), dict(meta or {}, by=(meta or {}).get("by", "vercel")))


def read_index(c, blob=INDEX):
    """(head, [entries]) of an index; (None, []) before the first add."""
    from watchlist import blobs
    h, doc = blobs.get_json(c, blob)
    entries = list((doc or {}).get("markets") or []) if isinstance(doc, dict) else []
    return h, [e for e in entries if isinstance(e, dict) and e.get("name")]


def update_index(c, change, now=None, by="vercel", blob=INDEX):
    """Apply change(entries) -> entries to an index with compare-and-swap, again on a fresh copy each time
    another save came first. Returns the new entries."""
    from watchlist import blobs
    for _ in range(INDEX_TRIES):
        h, entries = read_index(c, blob)
        new = change([dict(e) for e in entries])
        doc = {"markets": new, "updated_at": toronto_iso(_now(now))}
        try:
            blobs.put_json(c, blob, doc, {"by": by, "markets": len(new)}, expect=h["version"] if h else None)
            return new
        except Exception as e:
            if not _moved(e):
                raise
    raise RuntimeError(f"{blob} kept moving: {INDEX_TRIES} saves in a row came after another one")


def _upsert(entry):
    def change(entries):
        for i, e in enumerate(entries):
            if e.get("name") == entry["name"]:
                entries[i] = entry
                return entries
        return entries + [entry]
    return change


def added_entries(c):
    """The entries ({name, slug, output, correct_outcome, topic}) of the markets added before, from the market:*
    heads."""
    from watchlist import blobs
    return [h["meta"]["entry"] for h in blobs.heads(c, "market:")
            if isinstance(h.get("meta"), dict) and isinstance(h["meta"].get("entry"), dict)]


def put_market(c, entry, index, page, data, condition_id, now=None, by="vercel", added_at=None, built=True):
    """Put a market on the main page: its page, its data record, its index entry. The same market saved again (a
    step run twice) replaces itself and keeps its added_at (or takes the one given). built: the page was built by
    this code, so the record carries its fingerprint (False: a page kept from before, which carries none and which
    repair builds again). Returns {"name", "v"}. Raises CardMismatch (a ValueError) before saving anything when the
    card says what the page doesn't, NameTaken when the name is another market's, watchlist.sync.ApiError when the
    API refuses (409 full: the database holds as many added markets as it may)."""
    from pipeline import export
    from watchlist import blobs
    name, cid, now = entry["name"], str(condition_id).lower(), _now(now)
    if not (index.get("name") == name == page.get("name")):
        raise ValueError("the entry, the index entry and the page name different markets")
    problems = export.card_problems(index, page)
    if problems:
        raise CardMismatch(f"{name}: its card says what its page doesn't ({'; '.join(problems)})")
    code = fingerprint() if built else None
    head = blobs.head(c, record_blob(name))
    if head is not None and (head.get("meta") or {}).get("condition_id") != cid:
        raise NameTaken(name)
    added_at = int(added_at or (head or {}).get("meta", {}).get("added_at") or now)
    v = blobs.put(c, page_blob(name), export.page_bytes(page),
                  {"name": name, "condition_id": cid, "at": now})["version"]
    meta = {"entry": entry, "condition_id": cid, "added_at": added_at, "by": by, "v": v}
    if code:
        meta["fingerprint"] = code
    record = {"entry": entry, "index": index, "data": data or {}}
    try:
        blobs.put_json(c, record_blob(name), record, meta, expect=head["version"] if head else None)
    except Exception as e:
        if not _moved(e):
            raise
        again = blobs.head(c, record_blob(name))           # saved meanwhile: by this market's other step, or not
        if again is None or (again.get("meta") or {}).get("condition_id") != cid:
            raise NameTaken(name)
        blobs.put_json(c, record_blob(name), record, meta, expect=again["version"])
    update_index(c, _upsert(dict(index, added_at=added_at, v=v)), now, by, index_blob(entry))
    return {"name": name, "v": v}


def git_text(ref, path):
    """A file's text as commit `ref` of this repository holds it (git show; GIT_DIR names another repository)."""
    got = subprocess.run(["git", "-C", ROOT, "show", f"{ref}:{path}"], capture_output=True)
    if got.returncode:
        raise RuntimeError(f"git has no {path} at {ref}: {got.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return got.stdout.decode("utf-8")


def condition_of(clean_csv):
    """The one condition id (market_id) of a clean CSV's rows, lower case."""
    ids = {str(r.get("market_id") or "").lower() for r in csv.DictReader(io.StringIO(clean_csv))}
    if len(ids) != 1 or not next(iter(ids)).startswith("0x"):
        raise ValueError(f"the clean CSV's rows are not one market's ({sorted(ids)[:3]})")
    return ids.pop()


def _record_sha(record):
    from watchlist import blobs
    return blobs.sha256(json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"))


def _served(c, entry, index, page, data, cid, added_at, served):
    """Whether the page, the record and the index entry saved for `entry` are these already."""
    from pipeline import export
    from watchlist import blobs
    ph, rh = blobs.head(c, page_blob(entry["name"])), blobs.head(c, record_blob(entry["name"]))
    if ph is None or rh is None or ph["sha256"] != blobs.sha256(export.page_bytes(page)):
        return False
    meta = rh.get("meta") or {}
    return (meta.get("entry") == entry and meta.get("condition_id") == cid and meta.get("added_at") == added_at
            and meta.get("v") == ph["version"] and meta.get("fingerprint") == fingerprint()
            and rh["sha256"] == _record_sha({"entry": entry, "index": index, "data": data})
            and served == json.loads(json.dumps(dict(index, added_at=added_at, v=ph["version"]), allow_nan=False)))


def put_originals(c, read=None, now=None, by="local"):
    """Serve the original markets (markets.json's) from the database as the added ones are: each page built with
    add_market.build from its clean and insiders CSVs (read(path) -> text; default: the original-project
    branch's data/), the page byte for byte what export.py writes, saved with put_market with added_at 1 to 7,
    then the index ordered with them first. A market whose page, record and index entry are these already is left
    as it is, so a second run changes nothing. Returns [(name, "saved" | "unchanged")]. A market that can't be
    built or saved keeps the card and page it had (put_market saves nothing then); once the others are done,
    RuntimeError names each one. A refused token or an API outage stops the run there (sync.ApiError)."""
    from pipeline import add_market
    from watchlist import blobs, sync
    read = read or (lambda path: git_text(ORIGINALS_REF, path))
    markets = add_market.read_markets()
    order = {m["name"]: i for i, m in enumerate(markets)}
    served = {e["name"]: e for e in read_index(c)[1]}
    done, failed = [], {}
    for i, m in enumerate(markets, 1):
        try:
            clean, insiders = (read(f"data/{m['output']}{s}.csv") for s in ("_clean", "_insiders"))
            cid = condition_of(clean)
            index, page, data = add_market.build(m, clean, insiders, spectrum=_scores(c, m["name"]))
            if _served(c, m, index, page, data, cid, i, served.get(m["name"])):
                done.append((m["name"], "unchanged"))
            else:
                put_market(c, m, index, page, data, cid, now, by, added_at=i)
                done.append((m["name"], "saved"))
        except sync.ApiError as e:
            if e.refused or e.outage:
                print(f"  ! {m['name']}: {e}; stopped here (the markets before it are served; run it again)",
                      flush=True)
                raise
            failed[m["name"]] = f"not saved ({e})"
        except (NameTaken, blobs.BlobError, ValueError, RuntimeError, add_market.AddError) as e:
            failed[m["name"]] = f"{type(e).__name__}: {str(e)[:160]}"
        print(f"  {m['name']}: " + (f"! {failed[m['name']]}; its card and page are left as they were"
                                    if m["name"] in failed else done[-1][1]), flush=True)

    def first(entries):
        return sorted(entries, key=lambda e: order.get(e["name"], len(order)))     # stable: the added keep theirs
    entries = read_index(c)[1]
    if first(entries) != entries:
        update_index(c, first, now, by)
    if failed:
        raise RuntimeError(f"{len(failed)} of {len(markets)} original market(s) not served ({', '.join(failed)}): "
                           f"each keeps the card and page it had; the other {len(done)} are served")
    return done


def remove_market(c, name, now=None, by="local"):
    """Take a market off the main page: its record, its index entry, its page and its wallet scores. False when
    it was not there. The record goes first: repair builds again any record with no card, so a stop part way
    must not leave the record behind its card."""
    from watchlist import blobs
    holding = [b for b in (INDEX, KALSHI_INDEX) if any(e.get("name") == name for e in read_index(c, b)[1])]
    record_gone = blobs.delete(c, record_blob(name))
    for b in holding:
        update_index(c, lambda entries: [e for e in entries if e.get("name") != name], now, by, b)
    from backend.rubric import store
    gone = [record_gone, blobs.delete(c, page_blob(name)), store.delete(c, name)]
    return bool(holding) or any(gone)


def _scores(c, name):
    """The wallet rubric's page part saved for a market (rubric:<name>), so a page built again keeps its scores."""
    from backend.rubric import store
    return store.page_part(c, name)


def _oldest(h):
    """A market:* head's place: oldest added first."""
    return int((h.get("meta") or {}).get("added_at") or 0), h["name"]


def _records(c):
    """(head, record) of every market:* blob, oldest added first."""
    from watchlist import blobs
    for h in sorted(blobs.heads(c, "market:"), key=_oldest):
        got, doc = blobs.get_json(c, h["name"], head=h)
        if got is not None and isinstance(doc, dict):
            yield got, doc


def rebuild_index(c, now=None, by="local"):
    """Each index again from its market:* records and their pages' versions (Kalshi's only when it has records or
    is there already). Returns site:index.json's entries."""
    from watchlist import blobs
    found = {INDEX: []}
    if read_index(c, KALSHI_INDEX)[0]:
        found[KALSHI_INDEX] = []
    for h, doc in _records(c):
        name = h["name"].split(":", 1)[1]
        entries = found.setdefault(index_blob(doc.get("entry") or (h.get("meta") or {}).get("entry")), [])
        page = blobs.head(c, page_blob(name))
        if page is None or not isinstance(doc.get("index"), dict):
            print(f"  ! {h['name']}: no page saved for it; left out of the index (python3 -m backend.site migrate)",
                  flush=True)
            continue
        entries.append(dict(doc["index"], added_at=_oldest(h)[0], v=page["version"]))
    saved = {b: update_index(c, lambda _: new, now, by, b) for b, new in found.items()}
    return saved[INDEX]


def _build_again(c, h, doc, now=None, by="local"):
    """One market served again from its market:* record (head h, document doc), migrate's and repair's step: its
    page built again from its data files with this export.py (a record from before the backend that holds its page:
    that page when they can't be, saved with no fingerprint, so repair tries again), then saved with put_market,
    so its page, its record and its index entry (carrying the page's version) are all saved before the next market
    starts and a stop part way never leaves a card over a page it doesn't match. Returns (saved, why): (True, None)
    built and saved; (True, why) not built (why), the page saved in its record served; (False, why) left as it was,
    nothing saved. Raises sync.ApiError when the API refuses the token or is down."""
    from pipeline import add_market
    from watchlist import blobs, sync
    name = h["name"].split(":", 1)[1]
    meta = dict(h.get("meta") or {})
    entry, data = doc.get("entry") or meta.get("entry"), doc.get("data") or {}
    index, page = doc.get("index"), doc.get("market")
    clean, insiders = (data.get(f"{(entry or {}).get('output')}{s}.csv") for s in ("_clean", "_insiders"))
    why = "its record has no data files to build its page from"
    if isinstance(entry, dict) and isinstance(clean, str) and isinstance(insiders, str):
        try:
            index, page, _ = add_market.build(entry, clean, insiders, spectrum=_scores(c, name))
            why = None
        except sync.ApiError as e:
            if e.refused or e.outage:
                raise
            why = f"could not be built again ({e})"
        except Exception as e:                       # index and page stay the record's own, when it holds a page
            why = f"could not be built again ({type(e).__name__}: {str(e)[:160]})"
    if not (isinstance(entry, dict) and isinstance(index, dict) and isinstance(page, dict)
            and index.get("name") == name == page.get("name")):
        return False, why or "no page to serve"
    if why:
        print(f"  ! {h['name']}: {why}; the page saved in its record is used", flush=True)
    try:
        if (blobs.head(c, h["name"]) or {}).get("version") != h["version"]:
            return False, "its record was saved again while its page was built (not overwritten)"
        cid = meta.get("condition_id") or (condition_of(clean) if isinstance(clean, str) else None)
        put_market(c, entry, index, page, data, cid, now, by, added_at=meta.get("added_at"), built=why is None)
    except sync.ApiError as e:
        if e.refused or e.outage:
            raise
        return False, f"not saved ({e})"
    except (NameTaken, blobs.BlobError, ValueError) as e:
        return False, f"not saved ({type(e).__name__}: {str(e)[:160]})"
    return True, why


def migrate(c, now=None, by="local"):
    """Serve every market again from its market:* record, oldest added first, each with _build_again. Then each
    index in the records' order. Returns the names served. A market that can't be built or saved keeps the card
    and page it had; once the others are done, RuntimeError names each one. A refused token or an API outage stops
    the run there (sync.ApiError). Safe to run again: run it until it names none."""
    from watchlist import sync
    done, failed, order = [], {}, []
    for h, doc in _records(c):
        name = h["name"].split(":", 1)[1]
        order.append(name)
        try:
            saved, why = _build_again(c, h, doc, now, by)
        except sync.ApiError as e:
            print(f"  ! {h['name']}: {e}; stopped here (the markets before it are served; run it again)", flush=True)
            raise
        if not saved:
            failed[name] = why
            print(f"  ! {h['name']}: {why}; its card and page are left as they were (run it again)", flush=True)
            continue
        done.append(name)
        print(f"  {name}: page, record and index entry saved", flush=True)
    rank = {n: i for i, n in enumerate(order)}

    def in_order(entries):
        return sorted(entries, key=lambda e: rank.get(e.get("name"), len(rank)))      # an entry with no record last
    for b in (INDEX, KALSHI_INDEX):
        entries = read_index(c, b)[1]
        if in_order(entries) != entries:
            update_index(c, in_order, now, by, b)
    if failed:
        raise RuntimeError(f"{len(failed)} of {len(order)} market(s) not served again ({', '.join(sorted(failed))}): "
                           f"each keeps the card and page it had; the other {len(done)} are served")
    return done


def to_repair(c, left=None):
    """(the markets to build again: [(record head, why)], the names whose page was left unread, how many markets
    there are). A market is built again when it has no card or no page, when its card or its record names another
    version of its page than the live one, or when its card says what its page doesn't (export.card_problems, the
    page read from the database), these first; then when its record carries no fingerprint or another one than
    fingerprint(), or its entry no topic. Oldest added first within each. A page is read only when its record carries
    fingerprint(), and only while left() (None: no limit) is at least REPAIR_NEED_S + 30."""
    from pipeline import export
    from watchlist import blobs
    code = fingerprint()
    cards = {b: {e["name"]: e for e in read_index(c, b)[1]} for b in (INDEX, KALSHI_INDEX)}
    pages = {h["name"]: h for h in blobs.heads(c, "site:markets/")}
    heads = sorted(blobs.heads(c, "market:"), key=_oldest)
    wrong, old, unread = [], [], []
    for h in heads:
        name = h["name"].split(":", 1)[1]
        meta, ph = h.get("meta") or {}, pages.get(page_blob(name))
        card = cards[index_blob(meta.get("entry"))].get(name)
        why = None
        if card is None or ph is None:
            why = "no card on the main page" if card is None else "no page"
        elif card.get("v") != ph["version"] or meta.get("v") != ph["version"]:
            why = "its card or its record names another version of its page"
        elif meta.get("fingerprint") == code and (left is None or left() >= REPAIR_NEED_S + 30):
            try:
                _, page = blobs.get_json(c, ph["name"], head=ph)
                problems = export.card_problems(card, page) if isinstance(page, dict) else ["its page is gone"]
            except blobs.BlobError as e:
                problems = [f"its page could not be read ({e})"]
            if problems:
                why = f"its card says what its page doesn't ({'; '.join(problems)})"
        elif meta.get("fingerprint") == code:
            unread.append(name)
            continue
        if why:
            wrong.append((h, why))                         # what a visitor would see wrong: first
        elif meta.get("fingerprint") != code:
            old.append((h, f"saved by other code ({meta['fingerprint']})" if meta.get("fingerprint") else
                        "saved by code from before fingerprints"))
        elif "topic" not in (meta.get("entry") or {}):
            old.append((h, NO_TOPIC))
    return wrong + old, unread, len(heads)


def _topic(slug):
    """The market's topic by Polymarket's tags (watchlist.filters.topic), None when none fits or Polymarket no longer
    has the market. Raises when Polymarket doesn't answer within TOPIC_S, so an outage leaves the repair its time."""
    from pipeline import polymarket_api
    from watchlist import filters
    step = outcomes.DEADLINE.set(time.monotonic() + outcomes.clamp(TOPIC_S))
    try:
        return filters.topic(polymarket_api.fetch_market(slug))
    except ValueError:                                      # polymarket_api.fetch_market: not on Gamma any more
        return None
    finally:
        outcomes.DEADLINE.reset(step)


def repair(c, now=None, by="vercel", left=None):
    """Build again what to_repair finds, in its order, each with _build_again, while left() (the seconds the caller
    still has; None: no limit) is at least REPAIR_NEED_S: a short step stops between two markets, and the next run
    finds the rest the same way. An entry with no topic gets it first, asked of Polymarket once and saved with the
    page. Once Polymarket doesn't answer, this run asks no more: the pages are built without, and the next run finds
    those markets again. Returns {"markets": how many, "rebuilt": [names], "failed": {name: why},
    "left": [names left for want of time]}. A market that can't be built again keeps the card and page it had.
    Raises sync.ApiError when the API refuses the token or is down (the markets before it are served)."""
    from watchlist import blobs
    todo, unread, n = to_repair(c, left)
    rebuilt, failed, waiting, asking = [], {}, list(unread), True
    for i, (h, why) in enumerate(todo):
        name = h["name"].split(":", 1)[1]
        if left is not None and left() < REPAIR_NEED_S:
            waiting += [x["name"].split(":", 1)[1] for x, _ in todo[i:]]
            break
        if why == NO_TOPIC and not asking:
            continue                                       # nothing else is wrong with it
        print(f"  {name}: {why}; building it again", flush=True)
        try:
            got, doc = blobs.get_json(c, h["name"])
        except blobs.BlobError as e:
            failed[name] = f"its record could not be read ({e})"
            print(f"  ! {name}: {failed[name]}; its card and page are left as they were", flush=True)
            continue
        if got is None:
            continue                                       # taken off the main page meanwhile
        doc = doc if isinstance(doc, dict) else {}
        entry = doc.get("entry") or (got.get("meta") or {}).get("entry")
        if asking and isinstance(entry, dict) and "topic" not in entry:
            try:
                doc["entry"] = dict(entry, topic=_topic(entry.get("slug")))
            except Exception as e:                         # the page never waits for its topic
                asking = False
                print(f"  ! {name}: Polymarket did not give its topic ({type(e).__name__}: {str(e)[:160]}); the next "
                      f"run asks again", flush=True)
                if why == NO_TOPIC:
                    continue
        saved, note = _build_again(c, got, doc, now, by)
        if saved and note is None:
            rebuilt.append(name)
            print(f"  {name}: page, record and index entry saved", flush=True)
            continue
        failed[name] = note                                # saved: the page kept in its record, not built
        if not saved:
            print(f"  ! {name}: {note}; its card and page are left as they were", flush=True)
    if waiting:
        print(f"  {len(waiting)} market(s) wait for the next run: too little time left", flush=True)
    return {"markets": n, "rebuilt": rebuilt, "failed": failed, "left": waiting}


def _public(api, path):
    """(the parsed file, the version the Worker served it at: its ETag) of one of the site's public data files.
    GET only, no token."""
    import requests
    r = requests.get(f"{str(api).rstrip('/')}/api/data/{path}", timeout=120,
                     headers={"Accept": "application/json", "User-Agent": "rigged-outcomes-check"})
    r.raise_for_status()
    return r.json(), (r.headers.get("ETag") or "").removeprefix("W/").strip('"') or None


def check(api=PUBLIC_API, folder=None, get=_public, out=print):
    """Every market card on the main page against its market page, as a visitor gets them: index.json and
    kalshi/index.json (a missing one: no Kalshi markets), then each
    markets/<name>.json?v=<the v its entry names> from the site's public data (get(api, path) -> (file, version
    served); GET only, no token), or, with folder, copies downloaded before (folder/index.json and
    folder/markets/<name>.json or folder/<name>.json). One line per market: OK, or each thing its card says that
    its page doesn't (export.card_problems), and a page served at another version than its entry names (an index
    left behind its pages). Returns how many markets' cards disagree with their page."""
    from pipeline import export

    def local(*parts):
        with open(os.path.join(folder, *parts), encoding="utf-8") as f:
            return json.load(f)

    def listed(path):
        index = get(api, path)[0] if folder is None else local(*path.split("/"))
        return index.get("markets") or []

    markets = listed("index.json")
    try:
        markets = markets + listed("kalshi/index.json")
    except OSError as e:                                    # requests' errors are OSErrors too
        if not (isinstance(e, FileNotFoundError) or getattr(getattr(e, "response", None), "status_code", None) == 404):
            raise
    bad = 0
    for e in markets:
        name, served = e["name"], None
        if folder is None:
            page, served = get(api, f"markets/{name}.json?v={e.get('v') or ''}")
        else:
            page = local("markets", f"{name}.json") if os.path.exists(os.path.join(folder, "markets", f"{name}.json")) \
                else local(f"{name}.json")
        problems = export.card_problems(e, page)
        if served and e.get("v") and served != e["v"]:
            problems.insert(0, f"its entry names page version {e['v'][:8]}, the page served is {served[:8]}")
        bad += bool(problems)
        out(f"{name:<34} {'; '.join(problems) if problems else 'OK'}")
    out(f"{len(markets) - bad} of {len(markets)} market cards show what their page shows")
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="The markets the Worker serves from the database.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ls")
    sub.add_parser("originals").add_argument("--ref", default=ORIGINALS_REF, help="the commit holding data/*.csv "
                                                                                 "(default: original-project)")
    sub.add_parser("migrate")
    sub.add_parser("repair")
    sub.add_parser("index")
    p = sub.add_parser("rm", aliases=["remove"])
    p.add_argument("name")
    p = sub.add_parser("check")
    p.add_argument("--api", default=PUBLIC_API, help=f"the site's API (default {PUBLIC_API})")
    p.add_argument("--dir", help="check copies downloaded before instead: DIR/index.json, DIR/markets/<name>.json")
    args = ap.parse_args(argv)
    if args.cmd == "check":                       # the public data only: no token
        try:
            return 1 if check(args.api, args.dir) else 0
        except (OSError, ValueError, KeyError) as e:
            print(f"site check: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
    from watchlist import blobs, sync
    c = sync.client()
    if c is None:
        print("No API configured (WATCHLIST_API_URL, WATCHLIST_JOB_TOKEN)", file=sys.stderr)
        return 2
    try:
        if args.cmd == "ls":
            for e in read_index(c)[1] + read_index(c, KALSHI_INDEX)[1]:
                print(f"{e['name']:<34} {str(e.get('v'))[:8]}  {e.get('title')}")
        elif args.cmd == "originals":
            got = put_originals(c, lambda path: git_text(args.ref, path))
            print(f"{len(got)} original market(s) served from the database "
                  f"({sum(1 for _, s in got if s == 'saved')} saved, the rest unchanged)")
        elif args.cmd == "migrate":
            print(f"{len(migrate(c))} market(s) served again, each with its page, record and index entry")
        elif args.cmd == "repair":
            got = repair(c, by="local")
            print(f"{got['markets']} market(s) checked, {len(got['rebuilt'])} built again")
            for name, why in got["failed"].items():
                print(f"site repair: {name}: {why}", file=sys.stderr)
            if got["failed"]:
                return 1
        elif args.cmd == "index":
            print(f"site:index.json holds {len(rebuild_index(c))} market(s)")
        elif remove_market(c, args.name):
            print(f"{args.name} taken off the main page")
        else:
            print(f"no market {args.name} on the main page", file=sys.stderr)
            return 1
    except (sync.ApiError, blobs.BlobError, RuntimeError, ValueError, NameTaken) as e:
        print(f"site {args.cmd}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
