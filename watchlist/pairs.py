"""
The same market on the other site (Polymarket or Kalshi). Words make a shortlist, Gemini picks from the rules, code
checks the pick: counterpart(). Gemini reads questions, deadlines and rules only, never a result or a price.

find() is the step (job pairs.find): the main page's markets get their match on the other site, kept in
site:pairs.json {"updated_at", "pairs": [...], "checked": [condition ids with no match]}. add.export starts it for
the market just added ({"name": page name}), Polymarket's daily.end for all of them. The file is its progress.

    python3 -m watchlist.pairs list          the pairs, and how many markets have none
    python3 -m watchlist.pairs rm SLUG       undo a wrong pair, off the main page with the market it added
    python3 -m watchlist.pairs retry SLUG    look a market up again at the next daily run

The API is WATCHLIST_API_URL with WATCHLIST_JOB_TOKEN, as for watchlist.sync.
"""
import argparse
import contextlib
import functools
import json
import math
import random
import re
import sys
import traceback
from collections import Counter
from datetime import date

from backend import outcomes, site
from backend.contract import JOB_KINDS, RETRY, toronto_iso
from backend.runtime import _polymarket_down
from pipeline import kalshi_api, polymarket_api
from watchlist import ai, blobs, filters, judge, kinds, steps, sync
from watchlist.common import MONTH, MONTH_NUM

FILE = "site:pairs.json"
MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
SITES = {"polymarket": polymarket_api, "kalshi": kalshi_api}

SERIES_LISTED = 150       # Kalshi series titles Gemini picks from
SERIES_PICKED = 6
SERIES_BY_WORDS = 8       # and these are read whatever it picks
SHORT = 24                # candidates Gemini judges
DOWN_IN_A_ROW = 3         # markets that found an exchange or Gemini down, one after another, end the daily look

STOP = set("a an the of in on at by to for be will is are was do does did before after than or and any next new "
           "this that there no not what who which when how with from as its their his her if end least more".split())
MONTHS = set("january february march april may june july august september october november december".split())
# "Nov 12", "December 31, 2026"; "decrease 25" is no date
MONTH_DAY = re.compile(rf"\b{MONTH}\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?", re.I)
# Kalshi's other ways to name a question's date: "before 2026-03-01T15:00:00.000Z", ": Before March", "this year"
OTHER_DATES = re.compile(rf"\d{{4}}-\d\d-\d\dT[\d:.]+Z|\b(?:on or before|in or before|before|by)\s+{MONTH}\b\.?"
                         rf"(?:\s+\d{{1,2}}(?:st|nd|rd|th)?\b)?(?:,?\s+20\d\d)?|\bthis year\b", re.I)

PICK_SERIES = """A prediction market on Polymarket:
Question: {q}
Rules: {rules}

Below are series of markets on another exchange (Kalshi), numbered by title. Give the numbers of up to 6 series that could hold a market decided by the same real-world event, about the same person or thing. The series may use other words for it. Give an empty list when none could.

{series}"""

JUDGE = """Find the market on another exchange that matches this market.

MARKET
Question: {q}
Deadline: {deadline}
Rules: {rules}

CANDIDATES
{short}

Pick the one candidate that the same real-world event decides, about the same person or thing. A wider or narrower definition or another deadline is fine. Of several that fit, take the one whose rules count the same things, then the closest deadline. A related event, another number, another rank or another meeting type is not the same. When unsure, answer 0.
Check the candidate before answering: deadlines aside, could the two markets end differently? A different threshold or position range, a different or later step, or only one particular way of it happening makes a different question: answer 0 then.
choice: the candidate's number, 0 for none.
same_event: true only if the same real-world event decides both.
difference: at most 12 words on what differs in the rules or deadline, empty when nothing does."""

SERIES_SCHEMA = {"type": "object", "properties": {"series": {"type": "array", "items": {"type": "integer"}}},
                 "required": ["series"]}
JUDGE_SCHEMA = {"type": "object", "properties": {"choice": {"type": "integer"}, "same_event": {"type": "boolean"},
                "difference": {"type": "string"}}, "required": ["choice", "same_event", "difference"]}


# ── words ────────────────────────────────────────────────────────────────────

def words(text):
    """Lower-case words and numbers, plurals cut, stop words, months and years left out (dates are compared apart)."""
    text = MONTH_DAY.sub(" ", str(text)).lower().replace("'s", "").replace("’s", "")
    out = set()
    for w in re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+", text):
        if w in STOP or w in MONTHS or re.fullmatch(r"20\d\d", w) or (len(w) < 2 and not w.isdigit()):
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _weigher(titles):
    """The weight of a set of words: a word in few series titles says more."""
    df = Counter(w for ws in titles.values() for w in ws)
    idf = {w: math.log(len(titles) / n) for w, n in df.items()}
    return lambda ws: sum(idf.get(w, math.log(len(titles))) for w in ws)


def _score(question, due, text, end, weight):
    """0..1: weighted word overlap (both ways), less for a number only one side has and for a far deadline
    (a recurring question has the same words every period: only the date separates them)."""
    a, b = words(question), words(text)
    both = weight(a & b)
    if not both:
        return 0.0
    s = 2 * both / (weight(a) + weight(b))
    na, nb = ({w for w in ws if w[0].isdigit()} for ws in (a, b))
    if na and nb and not na & nb:
        s *= 0.7
    if due and end:
        s *= 0.6 + 0.4 * math.exp(-abs((due - end).days) / 45)
    return s


# ── one market ───────────────────────────────────────────────────────────────

def _day(text):
    found = re.search(r"20\d\d-\d\d-\d\d", str(text or ""))
    return date.fromisoformat(found[0]) if found else None


def deadline(m):
    """The day a market's question is about: the one its question names (Kalshi's: or its rules), since the steps of
    one question often share an end date; else the end date. None without one."""
    end = _day(m.get("endDate"))
    if m.get("source") == "kalshi":
        named = (kalshi_api._deadline(m["question"])
                 or kalshi_api._deadline((m.get("description") or "").split(", then")[0], before_only=True))
        return named.date() if named else end
    named = []
    for month, day, year in MONTH_DAY.findall(m.get("question") or "") if end else ():
        for y in [int(year)] if year else [end.year - 1, end.year, end.year + 1]:
            with contextlib.suppress(ValueError):                         # "May 45"
                named.append(date(y, MONTH_NUM[month.lower()], int(day)))
    return min(named, key=lambda d: abs(d - end), default=end)


def happened(m):
    """Did the event happen, as the market paid out? None without a winner."""
    won = filters.paid_out(m)
    return won[1].lower() == kinds.happened_side(m.get("question")) if won else None


def _yes_no(m):
    """Is it a Yes or No question? One between two names has no "it happened"."""
    return [o.lower() for o in filters.outcomes(m)] == ["yes", "no"]


def side(m):
    """One side of a saved pair."""
    event = filters.event_of(m).get("slug") or m["slug"]
    return {"slug": m["slug"], "condition_id": m["conditionId"].lower(), "question": m["question"],
            "url": filters.link(m, f"https://polymarket.com/event/{event}")}


# ── candidates ───────────────────────────────────────────────────────────────

def _ranked_series(text, titles, weight):
    q = words(text)
    scored = [(weight(q & ws) ** 2 / weight(ws), t) for t, ws in titles.items() if q & ws]
    return [t for _, t in sorted(scored, reverse=True)[:SERIES_LISTED]]


def _listed_series(question, rules, titles, weight):
    """(the best series by the question's words, the list Gemini picks from): a question often leaves out the
    organisation or work a series is named after, so the rules' words fill the list."""
    ranked = _ranked_series(question, titles, weight)
    more = [t for t in _ranked_series(f"{question} {rules}", titles, weight) if t not in ranked]
    return ranked, ranked + more[:SERIES_LISTED - len(ranked)]


def _kalshi_markets(ticker, series):
    # shortcut: first page only (200 events, newest first); page on when a daily series must be matched
    params = {"series_ticker": ticker, "with_nested_markets": "true", "limit": 200}
    events = kalshi_api.get("/events", params)["events"]
    raw = [(m, e) for e in events for m in e.get("markets") or []]
    if any(not e.get("markets") for e in events):           # old settled events come without markets
        by_ticker = {e["event_ticker"]: e for e in events}
        old = kalshi_api.get("/historical/markets", {"series_ticker": ticker, "limit": 1000})["markets"]
        raw += [(m, by_ticker.get(m["event_ticker"], {"series_ticker": ticker})) for m in old]
    for m, e in raw:
        try:
            yield kalshi_api.as_market(m, e, series)
        except (KeyError, ValueError):
            continue


def _queries(question, weight):
    """The whole question, its names and numbers, its two rarest names, and the first name with each of the two
    rarest other words: the search wants every word, and one exchange's phrasing is not in the other's titles."""
    plain = re.findall(r"[\w.'’-]+", MONTH_DAY.sub(" ", question))      # Kalshi's "Who will win?: Name" too
    names = [w for i, w in enumerate(plain) if words(w) and (w[0].isdigit() or (i and w[0].isupper()))]
    rare = sorted(names, key=lambda w: -weight(words(w)))[:2]
    found = [question, " ".join(names[:5]), " ".join(w for w in names if w in rare)]
    proper = [w for i, w in enumerate(plain) if i and w[0].isupper() and words(w)]
    other = sorted((w for i, w in enumerate(plain) if i and w[0].islower() and words(w)),
                   key=lambda w: -weight(words(w)))[:2]
    found += [f"{proper[0]} {w}" for w in other if proper]
    return list(dict.fromkeys(q for q in found if q))


def _polymarket_markets(query):
    found = polymarket_api.get_json(polymarket_api.GAMMA_API + "/public-search",
                                    {"q": query, "events_status": "all", "limit_per_type": 20})
    for e in found.get("events") or []:
        head = {k: e.get(k) for k in ("id", "slug", "title")}          # as sync.story_markets does
        for m in e.get("markets") or []:
            yield dict(m, events=[head])


def _shortlist(question, due, found, weight):
    def rank(m):
        text = m["question"]
        if m.get("source") == "kalshi":
            text = f"{text} {filters.event_of(m).get('title') or ''}"
        return -_score(question, due, text, deadline(m), weight), -float(m.get("volumeNum") or 0)
    return sorted(found, key=rank)[:SHORT]


def _ask(client, prompt, schema):
    return ai.parse_json(client.generate(prompt, schema)[0])


def _same_question(m):
    """A question with its dates taken out."""
    text = m["question"]
    for dates in (OTHER_DATES, kalshi_api.PERIOD, MONTH_DAY):
        text = dates.sub(" ", text)
    return " ".join(text.lower().split()).rstrip(" :")


def _agreeing_date(market, pick, found):
    """The pick, or when it ended otherwise than the market: of the pick's question asked for several dates, the one
    that ended the same way with the closest deadline, else the closest not settled yet. None when there is none."""
    mine = happened(market)
    if mine is None or happened(pick) in (None, mine):
        return pick
    event, question, due = filters.event_of(pick).get("id"), _same_question(pick), deadline(market)

    def far(m):
        day = deadline(m)
        return abs((day - due).days) if day and due else math.inf
    # a market with a number step ("above 20") is never swapped in
    same = [m for m in found if event and filters.event_of(m).get("id") == event and m.get("step") is None
            and _same_question(m) == question and happened(m) in (mine, None)]
    return min(same, key=lambda m: (happened(m) is None, far(m)), default=None)


def counterpart(market, series, client):
    """(the other site's market, what differs), or None. `market` is either site's, `series` is
    kalshi_api.load_series()'s answer, `client` a watchlist.ai.Client. Raises what the exchanges and the client
    raise, and ValueError / KeyError on an answer that cannot be read."""
    if not _yes_no(market):
        return None
    question, rules = market["question"], market.get("description") or ""
    titles = {t: words(s["title"]) for t, s in series.items()}
    weight = _weigher(titles)
    if market.get("source") == "kalshi":
        markets = (m for q in _queries(question, weight) for m in _polymarket_markets(q))
    else:
        ranked, listed = _listed_series(question, rules[:600], titles, weight)
        picks = []
        if listed:
            lines = "\n".join(f"{i}. {series[t]['title']}" for i, t in enumerate(listed, 1))
            got = _ask(client, PICK_SERIES.format(q=question, rules=rules[:600], series=lines), SERIES_SCHEMA)
            picks = [listed[n - 1] for n in got["series"][:SERIES_PICKED] if 0 < n <= len(listed)]
        markets = (m for t in dict.fromkeys(picks + ranked[:SERIES_BY_WORDS]) for m in _kalshi_markets(t, series))
    found = list({m["slug"]: m for m in markets
                  if m.get("question") and m.get("slug") and m.get("conditionId") and _yes_no(m)}.values())
    due = deadline(market)
    short = _shortlist(question, due, found, weight)
    if not short:
        return None
    lines = "\n".join(f"{i}. {m['question']}\n   Deadline: {deadline(m)}\n   Rules: "
                      f"{' '.join((m.get('description') or '')[:500].split())}" for i, m in enumerate(short, 1))
    got = _ask(client, JUDGE.format(q=question, deadline=due, rules=rules[:1500], short=lines), JUDGE_SCHEMA)
    if not 0 < got["choice"] <= len(short) or got["same_event"] is not True:
        return None
    judged = short[got["choice"] - 1]
    pick = _agreeing_date(market, judged, found)
    # the model's note is about the date it judged, not one swapped in
    return (pick, got["difference"] if pick is judged else "") if pick else None


# ── the file ─────────────────────────────────────────────────────────────────

class File:
    """site:pairs.json as read, its two lists to change in place."""

    def __init__(self, c):
        head, doc = blobs.get_json(c, FILE)
        self.c, self.version = c, head["version"] if head else None
        self.pairs, self.checked = (doc or {}).get("pairs") or [], (doc or {}).get("checked") or []
        self.saved = self._text()

    def _text(self):
        return json.dumps([self.pairs, self.checked])

    def save(self, now):
        """Save what changed, over the version read (watchlist.sync.ApiError "moved" when another save came first)."""
        if self._text() != self.saved:
            doc = {"updated_at": toronto_iso(now), "pairs": self.pairs, "checked": self.checked}
            meta = {"by": "vercel", "pairs": len(self.pairs)}
            self.version = blobs.put_json(self.c, FILE, doc, meta, expect=self.version)["version"]
            self.saved = self._text()

    def check(self, cids):
        """Mark markets as looked up, with no match."""
        self.checked += [cid for cid in cids if cid not in self.checked]

    def drop(self, pair, cids):
        self.pairs.remove(pair)
        self.check(cids)


def _main_page(c):
    """{condition id: entry} of every market on the main page."""
    metas = (h.get("meta") or {} for h in blobs.heads(c, "market:"))
    return {m["condition_id"]: m["entry"] for m in metas if m.get("condition_id") and m.get("entry")}


def _ids(pair):
    return pair["polymarket"]["condition_id"], pair["kalshi"]["condition_id"]


# ── the step ─────────────────────────────────────────────────────────────────

def _read(name, slug):
    """The market as its site has it now; ValueError when it has none."""
    return SITES[name].fetch_market(polymarket_api.bare_slug(slug))


def _settle(ctx, f, pair, page):
    """A waiting pair, as far as it can go today: the match sent to the main page, the wait ended, or the pair
    dropped."""
    on = [cid for cid in _ids(pair) if cid in page]
    if not on:
        return f.drop(pair, _ids(pair))
    match = pair[pair["match"]]
    try:
        market = _read(pair["match"], match["slug"])
    except ValueError:
        return f.drop(pair, on)
    if not filters.resolved(market):
        return None
    if happened(market) in (None, not pair["happened"]):        # None: no single winner
        return f.drop(pair, on)
    if match["condition_id"] in page:
        del pair["waiting"]
        return None
    req, before, sent = sync.watched_request(market), pair.get("added"), ctx.now()
    pair["added"] = True
    f.save(sent)                    # before the send: a stop keeps `added`, and an rm made meanwhile stops the send
    answer = ctx.api.request("POST", "/api/job/requests", {"requests": [req]}) or {}
    row = next((r for r in answer.get("requests") or []
                if str(r.get("condition_id")).lower() == req["condition_id"]), {})
    status = row.get("status")
    if status in (None, "failed") or not before and (row.get("decided_at") or 0) < sent:    # or a visitor's own add
        del pair["added"]
    if not status:
        raise ValueError(f"the API refused the match: {answer.get('skipped')}")
    if status != "approved":
        del pair["waiting"]
    return None


def _look_up(f, page, cid, series, client):
    """The new pair of a main-page market, waiting; None (and the market checked) without a match."""
    entry = page[cid]
    mine, other = ("kalshi", "polymarket") if entry.get("source") == "kalshi" else ("polymarket", "kalshi")
    market = _read(mine, entry["slug"])
    got = counterpart(market, series(), client)
    if got is None:
        return f.check([cid])
    found, difference = got
    sides = {mine: side(market), other: side(found)}
    for s in sides.values():
        if s["condition_id"] in page:                   # the pages join a pair to its cards by slug
            s["slug"] = page[s["condition_id"]]["slug"]
    pair = {"polymarket": sides["polymarket"], "kalshi": sides["kalshi"], "match": other,
            "happened": happened(market), "difference": difference, "waiting": True}
    f.pairs.append(pair)
    return pair


def _stops(ctx, e, client, from_add):
    """What one market's error means: "all" ends the step (Gemini can't be asked today), "down" is an exchange's or
    the model's, None the market's own. From an add, "down" raises Later instead. Each is noted."""
    got = None
    if isinstance(e, ai.GeminiError):
        spent = judge._all_spent(client) or (e.status == 429 and ai._DAILY_QUOTA.search(str(e)))
        if e.config or e.status in (401, 403) or spent:
            got = "all"
        elif ai.is_busy(e):
            if from_add:                                # no lane pause: the closed and open lists share it
                raise outcomes.Later(ctx.now() + random.randint(*RETRY["model_busy_s"]), "model_busy")
            got = "down"
    elif _polymarket_down(e):                           # Kalshi's errors are the same class
        if from_add:
            raise outcomes.Later(ctx.now() + RETRY["polymarket_down_s"], "polymarket_down")
        got = "down"
    if got is None:
        traceback.print_exc()
    steps.note(ctx, f"matching markets: {type(e).__name__}: {ai._scrub(str(e))[:120]}")
    return got


def find(ctx):
    """The job pairs.find: settle the waiting pairs, then look up every market in no pair and not checked; from an
    add (input "name"), only the pairs and the market of that page."""
    if not ctx.kalshi:                                          # switched off since the job was made
        return ctx.done()
    name = (ctx.job.get("input") or {}).get("name")
    f, page = File(ctx.api), _main_page(ctx.api)
    mine = {cid for cid, entry in page.items() if entry.get("name") == name} if name else set(page)
    client = ai.Client(models=MODELS)
    series = functools.cache(kalshi_api.load_series)
    seen = set((ctx.cursor or {}).get("seen") or [])            # each is tried once a job, whatever comes of it
    # a pair by its two condition ids, a market to look up by its own
    todo = [_ids(p) for p in f.pairs if p.get("waiting") and (not name or mine & set(_ids(p)))]
    todo += [(cid,) for cid in page if cid in mine]
    down = 0                                                    # in a row
    for ids in todo:
        key = "+".join(ids)
        held = next((p for p in f.pairs if set(ids) <= set(_ids(p))), None)
        if key in seen or len(ids) == 1 and (held or ids[0] in f.checked):
            continue
        if ctx.left() < JOB_KINDS["pairs.find"]["need_s"]:
            return ctx.partial({"seen": sorted(seen)})
        seen.add(key)
        try:
            pair = held or _look_up(f, page, ids[0], series, client)
            f.save(ctx.now())                                   # before the send: a stop can't lose a new pair
            if pair:
                _settle(ctx, f, pair, page)
                f.save(ctx.now())
            down = 0
        except sync.ApiError as e:
            if e.code == "moved":                               # a command saved the file meanwhile
                raise outcomes.Later(ctx.now() + RETRY["state_moved_s"], "state_moved")
            raise
        except outcomes.OutOfTime:
            return ctx.partial({"seen": sorted(seen)})
        except (outcomes.Lost, outcomes.Later):
            raise
        except Exception as e:                                  # one market's error never stops the others
            got = _stops(ctx, e, client, bool(name))
            down = down + 1 if got == "down" else 0
            if got == "all" or down == DOWN_IN_A_ROW:
                break
    f.save(ctx.now())
    return ctx.done()


# ── CLI ──────────────────────────────────────────────────────────────────────

def _remove(c, f, slug):
    bare = polymarket_api.bare_slug
    held = [p for p in f.pairs if bare(slug) in (bare(p["polymarket"]["slug"]), bare(p["kalshi"]["slug"]))]
    if len(held) != 1:
        print(f"{len(held)} pairs hold {slug}" + (": name the other market's slug of the wrong one" if held else ""))
        for p in held:
            print(f"  {p['polymarket']['slug']}  {p['kalshi']['slug']}")
        return 1
    pair = held[0]
    f.drop(pair, _ids(pair))
    f.save(outcomes.now())                             # first, so no run sends it again
    cid = pair[pair["match"]]["condition_id"]
    if pair.get("added") and not any(cid in _ids(p) for p in f.pairs):
        entry = _main_page(c).get(cid)
        if entry:
            site.remove_market(c, entry["name"])
            print(f"{entry['name']} taken off the main page")
        else:
            print("the market it added is not on the main page; if its add is still running, take it off after "
                  "with python3 -m backend.site rm NAME")
    print("the pair is gone")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="The same market on Polymarket and Kalshi.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for cmd in ("rm", "retry"):
        sub.add_parser(cmd).add_argument("slug")
    args = ap.parse_args(argv)
    c = sync.client()
    if c is None:
        print("No API configured (WATCHLIST_API_URL, WATCHLIST_JOB_TOKEN)", file=sys.stderr)
        return 2
    f = File(c)
    if args.cmd == "rm":
        return _remove(c, f, args.slug)
    if args.cmd == "retry":
        bare = polymarket_api.bare_slug
        got = [cid for cid, entry in _main_page(c).items()
               if bare(entry.get("slug")) == bare(args.slug) and cid in f.checked]
        if not got:
            print(f"{args.slug} is not a main-page market marked as having no match")
            return 1
        f.checked = [cid for cid in f.checked if cid not in got]
        f.save(outcomes.now())
        print(f"{args.slug} is looked up at the next daily run")
        return 0
    for p in f.pairs:
        state = [k for k in ("waiting", "added") if p.get(k)]
        print("  ".join([p["polymarket"]["slug"], p["kalshi"]["slug"], *state, p.get("difference") or ""]).rstrip())
    print(f"{len(f.pairs)} pair(s), {len(f.checked)} market(s) with no match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
