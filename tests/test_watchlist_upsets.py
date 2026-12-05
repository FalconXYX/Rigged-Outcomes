#!/usr/bin/env python3
"""
Offline tests for the closed list (watchlist.upsets): no network.

    python3 tests/test_watchlist_upsets.py

Covers each Polymarket event checked once (the shortest-dated market that
happened; else one that settled more than a day early; else "nothing
happened", left out whole, open card or not, deadline words or not), public
counts and charts, mention markets, nature, the election keyword, the pool's
word rules (live votes and pageants, front lines, live trivia, a jury's
sports award kept, and a decision about a team or a person under a sports
tag: a punishment, a firing, a transfer, in the words such markets use, never
a game, a stat, a standing or a season's outcome, and still a price or
weather market when it is one), the AI labels (an official statistic or count left out
unless it is a company's own list), markets settled by the same news, the
lists: one a Toronto day, holding the markets that closed on it (the 6 days
before only fold an event's losing outcomes under its winner), never padded
with "not a case", at most 3, one card a story, ranked by verdict, who holds
the answer and the newest close; the 3-hour wait before a check, so the 04:00
run checks all of the day before (a market closed at 23:00 shows on that
day's list), a list made again while it has markets still to check (not
checked, waiting, or a check that found no report) or once a later walk
finds more markets on its day than it counted (a market one walk missed),
lists of other rules made again under these, a settled-late market left out, the main page's 7
cases kept by every rule; that every closed market is counted once, checked
or under one reason. And the approved
factual changes (2026-11-13): embargoed releases dropped before any model
call, a company's year-end list and a scripted speech's words checked, the
"On the open list from" link to the open list, --since, the site's watchlist
(--watched), the lists a run makes again (markets not checked, a list never
made), and what a count keeps of earlier lists: a pick whose market could not
be checked again stays as it was, a market sent to the main page keeps its
place, and no pick is carried into the list of another day.
One card a story by the open list's filings too, a bare role ("the board")
or the President joining no two stories; an event closed across a midnight
is one candidate, its winner's, on the winner's day's list, while two
outcomes that happened on two days are both checked; live trivia is a person joining a leader or a trip, never
a country joining an accord or a bloc. A market closed on or after the day
its question names ended on its deadline, not early, and a pick whose market
the rules now leave out is not kept (one not checked or watched is).
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from watchlist import kinds, store, upsets as up  # noqa: E402
from watchlist.common import DAY, to_epoch  # noqa: E402


def _bin(mid, question, winner, end=None, closed=None, vol=200_000, eid=None):
    prices = '["1", "0"]' if winner == "Yes" else '["0", "1"]'
    m = {"id": mid, "conditionId": mid, "question": question, "outcomes": '["Yes", "No"]', "outcomePrices": prices,
         "umaResolutionStatus": "resolved", "volumeNum": vol, "endDate": end, "closedTime": closed}
    if eid:
        m["events"] = [{"id": eid, "slug": f"ev-{eid}", "title": question}]
    return m


# The "Next CEO of NVIDIA?" event of Nov 23: its only Yes is the negated "no new CEO" market, every market settled
# two years early, the day Huang was reinstated.
NVIDIA = [_bin("nv0", "Will there be no new be CEO of NVIDIA by December 31, 2028?", "Yes", "2029-01-01T04:59:00Z",
               "2026-11-23 21:20:37+00", 8_401_425, "1353337"),
          _bin("nv1", "Will Tim Cook be the next CEO of NVIDIA?", "No", "2029-01-01T04:59:00Z",
               "2026-11-23 18:17:19+00", 717_405, "1353337"),
          _bin("nv2", "Will Michael Kagan be the next CEO of NVIDIA?", "No", "2029-01-01T04:59:00Z",
               "2026-11-23 18:17:19+00", 55_630, "1353337"),
          _bin("nv3", "Will Nikesh Arora be the next CEO of NVIDIA?", "No", "2029-01-01T04:59:00Z",
               "2026-11-23 18:17:19+00", 138_808, "1353337")]
MUSK = _bin("mk", "Will Elon Musk join Trump at APEC in China?", "No", "2026-12-01T04:59:00Z", "2026-11-21 16:42:59+00",
            96_717, "1360134")
GTA = _bin("gt", "GTA 6 launch postponed again?", "No", "2026-11-20T04:59:00Z", "2026-11-19 07:15:21+00", 1_500_668,
           "74872")
LUTNICK = _bin("lu", "Howard Lutnick out as Secretary of Commerce by November 13?", "No", "2026-11-14T04:59:00Z",
               "2026-11-14 12:08:10+00", 10_279, "326604")
REHEARING = _bin("sc", "SCOTUS grants Trump Birthright Citizenship Rehearing by December 31?", "No",
                 "2027-01-01T04:59:00Z", "2026-11-15 19:31:36+00", 23_459, "700930")


def test_ladder_choice():
    def mk(mid, end, winner, vol=200_000):
        return _bin(mid, None, winner, end, vol=vol)
    a, b, c = mk("a", "2026-11-30T00:00:00Z", "Yes"), mk("b", "2026-11-15T00:00:00Z", "Yes"), mk("c", "2026-11-08T00:00:00Z", "No")
    kept, folded, how = up.ladder_choice([a, b, c])
    assert [m["id"] for m in kept] == ["b"] and {m["id"] for m in folded} == {"a", "c"} and how == "happened"
    kept, folded, how = up.ladder_choice([c])                     # nothing happened: the event is left out whole
    assert kept == [] and [m["id"] for m in folded] == ["c"] and how == "nothing"
    # "continues through": the event happened when it resolved No
    d, e = mk("d", "2026-11-08T00:00:00Z", "No"), mk("e", "2026-11-30T00:00:00Z", "No")
    for m, q in ((d, "US x Iran ceasefire continues through November 8?"), (e, "US x Iran ceasefire continues through November 30?")):
        m["question"] = q
    kept, folded, how = up.ladder_choice([e, d])
    assert [m["id"] for m in kept] == ["d"] and [m["id"] for m in folded] == ["e"] and how == "happened"
    # no market happened, but the event settled two years early: the most traded of those, the rest under it
    kept, folded, how = up.ladder_choice(NVIDIA)
    assert [m["id"] for m in kept] == ["nv0"] and len(folded) == 3 and how == "early"
    assert up.ladder_choice([REHEARING])[2] == "early"            # the court denied it 46 days before the deadline
    # settled after its own deadline, or under a day before it, or bound to an event that was over: nothing
    for m in (LUTNICK, GTA, MUSK):
        assert up.ladder_choice([m])[2] == "nothing", m["question"]
    # a named answer is an answer
    named = dict(mk("n", "2026-11-30T00:00:00Z", "No"), outcomes='["Trump", "Harris"]', outcomePrices='["1", "0"]')
    assert up.happened(named) and up.ladder_choice([named])[2] == "happened"


def test_nothing_happened_with_or_without_deadline_words():
    assert up.nothing_happened("NATO x Russia military clash by August 31, 2026?", "No")
    assert up.nothing_happened("US x Iran effective ceasefire continues through November 8, 2026?", "Yes")
    assert up.nothing_happened("Plague pandemic in 2026?", "No")
    assert not up.nothing_happened("Putin meets with Iranian officials by August 31?", "Yes")          # it happened
    assert up.nothing_happened("Will GPT Astra 6.1+ be released between November 2 and November 8, 2026?", "No")
    assert up.nothing_happened("Will there be no next Google Gemini Pro model release by November 1, 2026?", "Yes")
    assert not up.nothing_happened("Will there be no next Google Gemini Pro model release by November 1, 2026?", "No")
    assert not up.nothing_happened("US x Iran effective ceasefire continues through November 8, 2026?", "No")  # it broke
    # no deadline words: the "did not happen" side is still nothing happened
    for q in ("Will Elon Musk join Trump at APEC in China?", "GTA 6 launch postponed again?",
              "Will the chopsticks catch SpaceX Starship Flight Test 14 Starship?"):
        assert up.nothing_happened(q, "No"), q
    # ... unless the market settled more than a day before its own end date
    assert not up.nothing_happened(REHEARING["question"], "No", REHEARING)
    assert not up.nothing_happened(NVIDIA[0]["question"], "Yes", NVIDIA[0])
    assert up.nothing_happened(MUSK["question"], "No", MUSK)          # "at APEC": settled once APEC was over
    assert not up.nothing_happened("Who wins?", "Trump")              # a named answer
    # an end date days after the day the question names is only time to resolve it: closed on or after that day,
    # the deadline passed and nothing happened (an early close keeps counting as early)
    snow = _bin("sn", "Will it snow in Detroit by November 15?", "No", "2026-11-19T04:59:00Z", "2026-11-16 14:00:00+00")
    assert not up.settled_early(snow) and up.nothing_happened(snow["question"], "No", snow)
    assert up.ladder_choice([snow])[2] == "nothing"
    assert up.settled_early(dict(snow, closedTime="2026-11-12 14:00:00+00"))         # three days before the 15th
    before = dict(snow, question="Will it snow in Detroit before November 16?")
    assert up.deadline_day(before["question"], to_epoch(before["endDate"])) == "2026-11-15" and not up.settled_early(before)
    assert up.deadline_day("Will Acme ship by December 31?", to_epoch("2027-01-01T04:59:00Z")) == "2026-12-31"
    assert up.deadline_day("GTA 6 launch postponed again?", to_epoch("2026-11-20T04:59:00Z")) is None
    # a deadline bound to an event, a trip's or a summit's end among them: such a market settles once it is over
    for q in ("Will Trump and Xi kiss by the end of the APEC trip?", "Will Xi visit by end of his state visit?",
              "Will they meet during the summit?", "Will Musk join Trump at APEC?", "Will Trump and Xi hug at APEC?"):
        assert up.EVENT_DEADLINE.search(q), q
    for q in ("Will Trump pardon anyone?", "X by Dec 31?", "X in 2026?"):
        assert not up.EVENT_DEADLINE.search(q), q


def test_public_counts():
    assert up.PUBLIC_COUNT.search("Will Elon Musk post 160-179 tweets from August 25 to September 1, 2026?")
    assert up.PUBLIC_COUNT.search("Will MrBeast's next video get at least 100 million views on week 1?")
    for q in ('Will "Wildwood" 2nd Weekend Box Office be between 7m and 9m?',
              'Will "Housewife - Tate McRae" be the #1 US song this week?',
              'Will "Choosin\' Texas - Ella Langley" be the Billboard Hot 100 #1 song this week?',
              "Will OpenRouter process between 185T and 195T tokens the week of October 26?",
              "Will there be at least 5000 measles cases in the U.S. in 2026?",
              "Will there be between 0 and 5 average daily transits of the Strait of Hormuz on October 31?",
              "Will Kai Cenat finish his GTA marathon by November 11, 7:59 AM ET?"):
        assert up.PUBLIC_COUNT.search(q), q
    for q in ("Will Trump post about Iran?", "Trump renames AI by September 30?", "Will 1win launch a token by October 31, 2026?",
              "Will Susie Wiles leave the Trump administration before 2027?"):
        assert not up.PUBLIC_COUNT.search(q), q
    assert up.MENTION.search('Will Trump say "Bibi" this week?') and not up.MENTION.search("Will Trump say he will run?")
    assert up.NATURE.search("Will there be between 35 and 59 tornadoes in the US in October 2026?")


def test_election_keyword():
    assert up.ELECTION.search("Will the Democrats win the Ohio Senate race in 2026?")
    assert up.ELECTION.search("Taipei Mayor Election Winner")
    assert not up.ELECTION.search("US strikes Iran by February 28, 2026?")
    assert not up.ELECTION.search("Maduro out by January 31, 2026?")


def test_same_news():
    assert up.names("Will Susie Wiles leave the Trump administration before 2027?") == {"susie wiles"}
    assert up.names("US x Iran effective ceasefire continues through November 8, 2026?") == set()
    ms = [{"conditionId": "a", "question": "Gemini Carbon released by November 10, 2026?"},
          {"conditionId": "b", "question": "Will Susie Wiles leave the Trump administration before 2027?"},
          {"conditionId": "c", "question": "Will Gemini Carbon be released on November 10, 2026?"},
          {"conditionId": "d", "question": "Susie Wiles out as White House Chief of Staff by December 31?"}]
    kept, folded = up.fold_same_news(ms)
    assert [m["conditionId"] for m in kept] == ["a", "b"]
    assert {k: [m["question"] for m in v] for k, v in folded.items()} == {
        "a": ["Will Gemini Carbon be released on November 10, 2026?"],
        "b": ["Susie Wiles out as White House Chief of Staff by December 31?"]}
    # one close day's news: over a week, a shared name is often two stories
    rejoin = {"conditionId": "r", "question": "Will Jensen Huang rejoin NVIDIA by November 30, 2026?",
              "closedTime": "2026-11-23T16:00:00Z"}
    post = {"conditionId": "p", "question": "Will Jensen Huang post again on X by November 30?",
            "closedTime": "2026-11-17T16:00:00Z"}
    assert up.fold_same_news([rejoin, post]) == ([rejoin, post], {})
    same_day = dict(post, closedTime="2026-11-23T18:00:00Z")
    assert up.fold_same_news([rejoin, same_day]) == ([rejoin], {"r": [same_day]})


def _on(m):
    """A market's Toronto close day."""
    return up.local_day(to_epoch(m["closedTime"]))


def test_an_event_closed_across_a_midnight_is_one_candidate_the_winners():
    # one event: the winner's market (Yes) closed at 23:50 on Nov 20 in Toronto, a loser's (No, settled early) at
    # 00:20 on Nov 21. A list that holds Nov 20 (upsets.list_window) has the winner, the loser counted under it when it
    # holds Nov 21 too; a list that holds Nov 21 and not Nov 20 reads Nov 20 among the days before its own
    # (upsets.scan_from), so the loser is counted under the winner there and never stands in for it as a candidate
    def bond(cid, q, winner, closed):
        return _market(cid, q, "Next James Bond actor?", "bond", winner=winner, closed=closed,
                       end="2027-06-30T00:00:00Z", vol=80_000)
    ms = [bond("win", "Will Pattinson be the next James Bond?", "Yes", "2026-11-21T04:50:00Z"),
          bond("lose", "Will Mescal be the next James Bond?", "No", "2026-11-21T05:20:00Z")]
    assert [_on(m) for m in ms] == ["2026-11-20", "2026-11-21"]
    asked = []

    def checks(ms_, conn, client=None, **kw):
        asked.extend(m["conditionId"] for m in ms_)
        return _checks({"win": "potential case", "lose": "potential case"})(ms_, conn)
    for day in ("2026-11-20", "2026-11-21"):
        own = up.list_window(day)
        holds = "2026-11-20" in own                                   # the winner's day
        asked.clear()
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
            d = up.run_day(day, ms, store.connect(":memory:"))
        assert asked == (["win"] if holds else []) and d["candidates"] == int(holds), (day, asked, d["dropped"])
        assert d["dropped"] == ({up.SAME_EVENT: 1} if "2026-11-21" in own else {}), (day, d["dropped"])
        assert [(p["question"], p["winner"]) for p in d["picks"]] == \
            ([("Will Pattinson be the next James Bond?", "Yes")] if holds else []), day
        assert d["closed_markets"] == sum(_on(m) in own for m in ms) == d["checked"] + sum(d["dropped"].values())
    # the songs of the GTA VI radio (2026-11-19 to 24): the ones on it settled Yes on Nov 19, one that missed it No on
    # Nov 21; a list of Nov 21 reads the 6 days before its own, so the No is the same event, never a case of its own
    songs = [_market("s1", 'Will "Mo Bamba" be on the radio in GTA VI at launch?', "Songs on GTA VI Radio at Launch?",
                     "gta", closed="2026-11-20T00:31:00Z", end="2026-12-04T04:59:00Z"),
             _market("s2", 'Will "Rockstar" be on the radio in GTA VI at launch?', "Songs on GTA VI Radio at Launch?",
                     "gta", winner="No", closed="2026-11-21T05:46:00Z", end="2026-12-04T04:59:00Z")]
    assert [_on(m) for m in songs] == ["2026-11-19", "2026-11-21"]
    for day in ("2026-11-21", "2026-11-19"):
        own = up.list_window(day)
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {},
                    judge__check_markets=_checks({"s1": "potential case", "s2": "potential case"})):
            d = up.run_day(day, songs, store.connect(":memory:"))
        holds = "2026-11-19" in own
        assert [p["condition_id"] for p in d["picks"]] == (["s1"] if holds else []) and d["candidates"] == int(holds)
        assert d["dropped"] == ({up.SAME_EVENT: 1} if "2026-11-21" in own else {}), (day, d)
        assert d["closed_markets"] == sum(_on(m) in own for m in songs)
    # two of an event's outcomes that happened on two days are two pieces of news: each is checked on the lists that
    # hold its day, and on a list that holds only the later day the one of the day before is neither a candidate nor
    # counted
    title = "Who will launch a Muse-like personal agent before 2027?"
    agents = [_market(cid, f"Will {who} launch a Muse-like personal agent before 2027?", title, "muse", closed=closed,
                      end="2027-01-01T00:00:00Z") for cid, who, closed in (("anth", "Anthropic", "2026-11-13T20:00:00Z"),
                                                                            ("perp", "Perplexity", "2026-11-15T20:00:00Z"))]
    for day in ("2026-11-15", "2026-11-13"):
        mine = [m for m in agents if _on(m) in up.list_window(day)]
        asked.clear()
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {},
                    judge__check_markets=lambda ms_, conn, client=None, **kw: (
                        asked.extend(m["conditionId"] for m in ms_) or _checks({"anth": "potential case",
                                                                                "perp": "potential case"})(ms_, conn))):
            d = up.run_day(day, agents, store.connect(":memory:"))
        assert sorted(asked) == sorted(m["conditionId"] for m in mine) and d["candidates"] == len(mine), (day, d)
        assert not d["dropped"] and d["closed_markets"] == len(mine), (day, d)
        # one card a story (both are the event's): the newest close
        assert [p["condition_id"] for p in d["picks"]] == [max(mine, key=lambda m: to_epoch(m["closedTime"]))["id"]]
    # an outcome of it that did not happen, on a day neither did, is counted under the first
    nope = _market("nope", "Will OpenAI launch a Muse-like personal agent before 2027?", title, "muse", winner="No",
                   closed="2026-11-16T20:00:00Z", end="2027-01-01T00:00:00Z")
    kept, folded, how = up.ladder_choice(agents + [nope])
    assert [m["conditionId"] for m in kept] == ["anth", "perp"] and how == "happened"
    assert {m["conditionId"]: [f["conditionId"] for f in under] for m, under in up.counted_under(kept, folded)} == \
        {"anth": ["nope"], "perp": []}


# Markets the closed list's padding showed (2026-11-12 to 11-25) that play out in public or on camera, and the
# kinds that stay: the main page's 7 cases, a jury's award, a planned show's moves, a raid on a person.
LEFT_OUT = (
    "Will Maura Higgins win Dancing With the Stars: Season 35?", "Will Puerto Rico win Miss Universe 2026?",
    "Will Philippines win Eurovision Asia 2026?", "Will Trump's approval rating hit 36% in 2026?",
    'Will "Ebenezer" score at least 50 on the Rotten Tomatoes Tomatometer?',
    "Will Gemini Hydrogen debut with an HLE-Diamond score of 50% or higher?",
    "Will Russia capture all of Bilytske by November 30?", "Will Russia capture Bilytske by November 30, 2026?",
    "Will the RSF capture El Fasher by December 31?",
    "Will the Xi and Takaichi handshake last 10–15 seconds during the summit?", "Will Trump and Xi hug at APEC?",
    "Will Elon Musk join Trump at APEC in China?", "Will Ludwig finish GTA VI by November 25?",
    "Will America's Got Talent season 21 be won by a singer?",
    # left to the AI label before: a poll, a market's own odds, a currency pair, a division title
    "Will Keisha Lance Bottoms run 3 to 6 points behind Jon Ossoff?",
    "Democratic 2028 presidential odds 66-68% on November 20?", "Will USD/BRL hit 6 (High) in 2026?",
    "Will Miami Dolphins win the 2026 AFC East",
)
STAYS = (
    "US strikes Iran by February 28, 2026?", "Maduro out by January 31, 2026?", "Kristi Noem out by March 31?",
    "OpenAI browser in 2025?", "Supreme Court rules in favor of Trump's tariffs?",
    'Will "Tití Me Preguntó" be played first at the Super Bowl halftime show?',
    "Will Michael B. Jordan win Best Actor at the 98th Academy Awards?",
    "Will Bad Bunny kiss a dancer during the Super Bowl halftime show?", "Will the US capture Maduro?",
    "Robert Pattinson announced as next James Bond?", "Will Iran target Oman by November 30, 2026?",
    "Will Philippines win the Eurovision jury vote?", "Will Shai Gilgeous-Alexander win the 2025-26 NBA MVP?",
)


def test_the_pool_leaves_out_what_plays_out_in_public():
    for q in LEFT_OUT:
        assert up.closed_reason(q, q), q
    for q in STAYS:
        assert up.closed_reason(q, q) is None, (q, up.closed_reason(q, q))
    assert up.closed_reason("Will Russia capture all of Bilytske by November 30?") in (
        "ground taken in a war (it builds up in public)", "builds up in public")
    assert up.closed_reason("Will Trump and Xi hug at APEC?") == up.TRIVIA_REASON
    # who joins a leader somewhere, or joins the trip itself, is live trivia; a government joining an accord or a bloc
    # at a visit or a summit is its decision, and a company named Hugging Face is no hug
    for q in ("Will Jensen Huang accompany Trump to China?", "Who will join Trump on his Asia trip?",
              "Will Musk join Trump's delegation to China?", "Will Trump hug Xi?"):
        assert up.closed_reason(q, q) == up.TRIVIA_REASON, q
    for q in ("Will Saudi Arabia join the Abraham Accords during Trump's visit?",
              "Will Ukraine join NATO before the Hague summit?", "Will Indonesia join BRICS at the Rio summit?",
              "Will Syria join the Abraham Accords by the end of the trip?", "Will Hugging Face be acquired by December 31?",
              "Will Jensen Huang join Trump's cabinet?"):
        assert up.closed_reason(q, q) is None, (q, up.closed_reason(q, q))
    assert up.closed_reason("Will Puerto Rico win Miss Universe 2026?") == "a pageant or a show judged or voted on live"
    # the open pool's live votes and its other left-out reasons apply to the closed list too
    assert up.closed_reason("Will Maura Higgins win Dancing With the Stars: Season 35?") == "settled by a live public vote"
    assert up.OPEN_LEFT_OUT >= {"settled by a live public vote", "builds up in public", "public speech or joke market",
                                "public count or ranking", "price or valuation", "nature or disease"}


def test_a_jurys_sports_award_is_kept_a_game_is_not():
    def tagged(cid, q, tag="sports"):
        m = _market(cid, q, q, f"e-{cid}")
        m["tags"] = [{"slug": tag}]
        return m
    awards = [tagged("a1", "Will Pete Crow-Armstrong win the 2026 National League MVP Award?"),
              tagged("a2", "Will Tarik Skubal win the 2026 AL Cy Young Award?"),
              tagged("a3", "Will Lamine Yamal win the 2026 Ballon d'Or?"),
              tagged("a4", "Will Fernando Mendoza win the 2026 Heisman Trophy?"),
              tagged("a5", "Will Pragmata win Game of the Year at the 2026 Game Awards?", "games"),
              tagged("a6", "Will David Brekalo win MLS Defender of the Year?")]
    games = [tagged("g1", "Will Patrick Mahomes win Super Bowl MVP?"), tagged("g2", "Will the Lakers win on 2026-11-20?")]
    kept, dropped = up.word_rules(awards + games, None)
    assert [m["id"] for m in kept] == [m["id"] for m in awards] and dropped == {"game or sport": 2}
    # a jury's award the AI labels a game is kept too; a game is not
    labels = {m["id"]: {"type": "game_sport"} for m in awards + games}
    cands, dropped = up.after_labels(awards + games, labels, None, {})
    assert {m["id"] for m, _, _ in cands} == {m["id"] for m in awards} and dropped["game or sport"] == 2


def test_a_decision_about_a_team_or_a_person_is_kept_a_game_is_not():
    # a ruling or a personnel decision under a sports tag is the closed list's kind of case (2026-11-30;
    # "Manchester City punishment announced by November 20?" was left out as a game): a punishment, a sanction, a ban
    # or a suspension; a coach or manager fired or hired; a player traded, transferred or signed. A game, a prop, a
    # score, a stat, a standing, a fan vote or a season's outcome stays out, and so does a game's own market
    def tagged(cid, q, title=None, tag="sports"):
        m = _market(cid, q, title or q, f"e-{cid}")
        m["tags"] = [{"slug": tag}]
        return m
    decisions = [
        tagged("mc", "Manchester City punishment announced by November 20?", "Manchester City punishment announced by...?"),
        tagged("pd", "Will Everton receive a points deduction in 2026-27?"),
        tagged("bn", "Will Paul Pogba be banned for doping by December 31?"),
        tagged("su", "Will the NFL suspend Deshaun Watson by December 31?"),
        tagged("fd", "Will Ruben Amorim be fired as Manchester United manager by December 31?"),
        tagged("ou", "Ange Postecoglou out as Tottenham manager by December 31?"),
        tagged("nx", "Will Xabi Alonso be the next Manchester United manager?", "Next Manchester United manager?"),
        tagged("tr", "Will Kevin Durant be traded by February 6?"),
        tagged("sg", "Will Juan Soto sign with the Mets?"),
        tagged("dt", "Will Deft play for Nongshim RedForce in 2027?", "LoL Offseason: Deft Next Team", "esports"),
        # the same decisions in other words: a ban on someone or a ban as a noun, a governing body's vote, a verb
        # before a name, a passive firing, coaches in the plural, a move to or from a club
        tagged("fb", "Will FIFA ban Russia from the 2026 World Cup?"),
        tagged("db", "Will Jannik Sinner receive a doping ban?"),
        tagged("uv", "Will UEFA vote to suspend Israel?"),
        tagged("gf", "Will the Giants fire Brian Daboll in 2026?"),
        tagged("bf", "Will Brian Daboll be fired?", "NFL head coaches fired in 2026?"),
        tagged("hb", "Will the Commanders hire Bill Belichick?"),
        tagged("sk", "Will Ange Postecoglou be sacked by December 31?"),
        tagged("jl", "Will Kylian Mbappe join Liverpool?"),
        tagged("lv", "Will Mohamed Salah leave Liverpool in January?"),
        # a time span or a contract's name is no game's
        tagged("fh", "Will Ange Postecoglou be sacked in the first half of the season?"),
        tagged("qo", "Will Juan Soto sign the qualifying offer?"),
        tagged("pc", "Will Ryan Mason be promoted to head coach?"),
    ]
    games = [
        tagged("g1", "Will Arsenal win on 2026-11-08?"), tagged("g2", "Chargers vs. Ravens"),
        tagged("g3", "Will Patrick Mahomes be sacked 3+ times against the Ravens?"),
        tagged("g4", "Will the match be suspended for weather?", "Arsenal vs. Chelsea"),
        tagged("g4b", "Will play be suspended at Wimbledon on July 3?"),
        tagged("g5", "Will Man City win the Premier League despite a points deduction?"),
        tagged("g6", "Will LeBron James be named an All-Star starter?"),
        tagged("g7", "Will Türkiye be relegated from Nations League A in 2026-27?"),
        tagged("g8", "Will fans vote Caitlin Clark into the All-Star game?"),
        tagged("g9", "Will Chicago Fire FC win the 2026 MLS Cup?"),
        tagged("g10", "Will Derrick Henry score 2+ touchdowns?"),
        # a standing or a season's outcome that names a decision is still a standing
        tagged("s1", "Will Everton be relegated after a points deduction?"),
        tagged("s2", "Will Man City finish in the top 4 despite a points deduction?"),
        tagged("s3", "Will Everton finish 17th or lower after the points deduction?"),
        tagged("s4", "Will Chelsea qualify for the Champions League after their UEFA sanction?"),
        tagged("s5", "Will the Bengals make the playoffs after Burrow's suspension?"),
        tagged("s6", "Will Juventus be champions after the sanctions?"),
        tagged("s7", "Will the new Manchester United manager finish top 4?"),
        tagged("s8", "Will Burnley be promoted despite the points deduction?"),
        # a verb before a number or in a game, a draft's ban, a club of a stat
        tagged("v1", "Will Stephen Curry fire 10 threes?"), tagged("v2", "Will Jokic join the 50-40-90 club?"),
        tagged("v3", "Will Yone be banned in Game 1?", "LoL Worlds Final: Draft", "esports"),
        tagged("v4", "Will LeBron James leave Game 3 injured?"),
        tagged("v5", "Will the ATP suspend play for extreme heat in Melbourne?"),
    ]
    in_game = tagged("gid", "Will Paul Pogba be banned for doping by December 31?")
    in_game["events"][0]["gameId"] = 12345                     # a game's own market: never
    prop = dict(tagged("smt", "Will Juan Soto sign with the Mets?"), sportsMarketType="props")
    # an excused game still goes through the price and weather rules, as it would with no sports tag
    price = tagged("pr", "Will Mbappe transfer to Real Madrid for above $200m?")
    weather = tagged("we", "Will the Bills be fined over the snowfall at Highmark Stadium?")
    assert up.past_the_game(price)[0] == "price" and up.past_the_game(weather)[0] == "weather"
    assert up.past_the_game(decisions[0]) is None
    kept, dropped = up.word_rules(decisions + games + [in_game, prop, price, weather], None)
    assert [m["id"] for m in kept] == [m["id"] for m in decisions], [m["question"] for m in kept]
    assert dropped == {"game or sport": len(games) + 2, "price market": 1, "weather": 1}, dropped
    # by words alone (the open pool's games: "premier league", "nba", "world cup") such a decision is not a game
    # either
    assert up.closed_reason("Will the Premier League deduct points from Chelsea by June 30?") is None
    assert up.closed_reason("Will the NBA suspend Ja Morant by December 31?") is None
    assert up.closed_reason("Will FIFA ban Israel from the 2026 World Cup?") is None
    assert up.closed_reason("Will the Premier League be won by Arsenal?") == "game or sport"
    assert up.closed_reason("Will Arsenal finish in the top 4 of the Premier League despite a points deduction?") == \
        "game or sport"
    # past the word rules it is an event like any other: a punishment announced is a candidate; the real Manchester
    # City market resolved No (none announced by November 20), so nothing happened and it is left out
    labels = lambda kept, conn=None, **k: {m["id"]: {"type": "court_regulator"} for m in kept}     # noqa: E731
    with _Patch(ai__label_markets=labels):
        cands, dropped = up.candidates([decisions[0]], None)
        assert [m["id"] for m, _, _ in cands] == ["mc"] and not dropped
        no = dict(decisions[0], outcomePrices='["0", "1"]', endDate="2026-11-21T04:59:00Z",
                  closedTime="2026-11-21 07:01:25+00")
        cands, dropped = up.candidates([no], None)
    assert cands == [] and dropped == {up.NOTHING: 1}


def test_official_statistics_and_counts_are_left_out_unless_a_companys_own_list():
    count = _market("c", "Will the Acme index top 500 in December?", "Acme index", "ec")
    wrapped = _market("w", "Will Taylor Swift be Spotify Wrapped's top artist of 2026?", "Spotify Wrapped 2026", "ew")
    labels = {"c": {"type": "data_release"}, "w": {"type": "data_release"}}
    cands, dropped = up.after_labels([count, wrapped], labels, None, {})
    assert [m["id"] for m, _, _ in cands] == ["w"] and dropped == {"official statistic, count or ranking": 1}


def test_choose_never_pads():
    def p(v, s="unknown", sig="unknown", **kw):
        return dict({"verdict": v, "surprise": s, "public_signals": sig}, **kw)
    picks = [p("not a case", "no"), p("weak", "yes"), p("potential case", "somewhat"), p("potential case", "yes", "none"),
             p("not a case", "yes")]
    shown = up.choose(picks)
    assert [(x["verdict"], x["surprise"]) for x in shown] == [("potential case", "yes"), ("potential case", "somewhat"),
                                                              ("weak", "yes")]
    # a short list is not topped up: never a "not a case" card, never padding to 3
    shown = up.choose([p("not a case", "no"), p("weak"), p("not a case", "yes")])
    assert [x["verdict"] for x in shown] == ["weak"]
    assert up.choose([p("not a case")]) == [] and up.choose([]) == []
    assert len(up.choose([p("potential case")] * 7)) == 3                 # 3 a list, never more
    # who holds the answer ranks after the surprise and the public signs: a few people (1), a formal process or
    # unknown (2), nobody (3)
    shown = up.choose([p("potential case", group=3), p("potential case"), p("potential case", group=1)], per_day=9)
    assert [x.get("group") for x in shown] == [1, None, 3]
    # the strength of the case before its age (2026-11-29: newest first let the Thanksgiving turkeys' names, an
    # expected and signalled outcome, push out Pattinson as Bond, GPT Sol and the Trump pardon from earlier in the
    # window): the bigger surprise, then the fewer public signs, then the group, and only then the newest close
    old = p("potential case", "yes", "none", group=1, closed="2026-11-16T22:57:00+00:00")
    new = p("potential case", "no", "clear", group=1, closed="2026-11-23T16:59:00+00:00")
    assert up.choose([new, old]) == [old, new]
    # an unknown surprise goes after "no"; an unknown public sign between some and clear
    order = [p("potential case", s, "none", closed="2026-11-20T12:00:00+00:00") for s in ("yes", "somewhat", "no",
                                                                                          "unknown")]
    assert up.choose(list(reversed(order)), per_day=9) == order
    order = [p("potential case", "yes", sig, closed="2026-11-20T12:00:00+00:00") for sig in ("none", "some", "unknown",
                                                                                             "clear")]
    assert up.choose(list(reversed(order)), per_day=9) == order
    # the group after the signs: a formal process with no signs before a few people with clear ones
    a = p("potential case", "yes", "none", group=2)
    b = p("potential case", "yes", "clear", group=1)
    assert up.choose([b, a]) == [a, b]
    # the newest close last of all
    older = p("potential case", "yes", "none", group=1, closed="2026-11-18T12:00:00+00:00")
    newer = p("potential case", "yes", "none", group=1, closed="2026-11-20T12:00:00+00:00")
    assert up.choose([older, newer]) == [newer, older]
    assert up.choose([p("weak", "yes", "none", group=1), p("potential case", "unknown", "clear", group=3)])[0][
        "verdict"] == "potential case"


def test_choose_three_sent_and_watched_first():
    # 3 a list, never more: a market sent to the main page first, then a watched one, whatever their verdict, then
    # the verdicts' order; a short list is not topped up
    def p(cid, v, s="unknown", sig="unknown", **kw):
        return dict({"condition_id": cid, "verdict": v, "surprise": s, "public_signals": sig}, **kw)
    picks = [p("a", "potential case", "yes", "none"), p("b", "potential case", "somewhat"), p("c", "weak", "yes"),
             p("w", "not a case", "no", watched=True), p("s", "not a case", "no"),
             p("o", "not a case", "yes", on_open_list_from="2026-11-09")]
    assert [x["condition_id"] for x in up.choose(picks, requested=frozenset({"s"}))] == ["s", "w", "a"]
    assert [x["condition_id"] for x in up.choose(picks)] == ["w", "a", "b"]       # no extra place for an open card
    more = picks + [p(f"x{i}", "potential case", "yes", "none") for i in range(9)]
    assert len(up.choose(more, requested=frozenset({"a", "b", "c", "s"}))) == 3
    assert up.choose([p("n", "not a case")]) == []
    assert [x["condition_id"] for x in up.choose([p("n", "not a case")], requested=frozenset({"n"}))] == ["n"]


def _pk(cid, q, slug=None, v="potential case", closed="2026-11-23T16:00:00+00:00", **kw):
    return dict({"condition_id": cid, "question": q, "event_title": q, "url": f"https://polymarket.com/event/{slug or cid}",
                 "slug": f"m-{cid}", "verdict": v, "surprise": "yes", "public_signals": "none", "closed": closed}, **kw)


def test_one_card_per_story():
    # the padded days' repeats: Huang x3 (Nov 23), Astra x2 (Nov 17), Bilytske x2 (Nov 22)
    huang = [_pk("h1", "Will Trump call for Jensen Huang's return as NVIDIA CEO by November 30?", v="weak"),
             _pk("h2", "Will NVIDIA's next CEO be an internal candidate?"),
             _pk("h3", "Will Jensen Huang rejoin NVIDIA by November 30, 2026?")]
    astra = [_pk("a1", "Next Astra Model (6.1+) released by November 30, 2026?"),
             _pk("a2", "Will GPT Astra 6.1+ be released between November 16 and November 22, 2026?")]
    town = [_pk("b1", "Will Russia capture all of Bilytske by November 30?"),
            _pk("b2", "Will Russia capture Bilytske by November 30, 2026?")]
    bond = [_pk("o1", "Robert Pattinson announced as next James Bond?", v="weak")]
    shown = up.choose(huang + astra + town + bond, per_day=10)
    assert [p["condition_id"] for p in shown] == ["h2", "a1", "b1", "o1"], [p["condition_id"] for p in shown]
    assert [p["condition_id"] for p in up.choose(huang + astra + town + bond)] == ["h2", "a1", "b1"]
    # the main page's cases name different things: none folds into another
    featured = [_pk(f"f{i}", q) for i, q in enumerate(STAYS[:7])]
    assert len(up.choose(featured, per_day=10)) == 7
    # the same Polymarket event, whatever the words
    assert len(up.choose([_pk("e1", "Will it happen?", slug="ev"), _pk("e2", "Will that happen?", slug="ev")])) == 1
    # a country hosts many stories: a week's strikes by Iran are one card, a meeting in China and sanctions on China
    # are two
    strikes = [_pk("i1", "Will Iran target Oman by November 30, 2026?", kind="planned_strike_or_op"),
               _pk("i2", "Will Iran target Kuwait by November 30, 2026?", kind="planned_strike_or_op")]
    assert [p["condition_id"] for p in up.choose(strikes)] == ["i1"]
    china = [_pk("c1", "Will Trump and Putin meet next in China?", kind="meeting_or_visit"),
             _pk("c2", "US imposes new sanctions on China by November 30, 2026?", kind="us_executive")]
    assert len(up.choose(china)) == 2
    # a market sent to the main page is never folded out, and takes its story's place
    got = up.choose(huang, requested=frozenset({"h1"}))
    assert [p["condition_id"] for p in got] == ["h1"]
    assert {p["condition_id"] for p in up.choose(huang, requested=frozenset({"h1", "h3"}))} == {"h1", "h3"}
    assert up.proper_nouns("Will NVIDIA's next CEO be an internal candidate?") == {"nvidia"}
    assert "trump" not in up.proper_nouns("Will Trump pardon anyone?")
    assert up.proper_nouns("Who wins at the Oscars?") == {"oscars", "oscar"} and up.proper_nouns("Oscar winner") == set()
    assert up.proper_nouns("Shipping targeted in Hormuz on October 4?") == {"hormuz"}     # a first word is no name


def test_one_card_per_story_by_the_open_lists_story_and_decider_keys():
    conn = store.connect(":memory:")
    # two events of one story the words do not join: filed by the open list with the same decider
    store.save_filing(conn, "e1", "company_exec", {"subject": "the chief executive", "decider": "Nvidia's board"},
                      "rule", story="nvidia leadership")
    store.save_filing(conn, "e2", "company_exec_pick", {"subject": "Nvidia", "decider": "Nvidia's directors"}, "rule")
    a = _market("x1", "Will the chief executive step down by Dec 31?", "Chief executive out?", "e1")
    b = _market("x2", "Will the board name a successor by Dec 31?", "Successor named?", "e2")
    ka, kb = up.market_keys(a, [], conn), up.market_keys(b, [], conn)
    assert "story:nvidia leadership" in ka and "w:nvidia" in ka & kb
    picks = [_pk("x1", a["question"], slug="ev-e1"), _pk("x2", b["question"], slug="ev-e2")]
    keys = {p["condition_id"]: up.story_keys(p, conn, k) for p, k in zip(picks, (ka, kb))}
    assert len(up.choose(picks, keys=keys)) == 1 and len(up.choose(picks)) == 2
    # the open list's hand-checked merges (kinds.STORY_MERGES)
    m1, m2 = _market("y1", "Q one?", "T one?", "1367877"), _market("y2", "Q two?", "T two?", "1353337")
    assert up.market_keys(m1) & up.market_keys(m2) == {"story:next nvidia ceo"}


def test_a_bare_role_or_the_president_joins_no_two_stories():
    # the open list's filings give a closed market its decider's keys; a bare role (the kind's usual one when the
    # market's words name nobody) is no one in particular, so the subject counts instead, as for the open list's
    # caps; and the President or the US, who decide much of what closes in a week, join none
    conn = store.connect(":memory:")
    cases = [("cook", "Will Tim Cook step down as Apple CEO by December 31?", "company_exec",
              {"subject": "Tim Cook", "decider": "the board"}),
             ("jassy", "Will Andy Jassy step down as Amazon CEO by December 31?", "company_exec",
              {"subject": "Andy Jassy", "decider": "the board"}),
             ("kwon", "Will Do Kwon be released by December 31?", "pardon_or_release",
              {"subject": "Do Kwon", "decider": "the authorities"}),
             ("yashin", "Will Ilya Yashin be freed by December 31?", "pardon_or_release",
              {"subject": "Ilya Yashin", "decider": "the authorities"}),
             ("alpha", "Will a judge block the Alpha merger by December 31?", "court_ruling",
              {"subject": "Alpha", "decider": "the court"}),
             ("beta", "Will a court rule against Beta's tariffs by December 31?", "court_ruling",
              {"subject": "Beta", "decider": "the court"}),
             ("pardon", "Will Trump pardon Changpeng Zhao by December 31?", "pardon_or_release",
              {"subject": "Changpeng Zhao", "decider": "the President"}),
             ("fire", "Will Trump fire Jerome Powell by December 31?", "us_official",
              {"subject": "Jerome Powell", "decider": "Donald Trump"}),
             ("tariff", "Will the US impose tariffs on Brazil by December 31?", "us_executive",
              {"subject": "the US", "decider": "the US"})]
    ms, picks = [], []
    for cid, q, kind, names_ in cases:
        store.save_filing(conn, f"e-{cid}", kind, names_, "model:test", story=cid)
        ms.append(_market(cid, q, q, f"e-{cid}", closed="2026-11-23T20:00:00Z", end="2026-12-31T00:00:00Z"))
        picks.append(_pk(cid, q, slug=f"ev-e-{cid}", kind=kind))
    keys = {p["condition_id"]: up.story_keys(p, conn, up.market_keys(m, [], conn, p["kind"])) for m, p in zip(ms, picks)}
    assert not {k for v in keys.values() for k in v if k.endswith(("board", "authorities", "court", "trump", ":us"))}
    assert "w:cook" in keys["cook"] and "w:jassy" in keys["jassy"] and "w:kwon" in keys["kwon"], keys
    assert len(up.choose(picks, per_day=len(picks), keys=keys, conn=conn)) == len(picks)
    # a named decider still joins two markets of one story (Nvidia's board above); a country's name only with the kind
    store.save_filing(conn, "e-strike", "planned_strike_or_op", {"subject": "Iran", "decider": "Iran's leadership"},
                      "model:test")
    m = _market("strike", "Will Iran target Kuwait by November 30?", "Iran strikes?", "e-strike")
    assert up.market_keys(m, [], conn, "planned_strike_or_op") >= {"w:iran|planned_strike_or_op"}


def _market(cid, question, title, eid, winner="Yes", vol=50_000, closed="2026-11-12T20:00:00Z",
            end="2026-11-12T00:00:00Z"):
    prices = '["1", "0"]' if winner == "Yes" else '["0", "1"]'
    return {"id": cid, "conditionId": cid, "question": question, "slug": f"m-{cid}", "endDate": end,
            "closedTime": closed, "outcomes": '["Yes", "No"]', "outcomePrices": prices,
            "umaResolutionStatus": "resolved", "volumeNum": vol, "events": [{"id": eid, "slug": f"ev-{eid}", "title": title}]}


DAY12 = "2026-11-12"          # the Toronto day of _market's close (15:00 EST)


class _Patch:
    """Swap module attributes for a test and put them back."""
    def __init__(self, **swaps):
        self.swaps = swaps

    def __enter__(self):
        self.saved = {k: getattr(*self._at(k)) for k in self.swaps}
        for k, v in self.swaps.items():
            setattr(*self._at(k), v)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            setattr(*self._at(k), v)

    @staticmethod
    def _at(key):
        mod, name = key.split("__")
        return {"ai": up.ai, "judge": up.judge, "up": up}[mod], name


EMBARGOED = [("Will monthly inflation increase by 0.4% in October?", "October Inflation US - Monthly"),
             ("Bank of Mexico decreases interest rates by 25 bps after November 2026 meeting?",
              "Bank of Mexico Decision in November?"),
             ("McDonald's (MCD) Q3 global comparable sales growth 1% to 2%?",
              "McDonald's (MCD) Q3 global comparable sales growth?"),
             ("Will Anthropic raise less than $65B in its IPO?", "Anthropic IPO")]
CHECKED = [("Will Taylor Swift be Spotify Wrapped's top artist of 2026?", "Spotify Wrapped 2026"),
           ("Will Charlie Kirk be a top 5 most searched person on Google in 2026?", "Google Year in Search 2026"),
           ('Will Trump say "tariff" during the State of the Union?', "State of the Union mentions"),
           ("Jensen Huang announced resignation or removal by November 12, 2026?", "Jensen Huang out as Nvidia CEO?")]


def test_a_pick_publishes_only_https_links():
    # closed.json publishes each headline the check read with its link as it is (the page opens it): only an
    # https:// one is kept (the security review of 2026-12-04); the headline stays, its link ""
    m = _market("0xpk", "Will Acme buy Globex?", "Acme Globex", "e-pk")
    check = {"verdict": "weak", "what_happened": "Acme bought Globex.", "public_at": "", "surprise": "unknown",
             "who_knew_first": "Acme's board", "public_signals": "unknown", "reason": "",
             "headlines": [{"title": "Acme buys Globex", "source": "AP", "published": "2026-11-12T18:00:00Z",
                            "url": "https://news.google.com/rss/articles/a"},
                           {"title": "Acme and Globex", "source": "Blog", "published": "2026-11-12T19:00:00Z",
                            "url": "javascript:alert(1)"}]}
    p = up.pick(m, None, [], check)
    assert [(h["title"], h["url"]) for h in p["headlines"]] == [("Acme buys Globex", "https://news.google.com/rss/articles/a"),
                                                              ("Acme and Globex", "")], p["headlines"]
    assert p["url"] == "https://polymarket.com/event/ev-e-pk" and check["headlines"][1]["url"] == "javascript:alert(1)"


def test_embargoed_releases_dropped_before_any_model_call():
    ms = [_market(f"x{i}", q, t, f"e{i}") for i, (q, t) in enumerate(EMBARGOED + CHECKED)]
    ms.append(_market("m", 'Will Trump say "Bibi" this week?', "What will Trump say this week?", "em"))
    ms.append(_market("v", "Will MrBeast's next video get at least 100 million views on week 1?", "MrBeast views", "ev"))
    asked = []
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: (asked.extend(m["question"] for m in kept) or {})):
        cands, dropped = up.candidates(ms, conn=None)
    assert dropped[kinds.EMBARGO_REASON] == len(EMBARGOED)                  # the reason the page lists, as given
    assert not set(asked) & {q for q, _ in EMBARGOED}                       # no model call for them, not even a label
    # a company's own year-end list and a scripted speech's words are checked now; unscripted mentions and
    # public counts still are not
    assert [m["question"] for m, _, _ in cands] == [q for q, _ in CHECKED]
    assert dropped["words said in public (mention market)"] == 1
    assert dropped["counted or charted in public (views, box office, charts, ...)"] == 1
    assert sum(dropped.values()) == len(EMBARGOED) + 2


def _ladder(prefix, eid, title, n=3):
    """A date ladder of n markets in one event, all resolved Yes (the shortest-dated is the real event)."""
    out = []
    for i in range(n):
        m = _market(f"{prefix}{i}", f"{title} by November {10 + i}, 2026?", f"{title} by...?", eid)
        m["endDate"] = f"2026-11-{10 + i}T00:00:00Z"
        out.append(m)
    return out


def test_dropped_ladder_takes_its_later_dates_along():
    # a date ladder whose kept market a label drops: its later dates are counted under the same reason, not lost
    for label, reason in (("election_vote", "election or vote"), ("game_sport", "game or sport")):
        ladder = _ladder("l", "el", "Project Lumen chosen")
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {m["id"]: {"type": label} for m in kept}):
            cands, dropped = up.candidates(ladder, conn=None)
        assert cands == [] and dict(dropped) == {reason: 3}, (label, dropped)


def test_each_event_is_checked_once():
    conn = store.connect(":memory:")
    # Lutnick had been on an "Open now" card: it no longer escapes "nothing happened" (it did not happen)
    store.save_open_day(conn, "2026-11-10", "updated", "2026-11-10T04:00:00Z",
                        [{"id": "lutnick-out", "place": "new step", "label": "new", "listed_since": "2026-11-10",
                          "event_ids": ["326604"], "slugs": ["ev-326604"]}])
    listed_yes = _market("ly", "Will Acme hold a vote by November 12?", "Acme vote", "e-ly")
    store.save_open_day(conn, "2026-11-11", "updated", "2026-11-11T04:00:00Z",
                        [{"id": "acme", "place": "new step", "label": "new", "listed_since": "2026-11-11",
                          "event_ids": ["e-ly"], "slugs": ["ev-e-ly"]}])
    labels = {"ly": {"type": "election_vote"}}
    markets = NVIDIA + [LUTNICK, MUSK, GTA, REHEARING, listed_yes]
    cands, dropped = up.after_labels(markets, labels, conn, {})
    got = {m["id"]: [f["id"] for f in folded] for m, _, folded in cands}
    # one NVIDIA candidate, the "no new CEO" market that settled the event early, the 3 others counted under it
    assert got == {"nv0": ["nv1", "nv2", "nv3"], "sc": [], "ly": []}, got
    assert dropped == {up.NOTHING: 3, up.SAME_EVENT: 3}, dropped
    # the open card still lets an election-labelled market that happened be checked
    assert "ly" in got


def test_every_closed_market_is_counted_once():
    # the page reads "N markets closed ... M were left after taking out the kinds below": every closed market is
    # either checked or under one reason, over the whole window
    kept_ladder = _ladder("k", "ek", "Project Vela launched")
    vote_ladder = _ladder("v", "ev", "Project Lumen chosen")
    embargoed = _market("x", *EMBARGOED[0], "ex")
    unchecked = _market("u", "Will Project Orion ship by November 12, 2026?", "Project Orion ships", "eu", vol=40_000)
    quiet = _market("q", "Will Project Lyra ship by November 12, 2026?", "Project Lyra ships", "eq", winner="No")
    ms = kept_ladder + vote_ladder + [embargoed, unchecked, quiet]
    labels = {m["id"]: {"type": "election_vote" if m in vote_ladder else "other"} for m in ms}

    def checks(cands, conn, client=None):            # the unchecked market's news or judgement failed
        return {m["conditionId"]: {"verdict": "weak", "what_happened": "", "surprise": "yes", "who_knew_first": "the board",
                                   "public_signals": "none", "reason": ""} for m in cands if m is not unchecked}
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {m["id"]: labels[m["id"]] for m in kept},
                judge__check_markets=checks):
        d = up.run_day(DAY12, ms, store.connect(":memory:"))
    assert d["closed_markets"] == len(ms) == d["checked"] + sum(d["dropped"].values())
    assert d["dropped"] == {"election or vote": 3, up.SAME_EVENT: 2, kinds.EMBARGO_REASON: 1, up.UNCHECKED: 1,
                            up.NOTHING: 1}, d["dropped"]
    assert d["candidates"] == 2 and d["checked"] == 1


def _checks(verdicts):
    """A judge.check_markets stand-in: {condition id: check} for the ids in verdicts."""
    def run(ms, conn, client=None, **kw):
        return {m["conditionId"]: {"verdict": verdicts[m["conditionId"]], "what_happened": "", "surprise": "yes",
                                   "who_knew_first": "the board", "public_signals": "none", "reason": "",
                                   "public_at": ""} for m in ms if m["conditionId"] in verdicts}
    return run


def _found(verdicts, at="2026-11-18T12:00:00Z"):
    """_checks whose first report was found (a headline at `at`): checks the judge makes once only."""
    def run(ms, conn, client=None, **kw):
        return {cid: dict(c, public_at=at, headlines=[{"title": "It happened", "source": "AP", "published": at}])
                for cid, c in _checks(verdicts)(ms, conn).items()}
    return run


def test_a_list_holds_the_markets_that_closed_on_its_day():
    # list Nov 18: the markets that closed on its days in Toronto (upsets.list_window: Nov 18 itself while
    # WINDOW_DAYS is 1), from 00:00 on its first day to 23:59 on Nov 18 (05:00 UTC to 04:59 UTC the next day); the day
    # after is another list's. Its counts are its own days'
    day = "2026-11-18"
    closes = {"before": "2026-11-18T04:59:00Z",       # 23:59 on Nov 17 in Toronto
              "first": "2026-11-18T05:00:00Z",        # 00:00 on Nov 18
              "noon": "2026-11-18T17:00:00Z",
              "last": "2026-11-19T04:59:00Z",         # 23:59 on Nov 18
              "after": "2026-11-19T05:00:00Z",        # 00:00 on Nov 19
              "week": "2026-11-12T20:00:00Z"}         # in the old 7-day window
    ms = [_market(cid, f"Will Project{i} Zeta{i} launch by December 31?", f"Project{i} Zeta{i} launch", f"e{i}",
                  closed=c, end="2026-12-31T00:00:00Z") for i, (cid, c) in enumerate(closes.items())]
    own = up.list_window(day)
    assert own == up.days_from(up.window_from(day), day) and len(own) == up.WINDOW_DAYS and own[-1] == day
    mine = [m for m in ms if _on(m) in own]
    assert {"first", "noon", "last"} <= {m["id"] for m in mine} and "after" not in {m["id"] for m in mine}
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {},
                judge__check_markets=_checks({m["conditionId"]: "weak" for m in ms})):
        d = up.run_day(day, ms, store.connect(":memory:"))
    assert d["day"] == day and d["window_days"] == up.WINDOW_DAYS and d["window_from"] == up.window_from(day) == own[0]
    assert d["closed_markets"] == d["candidates"] == d["checked"] == len(mine)
    newest = sorted(mine, key=lambda m: -to_epoch(m["closedTime"]))
    assert [p["condition_id"] for p in d["picks"]] == [m["id"] for m in newest][:3] == ["last", "noon", "first"]
    assert {up.local_day(to_epoch(p["closed"])) for p in d["picks"]} <= set(own)
    assert d["closed_markets"] == d["checked"] + sum(d["dropped"].values())
    # the count reads the LOOK_BACK_DAYS before its own days too (an event's losing outcomes, window_candidates), the
    # daily run's scan, and the list records how many markets closed on each day it read (grown)
    read = up.window_of(day)
    assert read == up.days_from(up.scan_from(day), day) and len(read) == up.LOOK_BACK_DAYS + up.WINDOW_DAYS
    assert up.scan_from(day) == up.day_shift(up.window_from(day), -up.LOOK_BACK_DAYS) and read[-len(own):] == own
    assert d["closed_by_day"] == {x: sum(_on(m) == x for m in ms) for x in own}
    assert d["look_back"] == {x: sum(_on(m) == x for m in ms) for x in read if x not in own}
    assert sum(d["closed_by_day"].values()) == d["closed_markets"]
    assert {**d["look_back"], **d["closed_by_day"]}["2026-11-12"] == 1


def test_the_0400_run_checks_every_market_of_the_day_before():
    # the 04:00 run of Nov 19 makes Nov 18's list: a market that closed at 23:00 or 23:59 is due, 5 and 4 hours on
    now = to_epoch("2026-11-19T09:00:00Z")                   # 04:00 on Nov 19 in Toronto
    late = _market("l", "Will Project Late Alpha ship by December 31?", "Late", "el", closed="2026-11-19T04:00:00Z",
                   end="2026-12-31T00:00:00Z")                # 23:00 on Nov 18
    last = _market("z", "Will Project Last Omega ship by December 31?", "Last", "ez", closed="2026-11-19T04:59:59Z",
                   end="2026-12-31T00:00:00Z")                # 23:59:59 on Nov 18
    noon = _market("n", "Will Project Noon Beta ship by December 31?", "Noon", "en", closed="2026-11-18T17:00:00Z",
                   end="2026-12-31T00:00:00Z")
    asked = []

    def checks(ms, conn, client=None, **kw):
        asked.extend(m["conditionId"] for m in ms)
        return _found({"l": "potential case", "z": "weak", "n": "weak"})(ms, conn)
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
        d = up.run_day("2026-11-18", [late, last, noon], store.connect(":memory:"), now=now)
    assert sorted(asked) == ["l", "n", "z"] and not d["dropped"] and d["checked"] == 3 and up.to_check(d) == 0
    assert d["picks"][0]["condition_id"] == "l"              # the 23:00 market on its day's list, the newest
    assert up.list_days(None, now) == ["2026-11-18"]         # the page's newest list from this run to midnight
    # on the night the clocks go forward (Mar 8, 2026) 04:00 EDT is 3 hours after midnight: still due
    spring = to_epoch("2026-03-08T08:00:00Z")                # 04:00 EDT
    assert up.due({"closedTime": "2026-03-08T04:59:59Z"}, spring)        # 23:59:59 EST on Mar 7
    assert up.list_days(None, spring) == ["2026-03-07"]
    # ... and on the night they go back (Nov 1, 2026), 5 hours
    fall = to_epoch("2026-11-01T09:00:00Z")                  # 04:00 EST
    assert up.due({"closedTime": "2026-11-01T03:59:59Z"}, fall) and up.list_days(None, fall) == ["2026-10-31"]
    # a count made under 3 hours after a close (the CLI at 02:30) leaves that market waiting; the list says so, and
    # the next run makes it again and checks it
    early = to_epoch("2026-11-19T07:30:00Z")                 # 02:30 on Nov 19
    asked.clear()
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
        d = up.run_day("2026-11-18", [late, last, noon], store.connect(":memory:"), now=early)
    assert sorted(asked) == ["l", "n"] and d["dropped"] == {up.WAITING: 1} and d["closed_markets"] == d["checked"] + 1
    assert up.to_check(d) == 1 and not up.due(last, early) and up.due(last, early + 3600)
    d["counted_at"] = "2026-11-19T02:30:00-05:00"
    assert up.list_days({"days": [d]}, to_epoch("2026-11-20T09:00:00Z")) == ["2026-11-18", "2026-11-19"]
    assert up.due(late, None)                                # no count time: every market is due


def test_a_check_that_found_no_report_makes_its_list_again():
    # the judge searches and judges a check that found no report once more, at the next run (judge.needs_check): the
    # next run makes its list again, so the new check reaches the list; once made again, the list is left as it is
    m = _market("q", "Will Project Quiet Gamma ship by December 31?", "Quiet", "eq", closed="2026-11-19T04:00:00Z",
                end="2026-12-31T00:00:00Z")                  # 23:00 on Nov 18
    first = {"verdict": "potential case", "what_happened": "No report of a release was found.", "public_at": "",
             "surprise": "unknown", "who_knew_first": "the team", "public_signals": "unknown", "reason": "",
             "headlines": [], "tries": 1}
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}):
        d = up.run_day("2026-11-18", [m], store.connect(":memory:"), checks={"q": up.judge.settle(first)},
                       now=to_epoch("2026-11-19T09:00:00Z"))
    assert d["rechecks"] == 1 and up.to_check(d) == 1 and d["picks"][0]["verdict"] == "weak"     # judge.settle
    d["counted_at"] = "2026-11-19T04:00:00-05:00"
    assert up.list_days({"days": [d]}, to_epoch("2026-11-20T09:00:00Z")) == ["2026-11-18", "2026-11-19"]
    found = dict(first, what_happened="It shipped.", public_at="2026-11-19T02:10:00Z", tries=2,
                 headlines=[{"title": "Quiet Gamma ships", "source": "AP", "published": "2026-11-19T02:10:00Z"}])
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}):
        d = up.run_day("2026-11-18", [m], store.connect(":memory:"), checks={"q": up.judge.settle(found)},
                       now=to_epoch("2026-11-20T09:00:00Z"))
    assert d["rechecks"] == 0 and up.to_check(d) == 0 and d["picks"][0]["verdict"] == "potential case"
    assert d["picks"][0]["public_at"] == "2026-11-19T02:10:00Z"
    # a second check that found no report again is final (RECHECKS): the list is not made again for it
    again = dict(first, tries=2)
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}):
        d = up.run_day("2026-11-18", [m], store.connect(":memory:"), checks={"q": again})
    assert d["rechecks"] == 0 and up.to_check(d) == 0


def _counted(d, day, n=None):
    """How many markets a list's count found on a day it read (closed_by_day, look_back); with n, the list with that
    count set to n instead."""
    k = "closed_by_day" if day in d.get("closed_by_day", {}) else "look_back"
    return d[k][day] if n is None else dict(d, **{k: dict(d[k], **{day: n})})


def test_a_market_one_walk_missed_is_listed_once_a_later_walk_finds_it():
    # the 04:05 run of Nov 19 makes Nov 18's list from a walk that missed one of its markets (a row that moves while
    # Polymarket's feed is walked can be passed over, net.closed_markets). The next run reads Nov 18 again (a day of
    # Nov 19's list, or one of the days before it) and records 2 markets where Nov 18's list counted 1 on Nov 18: the
    # run after makes Nov 18's list again, with the missed market checked and on it
    def mk(cid, closed):
        return _market(cid, f"Will Project {cid.title()} ship by December 31?", f"Project {cid} ships", f"e-{cid}",
                       closed=closed, end="2026-12-31T00:00:00Z")
    seen, missed = mk("seen", "2026-11-18T15:00:00Z"), mk("missed", "2026-11-18T20:00:00Z")
    nov19 = mk("nov19", "2026-11-19T15:00:00Z")
    every = [seen, missed, nov19]
    checks = _found({"seen": "weak", "missed": "potential case", "nov19": "weak"})
    conn = store.connect(":memory:")

    def count(day, markets, at):
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
            d = up.run_day(day, markets, conn, now=to_epoch(at))
        d["counted_at"] = up.local_iso(to_epoch(at))
        return d
    l18 = count("2026-11-18", [seen], "2026-11-19T09:05:00Z")             # the walk missed one
    l19 = count("2026-11-19", every, "2026-11-20T09:05:00Z")
    assert l18["closed_markets"] == 1 and _counted(l18, "2026-11-18") == 1 and _counted(l19, "2026-11-18") == 2
    assert l19["closed_markets"] == sum(_on(m) in up.list_window("2026-11-19") for m in every)
    assert up.grown({"2026-11-18": l18, "2026-11-19": l19}) == {"2026-11-18"}
    now = to_epoch("2026-11-21T09:05:00Z")
    assert up.list_days({"days": [l19, l18]}, now) == ["2026-11-18", "2026-11-20"]
    again = count("2026-11-18", every, "2026-11-21T09:05:00Z")
    assert again["closed_markets"] == 2 and [p["condition_id"] for p in again["picks"]] == ["missed", "seen"]
    # made again, it is left as it is: the reading it was made again for is older than it
    l20 = count("2026-11-20", every, "2026-11-21T09:05:00Z")
    assert up.grown({d["day"]: d for d in (again, l19, l20)}) == set()
    assert up.list_days({"days": [l20, l19, again]}, to_epoch("2026-11-22T09:05:00Z")) == ["2026-11-21"]
    # a later walk that finds as many markets or fewer, a walk of the run that made the list, or a list from before
    # these records makes nothing again
    assert up.grown({"2026-11-18": _counted(l18, "2026-11-18", 2), "2026-11-19": l19}) == set()
    assert up.grown({"2026-11-18": l18, "2026-11-19": _counted(l19, "2026-11-18", 1)}) == set()
    assert up.grown({"2026-11-18": dict(l18, counted_at=l19["counted_at"]), "2026-11-19": l19}) == set()
    bare = {k: v for k, v in l19.items() if k not in ("look_back", "closed_by_day")}
    assert up.grown({"2026-11-18": l18, "2026-11-19": bare}) == set()
    # a list made before closed_by_day: a one-day list's closed_markets is its day's count
    old18 = {k: v for k, v in l18.items() if k != "closed_by_day"}
    assert up.grown({"2026-11-18": old18, "2026-11-19": l19}) == \
        ({"2026-11-18"} if up.list_window("2026-11-18") == ["2026-11-18"] else set())
    # only within the last week (CATCH_UP_DAYS)
    assert up.list_days({"days": [l19, l18]}, to_epoch("2026-11-26T09:05:00Z")) == ["2026-11-20", "2026-11-21",
                                                                                     "2026-11-22", "2026-11-23",
                                                                                     "2026-11-24", "2026-11-25"]
    # every list that holds the day is made again: one market a day from Nov 8, and one of Nov 14 that the walks of
    # the lists of Nov 14, 15 and 16 missed and Nov 17's found (Nov 14 is a day its count reads). The lists that hold
    # Nov 14 are made again, and each then shows it
    daily = [mk(f"d{d}", f"2026-11-{d:02d}T15:00:00Z") for d in range(8, 21)]
    late = mk("late", "2026-11-14T18:00:00Z")
    checks = _found(dict({m["conditionId"]: "weak" for m in daily}, late="potential case"))
    days = ["2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17"]
    assert "2026-11-14" in up.window_of(days[-1])
    lists = {d: count(d, daily + ([late] if d == days[-1] else []), f"{up.day_shift(d, 1)}T09:05:00Z") for d in days}
    holding = {d for d in days[:-1] if "2026-11-14" in up.list_window(d)}
    assert holding and up.grown(lists) == holding, (up.grown(lists), holding)
    for d in sorted(holding):                                # the next run, at 04:05 on Nov 19
        lists[d] = count(d, daily + [late], "2026-11-19T09:05:00Z")
        assert "late" in [p["condition_id"] for p in lists[d]["picks"]], (d, lists[d]["picks"])
    assert up.grown(lists) == set()


def test_a_market_settled_late_is_left_out_unless_it_was_sent():
    late = _market("l", "Shipping targeted in Hormuz on October 4, 2026?", "Shipping targeted in Hormuz on...?", "el",
                   closed="2026-11-12T19:58:00Z", end="2026-10-04T19:59:00Z")
    fresh = _market("n", "Will Iran target Oman by November 30, 2026?", "Will Iran target Oman by...?", "en",
                    closed="2026-11-12T22:23:00Z", end="2026-12-01T04:59:00Z")
    # first reported the day after its end date, settled 18 days later: old news too (2026-11-29: "Will Russia
    # target Kyiv on November 6?", first reported Nov 7 and closed Nov 26, topped three lists)
    kyiv = _market("k", "Will Russia target Kyiv on October 24, 2026?", "Will Russia target Kyiv on...?", "ek",
                   closed="2026-11-13T02:49:00Z", end="2026-10-24T23:59:00Z")      # 21:49 on Nov 12 in Toronto

    def checks(ms, conn, client=None, **kw):
        out = {}
        for m in ms:
            public = {"l": "2026-10-04T15:30:00Z", "k": "2026-10-25T09:00:00Z"}.get(m["conditionId"],
                                                                                 "2026-11-11T19:47:00Z")
            out[m["conditionId"]] = {"verdict": "potential case", "what_happened": "It happened.", "public_at": public,
                                     "surprise": "yes", "who_knew_first": "the IRGC's commanders",
                                     "public_signals": "none", "reason": "",
                                     "headlines": [{"title": m["question"], "source": "AP", "published": public}]}
        return out
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
        d = up.run_day(DAY12, [late, fresh, kyiv], store.connect(":memory:"))
        assert [p["condition_id"] for p in d["picks"]] == ["n"] and d["dropped"] == {up.OLD_NEWS: 2}
        assert d["picks"][0]["public_at"] == "2026-11-11T19:47:00Z"          # the first report's own stamp
        d = up.run_day(DAY12, [late, fresh, kyiv], store.connect(":memory:"), requested=frozenset({"l", "k"}))
        assert sorted(p["condition_id"] for p in d["picks"]) == ["k", "l", "n"]


# The main page's 7 cases, each first reported hours before it closed (closed here on one day, one list's).
FEATURED = [
    ("usiran", "US strikes Iran by February 28, 2026?", "US strikes Iran by...?", "Yes", "2026-11-30T00:00:00Z",
     "military_gov_action", "the US military planners", 1.5, "no", "clear"),
    ("maduro", "Maduro out by January 31, 2026?", "Maduro out by...?", "Yes", "2026-12-31T12:00:00Z",
     "military_gov_action", "the US officials who planned the raid", 4.2, "somewhat", "some"),
    ("fired", "Kristi Noem out by March 31?", "Kristi Noem out by March 31?", "Yes", "2026-12-31T00:00:00Z",
     "person_leaves_role", "Trump and a few aides", 13.5, "somewhat", "some"),
    ("openai", "OpenAI browser in 2025?", "OpenAI browser in 2025?", "Yes", "2026-12-31T00:00:00Z",
     "company_product", "OpenAI's launch team", 12.6, "no", "clear"),
    ("tarrif", "Supreme Court rules in favor of Trump's tariffs?", "Supreme Court rules in favor of Trump's tariffs?",
     "No", "2026-12-31T00:00:00Z", "court_regulator", "the justices and their clerks", 9.2, "somewhat", "unknown"),
    ("superbowl", 'Will "Tití Me Preguntó" be played first at the Super Bowl halftime show?',
     "First song at 2026 Big Game Halftime Show?", "Yes", "2026-11-16T00:00:00Z", "predecided_reveal",
     "Bad Bunny's production crew", 20.8, "somewhat", "some"),
    ("oscars", "Will Michael B. Jordan win Best Actor at the 98th Academy Awards?", "Oscars 2026: Best Actor Winner",
     "Yes", "2026-11-17T00:00:00Z", "predecided_reveal", "the Academy's vote counters", 23.4, "no", "clear"),
]


# How the open list files them (kinds and names, its decider keys among them): three are the President's decisions.
FEATURED_FILINGS = {
    "usiran": ("planned_strike_or_op", {"subject": "the US", "decider": "the President", "what": "a strike on Iran"}),
    "maduro": ("elected_head", {"subject": "Nicolás Maduro", "decider": "the President"}),
    "fired": ("us_official", {"subject": "Kristi Noem", "decider": "the President"}),
    "openai": ("product_launch", {"subject": "OpenAI", "decider": "OpenAI's leadership", "what": "a browser"}),
    "tarrif": ("court_ruling", {"subject": "the Supreme Court", "decider": "the Supreme Court"}),
    "superbowl": ("setlist", {"subject": "Bad Bunny", "decider": "Bad Bunny's production team"}),
    "oscars": ("jury_prize", {"subject": "Best Actor", "decider": "the Academy"}),
}


def test_the_main_pages_seven_cases_pass_every_rule():
    ms, cks, labels = [], {}, {}
    conn = store.connect(":memory:")
    for cid, (kind, names_) in FEATURED_FILINGS.items():
        store.save_filing(conn, f"e-{cid}", kind, names_, "model:test", story=cid)
    for i, (cid, q, title, win, end, kind, who, hours, surprise, signals) in enumerate(FEATURED):
        at = f"2026-11-19T{12 + i}:00:00Z"                  # 07:00 to 13:00 on Nov 19 in Toronto
        closed = to_epoch(at)
        m = _market(cid, q, title, f"e-{cid}", winner=win, closed=at, end=end, vol=2_000_000)
        public = f"{to_epoch_iso(closed - int(hours * 3600))}"
        ms.append(m)
        labels[cid] = {"type": kind}
        cks[cid] = {"verdict": "potential case", "what_happened": f"{q} It came out.", "public_at": public,
                    "surprise": surprise, "who_knew_first": who, "public_signals": signals, "reason": "",
                    "headlines": [{"title": title, "source": "AP", "published": public}]}
    kept, dropped = up.word_rules(ms, None)
    assert len(kept) == 7 and not dropped, dropped                     # the word rules
    cands, dropped = up.after_labels(kept, labels, None, {})
    assert len(cands) == 7 and not dropped, dropped                    # the labels and the event rule
    for m, _, _ in cands:
        assert not up.judge.settled_late(cks[m["conditionId"]], m), m["question"]
        assert up.judge.settle(cks[m["conditionId"]])["verdict"] == "potential case", m["question"]
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: labels,
                judge__check_markets=lambda ms_, conn, client=None, **kw: {m["conditionId"]: up.judge.settle(cks[m["conditionId"]])
                                                                          for m in ms_}):
        d = up.run_day("2026-11-19", ms, conn)
    assert d["checked"] == 7 and d["verdicts"] == {"potential case": 7} and not d["dropped"], d["dropped"]
    # 3 of 7 potential cases: the bigger surprise ("somewhat" before "no"), the fewer public signs (some before
    # unknown: the court's ruling waits), a few people holding the answer (group 1), then the newest close
    assert [p["condition_id"] for p in d["picks"]] == ["superbowl", "fired", "maduro"]
    assert {p["condition_id"]: p["group"] for p in d["picks"]} == {"superbowl": 1, "fired": 1, "maduro": 1}
    # and a longer list would show every one of them: 7 stories, none folded into another, by their words or by the
    # open list's story and decider keys (the President decides three of them)
    picks = [up.pick(m, labels[m["id"]], [], up.judge.settle(cks[m["id"]]), words=up.vocabulary(m)) for m in ms]
    keys = {p["condition_id"]: up.story_keys(p, conn, up.market_keys(m, [], conn, p.get("kind")))
            for m, p in zip(ms, picks)}
    assert len(up.choose(picks, per_day=7)) == 7 and len(up.choose(picks, per_day=7, keys=keys, conn=conn)) == 7


def to_epoch_iso(ts):
    from watchlist.common import iso
    return iso(ts).replace("+00:00", "Z")


def test_on_the_open_list_from():
    conn = store.connect(":memory:")
    card = {"id": "huang-out", "place": "new step", "label": "new", "listed_since": "2026-11-09",
            "event_ids": ["e9"], "slugs": ["ev-e9"]}
    store.save_open_day(conn, "2026-11-09", "updated", "2026-11-09T04:00:00Z", [card])
    store.save_open_day(conn, "2026-11-10", "updated", "2026-11-10T04:00:00Z", [dict(card, label="listed")])
    huang = _market("h", "Jensen Huang announced resignation or removal by November 12, 2026?",
                    "Jensen Huang out as Nvidia CEO?", "e9", vol=20_000)
    others = [_market(f"o{i}", f"Will Project{i} launch a token by November 12, 2026?", f"Project{i} token launch",
                      f"w{i}", vol=900_000 - i) for i in range(6)]
    assert up.open_idents([huang]) == ["e9", "ev-e9", "m-h"]
    verdicts = dict({"h": "potential case"}, **{m["conditionId"]: "weak" for m in others})
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=_checks(verdicts)):
        d = up.run_day(DAY12, [huang] + others, conn)
    shown = {p["condition_id"]: p for p in d["picks"]}
    # the potential case first, then weak ones: 3 places
    assert len(shown) == up.PER_DAY and d["picks"][0]["condition_id"] == "h"
    assert shown["h"]["on_open_list_from"] == "2026-11-09"                 # the first day it was listed
    assert all("on_open_list_from" not in p for k, p in shown.items() if k != "h")
    # a market counted under another (a later date, the same news) carries the link too
    assert store.open_listed_since(conn, up.open_idents([others[0], huang])) == "2026-11-09"
    assert store.open_listed_since(conn, up.open_idents(others)) is None


def test_days_since():
    now = to_epoch("2026-11-13T08:57:00Z")                  # 03:57 on Nov 13 in Toronto: yesterday is Nov 12
    assert up.days_since("2026-10-30", now) == 14 and up.days_since("2026-11-12", now) == 1
    assert up.days_since("2026-11-13", now) is None and up.days_since("Oct 30", now) is None
    assert up.days_since("", now) is None


def test_open_listed_markets_get_a_verdict_and_the_shared_words():
    conn = store.connect(":memory:")
    card = {"id": "tesla-spacex", "place": "new step", "label": "new", "listed_since": "2026-11-09",
            "event_ids": ["e7"], "slugs": ["ev-e7"],
            "who_knows": "If it happens, Tesla's board, both boards and their bankers will know before the public does."}
    store.save_open_day(conn, "2026-11-09", "updated", "2026-11-09T04:00:00Z", [card])
    # a filing alone (a market the open list named but never showed) gives no sentence
    store.save_filing(conn, "e8", "merger_acquisition", {"subject": "Acme", "decider": "Acme's board"}, "rule")
    # the label calls them votes: the one on an open card is still checked, the other is left out
    listed = _market("t", "Tesla and SpaceX merger announced by November 12?", "Tesla and SpaceX merger announced by...?",
                     "e7")
    other = _market("u", "Acme and Globex merger announced by November 12?", "Acme and Globex merger announced by...?",
                    "e8")
    labels = {"t": {"type": "election_vote"}, "u": {"type": "election_vote"}}
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {m["id"]: labels[m["id"]] for m in kept}):
        cands, dropped = up.candidates([listed, other], conn)
    assert [m["id"] for m, _, _ in cands] == ["t"] and dropped == {"election or vote": 1}
    # ... but nothing happened is left out, open card or not
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}):
        cands, dropped = up.candidates([dict(listed, outcomePrices='["0", "1"]')], conn)
    assert cands == [] and dropped == {up.NOTHING: 1}
    words = up.vocabulary(listed, conn)
    assert words["kind"] == "merger_acquisition" and words["group"] == 1
    assert words["who_knows"] == card["who_knows"]                       # the open card's own sentence
    assert "who_knows" not in up.vocabulary(other, conn) and up.vocabulary(other)["kind"] == "merger_acquisition"
    p = up.pick(listed, None, [], {"verdict": "not a case", "what_happened": "", "surprise": "no", "who_knew_first": "",
                                    "public_signals": "none", "reason": ""}, "2026-11-09", words)
    assert p["on_open_list_from"] == "2026-11-09" and p["kind"] == "merger_acquisition" and p["group"] == 1


def test_picks_on_the_site_watchlist_are_marked():
    # --watched (the daily job's work.json): the pick whose open card is on the site's watchlist is marked
    # "watched"; the others, and every pick when the card is not on it, carry no mark
    conn = store.connect(":memory:")
    card = {"id": "huang-out", "place": "new step", "label": "new", "listed_since": "2026-11-09",
            "event_ids": ["e9"], "slugs": ["ev-e9"]}
    store.save_open_day(conn, "2026-11-09", "updated", "2026-11-09T04:00:00Z", [card])
    huang = _market("h", "Jensen Huang announced resignation or removal by November 12, 2026?",
                    "Jensen Huang out as Nvidia CEO?", "e9")
    other = _market("o", "Will Project1 launch a token by November 12, 2026?", "Project1 token launch", "w1")
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "work.json")
        with open(work, "w") as f:
            json.dump({"watched": [{"story": "huang-out"}, {"story": "gone"}, {"count": 3}]}, f)
        watched = up.load_watched(work)
        assert watched == {"huang-out", "gone"}
        assert up.load_watched(os.path.join(tmp, "missing.json")) == set()
        with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=_checks({"h": "weak",
                                                                                                     "o": "weak"})):
            d = up.run_day(DAY12, [huang, other], conn, watched=watched)
            shown = {p["condition_id"]: p for p in d["picks"]}
            assert shown["h"]["watched"] is True and "watched" not in shown["o"]
            d = up.run_day(DAY12, [huang, other], conn, watched={"gone"})
            assert all("watched" not in p for p in d["picks"])
            d = up.run_day(DAY12, [huang, other], conn)
            assert all("watched" not in p and "watchers" not in p for p in d["picks"])
    assert not up.on_watchlist(None, ["e9"], {"huang-out"}) and not up.on_watchlist(conn, ["nope"], watched)
    assert up.on_watchlist(conn, ["e9"], watched)


def _list(day, unchecked=0, picks=(), waiting=0, rechecks=0):
    """A list as closed.json has it."""
    dropped = {up.UNCHECKED: unchecked} if unchecked else {}
    if waiting:
        dropped[up.WAITING] = waiting
    return {"day": day, "window_days": up.WINDOW_DAYS, "window_from": up.window_from(day),
            "counted_at": f"{day}T04:00:00-05:00",
            "closed_markets": 9, "candidates": 9, "checked": 9 - unchecked - waiting, "verdicts": {},
            "dropped": dropped, "rechecks": rechecks, "picks": list(picks)}


def test_the_lists_a_run_makes():
    now = to_epoch("2026-11-16T09:20:00Z")                    # 04:20 on Nov 16 in Toronto
    assert up.list_days(None, now) == ["2026-11-15"]          # yesterday's: today's closes are never counted
    assert up.list_days(None, now, 3) == ["2026-11-13", "2026-11-14", "2026-11-15"]
    assert up.list_days(None, to_epoch("2026-11-16T04:59:00Z")) == ["2026-11-14"]   # 23:59 on Nov 15 in Toronto
    # lists made under other rules are not kept: their days of the last week are made again under these, the
    # older ones dropped (the per-day lists from before windows, published by the site in November 2026, and the
    # 7-day lists)
    old = {"days": [{"day": "2026-11-15", "checked": 1, "picks": []},
                    {"day": "2026-11-14", "checked": 1, "dropped": {up.UNCHECKED: 3}, "picks": []},
                    {"day": "2026-11-12", "window_days": 7, "window_from": "2026-11-06", "checked": 9, "picks": []},
                    {"day": "2026-11-08", "checked": 1, "picks": []}]}
    assert up.list_days(old, now) == ["2026-11-12", "2026-11-14", "2026-11-15"] and up.window_lists(old) == []
    assert up.make_doc({d["day"]: d for d in old["days"]}, now)["days"] == []
    # within the last week: a list with markets still to check (not checked, closed under 3 hours before the
    # count, a check that found no report) and a list no run made are made again
    doc = {"days": [_list("2026-11-14", unchecked=2), _list("2026-11-12"), _list("2026-11-11")]}
    assert up.list_days(doc, now) == ["2026-11-13", "2026-11-14", "2026-11-15"]
    assert up.unchecked(_list("2026-11-01", unchecked=9)) == 9 and up.unchecked(_list("2026-11-01")) == 0
    for kept in (_list("2026-11-12", waiting=1), _list("2026-11-12", rechecks=2)):
        assert up.list_days({"days": [kept, _list("2026-11-13"), _list("2026-11-14")]}, now) == \
            ["2026-11-12", "2026-11-15"], kept
    assert up.to_check(_list("2026-11-01", unchecked=1, waiting=2, rechecks=3)) == 6
    # a week later they are left as they are; the lists of the last week no run made are made
    later = up.list_days(doc, to_epoch("2026-11-25T09:20:00Z"))
    assert later == [f"2026-11-{d}" for d in range(18, 25)], later
    # a first list has no gap before it
    assert up.list_days({"days": [_list("2026-11-15")]}, to_epoch("2026-11-17T09:20:00Z")) == ["2026-11-16"]


def test_build_makes_yesterdays_list_from_its_day():
    # the 04:20 run of Nov 16: Nov 15's list, from the markets that closed on its days (upsets.list_window: Nov 15
    # itself while WINDOW_DAYS is 1; its walk reads from upsets.scan_from, for the events whose markets closed across
    # those days); a market that closed today (Nov 16 in Toronto) or on an earlier day is not on it; the old per-day
    # list of Nov 15 is made again under these rules
    closes = {"in1": "2026-11-09T15:00:00Z", "in2": "2026-11-15T15:00:00Z", "today": "2026-11-16T06:00:00Z",
              "before": "2026-11-08T15:00:00Z", "late": "2026-11-16T04:30:00Z"}       # late: 23:30 on Nov 15
    ms = [_market(cid, f"Will Project {cid.title()} Xenon{i} launch by December 31?", f"Project {cid} launch", f"e-{cid}",
                  closed=c, end="2026-12-31T00:00:00Z") for i, (cid, c) in enumerate(closes.items())]
    walked = []
    saved = (up.net.install, up.net.closed_markets)

    def walk(since, until, min_volume=0):
        walked.append((since, until, min_volume))
        return [m for m in ms if since <= to_epoch(m["closedTime"]) < until]
    up.net.install, up.net.closed_markets = (lambda: None), walk
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "closed.json")
            with open(out, "w") as f:
                json.dump({"generated_at": "2026-11-15T04:00:00-05:00", "partial_day": "2026-11-15",
                           "days": [{"day": "2026-11-15", "checked": 3, "verdicts": {}, "dropped": {},
                                     "picks": [{"condition_id": "0xold"}]}]}, f)
            with _Patch(ai__label_markets=lambda kept, conn=None, **k: {},
                        judge__check_markets=_checks({m["conditionId"]: "weak" for m in ms})):
                doc = up.build(days=1, now=to_epoch("2026-11-16T09:20:00Z"), conn=store.connect(":memory:"),
                               out_path=out)
            with open(out) as f:
                assert json.load(f) == doc
    finally:
        up.net.install, up.net.closed_markets = saved
    from watchlist.common import local_bounds
    day = "2026-11-15"
    own, read = up.list_window(day), up.window_of(day)
    assert walked == [(local_bounds(up.scan_from(day))[0], local_bounds(day)[1], up.MIN_VOLUME)]
    assert [d["day"] for d in doc["days"]] == [day]
    d = doc["days"][0]
    assert d["window_from"] == up.window_from(day) and d["window_days"] == up.WINDOW_DAYS
    assert d["counted_at"] == "2026-11-16T04:20:00-05:00"
    # the 23:30 market is checked 4 hours 50 minutes after its close, on the list of its day; today's never
    mine = [m for m in ms if _on(m) in own]
    assert [p["condition_id"] for p in d["picks"]] == [m["id"] for m in sorted(mine, key=lambda m: m["closedTime"],
                                                                                 reverse=True)][:3]
    assert [p["condition_id"] for p in d["picks"]][:2] == ["late", "in2"] and d["closed_markets"] == len(mine)
    assert d["look_back"] == {x: sum(_on(m) == x for m in ms) for x in read if x not in own}
    assert d["look_back"]["2026-11-09"] == 1 and "today" not in [p["condition_id"] for p in d["picks"]]
    assert "partial_day" not in doc
    assert doc["rules"] == {"min_volume": 5000, "per_day": 3, "at_least": 3, "window_days": up.WINDOW_DAYS,
                            "news_days_before": 21, "prompt_version": up.judge.PROMPT_VERSION}


def test_build_counts_each_market_it_could_not_check_once():
    # the run's report counts each market the lists could not check once, however many of the lists it makes hold it
    # (a window of more days than one puts a market on several lists)
    stuck = _market("stuck", "Will Project Stuck Kappa ship by December 31?", "Project Stuck", "e-stuck",
                    closed="2026-11-13T15:00:00Z", end="2026-12-31T00:00:00Z")
    fine = _market("fine", "Will Project Fine Lambda ship by December 31?", "Project Fine", "e-fine",
                   closed="2026-11-14T15:00:00Z", end="2026-12-31T00:00:00Z")
    notes = []
    saved = (up.net.install, up.net.closed_markets, up.problems.note)
    up.net.install, up.net.closed_markets = (lambda: None), (lambda since, until, min_volume=0: [stuck, fine])
    up.problems.note = lambda message, *a, **k: notes.append(message)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            with _Patch(ai__label_markets=lambda kept, conn=None, **k: {},
                        judge__check_markets=_checks({"fine": "weak"})):          # the model did not answer for stuck
                doc = up.build(days=3, now=to_epoch("2026-11-16T09:20:00Z"), conn=store.connect(":memory:"),
                               out_path=os.path.join(tmp, "closed.json"))
    finally:
        up.net.install, up.net.closed_markets, up.problems.note = saved
    holding = [d for d in doc["days"] if "2026-11-13" in up.list_window(d["day"])]
    assert holding and all(up.unchecked(d) == 1 for d in holding), doc["days"]
    assert [n for n in notes if "could not check" in n] == [
        "the closed list could not check 1 market(s) (the model or Google News did not answer, or its time ran out); "
        "their lists are made again at the next run"], notes


def _check(verdict, said, surprise="yes"):
    return {"verdict": verdict, "what_happened": said, "surprise": surprise, "who_knew_first": "the board",
            "public_signals": "none", "reason": said}


def test_a_pick_whose_market_could_not_be_checked_again_stays_as_it_was():
    # an earlier list showed five picks; this count's model is busy for some of its markets. Only a check that went
    # through changes or removes a pick: the others stay as they were, verdict and words
    conn = store.connect(":memory:")
    busy = _market("b", "Will Project Orion ship by November 12, 2026?", "Project Orion ships", "eb")
    again = _market("a", "Will Project Vega ship by November 12, 2026?", "Project Vega ships", "ea")
    gone = _market("g", "Will Project Lyra ship by November 12, 2026?", "Project Lyra ships", "eg")
    fresh = _market("n", "Will Project Hydra ship by November 12, 2026?", "Project Hydra ships", "en")
    # a date ladder whose shorter date closed after the last count: the old pick (its later date) is now counted
    # under a market whose check failed (the harness's "add during the add step"), and in another ladder under one
    # whose check went through
    under_busy = _ladder("u", "eu", "Project Cygnus launched")
    under_ok = _ladder("w", "ew", "Project Draco launched")
    old = {"day": DAY12, "picks": [up.pick(m, None, [], _check("weak", f"last count: {m['question']}"))
                                   for m in (busy, again, gone, under_busy[1], under_ok[1])]}
    new = {"a": _check("potential case", "this count: Vega shipped"), "g": _check("not a case", "this count: no"),
           "n": _check("not a case", "this count: Hydra shipped"), "w0": _check("not a case", "this count: Draco")}

    def checks(ms, conn, client=None):                    # the model did not answer for b and u0
        return {m["conditionId"]: new[m["conditionId"]] for m in ms if m["conditionId"] in new}
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
        d = up.run_day(DAY12, [busy, again, gone, fresh] + under_busy + under_ok, conn, before=old)
    shown = {p["condition_id"]: p for p in d["picks"]}
    # the kept ones compete for the list's 3 with the new checks: the potential case, then the two weak ones kept
    assert set(shown) == {"a", "b", "u1"}, sorted(shown)
    assert shown["b"] == old["picks"][0] and shown["u1"] == old["picks"][3]          # as they were, all of them
    assert shown["a"]["verdict"] == "potential case" and shown["a"]["what_happened"] == "this count: Vega shipped"
    assert "g" not in shown and "w1" not in shown           # a check that went through removed them
    assert d["dropped"][up.UNCHECKED] == 2 and d["checked"] == 4
    assert d["picks"][0]["verdict"] == "potential case"
    # with no earlier picks nothing is kept, and the list is not topped up with the "not a case" ones
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
        d = up.run_day(DAY12, [busy, again, gone, fresh] + under_busy + under_ok, conn)
    assert [p["condition_id"] for p in d["picks"]] == ["a"], d["picks"]
    # a pick from an older vocabulary stays too, ranked last
    odd = dict(old["picks"][0], verdict="maybe")
    assert up.kept_picks({"picks": [odd]}, [], {"b"}) == [odd]
    assert sorted([odd, shown["a"]], key=up.rank_key)[-1] is odd


def test_a_pick_the_rules_now_leave_out_is_not_kept():
    # Lyra's pick was on an earlier list; today its market is labelled a game, so the list counts it as dropped,
    # and it must not show there too. A pick that is still a candidate this count could not check stays, and so
    # does one whose card is on the site's watchlist
    conn = store.connect(":memory:")
    lyra = _market("g", "Will Project Lyra ship by November 12, 2026?", "Project Lyra ships", "eg")
    hydra = _market("n", "Will Project Hydra ship by November 12, 2026?", "Project Hydra ships", "en")
    orion = _market("b", "Will Project Orion ship by November 12, 2026?", "Project Orion ships", "eb")
    vela = _market("v", "Will Project Vela ship by November 12, 2026?", "Project Vela ships", "ev")
    old = {"day": DAY12, "picks": [up.pick(m, None, [], _check("weak", f"last count: {m['question']}"))
                                   for m in (lyra, orion, vela)]}
    labels = {"g": {"type": "game_sport"}, "v": {"type": "game_sport"}}
    store.save_open_day(conn, "2026-11-10", "updated", "2026-11-10T09:00:00Z",
                        [{"id": "vela-ships", "place": "new step", "label": "new", "listed_since": "2026-11-10",
                          "event_ids": ["ev"], "slugs": ["ev-ev"]}])
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}):
        d = up.run_day(DAY12, [lyra, hydra, orion, vela], conn, before=old, labels=labels,
                       checks={"n": _check("weak", "Hydra shipped")}, watched={"vela-ships"})
    shown = [p["condition_id"] for p in d["picks"]]
    assert "g" not in shown and d["dropped"]["game or sport"] == 2, (shown, d["dropped"])
    # Orion is a candidate not checked, Vela's card is watched (a game now, but the watchlist keeps it)
    assert set(shown) == {"n", "b", "v"} and d["dropped"][up.UNCHECKED] == 1, shown
    assert up.kept_picks(old, [], set()) == [] and up.kept_picks(old, [], set(), watched={"v"}) == [old["picks"][2]]


def test_no_pick_is_carried_into_a_list_whose_window_does_not_hold_it():
    # the USS George Washington market closed at 19:42 on Nov 18 in Toronto (00:42 UTC on Nov 19): it belongs to the
    # lists that hold Nov 18, never to the first list after them, Nov 19's while WINDOW_DAYS is 1 (the per-day lists
    # the site published in November 2026 showed it on both)
    gw = _market("gw", "Will the USS George Washington depart CENTCOM by November 30, 2026?", "USS George Washington",
                 "egw", closed="2026-11-19 00:42:02+00", end="2026-12-01T04:59:00Z")
    after = up.day_shift("2026-11-18", up.WINDOW_DAYS)             # the first list whose window does not hold Nov 18
    assert _on(gw) == "2026-11-18" and up.window_from(after) == "2026-11-19" and "2026-11-18" in up.window_of(after)
    p = up.pick(gw, None, [], _check("weak", "It departed."))
    assert up.kept_picks([p], [], {"gw"}, window=("2026-11-18", "2026-11-18")) == [p]
    assert up.kept_picks([p], [], {"gw"}, window=(up.window_from(after), after)) == []
    assert up.kept_picks([p], [], set(), frozenset({"gw"}), window=(up.window_from(after), after)) == []
    with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=_checks({})):
        d = up.run_day(after, [gw], store.connect(":memory:"), before=[p], requested=frozenset({"gw"}))
    assert d["picks"] == [] and d["closed_markets"] == 0              # sent to the main page, still not that list's
    # earlier lists' picks, the newest list's first, each market once
    doc = {"days": [_list("2026-11-19", picks=[dict(p, what_happened="newer")]), _list("2026-11-18", picks=[p]),
                    {"day": "2026-11-17", "checked": 1, "picks": [{"condition_id": "0xold"}]}]}
    assert [x["what_happened"] for x in up.earlier_picks(doc)] == ["newer"]


def test_markets_sent_to_the_main_page_keep_their_place():
    # the daily run's work.json: the markets waiting to be added ("requests", approved) and the ones added
    # ("added"). Their picks stay first in every list whose window holds them, whatever the count finds; any other
    # pick a check removes goes
    conn = store.connect(":memory:")
    top = [_market(f"p{i}", f"Will Project{i} Alpha{i} ship by November 12, 2026?", f"Project{i} Alpha{i} ships",
                   f"ep{i}") for i in range(3)]
    approved = _market("0xaa1", "Will Project Orion ship by November 12, 2026?", "Project Orion ships", "eb")
    added = _market("0xaa2", "Will Project Vega ship by November 12, 2026?", "Project Vega ships", "ea")
    plain = _market("0xaa3", "Will Project Lyra ship by November 12, 2026?", "Project Lyra ships", "eg")
    ladder = _ladder("l", "el", "Project Draco launched")          # l1, added, now counted under l0
    markets = top + [approved, added, plain] + ladder
    old_picks = [up.pick(m, None, [], _check("weak", f"last count: {m['question']}"))
                 for m in (approved, added, plain, ladder[1])]
    verdicts = {"p0": "potential case", "p1": "potential case", "p2": "potential case", "l0": "weak"}

    def checks(ms, conn, client=None):                      # every check goes through this time
        return {m["conditionId"]: _check(verdicts.get(m["conditionId"], "not a case"), f"this count: {m['question']}")
                for m in ms}
    saved = (up.net.install, up.net.closed_markets)
    up.net.install, up.net.closed_markets = (lambda: None), (lambda since, now, min_volume=0: list(markets))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = os.path.join(tmp, "work.json")
            with open(work, "w") as f:
                json.dump({"decisions": [], "watched": [],
                           "requests": [{"condition_id": "0xAA1", "status": "approved", "day": "2026-11-12"}],
                           "added": [{"condition_id": "0xaa2", "day": "2026-11-12"},
                                     {"condition_id": "l1", "day": "2026-11-12"}, {"day": "2026-11-12"}]}, f)
            requested = up.load_requested(work)
            assert requested == {"0xaa1", "0xaa2", "l1"}
            assert up.load_requested(os.path.join(tmp, "missing.json")) == frozenset()
            out = os.path.join(tmp, "closed.json")
            earlier = {"generated_at": "2026-11-12T04:00:00-05:00", "days": [_list("2026-11-11", picks=old_picks)]}
            with open(out, "w") as f:                       # the list before showed them
                json.dump(earlier, f)
            with _Patch(ai__label_markets=lambda kept, conn=None, **k: {}, judge__check_markets=checks):
                doc = up.build(days=1, now=to_epoch("2026-11-13T09:20:00Z"), conn=conn, out_path=out,
                               requested=requested)
                got = {d["day"]: d for d in doc["days"]}["2026-11-12"]
                shown = {p["condition_id"]: p for p in got["picks"]}
                # the 3 sent to the main page take the list's 3 places, ahead of the potential cases
                assert set(shown) == {"0xaa1", "0xaa2", "l1"}, sorted(shown)
                # checked again: the new verdict and words, still on the list; counted under another: as it was
                assert shown["0xaa1"]["verdict"] == "not a case" and shown["0xaa1"]["what_happened"].startswith("this count")
                assert shown["0xaa2"]["verdict"] == "not a case"
                assert shown["l1"] == old_picks[3]
                assert "0xaa3" not in shown                 # not sent: the check that went through removed it
                with open(out) as f:
                    assert {p["condition_id"] for p in json.load(f)["days"][0]["picks"]} == set(shown)
                # with nothing sent to the main page, the same count leaves them out
                with open(out, "w") as f:
                    json.dump(earlier, f)
                doc = up.build(days=1, now=to_epoch("2026-11-13T09:20:00Z"), conn=conn, out_path=out)
                assert {p["condition_id"] for p in doc["days"][0]["picks"]} == {"p0", "p1", "p2"}
    finally:
        up.net.install, up.net.closed_markets = saved


def test_a_list_published_with_more_than_three_keeps_its_first_three():
    # a list an older count published with extra picks: the list never shows more than 3; days from before
    # windows are dropped
    days = {"2026-11-18": dict(_list("2026-11-18"), picks=[{"condition_id": f"0x{i}"} for i in range(5)]),
            "2026-11-19": dict(_list("2026-11-19"), picks=[{"condition_id": "0xa"}, {"condition_id": "0xb"}]),
            "2026-11-17": {"day": "2026-11-17", "checked": 5, "picks": [{"condition_id": "0xold"}]}}
    doc = up.make_doc(days, to_epoch("2026-11-20T15:00:00Z"))
    got = {d["day"]: [p["condition_id"] for p in d["picks"]] for d in doc["days"]}
    assert got == {"2026-11-18": ["0x0", "0x1", "0x2"], "2026-11-19": ["0xa", "0xb"]}, got
    assert [d["day"] for d in doc["days"]] == ["2026-11-19", "2026-11-18"]          # newest first
    assert len(days["2026-11-18"]["picks"]) == 5            # the lists it was given are left as they were
    many = {f"2026-11-{d:02d}": _list(f"2026-11-{d:02d}") for d in range(1, 20)}
    assert [d["day"] for d in up.make_doc(many, to_epoch("2026-11-20T15:00:00Z"))["days"]] == \
        [f"2026-11-{d:02d}" for d in range(19, 5, -1)]      # the last 14 lists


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
