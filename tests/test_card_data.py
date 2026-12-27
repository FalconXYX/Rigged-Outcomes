#!/usr/bin/env python3
"""
What a home card says beyond its counts (its topic, each bet's odds and flags, the ends of its odds line), and the
words of scores saved before today's. A scripted Polymarket and the fake Worker's blobs; no network; a few seconds.

    python3 tests/test_card_data.py

Covers:
  - Polymarket's tags of the 22 markets on the site on Dec 25 2026 give each its topic; other tags, or none, give none;
  - each bet on a card has the odds and the flags its page gives it (an account with several rows: the most), and its
    odds line starts and ends at the page's own first and last odds; a card with other odds or flags is refused;
  - a page built again from scores saved with the old words shows today's, with the same scores, bands and counts; a
    question that had other levels then keeps its own words;
  - repair asks Polymarket once for each market saved without a topic and saves the answer, also when nothing fits or
    the market is gone; a second repair asks and builds nothing, and backend.site originals after it changes nothing;
  - Polymarket down: that repair builds every page all the same and asks no more, the topics are left for the next,
    and a repair with nothing but topics to fill saves nothing; one that says to wait a minute is not waited for.
"""
import contextlib
import copy
import io
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402

import test_backend_fakeworker as F  # noqa: E402
import test_export_whale_set as W  # noqa: E402
import test_site_migrate as M  # noqa: E402

from backend import outcomes, site  # noqa: E402
from backend.rubric import pipeline as rp, spec, store  # noqa: E402
from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from pipeline import polymarket_api as api  # noqa: E402
from watchlist import blobs, filters  # noqa: E402

TAGS = {                                     # each market's topic and Polymarket's tags for it, in its order
    "usiran": ("world", "politics iran middle-east geopolitics world parent-for-derivative hfc"),
    "superbowl": ("culture", "sports music nfl pop-culture nfl-playoffs super-bowl rewards-20-4pt5-50 big-game "
                             "halftime-show"),
    "tarrif": ("politics", "politics trump courts scotus trump-presidency tariffs trade-war"),
    "fired": ("politics", "politics trump"),
    "maduro": ("world", "venezuela politics 2025-predictions world"),
    "openai": ("tech", "openai tech gpt-5"),
    "oscars": ("culture", "awards movies pop-culture oscars"),
    "jensen-huang-announced": ("business", "business finance ceo nvidia tech resign big-tech jensen-huang"),
    "will-jason-or-lucia-die-in-gta": ("culture", "gta gaming pop-culture rockstar gta-6 gta-vi"),
    "will-trump-call-for-jensen": ("business", "tech trump nvidia business politics jensen-huang"),
    "will-nvidias-next-ceo-be-an": ("business", "ceo nvda tech nvidia big-tech business jensen-huang"),
    "will-jensen-huang-rejoin-nvidia": ("business", "tech nvidia big-tech business jensen-huang nvidia-earnings"),
    "will-trump-pardon-anyone-by": ("politics", "trump pardon politics"),
    "jensen-huang-admits-to-another": ("business", "ai tech nvidia pop-culture finance celebrities jensen-huang "
                                                   "nvidia-earnings"),
    "netanyahu-out-by-december-13": ("world", "politics middle-east israel geopolitics world earn-4 israel-election"),
    "will-ai-solve-beals-conjecture": ("tech", "ai math tech science millennium-prize aiachievements "
                                               "riemann-hypothesis ai-math"),
    "will-trump-issue-a-veto-in-2026": ("politics", "politics trump congress"),
    "trump-vetoes-epstein-files": ("politics", "epstein congress politics"),
    "will-nvidia-get-a-credit-rating": ("business", "ai kpi tech economy finance big-tech business ai-bubble "
                                                    "corporate-financials"),
    "next-claude-opus-released-by": ("tech", "ai tech claude anthropic recurring ai-releases opus"),
    "next-claude-opus-released-by-2": ("tech", "ai anthropic tech recurring claude opus ai-releases"),
    "cloudflare-warning-revealed-as": ("tech", "ai tech crypto science encryption cryptography"),
}
OLD_WORDS = {                                # the score's five questions until December 2026
    "timing": ("Timing", ["After the news", "Ordinary", "Weeks before", "Days before", "Hours before"]),
    "account": ("Account", ["Seasoned", "Established", "Light", "Fresh", "Brand new"]),
    "overall": ("Overall", ["Very unlikely", "Unlikely", "Possible", "Likely", "Very likely"]),
    "conviction": ("Conviction", ["Side bet", "Measured", "Committed", "All in", "All in, outsized"]),
    "pattern": ("Pattern", ["Routine", "Steady", "Focused", "Paired", "Clustered"]),
}
WORDS = {                                    # and since
    "timing": ("When they bet", ["After the news", "With everyone else", "Weeks before the news",
                                 "Days before the news", "Hours before the news"]),
    "account": ("How new the account is", ["Years of history", "Some history", "Little history", "Nearly new",
                                           "Brand new"]),
    "overall": ("How it looks overall", ["Very unlikely", "Unlikely", "Possible", "Likely", "Very likely"]),
    "conviction": ("How much of their money", ["A small part", "Some of it", "A big part", "Most of it", "All of it"]),
    "pattern": ("Who else bet", ["Nobody unusual", "Alone, bit by bit", "Alone, in one go", "One or two new accounts",
                                 "Several new accounts at once"]),
}


def tags(slugs):
    """Polymarket's tag list of these slugs."""
    return [{"id": str(i), "label": s.replace("-", " ").title(), "slug": s} for i, s in enumerate(slugs.split())]


@contextlib.contextmanager
def polymarket(answers):
    """Polymarket's market lookups answered from {slug: its tags' slugs, None (a market it no longer has), or an
    error to raise}, tags sent only when asked for, as it does; yields the slugs asked, one entry a lookup."""
    asked, real = [], api.get_json

    def get_json(url, params=None, timeout=30, retry=api.RETRY):
        by_slug = "/markets/slug/" in url
        slug = url.rsplit("/", 1)[1] if by_slug else params["slug"]
        if by_slug:
            asked.append(slug)
        got = answers[slug]
        if isinstance(got, Exception):
            raise got
        if got is None and by_slug:
            raise api.PolymarketAPIError("HTTP 404: slug not found", status=404)
        if got is None:
            return []
        with_tags = (params or {}).get("include_tag") == "true"
        return {"conditionId": "0x1", "slug": slug, **({"tags": tags(got)} if with_tags else {})}
    api.get_json = get_json
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            yield asked
    finally:
        api.get_json = real


DOWN = api.PolymarketAPIError("gave up after 5 attempts: HTTP 503", status=503)


def untold(name, cid_byte):
    """The fixture market (test_site_migrate.market) as saved before topics: no topic in its entry."""
    entry, *rest = M.market(name, cid_byte)
    return ({k: v for k, v in entry.items() if k != "topic"}, *rest)


def saved_entry(c, name):
    """The market's entry in its record, the same as in the record's head."""
    h, record = blobs.get_json(c, site.record_blob(name))
    assert h["meta"]["entry"] == record["entry"], name
    return record["entry"]


# ── topics ───────────────────────────────────────────────────────────────────

def test_polymarkets_tags_give_each_market_its_topic():
    assert {name: filters.topic({"tags": tags(slugs)}) for name, (_, slugs) in TAGS.items()} == \
        {name: topic for name, (topic, _) in TAGS.items()}
    for unknown in ({"tags": tags("weather recurring")}, {"tags": []}, {"tags": None}, {}):
        assert filters.topic(unknown) is None, unknown
    for name, slugs in (("world", "world geopolitics"), ("business", "business finance economy"),
                        ("culture", "pop-culture sports"), ("politics", "politics elections"),
                        ("tech", "tech science ai crypto")):
        assert {filters.topic({"tags": tags(s)}) for s in slugs.split()} == {name}, name
    assert [filters.topic({"tags": tags(s)}) for s in ("tech politics sports", "ai elections")] == ["culture", "politics"]


# ── a card's bets and its odds line ──────────────────────────────────────────

def test_a_cards_bets_and_line_are_its_pages():
    new, big = W.WHALES[0], W.WHALES[1]                         # one flag each: a new account; most of its money
    both, named = W.WHALES[2], W.EARLY                           # two flags; two flags, then one on a later bet
    later = W.T0 + 5 * W.DAY

    def totals_for(wallet, cutoff):
        i = int(wallet, 16)
        few = i in (new, both, named)
        small = i in (big, both) or (i == named and cutoff < later)
        return {"stake": 100.0 if small else 1_000_000.0, "txs": 2 if few else 400, "trades": 1, "capped": False}

    rows = W.fixture_clean().to_dict("records") + [W.position(named, "No", "BUY", 0.6, 50.0, later)]
    rows += [W.position(90 + i, "Yes", "BUY", 0.7 + i / 10, 20.3, W.T0 + 9 * W.DAY + 120 * i) for i in range(1, 4)]
    next(r for r in rows if r["user_id"] == W.wallet(both))["user_id"] = W.wallet(both).upper().replace("0X", "0x")
    clean = A.frame(pd.DataFrame(sorted(rows, key=lambda r: r["first_trade"])).to_csv(index=False))
    entry = dict(W.ENTRY, highlightedUsers={W.wallet(named): "Early"})
    insiders = A.score(entry, clean, totals_for)
    insiders["user_id"] = insiders["user_id"].str.swapcase().str.replace("0X", "0x")     # an address in another case
    index, page, _ = A.build(entry, clean.to_csv(index=False), A.insiders_text(insiders))

    timeline, bets = page["timeline"], index["preview"]["whales"]
    by_place = {(w["t"], w["display"]): w for w in timeline["whales"]}
    assert len(bets) == len(by_place) == len(W.WHALES) + 2
    flags = {new: 1, big: 1, both: 2, named: 2}
    for b in bets:
        w = by_place[b["t"], b["v"]]
        assert (b["odds"], b["flag"]) == (w["odds"] * 100, flags.get(int(w["id"], 16), 0)), (b, w["id"])
    t, pct = timeline["odds"]["t"], timeline["odds"]["pct"]
    line = index["preview"]["odds"]
    assert line[0] == [t[0], pct[0]] and line[-1] == [t[-1], pct[-1]], (line[0], line[-1])
    assert pct[0] != pct[1] and pct[-1] != pct[-2] and 2 < len(line) < len(t)     # both end bins hold several odds
    assert line == sorted(line)
    crowd = sum(v for _, v in index["preview"]["crowd"])
    assert round(crowd, 2) == round(sum(timeline["crowdRows"]["d"]), 2), crowd     # to the cent: whole-dollar bins add up wrong
    one = dict(timeline, odds={"t": [t[0]], "pct": [40.1512]})
    assert export.build_preview(one, page["traders"])["odds"] == [[t[0], 40.1512]]

    assert index["topic"] == W.ENTRY["topic"] and export.card_problems(index, page) == []
    assert (bets[-1]["flag"], bets[-1]["odds"]) == (0, 55.00000000000001)            # 0.55 as it is, times 100
    for change in ({"flag": 1}, {"odds": 55.0}):
        other = copy.deepcopy(index)
        other["preview"]["whales"][-1].update(change)
        assert export.card_problems(other, page) == ["preview: the card's chart is not drawn from the page's timeline"]
    assert {b["flag"] for b in export.build_preview(timeline, None)["whales"]} == {0}      # no Flagged traders tab


# ── the score's words ────────────────────────────────────────────────────────

def test_scores_saved_with_the_old_words_show_todays():
    c = F.FakeWorker().blobs
    entry, index, page, data, cid = M.market("alpha", "a1")
    site.put_market(c, entry, index, page, data, cid, now=M.NOW, added_at=1)
    today = spec.display(spec.load_rubric())
    then = dict(copy.deepcopy(today), version="2026-11-20.6", about={"heading": "Then", "text": "Led by Timing."})
    for q in then["questions"]:
        if q["id"] in OLD_WORDS:
            q["label"], q["levels"] = OLD_WORDS[q["id"]]
    clean, whales = A.frame(data["Alpha_clean.csv"]), {}
    for i, (_, row) in enumerate(clean[clean["user_id"].isin(W.ids(page["timeline"]["whales"]))].iterrows()):
        score = 15.5 + 12 * i
        whales[rp.page_key(row["user_id"], row["first_trade"])] = {
            "score": score, "band": spec.band_of(spec.load_rubric(), score), "facts": {"prior_trades": i},
            "q": {q: {"p": [0.1, 0.1, 0.1, 0.1, 0.6], "level": 4} for q in OLD_WORDS}}
    part = {"version": then["version"], "rubric": then, "whales": whales}
    store.write(c, "alpha", {"market": "alpha", "condition_id": cid, "version": then["version"], "page": part})
    store.publish_page(c, "alpha", part, now=M.NOW)                             # as its scoring left it

    def shown():
        return M.page_of(c, "alpha")[1]["traders"], M.entry_of(c, "alpha")
    before, card = shown()
    assert [q["label"] for q in before["rubric"]["questions"]][:5] == ["Timing", "Conviction", "Account", "Pattern",
                                                                       "Overall"]
    with M.quiet():
        assert site.migrate(c, now=M.NOW + 60) == ["alpha"]
    after, card2 = shown()
    got = {q["id"]: (q["label"], q.get("levels")) for q in after["rubric"]["questions"]}
    assert {k: got[k] for k in WORDS} == WORDS, got
    assert after["rubric"] == dict(today, version=then["version"])               # and today's [about]
    assert len(whales) == 7 and [t["spectrum"] for t in after["traders"]] == [t["spectrum"] for t in before["traders"]]
    assert dict(card2, v=None) == dict(card, v=None) and sum(b["count"] for b in card2["spectrum"]["bands"]) == 7
    assert store.read(c, "alpha")[1]["page"] == part                             # what its scoring saved stays

    # scored when a question had four answers: they keep their own names (its bars have four parts)
    then["questions"][0].update(levels=["a", "b", "c", "d"])
    then["questions"].insert(0, then["questions"].pop(1))                         # in another order than today's file
    store.write(c, "alpha", {"market": "alpha", "condition_id": cid, "version": then["version"], "page": part})
    second, first = store.page_part(c, "alpha")["rubric"]["questions"][:2]
    assert (first["label"], first["levels"]) == ("Timing", ["a", "b", "c", "d"]) and \
        (second["label"], second["levels"]) == WORDS["conviction"]
    real = spec.load_rubric
    spec.load_rubric = lambda path=None: {k: v for k, v in real().items() if k != "about"}
    try:
        assert "about" not in store.page_part(c, "alpha")["rubric"]              # taken out of the file: off the page
    finally:
        spec.load_rubric = real


# ── topics of the markets on the site before them ────────────────────────────

def test_repair_fills_the_topics_once():
    c = F.FakeWorker().blobs
    ms = [untold(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"))] + [M.market("delta", "d4")]
    for i, m in enumerate(ms, 1):
        M.put_old(c, *m, i)
    slug = {m[0]["name"]: m[0]["slug"] for m in ms}
    answers = {slug["alpha"]: "trump politics", slug["beta"]: "weather", slug["gamma"]: None}
    with polymarket(answers) as asked:                         # delta has its topic: asking for it is an error here
        got = site.repair(c, now=M.NOW + 60)
    assert got == {"markets": 4, "rebuilt": ["alpha", "beta", "gamma", "delta"], "failed": {}, "left": []}, got
    assert asked == [slug["alpha"], slug["beta"], slug["gamma"]]
    for (entry, *_), topic in zip(ms, ("politics", None, None, W.ENTRY["topic"])):
        name = entry["name"]
        assert saved_entry(c, name) == dict(entry, topic=topic) and M.entry_of(c, name)["topic"] == topic, name
    assert site.check(get=M.served(c), out=lambda s: None) == 0
    before = {h["name"]: h["version"] for h in blobs.heads(c)}
    with polymarket({}) as asked:
        assert site.repair(c, now=M.NOW + 120)["rebuilt"] == [] and asked == []
    assert {h["name"]: h["version"] for h in blobs.heads(c)} == before


def test_originals_after_a_repair_changes_nothing():
    markets, csvs, real = A.read_markets(), {}, A.read_markets
    assert {m["name"]: m["topic"] for m in markets} == {name: TAGS[name][0] for name in list(TAGS)[:7]}
    c = F.FakeWorker().blobs
    two = [m for m in markets if m["name"] in ("openai", "oscars")]
    for i, m in enumerate(two, 1):                              # saved before topics
        entry, clean, cid = {k: v for k, v in m.items() if k != "topic"}, W.fixture_clean(), f"0x{i:064x}"
        clean["market_id"] = cid
        insiders = A.insiders_text(A.score(entry, clean, W.totals_for))
        index, page, data = A.build(entry, clean.to_csv(index=False), insiders)
        M.put_old(c, entry, index, page, data, cid, i)
        csvs.update({f"data/{name}": text for name, text in data.items()})
    with polymarket({A.bare_slug(m["slug"]): TAGS[m["name"]][1] for m in two}):
        assert site.repair(c, now=M.NOW + 60)["rebuilt"] == ["openai", "oscars"]
        before = {h["name"]: h["version"] for h in blobs.heads(c)}
        A.read_markets = lambda root=None: two
        try:
            got = site.put_originals(c, csvs.__getitem__, now=M.NOW + 120)
        finally:
            A.read_markets = real
    assert got == [("openai", "unchanged"), ("oscars", "unchanged")], got
    assert {h["name"]: h["version"] for h in blobs.heads(c)} == before


def test_polymarket_down_leaves_the_topics_for_the_next_run():
    c = F.FakeWorker().blobs
    ms = [untold(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"))]
    for i, m in enumerate(ms, 1):
        M.put_old(c, *m, i)
    slugs = [m[0]["slug"] for m in ms]
    with polymarket({slugs[0]: "politics", slugs[1]: DOWN}) as asked:          # it goes down in the middle of the run
        got = site.repair(c, now=M.NOW + 60)
    assert got["rebuilt"] == ["alpha", "beta", "gamma"] and not got["failed"] and not got["left"], got
    assert asked == slugs[:2]                                                   # gamma's is not asked
    assert saved_entry(c, "alpha")["topic"] == "politics"
    for entry, *_ in ms[1:]:
        assert saved_entry(c, entry["name"]) == entry and M.entry_of(c, entry["name"])["topic"] is None
        assert blobs.head(c, site.record_blob(entry["name"]))["meta"]["fingerprint"] == site.fingerprint()
    assert [h["name"] for h, _ in site.to_repair(c)[0]] == ["market:beta", "market:gamma"]

    before = {h["name"]: h["version"] for h in blobs.heads(c)}
    with polymarket({slugs[1]: DOWN}) as asked:                                 # down the next day too
        got = site.repair(c, now=M.NOW + 86400)
    assert got["rebuilt"] == [] and not got["failed"] and asked == [slugs[1]], (got, asked)
    assert {h["name"]: h["version"] for h in blobs.heads(c)} == before          # their pages are right: nothing saved
    with polymarket({slugs[1]: "sports", slugs[2]: "ai"}):
        assert site.repair(c, now=M.NOW + 2 * 86400)["rebuilt"] == ["beta", "gamma"]
    assert [saved_entry(c, m[0]["name"])["topic"] for m in ms] == ["politics", "culture", "tech"]
    assert site.to_repair(c)[0] == []


def test_a_polymarket_that_says_wait_does_not_hold_the_repair():
    class Wait:
        status_code, ok, text, headers = 503, False, "busy", {"Retry-After": "60"}

        def json(self):
            return {"error": "busy"}
    c, asked, waits, real = F.FakeWorker().blobs, [], [], (api.SESSION.get, time.sleep)
    M.put_old(c, *untold("alpha", "a1"), 1)
    api.SESSION.get, time.sleep = (lambda *a, timeout, **k: asked.append(timeout) or Wait()), waits.append
    try:
        with M.quiet():
            assert site.repair(c, now=M.NOW + 60)["rebuilt"] == ["alpha"]
    finally:
        api.SESSION.get, time.sleep = real
    assert waits == [] and len(asked) == 1 and asked[0] <= site.TOPIC_S, (waits, asked)
    assert "topic" not in saved_entry(c, "alpha") and outcomes.left() is None          # and no deadline is left behind


def test_an_answer_in_another_shape_is_no_market_gone():
    c, real = F.FakeWorker().blobs, api.get_json
    M.put_old(c, *untold("alpha", "a1"), 1)
    api.get_json = lambda *a, **k: {}
    try:
        with M.quiet():
            assert site.repair(c, now=M.NOW + 60)["rebuilt"] == ["alpha"]
    finally:
        api.get_json = real
    assert "topic" not in saved_entry(c, "alpha")                               # the next run asks again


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
