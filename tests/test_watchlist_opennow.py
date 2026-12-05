#!/usr/bin/env python3
"""
Offline tests for the "Open now" list (watchlist.opennow): no network, a
fake Gamma walk, a fake news feed and fake model clients.

    python3 tests/test_watchlist_opennow.py

The list they test (since 2026-11-30): each day the 3 open markets of the
user's kinds whose answer is due soonest, within SOON_DAYS first (the
horizon widening a ring at a time while the places are not filled); a step
in this week's news that counts moves a story up within its ring and is
never needed.

The pool and the card's words: the rules that use no price, the 99c check
at first entry only, the embargo and a count over a period left out; the
named deadline (a date the rules write with its time of day, never a
release date or the start of a range beside it); story keys and the merge
by names; the names check (the subject in the market's own words, no
betting words); Polymarket's own question on the card, tidied by fixed
rules with its deadline kept, and the sentence of its rules that resolves
it; an any-day card asking about a deadline at least 3 days away (a dated
answer keeps its nearest), its deadline, its due day and the step
reading's deadline that market's own, never another market's a day later;
a merged story asking its head's question.

The readings: the step reading (open-step-2: the question, deadline and
resolving sentence, the numbers mapped to the headlines given and the "who
acts" check, every on-topic headline up to 12; a step away, a plan past
the deadline, a no from the other side and a retold report go against a
step, gossip is none); the verdicts (a step only when both readings mark
it, the first reading of a headline setting it); the corroboration rule (a
news agency or national outlet, or two outlets within 72 hours, never a
known repost aggregator); the word-for-word "already out" copy check over
every on-topic headline, an event called off counting as out; the odds and
betting filter and the 14-day window; news threads.

The news: one search per Polymarket event shared by its outcome stories
(each keeps the headlines naming its own outcome; a big event takes a few
searches; an answered one is not searched); the day's searches in the
horizon's rings, the cards first, then within each ring the stories with a
live step, then the day the answer is due, then the stories searched
longest ago, the core kinds first with the groups taking turns; the day's
record of the stories searched; a story the day's searches did not reach
taking no reading for a place; the step readings' order by the signals in
their new headlines; a US blockade lifted being the US's decision.

The places: the approved open-list proposal's replay (Nov 6-13) under the
three places; one ranking for every candidate (the ring, then a live step
that counts by its strength and source, then the due day, then the ties),
no place kept for a stay or a quiet story; a step away after the step
taking its lift away; a dated answer due on its reveal day and a
candidate on that day while its market is open; only the user's kinds
with a due day as candidates; a place with no step needing an on-topic
headline this week (an any-day story), a kind the word rules or a person
filed and a who-knows sentence naming someone who can know, else a step
that counts; one card per Polymarket event, story family (never a mention
market's quoted words or a ladder's dates) and decider (a role in
capitals names none), and one per piece of news; three whenever three
candidates exist, never padded; the labels; a step on a card's face only
when one moved it up; a card's headlines, each report once, by its
original; its timing (Polymarket's endDate in UTC and Toronto time, when
the list was written, the time left from then to the market's end or a
dated answer's reveal day); open.json's days cut to three, and its rules.

Whole runs: a first day's cards; the second reading asked only for the
stories that would take the places, having to agree, one a story whatever
its days; a refused second reading costing only its story; no step and
still three cards; every card checked each day with its own steps, and no
card without an "already out" reading made that day; the models down (the
last cards that can still take a place stay, none added, "not updated
today"); one story's reading failing; a re-run on the same news asking
nothing; a re-run while the model is down keeping the day's list; every
step reading refused stopping only the step readings; a rebuild reading no
new step; naming down; a changed event read again; a dry run asking
nothing; the consistency test's files.

The run's time budget on a fake clock (no step reading starts in the time
kept for "already out", which stops when the budget is spent; what was
read is kept and the list is made from it; a killed run keeps its
readings; news past the budget, or down, keeps the last list); a busy
model's long pause (after three busy answers, reset by an answer, never
past the budget); the step readers stopping once the model is down; the
catch-up run (nothing to read: nothing done; only what the day's run left
is read, with no search, naming or new pool entry; searches not stored: it
stops first; a reading that changes nothing leaves the list byte for
byte). And a gated run (a daily-run step's, watchlist.steps.Gate): its
clients trying a step reading twice and an open model request once, ask
giving up after busy_tries busy failures, a busy step reading left (never
failed, never the model down) and three in a row stopping the readings,
nothing asked while the check says busy, no check with nothing to ask, the
next run asking only what a waiting one left, and naming and "already out"
waiting instead of calling the model down.
"""
import contextlib
import csv
import io
import itertools
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from watchlist import ai, kinds as K, opennow as O, problems as K_PROBLEMS, store  # noqa: E402
from watchlist.common import DAY, Budget, to_epoch  # noqa: E402

NOW = to_epoch("2026-11-13T09:00:00Z")


def two_readings(fn):
    """Run a test with two news searches for a first-group story, two step readings and two "already out"
    readings a story (the code keeps these settings; the daily run searches and reads once:
    LISTS open_searches_per_story, open_step_readings and open_out_readings)."""
    def run():
        saved = (O.SEARCHES_PER_STORY, O.STEP_READINGS, O.OUT_READINGS, O.OUT_RUNS)
        O.SEARCHES_PER_STORY, O.STEP_READINGS, O.OUT_READINGS, O.OUT_RUNS = 2, 2, 2, (1, 2)
        try:
            return fn()
        finally:
            O.SEARCHES_PER_STORY, O.STEP_READINGS, O.OUT_READINGS, O.OUT_RUNS = saved
    run.__name__ = fn.__name__
    return run



# ── pool ─────────────────────────────────────────────────────────────────────

def market(mid, question, end="2027-01-01T00:00:00Z", volume=50_000, prices=("0.1", "0.9"), **kw):
    m = {"id": str(mid), "question": question, "slug": f"m{mid}", "endDate": end, "volumeNum": volume,
         "outcomes": '["Yes", "No"]', "outcomePrices": json.dumps(list(prices)), "active": True, "closed": False,
         "description": kw.pop("description", f"This market will resolve to Yes if {question}")}
    m.update(kw)
    return m


def event(eid, title, markets, **kw):
    return dict({"id": str(eid), "slug": f"e{eid}", "title": title, "markets": markets}, **kw)


def test_named_day():
    assert O.named_day("Kraken IPO by December 31, 2026?", to_epoch("2027-01-01T00:00:00Z")) == "2026-12-31"
    assert O.named_day("Lutnick out by December 31?", to_epoch("2027-01-01T00:00:00Z")) == "2026-12-31"
    assert O.named_day("Rubio out by November 30?", to_epoch("2026-12-01T00:00:00Z")) == "2026-11-30"
    assert O.named_day("X in 2026?", to_epoch("2027-01-01T00:00:00Z")) == "2026-12-31"     # midnight: the day before
    assert O.named_day("X before 2027?", to_epoch("2026-12-31T12:00:00Z")) == "2026-12-31"
    # the end of the day in US Eastern time (23:59 EST is 04:59 UTC the next day)
    assert O.named_day("Will Tesla sell a Cybercab for 30k or less in 2026?", to_epoch("2027-01-01T04:59:00Z")) == "2026-12-31"
    assert O.named_day("Jury Winner", to_epoch("2026-11-15T04:59:00Z")) == "2026-11-14"
    assert O.named_day("X by Jan 31?", to_epoch("2027-02-01T00:00:00Z")) == "2027-01-31"
    assert O.named_day("X", None) is None
    # rules that write two dates near the end: the deadline is the one written with its time of day, never a release
    # date or the start of a range (Nov 29: "Will Dune: Part Three be delayed?" said December 18, its release date,
    # and the Trump meetings "in 2026" January 1)
    dune = ("Dune: Part Three is expected to be released on December 18, 2026. This market will resolve to \"Yes\" if "
            "a new release date later than the one stated above is officially announced by December 17, 2026, 11:59 PM "
            "ET. Otherwise, this market will resolve to \"No\".")
    assert O.named_day("Will Dune: Part Three be delayed?", to_epoch("2026-12-18T04:59:00Z"), dune) == "2026-12-17"
    meet = ("This market will resolve to \"Yes\" if the listed individual meets with Donald Trump between January 1, "
            "and December 31, 2026, 11:59 PM ET. Otherwise, this market will resolve to \"No\".")
    assert O.named_day("Will Trump meet with Jair Bolsonaro in 2026?", to_epoch("2027-01-01T04:59:00Z"), meet) == \
        "2026-12-31"
    venezuela = "This market will resolve to the individual who holds the position on Dec 31, 2026 at 12 PM ET."
    assert O.named_day("Venezuela leader end of 2026?", to_epoch("2026-12-31T00:00:00Z"), venezuela) == "2026-12-31"
    # a date with no time of day still counts when the rules write no timed one near the end
    oscars = ("For the 99th Academy Awards in 2027, nominations are scheduled to be announced on January 21, followed by "
              "the ceremony on March 14, 2027. If no nominations are declared by March 14, 2027, 11:59 PM ET, this "
              "market will resolve to \"No\".")
    assert O.named_day("Will Andrew Scott be nominated for Best Actor?", to_epoch("2027-01-21T00:00:00Z"), oscars) == \
        "2027-01-21"


def test_walk_pool_rules():
    evs = [
        event(1, "Jane Roe out as Secretary of Widgets by...?",
              [market(11, "Jane Roe out as Secretary of Widgets by December 31?"),
               market(12, "Jane Roe out as Secretary of Widgets by November 13?", end="2026-11-13T12:00:00Z"),
               market(13, "Jane Roe out by October 31?", closed=True)]),
        event(2, "Fed decision in December?", [market(21, "Fed decreases interest rates by 25 bps after December 2026 meeting?")]),
        event(3, "Small market?", [market(31, "Will Acme launch a widget by December 31?", volume=5_000)]),
        event(4, "Nearly decided?", [market(41, "Will Acme launch a gadget by December 31?", prices=("0.995", "0.005"))]),
        event(5, "Entered earlier, now at 99c", [market(51, "Will Globex launch a gadget by December 31?",
                                                        prices=("0.999", "0.001"))]),
        event(6, "Lakers vs Celtics", [market(61, "Lakers vs Celtics", tags=[{"slug": "sports"}])]),
        # a count over a month (Nov 29's rank 12, a weapons_test candidate): a public count, out before any model
        event(8, "Number of North Korea Missile Tests in November 2026?",
              [market(81, "Will there be exactly 2 North Korea tests in November 2026?", end="2026-12-01T04:59:00Z")]),
    ]
    pool, entering, counts = O.walk_pool(evs, NOW, {"5": {"under_99c": 1}})
    ids = [e["id"] for e in pool]
    assert ids == ["1", "5"], ids
    assert counts["market: counted or charted in public (views, box office, charts, ...)"] == 1, dict(counts)
    assert [(e["id"], capped) for e, capped in entering] == [("1", [])]       # 5 entered on an earlier day
    roe = pool[0]
    assert [m["id"] for m in roe["markets"]] == ["11"]                         # due within 12 h, closed: out
    assert roe["markets"][0]["until"] == "2026-12-31"
    assert counts["market: due within 12 hours"] == 1 and counts["market: volume"] == 1
    assert counts["event: an outcome at 99c or more when it first entered"] == 1
    assert any(k.startswith("market: embargoed release") for k in counts)
    assert "price" not in json.dumps({k: v for k, v in roe.items() if k != "markets"})
    # an entry stored as failing the check stays out, whatever the price now
    pool, _, _ = O.walk_pool(evs[:1], NOW, {"1": {"under_99c": 0}})
    assert pool == []
    # a market at 99c or more when its event first entered never enters, whatever its price later
    ladder = event(7, "Acme CEO out by...?", [market(71, "Acme CEO out by November 30?", prices=("0.995", "0.005")),
                                              market(72, "Acme CEO out by December 31?")])
    pool, entering, _ = O.walk_pool([ladder], NOW, {})
    assert entering[0][1] == ["71"] and [m["id"] for m in pool[0]["markets"]] == ["72"]
    ladder["markets"][0]["outcomePrices"] = json.dumps(["0.5", "0.5"])
    pool, _, _ = O.walk_pool([ladder], NOW, {"7": {"under_99c": 1, "capped": ["71"]}})
    assert [m["id"] for m in pool[0]["markets"]] == ["72"]


def test_story_key_and_query():
    assert O.story_key("Howard Lutnick out as Secretary of Commerce by...?") == "howard lutnick out as secretary of commerce"
    assert O.story_key("X by November 30?") == O.story_key("X by December 31, 2026?") == "x"
    assert O.title_query("Israel x Iran ceasefire continues through...?") == "Israel Iran ceasefire continues"
    assert O.title_query("Will Trump visit North Korea by...?") == "Trump visit North Korea"


def _pool_event(eid, title, question, kind_rule=True):
    e = O.pool_event(event(eid, title, [market(eid * 10, question)]), [market(eid * 10, question)])
    e["filing"] = K.file_event(title, question)
    return e


def test_make_stories_merge_by_names():
    a = _pool_event(1, "Pete Hegseth out as Secretary of War by...?", "Pete Hegseth out as Secretary of War by December 31?")
    b = _pool_event(2, "Hegseth out before 2027?", "Hegseth out before 2027?")
    c = _pool_event(3, "Jane Roe out as Secretary of Widgets by...?", "Jane Roe out as Secretary of Widgets by December 31?")
    names = {"subject": "Pete Hegseth", "short": "Hegseth", "post": "the Defense Department", "decider": "Trump"}
    stored = {e["id"]: {"kind": "us_official", "names": names, "source": "rule", "version": O.NAMES_VERSION,
                        "text_sha1": O.text_sha1(e), "story": None} for e in (a, b)}
    st = O.make_stories([a, b, c], stored, {"1": 100, "2": 200, "3": 50})
    assert len(st) == 2, list(st)
    heg = st[O.story_key(a["title"])]
    assert sorted(e["id"] for e in heg["events"]) == ["1", "2"] and heg["names"] == names
    roe = st[O.story_key(c["title"])]
    assert roe["kind"] == "us_official" and roe["names"] is None and roe["group"] == 1
    # a changed text or another names prompt asks again; a person's filing always holds
    stored["1"]["text_sha1"] = "old"
    stored["2"]["version"] = "open-names-0"
    st = O.make_stories([a, b], stored)
    assert all(s["names"] is None for s in st.values())
    stored["1"] = dict(stored["1"], source="person")
    assert O.make_stories([a], stored)[O.story_key(a["title"])]["names"] == names


def test_check_names():
    text = "Howard Lutnick out as Secretary of Commerce by...? || Howard Lutnick out as Secretary of Commerce by December 31?"
    good = {"kind": "us_official", "subject": "Howard Lutnick", "short": "Lutnick", "aliases": ["Commerce Secretary Lutnick"],
            "decider": "Trump", "others": [], "other": "", "post": "the Commerce Department", "what": "", "which": "",
            "question": "", "search_names": "Howard Lutnick", "search_event": "\"Howard Lutnick\" resign OR fired site:x.com"}
    kind, names = O.check_names("us_official", good, text)
    assert kind == "us_official" and names["subject"] == "Howard Lutnick" and "what" not in names
    assert names["search_event"] == "Howard Lutnick resign OR fired"            # quotes and operators out
    assert K.card_text(kind, names)["question"] == "Will Howard Lutnick leave the Commerce Department?"
    assert O.check_names("us_official", dict(good, subject="Gina Raimondo"), text) == (None, None)   # not the market's words
    assert O.check_names("us_official", dict(good, post=""), text) == (None, None)                  # a slot the kind needs
    assert O.check_names("us_official", dict(good, subject="Howard Lutnick odds"), text) == (None, None)
    beto = "Will Beto O’Rourke announce a Presidential run before 2027?"
    assert O.check_names("candidacy_or_party", dict(good, subject="Beto O’Rourke", short="O’Rourke",
                                                    what="a presidential run", post=""), beto)[1]  # "Beto" is no bet
    jury = {"subject": "", "what": "the Eurovision Asia 2026 Jury Prize", "which": "Which act", "decider": "", "post": "",
            "search_names": "Eurovision Asia 2026", "search_event": "Eurovision Asia 2026 jury winner"}
    kind, n = O.check_names("jury_prize", dict(good, **jury), "Eurovision Asia 2026: Jury Winner")
    assert n["subject"] == "Eurovision Asia 2026"                     # its plain name, in the market's title
    bad = O.check_names("us_official", dict(good, short="Lutnick bets"), text)[1]
    assert bad and "short" not in bad                                         # a betting word is dropped, never written
    # ... a needed one too: the kind's usual decider stands in, the word is never written
    assert O.check_names("us_official", dict(good, decider="the bettors"), text)[1]["decider"] == "the President"
    # an unfiled event: the model's kind from the fixed list, or nothing
    assert O.check_names(None, dict(good, kind="us_official"), text)[0] == "us_official"
    assert O.check_names(None, dict(good, kind="none"), text) == (None, None)
    assert O.check_names(None, dict(good, kind="made_up"), text) == (None, None)
    assert O.clean_query("OR Acme Globex merger OR") == "Acme Globex merger"
    # the short form anchors a subject the market writes only in part; a short form of someone else does not
    blank = dict({s: "" for s in O._NAME_SLOTS}, aliases=[], others=[])
    musk = dict(blank, subject="Elon Musk", short="Musk", decider="Tesla's board", post="Tesla's chief executive")
    assert O.check_names("company_exec", musk, "Musk out as Tesla CEO before 2027?")[1]["subject"] == "Elon Musk"
    assert O.check_names("us_official", dict(good, subject="Gina Raimondo", short="Lutnick"), text) == (None, None)
    # a kind whose question takes no subject: the post the market names becomes the subject headlines must name
    bond = O.check_names("casting", dict(blank, decider="the producers", post="James Bond"), "Next James Bond actor?")[1]
    assert bond["subject"] == "James Bond"
    # a market that names the outcome, not who acts: the outcome anchors it and is a name headlines may use
    grok = O.check_names("ai_model_release", dict(blank, subject="xAI", short="xAI", what="Grok 5"),
                         "Grok 5 released by...?")[1]
    assert grok["subject"] == "xAI" and grok["aliases"] == ["Grok 5"]
    assert O.check_names("us_official", dict(good, subject="Gina Raimondo", short="",
                                             post="Secretary of Commerce"), text) == (None, None)


def test_the_card_shows_polymarkets_own_question():
    # the kind's templates changed what a market asks ("launch" for "announce ... in 2026") or garbled it ("carry
    # out a target of"): the card and the models read Polymarket's own question, tidied by fixed rules
    rules = ("This market will resolve to \"Yes\" if OpenAI officially announces a consumer phone between November 1 "
             "and December 31, 2026, 11:59 PM ET, regardless of whether or when the product is released. Otherwise, "
             "this market will resolve to \"No\".")
    ev = O.pool_event(event(9, "Will OpenAI announce a phone in 2026?", [
        market(91, "Will OpenAI announce a phone in 2026?", end="2027-01-01T04:59:00Z", description=rules)]),
        [market(91, "Will OpenAI announce a phone in 2026?", end="2027-01-01T04:59:00Z", description=rules)])
    story = {"kind": "product_launch", "names": {"subject": "OpenAI", "what": "a phone", "decider": "OpenAI"},
             "events": [ev], "head": ev, "place": "any_day"}
    t = O.sentences(story, NOW)
    assert t["question"] == "Will OpenAI announce a phone in 2026?", t                  # not "Will OpenAI launch a phone?"
    assert t["settles"] == ("This market will resolve to \"Yes\" if OpenAI officially announces a consumer phone "
                            "between November 1 and December 31, 2026, 11:59 PM ET, regardless of whether or when the "
                            "product is released."), t["settles"]
    # the template stays only for who knows first
    assert t["who_knows"] == "If it happens, OpenAI's leaders and launch team will know the date before the public does."
    assert t["question"] == O.polymarket_block(story, NOW)["question"]
    # the fixed rules: " x " between two names is an en dash, a blank deadline is the market's own, spaces tidied
    assert O.clean_question("Will Masoud Pezeshkian attend a US x Iran diplomatic meeting by December 31, 2026?") == \
        "Will Masoud Pezeshkian attend a US–Iran diplomatic meeting by December 31, 2026?"
    assert O.clean_question("Israel x Iran ceasefire continues through Nov 30?") == "Israel–Iran ceasefire continues through Nov 30?"
    assert O.clean_question("Kraken IPO by ___ ?", "2026-12-31") == "Kraken IPO by December 31, 2026?"
    assert O.clean_question("Next Israeli Minister of Defense by...?", "2027-03-31") == \
        "Next Israeli Minister of Defense by March 31, 2027?"
    assert O.clean_question("Jane Roe out by...?") == "Jane Roe out?" and O.clean_question("  Next  Fed chair ?") == "Next Fed chair?"
    assert O.clean_question("Will Tesla sell 5 x more cars?") == "Will Tesla sell 5 x more cars?"     # not two names
    for q in ("Will Elon Musk step down as X CEO by December 31?", "Will X Corp sue Media Matters again?"):
        assert O.clean_question(q) == q, q                                   # a capital X is the company
    assert O.long_day("2026-11-30") == "November 30, 2026" and O.long_day(None) == ""
    # the sentence of the rules that resolves it: the "Yes" one, else the first about resolving, else the first
    assert O.resolving_sentence("Background first. This market resolves to Yes if Acme names a new chief executive "
                                "by December 31. Otherwise No.") == \
        "This market resolves to Yes if Acme names a new chief executive by December 31."
    assert O.resolving_sentence("The resolution source is Acme's own press release. More text.") == \
        "The resolution source is Acme's own press release."
    assert O.resolving_sentence("Some text only") == "Some text only" and O.resolving_sentence("") == ""
    # after "leave", a title becomes an office and a bare body takes "the" (who knows first still takes the names)
    for post, want in (("Secretary of Commerce", "office as Secretary of Commerce"), ("Senate", "the Senate"),
                       ("Israel's prime minister", "office as Israel's prime minister"),
                       ("the Commerce Department", "the Commerce Department"), ("his post", "his post")):
        assert O.tidy_names("us_official", {"subject": "Jane Roe", "post": post, "decider": "Trump"})["post"] == want, post
    # "x" between two sides is written "and" when the names are checked
    text = "China x India military clash by...? || China x India military clash by December 31?"
    ans = {"kind": "clash", "subject": "China x India", "short": "", "aliases": [], "decider": "", "others": [],
           "other": "", "post": "", "what": "", "which": "", "question": "", "search_names": "China India",
           "search_event": "China India clash"}
    assert O.check_names("clash", ans, text)[1]["subject"] == "China and India"
    assert O.tidy_names("product_launch", {"subject": "Tesla", "what": "a Cybercab for 30k or less"})["what"] == \
        "a Cybercab for $30,000 or less"
    # a whole event is asked by its title; a market without rules is settled by a Yes to its question
    bare = _pool_event("e8", "Russia x NATO military clash by...?", "Will Russia invade a NATO country by December 31?")
    bare["markets"][0]["description"] = ""
    t = O.sentences({"kind": "planned_strike_or_op", "names": {"subject": "Russia", "what": "an invasion"},
                     "events": [bare], "head": bare}, NOW)
    assert t["question"] == "Will Russia invade a NATO country by December 31?"
    assert t["settles"] == 'a Yes to the market\'s own question, "Will Russia invade a NATO country by December 31?"'
    # a merged story whose markets are due together is asked its head's question (the event that entered the pool
    # first), never the one that sorts first: Ilhan Omar's card asks "federally charged", not "arrested"
    evs = [event(61, "Ilhan Omar federally charged by...?", [market(610, "Ilhan Omar federally charged by December 31?")]),
           event(62, "Ilhan Omar arrested by...?", [market(620, "Ilhan Omar arrested by December 31?")])]
    conn = store.connect(":memory:")
    for e, entered in zip(evs, (NOW - 5 * DAY, NOW - DAY)):
        store.save_filing(conn, e["id"], "charge_or_arrest", {"subject": "Ilhan Omar", "short": "Omar",
                                                              "decider": "the Justice Department"}, "person")
        store.record_pool_entry(conn, e["id"], e["slug"], e["title"], True, entered)
    r = O.Run(conn, NOW, walk=lambda: evs)
    r.build_pool()
    r.build_stories()
    (omar,) = r.stories.values()
    assert omar["head"]["title"] == "Ilhan Omar federally charged by...?" and len(omar["events"]) == 2
    asked = "Ilhan Omar federally charged by December 31?"
    assert O.polymarket_block(omar, NOW)["question"] == asked and r.step_item(omar)["question"] == asked
    assert r.item(omar, [], "s0")["question"] == asked


def _ceasefire_story(events, head, place="any_day"):
    return {"key": "russia ukraine ceasefire", "events": events, "head": head, "place": place, "group": 1,
            "kind": "ceasefire_peace", "headlines": [],
            "names": {"subject": "Russia and Ukraine", "short": "Russia", "what": "a ceasefire agreement"}}


def test_the_card_asks_a_deadline_with_time_left():
    # Nov 29's Russia-Ukraine card asked "ceasefire agreement by November 30, 2026?", a market that closed the next
    # day at 23:59 ET, beside the same event's December 31: an any-day card asks the nearest deadline at least
    # CARD_DAYS_LEFT (3) days away, else the nearest; of the markets due that day, the head event's
    now = to_epoch("2026-11-30T01:00:00Z")                        # 2026-11-29 20:00 Toronto, that day's run
    agreement = event(47, "Russia x Ukraine ceasefire agreement by...?", [
        market(471, "Russia x Ukraine ceasefire agreement by November 30, 2026?", end="2026-12-01T04:59:00Z"),
        market(472, "Russia x Ukraine ceasefire agreement by December 31, 2026?", end="2027-01-01T04:59:00Z"),
        market(473, "Russia x Ukraine ceasefire agreement by January 31, 2027?", end="2027-02-01T04:59:00Z")])
    truce = event(48, "Russia x Ukraine Ceasefire by...?", [
        market(481, "Russia x Ukraine ceasefire by December 31, 2026?", end="2026-12-31T21:59:00Z")])
    a, t = (O.pool_event(e, e["markets"]) for e in (agreement, truce))
    story = _ceasefire_story([a, t], a)
    pm = O.polymarket_block(story, now)
    assert pm["question"] == "Russia–Ukraine ceasefire agreement by December 31, 2026?", pm      # not "ceasefire by"
    assert pm["until"] == "2026-12-31" and pm["url"] == "https://polymarket.com/event/e47"
    assert pm["other_dates"] == ["2026-11-30", "2027-01-31"]          # the nearer date is still one Polymarket asks
    # the card, the ranking's deadline and both readings ask the same market
    step = {"title": "Zelensky says Ukraine is ready for a ceasefire along the front line", "source": "Reuters",
            "published": O._iso_z(now - 3600)}
    card = O.build_card(story, {"place": "new step"}, "new", "2026-11-29", [step], None, now)
    assert card["question"] == pm["question"] and card["polymarket"]["question"] == pm["question"]
    assert card["timing"]["until"] == "2026-12-31" and card["polymarket"]["url"] == pm["url"]
    r = O.Run(store.connect(":memory:"), now)
    r.stories, r.thread, r.model_steps = {story["key"]: story}, {}, {story["key"]: {"both": [step]}}
    (row,), _, _ = r.rows({})
    assert row["deadline"] == "2026-12-31" and O.takes_a_place(row)
    assert r.step_item(story)["question"] == pm["question"] and r.step_item(story)["deadline"] == "December 31, 2026"
    assert r.item(story, [], "s0")["question"] == pm["question"]
    # with 3 days left or more the nearest stands; with less, the next; none with 3 days left: the nearest
    nov30 = to_epoch("2026-12-01T04:59:00Z")
    assert O.polymarket_block(story, nov30 - 3 * DAY)["until"] == "2026-11-30"
    assert O.polymarket_block(story, nov30 - 3 * DAY + 1)["until"] == "2026-12-31"
    only = O.pool_event(agreement, agreement["markets"][:1])
    assert O.polymarket_block(_ceasefire_story([only], only), now)["question"] == \
        "Russia–Ukraine ceasefire agreement by November 30, 2026?"
    # a head event with no market that day: the other event's, the nearest with 3 days left
    rest = O.pool_event(agreement, [agreement["markets"][0], agreement["markets"][2]])
    assert O.polymarket_block(_ceasefire_story([rest, t], rest), now)["question"] == \
        "Russia–Ukraine ceasefire by December 31, 2026?"
    # a dated answer keeps its nearest date, a day away or not: its answer coming out soon is why it has a place
    prize = event(49, "Turner Prize 2026 winner?", [
        market(491, "Will Sam Artist win the Turner Prize 2026?", end="2026-12-01T00:00:00Z")])
    later = event(50, "Turner Prize 2027 winner?", [
        market(501, "Will Sam Artist win the Turner Prize 2027?", end="2027-12-01T00:00:00Z")])
    p, q = (O.pool_event(e, e["markets"]) for e in (prize, later))
    dated = {"key": "turner", "events": [p, q], "head": p, "place": "dated", "kind": "jury_prize", "group": 1,
             "names": {"what": "the Turner Prize 2026", "which": "Who"}}
    assert O.polymarket_block(dated, now)["question"] == "Will Sam Artist win the Turner Prize 2026?"


def test_a_cards_deadline_is_its_own_markets():
    # Nov 29: "Trump meets with Kim Jong Un by December 31, 2026?" was due January 1 and its card said "until
    # 2027-01-01", while its market ends at 23:59 on December 31 in Toronto: its deadline had been merged with the "in
    # 2026" market's, which ends a day later. The card's deadline, the ranking's due day and the step reading's
    # deadline are the card market's own; only the other dates merge deadlines a day apart
    now = to_epoch("2026-11-30T01:00:00Z")                        # 2026-11-29 20:00 Toronto, that day's run
    kim = event(71, "Trump meets with Kim Jong Un by...?", [
        market(711, "Will Trump meet with Kim Jong Un by November 30, 2026?", end="2026-12-01T04:59:00Z"),
        market(712, "Trump meets with Kim Jong Un by December 31, 2026?", end="2027-01-01T04:59:00Z"),
        market(713, "Will Trump meet with Kim Jong Un in 2026?", end="2027-01-02T04:59:00Z")])
    e = O.pool_event(kim, kim["markets"])
    assert [m["until"] for m in e["markets"]] == ["2026-11-30", "2026-12-31", "2027-01-01"]
    story = {"key": "trump meet with kim jong un", "events": [e], "head": e, "place": "any_day", "group": 1,
             "kind": "meeting_or_visit", "headlines": [],
             "names": {"subject": "Trump and Kim Jong Un", "short": "Kim", "what": "a meeting"}}
    pm = O.polymarket_block(story, now)
    assert pm["question"] == "Trump meets with Kim Jong Un by December 31, 2026?" and pm["until"] == "2026-12-31"
    assert pm["other_dates"] == ["2026-11-30"]                    # January 1 is the card's own deadline, merged
    card = O.build_card(story, {"place": "deadline"}, "new", "2026-11-29", [], None, now)
    assert card["timing"]["until"] == "2026-12-31" and card["timing"]["ends_local"] == "2026-12-31T23:59:00-05:00"
    assert card["polymarket"]["other_dates"] == ["2026-11-30"]
    r = O.Run(store.connect(":memory:"), now)
    r.stories, r.thread, r.model_steps = {story["key"]: story}, {}, {}
    (due, m) = r.due_of(story["key"])
    assert due == "2026-12-31" and m["id"] == "712"
    assert r.step_item(story)["deadline"] == "December 31, 2026"
    # a blank deadline is filled with the card market's own
    blank = event(72, "Kraken IPO by ___ ?", [market(721, "Kraken IPO by ___ ?", end="2027-01-01T04:59:00Z"),
                                              market(722, "Kraken IPO in 2026?", end="2027-01-02T04:59:00Z")])
    b = O.pool_event(blank, blank["markets"])
    ipo = dict(story, key="kraken ipo", events=[b], head=b, kind="ipo_filing", names={"subject": "Kraken"})
    assert O.polymarket_block(ipo, now)["question"] == "Kraken IPO by December 31, 2026?"


def test_ceasefire_continues_names_by_rule():
    model = {"subject": "Israel and Iran", "what": "a ceasefire", "decider": "", "search_names": "Israel Iran ceasefire",
             "search_event": "Israel Iran ceasefire continues", "aliases": ["Iranian"]}
    n = O.rule_names({"title": "Israel x Iran ceasefire continues through...?"}, "planned_strike_or_op", model)
    t = K.card_text("planned_strike_or_op", n)
    assert t["question"] == "Will Israel or Iran carry out a strike on the other?"
    assert t["who_knows"] == ("If it happens, Israel's and Iran's leaders and the officers planning it will know before "
                              "the public does.")
    assert n["search_event"] == "Israel Iran strike attack" and n["aliases"] == ["Iranian"]
    us = O.rule_names({"title": "US x Iran effective ceasefire continues through November 30?"}, "planned_strike_or_op",
                      model)
    assert K.card_text("planned_strike_or_op", us)["question"] == "Will the US or Iran carry out a strike on the other?"
    # other kinds and other titles keep the model's names
    assert O.rule_names({"title": "Russia x Ukraine ceasefire in 2026?"}, "ceasefire_peace", model) is model
    assert O.rule_names({"title": "Israel strikes Lebanon by...?"}, "planned_strike_or_op", model) is model


def test_names_prompt():
    p = O.names_prompt([{"id": "n0", "title": "Jane Roe out by...?", "kind": None,
                         "questions": ["Jane Roe out by December 31?", "Jane Roe out by December 31?"]},
                        {"id": "n1", "title": "Acme IPO?", "kind": "ipo_filing", "questions": ["Acme IPO?"]}])
    assert "Kind: choose" in p and "Kind: ipo_filing" in p and p.count("Jane Roe out by December 31?") == 1
    assert "- us_official [any_day]: Will {subject} leave {post}?" in p and "{question}" in p
    assert not re.search(r"\b(volume|outcomePrices|price of|\d+%)", p)
    # Open now's model words on a card are the names in its sentences: the prompt states their cap (the security
    # review of 2026-12-04), and a longer name is refused whole, never cut (the kind's usual one stands in)
    assert "Each slot is at most 80 characters (the question at most 160)." in p
    assert O._clean("x" * 80) == "x" * 80 and O._clean("x" * 81) == "" and O._clean("Jane " + "Roe" * 30) == ""
    assert O._clean("y" * 160, 160) == "y" * 160 and O._clean("y" * 161, 160) == ""


# ── copies, headlines ────────────────────────────────────────────────────────

GIVEN = [
    {"title": "White House discussing Howard Lutnick's future as Commerce secretary, people familiar say",
     "source": "Reuters", "published": "2026-11-12T18:19:11Z", "url": "u1"},
    {"title": "Trump ‘considering sacking Lutnick’ in wake of Nvidia scandal", "source": "The Telegraph",
     "published": "2026-11-12T21:36:00Z", "url": "u2"},
    {"title": "Commerce secretary faces bipartisan pressure", "source": "NBC News", "published": "2026-11-12T10:00:00Z",
     "url": "u3"},
    {"title": "Trump Backs Lutnick Despite Uproar Over Nvidia Chip Controls", "source": "Bloomberg",
     "published": "2026-11-12T15:29:23Z", "url": "u4"},
]
LUT = {"subject": "Howard Lutnick", "short": "Lutnick"}


def test_check_steps():
    given = [dict(h) for h in GIVEN]
    parsed = {"headlines": [
        {"n": 1, "who_acts": "White House", "what": "discussing Lutnick's future", "category": "step"},
        {"n": 2, "who_acts": "the President", "what": "considering sacking Lutnick", "category": "step"},  # not in it
        {"n": 2, "who_acts": "Trump", "what": "again", "category": "step"},                  # given twice: ignored
        {"n": 7, "who_acts": "Commerce", "what": "no such number", "category": "step"},      # not given: ignored
        {"n": 3, "who_acts": "", "what": "pressure", "category": "not_deciders"},
        {"n": 4, "who_acts": "Trump", "what": "backs Lutnick", "category": "denial"},
        {"n": "x", "who_acts": "Trump", "what": "?", "category": "step"},
    ]}
    d = O.check_steps(parsed, given)
    assert [h["url"] for h in d["steps"]] == ["u1"], d
    assert [h["url"] for h in d["against"]] == ["u4"] and d["already_out"] == []
    # a step away, a plan past the deadline and a no from the other side go against a step, as a denial does; a
    # retold report is no step (Eisenkot's rebuff of Netanyahu's offer, 2026-11-29, was read as "not the deciders")
    for cat, against in (("step_away", True), ("past_deadline", True), ("rejected", True), ("retold", False),
                         ("other_event", False), ("not_deciders", False)):
        d = O.check_steps({"headlines": [{"n": 1, "who_acts": "Trump", "what": "x", "category": cat}]}, given[3:])
        assert (d["against"] == [O._bare(given[3])]) == against and d["steps"] == [], cat
    assert set(O.AGAINST) == {"denial", "rejected", "step_away", "past_deadline"} and \
        set(O.AGAINST) < set(O.STEP_CATEGORIES)
    assert O.STEP_SCHEMA["properties"]["headlines"]["items"]["properties"]["category"]["enum"] == \
        list(O.STEP_CATEGORIES)
    d = O.check_steps(parsed, given)
    assert d["answered"] == [O._key(given[i]) for i in (0, 1, 2, 3)] and d["categories"]["2"] == "step"
    assert d["notes"] == {"a step whose 'who acts' is not in its headline": 1,
                          "a number not given, or given twice": 2, "no number": 1}, d["notes"]
    assert O.check_steps(None, given)["answered"] == [] and O.check_steps({"headlines": "x"}, given)["steps"] == []
    # "who acts" must be words of that very headline (a number pointing at the wrong headline fails it)
    assert O.actor_in_headline("Nvidia's board", "Nvidia board weighs CEO Huang's future")
    assert not O.actor_in_headline("Nvidia's board", "SpaceX and Tesla talks progress")
    assert not O.actor_in_headline("", "Anything")


def test_step_prompt_and_candidates():
    item = {"question": "Howard Lutnick out as Secretary of Commerce by December 31?", "deadline": "December 31, 2026",
            "settles": "This market will resolve to Yes if Howard Lutnick leaves office as Secretary of Commerce.",
            "deciders": "the President", "subject": "Howard Lutnick", "rules": "This market will resolve to Yes if ..."}
    p = O.step_prompt(item, GIVEN[:2])
    assert p.startswith("You read news headlines") and "Who decides whether it happens: the President" in p
    # the market's own question, its deadline and the sentence of its rules that resolves it (open-step-2)
    assert "Market question: Howard Lutnick out as Secretary of Commerce by December 31?" in p
    assert "Deadline: December 31, 2026" in p
    assert "What resolves it, in its rules: This market will resolve to Yes if Howard Lutnick leaves office" in p
    assert '"step": the President, or people acting for them' in p and "more likely to happen by the deadline" in p
    for cat in ('"step_away"', '"past_deadline"', '"retold"', '"denial"'):
        assert f"- {cat}:" in p, cat
    assert "[1] 2026-11-12 18:19 UTC · Reuters · White House discussing" in p and "[2] 2026-11-12 21:36 UTC" in p
    assert "[3]" not in p and "price" not in p.split("Market question:")[1].split("Numbered")[0].lower()
    assert "Deadline: none given" in O.step_prompt(dict(item, deadline=""), GIVEN[:1])
    # one reading is given every on-topic headline of the last 7 days, up to 12 (step words only order them):
    # unread first, then a step word, a leak, an agency, the newest
    hs = [_h("Board weighs plan", 2, "Blog"), _h("Board weighs plan, sources say", 30, "Blog"),
          _h("Board weighs offer", 20, "Reuters"), _h("Plain report", 1, "Reuters"), _h("Board weighs old", 24 * 8)]
    assert [h["title"] for h in O.step_candidates(hs, set(), NOW)] == [
        "Board weighs plan, sources say", "Board weighs offer", "Board weighs plan", "Plain report"]   # no gate
    hs += [_h(f"Board weighs option {i}", 40 + i) for i in range(10)]
    got = O.step_candidates(hs, set(), NOW)
    assert len(got) == O.STEP_HEADLINES == 12 and "Board weighs old" not in [h["title"] for h in got]
    assert [h["title"] for h in got[:3]] == ["Board weighs plan, sources say", "Board weighs offer", "Board weighs plan"]
    read = {O._key(h) for h in got}
    again = O.step_candidates(hs, read, NOW)            # the two not read yet lead the next reading
    assert [h["title"] for h in again[:2]] == ["Board weighs option 9", "Plain report"], again
    assert O.step_candidates(hs, read | {O._key(h) for h in again}, NOW) == []        # nothing new: no request
    # headlines an earlier reading had to pick from but was not given (over the cap) are not new: a re-run on
    # the same news asks nothing; a new headline is read first, then the left-out ones, then the answered
    pool = {O._key(h) for h in O.week_headlines(hs, NOW)}
    assert len(pool) == 14 and O.step_candidates(hs, read, NOW, considered=pool) == []
    fresh = hs + [_h("Board weighs a new offer", 0.5, "Blog")]
    nxt = O.step_candidates(fresh, read, NOW, considered=pool)
    assert nxt[0]["title"] == "Board weighs a new offer" and len(nxt) == O.STEP_HEADLINES
    assert all(O._key(h) not in read for h in nxt[:3]) and O._key(nxt[-1]) in read, nxt
    assert O.considered_keys([{"run": 1, "data": {"considered": ["x", "y"]}}, {"run": 2, "data": {}}]) == {"x", "y"}


def test_step_reading_turns_down_gossip_and_counts_a_rebuff():
    # 2026-11-29: staffers calling Mullin an "idiot" and his regret were read as steps toward his leaving, and
    # Eisenkot's rebuff of Netanyahu's offer as "not the deciders" (CNN's was never given: the cap cut it)
    item = {"question": "Will Markwayne Mullin leave the Trump administration before 2027?", "deadline": "December 31, 2026",
            "settles": "This market will resolve to Yes if Mullin leaves the administration.", "deciders": "the President",
            "subject": "Markwayne Mullin", "rules": "This market will resolve to Yes if ..."}
    p = O.step_prompt(item, GIVEN[:1])
    for line in ("A step is a concrete move toward the outcome: talks held, an offer made, a draft or decision being "
                 "prepared, an official process started, or sources saying it will happen.",
                 "Criticism, insults, friction, regret, or rumours about someone's mood are not steps",
                 '- "rejected": the other side of the deal, offer or talks',
                 'A no from the other side of a deal or offer is "rejected", not this.',
                 '"Globex rebuffs Acme\'s merger offer" is "rejected".',
                 '"Aides call Ruritania\'s finance minister \'a liability\'" is "other_event" (criticism is not a step).'):
        assert line in p, line
    for name in ("Mullin", "Eisenkot", "Netanyahu", "idiot"):
        assert name not in O.STEP_PROMPT, name                       # made-up examples only
    # a rebuff (no step word) is given beside the twelve offers it answers, ahead of the plain reports
    offers = [_h(f"Prime minister offers rival a rotation deal, part {i}", 1 + i, "Blog") for i in range(12)]
    rebuff = _h("Israeli leadership rival rebuffs the prime minister's power-sharing plan", 20, "CNN")
    plain = _h("What a rotation government would look like", 2, "CNN")
    got = [h["title"] for h in O.step_candidates(offers + [plain, rebuff], set(), NOW)]
    assert rebuff["title"] in got and plain["title"] not in got and len(got) == O.STEP_HEADLINES
    # and a later rebuff marked by both readings takes away what the step gave: the story ranks as one with no step,
    # after those with nothing against them (a step only ranks, so it is still a candidate)
    step = (30, "Reuters", "Prime minister offers rival a rotation deal, officials say")
    r = _srow("pm-out", [step], against=[(5, "CNN", "Rival rebuffs the prime minister's power-sharing plan")])
    assert r["away"] and r["contra"] and not O.stepped(r) and O.place_of(r) == O.PLACE_DEADLINE
    assert O.takes_a_place(r)


def test_already_out_counts_an_event_called_off():
    # 2026-11-29: "Nvidia's Huang Drops Off GTC DC Keynote Lineup" was read as none for "What will Jensen Huang say
    # during his GTC keynote?", whose rules settle every market No if he does not speak
    p = O.OUT_PROMPT
    for line in ("When the market asks what happens at one scheduled event (what is said in a speech or a keynote, who "
                 "wins at a ceremony), a headline saying that very event was called off, or that the speaker will not "
                 "appear at it, means the answer is public",
                 "This applies to that event alone, never to any other market.",
                 '"Acme\'s chief drops out of the keynote" is "out"', '"Acme\'s chief may skip the keynote" is "unclear"'):
        assert line in p, line
    assert "Huang" not in p and "GTC" not in p
    assert O.OUT_SCHEMA["properties"]["answers"]["items"]["properties"]["already_out_status"]["enum"] == \
        ["none", "out", "unclear"]


@two_readings
def test_step_verdicts():
    a, b, c, d = (O._bare(_h(t, 5)) for t in ("Board weighs A", "Board weighs B", "Board denies C", "Board weighs D"))

    def rd(sha, run, given, steps, against=(), at=1):
        return {"headlines_sha1": sha, "run": run, "created_at": at,
                "data": {"given": given, "answered": [O._key(h) for h in given], "steps": list(steps),
                         "against": list(against)}}

    e = O._bare(_h("Board weighs E", 6))
    rs = [rd("s1", 1, [a, b, c, e], [a, b], [c]), rd("s1", 2, [e, c, b, a], [a, e], [c]),
          rd("s2", 1, [d, a], [d, a], at=2)]                 # a again: its verdict was set by s1
    v = O.step_verdicts(rs)
    assert [h["title"] for h in v["both"]] == ["Board weighs A"], v
    # the two readings disagree: B (the second did not mark it), E (only the second did); they never count
    assert sorted(h["title"] for h in v["one"]) == ["Board weighs B", "Board weighs E"]
    assert [h["title"] for h in v["pending"]] == ["Board weighs D"]        # no second reading yet
    assert [h["title"] for h in v["against"]] == ["Board denies C"]
    assert O.read_keys(rs, 1) == {O._key(x) for x in (a, b, c, d, e)}
    assert O.read_keys(rs, 2) == {O._key(x) for x in (a, b, c, e)}


def test_story_headlines_filter():
    raw = GIVEN + [
        {"title": "Lutnick exit odds jump on Polymarket", "source": "Yahoo", "published": "2026-11-12T11:00:00Z", "url": "o1"},
        {"title": "Lutnick out at 35.5%? Traders weigh in", "source": "CoinDesk", "published": "2026-11-12T11:00:00Z",
         "url": "o2"},
        {"title": "Lutnick weighs his options", "source": "Kalshi News", "published": "2026-11-12T11:00:00Z", "url": "o3"},
        {"title": "Lutnick talks tariffs in Detroit", "source": "AP News", "published": "2026-10-20T11:00:00Z", "url": "old"},
        {"title": "Lutnick plans trip to Asia", "source": "Local Paper", "published": "2026-11-13T07:00:00Z",
         "url": "date-only"},                                       # date-only today: counts from 23:59, not yet
        {"title": "White House discussing Howard Lutnick's future as Commerce secretary, people familiar say",
         "source": "Some Blog", "published": "2026-11-12T17:00:00Z", "url": "copy"},
        {"title": "Tariffs rise again", "source": "Reuters", "published": "2026-11-12T11:00:00Z", "url": "off"},
    ]
    hs = O.story_headlines(raw, LUT, ["Howard Lutnick"], NOW)
    urls = [h["url"] for h in hs]
    assert urls == ["u2", "u1", "u4"], urls          # newest first; odds, betting source, old, off-topic, not-yet out
    assert next(h for h in hs if h["url"] == "u1")["source"] == "Reuters"     # the agency copy wins over the blog
    # without names a word of the query decides what is on topic
    assert [h["url"] for h in O.story_headlines(raw, None, ["Tariffs"], NOW)] == ["off"]


def _h(title, hours_ago, source="Wire"):
    t = NOW - int(hours_ago * 3600)
    return {"title": title, "source": source, "published": f"{O._day(t)}T{(t % DAY) // 3600:02d}:{(t % 3600) // 60:02d}:00Z",
            "url": title, "ts": t}


def test_threads():
    shared = _h("Nvidia scandal widens", 5)
    st = {"lutnick": {"headlines": [shared, _h("Lutnick a", 2)]}, "nvidia ceo": {"headlines": [shared]},
          "huang": {"headlines": [_h("Huang b", 3), _h("Old shared", 24 * 9)]}, "x": {"headlines": [_h("Old shared", 24 * 9)]}}
    th = O.threads(st, NOW)
    assert th["lutnick"] == th["nvidia ceo"] and th["huang"] != th["lutnick"] and th["x"] != th["huang"]


# ── news: one search per event, the day's order ──────────────────────────────

def _several(eid, title, people, question="Will Trump pardon {} before 2027?"):
    """A Gamma event whose outcomes can each happen: one market per person (groupItemTitle)."""
    return event(eid, title, [market(eid * 100 + i, question.format(p), groupItemTitle=p) for i, p in enumerate(people)])


def _news(*items):
    """A fake search answering every query with these (hours ago, source, title) headlines, noting the queries."""
    asked = []

    def search(query, after=None, before=None, limit=None):
        asked.append(query)
        return [{"title": t, "source": s, "published": ts_iso(-h), "url": f"https://news/{t}"} for h, s, t in items]
    return search, asked


def _news_run(conn, walk, search, now=NOW, news_limit=None):
    r = O.Run(conn, now, walk=lambda: walk, search=search, sleep=lambda s: None, news_limit=news_limit)
    r.build_pool()
    r.build_stories()
    r.gather_news()
    return r


def test_one_search_per_event_shared_by_its_outcomes():
    pardon = _several(20, "Who will Trump pardon before 2027?", ["Jane Roe", "John Doe", "Max Moe"])
    search, asked = _news((5, "CBS News", "Trump says he would be willing to pardon Jane Roe"),
                          (6, "Politico", "Trump floats Roe pardon as Justice Department ducks questions"),
                          (7, "Reuters", "John Doe pardon request reaches the White House"),
                          (8, "Local Paper", "Trump pardons two turkeys at the White House"))
    conn = store.connect(":memory:")
    # each outcome's story has names (a person's filing): only a story that could take a place is searched
    for i, (p, short) in enumerate((("Jane Roe", "Roe"), ("John Doe", "Doe"), ("Max Moe", "Moe"))):
        store.save_filing(conn, f"20/{2000 + i}", "pardon_or_release", {"subject": p, "short": short,
                                                                         "decider": "Trump"}, "person")
    r = _news_run(conn, [pardon], search)
    keys = [O.story_key(f"Will Trump pardon {p} before 2027?") for p in ("Jane Roe", "John Doe", "Max Moe")]
    assert sorted(r.stories) == sorted(keys)
    # one search for the event: its own words and its outcomes' names joined by OR
    assert asked == ['Trump pardon "Jane Roe" OR "John Doe" OR "Max Moe"'], asked
    assert r.counts["news searches to make"] == 1 and r.counts["news: stories sharing an event's search"] == 3
    assert {k for k, _, _ in r.news_keys()} == set(keys) and len({c for _, _, c in r.news_keys()}) == 1
    assert r.searched == set(keys) and all(r.stories[k]["queries"] == asked for k in keys)
    # each story keeps the headlines that name its own outcome (a named one by its short name too)
    titles = {k: [h["title"] for h in r.stories[k]["headlines"]] for k in keys}
    assert titles[keys[0]] == ["Trump says he would be willing to pardon Jane Roe",
                               "Trump floats Roe pardon as Justice Department ducks questions"], titles
    assert titles[keys[1]] == ["John Doe pardon request reaches the White House"] and titles[keys[2]] == []
    # an outcome read as answered is never listed again: not searched for, while the event's search keeps its
    # wording all day (the later steps of the day read the same stored search)
    store.save_open_answer(conn, keys[2], "s", O.OUT_VERSION, 1, {"answered": True, "out_status": "out"})
    search, again = _news()
    r = _news_run(conn, [pardon], search)
    assert again == asked and [s["key"] for s in r.news_todo()] == keys[:2]
    # an outcome no one has named cannot take a place today (no card sentence, no reading): it is not searched, and
    # the event's search names the others
    conn2 = store.connect(":memory:")
    for i, (p, short) in enumerate((("Jane Roe", "Roe"), ("John Doe", "Doe"))):
        store.save_filing(conn2, f"20/{2000 + i}", "pardon_or_release", {"subject": p, "short": short,
                                                                          "decider": "Trump"}, "person")
    search, asked2 = _news()
    r = _news_run(conn2, [pardon], search)
    assert asked2 == ['Trump pardon "Jane Roe" OR "John Doe"'] and keys[2] not in r.searched, asked2
    # an event with more outcomes than one search can name takes as few searches as name them all
    people = [f"Person{i} Lastname{i}" for i in range(10)]
    search, asked = _news()
    conn3 = store.connect(":memory:")
    for i, p in enumerate(people):
        store.save_filing(conn3, f"21/{2100 + i}", "pardon_or_release", {"subject": p, "decider": "Trump"}, "person")
    r = _news_run(conn3, [_several(21, "Who will Trump pardon before 2027?", people)], search)
    assert len(asked) == 2 and all(len(q.split()) <= O.SHARED_WORDS for q in asked), asked
    named = [re.findall(r'"([^"]+)"', q) for q in asked]
    assert sorted(sum(named, [])) == sorted(people) and max(len(n) for n in named) <= O.SHARED_NAMES
    assert all(len(r.stories[O.story_key(f"Will Trump pardon {p} before 2027?")]["queries"]) == 1 for p in people)
    # the words of the title that only say what kind of outcome it lists are not searched for
    assert O.event_words("Which countries will recognize Israel by December 31?") == ["recognize", "Israel"]
    assert O.event_words("Who will attend a round of US-Iran peace talks by December 31?") == ["US-Iran", "peace", "talks"]
    assert O.outcome_names("Anysphere (Cursor)") == ["Anysphere", "Cursor"]
    assert O.outcome_names("Andy Jassy - Amazon") == ["Andy Jassy"] and O.outcome_names("Denver, CO") == ["Denver"]
    assert O.outcome_names("Dwayne 'The Rock' Johnson") == ["Dwayne Johnson"]
    assert O.outcome_names("≤5% Uranium Enrichment Cap (1+ Year)") == ["5 Uranium Enrichment Cap"]


def _order_events():
    return [event(31, "Acme CEO out by...?", [market(310, "Acme CEO out by December 31?")]),
            event(32, "Jane Roe charged by...?", [market(320, "Jane Roe charged by December 31?")]),
            event(33, "Supreme Court rules on the Widget Act by...?",
                  [market(330, "Supreme Court rules on the Widget Act by December 31?")]),
            event(34, "Zed Corp IPO by...?", [market(340, "Zed Corp IPO by December 31?")]),
            event(35, "Will Zedcoin launch a token by...?", [market(350, "Will Zedcoin launch a token by December 31?")]),
            event(36, "Globex x Initech military clash by...?", [market(360, "Globex x Initech military clash by December 31?")]),
            event(37, "Ruritania strikes Freedonia by...?", [market(370, "Ruritania strikes Freedonia by December 31?")])]


def _file(conn, evs, subjects=None):
    """A person's filing for each event, by its own words' kind: names with a subject (subjects[event id], else the
    title's first word), every other name its kind's sentences need, and the event's words as its search."""
    for e in evs:
        q = e["markets"][0]["question"]
        kind = K.file_event(e["title"], q).kind
        subject = (subjects or {}).get(e["id"]) or e["title"].split()[0]
        names = {"subject": subject, "search_names": O.title_query(e["title"]), "search_event": O.title_query(e["title"])}
        fill = {"post": "the chief executive", "decider": f"{subject}'s board", "what": "the prize", "other": "Coinbase",
                "question": q, "which": "Who"}
        for s in K.KINDS[kind].slots:
            names.setdefault(s, fill.get(s, subject))
        store.save_filing(conn, e["id"], kind, names, "person")


def test_the_days_searches_rotate_core_kinds_first():
    # only a story that could take a place is searched: the user's kinds (kinds.CORE_KINDS), named, its answer due.
    # The horizon's rings first (a market by November 30 is due within SOON_DAYS; the December 31 ones, 48 days
    # away, are the next ring), then the day the answer is due, then the stories searched longest ago, groups
    # taking turns
    evs = _order_events() + [event(38, "Initech CEO out by...?", [market(380, "Initech CEO out by November 30?",
                                                                         end="2026-12-01T05:00:00Z")])]
    k = {e["id"]: O.story_key(e["title"]) for e in evs}
    conn = store.connect(":memory:")
    _file(conn, evs)

    def plan(now, limit):
        r = O.Run(conn, now, walk=lambda: evs, news_limit=limit)
        r.build_pool()
        r.build_stories()
        return r, [s["key"] for s in r.news_todo()]

    r, order = plan(NOW, None)
    assert {r.stories[k[i]]["kind"] for i in "31 32 33 34 35 36 37 38".split()} == {
        "company_exec", "charge_or_arrest", "court_ruling", "ipo_filing", "token_launch_or_airdrop", "clash",
        "planned_strike_or_op"}
    assert (r.ring_of(k["38"]), r.ring_of(k["31"])) == (0, 1) and r.due_of(k["38"])[0] == "2026-11-30"
    # nothing searched yet: the one due within SOON_DAYS first, then the core kinds of the next ring, groups 1 and 2
    # taking turns (a charge and a ruling are reached as soon as the strikes); never an IPO, a crypto token or a
    # clash (not the user's kinds: they never take a place)
    assert order == [k["38"], k["31"], k["32"], k["37"], k["33"]], order
    assert not {k["34"], k["35"], k["36"]} & set(order)
    # the day's cap counts searches; the stories searched are noted in the day's record
    _, day1 = plan(NOW, 3)
    assert day1 == order[:3]
    store.save_open_day(conn, "2026-11-13", O.STATUS_UPDATED, NOW, [], info={"searched": day1})
    # the next day: the nearest ring still first; in the next, the stories never searched first, then the oldest
    _, day2 = plan(NOW + DAY, 3)
    assert day2 == [k["38"], k["37"], k["33"]], day2
    store.save_open_day(conn, "2026-11-14", O.STATUS_UPDATED, NOW + DAY, [], info={"searched": day2})
    _, day3 = plan(NOW + 2 * DAY, 3)
    assert day3 == [k["38"], k["31"], k["32"]], day3
    assert set(day1) | set(day2) | set(day3) == set(order)     # every story within 3 days at 3 searches a day
    # today's own record is not read: a re-run of the day searches in the same order
    store.save_open_day(conn, "2026-11-15", O.STATUS_UPDATED, NOW + 2 * DAY, [], info={"searched": day3})
    assert plan(NOW + 2 * DAY, 3)[1] == day3
    # the latest list's cards come first, however recently they were searched and whatever their ring
    card = {"id": k["37"], "place": "new step", "label": "new", "listed_since": "2026-11-15", "event_ids": [],
            "slugs": []}
    store.save_open_day(conn, "2026-11-15", O.STATUS_UPDATED, NOW + 2 * DAY, [card], info={"searched": day3})
    assert plan(NOW + 3 * DAY, 3)[1][:2] == [k["37"], k["38"]]
    # a search two stories share counts once, and a query already taken is free
    twins = [event(41, "Acme Globex merger officially announced by...?",
                   [market(410, "Acme Globex merger officially announced by December 31?")]),
             event(42, "Acme Globex merger announced by...?", [market(420, "Acme Globex merger announced by December 31?")]),
             _several(43, "Who will Trump pardon before 2027?", ["Jane Roe", "John Doe"])]
    conn2 = store.connect(":memory:")
    for eid, subject in (("41", "Acme and Globex"), ("42", "Globex and Acme")):
        store.save_filing(conn2, eid, "merger_acquisition", {"subject": subject, "decider": "Acme's board",
                                                             "search_names": "Acme Globex",
                                                             "search_event": "Acme Globex merger"}, "person")
    for eid, subject in (("43/4300", "Jane Roe"), ("43/4301", "John Doe")):
        store.save_filing(conn2, eid, "pardon_or_release", {"subject": subject, "decider": "Trump"}, "person")
    r = O.Run(conn2, NOW, walk=lambda: twins, news_limit=2)
    r.build_pool()
    r.build_stories()
    assert len(r.news_todo()) == 4 and len({q for _, q, _ in r.news_keys()}) == 2


def test_the_day_record_notes_the_stories_searched():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        s = O.daily(conn=conn, now=NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search,
                    out_path=os.path.join(tmp, "open.json"), news_cache_path=None, sleep=lambda s: None, workers=1,
                    news_limit=2)
    # the dated answer due in two days takes one of the two searches (it is searched every day), the rotation the other
    info = store.get_open_day(conn, "2026-11-13")["info"]
    assert info["searched"] == sorted([ACME_K, TURNER_K]) and s["counts"]["news searches"] == 2, info["searched"]
    r = O.Run(conn, NOW + DAY)
    assert r.last_searched() == {ACME_K: "2026-11-13", TURNER_K: "2026-11-13"}
    assert O.Run(conn, NOW).last_searched() == {}                       # not today's own


def test_a_dated_answer_due_soon_is_searched_every_day_and_needs_it():
    # a dated answer due within SOON_DAYS (the horizon's first ring) is searched right after the cards, ahead of the
    # stories due later (the December 31 ones are 48 days away): at a cap of 3 searches Turner's is made and
    # Ruritania's waits
    conn = store.connect(":memory:")
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search, out_path=None,
                    news_cache_path=None, sleep=lambda x: None, workers=1, news_limit=3)
    day = store.get_open_day(conn, "2026-11-13")
    assert TURNER_K in day["info"]["searched"] and RUR_K not in day["info"]["searched"], day["info"]["searched"]
    assert ("dated" in [c["place"] for c in day["cards"]]) and s["status"] == "updated"
    # a story the day's searches did not cover takes no place, whatever its "already out" reading read: Turner's
    # reading made today read no headline, which must never stand for a search
    with contextlib.redirect_stdout(io.StringIO()):
        r = O.make_run(conn, NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search, news_cache_path=None,
                       sleep=lambda x: None, workers=1)
    r.searched.discard(TURNER_K)
    with contextlib.redirect_stdout(io.StringIO()):
        picks, _, readings = r.build(store.previous_open_day(conn, r.today))
    assert TURNER_K not in [p["id"] for p in picks] and readings[TURNER_K], picks
    assert not r.checked(TURNER_K, readings[TURNER_K]) and r.checked(ROE_K, readings[ROE_K])


def test_step_readings_take_the_likeliest_steps_first():
    # the walk lists Roe first; the day's one first reading goes to Acme, whose new headlines carry three signals (a
    # leak, a news agency, two outlets), not to Roe's agency leak or Ruritania's agency report beside a second outlet
    # (two each). Its second reading follows: it would take a place
    def search(query, after=None, before=None, limit=None):
        hs = plus_search(query, after, before, limit)
        if query.startswith("Acme Globex"):
            hs.append({"title": "Globex board weighs Acme offer", "source": "Trade Blog", "published": ts_iso(-6),
                       "url": "https://news/trade"})
        return hs
    conn = store.connect(":memory:")
    c = FakeClient()
    with contextlib.redirect_stdout(io.StringIO()):
        O.daily(conn=conn, now=NOW, client=c, walk=lambda: EVENTS, search=search, out_path=None,
                news_cache_path=None, sleep=lambda s: None, workers=1, reads_left=1)
    assert _asked(c.steps_asked()) == [ACME_Q, ACME_Q], _asked(c.steps_asked())
    # the order itself: the latest list's cards, then the stories that would take the places (their evidence), then
    # the horizon's nearest ring, then the most signals, the core kinds, the newest
    r = O.Run(store.connect(":memory:"), NOW)
    r.stories = {"a": {"kind": "token_launch_or_airdrop"}, "b": {"kind": "court_ruling"}, "c": {"kind": "ipo_filing"},
                 "d": {"kind": "us_official"}, "e": {"kind": "exchange_listing"}}
    leak, wsj, blog = (O._bare(_h("Board weighs it, sources say", 3, "Reuters")), O._bare(_h("Board weighs it", 2, "WSJ")),
                       O._bare(_h("Board weighs it again", 1, "Blog")))
    assert O.step_signals([leak, wsj]) == (True, True, True) and O.step_signals([blog]) == (False, False, False)
    # d: a card (no signal); a: crypto, three signals; b, c, e: two signals each, a core kind, the rest, crypto
    jobs = [{"key": "e", "given": [leak]}, {"key": "c", "given": [leak]}, {"key": "a", "given": [leak, wsj]},
            {"key": "b", "given": [wsj, blog]}, {"key": "d", "given": [blog]}]
    assert [j["key"] for j in sorted(jobs, key=lambda j: r.step_order(j, {"d"}))] == ["d", "a", "b", "c", "e"]
    # e would take a place: right after the card
    assert [j["key"] for j in sorted(jobs, key=lambda j: r.step_order(j, {"d"}, {"e"}))] == ["d", "e", "a", "b", "c"]
    # c is due within SOON_DAYS (ring 0), the others further off: c goes before the stronger signals
    r._due = {"c": ("2026-11-20", {"end_ts": NOW + 7 * DAY})}
    assert r.ring_of("c") == 0 and r.ring_of("a") is None
    assert [j["key"] for j in sorted(jobs, key=lambda j: r.step_order(j, {"d"}))] == ["d", "c", "a", "b", "e"]
    # only the headlines new since an earlier reading count
    assert r.step_order({"key": "c", "given": [leak, blog], "new": [blog]}, set())[3] == 0


def test_a_us_blockade_lifted_is_the_us_decision():
    rules = ("This market will resolve to Yes if the United States government publicly and officially announces the "
             "end, termination, lifting, or suspension of the United States’ naval blockade on Iranian ships.")
    model = {"subject": "Iran", "short": "Iran", "what": "an end to the Iran blockade", "decider": "Iran's government",
             "aliases": ["Iranian"], "search_names": "Iran blockade", "search_event": "Iran blockade lifted Oman Hormuz"}
    title = "Iran blockade lifted before Iran-Oman Hormuz agreement?"
    assert K.file_event(title, title).kind == "emergency_measure"
    n = O.rule_names({"title": title, "rules": rules}, "emergency_measure", model)
    assert (n["subject"], n["decider"]) == ("the US", "the President") and {"Trump", "Iranian"} <= set(n["aliases"])
    t = K.card_text("emergency_measure", n)
    assert t["question"] == "Will the US order an end to the Iran blockade?"
    assert t["who_knows"] == "If it happens, the President and the officials drawing up the order will know before the public does."
    assert O.decider_keys(n["decider"]) == {"trump"}
    m = K.match_names("emergency_measure", n, title)
    assert K.names_subject("Trump weighs lifting Iran blockade, officials say", m)
    assert K.names_subject("US to end naval blockade of Iran as talks advance", m)
    for t in ("US announces end of Iranian blockade by...?", "Will the U.S. end its blockade of Venezuela by...?"):
        assert O.rule_names({"title": t, "rules": ""}, "emergency_measure", model)["subject"] == "the US", t
    assert O.rule_names({"title": "Iran blockade lifted?", "rules": "the U.S. naval blockade ends"}, "emergency_measure",
                        model)["subject"] == "the US"
    # a blockade the market's words do not say is the US's keeps the model's names; imposing one is a strike
    gaza = {"title": "Gaza blockade lifted by...?", "rules": "Resolves Yes if Israel lifts its blockade of Gaza."}
    assert O.rule_names(gaza, "emergency_measure", model) is model
    assert O.rule_names({"title": "China blockades Taiwan by...?", "rules": ""}, "planned_strike_or_op", model) is model


def test_readings_and_holds():
    a, b = _h("Board weighs A", 5), _h("Plain report B", 6)
    rs = [{"headlines_sha1": "s1", "run": 1, "created_at": NOW, "data": {"given": [a, b], "out": None, "read_at": NOW}},
          {"headlines_sha1": "s1", "run": 2, "created_at": NOW, "data": {"given": [a], "out": None, "read_at": NOW}}]
    r = O.Run(store.connect(":memory:"), NOW)
    assert r.covered(rs, 1, [a, b]) and not r.covered(rs, 2, [a, b]) and r.covered(rs, 2, [a])
    # a headline published before the last reading but given only now is new: by its words, not its time
    late = _h("Board weighs C", 30)
    assert not r.covered(rs, 1, [a, b, late])
    # only a reading made today covers anything, even no headline at all: no card shows on yesterday's check
    yesterday = [dict(x, created_at=NOW - DAY, data=dict(x["data"], read_at=NOW - DAY)) for x in rs]
    assert not r.covered(yesterday, 1, [a]) and not r.covered(yesterday, 1, []) and r.covered(rs, 1, [])
    assert r.out_sha([a]).endswith(":2026-11-13") and r.out_sha([a]) != O.Run(r.conn, NOW + DAY).out_sha([a])
    held = [{"headlines_sha1": "x", "run": 1, "data": {"out": O._bare(_h("It happened", 10)), "out_status": "unclear"}}]
    assert O.is_held(held, NOW) and not O.is_held(rs, NOW)
    old = [{"headlines_sha1": "x", "run": 1, "data": {"out": O._bare(_h("It happened", 24 * 8)), "out_status": "out"}}]
    assert not O.is_held(old, NOW)


def test_already_out_reads_every_headline():
    # a report that the event happened seldom has a step word: the question reads every on-topic headline
    hs = [_h(f"Board weighs option {i}", i) for i in range(1, 16)] + [_h("Ruritania strikes Freedonia's capital", 15.5)]
    hs += [_h(f"Plain report {i}", 16 + i) for i in range(40)] + [_h("Too old report", 24 * 8)]
    hs.sort(key=lambda h: -h["ts"])
    got = [h["title"] for h in O.read_headlines(hs, NOW)]
    assert len(got) == O.OUT_HEADLINES and got[15] == "Ruritania strikes Freedonia's capital"
    assert "Too old report" not in got
    p = O.out_prompt([{"id": "s0", "question": "Q?", "settles": "Ruritania carries out a strike on Freedonia",
                       "rules": "", "headlines": [O._bare(h) for h in hs[:2]]}])
    assert p.startswith(O.OUT_PROMPT) and "steps" not in p.split("Markets:")[1] and "[2]" in p
    given = [O._bare(h) for h in hs[:20]]
    d = O.check_out({"already_out": "Ruritania strikes Freedonia's capital", "already_out_status": "out"}, given,
                    {"subject": "Ruritania"})
    assert d["out"]["title"] == "Ruritania strikes Freedonia's capital" and d["out_status"] == "out"
    d = O.check_out({"already_out": "Ruritania attacked", "already_out_status": "out"}, given, {"subject": "Ruritania"})
    assert d["out"] is None and d["unmatched"] == "out"   # counted as none


def test_outcome_shapes_split_and_whole():
    pardon = event(8, "Who will Trump pardon before 2027?",
                   [market(81, "Will Trump pardon Jane Roe before 2027?", groupItemTitle="Jane Roe"),
                    market(82, "Will Trump pardon John Doe before 2027?", groupItemTitle="John Doe")])
    rules = "This market resolves to the actor announced as the next James Bond by December 31, 2026, 11:59 PM ET."
    bond = event(9, "Next James Bond actor?",
                 [market(91, "Joe Alwyn announced as next James Bond?", end="2026-12-31T00:00:00Z", description=rules,
                         groupItemTitle="Joe Alwyn"),
                  market(92, "Paul Mescal announced as next James Bond?", end="2026-12-31T00:00:00Z", description=rules,
                         groupItemTitle="Paul Mescal")], negRisk=True, description=rules)
    ladder = event(10, "Acme CEO out by...?", [market(101, "Acme CEO out by November 30?", groupItemTitle="November 30"),
                                               market(102, "Acme CEO out by December 31?", groupItemTitle="December 31")])
    assert [O.outcome_shape(e) for e in (pardon, bond, ladder)] == ["several", "one of", "one"]
    parts = O.split_event(O.pool_event(pardon, pardon["markets"]))
    assert [p["id"] for p in parts] == ["8/81", "8/82"] and parts[0]["title"] == "Will Trump pardon Jane Roe before 2027?"
    assert O.story_idents({"events": parts[:1]}) == ([], ["m81"])        # another outcome closing is not this card's
    be = O.pool_event(bond, bond["markets"])
    assert O.split_event(be) == [be] and O.name_questions(be) == []      # never one outcome's question
    assert be["markets"][0]["until"] == "2026-12-31"                     # the rules' date, not the day before
    story = {"events": [be], "head": be, "kind": "casting", "names": {"post": "James Bond", "decider": "the studio"},
             "place": "any_day"}
    pm = O.polymarket_block(story, NOW)
    assert pm["question"] == "Next James Bond actor?" and pm["until"] == "2026-12-31" and pm["other_dates"] == []
    assert pm["slug"] is None                                            # a whole event: its own page is the link
    r = O.Run(store.connect(":memory:"), NOW)
    r.stories = {"bond": dict(story, key="bond")}
    item = r.item(r.stories["bond"], [], "s0")
    assert item["question"] == "Next James Bond actor?" and "Joe Alwyn" not in item["rules"]
    # a rung closing is not a new text: the names stay
    both, one = O.pool_event(ladder, ladder["markets"]), O.pool_event(ladder, ladder["markets"][1:])
    assert O.text_sha1(both) == O.text_sha1(one)
    assert O.same_deadlines(["2026-12-30", "2026-12-31", "2027-01-31"]) == {
        "2026-12-30": "2026-12-31", "2026-12-31": "2026-12-31", "2027-01-31": "2027-01-31"}


def test_who_knows_names_are_people():
    assert not O.person_ok("the Eurovision Asia Grand Final", "Eurovision Asia 2026: Jury Winner")
    assert not O.person_ok("the GRAMMY Awards", "Grammys 2027: Best New Artist Winner")
    for name in ("the Turner Prize jury", "the President", "Nvidia's board", "the White House", "Trump"):
        assert O.person_ok(name, "Some market"), name
    assert O.person_ok("Elon Musk", "Will Elon Musk leave Tesla?")
    assert not O.person_ok("Elon Musk", "Tesla and SpaceX merger announced")     # not the market's words
    v = O.verify_people("merger_acquisition", {"subject": "Tesla and SpaceX", "decider": "Elon Musk",
                                               "others": ["the bankers", "Anthropic"]}, "Tesla and SpaceX merger")
    assert v["decider"] == "Tesla and SpaceX" and v["others"] == ["the bankers"]     # the subject stands in
    ans = {"kind": "charge_or_arrest", "subject": "Adam Schiff, Anthony Fauci and Barack Obama", "short": "", "aliases": [],
           "decider": "", "others": [], "other": "", "post": "", "what": "", "which": "", "question": "",
           "search_names": "Schiff", "search_event": "Schiff charged"}
    text = "Who will be arrested before 2027? || Adam Schiff, Anthony Fauci and Barack Obama"
    assert O.check_names("charge_or_arrest", ans, text) == (None, None)
    ans["subject"] = "Adam Schiff and Anthony Fauci and Barack Obama"
    assert O.check_names("charge_or_arrest", ans, text) == (None, None)


# ── the three places, on the proposal's replay (the approved open-list proposal (2026-11-13)) ──

# name, group, decider, thread, created, deadline, resolved, steps [(time, source, title)], held [(time, source, title)];
# the steps and "already out" headlines the proposal's replay graded by hand. Times "T07:00" / "T08:00" are
# date-only reports.
REPLAY = [
    ("Israel strikes Iran (the ceasefire ends)", 1, "Israel", "iran_war", "2026-07-16", "2026-12-31", None, [
        ("2026-10-22T07:00", "ABC News", "US and Israel drawing up plans to resume attacks on Iran post-election, sources say"),
        ("2026-10-26T07:00", "The Jerusalem Post", "US ready to strike Iran if Donald Trump gives order as Israel pushes for joint attack"),
        ("2026-11-11T20:28", "Anadolu Agency", "Israeli security cabinet orders military to prepare for possible attack on Iran: Report"),
        ("2026-11-12T14:22", "Bloomberg", "Netanyahu and Eisenkot Clash Over Whether Israel Should Strike Iran Again"),
        ("2026-11-12T20:46", "National Security Journal", "Israel Is Preparing to Strike Iran Again ...")],
     [("2026-11-12T19:29", "The Times of Israel", "Tehran says city in southern Iran hit by 'an enemy strike'")]),
    ("Next White House press secretary", 1, "Trump", "white_house", "2026-10-16", "2026-12-01", None, [
        ("2026-11-10T19:17", "Fox News", "Trump closing in on new press secretary as administration officials push for pick who could break the mold"),
        ("2026-11-10T20:30", "Yahoo", "Trump Offers UFC Boss Dana White White House Press Secretary Job"),
        ("2026-11-11T19:03", "NJ.com", "Trump apparently narrows down White House press secretary search")], []),
    ("Variational token launch", 1, "Variational's founders", "variational", "2025-11-05", "2026-12-01", None, [
        ("2026-11-11T15:41", "Crypto Briefing", "Variational launches on mainnet ahead of $VAR token event"),
        ("2026-11-11T17:16", "The Defiant", "Variational Ends Omni Beta, Removes Invite-Code Gate")], []),
    ("Lutnick out at Commerce", 1, "Trump", "nvidia", "2026-03-30", "2026-12-31", None, [
        ("2026-11-12T18:19", "Reuters", "White House discussing Howard Lutnick's future as Commerce secretary, people familiar say"),
        ("2026-11-12T21:36", "The Telegraph", "Trump 'considering sacking Lutnick' in wake of Nvidia scandal"),
        ("2026-11-13T00:44", "WSJ", "Lutnick Fights for His Job as Trump Aides Blame Him for Nvidia Fallout")], []),
    ("New Nvidia CEO named", 1, "Nvidia's board", "nvidia", "2026-11-10", "2026-12-31", None, [
        ("2026-11-11T23:48", "bloomingbit", "Nvidia Seeks CEO Successor, Weighs Interim Chief as Board Prepares to Oust Jensen Huang"),
        ("2026-11-12T10:41", "Storyboard18", "Nvidia board explores CEO succession amid reports of Jensen Huang's alleged affairs"),
        ("2026-11-12T16:48", "Bloomberg", "Nvidia Drama Triggers Difficult Search for Huang's Successor"),
        ("2026-11-12T23:12", "Crypto Briefing", "Nvidia evaluates CEO succession, considers internal and external candidates")], []),
    ("Jensen Huang out as Nvidia CEO", 1, "Nvidia's board", "nvidia", "2026-10-01", "2026-12-31", "2026-11-11T23:12", [
        ("2026-11-08T20:01", "The New York Times", "Nvidia Opens Investigation Into Jensen Huang's Relationship With Suspected Chinese Spy")], []),
    ("Tesla-SpaceX merger announced", 1, "Musk", "musk", "2026-01-30", "2026-12-31", None, [
        ("2026-10-22T07:00", "Yahoo Finance", "Tesla-SpaceX Merger Could Be Announced in 2027"),
        ("2026-10-31T09:05", "Crypto Briefing", "SpaceX and Tesla form committees to evaluate potential merger"),
        ("2026-11-12T20:22", "Bloomberg", "SpaceX and Tesla Talks on Record Merger Are Said to Progress")], []),
    ("Next James Bond named", 1, "Amazon MGM", "bond", "2026-05-18", "2026-12-31", None, [
        ("2026-10-22T07:00", "The Guardian", "James Bond finalists to screen-test for role this week - reports"),
        ("2026-11-07T02:10", "The Hollywood Reporter", "James Bond Surprise: Robert Pattinson Screen Tested to Play 007"),
        ("2026-11-09T07:55", "Riviera Radio", "Robert Pattinson joins James Bond shortlist as search for next 007 nears its end"),
        ("2026-11-09T13:30", "Culted", "Robert Pattinson has reportedly screen tested to become the next James Bond"),
        ("2026-11-12T04:40", "Deadline", "Denis Villeneuve Shares Update On James Bond Casting: 'I Am Pushing The Gas'")], []),
    ("Stripe buys PayPal", 1, "Stripe", "paypal", "2026-02-24", "2026-12-31", None, [
        ("2026-10-23T07:00", "Startup Fortune", "Stripe and Advent Return to the Table With a Richer Bid for PayPal"),
        ("2026-11-12T02:47", "scanx.trade", "Stripe, Advent negotiate higher PayPal bid after $53 billion offer rejected")], []),
    ("US diesel export ban", 1, "Trump", "diesel", "2026-09-21", "2026-12-31", None, [
        ("2026-11-12T21:58", "EnergyNow", "Trump Says He is Still Considering Diesel Export Ban"),
        ("2026-11-12T22:00", "EnergyNow", "Trump Says He Backs the Idea of a Ban on Diesel Exports")], []),
    ("Syrian troops enter Yemen", 1, "Syria", "yemen", "2026-10-08", "2026-12-31", None, [
        ("2026-10-29T08:22", "South24", "Reports Point to Possible Syrian Troop Deployment to Yemen; Official Denies Saudi Request"),
        ("2026-11-04T08:00", "The New York Times", "Syria Weighs Joining Saudi Mutual Defense Pact as Yemen War Rages"),
        ("2026-11-07T16:38", "The Straits Times", "Thousands of Syrian troops to be deployed to Yemen, Saudi Arabia: Sources"),
        ("2026-11-10T16:43", "The New York Times", "Syria Weighs Sending Troops to Aid Saudi War With Houthis")],
     [("2026-11-07T13:34", "Kurdistan24", "Thousands Of Syrian Troops Deploy to Saudi Arabia and Yemen"),
      ("2026-11-12T05:10", "Palestine Chronicle", "Why Syria Chose to Enter the Yemen War instead of Fighting Israel")]),
    ("Foreign troops enter Gaza", 1, "the US", "gaza", "2025-11-05", "2026-12-31", None, [
        ("2026-10-23T07:00", "RTSH", "Albania Signs Agreement to Join International Stabilization Force in Gaza"),
        ("2026-10-26T07:00", "The Times of Israel", "Albania formalizes Gaza stabilization force role, as Kosovo tells ToI its troops are ready to deploy"),
        ("2026-11-09T10:31", "The Jerusalem Post", "US prepares to deploy 250 foreign troops in Gaza as Israel opposes Turkish involvement"),
        ("2026-11-10T10:22", "Yabiladi", "Israel approves first 250 troops for Gaza force Morocco has pledged to join")], []),
    ("Rubio out as Secretary of State", 1, "Rubio", "rubio", "2026-11-05", "2026-12-01", None, [
        ("2026-11-06T15:28", "Democracy Now!", "Marco Rubio Reportedly Considers Resigning as Secretary of State Ahead of Presidential Run")], []),
    ("Rubio announces a presidential run", 2, "Rubio", "rubio", "2026-11-05", "2027-03-31", None, [
        ("2026-11-06T15:28", "Democracy Now!", "Marco Rubio Reportedly Considers Resigning as Secretary of State Ahead of Presidential Run")], []),
    ("James Comey arrested", 2, "the Justice Department", "comey", "2026-04-29", "2026-12-31", None, [
        ("2026-10-30T22:13", "Crypto Briefing", "DOJ seeks grand jury indictment against former FBI Director Comey")], []),
    ("Russia-Ukraine energy ceasefire", 1, "Russia and Ukraine", "ukraine", "2026-11-11", "2026-11-15", None, [
        ("2026-11-10T18:06", "CBC", "Russia, Ukraine engage in 4-hour session on first day of U.S.-mediated talks in Abu Dhabi"),
        ("2026-11-11T09:19", "Euronews", "Ukraine-Russia peace talks enter second day with territory in focus")], []),
    ("Iran leaves the nuclear treaty", 2, "Iran", "iran_war", "2025-11-05", "2026-12-31", None, [
        ("2026-11-12T12:14", "AzerNews", "Iran considers leaving nuclear non-proliferation treaty")], []),
    ("US-Canada tariff deal", 1, "Trump", "canada", "2026-08-18", "2026-12-31", None, [
        ("2026-11-12T22:38", "EnergyNow", "Trump Pauses 50% Tariffs on Canada as Trade Talks Advance")], []),
]
REPLAY_DATED = [("Eurovision Asia jury winner", "2026-11-03", "2026-11-14"), ("CMA New Artist of the Year", "2026-09-17", "2026-11-18"),
                ("Will Jason or Lucia die in GTA VI?", "2026-11-02", "2026-11-19"), ("Who is on GTA VI: The Album?", "2026-09-17", "2026-11-19")]

# What the model and Polymarket give each replay story (its kind, subject, short form and Polymarket's own event
# tags): the ranking reads the kind, one card a family reads the names and the tags (story_family)
REPLAY_INFO = {
    "Israel strikes Iran (the ceasefire ends)": ("planned_strike_or_op", "Israel or Iran", "", ["Israel x Iran", "Iran"]),
    "Next White House press secretary": ("personnel_pick", "White House press secretary", "", ["Trump"]),
    "Variational token launch": ("token_launch_or_airdrop", "Variational", "", ["Crypto"]),
    "Lutnick out at Commerce": ("us_official", "Howard Lutnick", "Lutnick", ["Trump Cabinet"]),
    "New Nvidia CEO named": ("company_exec_pick", "Nvidia", "", ["NVIDIA", "Jensen Huang"]),
    "Jensen Huang out as Nvidia CEO": ("company_exec", "Jensen Huang", "Huang", ["NVIDIA", "Jensen Huang"]),
    "Tesla-SpaceX merger announced": ("merger_acquisition", "Tesla and SpaceX", "", ["Tesla", "SpaceX", "Elon Musk"]),
    "Next James Bond named": ("casting", "James Bond", "", ["Movies"]),
    "Stripe buys PayPal": ("merger_acquisition", "Stripe and PayPal", "", ["Acquisitions"]),
    "US diesel export ban": ("us_executive", "the US", "", ["Trump", "Oil"]),
    "Syrian troops enter Yemen": ("planned_strike_or_op", "Syria", "", ["Yemen", "Syria"]),
    "Foreign troops enter Gaza": ("planned_strike_or_op", "the US", "", ["Gaza"]),
    "Rubio out as Secretary of State": ("us_official", "Marco Rubio", "Rubio", ["Trump Cabinet"]),
    "Rubio announces a presidential run": ("candidacy_or_party", "Marco Rubio", "Rubio", ["2028 Election"]),
    "James Comey arrested": ("charge_or_arrest", "James Comey", "Comey", ["James Comey"]),
    "Russia-Ukraine energy ceasefire": ("ceasefire_peace", "Russia and Ukraine", "", ["Ukraine", "Russia"]),
    "Iran leaves the nuclear treaty": ("bloc_or_relations", "Iran", "", ["Iran", "Iran Nuclear Deal"]),
    "US-Canada tariff deal": ("agreement_or_recognition", "the US and Canada", "", ["Canada", "Tariffs"]),
}

# The replay re-derived under the rule of 2026-11-30 (D = dated): the user's kinds only (a crypto token, a run for
# office and leaving a treaty never show), ranked by the horizon's ring (due within SOON_DAYS first: the press
# secretary and Rubio by December 1, the energy ceasefire by November 15, the dated answers of November 14-19; the
# December 31 stories, 48-55 days away, are the next ring), then a live step that counts, then the day the answer
# is due, sooner first; one dated answer at most. Checked by hand against REPLAY: Eurovision Asia's jury (November
# 14) is the soonest answer every day; the press secretary's Fox News step (19:17 UTC on November 10) counts from
# November 11 and moves it above the dated answer; the energy ceasefire (created November 11, due November 15) has
# CBC alone on November 11 (no step that counts: due sooner than Rubio, it takes his place) and CBC with Euronews
# on November 12 (two outlets in 72 hours: a step); from November 12 the press secretary's step is Fox News beside
# NJ.com, a national outlet's, so it ranks above the ceasefire's two smaller outlets, though the ceasefire is due
# sooner. No card is answered or held back, and none shares a story family or a decider with another that day.
EXPECTED = {
    "2026-11-06": ["D:Eurovision Asia jury winner", "Next White House press secretary", "Rubio out as Secretary of State"],
    "2026-11-07": ["D:Eurovision Asia jury winner", "Next White House press secretary", "Rubio out as Secretary of State"],
    "2026-11-08": ["D:Eurovision Asia jury winner", "Next White House press secretary", "Rubio out as Secretary of State"],
    "2026-11-09": ["D:Eurovision Asia jury winner", "Next White House press secretary", "Rubio out as Secretary of State"],
    "2026-11-10": ["D:Eurovision Asia jury winner", "Next White House press secretary", "Rubio out as Secretary of State"],
    "2026-11-11": ["Next White House press secretary", "D:Eurovision Asia jury winner", "Russia-Ukraine energy ceasefire"],
    "2026-11-12": ["Next White House press secretary", "Russia-Ukraine energy ceasefire", "D:Eurovision Asia jury winner"],
    "2026-11-13": ["Next White House press secretary", "Russia-Ukraine energy ceasefire", "D:Eurovision Asia jury winner"],
}
EXPECTED_HELD = {"2026-11-06": [], "2026-11-07": [], "2026-11-12": ["Syrian troops enter Yemen"],
                 "2026-11-13": ["Israel strikes Iran (the ceasefire ends)", "Syrian troops enter Yemen"]}


def _hd(t, source, title):
    return {"title": title, "source": source, "published": t}


def _replay_family(name, deciders):
    kind, subject, short, tags = REPLAY_INFO[name]
    story = {"events": [{"title": name, "gamma": {"title": name, "tags": [{"label": t} for t in tags]},
                         "markets": [{"question": name, "label": ""}]}],
             "names": dict({"subject": subject}, **({"short": short} if short else {}))}
    return O.story_family(story, deciders)


def replay(drop=()):
    """The list each day Nov 6-13 at 04:00 Toronto from REPLAY, through story_row, dated rows and select, as Run.rows
    makes them (the user's kinds only, a dated answer not past its reveal day): (lists, held back, {day: {story:
    row}}). drop: stories left out (as if not searched that day)."""
    prev, out, held_out, rows_out = [], {}, {}, {}
    for d in range(6, 14):
        now = to_epoch(f"2026-11-{d:02d}T09:00:00Z")              # 04:00 in Toronto, the daily run's time
        today = O._day(now)
        rows = []
        for name, group, dec, thread, created, deadline, resolved, steps, held in REPLAY:
            if to_epoch(created + "T00:01:00Z") > now or to_epoch(deadline + "T23:00:00Z") <= now + 12 * 3600:
                continue
            if resolved and to_epoch(resolved) <= now or name in drop:
                continue
            kind = REPLAY_INFO[name][0]
            if not O.insider_kind(kind):
                continue
            ds = O.decider_keys(dec)
            rows.append(O.story_row(name, group, ds, thread, deadline, [_hd(*s) for s in steps],
                                    [_hd(*h) for h in held], now, kind=kind, family=_replay_family(name, ds),
                                    events={name}))
        dated = [O.dated_row(n, {"events": {n}, "family": {n.lower()}, "deciders": {n.lower()}, "thread": n}, rev,
                             None, False, kind="jury_prize")
                 for n, created, rev in REPLAY_DATED if to_epoch(created + "T00:01:00Z") <= now and rev >= today
                 and n not in drop]
        picks = O.select(rows, dated, prev, now)
        out[today] = [("D:" if p["place"] == "dated" else "") + p["id"] for p in picks]
        held_out[today] = sorted(r["id"] for r in rows if r["held"])
        rows_out[today] = {r["id"]: r for r in rows + dated}
        prev = picks
    return out, held_out, rows_out


def test_replay_three_places():
    got, held, rows = replay()
    for day, want in EXPECTED.items():
        assert got[day] == want, (day, got[day], want)
    for day, want in EXPECTED_HELD.items():
        assert held[day] == want, (day, held[day])
    assert all(len(v) == K.PER_DAY == 3 for v in got.values())          # three every day: three candidates exist
    # no card of an answered market: Huang resigned on Nov 11 at 23:12 UTC, and his market is gone from Nov 12
    assert not any("Huang" in c for day in ("2026-11-12", "2026-11-13") for c in got[day])
    # no card held back, of another kind than the user's, or of one story family or decider with another that day
    for day, ids in got.items():
        rs = [rows[day][_bare_name(i)] for i in ids]
        assert all(O.takes_a_place(r) and O.insider_kind(r["kind"]) for r in rs), day
        for a, b in itertools.combinations(rs, 2):
            assert not (a["family"] & b["family"]) and not (a.get("deciders", set()) & b.get("deciders", set())), \
                (day, a["id"], b["id"])
    # never a crypto token, a run for office or leaving a treaty (not the user's kinds), however strong their news
    for name in ("Variational token launch", "Rubio announces a presidential run", "Iran leaves the nuclear treaty"):
        assert not any(name in ids for ids in got.values()), name
    new = [len(set(map(_bare_name, got[b])) - set(map(_bare_name, got[a])))
           for a, b in zip(sorted(got)[:-1], sorted(got)[1:])]
    assert new == [0, 0, 0, 0, 1, 0, 0], new
    # each card's place: a step that counts moved it up, its answer is due soon, or a dated answer
    assert [O.place_of(rows["2026-11-12"][_bare_name(i)]) for i in got["2026-11-12"]] == ["new step", "new step",
                                                                                         "dated"]
    assert [O.place_of(rows["2026-11-06"][_bare_name(i)]) for i in got["2026-11-06"]] == ["dated", "deadline",
                                                                                         "deadline"]


def _bare_name(x):
    return x[2:] if x.startswith("D:") else x


def test_replay_keeps_no_place_for_a_stay():
    got, _, rows = replay()
    # Rubio (due December 1, Democracy Now!'s report alone: no step that counts) was on the Nov 10 list and can still
    # take a place on Nov 11, but the energy ceasefire, due November 15, outranks it: no place is kept for a stay
    rubio = "Rubio out as Secretary of State"
    assert rubio in got["2026-11-10"] and O.takes_a_place(rows["2026-11-11"][rubio]) and rubio not in got["2026-11-11"]
    # a step that counts moves a story up within its ring: the press secretary (due December 1) above the jury's
    # answer due November 14 from the day Fox News' report counts
    assert got["2026-11-10"][:2] == ["D:Eurovision Asia jury winner", "Next White House press secretary"]
    assert got["2026-11-11"][:2] == ["Next White House press secretary", "D:Eurovision Asia jury winner"]
    # one dated answer at most: the CMA's (November 18) and GTA VI's (November 19) never join the jury's
    assert all(sum(c.startswith("D:") for c in ids) == 1 for ids in got.values())
    # the December 31 stories (48 days away and more: the next ring) wait while the first ring fills the places,
    # however strong their steps; the horizon widens when it does not: with the first ring's stories gone,
    # Lutnick's, Nvidia's and Tesla-SpaceX's corroborated reports take Nov 13's places, the newest first
    assert not any(n in ids for ids in got.values() for n in ("Lutnick out at Commerce", "Next James Bond named"))
    thin, _, thin_rows = replay(drop={"Next White House press secretary", "Rubio out as Secretary of State",
                                      "Russia-Ukraine energy ceasefire", "Eurovision Asia jury winner",
                                      "CMA New Artist of the Year", "Will Jason or Lucia die in GTA VI?",
                                      "Who is on GTA VI: The Album?"})
    assert thin["2026-11-13"] == ["Lutnick out at Commerce", "Tesla-SpaceX merger announced", "New Nvidia CEO named"]
    assert {thin_rows["2026-11-13"][i]["tier"] for i in thin["2026-11-13"]} == {0}


def _srow(sid, steps, dec=None, kind="us_official", family=(), events=None, against=(), outs=(), deadline="2026-12-31",
          thread=None, group=1, news=None, end_ts=None, needs_step=False):
    """A story row from its steps [(hours ago, source, title)], who decides (its id by default) and its keys; news:
    its other headlines of the week [(hours ago, source, title)] (None: not known, as the ranking's tests leave it;
    () is none: quiet with no live step). (A time of exactly 07:00 or 08:00 UTC is Google's stamp for a report dated
    but not timed: 1 or 2 hours before NOW is one, so the tests keep off it.)"""
    def hd(hours, source, title):
        return {"title": title, "source": source, "published": O._iso_z(NOW - int(hours * 3600))}
    return O.story_row(sid, group, O.decider_keys(dec or sid), thread or sid, deadline, [hd(*x) for x in steps],
                       [hd(*x) for x in outs], NOW, kind=kind, family=family, events={sid} if events is None else events,
                       against=[hd(*x) for x in against], end_ts=end_ts, needs_step=needs_step,
                       news=None if news is None else [dict(hd(*x), ts=NOW - int(x[0] * 3600)) for x in news])


def _drow(sid, reveal, held=False, family=None):
    """A dated answer's row (dated_row), revealed on `reveal`."""
    return O.dated_row(sid, {"events": {sid}, "family": family or {sid}, "deciders": {sid}, "thread": sid}, reveal, None,
                       held, kind="jury_prize")


def test_the_corroboration_rule():
    def hd(hours, source, title):
        return {"title": title, "source": source, "published": O._iso_z(NOW - int(hours * 3600))}
    leak = hd(5, "Reuters", "Acme weighs a sale, people familiar say")
    assert O.step_tier(leak, [leak]) == 0                                 # an agency's report through sources
    said = hd(5, "CBS News", "Trump says he would be willing to pardon Jane Roe")
    assert O.step_tier(said, [said]) == 1                                 # the decider's own words, a national outlet
    own = hd(5, "The Hollywood Reporter", "Studio screen-tests three actors for the role")
    assert O.step_tier(own, [own]) == 2                                   # a national outlet's own report
    blog = hd(5, "Kalkine India", "Base explores a potential token")
    assert O.step_tier(blog, [blog]) is None                              # one small outlet: no place
    assert O.step_tier(blog, [blog, hd(60, "Local Paper", "Base weighs a token, team says")]) == 0   # two in 72 h
    assert O.step_tier(blog, [blog, hd(100, "Local Paper", "Base weighs a token")]) is None          # 95 h apart
    assert O.step_tier(blog, [blog, hd(8, "Kalkine India", "Base token talk goes on")]) is None      # one outlet twice
    # a known repost aggregator never counts: not alone, not as one of the two outlets, not beside two (its stamp
    # is the repost's). Iran-Oman on 2026-11-29: Shipping Telegraph and three EnergyNow reposts are no report
    agg = hd(10, "EnergyNow.com", "Iran says draft deal would reopen Hormuz shipping")
    assert O.step_tier(agg, [agg]) is None
    assert O.step_tier(agg, [agg, hd(12, "Yahoo Finance", "Iran says draft deal would reopen Hormuz shipping")]) is None
    assert O.step_tier(agg, [agg, blog]) is None and O.step_tier(blog, [agg, blog]) is None
    ship = hd(20, "Shipping Telegraph", "Iran, Oman to set up framework for Hormuz corridor")
    reposts = [hd(30, "EnergyNow.com", "Iran offers proposal on Hormuz, source says"),
               hd(4, "EnergyNow", "Iran says Oman deal is in final stages")]
    assert O.step_tier(ship, [ship, agg] + reposts) is None
    assert O.step_strength([ship, agg] + reposts, NOW) == (None, None, None, None)
    assert O.step_tier(agg, [agg, blog, hd(11, "Gazette", "Iran weighs a deal")]) is None
    assert O.step_tier(blog, [agg, blog, hd(11, "Gazette", "Iran weighs a deal")]) == 0      # two that are not
    # ... by the names Google News gives them: two reposts are no corroborated report, and one outlet under its
    # feed's whole title and its plain name is one outlet
    nb = hd(10, "NewsBreak: Local News & Alerts", "Board weighs it")
    assert O.step_tier(nb, [nb, hd(11, "AOL.co.uk", "Board weighs it")]) is None
    abc = hd(10, "ABC News - Breaking News, Latest News and Videos", "Board weighs it")
    assert O.step_tier(abc, [abc, hd(11, "ABC News", "Board weighs it")]) == 2 and O.clean_source(abc["source"]) == "ABC News"
    # a story's strength: its best live step that counts, the best source of that tier (a news agency or national
    # outlet), the newest of that tier and source, and its newest that counts
    tier, source, ts, newest = O.step_strength([own, leak, blog], NOW)
    assert (tier, source, ts, newest) == (0, 0, K.effective_ts(leak["published"]), K.effective_ts(own["published"]))
    two = [blog, hd(60, "Local Paper", "Base weighs a token, team says")]
    assert O.step_strength(two, NOW) == (0, 1, K.effective_ts(blog["published"]), K.effective_ts(blog["published"]))
    old_leak = hd(90, "Reuters", "Base weighs a token, people familiar say")
    assert O.step_strength(two + [old_leak], NOW)[:3] == (0, 0, K.effective_ts(old_leak["published"]))
    assert O.step_strength([blog], NOW) == (None, None, None, None)
    assert O.step_strength([hd(24 * 8, "Reuters", "Acme weighs a sale, sources say")], NOW) == (None, None, None, None)
    # a step from after the run's time corroborates nothing yet
    assert O.step_strength([blog, hd(-2, "Local Paper", "Base weighs a token")], NOW) == (None, None, None, None)
    # what is worth a step reading: news that could meet the rule
    assert O.may_take_a_place([blog, hd(30, "Gazette", "Base token, the team says")], NOW)
    assert O.may_take_a_place([own], NOW) and not O.may_take_a_place([blog], NOW)


def _hl(published, source, title):
    return {"title": title, "source": source, "published": published,
            "url": "https://news.test/" + re.sub(r"\W+", "-", title.lower()).strip("-")}


# Nov 29's Tesla-SpaceX card (the real-market test of 2026-11-30): its eight steps (both readings marked them) were
# Reuters' report of the FT's story, four crypto sites' and TeslaNorth's retellings of it, IBD's and Wisevoter's
TESLA_STEPS = [
    _hl("2026-11-24T05:20:00Z", "Reuters", "SpaceX, Tesla appoint five directors to guide merger talks, FT reports"),
    _hl("2026-11-24T05:37:23Z", "Crypto Briefing", "SpaceX and Tesla in talks for potential $3.5T merger: FT"),
    _hl("2026-11-24T13:53:32Z", "TeslaNorth.com", "Five Directors Are Guiding Tesla–SpaceX Merger Talks: Report"),
    _hl("2026-11-24T14:43:07Z", "Coin Edition",
        "Tesla and SpaceX Appoint Five Directors to Lead $3.5 Trillion Merger Talks"),
    _hl("2026-11-24T14:48:02Z", "Crypto Briefing", "Tesla, SpaceX appoint directors for merger talks"),
    _hl("2026-11-24T21:05:00Z", "Investor's Business Daily",
        "Tesla, SpaceX Appoint Board Members For Musk Merger Talks"),
    _hl("2026-11-25T04:07:19Z", "Cryptopolitan", "Tesla and SpaceX directors negotiate $3.5 trillion merger terms"),
    _hl("2026-11-27T23:03:10Z", "Wisevoter", "Tesla, SpaceX Weigh Merger Announcement in December")]
# ... and the other headlines of its search: ten original reports, two more retellings and an aggregator's copy
TESLA_NEWS = [
    _hl("2026-11-28T16:01:00Z", "24/7 Wall St.",
        "Elon Musk’s SpaceX Could Fall Below $100 on Tesla Merger, Former Goldman Sachs CIO Warn"),
    _hl("2026-11-27T22:03:00Z", "TheStreet", "Elon Musk’s SpaceX-Tesla merger push just got a new twist"),
    _hl("2026-11-27T15:15:04Z", "shattered.io", "Texas AG-Elect Targets Tesla & SpaceX: 2 Probes in Jan 2027"),
    _hl("2026-11-27T12:53:28Z", "Cryptopolitan",
        "Tesla moves to buy EMAG, German robot-parts maker as SpaceX merger looms"),
    _hl("2026-11-26T22:20:11Z", "Crypto Briefing",
        "Tesla-SpaceX merger talks introduce market uncertainty for Tesla stock"),
    _hl("2026-11-26T14:09:18Z", "TipRanks", "SpaceX vs. Tesla: What Sets Them Apart, and Could They Merge?"),
    _hl("2026-11-25T23:10:50Z", "Crypto Briefing", "SpaceX-Tesla merger likely by 2028, special committees formed"),
    _hl("2026-11-25T16:41:00Z", "Gotrade", "SpaceX Tesla Merger Talks Weigh $3.5 Trillion Combination"),
    _hl("2026-11-25T15:41:00Z", "Yahoo Finance", "Tesla and SpaceX stocks sink as merger concerns mount"),
    _hl("2026-11-25T04:54:25Z", "Bhaskar English",
        "'Musk's SpaceX-Tesla merger set to take place': Deal could be worth $3.2 trillion; "
        "entry into top 5 companies"),
    _hl("2026-11-24T23:04:00Z", "cwibc.co.id", "Tesla and SpaceX Form Teams for Potential 3.5 Trillion Merger"),
    _hl("2026-11-24T22:12:00Z", "24/7 Wall St.", "How Much Bitcoin Could Elon Musk Control if Tesla and SpaceX Merge?"),
    _hl("2026-11-24T21:23:00Z", "Barron's", "Tesla-SpaceX Merger: The AI Logic, Valuation Math, and Risks")]


def _tesla_story(news_):
    ev = O.pool_event(event(192962, "Tesla and SpaceX merger officially announced by...?", [
        market(2252540, "Tesla and SpaceX merger officially announced by December 31?", end="2027-01-01T04:59:00Z")]),
        [market(2252540, "Tesla and SpaceX merger officially announced by December 31?", end="2027-01-01T04:59:00Z")])
    return {"key": "tesla and spacex merger officially announced", "events": [ev], "head": ev, "place": "any_day",
            "group": 1, "kind": "merger_acquisition",
            "names": {"subject": "Tesla and SpaceX", "short": "Tesla", "decider": "Tesla and SpaceX management",
                      "what": "a merger of Tesla and SpaceX", "search_names": "Tesla SpaceX",
                      "search_event": "Tesla and SpaceX merger announced"},
            "headlines": sorted((dict(h, ts=K.effective_ts(h["published"])) for h in news_), key=lambda h: -h["ts"])}


def test_a_cards_headlines_list_each_report_once_the_original_first():
    now = to_epoch("2026-11-30T01:00:00Z")                        # 2026-11-29 20:00 Toronto, that day's run
    titles = lambda hs: [h["title"] for h in hs]  # noqa: E731
    reuters, cb_ft, north, coin, cb, ibd, cpol, wise = TESLA_STEPS
    card = O.build_card(_tesla_story(TESLA_NEWS), {"place": "new step"}, "new", "2026-11-29", TESLA_STEPS, None, now)
    hs = card["headlines"]
    # the step on the card stays Reuters'; the steps listed are the reports, each once: Reuters' (the FT's story),
    # IBD's and Wisevoter's. The crypto sites' and TeslaNorth's retellings of the FT's story are left out, Crypto
    # Briefing's ": FT" too (it credits the same outlet), and so are Gotrade's and cwibc's and Yahoo's copy: the
    # ten original reports fill the list (DETAILS_MAX)
    assert card["headline"]["title"] == reuters["title"] and card["headline"]["on_card"]
    assert titles(h for h in hs if h["step"]) == [wise["title"], ibd["title"], reuters["title"]]
    assert [h["on_card"] for h in hs].count(True) == 1 and hs[-1]["on_card"]
    left_out = {x["title"] for x in (cb_ft, north, coin, cb, cpol)} | {TESLA_NEWS[i]["title"] for i in (7, 8, 10)}
    assert not left_out & set(titles(hs)) and len(hs) == 3 + K.DETAILS_MAX
    assert hs == sorted(hs, key=lambda h: h["published"], reverse=True)          # newest first, as the page reads it
    # the rules are not changed: the card still rests on all eight steps (two outlets in 72 hours: tier 0)
    assert O.step_strength(TESLA_STEPS, now)[:2] == (0, 0)
    # with room to spare, no repeat comes back to fill it: a step's retelling would carry the page's "Step" mark
    # into its folded list (the pinned one, then the marked ones, then the newest). A quieter day, three other
    # reports: six listed; Barron's and Yahoo's copy: four (the copy left out too)
    quiet = O.build_card(_tesla_story(TESLA_NEWS[:3]), {"place": "new step"}, "new", "2026-11-29", TESLA_STEPS, None,
                         now)["headlines"]
    assert titles(quiet) == [TESLA_NEWS[0]["title"], wise["title"], TESLA_NEWS[1]["title"], TESLA_NEWS[2]["title"],
                             ibd["title"], reuters["title"]]
    assert titles(h for h in quiet if h["step"]) == [wise["title"], ibd["title"], reuters["title"]]
    few = O.build_card(_tesla_story([TESLA_NEWS[12], TESLA_NEWS[8]]), {"place": "new step"}, "new", "2026-11-29",
                       TESLA_STEPS, None, now)["headlines"]
    assert titles(few) == [wise["title"], TESLA_NEWS[12]["title"], ibd["title"], reuters["title"]]
    tribune = _hl("2026-11-28T00:46:52Z", "The Express Tribune", "Ukraine proposes Black Sea ceasefire to Russia")
    xinhua = _hl("2026-11-27T19:06:15Z", "Xinhua", "Ukraine proposes Black Sea ceasefire, awaits Russia's response")
    russia = dict(_ceasefire_story([], None), headlines=[])
    saved = K.DETAILS_MAX
    try:
        # room for two of the ten original reports: the best source (Barron's, a national outlet), then the newest
        K.DETAILS_MAX = 2
        two = O.card_headlines(_tesla_story(TESLA_NEWS), TESLA_STEPS, reuters, "", now)
        assert titles(two) == [TESLA_NEWS[0]["title"], wise["title"], TESLA_NEWS[12]["title"], ibd["title"],
                               reuters["title"]]
        # no room at all: the repeats the card's place rests on still stay. With Reuters and its retellings alone,
        # Reuters is an agency's own report (tier 2), and the corroborated report (tier 0) needs a second outlet:
        # the first to carry it comes back
        K.DETAILS_MAX = 0
        steps = [reuters, cb_ft, north, coin]
        assert titles(O.card_headlines(_tesla_story([]), steps, reuters, "", now)) == [cb_ft["title"], reuters["title"]]
        # two small outlets with one report: the step counts only with both, so both stay (the newer one on the card)
        assert O.repeats([tribune, xinhua], O.story_words(russia, "")) == {O._key(xinhua)}
        assert titles(O.card_headlines(russia, [xinhua, tribune], tribune, "", now)) == \
            [tribune["title"], xinhua["title"]]
    finally:
        K.DETAILS_MAX = saved


def test_a_card_shows_a_step_only_when_one_moved_it_up_and_its_timing():
    now = to_epoch("2026-11-30T01:00:00Z")                        # 2026-11-29 20:00 Toronto, that day's run
    story = _tesla_story(TESLA_NEWS[:3])
    # a step that counts moved it up: the best one is on the card's face
    card = O.build_card(story, {"place": "new step"}, "new", "2026-11-29", TESLA_STEPS, None, now)
    assert card["headline"]["title"] == TESLA_STEPS[0]["title"] and card["headline"]["on_card"]
    # the same story holding its place by its deadline (a step away came after its step): nothing on its face (the
    # page then says until when it can happen), no headline "On the card"; the steps both readings marked are
    # still marked in its headlines
    card = O.build_card(story, {"place": "deadline"}, "new", "2026-11-29", TESLA_STEPS, None, now)
    assert card["headline"] is None and not any(h["on_card"] for h in card["headlines"])
    assert any(h["step"] for h in card["headlines"]) and card["place"] == "deadline"
    # its timing: the deadline as the market words it, Polymarket's endDate of the card's market in UTC and in
    # Toronto time (UTC-5 in December), when the list was written and the seconds from then to the market's end
    assert card["timing"] == {"kind": "any_day", "until": "2026-12-31", "reveal": None, "reveal_note": None,
                              "ends_at": "2027-01-01T04:59:00Z", "ends_local": "2026-12-31T23:59:00-05:00",
                              "reveal_at": None, "left_s": 32 * DAY + 3 * 3600 + 59 * 60,
                              "written_at": "2026-11-29T20:00:00-05:00"}
    assert O.left_text(card["timing"]["left_s"]) == "32 days 3 hours"
    # written hours after the run (a busy day's publish): the time left counts from when the list is written
    late = O.build_card(story, {"place": "deadline"}, "new", "2026-11-29", TESLA_STEPS, None, now,
                        written_at=now + 18 * 3600)
    assert late["timing"]["left_s"] == card["timing"]["left_s"] - 18 * 3600
    assert late["timing"]["ends_at"] == card["timing"]["ends_at"]
    assert late["timing"]["written_at"] == "2026-11-30T14:00:00-05:00"
    # Toronto's summer time (UTC-4): a market ending at 03:59 UTC on July 1 ends at 23:59 on June 30 there; a dated
    # answer's card keeps its reveal date beside its market's end
    summer = O.card_timing({"place": "any_day"}, {"until": "2027-06-30", "end_ts": to_epoch("2027-07-01T03:59:00Z")},
                           None, now)
    assert (summer["ends_at"], summer["ends_local"]) == ("2027-07-01T03:59:00Z", "2027-06-30T23:59:00-04:00")
    dated = O.card_timing({"place": "dated"}, {"until": "2027-03-15", "end_ts": to_epoch("2027-03-15T03:59:00Z")},
                          "2027-03-14", now)
    assert dated["kind"] == "dated" and dated["until"] is None and dated["reveal"] == "2027-03-14"
    assert dated["ends_local"] == "2027-03-14T23:59:00-04:00"                  # after the clocks change on March 14
    # a dated card's time left counts to its reveal day's start in Toronto, not to its market's end: the Turner Prize
    # (revealed December 10) showed 122 days on Nov 29, its winner market ending on March 31
    assert dated["reveal_at"] == "2027-03-14T00:00:00-05:00" and dated["left_s"] == to_epoch("2027-03-14T05:00:00Z") - now
    turner = O.card_timing({"place": "dated"}, {"until": "2027-03-31", "end_ts": to_epoch("2027-04-01T03:59:00Z")},
                           "2026-12-10", now, written_at=now + 3600)
    assert (turner["reveal_at"], turner["ends_local"]) == ("2026-12-10T00:00:00-05:00", "2027-03-31T23:59:00-04:00")
    assert turner["left_s"] == to_epoch("2026-12-10T05:00:00Z") - (now + 3600) and \
        O.left_text(turner["left_s"]) == "10 days 3 hours"
    assert turner["written_at"] == "2026-11-29T21:00:00-05:00"
    # on its reveal day (a dated answer is a candidate then while its market is open) nothing is left
    assert O.card_timing({"place": "dated"}, {"until": "2026-12-10", "end_ts": to_epoch("2026-12-10T23:59:00Z")},
                         "2026-12-10", to_epoch("2026-12-10T09:00:00Z"))["left_s"] == 0
    assert O.card_timing({"place": "any_day"}, {"until": None, "end_ts": None}, None, now)["left_s"] is None
    assert O.card_timing({"place": "dated"}, {"until": None, "end_ts": now + DAY}, None, now)["left_s"] is None
    assert [O.left_text(s) for s in (DAY + 4 * 3600, 20 * 3600, 45 * 60, DAY, 0)] == [
        "1 day 4 hours", "20 hours", "45 minutes", "1 day", "0 minutes"]


def test_what_makes_a_headline_a_repeat():
    own = O.story_words(_tesla_story([]), "Tesla and SpaceX merger officially announced by December 31?")
    assert {"tesla", "spacex", "merger", "announ", "decemb"} <= own
    assert O.report_words("SpaceX and Tesla in talks for potential $3.5T merger: FT", own) == \
        {"talk", "potent", "3.5", "trilli", "ft"}
    # the outlet a headline credits: an agency or national outlet after its last colon, comma or dash, or in
    # brackets at its end, by one name for its forms
    reuters, cb_ft, north = TESLA_STEPS[:3]
    ft = "financial times"
    assert O.credit(reuters) == ft and O.credit(cb_ft) == ft and O.credit(north) == ""           # ": Report" is none
    assert O.credit(_hl("2026-11-26T21:35:00Z", "RBC-Ukraine", "Black Sea tensions rise - CBS News")) == "cbs"
    assert O.credit(_hl("2026-11-26T21:35:00Z", "Reuters", "Acme weighs a sale - Reuters")) == ""   # its own outlet
    for t in ("Acme weighs a sale, Financial Times reports", "Acme weighs a sale, according to the FT",
              "Acme weighs a sale (FT)", "Acme weighs a sale: The Financial Times"):
        assert O.credit(_hl("2026-11-26T21:35:00Z", "Coin Edition", t)) == ft, t
    # crediting the same outlet makes one report only with a word besides the outlet's name: Crypto Briefing's
    # "...talks for potential $3.5T merger" retells Reuters' FT story ("talk"), in either form of the name; the FT's
    # next scoop two days later, the shareholder vote, shares "FT" alone: a second report
    told = dict(cb_ft, title="SpaceX and Tesla in talks for potential $3.5T merger, Financial Times reports")
    vote = _hl("2026-11-26T09:00:00Z", "Reuters",
               "Tesla board sets date for shareholder vote on SpaceX deal, FT reports")
    assert O.repeats([reuters, cb_ft], own) == {O._key(cb_ft)} and O.repeats([reuters, told], own) == {O._key(told)}
    assert O.repeats([vote, reuters], own) == set()
    # three words no other headline of the story has make one report, though they are 3 of 6 (below
    # REPEAT_SHARE): Tesla's EMAG purchase as 24/7 Wall St. and TeslaNorth told it on Nov 27-28. The two Giga Press
    # foundations headlines stay two: Nov 21's drone photos have "Giga" too, so only 2 words are theirs alone
    optimus = O.story_words({"names": {"subject": "Tesla", "short": "Tesla", "what": "Optimus",
                                       "search_names": "Tesla Optimus", "search_event": "Tesla release Optimus"}},
                            "Will Tesla release Optimus by December 31, 2026?")
    emag = _hl("2026-11-28T13:53:00Z", "24/7 Wall St.",
               "Tesla Files to Buy German Machine Maker EMAG’s Assets to Build Optimus Robots")
    emag_again = _hl("2026-11-27T14:14:09Z", "TeslaNorth.com",
                     "Tesla Moves to Buy EMAG Assets as Optimus Production Ramps")
    giga = _hl("2026-11-27T17:33:46Z", "TeslaNorth.com", "Tesla’s Optimus Factory Gets Four Giga Press Foundations")
    giga_again = _hl("2026-11-27T12:53:14Z", "Tesla Oracle",
                     "Tesla (TSLA) lays Giga Press foundations for Optimus robot production at Giga Texas")
    drones = _hl("2026-11-21T02:30:03Z", "TeslaNorth.com",
                 "Drone Photos Hint at Giga Presses for Tesla’s Optimus Factory")
    chores = _hl("2026-11-26T19:43:02Z", "Wisevoter", "Tesla's Optimus to Handle Household Chores Within Year")
    assert O.repeats([emag, emag_again, giga, giga_again, drones, chores], optimus) == {O._key(emag_again)}
    # an aggregator's copy repeats whatever it copies; two reports of different news do not; nor the same words
    # more than REPEAT_HOURS apart (a later turn of the story)
    yahoo = _hl("2026-11-25T15:41:00Z", "Yahoo Finance", "Tesla and SpaceX stocks sink as merger concerns mount")
    assert O.repeats([reuters, yahoo]) == {O._key(yahoo)}
    accuse = _hl("2026-11-16T08:00:00Z", "ABC News",
                 "EU accuses Russia of stalling Ukraine peace talks to target power plants")
    oppose = _hl("2026-11-16T18:01:00Z", "Operativ", "EU ministers oppose Russia talks before Ukraine ceasefire")
    delay = _hl("2026-11-16T09:00:00Z", "Deccan Chronicle",
                "EU Accuses Russia Of Delaying Peace Talks To Target Ukraine's Power Plants")
    russia = O.story_words(_ceasefire_story([], None), "Russia–Ukraine ceasefire agreement by December 31, 2026?")
    assert O.repeats([accuse, oppose, delay], russia) == {O._key(delay)}
    late = dict(delay, published="2026-11-20T09:00:00Z")
    assert O.repeats([accuse, late], russia) == set()


def test_one_ranking_for_every_story():
    # the horizon's ring first: a story due within SOON_DAYS (35 days: by December 18 from November 13) before any
    # due later, whatever its step. Within a ring, a live step that counts first, by its strength (a corroborated
    # report, then the deciders' own words, then an outlet's own report), its source (a news agency or national
    # outlet before two smaller outlets), then the day the answer is due; then the stories with no such step, by
    # the day their answer is due, sooner first. No step is needed
    rows = [_srow("report", [(1.5, "Reuters", "Acme weighs it")]),                    # December 31: the next ring
            _srow("said", [(3, "CBS News", "Globex says it weighs it")]),
            _srow("leak", [(40, "Reuters", "Initech weighs it, sources say")]),
            _srow("two", [(5, "Blog", "Umbrella weighs it"), (6, "Gazette", "Umbrella weighs it too")]),
            _srow("ruling", [(2.25, "Reuters", "Court weighs ruling, sources say")], kind="court_ruling",
                  deadline="2027-06-30"),                                              # 229 days: ring 3
            _srow("soon", [(2.25, "Reuters", "Board weighs it, sources say")], kind="court_ruling", deadline="2026-11-30"),
            _srow("quiet", [], deadline="2026-11-20"),
            _srow("quieter", [], deadline="2026-11-17")]
    assert [r["tier"] for r in rows] == [2, 1, 0, 0, 0, 0, None, None]
    assert [r["source"] for r in rows] == [0, 0, 0, 1, 0, 0, None, None]
    assert [O.ring(O._days_between("2026-11-13", r["due"])) for r in rows] == [1, 1, 1, 1, 3, 0, 0, 0]
    picks = O.select(rows, [], [], NOW, places=len(rows))
    assert [p["id"] for p in picks] == ["soon", "quieter", "quiet", "leak", "two", "said", "report", "ruling"], picks
    assert [p["place"] for p in picks] == ["new step", "deadline", "deadline"] + ["new step"] * 5
    assert all(p["entered"] == "2026-11-13" for p in picks)
    assert [p["id"] for p in O.select(rows, [], [], NOW)] == ["soon", "quieter", "quiet"]     # three places
    # within a ring the strength and source of a step come before its deadline: Tesla-SpaceX on 2026-11-29, whose
    # Reuters step lost to Iran-Oman's two small outlets on the deadline alone
    merger = _srow("merger", [(120, "Reuters", "SpaceX, Tesla appoint directors to guide merger talks, FT reports"),
                              (100, "Crypto Briefing", "Tesla, SpaceX appoint directors for merger talks")],
                   kind="merger_acquisition", deadline="2026-12-15")
    corridor = _srow("corridor", [(52, "Shipping Telegraph", "Iran, Oman to set up framework for Hormuz corridor"),
                                  (49, "Gulf Paper", "Iran says Oman deal is in final stages")],
                     kind="agreement_or_recognition", deadline="2026-11-30")
    assert merger["tier"] == corridor["tier"] == 0 and (merger["source"], corridor["source"]) == (0, 1)
    assert [p["id"] for p in O.select([corridor, merger], [], [], NOW, places=1)] == ["merger"]
    # a dated answer is due on its reveal date and ranks with the others by it; one at most
    dated = [_drow("oscars", "2026-11-15"), _drow("grammys", "2026-11-14")]
    assert [p["id"] for p in O.select([rows[0], rows[1], rows[2]], dated, [], NOW)] == ["grammys", "leak", "said"]
    assert [(p["id"], p["place"]) for p in O.select([rows[5], rows[7]], dated, [], NOW)] == [
        ("soon", "new step"), ("grammys", "dated"), ("quieter", "deadline")]
    # two steps of one Toronto day, alike in all else: the newer step first, never the story key's alphabet
    older = _srow("a-older", [(3.5, "Reuters", "Acme weighs it, sources say")])
    newer = _srow("b-newer", [(1.5, "Reuters", "Globex weighs it, sources say")])
    assert O._day(older["last"]) == O._day(newer["last"])
    assert [p["id"] for p in O.select([older, newer], [], [], NOW, places=1)] == ["b-newer"]
    # the stories with no step that counts, due the same day: nothing against them first (a denial, a step away),
    # then the group (a few people decide first), more news signals, the market's exact end, the newest news
    end = NOW + 7 * DAY
    ties = [_srow("plain", [], deadline="2026-11-20", news=[(5, "Blog", "Plain story news")], end_ts=end),
            _srow("against", [], deadline="2026-11-20", against=[(5, "CNN", "Board rules it out")], end_ts=end),
            _srow("group2", [], deadline="2026-11-20", group=2, end_ts=end),
            _srow("signals", [], deadline="2026-11-20", end_ts=end,
                  news=[(5, "Reuters", "Signals weighs it, sources say"), (6, "Gazette", "Signals talk goes on")]),
            _srow("ends-sooner", [], deadline="2026-11-20", end_ts=end - DAY)]
    assert [r["signals"] for r in ties] == [0, 0, 0, 3, 0] and ties[1]["contra"]
    assert [p["id"] for p in O.select(ties, [], [], NOW, places=5)] == ["signals", "ends-sooner", "plain", "group2",
                                                                       "against"]


def test_one_card_per_event_family_and_decider():
    a = _srow("ghalibaf", [(5, "Reuters", "Ghalibaf weighs talks, officials say")], family={"iran", "ghalibaf"},
              events={"841086"})
    b = _srow("pezeshkian", [(4, "Reuters", "Pezeshkian weighs talks, officials say")], family={"pezeshkian", "iran"},
              events={"841086"})                                                      # one outcome of the same event
    c = _srow("israel", [(3, "AP News", "Israel orders army to prepare, officials say")], family={"israel", "iran"})
    d = _srow("merger", [(6, "Bloomberg", "Tesla and SpaceX merger talks progress, sources say")], dec="Elon Musk",
              family={"tesla", "spacex"})
    e = _srow("robotaxi", [(7, "Bloomberg", "Tesla robotaxi launch nears, sources say")], dec="Elon Musk",
              family={"robotaxi"})                                                    # the same decider
    f = _srow("omar", [(30, "Fox News", "Grand jury weighs Omar charges, sources say")], dec="the Justice Department",
              family={"ilhan omar"}, kind="charge_or_arrest")
    ids = [p["id"] for p in O.select([a, b, c, d, e, f], [], [], NOW)]
    assert ids == ["israel", "merger", "omar"], ids
    # one per decider is the cap: with two, the second Musk card fits
    assert "robotaxi" in [p["id"] for p in O.select([d, e], [], [], NOW, per_decider=2)]
    assert len(O.select([a, b], [], [], NOW, per_decider=2)) == 1                       # the event still counts once
    # the family of real stories: the Iran war's are one, a pardon and a firing by the President are not
    talks = {"title": "Who will attend a round of US-Iran peace talks by December 31?",
             "tags": [{"label": t} for t in ("Iran", "Trump", "US-Iran", "Politics", "Peace Deal", "Geopolitics")]}
    def story(title, subject, gamma, outcome=""):
        return {"events": [{"title": title, "gamma": gamma, "markets": [{"question": title, "label": outcome}]}],
                "names": {"subject": subject}}
    gh = O.story_family(story("Will Mohammad Bagher Ghalibaf attend a US x Iran diplomatic meeting by December 31?",
                              "Mohammad Bagher Ghalibaf", talks, "Mohammad Bagher Ghalibaf"), {"ghalibaf"})
    cease = O.story_family(story("Israel x Iran ceasefire continues through November 30?", "Israel or Iran",
                                 {"title": "Israel x Iran ceasefire continues through...?",
                                  "tags": [{"label": "Israel x Iran"}, {"label": "Middle East"}]}), {"israel", "iran"})
    assert "iran" in gh & cease and "trump" not in gh and "politics" not in gh and "peace deal" not in gh
    pardon = O.story_family(story("Will Trump pardon Jensen Huang before 2027?", "Jensen Huang",
                                  {"title": "Who will Trump pardon before 2027?", "tags": [{"label": "Trump"}]},
                                  "Jensen Huang"), {"trump"})
    firing = O.story_family(story("Howard Lutnick out as Secretary of Commerce by...?", "Howard Lutnick",
                                  {"title": "Lutnick out?", "tags": [{"label": "Trump Cabinet"}]}), {"trump"})
    assert not pardon & firing and pardon == {"jensen huang"}, (pardon, firing)
    # one outcome of an event keeps only the event's tags it names itself: "Who will Trump pardon?" is tagged with
    # its outcomes, and Jane Roe's pardon is no Nvidia story (Jensen Huang's own pardon still is a Huang story)
    tags = [{"label": t} for t in ("Trump", "Jensen Huang", "SBF", "Pardons", "Venezuela")]

    def outcome(person):
        q = f"Will Trump pardon {person} before 2027?"
        return {"events": [{"event_id": "20", "split": True, "title": q, "markets": [{"question": q, "label": person}],
                            "gamma": {"title": "Who will Trump pardon before 2027?", "tags": tags}}],
                "names": {"subject": person}}
    nvidia = O.story_family(story("New Nvidia CEO named by December 31?", "Nvidia",
                                  {"title": "New Nvidia CEO named by...?",
                                   "tags": [{"label": "NVIDIA"}, {"label": "Jensen Huang"}]}))
    roe, huang = O.story_family(outcome("Jane Roe")), O.story_family(outcome("Jensen Huang"))
    assert roe == {"jane roe"} and not roe & nvidia and huang & nvidia == {"jensen huang"}, (roe, huang, nvidia)


def test_a_mention_markets_words_are_no_family():
    # 2026-11-29: 'Will Jensen Huang say "China" ...' put "china" in the keynote card's family, which held back every
    # China story; the words a say or mention market quotes, and its markets' labels, join no family
    title = "What will Jensen Huang say during his GTC Washington, D.C. keynote?"
    qs = [('Will Jensen Huang say "China" during his GTC Washington, D.C. keynote?', "China"),
          ("Will Jensen Huang say “Taiwan” or “Japan” during his GTC Washington, D.C. keynote?", "Taiwan / Japan"),
          ("Will Jensen Huang mention 'Iran' during his GTC Washington, D.C. keynote?", "Iran")]
    keynote = {"events": [{"title": title, "gamma": {"title": title, "tags": [{"label": "Mentions"}, {"label": "Nvidia"}]},
                           "markets": [{"question": q, "label": lab} for q, lab in qs]}],
               "names": {"subject": "Jensen Huang"}}
    fam = O.story_family(keynote, {"huang"})
    assert not fam & {"china", "taiwan", "japan", "iran"}, fam
    assert {"jensen huang", "huang", "nvidia"} <= fam
    assert O.unsaid('Will Trump say "Bibi" or "Netanyahu" this week?') == "Will Trump   this week?"
    # a market that names a place outside quotes keeps it
    visit = {"events": [{"title": "Will Huang visit China in 2026?", "gamma": {"title": "Will Huang visit China?"},
                         "markets": [{"question": "Will Huang visit China in 2026?", "label": ""}]}],
             "names": {"subject": "Jensen Huang"}}
    assert "china" in O.story_family(visit)


def test_a_ladders_dates_are_no_family():
    # two unrelated date ladders whose rungs Polymarket labels "November 30" and "December 31" (its groupItemTitle):
    # a rung is a date, not a name, so the two stories are two families and both can take a place
    def ladder(eid, title, question, subject):
        rungs = (("November 30", "2026-12-01T00:00:00Z"), ("December 31", "2027-01-01T00:00:00Z"))
        return event(eid, title, [market(eid * 10 + i, question.format(d), end=end, groupItemTitle=d)
                                  for i, (d, end) in enumerate(rungs)]), subject
    evs = [ladder(51, "Kraken IPO by ___ ?", "Kraken IPO by {}, 2026?", ("Kraken", "Kraken's board")),
           ladder(52, "Tesla and SpaceX merger officially announced by...?",
                  "Tesla and SpaceX merger officially announced by {}?", ("Tesla and SpaceX", "Tesla and SpaceX management"))]
    conn = store.connect(":memory:")
    for e, (subject, decider) in evs:
        store.save_filing(conn, e["id"], K.file_event(e["title"], e["markets"][0]["question"]).kind,
                          {"subject": subject, "decider": decider}, "person")
    r = O.Run(conn, NOW, walk=lambda: [e for e, _ in evs])
    r.build_pool()
    r.build_stories()
    assert len(r.stories) == 2 and all(len(s["events"][0]["markets"]) == 2 for s in r.stories.values())
    fams = {k: O.story_family(s, r.deciders_of(k)) for k, s in r.stories.items()}
    a, b = fams.values()
    assert not a & b and not any(O._is_date_label(x) for x in a | b), fams
    assert "kraken" in a | b and "spacex" in a | b
    rows = [_srow(k, [(5 + i, "Reuters", f"{k} talks progress, sources say")], family=f)
            for i, (k, f) in enumerate(fams.items())]
    assert sorted(p["id"] for p in O.select(rows, [], [], NOW)) == sorted(fams)
    # one outcome of an event keeps its own name (its label), a dated rung of one never counts
    split = {"events": [{"event_id": "9", "split": True, "title": "Will Trump pardon Jane Roe before 2027?",
                         "markets": [{"question": "Will Trump pardon Jane Roe before 2027?", "label": "Jane Roe"}]}],
             "names": None}
    assert O.story_family(split) == {"jane roe"}
    split["events"][0]["markets"][0]["label"] = "December 31"
    assert O.story_family(split) == frozenset()


def test_a_step_away_after_the_step_takes_its_lift_away():
    # a step away after the step that counts: the step moves the story up no more, and it ranks after a story due
    # the same day with nothing against it (a step only ranks: it is still a candidate)
    step = (30, "Reuters", "White House weighs firing Lutnick, officials say")
    away = (5, "Mediaite", "Trump considered firing Lutnick, didn't")
    r = _srow("lutnick", [step], against=[away])
    assert r["tier"] == 0 and r["away"] and r["contra"] and not O.stepped(r) and O.takes_a_place(r)
    assert [(p["id"], p["place"]) for p in O.select([r, _srow("plain", [])], [], [], NOW)] == [
        ("plain", "deadline"), ("lutnick", "deadline")]
    # one before the newest step that counts does not: the story moved on
    r = _srow("lutnick", [step, (2.5, "AP News", "Trump weighs firing Lutnick again, aides say")], against=[away])
    assert not r["away"] and O.stepped(r) and O.place_of(r) == "new step"
    # nor does a newer step that does not count (one small outlet, days after the others): the step that counts is
    # what is weighed
    r = _srow("lutnick", [(100, "Reuters", "White House weighs firing Lutnick, officials say"),
                          (2.5, "Blog", "Lutnick firing back on the table")],
              against=[(50, "Mediaite", "Trump considered firing Lutnick, didn't")])
    assert r["away"] and r["tier"] == 0
    # a step older than 7 days moves nothing: the story is a candidate by its deadline alone
    old = _srow("old", [(24 * 8, "Reuters", "Board weighs it, sources say")])
    assert old["tier"] is None and not O.stepped(old) and O.takes_a_place(old) and O.place_of(old) == "deadline"


def test_three_whenever_three_candidates_exist():
    # no step is needed: a story whose step does not count (one small outlet) or went stale (October) still takes a
    # place, after the one a step moved up; fewer candidates, fewer cards (the caller never pads with another kind)
    rows = [_srow("only", [(5, "Reuters", "Board weighs it, sources say")]), _srow("one outlet", [(5, "Blog", "Board weighs it")]),
            O.story_row("dead", 1, {"x"}, "x", "2026-12-31", [_hd("2026-10-01T10:00:00Z", "Reuters", "Old step")], [], NOW)]
    assert not O.stepped(rows[1]) and not O.stepped(rows[2]) and all(O.takes_a_place(r) for r in rows)
    assert [(p["id"], p["place"]) for p in O.select(rows, [], [], NOW)] == [
        ("only", "new step"), ("one outlet", "deadline"), ("dead", "deadline")]
    assert [p["id"] for p in O.select(rows[:1], [], [], NOW)] == ["only"]
    assert O.select([], [], [], NOW) == []
    # the horizon widens: with nothing due within SOON_DAYS, the next ring fills the places
    assert all(O.ring(O._days_between("2026-11-13", r["due"])) == 1 for r in rows)


def test_a_place_with_no_step_needs_news_and_a_filing_and_sentence_the_code_trusts():
    # the review of 2026-11-30: with a step only ranking, nothing read a candidate's filing or sentence any more.
    # An any-day story with no on-topic headline this week and no live step is quiet: its "already out" check would
    # read nothing, so it cannot see an answer the search missed (Nov 29: 160 of 390 searched; "Next Secretary-General
    # of the United Nations" outranked every December 31 story with none)
    quiet = _srow("quiet", [], news=(), deadline="2026-11-20")
    heard = _srow("heard", [], news=[(5, "Blog", "Heard board weighs it")])
    stepped = _srow("stepped", [(30, "Reuters", "Stepped board weighs it, sources say")], news=())
    assert quiet["quiet"] and not heard["quiet"] and not stepped["quiet"]         # a live step is news too
    assert not O.takes_a_place(quiet) and O.takes_a_place(heard) and O.takes_a_place(stepped)
    assert [p["id"] for p in O.select([quiet, heard, stepped], [], [], NOW)] == ["stepped", "heard"]
    # a dated answer comes out on a set day: with no headline this week it still takes a place
    dated = O.dated_row("oscars", {"events": {"oscars"}, "family": {"oscars"}, "deciders": {"oscars"},
                                   "thread": "oscars"}, "2026-11-20", None, False, kind="jury_prize", news=[])
    assert not dated["quiet"] and [p["id"] for p in O.select([], [dated], [], NOW)] == ["oscars"]
    # a story whose filing or who-knows sentence the code cannot trust alone takes a place only when a step that
    # counts moves it up (Run.needs_step); a dated one, never read for steps, never does
    alone = _srow("alone", [], news=[(5, "Blog", "Alone board weighs it")], needs_step=True)
    backed = _srow("backed", [(5, "Reuters", "Backed board weighs it, sources say")], needs_step=True)
    weak = _srow("weak", [(5, "Blog", "Weak board weighs it")], needs_step=True)          # a step that does not count
    assert not O.takes_a_place(alone) and O.takes_a_place(backed) and not O.takes_a_place(weak)
    assert [(p["id"], p["place"]) for p in O.select([alone, weak, backed, heard], [], [], NOW)] == [
        ("backed", "new step"), ("heard", "deadline")]
    assert not O.takes_a_place(dict(dated, needs_step=True))
    # the model's filing (the word rules could not place it, no person filed it): Nov 29's "Costco increases hotdog
    # price before 2027?" as a chief executive's pick
    assert O.filed_by_model({"source": "model:gemini-3.5-flash-lite"})
    assert not O.filed_by_model({"source": "rule"}) and not O.filed_by_model({"source": "person"})

    # a who-knows sentence naming no one who can know (Nov 29's candidates)
    def story(kind, title, **names):
        return {"kind": kind, "names": names, "head": {"title": title, "markets": [{"question": title}]}}
    nobody = {
        "a work": story("film_tv_book", "Will Dune: Part Three be delayed?", subject="Dune: Part Three", short="Dune",
                        what="a delay"),
        "an act": story("planned_strike_or_op",
                        "Military action against King Khalid International Airport (RUH) by...?",
                        subject="Military action", what="against King Khalid International Airport"),
        "a place": story("planned_strike_or_op", "Kharg Island no longer under Iranian control by...?",
                         subject="Kharg Island", what="a seizure"),
        "a strait": story("emergency_measure", "Bab el-Mandeb Strait effectively closed by...?",
                          subject="the Bab el-Mandeb Strait", what="a closure"),
        "no one in particular": story("planned_strike_or_op", "Will a European country take military action on Iran?",
                                      subject="a European country", what="military action on Iran"),
        "acted on": story("product_launch", "Jimmy Lai released by...?", subject="Jimmy Lai", what="a release"),
        "acted on too": story("us_executive", "Will Alibaba be removed from Chinese Military Companies list?",
                              subject="Alibaba", what="a removal"),
    }
    for why, s in nobody.items():
        assert not O.knower_named(s), why
    named = {
        "a country": story("planned_strike_or_op", "Will Iran target Jordan by...?", subject="Iran", what="a strike"),
        "the US": story("planned_strike_or_op", "Will the U.S. invade Cuba in 2026?", subject="the U.S.",
                        what="an invasion of Cuba"),
        "its forces": story("planned_strike_or_op", "Saudi troops fighting in Yemen by...?", subject="Saudi troops",
                            what="fighting in Yemen"),
        "who decides": story("us_official", "Lutnick out as Secretary of Commerce by...?", subject="Howard Lutnick",
                             short="Lutnick", decider="the President", post="the Commerce Department"),
        "a work's maker": story("film_tv_book", "Will Dune: Part Three be delayed?", subject="Dune: Part Three",
                                decider="Legendary and Warner Bros.", what="a delay"),
        "both boards": story("merger_acquisition", "Will Cohere be acquired before 2028?", subject="Cohere"),
        "a fixed group": story("charge_or_arrest", "Will James Comey be arrested before 2027?", subject="James Comey"),
        "a company acting": story("ai_model_release", "Next DeepSeek Pro released by...?", subject="DeepSeek",
                                  what="DeepSeek Pro"),
    }
    for why, s in named.items():
        assert O.knower_named(s), why


def test_held_back_window():
    st = [_hd("2026-11-12T10:00:00Z", "Reuters", "Board weighs it")]
    near = O.story_row("a", 1, {"x"}, "a", "2026-12-31", st, [_hd("2026-11-10T10:00:00Z", "W", "It happened")], NOW)
    far = O.story_row("b", 1, {"y"}, "b", "2026-12-31", st, [_hd("2026-11-01T10:00:00Z", "W", "It happened")], NOW)
    assert near["held"] and not far["held"] and not O.takes_a_place(near)
    assert [p["id"] for p in O.select([near, far], [], [], NOW)] == ["b"]
    # a dated answer held back never shows; one revealed four days on is a candidate (no "within 3 days" place)
    dated = [_drow("d", "2026-11-15", held=True), _drow("e", "2026-11-17")]
    assert [(p["id"], p["place"]) for p in O.select([], dated, [], NOW)] == [("e", "dated")]


def test_labels_and_deciders():
    prev = [{"id": "a", "listed_since": "2026-11-11"}]
    assert O.label_of("a", prev, ["2026-11-11", "2026-11-12"], "2026-11-13") == ("listed", "2026-11-11")
    assert O.label_of("b", prev, ["2026-11-07", "2026-11-13"], "2026-11-13") == ("back", "2026-11-13")
    assert O.label_of("c", prev, ["2026-11-13"], "2026-11-13") == ("new", "2026-11-13")       # a re-run today
    assert O.decider_key("Donald Trump") == O.decider_key("President Trump") == O.decider_key("Trump") == "trump"
    assert O.decider_key("Nvidia's board") == "nvidia's board" != O.decider_key("Tesla's board")
    assert O.decider_key("the US") == O.decider_key("US") == "us"
    # the President by any name is one decider for the caps
    assert O.decider_key("the President") == O.decider_key("the White House") == O.decider_key("Donald Trump") == "trump"
    assert O.decider_keys("Nvidia's board") == O.decider_keys("Nvidia's directors") == {"nvidia"}
    assert O.decider_keys("the authorities") == {"authorities"}
    assert O.decider_keys("Tesla and SpaceX management") & O.decider_keys("Tesla")
    # a body counts by its name, never its last word: with one card per decider, every court would be one
    assert O.decider_key("the Supreme Court") == "supreme court" and O.decider_key("Elon Musk") == "musk"
    assert not O.decider_keys("the Supreme Court") & O.decider_keys("the International Court of Justice")
    assert not O.decider_keys("the Justice Department") & O.decider_keys("the Defense Department")
    assert not O.decider_keys("the Turner Prize jury") & O.decider_keys("the Booker Prize jury")
    # a bare role is no one in particular: the caps count the story's subject instead
    assert O.named_decider("the President") and O.named_decider("Nvidia's board") and not O.named_decider("the studio")
    # ... whatever its capitals: a role written in capitals names no one either (else unrelated stories would share
    # one decider, "board" or "court", and one card a day)
    for role in ("The Board", "The Court", "Prosecutors", "Board of Directors", "U.S. prosecutors", "The Studio"):
        assert not O.named_decider(role), role
    for name in ("the US", "the Supreme Court", "the Justice Department", "Acme's Board", "the Turner Prize jury"):
        assert O.named_decider(name), name
    r = O.Run(store.connect(":memory:"), NOW)
    r.stories = {k: {"kind": "company_exec", "names": {"subject": k, "decider": "The Board", "post": "the chief executive"}}
                 for k in ("Jane Roe", "John Doe")}
    assert r.deciders_of("Jane Roe") == {"roe"} and r.deciders_of("John Doe") == {"doe"}


def test_one_piece_of_news_fills_one_card():
    shared = _hd(f"{O._day(NOW - 5 * 3600)}T00:30:00Z", "Bloomberg",
                 "SpaceX and Tesla Talks on Record Merger Are Said to Progress")
    a = O.story_row("merger", 1, O.decider_keys("Tesla and SpaceX management"), "t1", "2026-12-31", [shared], [], NOW)
    b = O.story_row("cybercab", 1, O.decider_keys("Elon Musk"), "t2", "2026-12-31", [shared], [], NOW)
    assert len(O.select([a, b], [], [], NOW)) == 1
    # deciders sharing a name, in one news thread: one card
    c = O.story_row("x", 1, O.decider_keys("Tesla"), "t3", "2026-12-31",
                    [_hd(f"{O._day(NOW - 5 * 3600)}T01:00:00Z", "AP", "Tesla weighs it")], [], NOW)
    d = O.story_row("y", 1, O.decider_keys("Tesla and SpaceX management"), "t3", "2026-12-31",
                    [_hd(f"{O._day(NOW - 5 * 3600)}T02:00:00Z", "AP", "Tesla and SpaceX weigh it")], [], NOW)
    assert len(O.select([c, d], [], [], NOW)) == 1
    assert len(O.select([c, d], [], [], NOW, per_decider=2)) == 1           # one thread and decider still


def test_no_place_is_kept_for_a_stay_or_a_quiet_story():
    # the last list's four cards (their steps 30-33 hours old) and a new step today: one ranking for all, so the
    # three best show, whichever list they were on; a card that stays keeps the day it entered
    prev = [{"id": f"s{i}", "entered": "2026-11-12", "place": "new step"} for i in range(4)]
    rows = [_srow(f"s{i}", [(30 + i, "Reuters", f"Board {i} weighs it, sources say")]) for i in range(4)]
    rows.append(_srow("new", [(2.5, "Reuters", "Board new weighs it, sources say")]))
    picks = O.select(rows, [], prev, NOW)
    assert [(p["id"], p["place"], p["entered"]) for p in picks] == [
        ("new", "new step", "2026-11-13"), ("s0", "new step", "2026-11-12"), ("s1", "new step", "2026-11-12")]
    # a story whose step is 5 days old has no place of its own: it shows only when fewer newer ones qualify
    quiet = _srow("quiet", [(24 * 5, "Reuters", "Board quiet weighs it, sources say")])
    assert "quiet" not in [p["id"] for p in O.select(rows + [quiet], [], prev, NOW)]
    assert [p["id"] for p in O.select([quiet], [], [], NOW)] == ["quiet"]


def test_a_dated_answer_is_due_on_its_reveal_day():
    # a dated answer is due on its reveal date: it ranks by that day with the any-day stories, its reveal day
    # included, and one revealed beyond SOON_DAYS is in the next ring
    assert [p["place"] for p in O.select([], [_drow("d", "2026-11-13")], [], NOW)] == ["dated"]
    assert [p["id"] for p in O.select([_srow("soon", [], deadline="2026-11-20")], [_drow("d", "2026-11-19")], [],
                                      NOW)] == ["d", "soon"]
    assert [p["id"] for p in O.select([_srow("soon", [], deadline="2026-11-20")], [_drow("d", "2026-12-23")], [],
                                      NOW)] == ["soon", "d"]
    assert O.ring(O._days_between("2026-11-13", "2026-12-23")) == 1 and O.ring(35) == 0 and O.ring(36) == 1
    assert O.ring(70) == 1 and O.ring(71) == 2 and O.ring(141) == 3


def _candidate_events():
    return [event(61, "Acme CEO out by...?", [market(610, "Acme CEO out by December 31?")]),
            event(62, "Zed Corp IPO by...?", [market(620, "Zed Corp IPO by December 31?")]),
            event(63, "Will Zedcoin launch a token by...?", [market(630, "Will Zedcoin launch a token by December 31?")]),
            event(64, "Initech CEO out by...?", [market(640, "Initech CEO out by November 13?",
                                                        end="2026-11-14T04:59:00Z")]),
            event(65, "Globex CEO out by...?", [market(650, "Globex CEO out by November 14?", end="2026-11-15T04:59:00Z"),
                                                market(651, "Globex CEO out by December 31?")]),
            event(66, "Hooli CEO out by...?", [market(660, "Hooli CEO out by November 13?", end="2026-11-14T04:59:00Z"),
                                               market(661, "Hooli CEO out by November 14?", end="2026-11-15T04:59:00Z")]),
            event(67, "Turner Prize 2026 winner?", [market(670, "Will Sam Artist win the Turner Prize 2026?",
                                                           end="2026-12-10T00:00:00Z")]),
            event(68, "Booker Prize 2026 winner?", [market(680, "Will Jo Writer win the Booker Prize 2026?",
                                                           end="2026-12-10T00:00:00Z")]),
            event(69, "Unnamed CEO out by...?", [market(690, "Unnamed CEO out by December 31?")])]


def test_only_the_users_kinds_with_a_due_day_are_candidates():
    # 2026-11-30, the user: "three that are coming up in the future that could be ending soon that are candidates
    # for [insider trading]". A candidate (Run.due_of): an insider kind (kinds.CORE_KINDS), named, its answer due
    # (an any-day story's card market's deadline, a dated answer's reveal date), its card's market open after the
    # list's own Toronto day (the list stays up until the next day's). NOW is 04:00 on November 13 in Toronto
    evs = _candidate_events()
    conn = store.connect(":memory:")
    _file(conn, [e for e in evs if e["id"] != "69"], {"61": "Acme", "62": "Zed Corp", "63": "Zedcoin", "64": "Initech",
                                                      "65": "Globex", "66": "Hooli", "67": "Turner Prize",
                                                      "68": "Booker Prize"})
    r = O.Run(conn, NOW, walk=lambda: evs)
    r.build_pool()
    r.build_stories()
    k = {e["id"]: O.story_key(e["title"]) for e in evs}
    assert {r.stories[k[i]]["kind"] for i in ("62", "63")} == {"ipo_filing", "token_launch_or_airdrop"}
    r.reveal = {k["67"]: "2026-12-09", k["68"]: "2026-11-12"}          # the Booker's reveal day has passed
    assert r.due_of(k["61"])[0] == "2026-12-31" and r.ring_of(k["61"]) == 1
    assert r.due_of(k["62"]) is None and r.due_of(k["63"]) is None     # not the user's kinds: never a candidate
    assert r.due_of(k["64"]) is None                                    # its only market closes on the list's day
    assert r.due_of(k["65"])[1]["id"] == "651"                          # the nearest with at least 3 days left
    assert r.due_of(k["66"])[0] == "2026-11-14" and r.due_of(k["66"])[1]["id"] == "661"   # else one open after today
    assert r.due_of(k["67"])[0] == "2026-12-09" and r.ring_of(k["67"]) == 0
    assert r.due_of(k["68"]) is None and r.due_of(k["69"]) is None      # a reveal day past; no names
    r.reveal = {k["67"]: "2026-12-09"}
    r._due = {}
    assert r.due_of(k["68"]) is None                                    # a dated answer with no reveal date
    # names its kind's sentences cannot take (a chief executive's exit with no post): no card can be written
    r.stories[k["61"]] = dict(r.stories[k["61"]], names={"subject": "Acme"})
    r._due = {}
    assert r.due_of(k["61"]) is None
    r.build_stories()
    r.reveal = {k["67"]: "2026-12-09"}
    rows, dated, held = r.rows({})
    assert {x["id"] for x in rows} == {k["61"], k["65"], k["66"]} and [d["id"] for d in dated] == [k["67"]]
    assert not held and all(x["end_ts"] for x in rows + dated)
    # no headline this week: an any-day candidate is quiet (its "already out" check would read nothing) and takes no
    # place; a dated answer, due on its set day, still does
    assert all(x["quiet"] for x in rows) and not dated[0]["quiet"]
    assert [(p["id"], p["place"]) for p in O.select(rows, dated, [], NOW)] == [(k["67"], "dated")]
    for i in ("61", "65", "66"):
        r.stories[k[i]]["headlines"] = [{"title": f"{r.stories[k[i]]['names']['subject']} board weighs a change",
                                         "source": "Reuters", "published": O._iso_z(NOW - 5 * 3600),
                                         "ts": NOW - 5 * 3600, "url": f"https://news/{i}"}]
    rows, dated, held = r.rows({})
    picks = O.select(rows, dated, [], NOW)
    assert [(p["id"], p["place"]) for p in picks] == [(k["66"], "deadline"), (k["67"], "dated"), (k["61"], "deadline")]
    # a market closing on the list's own day never makes a card: Hooli's November 13 market (23:59 tonight) gives
    # way to its November 14 one (card_market), so its card asks about a market still open tomorrow
    pm = O.polymarket_block(r.stories[k["66"]], NOW)
    assert pm["question"] == "Hooli CEO out by November 14?" and pm["until"] == "2026-11-14"
    # the model's filing needs a step: Acme filed by the model takes no place with none
    r.stories[k["61"]]["source"] = "model:fake-lite"
    rows, dated, _ = r.rows({})
    acme = next(x for x in rows if x["id"] == k["61"])
    assert acme["needs_step"] and not O.takes_a_place(acme)
    assert k["61"] not in [p["id"] for p in O.select(rows, dated, [], NOW)]
    # a dated answer on its reveal day is a candidate while its market is open at the run, though the market closes
    # that day (the day most dated leaks happened): Turner's closes at 19:00 Toronto on December 9 (an any-day
    # story's market closing on the list's day, Initech's above, still makes none)
    reveal_day = to_epoch("2026-12-09T09:00:00Z")                      # 04:00 in Toronto
    r2 = O.Run(conn, reveal_day, walk=lambda: evs)
    r2.build_pool()
    r2.build_stories()
    r2.reveal = {k["67"]: "2026-12-09"}
    assert r2.due_of(k["67"])[0] == "2026-12-09" and O._day(r2.due_of(k["67"])[1]["end_ts"]) == "2026-12-09"
    # once its market has closed, the reveal day's card goes (no market of the story is still open)
    r4 = O.Run(conn, to_epoch("2026-12-10T01:00:00Z"), walk=lambda: evs)    # 20:00 on December 9 in Toronto
    r4.build_pool()
    r4.build_stories()
    r4.reveal = {k["67"]: "2026-12-09"}
    assert r4.due_of(k["67"]) is None


# ── whole runs with a fake walk, feed and model ──────────────────────────────

def ts_iso(hours_from_now, base=NOW):
    t = base + int(hours_from_now * 3600)
    return O._iso_z(t)


EVENTS = [
    event(1, "Jane Roe out as Secretary of Widgets by...?",
          [market(11, "Jane Roe out as Secretary of Widgets by December 31?")]),
    event(2, "Acme and Globex merger announced by...?", [market(21, "Acme and Globex merger announced by December 31?")]),
    event(3, "Ruritania x Freedonia ceasefire continues through...?",
          [market(31, "Ruritania x Freedonia ceasefire continues through December 31?")]),
    event(4, "Turner Prize 2026 winner?",
          [market(41, "Will Sam Artist win the Turner Prize 2026?", end="2026-11-16T00:00:00Z",
                  description="The winner of the Turner Prize 2026 will be announced on November 15, 2026. "
                              "This market resolves to the artist named the winner.")]),
    event(5, "Fed decision in December?", [market(51, "Fed decreases interest rates by 25 bps after December 2026 meeting?")]),
    event(6, "Nearly settled?", [market(61, "Will Acme open a store by December 31?", prices=("0.995", "0.005"))]),
]
NAMES = {
    "Jane Roe out as Secretary of Widgets by...?": dict(
        kind="us_official", subject="Jane Roe", short="Roe", decider="the President", post="the Widgets Department",
        search_names="Jane Roe", search_event="Jane Roe resign fired"),
    "Acme and Globex merger announced by...?": dict(
        kind="merger_acquisition", subject="Acme and Globex", decider="Acme's board", search_names="Acme Globex",
        search_event="Acme Globex merger"),
    "Ruritania x Freedonia ceasefire continues through...?": dict(
        kind="planned_strike_or_op", subject="Ruritania or Freedonia", what="a strike on the other",
        aliases=["Ruritanian"], search_names="Ruritania Freedonia", search_event="Ruritania Freedonia strike"),
    "Turner Prize 2026 winner?": dict(
        kind="jury_prize", subject="Turner Prize", what="the Turner Prize 2026", decider="the Turner Prize jury",
        which="Who", search_names="Turner Prize", search_event="Turner Prize shortlist winner"),
}
NEWS = {   # query -> [(hours from Nov 13 04:00, source, title)]
    "Jane Roe": [(-10, "Reuters", "White House weighs Jane Roe's future, officials say"),
                 (-6, "Yahoo", "Jane Roe exit odds rise to 40%"),
                 (-30, "Op-Ed Daily", "Jane Roe should go"),
                 (+20, "AP News", "Jane Roe prepares exit plan, sources say"),          # day 2
                 (+44, "AP News", "Jane Roe resigns as widgets secretary")],             # day 3
    "Jane Roe resign fired": [(-10, "Reuters", "White House weighs Jane Roe's future, officials say")],
    "Acme Globex": [(-19.5, "Bloomberg", "Acme and Globex in merger talks, people familiar say"),
                    (-50, "Trade Blog", "What an Acme-Globex deal could mean")],
    "Acme Globex merger": [(-19.5, "Bloomberg", "Acme and Globex in merger talks, people familiar say")],
    "Ruritania Freedonia": [(-12, "AP News", "Ruritania cabinet orders army to prepare strike on Freedonia"),
                            (-3, "Local Wire", "Freedonia says city hit by 'enemy strike'")],
    "Ruritania Freedonia strike": [(-12, "AP News", "Ruritania cabinet orders army to prepare strike on Freedonia")],
}


def fake_search(query, after=None, before=None, limit=None):
    """The headlines NEWS keeps for the query; a query from a title alone (no names yet) gets every headline
    that has one of its words."""
    found = NEWS.get(query)
    if found is None:
        words = {w.lower() for w in query.split() if len(w) >= 4}
        found = {x for hs in NEWS.values() for x in hs if words & set(re.findall(r"\w+", x[2].lower()))}
    return [{"title": t, "source": s, "published": ts_iso(h), "url": f"https://news/{t}"} for h, s, t in sorted(found)]


STEP = re.compile(r"weighs|talks|prepare", re.I)
OUT = re.compile(r"resigns|hit by", re.I)


def step_lines(prompt):
    """The numbered headlines of a step prompt: [(n, title)]."""
    return [(int(n), t) for n, t in re.findall(r"^\[(\d+)\] [^·]+ · [^·]+ · (.*)$", prompt, re.M)]


class FakeClient:
    """Answers the four prompts the run sends (names, reveal labels, the step reading, "already out") from the
    prompt's own text. The step reading marks a headline with a step word ("weighs", "talks", "prepare") as a
    step, naming its first two words as who acts; mark(n, title) changes that. probe() (a gated step's check,
    watchlist.steps.Gate) answers free unless probe_says is set: a result, or a list of them in turn (the last
    one stays); stats["busy"] counts its busy answers, as ai.Client's does."""

    models = ("fake-lite",)

    def __init__(self, down=False, mark=None, fail_steps=None):
        self.down, self.prompts, self.skip = down, [], set()
        self.mark = mark or (lambda n, t: bool(STEP.search(t)))
        self.fail_steps = fail_steps            # a step prompt containing this text fails (busy)
        self.stats = {"busy": 0}
        self.probe_says, self.probed = "free", 0

    def probe(self):
        self.probed += 1
        says = self.probe_says
        if isinstance(says, list):
            says = says.pop(0) if len(says) > 1 else says[0]
        status = {"free": 200, "busy": 503, "quota": 429, "refused": 403, "gone": 404, "error": 400}[says]
        return {"model": self.models[0], "result": says, "status": status, "seconds": 0.5, "retry_after": None,
                "why": None if says == "free" else f"fake {says}"}

    def steps_asked(self):
        return [p for p in self.prompts if "Market question:" in p]

    def outs_asked(self):
        return [p for p in self.prompts if p.startswith(O.OUT_PROMPT)]

    def generate(self, prompt, schema=None):
        self.prompts.append(prompt)
        if self.down or (self.fail_steps and "Market question:" in prompt and self.fail_steps in prompt):
            self.stats["busy"] += 1
            raise ai.GeminiError("fake-lite: HTTP 503: busy", status=503, model="fake-lite")
        if prompt.startswith("You fill in names"):
            out = []
            for mid, title in re.findall(r"### Market id=(\S+)\nEvent: (.*)", prompt):
                n = dict(NAMES[title])
                out.append(dict({s: "" for s in O._NAME_SLOTS}, id=mid, aliases=n.pop("aliases", []), others=[], **n))
            return json.dumps({"names": out}), "fake-lite", {}
        if prompt.startswith("You label prediction markets"):
            out = [{"id": mid, "type": "predecided_reveal", "reveal_kind": "scheduled", "reveal_date": "2026-11-15",
                    "quote": "will be announced on November 15, 2026"} for mid in re.findall(r"### Market id=(\S+)", prompt)]
            return json.dumps({"labels": out}), "fake-lite", {}
        assert prompt.startswith("You read news headlines"), prompt[:80]
        if "Market question:" in prompt:                                    # the step reading
            out = [{"n": n, "who_acts": " ".join(t.split()[:2]), "what": t[:40],
                    "category": "step" if self.mark(n, t) else "other_event"} for n, t in step_lines(prompt)]
            return json.dumps({"headlines": out}), "fake-gemma", {}
        out = []
        for block in prompt.split("### Market id=")[1:]:
            mid = block.split("\n", 1)[0].strip()
            titles = re.findall(r"^\[\d+\] [^·]+ · [^·]+ · (.*)$", block, re.M)
            out_t = next((t for t in titles if OUT.search(t)), None)
            out.append({"id": mid, "already_out": out_t or "none",
                        "already_out_status": ("out" if "resigns" in (out_t or "") else "unclear") if out_t else "none"})
        return json.dumps({"answers": out}), "fake-lite", {}


def _run(conn, now, client, out, search=fake_search):
    return O.daily(conn=conn, now=now, client=client, walk=lambda: EVENTS, search=search, out_path=out,
                   news_cache_path=None, sleep=lambda s: None, workers=1)


# a card as open.json publishes it; the stored card also keeps event_ids and slugs (O.INTERNAL_CARD_KEYS)
CARD_KEYS = {"id", "label", "listed_since", "place", "kind", "group", "question", "timing", "headline", "who_knows",
             "why_watched", "other_side", "polymarket", "headlines", "checked_at"}
HEADLINE_KEYS = {"title", "source", "published", "url", "step", "on_card"}
ROE_K, ACME_K, TURNER_K, RUR_K = (O.story_key(t) for t in (
    "Jane Roe out as Secretary of Widgets by...?", "Acme and Globex merger announced by...?",
    "Turner Prize 2026 winner?", "Ruritania x Freedonia ceasefire continues through...?"))


@two_readings
def test_whole_runs():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        client = FakeClient()
        s1 = _run(conn, NOW, client, out)
        # the step readings rank the stories; the cards are the user's kinds that end soonest
        doc = json.load(open(out))
        assert "steps_by" not in doc["rules"] and doc["rules"]["prompt_version"].startswith(O.PROMPT_VERSION)
        assert s1["status"] == "updated" and "awaiting" not in s1 and "approval" not in s1
        assert s1["counts"]["events in the pool (pass the closed list's rules)"] == 4      # the Fed and the 99c one out
        day = doc["days"][0]
        assert day["day"] == "2026-11-13" and day["status"] == "updated" and "awaiting" not in day, day
        # the dated answer, revealed November 15, is due within SOON_DAYS: it comes first, needing no step. The
        # December 31 stories are the next ring: Acme's and Roe's steps are leaks from news agencies (corroborated
        # reports) on the same day, so the newer one (Roe's, 10 hours old; Acme's is 19.5) goes first. Ruritania's
        # "already out" reading holds it back ("hit by 'enemy strike'": unclear)
        assert [c["id"] for c in day["cards"]] == [TURNER_K, ROE_K, ACME_K]
        assert [c["place"] for c in day["cards"]] == ["dated", "new step", "new step"]
        assert day["new_today"] == 3 and day["held_back"] == 1 and s1["new_today"] == 3
        assert RUR_K not in [p["id"] for p in s1["picks"]] and [h["id"] for h in s1["held_back"]] == [RUR_K]
        assert [p["steps_from"] for p in s1["picks"]] == ["none needed (dated)", {"model": 1}, {"model": 1}]
        # the time left: to the market's end, or to the start of a dated answer's reveal day in Toronto
        assert [(p["due"], p["ends_at"], p["left"]) for p in s1["picks"]] == [
            ("2026-11-15", "2026-11-16T00:00:00Z", "1 day 20 hours"), ("2026-12-31", "2027-01-01T00:00:00Z",
                                                                        "48 days 15 hours"),
            ("2026-12-31", "2027-01-01T00:00:00Z", "48 days 15 hours")]
        # one step prompt per any-day story with a new headline, then the second reading of each that marked a
        # step, in reverse order; the dated story is not read for steps
        steps = client.steps_asked()
        assert s1["requests"]["steps 1"] == 3 and s1["requests"]["steps 2"] == 3 and len(steps) == 6, s1["requests"]
        assert not any("Turner" in p for p in steps)
        assert s1["step_reading"]["reading 2: stories where it also found a step"] == 3
        roe_p = [p for p in steps if "Jane Roe" in p]
        assert "Who decides whether it happens: the President" in roe_p[0]
        # every on-topic headline of the last 7 days, the step-word ones first; the odds one never
        assert [t for _, t in step_lines(roe_p[0])] == ["White House weighs Jane Roe's future, officials say",
                                                        "Jane Roe should go"]
        assert "Market question: Jane Roe out as Secretary of Widgets by December 31?" in roe_p[0]
        assert "Deadline: December 31, 2026" in roe_p[0]
        # no model reads a price, odds or a volume
        for p in client.prompts:
            assert "40%" not in p and "odds rise" not in p and "outcomePrices" not in p and "volume" not in p.lower()
            assert "0.995" not in p and "50000" not in p
        assert s1["requests"].get("reading 2", 0) >= 1 and s1["requests"]["names"] == 1
        # the "already out" rounds read the best PER_DAY and OUT_SPARE more of the ranking (in case one is held back):
        # all four candidates, five to a request, each reading once
        assert O.OUT_SPARE == 2 and [p.count("### Market id=") for p in client.outs_asked()] == [4, 4]
        turner, roe, acme = day["cards"]
        for c in day["cards"]:
            assert set(c) == CARD_KEYS and c["label"] == "new" and c["listed_since"] == "2026-11-13"
            for h in c["headlines"] + [c["headline"]] * bool(c["headline"]):
                assert set(h) == HEADLINE_KEYS
        assert roe["question"] == "Jane Roe out as Secretary of Widgets by December 31?"      # Polymarket's own
        assert roe["who_knows"] == "If Roe goes, the President, Roe and a few aides will know before the public does."
        assert roe["headline"]["title"] == "White House weighs Jane Roe's future, officials say" and roe["headline"]["on_card"]
        assert roe["headline"]["step"]
        # its timing: the deadline as the market words it, and Polymarket's endDate of the card's market in UTC and in
        # Toronto time, with the seconds left at the run (48 days 15 hours)
        assert roe["timing"] == {"kind": "any_day", "until": "2026-12-31", "reveal": None, "reveal_note": None,
                                 "ends_at": "2027-01-01T00:00:00Z", "ends_local": "2026-12-31T19:00:00-05:00",
                                 "reveal_at": None, "left_s": 48 * DAY + 15 * 3600,
                                 "written_at": "2026-11-13T04:00:00-05:00"}
        assert [h["title"] for h in roe["headlines"]] == ["White House weighs Jane Roe's future, officials say",
                                                         "Jane Roe should go"]          # the odds headline is gone
        assert roe["checked_at"] == "2026-11-13T09:00:00Z" and roe["other_side"] is None
        assert acme["question"] == "Acme and Globex merger announced by December 31?" and acme["group"] == 1
        # a dated card needs an "already out" reading made today too, even with no headline to read
        assert turner["place"] == "dated" and turner["headline"] is None and turner["checked_at"] == "2026-11-13T09:00:00Z"
        # a dated card's time left counts to the start of its reveal day in Toronto, its market's end kept beside it
        assert turner["timing"] == {"kind": "dated", "until": None, "reveal": "2026-11-15", "reveal_note": None,
                                    "ends_at": "2026-11-16T00:00:00Z", "ends_local": "2026-11-15T19:00:00-05:00",
                                    "reveal_at": "2026-11-15T00:00:00-05:00", "left_s": DAY + 20 * 3600,
                                    "written_at": "2026-11-13T04:00:00-05:00"}
        assert turner["question"] == "Will Sam Artist win the Turner Prize 2026?"
        assert turner["who_knows"].endswith("so the jurors and the vote counters will know it first.")
        # the link: the event's, and the slug of the market the card's question names
        assert roe["polymarket"] == {"question": "Jane Roe out as Secretary of Widgets by December 31?", "other_dates": [],
                                     "url": "https://polymarket.com/event/e1", "slug": "m11"}
        assert store.open_listed_since(conn, "e1") == "2026-11-13" and store.open_listed_since(conn, "m21") == "2026-11-13"

        # the same day again: every headline was read, nothing is asked again
        again = FakeClient()
        _run(conn, NOW, again, out)
        assert not again.steps_asked() and not again.outs_asked()

        # day 2: a new step for Roe, but every model is down: the step readings stop (the list could be made without
        # them), and the "already out" model is down too, so no card can be checked: yesterday's cards that can still
        # take a place stay, none added, each rebuilt on today's timing
        down = FakeClient(down=True)
        s2 = _run(conn, NOW + DAY, down, out)
        doc = json.load(open(out))
        d2 = doc["days"][0]
        assert d2["status"] == "not updated today" and s2["model_down"].startswith("readings:"), s2["model_down"]
        assert s2["steps_down"].startswith("step reading:"), s2["steps_down"]
        assert [c["id"] for c in d2["cards"]] == [TURNER_K, ROE_K, ACME_K] and d2["new_today"] == 0
        assert all(c["checked_at"] == "2026-11-13T09:00:00Z" for c in d2["cards"])     # no reading could be made
        assert all(c["label"] == "listed" and c["listed_since"] == "2026-11-13" for c in d2["cards"])
        assert d2["cards"][0]["timing"]["left_s"] == 20 * 3600              # Turner: to its reveal day's start
        assert len(down.prompts) == 2 * O.MODEL_TRIES and [d["day"] for d in doc["days"]] == ["2026-11-14",
                                                                                              "2026-11-13"]

        # day 3: the model is back and a headline says Roe resigned: dropped; Acme's step (two days old) still moves
        # it up; Turner's market closes at 19:00 tonight, on its reveal day: the day most dated leaks happened, so it
        # is a candidate while its market is open at the run (15 hours left); Ruritania, read again, still held back
        day3 = FakeClient()
        s3 = _run(conn, NOW + 2 * DAY, day3, out)
        d3 = json.load(open(out))["days"][0]
        assert d3["status"] == "updated"
        got = {c["id"]: c["place"] for c in d3["cards"]}
        assert got == {ACME_K: "new step", TURNER_K: "dated"}, got
        turner = next(c for c in d3["cards"] if c["id"] == TURNER_K)
        assert turner["timing"]["reveal"] == "2026-11-15" and turner["timing"]["left_s"] == 0     # its reveal day
        assert turner["timing"]["ends_local"] == "2026-11-15T19:00:00-05:00"
        assert [h["id"] for h in s3["held_back"]] == [RUR_K]                     # "hit by 'enemy strike'": unclear
        assert all(c["checked_at"] == "2026-11-15T09:00:00Z" for c in d3["cards"])
        # read as out: dropped for good (recorded in the state), no longer merely held back
        assert ROE_K in store.open_answered(conn) and ROE_K not in [h["id"] for h in s3["held_back"]]
        # the new headline ("Jane Roe prepares exit plan, sources say") was read once, with the new one first
        roe3 = [p for p in day3.steps_asked() if "Jane Roe" in p]
        assert roe3 and step_lines(roe3[0])[0][1] == "Jane Roe prepares exit plan, sources say", roe3[:1]


def plus_search(query, after=None, before=None, limit=None):
    """fake_search with a second Acme step headline."""
    hs = fake_search(query, after, before, limit)
    if query.startswith("Acme Globex"):
        hs.append({"title": "Globex weighs Acme bid, people familiar say", "source": "Bloomberg",
                   "published": ts_iso(-5), "url": "https://news/globex-weighs"})
    return hs


def test_second_reading_must_agree():
    # one reading a story, and a second (the same headlines in reverse order) for the stories that would take the
    # places. A model that marks only the headline it is shown first disagrees with itself on Acme's two headlines and
    # on Ruritania's, so neither counts; Roe's one headline reads the same both ways
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        first_only = FakeClient(mark=lambda n, t: n == 1)
        s = _run(conn, NOW, first_only, out, plus_search)
        acme = [p for p in first_only.steps_asked() if ACME_Q in p.split("Numbered")[0]]
        assert len(acme) == 2 and [t for _, t in step_lines(acme[1])] == [t for _, t in reversed(step_lines(acme[0]))]
        assert s["requests"]["steps 1"] == s["requests"]["steps 2"] == 3, s["requests"]
        assert s["step_reading"]["reading 2: steps of reading 1 it did not mark"] == 2
        day = json.load(open(out))["days"][0]
        # Acme's step does not count, so nothing moves it up: it takes the third place by its deadline, after Roe,
        # whose step counts, and shows no step on its face
        assert [(c["id"], c["place"]) for c in day["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                                (ACME_K, "deadline")], day
        assert day["cards"][2]["headline"] is None


def _merger_events(n):
    return [event(100 + i, f"Firm{i} and Rival{i} merger announced by...?",
                  [market(1000 + i, f"Firm{i} and Rival{i} merger announced by December 31?")]) for i in range(n)]


class MergerNames(FakeClient):
    """FakeClient that also names the Firm/Rival merger stories (_merger_events)."""

    def generate(self, prompt, schema=None):
        if prompt.startswith("You fill in names") and "Firm" in prompt:
            self.prompts.append(prompt)
            out = []
            for mid, title in re.findall(r"### Market id=(\S+)\nEvent: (.*)", prompt):
                a, b = re.match(r"(Firm\d+) and (Rival\d+)", title).groups()
                out.append(dict({x: "" for x in O._NAME_SLOTS}, id=mid, aliases=[], others=[], kind="merger_acquisition",
                                subject=f"{a} and {b}", decider=f"{a}'s board", search_names=f"{a} {b}",
                                search_event=f"{a} {b} merger"))
            return json.dumps({"names": out}), "fake-lite", {}
        return super().generate(prompt, schema)


def merger_news(query, after=None, before=None, limit=None):
    """One Bloomberg leak a merger story, the first firm's newest (3 hours old, then an hour older each)."""
    a, b = query.split()[:2]
    i = int(a[4:])
    return [{"title": f"{a} and {b} in merger talks, people familiar say", "source": "Bloomberg",
             "published": ts_iso(-3 - i), "url": f"https://news/{a}"}]


def test_the_second_reading_is_only_for_the_places():
    # eight stories each with a corroborated report: every one gets its first reading, but only the five that would
    # take the places (PER_DAY and CONFIRM_SPARE more) get the second, a handful of requests, not one a story
    conn = store.connect(":memory:")
    c = MergerNames()
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=c, walk=lambda: _merger_events(8), search=merger_news, out_path=None,
                    news_cache_path=None, sleep=lambda x: None, workers=1)
    assert s["requests"]["steps 1"] == 8 and s["requests"]["steps 2"] == K.PER_DAY + O.CONFIRM_SPARE == 5, s["requests"]
    key = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(8)}
    runs = {i: [r["run"] for r in store.open_answer_history(conn, key[i], O.PROMPT_VERSION)] for i in range(8)}
    assert runs == {**{i: [1, 2] for i in range(5)}, **{i: [1] for i in range(5, 8)}}, runs
    assert [p["id"] for p in s["picks"]] == [key[0], key[1], key[2]] and s["status"] == "updated"
    # a second run the same day asks nothing more: the places hold still
    again = MergerNames()
    with contextlib.redirect_stdout(io.StringIO()):
        O.daily(conn=conn, now=NOW + 600, client=again, walk=lambda: _merger_events(8), search=merger_news,
                out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    assert not again.steps_asked() and not again.outs_asked()


def test_one_second_reading_a_story_whatever_its_days():
    # day 1 asks no second reading (SECOND_READINGS 0); on day 2 each firm has a new step headline, so a first
    # reading of each day. The places' three second readings go to three stories, each on the day's reading that
    # holds its best (newest) step, never two to one story's two days; the list has its three cards
    def news2(query, after=None, before=None, limit=None):
        a, b = query.split()[:2]
        return merger_news(query) + [{"title": f"{a} and {b} merger talks advance, sources say", "source": "Bloomberg",
                                      "published": ts_iso(24 - 2.5 - int(a[4:])), "url": f"https://news/{a}-2"}]
    key = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(4)}
    conn = store.connect(":memory:")
    saved = (O.SECOND_READINGS, O.CONFIRM_SPARE)
    try:
        O.SECOND_READINGS, O.CONFIRM_SPARE = 0, 0
        with contextlib.redirect_stdout(io.StringIO()):
            O.daily(conn=conn, now=NOW, client=MergerNames(), walk=lambda: _merger_events(4), search=merger_news,
                    out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
        O.SECOND_READINGS = 3
        c = MergerNames()
        with contextlib.redirect_stdout(io.StringIO()):
            s = O.daily(conn=conn, now=NOW + DAY, client=c, walk=lambda: _merger_events(4), search=news2,
                        out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    finally:
        O.SECOND_READINGS, O.CONFIRM_SPARE = saved
    assert s["requests"]["steps 1"] == 4 and s["requests"]["steps 2"] == 3, s["requests"]
    for i in range(3):
        hist = store.open_answer_history(conn, key[i], O.PROMPT_VERSION)
        second = [r for r in hist if r["run"] == 2]
        assert len(second) == 1 and second[0]["headlines_sha1"] == hist[1]["headlines_sha1"], (i, hist)   # day 2's
    assert [p["id"] for p in s["picks"]] == [key[0], key[1], key[2]], s["picks"]


class SecondGoesWrong(MergerNames):
    """MergerNames whose second readings go wrong: Firm2's marks no step (the two readings disagree), so the next
    story comes up in the places' rounds; then each firm in `fail` has its second reading fail, refused (a plain
    4xx, as for a safety block) or busy (503, every try)."""

    def __init__(self, fail, busy=False):
        super().__init__()
        self.fail, self.fail_busy, self.calls = fail, busy, {}

    def generate(self, prompt, schema=None):
        if "Market question:" in prompt:
            firm = re.search(r"Market question: (Firm\d+)", prompt).group(1)
            self.calls[firm] = self.calls.get(firm, 0) + 1
            if self.calls[firm] >= 2 and firm == "Firm2":
                self.prompts.append(prompt)
                out = [{"n": n, "who_acts": " ".join(t.split()[:2]), "what": t[:40], "category": "other_event"}
                       for n, t in step_lines(prompt)]
                return json.dumps({"headlines": out}), "fake-gemma", {}
            if self.calls[firm] >= 2 and firm in self.fail:
                self.prompts.append(prompt)
                if self.fail_busy:
                    raise ai.GeminiError("fake-gemma: HTTP 503: busy", status=503, model="fake-gemma")
                raise ai.GeminiError("fake-gemma: HTTP 400: blocked", status=400, model="fake-gemma", refused=True)
        return super().generate(prompt, schema)


def test_a_failed_second_reading_costs_only_its_story():
    # the places' second readings come in rounds of a story or a few: one refused there leaves only that story's
    # step uncounted, and the next story comes up in its place; the day is still updated
    key = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(8)}
    conn = store.connect(":memory:")
    c = SecondGoesWrong({"Firm5"})
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=c, walk=lambda: _merger_events(8), search=merger_news, out_path=None,
                    news_cache_path=None, sleep=lambda x: None, workers=1)
    assert s["status"] == "updated" and not s["model_down"], s["model_down"]
    assert [p["id"] for p in s["picks"]] == [key[0], key[1], key[3]], s["picks"]
    assert s["step_failed"] == [key[5]] and c.calls["Firm6"] == 2 and s["requests"]["steps 2"] == 7, s["requests"]
    # one refused high on the list: the confirmed stories under it are read ("already out") and fill the places
    conn = store.connect(":memory:")
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=SecondGoesWrong({"Firm1"}), walk=lambda: _merger_events(8),
                    search=merger_news, out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    assert s["status"] == "updated" and [p["id"] for p in s["picks"]] == [key[0], key[3], key[4]], s["picks"]
    # busy every try for three stories in a row, over the rounds, is the step model being down: its readings stop,
    # and the list is made from what was read (a step only ranks): still updated
    conn = store.connect(":memory:")
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=SecondGoesWrong({"Firm5", "Firm6", "Firm7"}, busy=True),
                    walk=lambda: _merger_events(8), search=merger_news, out_path=None, news_cache_path=None,
                    sleep=lambda x: None, workers=1)
    assert s["status"] == "updated" and not s["model_down"], s["model_down"]
    assert s["steps_down"].startswith("step reading: the model was busy"), s["steps_down"]
    assert [p["id"] for p in s["picks"]] == [key[0], key[1], key[3]], s["picks"]
    assert O.summary_problems(s) == [(K_PROBLEMS.OUTSIDE, f"the open list's step readings stopped ({s['steps_down']}); "
                                                          f"the list was made without them")]
    # every first reading of the day refused: no step is read, and the list is still made, by the deadlines and
    # the news alone (the newest news first among these alike)
    class RefuseSteps(MergerNames):
        def generate(self, prompt, schema=None):
            if "Market question:" in prompt:
                raise ai.GeminiError("fake-gemma: HTTP 400: blocked", status=400, model="fake-gemma", refused=True)
            return super().generate(prompt, schema)
    conn = store.connect(":memory:")
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=RefuseSteps(), walk=lambda: _merger_events(8), search=merger_news,
                    out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    assert s["status"] == "updated" and not s["model_down"] and s["steps_down"] == \
        "step reading: the request was refused (all 8 readings failed)", s["steps_down"]
    assert [(p["id"], p["place"]) for p in s["picks"]] == [(key[i], "deadline") for i in range(3)], s["picks"]


class StoredNews:
    """The news step's stored searches, as the daily run's later steps read them (cached_news): the firms in
    `searched` were searched today, the others not (the day's searches did not reach them)."""

    def __init__(self, searched):
        self.searched = searched

    def get(self, key, now):
        return merger_news(key.split("|")[0]) if key.split()[0] in self.searched else None

    def put(self, key, headlines, now):
        pass

    def save(self, now=None):
        pass


def test_a_story_not_searched_today_takes_no_reading_for_a_place():
    # the daily run's later steps read only the searches the news step stored: a story none of whose searches is
    # stored cannot be listed that day, so the second readings and the "already out" readings go to the stories
    # searched today, and the list is full
    key = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(8)}
    conn = store.connect(":memory:")
    spare, O.CONFIRM_SPARE = O.CONFIRM_SPARE, 0      # day 1: only the three that take the places are read again
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            s1 = O.daily(conn=conn, now=NOW, client=MergerNames(), walk=lambda: _merger_events(8), search=merger_news,
                         out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    finally:
        O.CONFIRM_SPARE = spare
    assert [p["id"] for p in s1["picks"]] == [key[0], key[1], key[2]]
    # day 2: Firm0's market has left the pool; the day's searches reached the cards and Firm6 and Firm7, not Firm3-5
    events = [e for e in _merger_events(8) if "Firm0 " not in e["title"]]
    c = MergerNames()
    with contextlib.redirect_stdout(io.StringIO()):
        s2 = O.daily(conn=conn, now=NOW + DAY, client=c, walk=lambda: events, search=merger_news, out_path=None,
                     news_cache_path=None, news_cache=StoredNews({"Firm1", "Firm2", "Firm6", "Firm7"}),
                     cached_news=True, sleep=lambda x: None, workers=1)
    asked = sorted({p.split("Market question: ")[1].split()[0] for p in c.steps_asked()})
    assert asked == ["Firm6", "Firm7"], asked
    outs = {m.split(" and ")[0] for p in c.outs_asked() for m in re.findall(r"Question: (Firm\d+ and)", p)}
    assert not outs & {"Firm3", "Firm4", "Firm5"}, outs
    assert [p["id"] for p in s2["picks"]] == [key[1], key[2], key[6]] and s2["status"] == "updated", s2["picks"]


def test_a_story_with_a_live_step_is_searched_every_day():
    # only a story the day searched can be listed, so the stories whose step could take a place (one both readings
    # marked, or one the first marked while the second is not asked yet) are searched right after the latest
    # list's cards, ahead of the rotation's stories never searched
    key = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(11)}
    conn = store.connect(":memory:")
    spare, O.CONFIRM_SPARE = O.CONFIRM_SPARE, 0
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            O.daily(conn=conn, now=NOW, client=MergerNames(), walk=lambda: _merger_events(8), search=merger_news,
                    out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1)
    finally:
        O.CONFIRM_SPARE = spare
    # three more merger stories, named, that no day searched yet
    for i in range(8, 11):
        store.save_filing(conn, str(100 + i), "merger_acquisition",
                          {"subject": f"Firm{i} and Rival{i}", "decider": f"Firm{i}'s board",
                           "search_names": f"Firm{i} Rival{i}", "search_event": f"Firm{i} Rival{i} merger"}, "person")
    r = O.Run(conn, NOW + DAY, walk=lambda: _merger_events(11), news_limit=5)
    r.build_pool()
    r.build_stories()
    assert r.live_steps() == {key[i] for i in range(8)}
    assert [s["key"] for s in r.news_todo()] == [key[0], key[1], key[2], key[3], key[4]]
    # with no live step left, the rotation's stories never searched come right after the cards again
    r = O.Run(conn, NOW + 9 * DAY, walk=lambda: _merger_events(11), news_limit=5)
    r.build_pool()
    r.build_stories()
    assert not r.live_steps() and [s["key"] for s in r.news_todo()] == [key[0], key[1], key[2], key[10], key[8]]


def test_no_step_still_three_cards():
    # the reading marks no step: the cards are still the user's kinds that end soonest (no card needs a step): the
    # dated answer due November 15, then the December 31 stories, the newer news first (Roe's leak is 10 hours old,
    # Acme's 19.5), none showing a step on its face or in its headlines
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        s = _run(conn, NOW, FakeClient(mark=lambda n, t: False), out)
        cards = json.load(open(out))["days"][0]["cards"]
        assert [(c["id"], c["place"]) for c in cards] == [(TURNER_K, "dated"), (ROE_K, "deadline"), (ACME_K, "deadline")]
        assert all(c["headline"] is None and not any(h["step"] for h in c["headlines"]) for c in cards)
        assert s["status"] == "updated" and [p["steps_from"] for p in s["picks"][1:]] == [{"model": 0}] * 2


def test_every_card_is_checked_each_day_with_its_own_steps():
    # day 2: today's search finds nothing for Acme, but its card is read again ("already out"), its own step
    # headline given, and shows on that reading made today
    def quiet_acme(query, after=None, before=None, limit=None):
        return [] if query.startswith("Acme") else fake_search(query, after, before, limit)
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        c = FakeClient()
        s = _run(conn, NOW + DAY, c, out, quiet_acme)
        acme = [b for p in c.outs_asked() for b in p.split("### Market id=")[1:] if ACME_Q in b]
        assert acme and "Acme and Globex in merger talks, people familiar say" in acme[0], c.outs_asked()
        day = json.load(open(out))["days"][0]
        card = next(x for x in day["cards"] if x["id"] == ACME_K)
        assert s["status"] == "updated" and card["checked_at"] == "2026-11-14T09:00:00Z"
        assert all(x["checked_at"] == "2026-11-14T09:00:00Z" for x in day["cards"])
    # no reading can be made today (the day's cap is spent): no card shows on yesterday's check, the dated one
    # neither, and the day is still "updated"
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        c = FakeClient()
        with contextlib.redirect_stdout(io.StringIO()):
            s = O.daily(conn=conn, now=NOW + DAY, client=c, walk=lambda: EVENTS, search=quiet_acme, out_path=out,
                        news_cache_path=None, sleep=lambda x: None, workers=1, out_left=0)
        assert not c.outs_asked() and s["status"] == "updated" and s["picks"] == [], s["picks"]
        assert store.get_open_day(conn, "2026-11-14")["cards"] == []
    # a week on, no headline of the last 7 days names Roe, Acme or Ruritania and their steps are past LIVE_DAYS: an
    # any-day card with nothing for its check to read takes no place, so no check is spent on it (Turner's answer is
    # out); the day is "updated" with no card rather than a card checked on nothing
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        c = FakeClient()
        s = _run(conn, NOW + 8 * DAY, c, out)
        assert not c.outs_asked() and s["status"] == "updated" and s["picks"] == [], (c.outs_asked(), s["picks"])


def test_open_json_publishes_three_a_day():
    # a day stored under the older five places is published as its best three, its count of new cards with them;
    # the rules are the three places' own
    conn = store.connect(":memory:")
    old = [{"id": f"c{i}", "place": p, "label": "new" if i % 2 == 0 else "listed", "listed_since": "2026-11-25",
            "event_ids": [str(i)], "slugs": []} for i, p in enumerate(("stays", "new step", "gone quiet", "new step",
                                                                          "dated"))]
    store.save_open_day(conn, "2026-11-25", O.STATUS_UPDATED, NOW, old, info={"new_today": 3, "held_back": 1})
    doc = O.open_doc(conn, NOW)
    day = doc["days"][0]
    assert [c["id"] for c in day["cards"]] == ["c0", "c1", "c2"] and day["new_today"] == 2 and day["held_back"] == 1
    # dated_days: the page says one place can go to an answer decided in advance that comes out within this many days;
    # since a dated answer ranks by its reveal date with the rest, that is the horizon (SOON_DAYS), no longer 3
    # timing: what a card's timing fields mean, and what changed on 2026-11-30, for the page
    assert doc["rules"] == {"min_volume": 10_000, "per_day": 3, "at_least": 3, "live_days": 7, "fresh_days": 3,
                            "dated_days": 35, "held_back_days": 7, "soon_days": 35, "step_needed": False,
                            "prompt_version": "open-step-2 / open-out-2",
                            "model": "gemma-4-31b-it / gemini-3.5-flash-lite", "timing": O.TIMING_RULE}, doc["rules"]
    assert doc["rules"]["dated_days"] == O.SOON_DAYS
    assert "to reveal_at on a dated card" in O.TIMING_RULE and "Since 2026-11-30" in O.TIMING_RULE


def test_open_json_publishes_the_newest_two_days_with_no_internal_fields():
    # the page reads the newest list and the last updated list's run time (OpenNow.tsx), the catalog the newest two
    # days' cards (sync.OPEN_DAYS): open.json holds the newest two days (2026-12-04: it held 14), and the newest
    # "updated" one too when neither of them is. Its cards carry no event ids or slugs; the store keeps every day
    # with them, where the closed list and the watchlist read them (store.open_story_idents)
    from watchlist import sync
    assert O.KEEP_DAYS == 2 and O.KEEP_DAYS >= sync.OPEN_DAYS
    conn = store.connect(":memory:")

    def card(i):
        return {"id": f"c{i}", "place": "deadline", "label": "listed", "listed_since": "2026-11-20",
                "question": f"Question {i}?", "polymarket": {"url": f"https://polymarket.com/event/e{i}"},
                "event_ids": [str(i)], "slugs": [f"s{i}"], "entered": "2026-11-20"}
    for n, day in enumerate(("2026-11-20", "2026-11-21", "2026-11-22", "2026-11-23")):
        store.save_open_day(conn, day, O.STATUS_UPDATED, NOW + n * DAY, [card(n)], info={"new_today": 0})
    doc = O.open_doc(conn, NOW)
    assert [d["day"] for d in doc["days"]] == ["2026-11-23", "2026-11-22"]
    assert all(not set(c) & {"event_ids", "slugs", "entered"} for d in doc["days"] for c in d["cards"])
    assert store.open_story_idents(conn, "c3") == (["3"], ["s3"]) and len(store.open_days(conn)) == 4
    # what visitors may watch: the newest two days' cards, as before
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "open.json")
        O.write_json(doc, path)
        rows = sync.catalog_payload(markets_path=os.path.join(tmp, "none"), closed_path=os.path.join(tmp, "none"),
                                    open_path=path)["open"]
    assert [r["story"] for r in rows] == ["c3", "c2"] and rows[0]["url"] == "https://polymarket.com/event/e3"
    # the newest two not updated today (their run kept the last cards): the newest updated day is published too,
    # since the page's "Updated" time is that list's run
    for n, day in enumerate(("2026-11-24", "2026-11-25")):
        store.save_open_day(conn, day, O.STATUS_STALE, NOW + (4 + n) * DAY, [card(3)], info={"new_today": 0})
    doc = O.open_doc(conn, NOW)
    assert [(d["day"], d["status"]) for d in doc["days"]] == [("2026-11-25", O.STATUS_STALE),
                                                             ("2026-11-24", O.STATUS_STALE),
                                                             ("2026-11-23", O.STATUS_UPDATED)], doc["days"]


def test_a_published_headline_keeps_only_an_https_link():
    # the lists publish only https links (the security review of 2026-12-04): a javascript:, data: or http: link
    # from a feed is published as "", wherever it was kept from
    steps = [{"title": "Acme and Globex in merger talks", "source": "Bloomberg", "published": ts_iso(-2),
              "url": "javascript:alert(1)"}]
    got = O._out_headline(steps[0], steps, steps[0])
    assert got["url"] == "" and got["step"] and got["on_card"] and got["title"] == "Acme and Globex in merger talks"
    for url, kept in (("https://news.google.com/rss/articles/x", True), ("HTTPS://example.com/a", True),
                      ("http://example.com/a", False), ("data:text/html,x", False), (" javascript:x", False),
                      ("https://", False), ("", False), (None, False)):
        assert O._out_headline(dict(steps[0], url=url), [], None)["url"] == (url.strip() if kept else ""), url


INITECH = event(8, "Initech and Hooli merger announced by...?",
                [market(81, "Initech and Hooli merger announced by December 20?", end="2026-12-21T00:00:00Z")])
INITECH_K = O.story_key(INITECH["title"])
KEPT = "step cards kept from the last list (no step readings today)"


@contextlib.contextmanager
def initech():
    """A merger due Dec 20 with news but no step (its one headline has no step word), beside the fixture's stories:
    two weeks before Roe's and Acme's deadlines, in the same ring until Nov 14 (36 days on), so a step moves them up
    past it there; on Nov 15 (35 days on) it is in the nearer ring."""
    heads = [(-8, "Reuters", "Initech and Hooli boards to review the merger terms")]
    saved_names, saved_news = dict(NAMES), dict(NEWS)
    NAMES[INITECH["title"]] = dict(kind="merger_acquisition", subject="Initech and Hooli", decider="Initech's board",
                                   search_names="Initech Hooli", search_event="Initech Hooli merger")
    NEWS.update({"Initech Hooli": heads, "Initech Hooli merger": heads})
    try:
        yield
    finally:
        NAMES.clear()
        NAMES.update(saved_names)
        NEWS.clear()
        NEWS.update(saved_news)


def _list_day(conn, now, out, step_client, events):
    """One day's list (O.daily) with the names and "already out" model up and step_client for the step readings:
    (summary, the day as open.json has it)."""
    with contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=now, client=FakeClient(), step_client=step_client, walk=lambda: events,
                    search=fake_search, out_path=out, news_cache_path=None, sleep=lambda s: None, workers=1)
    return s, json.load(open(out))["days"][0]


def _day_one(conn, out):
    """Nov 13's list on the step prompt before this one (open-step-1): Turner, then Roe's and Acme's steps."""
    new, O.PROMPT_VERSION = O.PROMPT_VERSION, "open-step-1"
    try:
        _, d1 = _list_day(conn, NOW, out, FakeClient(), EVENTS + [INITECH])
    finally:
        O.PROMPT_VERSION = new
    assert [(c["id"], c["place"]) for c in d1["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                           (ACME_K, "new step")], d1["cards"]
    return d1


def test_a_day_with_no_step_readings_keeps_the_last_step_cards():
    # Dec 2, 2026: the step prompt changed overnight and Gemma stayed busy, so no reading of the new version could be
    # made, and the three step cards fell to stories due sooner, with no headline. Now, on a day with no step
    # readings, each step card of the last list keeps the step it showed while its market is open: Roe and Acme hold
    # their places and faces against Initech-Hooli (due Dec 20, no step). The "already out" checks are made as always
    # (their model is up), so the day is "updated"
    with initech(), tempfile.TemporaryDirectory() as tmp:
        conn, out = store.connect(":memory:"), os.path.join(tmp, "open.json")
        d1 = _day_one(conn, out)
        # Nov 14: no step reading of the new version can be made (the step model and its fallback down)
        s2, d2 = _list_day(conn, NOW + DAY, out, FakeClient(down=True), EVENTS + [INITECH])
        assert s2["status"] == "updated" and s2["steps_down"] and not s2["model_down"], s2
        assert [(c["id"], c["place"]) for c in d2["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                               (ACME_K, "new step")], d2["cards"]
        assert [c["headline"] for c in d2["cards"]] == [c["headline"] for c in d1["cards"]]
        assert d2["cards"][1]["headline"]["title"] == "White House weighs Jane Roe's future, officials say"
        assert all(c["label"] == "listed" and c["checked_at"] == "2026-11-14T09:00:00Z" for c in d2["cards"])
        assert s2["counts"][KEPT] == 2
        # Nov 15: Roe's market has closed (its event left the open pool), so only Acme's card is kept; Initech-Hooli,
        # now within the nearer ring, takes the place ahead of it, with no step
        s3, d3 = _list_day(conn, NOW + 2 * DAY, out, FakeClient(down=True), EVENTS[1:] + [INITECH])
        assert [(c["id"], c["place"]) for c in d3["cards"]] == [(TURNER_K, "dated"), (INITECH_K, "deadline"),
                                                               (ACME_K, "new step")], d3["cards"]
        assert d3["cards"][1]["headline"] is None and d3["cards"][2]["headline"] == d1["cards"][2]["headline"]
        assert s3["counts"][KEPT] == 1


def test_the_step_readings_decide_on_a_day_they_are_made():
    # the same Nov 14 with the step readings made (this version marks no step): nothing is kept, Roe's and Acme's old
    # steps count no more, and Initech-Hooli, due sooner, takes a place: what Dec 2 showed, now only when the
    # readings say so
    with initech(), tempfile.TemporaryDirectory() as tmp:
        conn, out = store.connect(":memory:"), os.path.join(tmp, "open.json")
        _day_one(conn, out)
        s2, d2 = _list_day(conn, NOW + DAY, out, FakeClient(mark=lambda n, t: False), EVENTS + [INITECH])
    assert not s2["steps_down"] and KEPT not in s2["counts"], s2["counts"]
    got = [(c["id"], c["place"], c["headline"]) for c in d2["cards"]]
    assert got[:2] == [(TURNER_K, "dated", None), (INITECH_K, "deadline", None)], got
    assert got[2][0] in (ROE_K, ACME_K) and got[2][1:] == ("deadline", None), got


def test_one_failed_reading_leaves_its_story_unread():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        busy_roe = FakeClient(fail_steps="Jane Roe")
        s = _run(conn, NOW, busy_roe, out)
        assert s["status"] == "updated" and not s["model_down"] and s["step_failed"] == [ROE_K], s["step_failed"]
        # Roe, never read, still takes a place by its deadline, after Acme, whose step moved it up
        assert [(c["id"], c["place"]) for c in json.load(open(out))["days"][0]["cards"]] == [
            (TURNER_K, "dated"), (ACME_K, "new step"), (ROE_K, "deadline")]
        # no reading of Roe is stored, so its headlines are still new at the next run, which reads and lists it
        assert store.open_answer_history(conn, ROE_K, O.PROMPT_VERSION) == []
        s2 = _run(conn, NOW + 3600, FakeClient(), out)
        assert ROE_K in [p["id"] for p in s2["picks"]] and s2["step_reading"]["reading 1: stories read"] == 1, s2["picks"]
        assert [(p["id"], p["place"]) for p in s2["picks"]][1] == (ROE_K, "new step")
    # every step reading failing is the step model being down: its readings stop, and the list is made without
    # them (a busy Gemma never empties the list)
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        s = _run(conn, NOW, FakeClient(fail_steps="Market question:"), out)
        assert s["status"] == "updated" and not s["model_down"] and s["steps_down"].startswith("step reading"), s
        assert [(p["id"], p["place"]) for p in s["picks"]] == [(TURNER_K, "dated"), (ROE_K, "deadline"),
                                                               (ACME_K, "deadline")]


def many_search(query, after=None, before=None, limit=None):
    """fake_search with 12 more Acme step headlines: more than one step reading is given."""
    hs = fake_search(query, after, before, limit)
    if query.startswith("Acme Globex"):
        hs += [{"title": f"Acme and Globex weigh deal option {i}", "source": "Blog", "published": ts_iso(-30 - i),
                "url": f"https://news/acme-{i}"} for i in range(12)]
    return hs


def test_a_rerun_on_the_same_news_asks_nothing():
    # Acme has 14 step-word headlines, more than one reading is given: the left-out ones were in the pool the
    # reading picked from, so a re-run of the day on the same news asks nothing and lists the same cards
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        first = FakeClient()
        _run(conn, NOW, first, out, many_search)
        acme = [p for p in first.steps_asked() if "Acme" in p.split("Numbered")[0]]
        assert len(step_lines(acme[0])) == O.STEP_HEADLINES, acme[:1]
        cards = json.load(open(out))["days"][0]["cards"]
        again = FakeClient()
        _run(conn, NOW + 3600, again, out, many_search)
        assert not again.steps_asked() and not again.outs_asked(), [p[:200] for p in again.steps_asked()]
        # the same cards, but their time left, counted from the re-run's own time: an hour less
        after = json.load(open(out))["days"][0]["cards"]
        bare = lambda cs: [dict(c, timing=dict(c["timing"], left_s=None, written_at=None)) for c in cs]  # noqa: E731
        assert bare(after) == bare(cards)
        assert [c["timing"]["left_s"] for c in after] == [c["timing"]["left_s"] - 3600 for c in cards]
        assert {c["timing"]["written_at"] for c in after} == {"2026-11-13T05:00:00-05:00"}


@two_readings
def test_a_down_rerun_keeps_the_days_list():
    # a good list, then a re-run the same day with a new headline while the model is down: the list made
    # earlier today stands (it is not replaced by yesterday's, or by none)
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        day = json.load(open(out))["days"][0]
        s = _run(conn, NOW + 2 * 3600, FakeClient(down=True), out, plus_search)
        assert s["model_down"] and s["kept_earlier_list"] == "2026-11-13T09:00:00Z" and s["status"] == "updated"
        again = json.load(open(out))["days"][0]
        assert again["status"] == "updated" and again["cards"] == day["cards"] and again["run_at"] == day["run_at"]
        assert store.get_open_day(conn, "2026-11-13")["run_at"] == NOW
    # every step reading refused (or answering nothing) is the step model being down: no new step is read, and the
    # day's list is made all the same, from yesterday's steps and the deadlines
    for answer in ("refused", "empty"):
        class Bad(FakeClient):
            def generate(self, prompt, schema=None):
                if "Market question:" in prompt:
                    self.prompts.append(prompt)
                    if answer == "refused":
                        raise ai.GeminiError("fake: HTTP 400: bad", status=400, model="fake", refused=True)
                    return json.dumps({"headlines": []}), "fake", {}
                return super().generate(prompt, schema)
        conn = store.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "open.json")
            _run(conn, NOW, FakeClient(), out)
            s = _run(conn, NOW + DAY, Bad(), out, plus_search)
            assert s["status"] == "updated" and not s["model_down"] and "all" in s["steps_down"], (answer, s)
            d2 = json.load(open(out))["days"][0]
            assert d2["day"] == "2026-11-14" and d2["new_today"] == 0 and d2["status"] == "updated"
            assert [(c["id"], c["place"]) for c in d2["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                                   (ACME_K, "new step")], d2["cards"]


def test_the_models_down_keep_the_last_cards_that_can_still_take_a_place():
    # the last list was made on the step reading before this one (its readings are another PROMPT_VERSION's), and
    # the next run finds every model down: no "already out" reading can be made, so the day is "not updated today"
    # and keeps the last list's cards that can still take a place, each rebuilt on today's data (its timing), never
    # dropped for want of a reading of the new version. No step reading could be made either (the step model and its
    # fallback down), so each step card keeps the step it showed (Run.keep_step_cards, 2026-12-04), its place and
    # its face as they were, rather than fall to a deadline card
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        new, O.PROMPT_VERSION = O.PROMPT_VERSION, "open-step-1"
        try:
            _run(conn, NOW, FakeClient(), out)
        finally:
            O.PROMPT_VERSION = new
        d1 = json.load(open(out))["days"][0]
        assert [(c["id"], c["place"]) for c in d1["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                               (ACME_K, "new step")]
        s = _run(conn, NOW + DAY, FakeClient(down=True), out)
        d2 = json.load(open(out))["days"][0]
        assert s["status"] == O.STATUS_STALE and d2["status"] == "not updated today" and s["steps_down"]
        assert [(c["id"], c["place"]) for c in d2["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                               (ACME_K, "new step")], d2["cards"]
        assert [c["headline"] for c in d2["cards"]] == [c["headline"] for c in d1["cards"]]
        assert s["counts"]["step cards kept from the last list (no step readings today)"] == 2
        assert all(c["label"] == "listed" and c["checked_at"] == "2026-11-13T09:00:00Z" for c in d2["cards"])
        assert [c["timing"]["left_s"] for c in d2["cards"]] == [c["timing"]["left_s"] - DAY for c in d1["cards"]]
        # three days on Turner's answer is out (revealed November 15): its card goes; the others stay
        s = _run(conn, NOW + 3 * DAY, FakeClient(down=True), out)
        assert [c["id"] for c in json.load(open(out))["days"][0]["cards"]] == [ROE_K, ACME_K], s["picks"]
        # a week later no headline of the last 7 days names Roe or Acme: an any-day card with nothing for its
        # "already out" check to read can take no place, so no check is asked of the model (it is never found down)
        # and the day is made with no card
        down = FakeClient(down=True)
        s = _run(conn, NOW + 8 * DAY, down, out)
        assert s["status"] == O.STATUS_UPDATED and not down.outs_asked(), (s["status"], s["model_down"])
        assert json.load(open(out))["days"][0]["cards"] == [], s["picks"]
    # the step model answers the new version's first readings, then is busy for every second one: a step only the
    # first reading marked cannot count yet, so none moves a story up, and the list is made all the same ("updated":
    # only the "already out" checks must be made); the two stories' second readings wait for a catch-up

    class FirstOnly(FakeClient):
        def generate(self, prompt, schema=None):
            if "Market question:" in prompt and any(_asked([prompt])[0] in p for p in self.steps_asked()):
                self.prompts.append(prompt)
                raise ai.GeminiError("fake-gemma: HTTP 503: busy", status=503, model="fake-gemma")
            return super().generate(prompt, schema)
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        new, O.PROMPT_VERSION = O.PROMPT_VERSION, "open-step-1"
        try:
            _run(conn, NOW, FakeClient(), out)
        finally:
            O.PROMPT_VERSION = new
        with contextlib.redirect_stdout(io.StringIO()):
            s = _run(conn, NOW + DAY, FirstOnly(), out)
        assert s["status"] == O.STATUS_UPDATED and s["step_reading"]["reading 1: stories read"] == 3, s["step_reading"]
        assert s["step_failed"] == sorted([ROE_K, ACME_K]) and not s["model_down"], s
        assert [(c["id"], c["place"]) for c in json.load(open(out))["days"][0]["cards"]] == [
            (TURNER_K, "dated"), (ROE_K, "deadline"), (ACME_K, "deadline")]


def test_a_rebuild_reads_no_new_step():
    # a rebuild of the day at its own run time with no new step reading (read_steps=False, as open.publish
    # does): a later step headline is not read, and the cards stay as they were
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        made = store.get_open_day(conn, "2026-11-13")
        c = FakeClient()
        s2 = O.daily(conn=conn, now=made["run_at"], client=c, walk=lambda: EVENTS, search=plus_search,
                     out_path=out, news_cache_path=None, sleep=lambda s: None, workers=1, read_steps=False)
        assert not c.steps_asked() and s2["status"] == "updated", s2["step_reading"]
        day = json.load(open(out))["days"][0]
        assert [x["id"] for x in day["cards"]] == [TURNER_K, ROE_K, ACME_K] and day["run_at"] == "2026-11-13T09:00:00Z"


def test_naming_down_does_not_cost_the_day():
    class NamesBusy(FakeClient):
        def generate(self, prompt, schema=None):
            if prompt.startswith("You fill in names"):
                self.prompts.append(prompt)
                raise ai.GeminiError("fake-lite: HTTP 503: busy", status=503, model="fake-lite")
            return super().generate(prompt, schema)

    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        busy = NamesBusy()
        s = _run(conn, NOW, busy, out)
        assert s["names_down"] and not s["model_down"] and s["status"] == "updated", s
        assert len([p for p in busy.prompts if p.startswith("You fill in names")]) == O.MODEL_TRIES
        assert s["stories"]["named"] == 0 and s["picks"] == []
        # the same day's re-run names them, reads them and lists them
        s2 = _run(conn, NOW, FakeClient(), out)
        assert not s2["names_down"] and s2["status"] == "updated" and len(s2["picks"]) == 3, s2["picks"]


def test_a_changed_event_is_read_again():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        again = FakeClient()
        _run(conn, NOW, again, out)                     # the same headlines and event: nothing is read again
        assert not again.steps_asked() and not again.outs_asked()
        key = ROE_K
        f = store.get_filing(conn, "1")
        # a new wording of the post is the same event (a person leaving): its readings stand
        store.save_filing(conn, "1", f["kind"], dict(f["names"], post="the Gadgets Department"), "person", story=key)
        same = FakeClient()
        _run(conn, NOW, same, out)
        assert not same.steps_asked() and not same.outs_asked()
        # a person changed who it is about: the new event is read, steps and "already out"
        moved_names = dict(f["names"], subject="Jane Q. Roe", post="the Gadgets Department")
        store.save_filing(conn, "1", f["kind"], moved_names, "person", story=key)
        moved = FakeClient()
        _run(conn, NOW, moved, out)
        outs = moved.outs_asked()
        assert outs and "Question: Jane Roe out as Secretary of Widgets by December 31?" in outs[0], outs[:1]
        steps = moved.steps_asked()
        assert steps and "about Jane Q. Roe or the same people" in steps[0]
        r = O.Run(conn, NOW)
        r.stories = {key: {"kind": "us_official", "names": moved_names, "events": []}}
        hist = r.history(key)
        assert hist and all(h["data"]["ident"] == r.ident(key) for h in hist)
        sh = r.step_history(key)
        assert sh and all(h["data"]["ident"] == r.ident(key) for h in sh)
        assert all(h["data"]["settles"].startswith("This market will resolve to Yes if Jane Roe") for h in hist + sh)


def test_dry_run_asks_nothing():
    conn = store.connect(":memory:")

    class NoModel:
        def generate(self, *a, **k):
            raise AssertionError("a dry run asked the model")

    s = O.daily(conn=conn, now=NOW, client=NoModel(), walk=lambda: EVENTS, search=fake_search, out_path=None,
                dry_run=True, news_cache_path=None, sleep=lambda s: None)
    assert s["would_ask"]["names (stories)"] == 4 and s["would_ask"]["reveal dates (markets)"] == 1
    assert store.pool_entries(conn) == {} and store.open_days(conn) == []          # nothing stored
    # nothing named (a dry run asks nothing): no story can take a place, so none is searched or shortlisted
    assert s["shortlist"] == [] and s["counts"]["news searches to make"] == 0


def test_consistency_files():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        rep = O.consistency(tmp, conn=conn, now=NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search,
                            news_cache_path=None, sleep=lambda s: None, seed=1, workers=1)
        assert rep["both_read"] == 3 and rep["step_agree"] == 3 and rep["step_bar_met"]   # Turner: dated, not read
        assert rep["pair_agree"] == rep["pairs_both_answered"] == 4 and rep["prompt_version"] == O.PROMPT_VERSION
        for f in ("answers.jsonl", "agreement.json", "agreement.txt", "grade_sheet.csv", "grade_key.json",
                  "grades_builder.csv"):
            assert os.path.exists(os.path.join(tmp, f)), f
        with open(os.path.join(tmp, "grade_sheet.csv")) as f:
            rows = list(csv.reader(f))
        assert rows[0][:4] == ["item", "question", "settles", "headline"] and len(rows) == 1 + rep["graded_sample"]
        assert rep["graded_sample"] == 3 and all(r[-2] == "" for r in rows[1:])      # blind: no grade filled in
        assert "reading" not in ",".join(rows[0])
        # a re-run resumes from answers.jsonl: nothing is asked again
        again = FakeClient(down=True)
        rep2 = O.consistency(tmp, conn=conn, now=NOW, client=again, walk=lambda: EVENTS, search=fake_search,
                             news_cache_path=None, sleep=lambda s: None, seed=1, workers=1)
        assert again.prompts == [] and rep2["step_agree"] == rep["step_agree"]
        # the daily cache is untouched by the test (names are kept)
        for v in (O.PROMPT_VERSION, O.OUT_VERSION):
            assert store.open_answer_history(conn, ROE_K, v) == []


# ── the run's time budget (a fake clock: minutes pass only when the fake model or feed answers) ──

class Clock:
    """A fake clock for common.Budget."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class SlowClient(FakeClient):
    """FakeClient on a fake clock: a step reading takes step_minutes to answer, an "already out" request
    out_minutes (the answer still comes: a request in flight when the budget runs out finishes)."""

    def __init__(self, clock, step_minutes=0, out_minutes=0, **kw):
        super().__init__(**kw)
        self.clock, self.step_minutes, self.out_minutes = clock, step_minutes, out_minutes

    def generate(self, prompt, schema=None):
        if "Market question:" in prompt:
            self.clock.t += self.step_minutes * 60
        elif prompt.startswith(O.OUT_PROMPT):
            self.clock.t += self.out_minutes * 60
        return super().generate(prompt, schema)


def _timed_run(conn, now, client, out, budget, search=fake_search):
    """_run with a budget: (summary, the lines it logged)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        s = O.daily(conn=conn, now=now, client=client, walk=lambda: EVENTS, search=search, out_path=out,
                    news_cache_path=None, sleep=lambda s: None, workers=1, budget=budget)
    return s, buf.getvalue().splitlines()


def _asked(prompts):
    """The market question of each step prompt, in the order asked."""
    return [p.split("Market question: ", 1)[1].split("\n", 1)[0] for p in prompts]


# the questions as the step reading is asked them: Polymarket's own, tidied ("Ruritania–Freedonia ...")
ROE_Q, ACME_Q, RUR_Q = (O.clean_question(EVENTS[i]["markets"][0]["question"]) for i in range(3))


def test_ask_stops_once_the_time_is_spent():
    # no request starts once the run's time is spent, and a busy model is not asked again after it
    c = FakeClient()
    try:
        O.ask(c, "You read news headlines", None, sleep=lambda s: None, stop=lambda: True)
        raise AssertionError("a request was asked after the time was spent")
    except O.OutOfTime:
        pass
    assert c.prompts == []
    busy, slept, spent = FakeClient(down=True), [], iter([False, True])
    try:
        O.ask(busy, "You read news headlines", None, sleep=slept.append, stop=lambda: next(spent))
        raise AssertionError("a busy model was asked again after the time was spent")
    except O.OutOfTime:
        pass
    assert len(busy.prompts) == 1 and slept == []
    # Budget on a fake clock: a reserve is kept back
    clock = Clock()
    b = Budget(60 * 60, clock=clock)
    clock.t = 39 * 60
    assert not b.expired(20 * 60) and b.left() == 21 * 60
    clock.t = 40 * 60
    assert b.expired(20 * 60) and not b.expired() and b.seconds == 3600


class BusyFor(FakeClient):
    """FakeClient whose next `busy` requests answer 503 (high demand)."""

    def __init__(self, busy, **kw):
        super().__init__(**kw)
        self.busy_left = busy

    def generate(self, prompt, schema=None):
        if self.busy_left:
            self.busy_left -= 1
            self.prompts.append(prompt)
            raise ai.GeminiError("fake-lite: HTTP 503: high demand", status=503, model="fake-lite")
        return super().generate(prompt, schema)


def test_a_busy_model_gets_a_long_pause_and_an_answer_resets_it():
    # three busy answers in a row (30-45 s apart), then the wait before the next try is a pause of 5-10 minutes;
    # the answer starts the count again
    c, slept = BusyFor(3), []
    assert O.ask(c, O.OUT_PROMPT, None, sleep=slept.append) == ({"answers": []}, "fake-lite")
    assert len(slept) == 3 and all(30 <= s <= 45 for s in slept[:2]) and 300 <= slept[2] <= 600, slept
    assert c.busy.streak == 0
    c.busy_left, slept = 1, []
    O.ask(c, O.OUT_PROMPT, None, sleep=slept.append)
    assert len(slept) == 1 and 30 <= slept[0] <= 45, slept
    # the count is the client's, over its requests: two busy answers here, two more in the next request, whose
    # first wait stays short (one 503 to three readers at once is no rush) and whose second is the long pause
    c.busy_left, slept = 4, []
    try:
        O.ask(c, O.OUT_PROMPT, None, sleep=slept.append, tries=2)
        raise AssertionError("a busy model answered")
    except O.ModelDown:
        pass
    O.ask(c, O.OUT_PROMPT, None, sleep=slept.append)
    assert len(slept) == 3 and all(30 <= s <= 45 for s in slept[:2]) and 300 <= slept[2] <= 600, slept


def test_step_readers_stop_once_the_model_is_down():
    # two readers at once (Roe's and Acme's): Acme's reading is busy at once, and Roe's key is refused a moment
    # later. Once the step model is called down, Acme's reader asks no more (it does not wait out its other tries)
    # and is not left for the next run (a refused key fails the same way again); the list is made without them
    import time

    class AcmeBusy(FakeClient):
        def generate(self, prompt, schema=None):
            if "Market question:" in prompt:
                self.prompts.append(prompt)
                if ACME_Q in prompt:
                    raise ai.GeminiError("fake-lite: HTTP 503: busy", status=503, model="fake-lite")
                time.sleep(0.1)
                raise ai.GeminiError("fake-lite: HTTP 401: key refused", status=401, model="fake-lite")
            return super().generate(prompt, schema)

    conn = store.connect(":memory:")
    c = AcmeBusy()
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        s = O.daily(conn=conn, now=NOW, client=c, walk=lambda: EVENTS, search=fake_search,
                    out_path=os.path.join(tmp, "open.json"), news_cache_path=None, sleep=lambda x: time.sleep(0.2),
                    workers=2)
    assert s["status"] == O.STATUS_UPDATED and not s["model_down"]
    assert s["steps_down"].startswith("step reading: the key was refused"), s["steps_down"]
    assert len([p for p in c.steps_asked() if ACME_Q in p]) <= 1 and s["out_of_time"] is None, s["out_of_time"]
    assert O.summary_problems(s) == [(K_PROBLEMS.OUTSIDE, f"the open list's step readings stopped ({s['steps_down']}); "
                                                          f"the list was made without them")] and len(s["picks"]) == 3


def test_a_long_pause_never_runs_past_the_budget():
    # on a fake clock with 4 minutes left: two short waits, then the long pause ends when the time is spent and
    # the request is left for the next run (OutOfTime), not failed
    clock = Clock()
    b = Budget(4 * 60, clock=clock)
    c = FakeClient(down=True)

    def sleep(s):
        clock.t += s
    try:
        O.ask(c, O.OUT_PROMPT, None, sleep=sleep, stop=b.expired, left=b.left)
        raise AssertionError("the request was not left for the next run")
    except O.OutOfTime:
        pass
    assert len(c.prompts) == 3 and abs(clock.t - 240) < 1e-6, clock.t
    # in a run: a step model busy all along pauses only inside the time for step readings (the budget less the
    # 20 minutes kept for "already out"); what it could not read waits for the next run, and the day is updated
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        clock, ends = Clock(), []

        def run_sleep(s):
            clock.t += s
            ends.append(clock.t)
        busy = FakeClient(fail_steps="Market question:")
        with contextlib.redirect_stdout(io.StringIO()):
            s = O.daily(conn=conn, now=NOW, client=busy, walk=lambda: EVENTS, search=fake_search, out_path=out,
                        news_cache_path=None, sleep=run_sleep, workers=1, budget=Budget(30 * 60, clock=clock))
        window = (30 - O.OUT_RESERVE_MINUTES) * 60
        assert max(ends) <= window + 1e-6 and abs(max(ends) - window) < 1e-6, ends       # one pause cut at its end
        assert any(b - a > max(K.STEP_BUSY_WAIT) for a, b in zip([0.0] + ends, ends)), ends    # a long one
        assert s["status"] == "updated" and not s["model_down"], s["model_down"]
        assert s["out_of_time"]["left_for_next_run"]["steps 1"], s["out_of_time"]


@two_readings
def test_the_budget_stops_new_step_readings():
    # a slow step model (20 minutes an answer) and a 60-minute budget: no step reading starts in its last 20
    # minutes, kept for "already out". Roe's and Acme's first readings are made and stored as they arrive;
    # Ruritania's first reading and both second readings are left for the next run. A step counts with both
    # readings, so none moves a story up today: the cards are the dated one and the two stories by their deadline,
    # and the day is still "updated"
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        clock = Clock()
        slow = SlowClient(clock, step_minutes=20)
        s, lines = _timed_run(conn, NOW, slow, out, Budget(60 * 60, clock=clock))
        assert s["status"] == "updated" and not s["model_down"] and not s["step_failed"], s["model_down"]
        assert _asked(slow.steps_asked()) == [ROE_Q, ACME_Q] and s["requests"]["steps 1"] == 2, s["requests"]
        assert "steps 2" not in s["requests"]
        assert s["out_of_time"] == {"left_for_next_run": {
            "steps 1": [RUR_K], "steps 2": sorted([ROE_K, ACME_K])}}, s["out_of_time"]
        st = s["step_reading"]
        assert st["reading 1: stories read"] == 2 and st["reading 1: stories left for the next run (out of time)"] == 1
        assert st["reading 2: stories left for the next run (out of time)"] == 2
        # the readings made are in the store; the "already out" readings had the 20 minutes kept for them
        for k in (ROE_K, ACME_K):
            assert [r["run"] for r in store.open_answer_history(conn, k, O.PROMPT_VERSION)] == [1], k
        assert store.open_answer_history(conn, RUR_K, O.PROMPT_VERSION) == []
        assert len(slow.outs_asked()) == 2
        day = json.load(open(out))["days"][0]
        assert day["status"] == "updated" and [(c["id"], c["place"]) for c in day["cards"]] == [
            (TURNER_K, "dated"), (ROE_K, "deadline"), (ACME_K, "deadline")], day["cards"]
        assert [x for x in lines if "out of time" in x] == [
            "  out of time: the 60-minute budget ran out, so 3 stories were left for the next run (1 first step "
            "reading(s), 2 second step reading(s)); today's list is made from what was read"], lines
        # Ruritania was not read, so its headlines are still new the next day; Acme's were read
        info = store.get_open_day(conn, "2026-11-13")["info"]
        assert store.open_answer_history(conn, RUR_K, O.PROMPT_VERSION) == []
        assert info["left_for_next_run"] == {"steps 1": 1, "steps 2": 2}

        # the next day, with time to spare: Ruritania's first reading (left yesterday) and Roe's on its new
        # headline; Acme's first reading is not asked again; every second reading is made; the cards show
        again = SlowClient(Clock(), step_minutes=20)
        s2, lines2 = _timed_run(conn, NOW + DAY, again, out, Budget(600 * 60, clock=again.clock))
        assert s2["requests"]["steps 1"] == 2 and s2["requests"]["steps 2"] == 4, s2["requests"]
        assert _asked(again.steps_asked())[:2] == [ROE_Q, RUR_Q]
        assert s2["out_of_time"] is None and not [x for x in lines2 if "out of time" in x]
        d2 = json.load(open(out))["days"][0]
        assert d2["status"] == "updated" and [(c["id"], c["place"]) for c in d2["cards"]] == [
            (TURNER_K, "dated"), (ROE_K, "new step"), (ACME_K, "new step")], d2["cards"]
        # Ruritania, read for "already out" with the others, is held back ("hit by 'enemy strike'": unclear)
        assert RUR_K not in [p["id"] for p in s2["picks"]] and [h["id"] for h in s2["held_back"]] == [RUR_K]


@two_readings
def test_a_killed_run_keeps_its_readings():
    # every reading is stored as it arrives: a run killed during the step readings (the step's timeout) keeps
    # the ones it made, and the next run does not ask them again
    class Killed(BaseException):
        pass

    class KilledOnTheThird(FakeClient):
        def generate(self, prompt, schema=None):
            if "Market question:" in prompt and len(self.steps_asked()) == 2:
                raise Killed()
            return super().generate(prompt, schema)

    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        try:
            _run(conn, NOW, KilledOnTheThird(), out)
            raise AssertionError("the run was not killed")
        except Killed:
            pass
        assert store.open_days(conn) == []                                  # no list was made ...
        for k in (ROE_K, ACME_K):                                           # ... but the readings are kept
            assert [r["run"] for r in store.open_answer_history(conn, k, O.PROMPT_VERSION)] == [1], k
        again = FakeClient()
        s = _run(conn, NOW + 3600, again, out)
        assert s["requests"]["steps 1"] == 1 and s["requests"]["steps 2"] == 3, s["requests"]
        assert _asked(again.steps_asked())[0] == RUR_Q
        assert [c["id"] for c in json.load(open(out))["days"][0]["cards"]] == [TURNER_K, ROE_K, ACME_K]


@two_readings
def test_the_budget_stops_already_out_too():
    # the six step readings take 20 minutes each and an "already out" request 15, on a 130-minute budget:
    # every step reading starts before the last 20 minutes, the first "already out" request runs in them,
    # the second is left. A story both "already out" readings have not checked is not listed today
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        clock = Clock()
        slow = SlowClient(clock, step_minutes=20, out_minutes=15)
        s, lines = _timed_run(conn, NOW, slow, out, Budget(130 * 60, clock=clock))
        assert s["status"] == "updated" and not s["model_down"]
        assert s["requests"]["steps 1"] == 3 and s["requests"]["steps 2"] == 3 and len(slow.outs_asked()) == 1
        # every card needs both readings made today: with the second left, no card shows today
        assert s["out_of_time"]["left_for_next_run"] == {"already out": sorted([ROE_K, ACME_K, TURNER_K, RUR_K])}
        assert store.get_open_day(conn, "2026-11-13")["cards"] == [] and json.load(open(out))["days"] == []
        assert [x for x in lines if "out of time" in x] == [
            "  out of time: the 130-minute budget ran out, so 4 stories were left for the next run (4 \"already "
            "out\" check(s)); today's list is made from what was read"], lines
        # a re-run reads only the second "already out" reading, and lists the cards
        again = FakeClient()
        _run(conn, NOW + 3600, again, out)
        assert not again.steps_asked() and len(again.outs_asked()) == 1
        assert [c["id"] for c in json.load(open(out))["days"][0]["cards"]] == [TURNER_K, ROE_K, ACME_K]


def test_news_past_the_budget_keeps_the_last_list():
    # a search takes a minute and the budget is 3: no list is made on part of the news. As on a day the feed
    # is down, the last list's live cards stay, no model is asked after it, and the day is "not updated today"
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        _run(conn, NOW, FakeClient(), out)
        day1 = json.load(open(out))["days"][0]
        clock, searched = Clock(), []

        def slow_search(query, after=None, before=None, limit=None):
            clock.t += 60
            searched.append(query)
            return fake_search(query, after, before, limit)

        c = FakeClient()
        s, lines = _timed_run(conn, NOW + DAY, c, out, Budget(3 * 60, clock=clock), slow_search)
        assert len(searched) == 3 and s["news_down"] and s["model_down"] == O.NEWS_LATE, s["model_down"]
        assert s["status"] == "not updated today" and not c.steps_asked() and not c.outs_asked()
        assert any(x.startswith(f"  ! {O.NEWS_LATE}: 3 of ") for x in lines), lines
        d2 = json.load(open(out))["days"][0]
        assert d2["day"] == "2026-11-14" and [x["id"] for x in d2["cards"]] == [x["id"] for x in day1["cards"]]


@two_readings
def test_news_down_keeps_the_last_list():
    # NEWS_DOWN_AFTER searches failing in a row: the feed is given up on, no model is asked after it, the last
    # list's live cards stay (with the headlines they had) and the day is "not updated today"
    old = O.NEWS_DOWN_AFTER
    O.NEWS_DOWN_AFTER = 3                    # the fixture makes fewer than 20 searches
    try:
        conn = store.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "open.json")
            _run(conn, NOW, FakeClient(), out)
            day1 = json.load(open(out))["days"][0]
            calls = []

            class Logged(FakeClient):
                def generate(self, prompt, schema=None):
                    calls.append("model")
                    return super().generate(prompt, schema)

            def blocked(query, after=None, before=None, limit=None):
                calls.append("search")
                raise O.news.NewsError("news search: HTTP 503")

            c = Logged()
            s = _run(conn, NOW + DAY, c, out, blocked)
            assert s["news_down"] and s["model_down"] == O.NEWS_DOWN and s["status"] == "not updated today", s
            assert calls.count("search") == O.NEWS_DOWN_AFTER * O.NEWS_TRIES          # it stopped there
            last = max(i for i, x in enumerate(calls) if x == "search")
            assert "model" not in calls[last:] and not c.steps_asked() and not c.outs_asked()
            d2 = json.load(open(out))["days"][0]
            assert d2["day"] == "2026-11-14" and d2["status"] == "not updated today" and d2["new_today"] == 0
            assert [x["id"] for x in d2["cards"]] == [x["id"] for x in day1["cards"]]
            roe = next(x for x in d2["cards"] if x["id"] == ROE_K)
            assert [h["title"] for h in roe["headlines"]] == ["White House weighs Jane Roe's future, officials say",
                                                             "Jane Roe should go"]           # kept from day 1
            assert roe["headline"]["title"] == "White House weighs Jane Roe's future, officials say"

        # failures that a success interrupts are not the feed being down
        conn = store.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "open.json")

            def roe_blocked(query, after=None, before=None, limit=None):
                if query.startswith("Jane Roe"):
                    raise O.news.NewsError("news search: HTTP 503")
                return fake_search(query, after, before, limit)

            s = _run(conn, NOW, FakeClient(), out, roe_blocked)
            assert not s["news_down"] and s["status"] == "updated" and s["counts"]["news searches failed"] == 2
    finally:
        O.NEWS_DOWN_AFTER = old


# ── the catch-up run (--catch-up, the job's second schedule) ────────────────

LATER = NOW + 6 * 3600                   # the catch-up's schedule, 6 hours after the daily run
NEW_EVENT = event(7, "Zed Corp IPO by...?", [market(71, "Will Zed Corp IPO by December 31?")])


def _no_search(query, after=None, before=None, limit=None):
    raise AssertionError(f"a catch-up searched the news: {query!r}")


def _no_walk():
    raise AssertionError("a catch-up with nothing to read walked the pool")


def _catch_up(conn, now, client, out, cache, walk=lambda: EVENTS):
    with contextlib.redirect_stdout(io.StringIO()):
        return O.catch_up(conn=conn, now=now, client=client, walk=walk, search=_no_search, out_path=out,
                          news_cache_path=cache, sleep=lambda s: None, workers=1)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


@two_readings
def test_a_catch_up_with_nothing_to_read_does_nothing():
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out, cache = os.path.join(tmp, "open.json"), os.path.join(tmp, "news.json")
        # the day's run has not made today's list yet (it started late): nothing is read or rebuilt
        c = FakeClient()
        assert _catch_up(conn, LATER, c, out, cache, walk=_no_walk) is None
        assert c.prompts == [] and not os.path.exists(out) and store.open_days(conn) == []
        # the day's run read everything: nothing to do, the list stays byte for byte (so nothing is deployed)
        _run(conn, NOW, FakeClient(), out)
        before = _read(out)
        assert O.left_unread(store.get_open_day(conn, "2026-11-13")) == 0
        assert _catch_up(conn, LATER, c, out, cache, walk=_no_walk) is None and c.prompts == []
        assert _read(out) == before
    # a day left stories unread, but the catch-up comes the next day, before that day's run: it rebuilds nothing
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out, cache = os.path.join(tmp, "open.json"), os.path.join(tmp, "news.json")
        clock = Clock()
        with contextlib.redirect_stdout(io.StringIO()):
            O.daily(conn=conn, now=NOW, client=SlowClient(clock, step_minutes=20), walk=lambda: EVENTS,
                    search=fake_search, out_path=out, news_cache_path=cache, sleep=lambda s: None, workers=1,
                    budget=Budget(60 * 60, clock=clock))
        day, before = store.get_open_day(conn, "2026-11-13"), _read(out)
        assert O.left_unread(day) == 3
        c = FakeClient()
        assert _catch_up(conn, NOW + DAY, c, out, cache, walk=_no_walk) is None and c.prompts == []
        assert _read(out) == before and store.get_open_day(conn, "2026-11-13") == day
    # a day the news was down for: no search is made again, so there is nothing a catch-up can read; nor does it
    # count what fails the same way again (a refused request or key, no model left) or names (a story named
    # later has no stored search)
    assert O.left_unread({"info": {"model_down": O.NEWS_DOWN, "step_failed_busy": ["x"]}}) == 0
    assert O.left_unread({"info": {"model_down": O.NEWS_LATE}}) == 0
    assert O.left_unread({"status": O.STATUS_STALE, "info": {"model_down": "step reading: the model was busy or "
                                                                           "down", "model_down_busy": True}}) == 1
    assert O.left_unread({"status": O.STATUS_STALE, "info": {"model_down": "readings: the key was refused: 403",
                                                             "model_down_busy": False}}) == 0
    assert O.left_unread({"info": {"step_failed": ["a", "b"], "step_failed_busy": ["b"]}}) == 1
    # a day the step model was busy for (its readings stopped, the list made without them): a catch-up reads it;
    # one whose key was refused fails the same way again
    assert O.left_unread({"info": {"steps_down": O.WAITED_OUT, "steps_down_busy": True}}) == 1
    assert O.left_unread({"info": {"steps_down": "step reading: the key was refused or no model is left today",
                                   "steps_down_busy": False}}) == 0
    assert O.left_unread({"info": {"names_down": "busy", "left_for_next_run": {"names": 4}}}) == 0
    assert O.left_unread(None) == 0


@two_readings
def test_a_catch_up_reads_only_what_the_days_run_left():
    # the day's run ran out of time (as in test_the_budget_stops_new_step_readings): Ruritania's first reading and
    # Roe's and Acme's second were left, so no step moved a story up. Six hours later the catch-up asks only those,
    # with no news search and no new event in the pool, and rebuilds the day's list at its own run time
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out, cache = os.path.join(tmp, "open.json"), os.path.join(tmp, "news.json")
        clock = Clock()
        with contextlib.redirect_stdout(io.StringIO()):
            O.daily(conn=conn, now=NOW, client=SlowClient(clock, step_minutes=20), walk=lambda: EVENTS,
                    search=fake_search, out_path=out, news_cache_path=cache, sleep=lambda s: None, workers=1,
                    budget=Budget(60 * 60, clock=clock))
        before, day = _read(out), store.get_open_day(conn, "2026-11-13")
        assert [(c["id"], c["place"]) for c in json.loads(before)["days"][0]["cards"]] == [
            (TURNER_K, "dated"), (ROE_K, "deadline"), (ACME_K, "deadline")]
        # the day's searches not stored (the cache was not saved or restored): it stops first, before the walk
        os.rename(cache, cache + ".away")
        c = FakeClient()
        assert _catch_up(conn, LATER, c, out, cache, walk=_no_walk) is None and c.prompts == []
        assert _read(out) == before and store.get_open_day(conn, "2026-11-13") == day
        os.rename(cache + ".away", cache)
        assert O.walk_pool(EVENTS + [NEW_EVENT], NOW, store.pool_entries(conn))[1]       # it would enter today
        c = FakeClient()
        s = _catch_up(conn, LATER, c, out, cache, walk=lambda: EVENTS + [NEW_EVENT])
        assert _asked(c.steps_asked()) == [RUR_Q, ACME_Q, ROE_Q, RUR_Q], _asked(c.steps_asked())
        assert s["requests"]["steps 1"] == 1 and s["requests"]["steps 2"] == 3 and "names" not in s["requests"]
        assert "7" not in store.pool_entries(conn)                                     # it enters at the next run
        day = json.loads(_read(out))["days"][0]
        assert day["run_at"] == "2026-11-13T09:00:00Z" and day["status"] == "updated"
        assert [(x["id"], x["place"]) for x in day["cards"]] == [(TURNER_K, "dated"), (ROE_K, "new step"),
                                                                (ACME_K, "new step")] and _read(out) != before
        assert RUR_K not in [p["id"] for p in s["picks"]] and s["out_of_time"] is None
        info = store.get_open_day(conn, "2026-11-13")["info"]
        assert info["left_for_next_run"] == {} and info["step_failed"] == [] and O.left_unread({"info": info}) == 0
        assert [r["run"] for r in store.open_answer_history(conn, RUR_K, O.PROMPT_VERSION)] == [1, 2]   # read now
        # a second catch-up finds nothing left
        again = FakeClient()
        assert _catch_up(conn, LATER + 3600, again, out, cache, walk=_no_walk) is None and again.prompts == []


def test_a_catch_up_that_changes_nothing_leaves_the_list_as_it_was():
    # Ruritania's step reading failed in the day's run (the model busy), and Polymarket changed since (Roe's rules
    # edited, the Acme event gone). A catch-up whose reading finds no step, whose model is still busy, or that
    # finds a listed story's searches not stored keeps the day's list and its stored day as they were: open.json
    # is not sent and nothing is deployed
    drift = json.loads(json.dumps([e for e in EVENTS if e["id"] != "2"]))
    drift[0]["markets"][0]["description"] = "Edited: resolves Yes if Jane Roe leaves the post for any reason."
    for client, cut, read in ((FakeClient(mark=lambda n, t: False), None, True),
                              (FakeClient(fail_steps="Ruritania x Freedonia"), None, False),
                              (FakeClient(), "Jane Roe", False)):
        conn = store.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp:
            out, cache = os.path.join(tmp, "open.json"), os.path.join(tmp, "news.json")
            with contextlib.redirect_stdout(io.StringIO()):
                s = O.daily(conn=conn, now=NOW, client=FakeClient(fail_steps="Ruritania x Freedonia"),
                            walk=lambda: EVENTS, search=fake_search, out_path=out, news_cache_path=cache,
                            sleep=lambda s: None, workers=1)
            assert s["status"] == "updated" and s["step_failed"] == [RUR_K]
            before, day = _read(out), store.get_open_day(conn, "2026-11-13")
            assert ACME_K in [c["id"] for c in day["cards"]] and O.left_unread(day) == 1
            if cut:
                with open(cache) as f:
                    kept = {k: v for k, v in json.load(f).items() if not k.startswith(cut)}
                with open(cache, "w") as f:
                    json.dump(kept, f)
            assert _catch_up(conn, LATER, client, out, cache, walk=lambda: drift) is None or not cut
            assert _read(out) == before and store.get_open_day(conn, "2026-11-13") == day, cut
            assert set(_asked(client.steps_asked())) == (set() if cut else {RUR_Q}) and not client.outs_asked()
            # a reading that found no step is still stored: the next run does not ask it again
            assert bool(store.open_answer_history(conn, RUR_K, O.PROMPT_VERSION)) == read


# ── a gated run: a daily-run step's (watchlist.steps.Gate), which waits for a free model ──

class FakeGate:
    """A stand-in for watchlist.steps.Gate: ready() says whether the model may be asked now, and counts its calls."""

    def __init__(self, free=True, why="the probe found fake-lite busy (HTTP 503 in 0.5 s)"):
        self.free, self.why, self.calls = free, why, 0

    def ready(self, client):
        self.calls += 1
        return self.free


def _raises(fn, exc):
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError(f"{fn} did not raise {exc.__name__}")


def _quiet(fn):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn()


class BusyFirms(MergerNames):
    """MergerNames whose step readings of each firm in `busy` answer 503 (high demand), every try. answered: the
    firms whose step reading it answered, in order (a firm's second reading of its one headline is the same
    prompt as its first, so a firm answered twice in all is its two readings)."""

    def __init__(self, busy=()):
        super().__init__()
        self.busy_firms, self.answered = set(busy), []

    def generate(self, prompt, schema=None):
        if "Market question:" in prompt:
            firm = re.search(r"Market question: (Firm\d+)", prompt).group(1)
            if firm in self.busy_firms:
                self.prompts.append(prompt)
                self.stats["busy"] += 1
                raise ai.GeminiError("fake-gemma: HTTP 503: high demand", status=503, model="fake-gemma")
            got = super().generate(prompt, schema)
            self.answered.append(firm)
            return got
        return super().generate(prompt, schema)


def _merger_run(conn, client, gate=None, now=NOW, n=8):
    """make_run on the merger stories, then the shortlist and the step readings (what open.read does)."""
    def run():
        r = O.make_run(conn, now, client=client, walk=lambda: _merger_events(n), search=merger_news,
                       news_cache_path=None, sleep=lambda s: None, workers=1, gate=gate)
        r.shortlist(None)
        r.read_all_steps()
        return r
    return _quiet(run)


FIRM = {i: O.story_key(f"Firm{i} and Rival{i} merger announced by...?") for i in range(8)}


def test_a_gated_run_gets_the_short_retry_clients():
    # a daily-run step's Run (gated) built with no client: the step model tries a reading twice and the open model
    # a request once, neither waiting after its last try, so a busy model is met in about 31 s and the step waits
    # outside (today's 6 tries with Gemma's 30 s Retry-After took about 180 s, past a claim's reading window); an
    # ungated run keeps today's clients
    def built(gate):
        return _quiet(lambda: O.make_run(store.connect(":memory:"), NOW, walk=lambda: EVENTS, search=fake_search,
                                         news_cache_path=None, sleep=lambda s: None, workers=1, gate=gate,
                                         naming=False, label_cache_only=True))

    def no_network(*a, **k):
        raise AssertionError("a request reached the network in an offline test")
    saved, ai.requests.Session.post = ai.requests.Session.post, no_network
    try:
        gated, plain = built(FakeGate(free=False)), built(None)
    finally:
        ai.requests.Session.post = saved
    for r in (gated, plain):
        assert isinstance(r.client, ai.Client) and isinstance(r.step_client, ai.Client)
        # the step readings: Gemma first, its fallback while it is busy (2026-12-04), spaced for the fallback's
        # 15 a minute
        assert r.client.models == (K.OPEN_MODEL,) and r.step_client.models == (K.STEP_MODEL, K.STEP_FALLBACK_MODEL)
        assert K.STEP_FALLBACK_MODEL not in (K.STEP_MODEL, K.OPEN_MODEL)         # an allowance of its own
        assert r.client.retries == 1 and r.step_client.min_interval == O.STEP_INTERVAL >= ai.MIN_INTERVAL
        assert r.step_client.pass_over_s == O.STEP_PASS_OVER_S and r.client.pass_over_s is None
    assert gated.step_client.retries == O.GATED_STEP_RETRIES == 2
    assert gated.step_client.wait_after_last is False and gated.client.wait_after_last is False
    assert gated.step_busy_tries == O.GATED_STEP_BUSY_TRIES and gated.open_busy_tries == O.GATED_OPEN_BUSY_TRIES
    assert plain.step_client.retries == 6 and plain.step_client.wait_after_last is True
    assert plain.client.wait_after_last is True and plain.step_busy_tries is None and plain.open_busy_tries is None


def test_ask_stops_after_busy_tries():
    # a gated run's ask gives up after busy_tries busy failures, with ModelDown(busy=True): the step then waits
    # outside, never in its own claim; an answer that is not JSON still counts toward tries only
    c, slept = BusyFor(9), []
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=slept.append, busy_tries=1), O.ModelDown)
    assert e.busy and not e.final and len(c.prompts) == 1 and slept == [], (len(c.prompts), slept)
    c, slept = BusyFor(9), []
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=slept.append, busy_tries=2), O.ModelDown)
    assert e.busy and len(c.prompts) == 2 and len(slept) == 1, (len(c.prompts), slept)

    class NotJson(FakeClient):
        def generate(self, prompt, schema=None):
            self.prompts.append(prompt)
            return "Sorry, no JSON today.", "fake-lite", {}
    c = NotJson()
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=lambda s: None, tries=3, busy_tries=1), O.ModelDown)
    assert len(c.prompts) == 3 and not e.busy and not e.final          # asked again up to tries; not busy

    class Refused(FakeClient):
        def generate(self, prompt, schema=None):
            self.prompts.append(prompt)
            raise ai.GeminiError("fake-lite: HTTP 401: API key not valid", status=401, model="fake-lite")
    c = Refused()
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=lambda s: None, busy_tries=1), O.ModelDown)
    assert e.final and not e.busy and len(c.prompts) == 1

    # busy, then not JSON: the last failure decides busy
    class BusyThenNotJson(FakeClient):
        def generate(self, prompt, schema=None):
            self.prompts.append(prompt)
            if len(self.prompts) == 1:
                raise ai.GeminiError("fake-lite: HTTP 503: busy", status=503, model="fake-lite")
            return "not JSON", "fake-lite", {}
    c = BusyThenNotJson()
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=lambda s: None, tries=2, busy_tries=2), O.ModelDown)
    assert not e.busy and len(c.prompts) == 2
    # with no busy_tries (an ungated run) every try is made, as today, and the ModelDown says it was busy
    c = BusyFor(9)
    e = _raises(lambda: O.ask(c, O.OUT_PROMPT, None, sleep=lambda s: None), O.ModelDown)
    assert e.busy and not e.final and len(c.prompts) == O.MODEL_TRIES


def test_a_gated_run_leaves_a_busy_story_and_stops_after_three_in_a_row():
    # eight stories read one at a time, Firm0 first: Firm1 is busy (left, not failed), Firm2 is read (the busy
    # streak starts again), then Firm3, Firm4 and Firm5 are busy: three in a row, so the run waits, and Firm6 and
    # Firm7 are not asked; no second reading is asked either. Nothing is failed and the model is not called down
    conn = store.connect(":memory:")
    c, gate = BusyFirms({"Firm1", "Firm3", "Firm4", "Firm5"}), FakeGate()
    r = _merger_run(conn, c, gate)
    busy = {FIRM[i] for i in (1, 3, 4, 5)}
    assert r.busy_left == busy and r.left["steps 1"] == busy | {FIRM[6], FIRM[7]}, (r.busy_left, r.left)
    assert not r.step_failed and not r.step_failed_busy and r.down is None and not r.down_busy
    assert r.wait.startswith("step reading: fake-gemma: HTTP 503") and "(3 busy failures in a row)" in r.wait, r.wait
    asked = [re.search(r"Market question: (Firm\d+)", p).group(1) for p in c.steps_asked()]
    assert asked == [f"Firm{i}" for i in range(6)], asked                 # nothing asked after the third
    assert gate.calls == 2           # asked before the names and before the step readings (Gate probes once a claim)
    for i in (0, 2):
        assert [x["run"] for x in store.open_answer_history(conn, FIRM[i], O.PROMPT_VERSION)] == [1], i
    for i in (1, 3, 4, 5, 6, 7):
        assert store.open_answer_history(conn, FIRM[i], O.PROMPT_VERSION) == [], i
    st = r.step_stats
    assert st["reading 1: stories left for the next run (the model was busy)"] == 6
    assert st["reading 1: stories read"] == 2
    assert not any("not read" in k for k in st), st
    # ungated, the same answers fail those stories, and three in a row call the step model down: its readings stop
    # (the list is made without them), the stories not asked left for a catch-up (the model was busy)
    conn = store.connect(":memory:")
    c = BusyFirms({"Firm1", "Firm3", "Firm4", "Firm5"})
    r = _merger_run(conn, c)
    assert r.wait is None and not r.busy_left and r.down is None and r.steps_down and r.steps_down_busy
    assert {FIRM[6], FIRM[7]} <= r.left["steps 1"], r.left
    assert r.step_failed == {FIRM[i] for i in (1, 3, 4, 5)} == r.step_failed_busy


def test_a_gated_run_asks_nothing_while_the_probe_says_busy():
    # the check says busy: no step reading, no "already out" reading and no naming request is sent; every job is
    # left under its reading, and the run waits for the reason the check gave, from one check
    conn = store.connect(":memory:")
    _quiet(lambda: O.make_run(conn, NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search,
                              news_cache_path=None, sleep=lambda s: None, workers=1))    # names and labels stored
    c, gate = FakeClient(), FakeGate(free=False)
    r = _quiet(lambda: O.make_run(conn, NOW, client=c, walk=lambda: EVENTS, search=fake_search, news_cache_path=None,
                                  sleep=lambda s: None, workers=1, gate=gate))
    assert c.prompts == [] and gate.calls == 0                            # nothing to name: no check yet
    picks, held, readings = _quiet(lambda: r.build(None))
    assert c.prompts == [] and r.wait == gate.why and gate.calls == 1, c.prompts[:1]
    assert r.left["steps 1"] == {ROE_K, ACME_K, RUR_K} and r.busy_left == set(), r.left
    assert r.step_stats["reading 1: stories left for the next run (the model was busy)"] == 3
    assert not r.step_failed and r.down is None
    jobs = r.reading_jobs([ROE_K, ACME_K, TURNER_K], readings, 1)
    assert len(jobs) == 3
    r.read(jobs)
    assert c.prompts == [] and r.left["already out"] == {ROE_K, ACME_K, TURNER_K} and gate.calls == 1
    # "already out" first, on a run of its own: one check, nothing asked, every job left
    c, gate = FakeClient(), FakeGate(free=False)
    r2 = _quiet(lambda: O.make_run(conn, NOW, client=c, walk=lambda: EVENTS, search=fake_search,
                                   news_cache_path=None, sleep=lambda s: None, workers=1, gate=gate))
    r2.read(jobs)
    assert c.prompts == [] and r2.left["already out"] == {ROE_K, ACME_K, TURNER_K} and r2.wait == gate.why
    assert gate.calls == 1
    # naming first, on a fresh store: nothing asked, every unnamed story left; then the step and "already out"
    # readings of the same run ask nothing either, with no second check
    c, gate = FakeClient(), FakeGate(free=False)
    r3 = O.Run(store.connect(":memory:"), NOW, client=c, walk=lambda: EVENTS, search=fake_search,
               sleep=lambda s: None, gate=gate)
    r3.build_pool()
    r3.build_stories()
    _quiet(r3.name_stories)
    assert c.prompts == [] and r3.left["names"] == set(r3.stories) and len(r3.stories) == 4, r3.left
    assert r3.wait == gate.why and r3.names_down is None and r3.named == 0
    r3.read_steps([{"key": k, "sha": "x", "given": [], "run": 1} for k in r3.stories])
    r3.read([{"key": k, "sha": "x", "given": [], "run": 1} for k in r3.stories])
    assert c.prompts == [] and r3.left["steps 1"] == r3.left["already out"] == set(r3.stories)
    assert gate.calls == 1


def test_a_gated_run_with_nothing_to_ask_never_probes():
    # a day already read: a gated re-run has nothing to name, no new headline to read and every "already out"
    # check made, so it never checks the model (no work, no look), and a cap that leaves nothing neither
    conn = store.connect(":memory:")
    _run(conn, NOW, FakeClient(), None)
    c, gate = FakeClient(), FakeGate(free=False)
    r = _quiet(lambda: O.make_run(conn, NOW + 600, client=c, walk=lambda: EVENTS, search=fake_search,
                                  news_cache_path=None, sleep=lambda s: None, workers=1, gate=gate))
    _quiet(lambda: r.build(None))
    assert gate.calls == 0 and c.prompts == [] and r.wait is None, c.prompts[:1]
    r.read_steps([])
    r.read([])
    assert gate.calls == 0
    # the day's cap leaves no "already out" reading: nothing is asked, so nothing is checked
    c, gate = FakeClient(), FakeGate(free=False)
    r = _quiet(lambda: O.make_run(store.connect(":memory:"), NOW, client=c, walk=lambda: EVENTS, search=fake_search,
                                  news_cache_path=None, sleep=lambda s: None, workers=1, gate=gate, out_left=0,
                                  naming=False, label_cache_only=True))
    r.stories = {k: dict(s, names=s["names"] or {"subject": "x"}) for k, s in r.stories.items()}
    r.read([{"key": k, "sha": "x", "given": [], "run": 1} for k in r.stories])
    assert gate.calls == 0 and c.prompts == [] and r.left["already out"] == set(r.stories)


def test_gated_readings_after_a_wait_ask_only_what_is_missing():
    # run A stores Firm0's and Firm1's readings, then meets three busy answers in a row and waits; run B, the
    # model free again, asks only what A did not answer (no reading answered twice), and the day's list equals one
    # made without a wait
    from collections import Counter
    conn = store.connect(":memory:")
    a = BusyFirms({"Firm2", "Firm3", "Firm4"})
    ra = _merger_run(conn, a, FakeGate())
    assert ra.wait and ra.busy_left == {FIRM[i] for i in (2, 3, 4)} and a.answered == ["Firm0", "Firm1"], a.answered
    b = BusyFirms()
    rb = _merger_run(conn, b, FakeGate())
    assert rb.wait is None and not rb.busy_left and not rb.left.get("steps 1"), rb.left
    assert b.answered[:6] == [f"Firm{i}" for i in range(2, 8)], b.answered      # A's first readings not asked again
    final = MergerNames()
    s = _quiet(lambda: O.daily(conn=conn, now=NOW, client=final, walk=lambda: _merger_events(8), search=merger_news,
                               out_path=None, news_cache_path=None, sleep=lambda x: None, workers=1))
    assert not final.steps_asked(), final.steps_asked()[:1]                # every reading was made by A or B
    # every reading made once in all: one first reading a firm, a second for the five that would take the places,
    # as in a run with no wait (test_the_second_reading_is_only_for_the_places)
    once = MergerNames()
    fresh = _quiet(lambda: O.daily(conn=store.connect(":memory:"), now=NOW, client=once,
                                   walk=lambda: _merger_events(8), search=merger_news, out_path=None,
                                   news_cache_path=None, sleep=lambda x: None, workers=1))
    each = Counter(re.search(r"Market question: (Firm\d+)", p).group(1) for p in once.steps_asked())
    assert Counter(a.answered + b.answered) == each, (Counter(a.answered + b.answered), each)
    for i in range(8):
        runs = [r["run"] for r in store.open_answer_history(conn, FIRM[i], O.PROMPT_VERSION)]
        assert runs == ([1, 2] if i < 5 else [1]), (i, runs)
    assert s["status"] == fresh["status"] == "updated"
    assert [(p["id"], p["place"]) for p in s["picks"]] == [(p["id"], p["place"]) for p in fresh["picks"]], \
        (s["picks"], fresh["picks"])
    assert [p["id"] for p in s["picks"]] == [FIRM[0], FIRM[1], FIRM[2]]


def test_names_and_already_out_wait_when_gated():
    # a busy model (503 every try) with a gate: naming leaves the stories and waits, "already out" leaves its
    # stories and waits; neither calls the model down. Ungated, the same gives today's names_down and down
    c, gate = FakeClient(down=True), FakeGate()
    r = O.Run(store.connect(":memory:"), NOW, client=c, walk=lambda: EVENTS, search=fake_search, sleep=lambda s: None,
              gate=gate)
    r.build_pool()
    r.build_stories()
    _quiet(r.name_stories)
    assert r.wait and r.wait.startswith("names: fake-lite: HTTP 503") and r.names_down is None, r.wait
    assert r.left["names"] == set(r.stories) and len(c.prompts) == O.GATED_OPEN_BUSY_TRIES
    ungated = O.Run(store.connect(":memory:"), NOW, client=FakeClient(down=True), walk=lambda: EVENTS,
                    search=fake_search, sleep=lambda s: None)
    ungated.build_pool()
    ungated.build_stories()
    _quiet(ungated.name_stories)
    assert ungated.wait is None and ungated.names_down and not ungated.left.get("names")
    # "already out": a named store, then a busy model
    conn = store.connect(":memory:")
    _quiet(lambda: O.make_run(conn, NOW, client=FakeClient(), walk=lambda: EVENTS, search=fake_search,
                              news_cache_path=None, sleep=lambda s: None, workers=1))
    for gated in (True, False):
        c = FakeClient(down=True)
        r = _quiet(lambda: O.make_run(conn, NOW, client=c, walk=lambda: EVENTS, search=fake_search,
                                      news_cache_path=None, sleep=lambda s: None, workers=1,
                                      gate=FakeGate() if gated else None))
        readings = {k: r.history(k) for k, s in r.stories.items() if s["names"]}
        jobs = r.reading_jobs([ROE_K, ACME_K, TURNER_K], readings, 1)
        _quiet(lambda: r.read(jobs))
        if gated:
            assert r.wait.startswith("readings: fake-lite: HTTP 503") and r.down is None and not r.down_busy
            assert r.left["already out"] == {ROE_K, ACME_K, TURNER_K} and len(c.prompts) == O.GATED_OPEN_BUSY_TRIES
        else:
            assert r.wait is None and r.down.startswith("readings: ") and r.down_busy
            assert not r.left.get("already out") and len(c.prompts) == O.MODEL_TRIES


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
