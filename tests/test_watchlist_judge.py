#!/usr/bin/env python3
"""
Offline tests for the closed list's check (watchlist.judge) and its news
search (watchlist.news): no network, a fake Gemini client and a fake feed.

    python3 tests/test_watchlist_judge.py

Covers the RSS parsing (CDATA, entities, the " - Source" cut, dates to UTC),
an answer that is not a news feed (a consent page) being an error,
the after: / before: operators, what the model sees of a market (no trading
numbers; its end date and when it closed; a date-only stamp as a date), the
two searches merged (odds and betting headlines out, on-topic ones, at most
12, oldest first: the first search's earliest and the nearest the close, so
old news and the first report of the answer both show), normalising its answer, the sort order, the cache and
the one more check of a check that found no report, a market whose news
search fails being left for the next run, a busy model's long pause after
three busy answers (one a run, within the budget; still busy after it, the
model is down), "settled late" decided in code, and the closed-check-6
prompt and settle(): a named group and one moment make a case, surprise and
public signs only rank, and the main page's 7 cases pass.
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from watchlist import judge, kinds, news, store  # noqa: E402
from watchlist.common import DAY, to_epoch  # noqa: E402

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Mexico Unexpectedly Cuts Key Rate to 6.25% - Bloomberg.com</title>
<link>https://news.google.com/rss/articles/abc</link><pubDate>Thu, 05 Nov 2026 20:12:04 GMT</pubDate>
<source url="https://www.bloomberg.com">Bloomberg.com</source></item>
<item><title><![CDATA[Banxico &amp; the peso: what&#39;s next]]></title><link>https://news.google.com/x</link>
<pubDate>Fri, 06 Nov 2026 01:12:37 +0000</pubDate></item>
<item><title></title><pubDate>bad</pubDate></item>
</channel></rss>"""

MARKET = {"conditionId": "0xabc123456789ffff", "id": "1", "question": "Bank of Mexico decreases interest rates by 25 bps?",
          "description": "This market will resolve according to the Bank of Mexico's decision.",
          "createdAt": "2026-08-06T19:14:55Z", "closedTime": "2026-11-05 21:02:05+00", "endDate": "2026-11-06T00:00:00Z",
          "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]', "volumeNum": 203129.05,
          "lastTradePrice": 0.999, "umaResolutionStatus": "resolved",
          "events": [{"title": "Bank of Mexico Decision in November?", "slug": "banxico-nov"}]}


def test_parse_rss():
    hs = news.parse(RSS)
    assert len(hs) == 2
    assert hs[0] == {"title": "Mexico Unexpectedly Cuts Key Rate to 6.25%", "source": "Bloomberg.com",
                     "published": "2026-11-05T20:12:04Z", "url": "https://news.google.com/rss/articles/abc"}
    assert hs[1]["title"] == "Banxico & the peso: what's next" and hs[1]["published"] == "2026-11-06T01:12:37Z"
    assert news.parse("") == [] and news.parse(None) == []


def test_a_headline_keeps_only_an_https_link():
    # the lists publish a headline's link as it is (the page opens it): only an https:// one is kept, from the feed
    # on (the security review of 2026-12-04); the headline itself stays, with "" for a link
    hs = news.parse(RSS.replace("https://news.google.com/x", "javascript:alert(1)"))
    assert [h["url"] for h in hs] == ["https://news.google.com/rss/articles/abc", ""]
    assert hs[1]["title"] == "Banxico & the peso: what's next"
    for url, kept in ((" https://a.example/b ", "https://a.example/b"), ("HTTPS://a.example/b", "HTTPS://a.example/b"),
                      ("http://a.example/b", ""), ("data:text/html,x", ""), ("javascript:x", ""), ("//a.example", ""),
                      ("https://", ""), ("", ""), (None, "")):
        assert news.https_url(url) == kept, url


def test_an_answer_that_is_not_a_feed_is_an_error():
    """A refusing Google answers 200 with a consent or captcha page: that is a failed search, never "no news"."""
    class Session:
        def __init__(self, text):
            self.text = text

        def get(self, url, params=None, timeout=None):
            return type("R", (), {"status_code": 200, "text": self.text})()

    empty = '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>x</title></channel></rss>'
    old = news.MIN_INTERVAL
    news.MIN_INTERVAL = 0
    try:
        assert news.search("q", session=Session(RSS))[0]["source"] == "Bloomberg.com"
        assert news.search("q", session=Session(empty)) == []                  # a real feed with nothing in it
        for page in ("<!doctype html><html><body>Before you continue to Google</body></html>", "", "   "):
            try:
                news.search("q", session=Session(page))
                raise AssertionError(f"read {page[:20]!r} as news")
            except news.NewsError as e:
                assert "not a news feed" in str(e)
    finally:
        news.MIN_INTERVAL = old


def test_build_query():
    # Toronto days: midnight UTC on Nov 7 is still Nov 6 in Toronto
    assert news.build_query("Banxico  rate decision", 1_790_000_000, "2026-11-07T00:00:00Z") == \
        "Banxico rate decision after:2026-09-21 before:2026-11-06"
    assert news.build_query("x", None, "2026-11-07T05:00:00Z") == "x before:2026-11-07"
    assert news.build_query("x") == "x"


def test_card_has_no_trading_numbers_and_shows_dates_without_made_up_times():
    c = judge.card(MARKET, [{"title": "b", "source": "s", "published": "2026-11-06T00:00:00Z"},
                            {"title": "a", "source": "s", "published": "2026-11-05T08:00:00Z"}])
    assert c["id"] == "0xabc1234567" and c["resolved"] == "Yes" and c["opened"] == "2026-08-06"
    assert c["event"] == "Bank of Mexico Decision in November?"
    # the market's own deadline and when Polymarket settled it
    assert c["ends_utc"] == "2026-11-06T00:00:00+00:00" and c["closed_utc"] == "2026-11-05T21:02:05+00:00"
    # oldest first; Google's date-only stamp (08:00 UTC, midnight Pacific) is a date with no time
    assert [(h["title"], h["published_utc"]) for h in c["headlines"]] == [("a", "2026-11-05"),
                                                                         ("b", "2026-11-06T00:00:00Z")]
    text = json.dumps(c)
    assert "203129" not in text and "0.999" not in text and "volume" not in text.lower()
    assert judge.shown_stamp("2026-11-12T07:00:00Z") == "2026-11-12" and judge.shown_stamp(None) is None


def test_normalise_and_sort():
    assert judge.normalise({"verdict": "maybe"}) is None
    c = judge.normalise({"verdict": "Potential Case", "surprise": "YES", "public_signals": "lots", "reason": " r "})
    assert c["verdict"] == "potential case" and c["surprise"] == "yes" and c["public_signals"] == "unknown"
    assert c["reason"] == "r" and c["who_knew_first"] == ""
    a = {"verdict": "weak", "surprise": "yes", "public_signals": "none"}
    b = {"verdict": "potential case", "surprise": "no", "public_signals": "clear"}
    d = {"verdict": "potential case", "surprise": "yes", "public_signals": "some"}
    assert sorted([a, b, d], key=judge.sort_key) == [d, b, a]
    # an unknown surprise ranks last, after "no"; the schema keeps its own order
    u = dict(b, surprise="unknown", public_signals="none")
    assert sorted([u, b], key=judge.sort_key) == [b, u]
    assert judge.SURPRISE_RANK == ("yes", "somewhat", "no", "unknown") and set(judge.SURPRISE_RANK) == set(judge.SURPRISE)
    assert judge.CHECK_SCHEMA["properties"]["checks"]["items"]["properties"]["surprise"]["enum"] == list(judge.SURPRISE)
    assert judge.fallback_query(MARKET) == "Bank Mexico decreases interest rates 25 bps"


# The main page's 7 cases as the check would read them: a small named group, one moment. Several were expected
# in part or signalled in public (a war already going on, a scheduled ceremony, an expected launch): none of that
# may fail them.
FEATURED = {
    "US strikes Iran by February 28, 2026?":
        ("the US military planners and the President's aides", "2026-02-28T08:00:00Z", "no", "clear"),
    "Maduro out by January 31, 2026?": ("the US officials who planned the raid", "2026-01-03T07:55:00Z", "somewhat",
                                        "some"),
    "Kristi Noem out by March 31?": ("Trump and a few aides", "2026-03-05T08:00:00Z", "somewhat", "some"),
    "OpenAI browser in 2025?": ("OpenAI's launch team", "2025-10-21T07:00:00Z", "no", "clear"),
    "Supreme Court rules in favor of Trump's tariffs?": ("the justices and their clerks", "2026-02-20T08:00:00Z",
                                                         "somewhat", "unknown"),
    'Will "Tití Me Preguntó" be played first at the Super Bowl halftime show?':
        ("Bad Bunny's production crew", "2026-02-09T01:10:00Z", "somewhat", "some"),
    "Will Michael B. Jordan win Best Actor at the 98th Academy Awards?":
        ("the Academy's vote counters", "2026-03-16T02:00:00Z", "no", "clear"),
}


def _featured_check(q):
    who, public_at, surprise, signals = FEATURED[q]
    return {"verdict": "potential case", "what_happened": f"{q} It came out that day.", "public_at": public_at,
            "surprise": surprise, "who_knew_first": who, "public_signals": signals, "reason": "r",
            "headlines": [{"title": q, "source": "AP", "published": public_at}]}


def test_settle_needs_a_named_group_and_one_moment_only():
    base = {"verdict": "potential case", "surprise": "yes", "public_signals": "none", "who_knew_first": "the board",
            "public_at": "2026-11-12T19:00:00Z", "what_happened": "The board named a new chief on Nov 12."}
    assert judge.settle(base)["verdict"] == "potential case"
    # surprise and public signs only rank: an expected outcome with public signs is still a potential case
    for surprise in judge.SURPRISE:
        for signals in judge.SIGNALS:
            assert judge.settle(dict(base, surprise=surprise, public_signals=signals))["verdict"] == "potential case"
    # no named group, or no report of when it came out: weak
    assert judge.settle(dict(base, who_knew_first="nobody"))["verdict"] == "weak"
    assert judge.settle(dict(base, who_knew_first="Unknown"))["verdict"] == "weak"
    assert judge.settle(dict(base, public_at=""))["verdict"] == "weak"
    assert judge.settle(dict(base, what_happened="It resolved Yes, but no report was found."))["verdict"] == "weak"
    for said in ("No headline reports it.", "None of the headlines report the outcome.", "No reports were found."):
        assert judge.no_report(dict(base, what_happened=said)), said
    # a report of the outcome that mentions no earlier reports is a report, by its words, and whatever its words
    # once public_at names one of the headlines the check read
    said = {"public_at": "2026-11-12T19:00:00Z", "headlines": [{"title": "Acme names new chief", "source": "AP",
                                                                "published": "2026-11-12T19:00:00Z"}]}
    for words in ("The board named him on Nov 12, with no reports beforehand.",
                  "The board named him on Nov 12; no reports were available beforehand.",
                  "Trump pardoned him on Nov 12, and no headlines were found before the announcement.",
                  "It was announced on Nov 12 with no news coverage available in advance.",
                  "The strike came on Nov 12; no reports were found of preparations."):
        assert not judge.no_report(dict(base, what_happened=words)), words
        assert not judge.no_report(dict(base, what_happened=words, **said)), words
        assert judge.settle(dict(base, what_happened=words, **said))["verdict"] == "potential case", words
    # ... while one public_at names no headline of, saying none was found, is no report
    assert judge.no_report(dict(base, what_happened="It resolved Yes; no report was found.",
                                headlines=said["headlines"], public_at="2026-11-13T00:00:00Z"))
    assert not judge.no_report(dict(base, what_happened="It resolved Yes; no report was found.", **said))
    # a verdict is never raised
    assert judge.settle(dict(base, verdict="not a case", surprise="no"))["verdict"] == "not a case"
    assert judge.settle(dict(base, verdict="weak"))["verdict"] == "weak"
    # the main page's 7 cases stay potential cases, whatever their surprise and signals
    for q in FEATURED:
        assert judge.settle(_featured_check(q))["verdict"] == "potential case", q


def test_news_windows_and_the_two_searches():
    late = dict(MARKET, endDate="2026-10-05T00:00:00Z", closedTime="2026-11-12T00:00:00Z")   # settled weeks later
    end, closed = to_epoch("2026-10-05T00:00:00Z"), to_epoch("2026-11-12T00:00:00Z")
    assert judge.news_window(late) == (end - judge.NEWS_BEFORE_DAYS * DAY, closed + judge.NEWS_AFTER_DAYS * DAY)
    early = dict(late, endDate="2026-12-31T00:00:00Z")                                        # closed before its end date
    assert judge.news_window(early)[0] == closed - judge.NEWS_BEFORE_DAYS * DAY
    assert judge.close_window(late) == (closed - 2 * DAY, closed + DAY)
    huang = dict(MARKET, question="Will Jensen Huang rejoin NVIDIA by November 30, 2026?")
    [(q1, a1, b1), (q2, a2, b2)] = judge.searches(huang, "Jensen Huang Nvidia CEO")
    assert q1 == "Jensen Huang Nvidia CEO" and (a1, b1) == judge.news_window(huang)
    assert q2 == "Jensen Huang rejoin NVIDIA" and (a2, b2) == judge.close_window(huang)     # the question's own words
    assert judge.question_query({"question": "Next Astra Model (6.1+) released by November 30, 2026?"}) == \
        "Next Astra Model 6.1+ released"
    assert judge.question_query({"question": "Shipping targeted in Hormuz on October 4, 2026?"}) == \
        "Shipping targeted Hormuz"


def test_both_searches_merged_the_earliest_and_the_nearest_the_close():
    huang = dict(MARKET, question="Will Jensen Huang rejoin NVIDIA by November 30, 2026?",
                 closedTime="2026-11-23T16:01:23Z", endDate="2026-12-01T04:59:00Z",
                 events=[{"title": "Will Jensen Huang rejoin NVIDIA by...?", "slug": "huang-rejoin"}])
    # the model's query finds a big older story; the question's words find the news that settled the market
    old = [{"title": f"Jensen Huang resigns as Nvidia CEO, part {i}", "source": "Wire",
            "published": f"2026-11-{12 + i // 3:02d}T1{i % 3}:00:00Z"} for i in range(12)]
    near = [{"title": "Jensen Huang Reinstated as Nvidia CEO", "source": "Variety", "published": "2026-11-23T14:06:00Z"},
            {"title": "$20,000 in Bets, $350,000 in Profit: Suspicious Polymarket Clusters Nailed Jensen Huang's "
                      "Nvidia Return", "source": "Benzinga", "published": "2026-11-23T18:00:00Z"},
            {"title": "Jensen Huang resigns as Nvidia CEO, part 0", "source": "Wire", "published": "2026-11-12T09:30:00Z"},
            {"title": "Celebrity chef opens new restaurant", "source": "Eater", "published": "2026-11-23T20:00:00Z"}]
    calls = []

    def search(q, after=None, before=None, limit=15):
        calls.append(q)
        return list(old) if len(calls) == 1 else list(near)
    orig = news.search
    news.search = search
    try:
        got = judge._check_news(huang, "Jensen Huang Nvidia CEO", lambda s: None)
    finally:
        news.search = orig
    assert calls == ["Jensen Huang Nvidia CEO", "Jensen Huang rejoin NVIDIA"]
    titles = [h["title"] for h in got]
    assert len(got) == judge.HEADLINES                                      # at most 12, oldest first
    assert [h["published"] for h in got] == sorted(h["published"] for h in got)
    # the first search's three earliest reports, then the nearest the close: the reinstatement 2 hours before it
    assert titles[:3] == [f"Jensen Huang resigns as Nvidia CEO, part {i}" for i in range(3)], titles
    assert titles[-1] == "Jensen Huang Reinstated as Nvidia CEO"
    assert not any("Polymarket" in t for t in titles)                       # odds and betting headlines left out
    assert "Celebrity chef opens new restaurant" not in titles              # off topic
    assert titles.count("Jensen Huang resigns as Nvidia CEO, part 0") <= 1  # found by both: kept once ...
    assert [h["published"] for h in judge.merge_headlines(huang, "", [old[:1], near[2:3]])] == \
        ["2026-11-12T09:30:00Z"]                                            # ... with its earliest time
    # a date-only stamp counts from the end of its day (kinds.effective_ts), so a timed copy that day is earlier
    dated = dict(near[2], published="2026-11-12T08:00:00Z")
    assert [h["published"] for h in judge.merge_headlines(huang, "", [[dated], old[:1]])] == ["2026-11-12T10:00:00Z"]
    assert judge.on_topic("Iranian drones hit Omani navigation", ["iran", "oman"])
    assert not judge.on_topic("Celebrity chef opens new restaurant", ["iran", "oman"]) and judge.on_topic("x", [])


class FirstReportReader:
    """A judge that answers as the prompt asks from what it is given: public_at is the earliest given headline that
    reports the answer (answer), so a first report the merge left out can never be named."""

    def __init__(self, answer):
        self.prompts, self.answer = [], answer

    def generate(self, prompt, schema=None):
        self.prompts.append(prompt)
        items = json.loads(prompt.rsplit("Markets:\n", 1)[1])
        if "search query" in prompt:
            return json.dumps({"queries": [{"id": x["id"], "query": "Acme CEO"} for x in items]}), "fake", {}
        out = []
        for x in items:
            said = [h["published_utc"] for h in x["headlines"] if self.answer.search(h["title"])]      # oldest first
            out.append({"id": x["id"], "what_happened": "It happened.", "public_at": said[0] if said else "",
                        "surprise": "yes", "who_knew_first": "the board", "public_signals": "none",
                        "verdict": "potential case", "reason": "Few knew."})
        return json.dumps({"checks": out}), "fake", {}


def test_the_model_reads_the_first_report_old_news_and_near_the_close():
    import re
    from watchlist import upsets

    def h(title, at, source="Wire"):
        return {"title": title, "source": source, "published": at}

    def check(market, searches, answer):
        orig, got = news.search, iter(searches)
        news.search = lambda q, after=None, before=None, limit=15: list(next(got))
        try:
            return judge.check_markets([market], _conn(), FirstReportReader(re.compile(answer)))[market["conditionId"]]
        finally:
            news.search = orig
    # old news: Acme named its chief on Nov 10, and the market closed Nov 25 under two days of coverage. The 12
    # headlines hold the first search's earliest report, so the check names it and the code finds it settled late
    acme = dict(MARKET, conditionId="0xacme00000000001", question="Will Acme name a new CEO by November 30?",
                closedTime="2026-11-25T15:00:00Z", endDate="2026-12-01T04:59:00Z", events=[{"title": "Acme new CEO?"}])
    first = h("Acme names Jane Roe chief executive", "2026-11-10T14:00:00Z", "Reuters")
    later = [h(f"Acme CEO Jane Roe takes charge, day {i}", f"2026-11-{23 + i // 6:02d}T{10 + i % 6:02d}:15:00Z")
             for i in range(15)]
    c = check(acme, [[first] + later[:8], later[8:]], r"names|takes charge")
    assert first in c["headlines"] and judge.first_report(c)[0] == "2026-11-10T14:00:00Z", c["public_at"]
    assert judge.settled_late(c, acme)
    # the first report two hours before the close, then a day of coverage after it: the 12 hold the report, so the
    # pick says when the news broke against the close (the page: "news broke 2 h before the market closed")
    huang = dict(MARKET, conditionId="0xhuang000000001", question="Will Jensen Huang rejoin NVIDIA by November 30?",
                 closedTime="2026-11-23T16:01:00Z", endDate="2026-12-01T04:59:00Z",
                 events=[{"title": "Jensen Huang rejoin NVIDIA by...?", "slug": "huang-rejoin"}])
    report = h("Jensen Huang reinstated as Nvidia CEO", "2026-11-23T14:06:00Z", "Variety")
    after = [h(f"Jensen Huang back at Nvidia: what it means, part {i}",
               f"2026-11-{23 + (17 + i) // 24:02d}T{(17 + i) % 24:02d}:30:00Z") for i in range(20)]
    older = [h(f"Jensen Huang resigns as Nvidia CEO, part {i}", f"2026-11-{12 + i // 3:02d}T1{i % 3}:00:00Z")
             for i in range(6)]
    c = check(huang, [older + after[:10], [report] + after[10:]], r"reinstated|back at Nvidia")
    assert report in c["headlines"] and not judge.settled_late(c, huang)
    p = upsets.pick(huang, None, [], judge.settle(c))
    assert p["public_at"] == "2026-11-23T14:06:00Z"
    assert round((to_epoch(p["closed"]) - to_epoch(p["public_at"])) / 3600) == 2         # before the close


def test_first_report_and_settled_late_in_code():
    hs = [{"title": "Strike on a tanker in Hormuz", "source": "AP", "published": "2026-10-04T08:00:00Z"},
          {"title": "Tanker hit near Hormuz, officials say", "source": "Reuters", "published": "2026-10-04T15:30:00Z"}]
    check = {"public_at": "2026-10-04", "headlines": hs, "what_happened": "A tanker was hit on Oct 4."}
    # the model copied the date-only stamp as a date: the headline's own stamp, counted from the end of its day
    assert judge.first_report(check) == ("2026-10-04T08:00:00Z", kinds.effective_ts("2026-10-04T08:00:00Z"))
    assert judge.first_report(dict(check, public_at="2026-10-04T15:30:00Z"))[0] == "2026-10-04T15:30:00Z"
    assert judge.first_report(dict(check, public_at="2026-10-04T15:30Z"))[0] == "2026-10-04T15:30:00Z"
    assert judge.first_report(dict(check, public_at="")) == (None, None)
    # a bare date no headline has is a date-only stamp too (midnight Pacific), so the site counts it in days: as a bare
    # "2026-10-09" the browser reads midnight UTC, 20:00 on Oct 8 in Toronto, and words it in hours
    assert judge.first_report({"public_at": "2026-10-09", "headlines": []}) == \
        ("2026-10-09T07:00:00Z", to_epoch("2026-10-09") + DAY - 60)
    assert judge.first_report({"public_at": "2026-11-16", "headlines": []})[0] == "2026-11-16T08:00:00Z"   # PST
    assert kinds.is_date_only(judge.date_only_stamp("2026-11-16")) and judge.date_only_stamp("Nov 16") is None
    assert kinds.effective_ts(judge.first_report({"public_at": "2026-11-16", "headlines": []})[0]) == \
        judge.first_report({"public_at": "2026-11-16", "headlines": []})[1]
    hormuz = {"question": "Shipping targeted in Hormuz on October 4, 2026?", "endDate": "2026-10-04T19:59:00Z",
              "closedTime": "2026-11-12 19:58:28+00"}
    assert judge.settled_late(check, hormuz)                                # public Oct 4, closed 39 days later
    # Polymarket's normal delay is not late: hours, or a day or two, after the news
    for closed in ("2026-10-04T20:00:00Z", "2026-10-06T12:00:00Z", "2026-10-07T23:00:00Z"):
        assert not judge.settled_late(check, dict(hormuz, closedTime=closed, endDate="2026-10-31T00:00:00Z")), closed
    # a stale "by" market: public a week before it closed, before its end date
    call = {"public_at": "2026-11-16T14:58:00Z", "headlines": [], "what_happened": "Trump called for it on Nov 16."}
    stale = {"question": "Will Trump call for Jensen Huang's return as NVIDIA CEO by November 30?",
             "endDate": "2026-12-01T04:59:00Z", "closedTime": "2026-11-23T18:00:00Z"}
    assert judge.settled_late(call, stale)
    # whatever the end date: "Will Russia target Kyiv on November 6?" ended Nov 6, was first reported Nov 7 and closed
    # Nov 26 (2026-11-29: it topped three lists); a market with no end date is judged the same way
    kyiv = {"question": "Will Russia target Kyiv on November 6, 2026?", "endDate": "2026-11-06T23:59:00Z",
            "closedTime": "2026-11-26T02:49:01Z"}
    strike = {"public_at": "2026-11-07T04:10:00Z", "headlines": [], "what_happened": "Russia struck Kyiv on Nov 7."}
    assert judge.settled_late(strike, kyiv)
    assert judge.settled_late(check, dict(hormuz, endDate=None))
    assert not judge.settled_late(strike, dict(kyiv, closedTime="2026-11-08T12:00:00Z"))        # a day and a half
    # no report: timing never counts against a case
    assert not judge.settled_late(dict(check, public_at=""), hormuz)
    # the main page's 7 cases closed 1.5 to 23 hours after their first report
    closes = {"US strikes Iran by February 28, 2026?": "2026-02-28T09:31:17Z",
              "Maduro out by January 31, 2026?": "2026-01-03T12:14:07Z", "Kristi Noem out by March 31?":
              "2026-03-05T21:32:45Z", "OpenAI browser in 2025?": "2025-10-21T19:34:53Z",
              "Supreme Court rules in favor of Trump's tariffs?": "2026-02-20T17:12:32Z",
              'Will "Tití Me Preguntó" be played first at the Super Bowl halftime show?': "2026-02-09T04:47:21Z",
              "Will Michael B. Jordan win Best Actor at the 98th Academy Awards?": "2026-03-16T06:25:47Z"}
    for q, closed in closes.items():
        assert not judge.settled_late(_featured_check(q), {"question": q, "closedTime": closed,
                                                           "endDate": "2026-12-31T00:00:00Z"}), q


def test_prompt_closed_check_6():
    p = judge.JUDGE_PROMPT
    assert judge.PROMPT_VERSION == "closed-check-6"                    # a new prompt checks every market again
    # a potential case: a small named group, one moment; a leak counts for it
    for line in ("A potential case has both of these:",
                 f"1. A small, named group held the answer before the public: {kinds.KNOW_FIRST_EXAMPLES}. Name them.",
                 "2. It came out at one moment: an announcement, a decision made public, a strike, a reveal.",
                 "A leak shortly before the announcement does not count against it",
                 # what closed_utc is, and that the delay is normal
                 "closed_utc, when Polymarket settled it", "Polymarket settles a market a few hours after the news",
                 "that delay is normal", "ends_utc",
                 # the four "not a case" tests
                 "the answer built up in public", "a front line", "a live broadcast or stream",
                 "nobody could know it early", "the winning answer means nothing happened",
                 "the answer itself was announced or scheduled in public in advance",
                 "a date with no time means the source gave only the day",
                 # 2026-11-29: flash-lite called strikes in a war already going on and two CMA Awards "not a case"
                 "A strike or other military action is decided by a small command, so it is a case even during a war "
                 "that is already going on.",
                 "An award decided by a jury or by voters and revealed at one moment (the Oscars, the CMA Awards, an MVP, "
                 "The Game Awards) is a case: the vote counters and the jury hold the answer.",
                 "Whether the outcome was expected changes only surprise, never the verdict."):
        assert line in p, line
    # the lines taken out: the timing rule (code decides it), the routine list, "most are not", leaks against
    for gone in ("well before the market closed", "the market only settled later", "Routine things",
                 "another strike in a war that is already going on", "a call or meeting between leaders",
                 "a launch or decision that was already expected", "Most markets are not cases",
                 "It was unlikely beforehand", "(leaks, reports that it was coming", "all three",
                 "a surprise, a shock or unexpected"):
        assert gone not in p, gone
    # still no central bank or statistics body, and no example from the days the page shows
    for gone in ("central bank", "compiles a figure", "a live show or stream"):
        assert gone not in p.lower(), gone
    for kept in ("a setlist, a taped finale, a sealed result", "a company's own year-end list",
                 "the words of a scripted speech or a produced video", "a game or contest decided while viewers watched"):
        assert kept in p, kept
    for name in ("Huang", "Nvidia", "investigation", "Banxico", "Mexico", "Dancing", "Gemini", "Fable", "Iran"):
        assert name not in p, name
    # the answer schema and the fields the page reads are the same
    assert judge.CHECK_SCHEMA["properties"]["checks"]["items"]["required"] == [
        "id", "what_happened", "public_at", "surprise", "who_knew_first", "public_signals", "verdict", "reason"]
    assert judge.JUDGE_MODELS == ("gemini-3-flash-preview", "gemini-3.5-flash-lite")
    assert "{" not in p and "}" not in p                                        # the f-string left nothing unfilled
    assert "search query" not in p                                              # FakeClient tells the prompts apart by it


def test_the_summary_is_the_known_facts_with_no_date():
    # 2026-12-04: the weak cases' summaries said what the headlines did not show (", but no report was found in the
    # provided headlines."; the card cut it mid-sentence), and the pardon card's "on December 3, 2026" (the UTC day)
    # sat beside "Closed Dec 2" (Toronto's). The prompt asks for a short sentence of facts with no date and nothing
    # about the headlines; the code keeps what came before such words and leaves a day out
    p = judge.JUDGE_PROMPT
    assert f"one short plain sentence of at most {judge.WHAT_WORDS} words stating the outcome as a fact" in p
    assert "Write no date or time (the page shows when the news came out)" in p
    assert "nothing about what the headlines do or do not show" in p and "leave public_at empty" in p
    for gone in ("say no report was found", "and that no report was found", "the day it first became public"):
        assert gone not in p, gone
    same = None
    for said, shown in (
            ('The market resolved to "Yes", indicating a military strike occurred on November 29, but no report was '
             'found in the provided headlines.', 'The market resolved to "Yes", indicating a military strike occurred.'),
            ('The market resolved to "Yes," meaning Donald Trump met with Elon Musk, but no report of the actual '
             'meeting was found.', 'The market resolved to "Yes," meaning Donald Trump met with Elon Musk.'),
            ("Russia targeted Kyiv on November 6, 2026, but no report was found in the provided headlines.",
             "Russia targeted Kyiv."),
            ("Donald Trump issued a posthumous pardon to boxing legend Joe Louis on December 3, 2026.",
             "Donald Trump issued a posthumous pardon to boxing legend Joe Louis."),
            ("S&P Global announced on December 1 that Rocket Companies would be added to the S&P 500 index.",
             "S&P Global announced that Rocket Companies would be added to the S&P 500 index."),
            ("Reports on November 24, 2026 revealed Jensen Huang confessed to additional affairs.",
             "Reports revealed Jensen Huang confessed to additional affairs."),
            ("Trump, on Dec. 3, pardoned Joe Louis.", "Trump pardoned Joe Louis."),
            ("It resolved Yes; no report was found.", "It resolved Yes."),
            ("Acme agreed to buy Globex. No headline reports when it was announced.", "Acme agreed to buy Globex."),
            # as written: a range of days, a day with no "on", facts with no such words, nothing else left
            ("Israel struck Lebanon on November 29 and November 30.", same),
            ("A U.S. military strike killed six people on a suspected drug boat in the Caribbean.", same),
            ("The December 3 announcement named a new chief.", same),
            ("No report was found.", same)):
        assert judge.facts_only(said) == (shown or said), (said, judge.facts_only(said))
    # normalise keeps what the model said for no_report: no public_at, or one that names no headline, is no report
    c = judge.normalise({"verdict": "weak", "what_happened": "It resolved Yes; no report was found.", "public_at": ""})
    assert c["what_happened"] == "It resolved Yes." and c["said_no_report"] and judge.no_report(c)
    c = judge.normalise({"verdict": "potential case", "what_happened": "It resolved Yes; no report was found.",
                         "public_at": "2026-11-05T21:00:00Z", "who_knew_first": "the board"})
    assert judge.no_report(dict(c, headlines=[])) and judge.settle(dict(c, headlines=[]))["verdict"] == "weak"
    c = judge.normalise({"verdict": "potential case", "what_happened": "Banxico cut by surprise.",
                         "public_at": "2026-11-05T20:12:04Z"})
    assert "said_no_report" not in c


def test_the_models_words_are_capped_at_a_sentences_end():
    # the security review (2026-12-04): the model's words are published, so each field has a cap its prompt states,
    # and a longer answer is cut only at a sentence's end, never inside a word or a sentence (item 2's bug)
    p = judge.JUDGE_PROMPT
    assert f"a few words, at most {judge.WHO_WORDS}, naming the small group" in p
    assert f"one or two short plain sentences, at most {judge.REASON_WORDS} words in all" in p
    assert (judge.WHAT_CHARS, judge.WHO_CHARS, judge.REASON_CHARS) == (120, 80, 300)
    # sentences end at a mark before a space, never at an initial or an abbreviation
    assert judge.sentences_of("A U.S. strike hit it. Dr. Who said so on Dec. 3. Then") == [
        "A U.S. strike hit it.", "Dr. Who said so on Dec. 3.", "Then"]
    reason = "The U.S. Navy's command planned it. Dr. Smith confirmed it at the briefing. " + "It was a long day. " * 30
    c = judge.normalise({"verdict": "weak", "what_happened": "Acme bought Globex.", "reason": reason,
                         "who_knew_first": "the U.S. Navy's command"})
    assert len(c["reason"]) <= judge.REASON_CHARS and c["reason"].endswith("It was a long day."), c["reason"]
    assert c["reason"].startswith("The U.S. Navy's command planned it. Dr. Smith confirmed it at the briefing.")
    assert c["what_happened"] == "Acme bought Globex." and c["who_knew_first"] == "the U.S. Navy's command"
    two = "Acme agreed to buy Globex for its chips unit after months of talks. " * 2
    assert judge.whole_sentences(two, judge.WHAT_CHARS) == two.split(". ")[0] + "."
    # one sentence over its cap is kept whole (up to twice the cap), never cut; a runaway answer is unusable: the
    # market is judged again at the next run, as one with no verdict
    long_one = "Acme " + "and Globex " * 10 + "agreed to merge."
    assert judge.WHAT_CHARS < len(long_one) <= 2 * judge.WHAT_CHARS and judge.whole_sentences(long_one, 120) == long_one
    assert judge.whole_sentences("word " * 100 + "end.", judge.WHAT_CHARS) is None
    assert judge.normalise({"verdict": "weak", "what_happened": "word " * 100 + "end."}) is None
    assert judge.normalise({"verdict": "weak", "who_knew_first": "the board " * 20}) is None
    assert judge.normalise({"verdict": "weak", "reason": "Long. " * 200})["reason"] == ("Long. " * 50).strip()
    assert judge.whole_sentences("", 10) == "" and judge.whole_sentences("  a   b  ", 10) == "a b"


class FakeClient:
    def __init__(self, public_at="2026-11-05T20:12:04Z"):
        self.prompts, self.public_at = [], public_at

    def generate(self, prompt, schema=None):
        self.prompts.append(prompt)
        if "search query" in prompt:
            return json.dumps({"queries": [{"id": "0xabc1234567", "query": "Banxico rate cut"}]}), "fake", {}
        said = "Banxico cut by surprise." if self.public_at else "It resolved Yes; no report was found."
        return json.dumps({"checks": [{"id": "0xabc1234567", "what_happened": said,
                                       "public_at": self.public_at, "surprise": "yes",
                                       "who_knew_first": "Banxico's board", "public_signals": "none",
                                       "verdict": "potential case", "reason": "Few expected it."}]}), "fake", {}


def _conn():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.executescript(store.SCHEMA)
    return conn


def test_check_markets_and_cache():
    conn = _conn()
    seen = []
    orig = news.search
    news.search = lambda q, after=None, before=None, limit=15: (seen.append((q, after, before)) or news.parse(RSS))
    try:
        client = FakeClient()
        out = judge.check_markets([MARKET], conn, client)
        c = out[MARKET["conditionId"]]
        assert c["verdict"] == "potential case" and c["query"] == "Banxico rate cut" and len(c["headlines"]) == 2
        assert c["tries"] == 1
        # two searches: the model's query over the news window, the question's words around the close
        assert [(q, (a, b)) for q, a, b in seen] == [("Banxico rate cut", judge.news_window(MARKET)),
                                                     (judge.question_query(MARKET), judge.close_window(MARKET))]
        assert "Mexico Unexpectedly Cuts Key Rate" in client.prompts[1] and "203129" not in client.prompts[1]
        n = len(client.prompts)
        assert judge.check_markets([MARKET], conn, client)[MARKET["conditionId"]]["reason"] == "Few expected it."
        assert len(client.prompts) == n and len(seen) == 2                    # cached: no new calls, no search

        def fail(*a, **k):
            raise news.NewsError("news search: HTTP 503")
        news.search = fail
        other = dict(MARKET, conditionId="0xdef000000000aaaa")
        assert judge.check_markets([other], conn, client) == {}             # tried again next run
        assert store.get_closed_check(conn, other["conditionId"], judge.PROMPT_VERSION) is None
    finally:
        news.search = orig


def test_a_check_that_found_no_report_is_made_once_more_on_the_next_run():
    conn = _conn()
    seen = []
    orig = news.search
    news.search = lambda q, after=None, before=None, limit=15: (seen.append(q) or news.parse(RSS))
    try:
        quiet = FakeClient(public_at="")                                     # this run: no report found
        first = judge.check_markets([MARKET], conn, quiet)[MARKET["conditionId"]]
        assert first["verdict"] == "weak" and first["tries"] == 1 and judge.no_report(first)
        assert judge.needs_check(store.get_closed_check(conn, MARKET["conditionId"], judge.PROMPT_VERSION))
        # the next run searches and judges it once more; the news has caught up
        found = FakeClient()
        again = judge.check_markets([MARKET], conn, found)[MARKET["conditionId"]]
        assert again["verdict"] == "potential case" and again["tries"] == 2 and len(seen) == 4
        # and never again: a second "no report" is final too
        conn2 = _conn()
        judge.check_markets([MARKET], conn2, FakeClient(public_at=""))
        judge.check_markets([MARKET], conn2, FakeClient(public_at=""))
        stored = store.get_closed_check(conn2, MARKET["conditionId"], judge.PROMPT_VERSION)
        assert stored["tries"] == 2 and not judge.needs_check(stored)
        n = len(seen)
        assert judge.check_markets([MARKET], conn2, FakeClient())[MARKET["conditionId"]]["verdict"] == "weak"
        assert len(seen) == n                                                # no third search
        # a check with a report is never made again; a cached check stands when its one more check fails
        assert not judge.needs_check(again) and judge.needs_check(None)
        assert not judge.needs_check({"public_at": "2026-11-05T20:12:04Z", "what_happened": "It happened.",
                                      "tries": 1})
        conn3 = _conn()
        judge.check_markets([MARKET], conn3, FakeClient(public_at=""))

        def fail(*a, **k):
            raise news.NewsError("news search: HTTP 404")
        news.search = fail
        assert judge.check_markets([MARKET], conn3, FakeClient())[MARKET["conditionId"]]["tries"] == 1
    finally:
        news.search = orig
    assert judge.tries(None) == 0 and judge.tries({"verdict": "weak"}) == 1 and judge.tries({"tries": 2}) == 2


class BusyJudge(FakeClient):
    """FakeClient whose first `busy` judging requests answer 503 (writing the queries always works). clock: a
    fake clock the run's sleeps move on (when given)."""

    def __init__(self, busy, clock=None):
        super().__init__()
        self.busy_left, self.clock, self.slept = busy, clock, []

    def generate(self, prompt, schema=None):
        if "search query" not in prompt and self.busy_left:
            self.busy_left -= 1
            self.prompts.append(prompt)
            raise judge.ai.GeminiError("fake: HTTP 503: high demand", status=503, model="fake")
        return super().generate(prompt, schema)

    def sleep(self, s):
        self.slept.append(s)
        if self.clock is not None:
            self.clock[0] += s


def _judges(c):
    return len([p for p in c.prompts if "search query" not in p])


def test_a_busy_judge_pauses_long_after_three_busy_answers():
    # 11 markets, 3 batches: the first batch's 3 tries are busy (30 s, then 90 s between them); the second
    # batch's first wait stays short (30 s) and its second, after the 5th busy answer in a row, is a long pause;
    # its answer resets the count
    from watchlist.common import Budget
    markets = [dict(MARKET, conditionId=f"0x{i:02d}c123456789ffff") for i in range(11)]
    orig = news.search
    news.search = lambda q, after=None, before=None, limit=15: news.parse(RSS)
    try:
        c = BusyJudge(5)
        judge.check_markets(markets, _conn(), c, sleep=c.sleep)
        assert c.slept[:3] == [30, 90, 30] and 300 <= c.slept[3] <= 600 and len(c.slept) == 4, c.slept
        assert c.busy.streak == 0
        # still busy after the long pause: the model is down for the run, and nothing more is asked
        c = BusyJudge(100)
        assert judge.check_markets(markets, _conn(), c, sleep=c.sleep) == {}
        assert c.slept[:3] == [30, 90, 30] and 300 <= c.slept[3] <= 600 and len(c.slept) == 4, c.slept
        assert _judges(c) == 6
        # one long pause a run: the next day's judging, busy again, is down at the wait that would be the second
        assert judge.check_markets(markets, _conn(), c, sleep=c.sleep) == {}
        assert len(c.slept) == 5 and c.slept[4] == 30 and _judges(c) == 8, c.slept
        # on a 200-second budget the long pause ends at the budget, and nothing is asked after it
        clock = [0.0]
        b = Budget(200, clock=lambda: clock[0])
        c = BusyJudge(100, clock)
        assert judge.check_markets(markets, _conn(), c, budget=b, sleep=c.sleep) == {}
        assert c.slept == [30, 90, 30, 50] and clock[0] == 200, (c.slept, clock)
        assert _judges(c) == 5
    finally:
        news.search = orig


def test_headlines_leave_out_odds():
    orig = news.search
    found = [{"title": "Mexico Unexpectedly Cuts Key Rate", "source": "Bloomberg", "published": "2026-11-05T19:00:00Z"},
             {"title": "Banxico cut odds jump on Polymarket", "source": "Yahoo", "published": "2026-11-05T10:00:00Z"},
             {"title": "Will Banxico cut? Traders weigh in", "source": "Kalshi News", "published": "2026-11-05T11:00:00Z"},
             {"title": "Banxico cuts its rate 25 basis points, a 4% fall since May", "source": "Quartz",
              "published": "2026-11-05T12:00:00Z"}]
    news.search = lambda q, after=None, before=None, limit=15: list(found)
    try:
        got = [h["title"] for h in judge._check_news(MARKET, "Banxico rate cut", lambda s: None)]
    finally:
        news.search = orig
    # oldest first; a bare percentage is part of what happened, odds and betting sites are not, nor a percentage chance
    assert got == ["Banxico cuts its rate 25 basis points, a 4% fall since May", "Mexico Unexpectedly Cuts Key Rate"], got
    chance = {"title": "Traders see a 70% chance Banxico cuts again", "source": "Reuters",
              "published": "2026-11-05T20:00:00Z"}
    assert [h["title"] for h in judge.merge_headlines(MARKET, "Banxico rate cut", [found + [chance]])] == got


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
