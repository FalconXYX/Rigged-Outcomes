"""
The rubric's results in the site's database (watchlist.blobs), next to each market's page and record:

  rubric:<name>   {"market", "condition_id", "version", "scored_at", "scorer", "stats",
                   "answers": {cache key: answer},          the answer cache (cache.py), so a rubric change on the
                                                            backend asks only what it touched
                   "facts": the market's facts document,    so a rubric change needs no Polymarket walk again
                   "page": pipeline.page_part}              what the market's page carries (export.py attaches it)

  publish_page(c, name, part)    the market's page and index entry built again from its record (add_market.build,
                                 with the page part), saved with backend.site.put_market: page, record, index
  page_part(c, name)             the saved page part in the rubric's words of today, or None (backend.site passes it
                                 whenever it rebuilds a page, so a rebuild keeps the scores)
  merge_page(page, result, rubric)  a page from the API with a scored result attached, each row the score of its
                                 own position (the local `pages` command; the backend rebuilds from the record
                                 instead)
"""
from backend.rubric import pipeline

PREFIX = "rubric:"


def blob_name(name):
    return f"{PREFIX}{name}"


def read(c, name):
    """(head, doc) of rubric:<name>; (None, None) when the market has none."""
    from watchlist import blobs
    h, doc = blobs.get_json(c, blob_name(name))
    return (h, doc) if isinstance(doc, dict) else (None, None)


def delete(c, name):
    """Remove rubric:<name>; False when there was none (or the Worker does not know rubric:* blobs yet)."""
    from watchlist import blobs, sync
    try:
        return blobs.delete(c, blob_name(name))
    except sync.ApiError as e:
        if e.status == 400:
            return False
        raise


def write(c, name, doc, expect=None):
    from watchlist import blobs
    from watchlist.blobs import ANY
    meta = {"market": name, "version": doc.get("version"), "scored_at": doc.get("scored_at"),
            "scored": len((doc.get("page") or {}).get("whales") or {})}
    return blobs.put_json(c, blob_name(name), doc, meta, expect=ANY if expect is None else expect)


def _in_todays_words(part):
    """A saved page part with what its questions and their levels are called now (matched by question id) and today's
    [about]. Everything else stays as scored: the scores, weights, bands and version, and the words of a question that
    has another number of levels since, which its answers would not fit."""
    from backend.rubric import spec
    today = spec.display(spec.load_rubric())
    now = {q["id"]: q for q in today["questions"]}

    def named(q):
        new = now.get(q["id"]) or {}
        same = len(new.get("levels") or []) == len(q.get("levels") or [])
        return dict(q, **{k: new[k] for k in ("label", "levels") if same and k in new})
    rubric = {k: v for k, v in part["rubric"].items() if k != "about"}
    rubric["questions"] = [named(q) for q in rubric["questions"]]
    if "about" in today:
        rubric["about"] = today["about"]
    return dict(part, rubric=rubric)


def page_part(c, name):
    """The page part saved for a market, in today's words (_in_todays_words), or None (also from a Worker older than
    the rubric:* blobs, which refuses the name: 400)."""
    from watchlist import sync
    try:
        _, doc = read(c, name)
    except sync.ApiError as e:
        if e.status == 400:
            return None
        raise
    part = (doc or {}).get("page")
    return _in_todays_words(part) if isinstance(part, dict) and part.get("whales") else None


def record_of(c, name):
    """(entry, clean CSV text, insiders CSV text, condition id, added_at) of a market on the site, from its
    market:<name> record; None when there is none."""
    from watchlist import blobs
    h, record = blobs.get_json(c, f"market:{name}")
    if h is None or not isinstance(record, dict):
        return None
    entry, data = record.get("entry") or {}, record.get("data") or {}
    clean, insiders = data.get(f"{entry.get('output')}_clean.csv"), data.get(f"{entry.get('output')}_insiders.csv")
    if not (isinstance(clean, str) and isinstance(insiders, str)):
        return None
    meta = h.get("meta") or {}
    return entry, clean, insiders, str(meta.get("condition_id") or "").lower(), meta.get("added_at")


def publish_page(c, name, part, now=None, by="vercel"):
    """Build the market's page again from its record with the page part attached and save it (page, record,
    index entry). Returns {"name", "v"}, or None when the market has no record."""
    from pipeline import add_market
    from backend import site
    got = record_of(c, name)
    if got is None:
        return None
    entry, clean, insiders, cid, added_at = got
    index, page, data = add_market.build(entry, clean, insiders, spectrum=part)
    return site.put_market(c, entry, index, page, data, cid, now=now, by=by, added_at=added_at)


def _same_stake(whale, position):
    """Whether a scored whale's stake (its facts' position_usd, to the cent) is a page row's (position, to 4 dp);
    a whale whose facts have no stake matches any."""
    stake = (whale.get("facts") or {}).get("position_usd")
    return stake is None or position is None or abs(float(stake) - float(position)) < 0.006


def merge_page(page, result, rubric):
    """A copy of a market page (export.py's shape) with traders.rubric and each scored row's spectrum. Each row
    gets the score of its own position, the one export.build_traders gives it by "<wallet>@<first trade>" when the
    backend builds the page, never just the next score of its wallet: a page leaves out the positions that are not
    its market's whales (export.scored_rows), and a stored result can still score some (the 7 original markets'
    insiders files, and so their facts, also hold SELL exits and near-certain buys). Of its wallet's scored
    whales not given out yet, a row takes those with its stake, and of these the first whose first trade is a
    whale of the page's timeline (export.page_time), else the first. Returns (page, matched rows)."""
    import copy
    from collections import Counter

    from pipeline import export
    page = copy.deepcopy(page)
    traders = (page.get("traders") or {}).get("traders") or []
    dots = Counter((str(w["id"]).lower(), int(w["t"])) for w in (page.get("timeline") or {}).get("whales") or [])
    by_wallet = {}
    for w in result["whales"]:
        by_wallet.setdefault(str(w["user_id"]).lower(), []).append(w)
    matched = 0
    for t in traders:
        t.pop("spectrum", None)
        wallet = str(t["id"]).lower()
        queue = by_wallet.get(wallet) or []
        same = [i for i, w in enumerate(queue) if _same_stake(w, t.get("position"))]
        if not same:
            continue
        key = {i: (wallet, export.page_time(queue[i]["first_buy"]) if queue[i].get("first_buy") else None)
               for i in same}
        i = next((i for i in same if dots[key[i]] > 0), same[0])
        if dots[key[i]] > 0:
            dots[key[i]] -= 1
        w = queue.pop(i)
        fields = pipeline.trader_fields(w, rubric)
        if fields is not None:
            t["spectrum"] = fields
            matched += 1
    if traders:
        from backend.rubric import spec
        page["traders"]["rubric"] = spec.display(rubric)
    return page, matched
