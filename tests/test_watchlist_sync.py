#!/usr/bin/env python3
"""
Offline tests for the daily job's side of the site's API (watchlist.sync):
a fake HTTP layer, temporary files, an in-memory store. No network.

    python3 tests/test_watchlist_sync.py

Covers no API configured (the catalog a no-op), retries (a 5xx or a
network error, never a 4xx) and the token never printed, the catalog from
the published files and the added markets (the fake API,
tests/fake_api.py), the run's summary, and the watched markets that closed:
which market a card sends to the main page, and what is sent.
"""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from helpers import run_checks  # noqa: E402
import requests  # noqa: E402

from fake_api import FakeApi  # noqa: E402
from pipeline import kalshi_api, polymarket_api  # noqa: E402
from watchlist import ai, blobs, store, sync  # noqa: E402
from watchlist.common import to_epoch  # noqa: E402

NOW = to_epoch("2026-11-14T04:17:00Z")
TOKEN = "job-token-that-must-never-be-printed"


class Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self.content = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())

    def json(self):
        return json.loads(self.content)


class FakeSession:
    """Answers from a list of (status, body) or exceptions, in order; records every call."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, json=None, timeout=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json, "headers": headers})
        a = self.answers.pop(0) if self.answers else (200, {})
        if isinstance(a, Exception):
            raise a
        return Resp(*a)


def fake_client(answers):
    waits = []
    c = sync.Client("https://api.example/", TOKEN, session=FakeSession(answers), sleep=waits.append)
    return c, waits


@contextlib.contextmanager
def env(**kv):
    """Set (or, with None, unset) environment variables and point ../.env at a missing file."""
    old = {k: os.environ.get(k) for k in kv}
    old_file = ai.ENV_FILE
    ai.ENV_FILE = os.path.join(tempfile.gettempdir(), "no-such-dir-rigged", ".env")
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        ai.ENV_FILE = old_file
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def captured():
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        yield out


def a_day(conn):
    """A stored open-list day with one card."""
    card = {"id": "jane roe", "place": "new step", "label": "new", "listed_since": "2026-11-13", "question": "Q?"}
    store.save_open_day(conn, "2026-11-13", "updated", NOW - 3600, [card], info={"new_today": 1})


def test_no_api_is_a_no_op():
    with env(WATCHLIST_API_URL=None, WATCHLIST_JOB_TOKEN=None), \
            tempfile.TemporaryDirectory() as tmp:
        assert sync.client() is None
        with captured() as text:
            assert sync.catalog(None, closed_path=os.path.join(tmp, "x"), open_path=os.path.join(tmp, "y")) is None
        assert "No API configured" in text.getvalue()
        # a URL without a token (or the reverse) is not an API either
        with env(WATCHLIST_API_URL="https://api.example", WATCHLIST_JOB_TOKEN=None):
            assert sync.client() is None
        with env(WATCHLIST_API_URL="https://api.example", WATCHLIST_JOB_TOKEN=TOKEN):
            c = sync.client()
            assert c is not None and TOKEN not in repr(c)


def test_settings_come_from_the_env_file():
    with tempfile.TemporaryDirectory() as tmp, env(WATCHLIST_API_URL=None, WATCHLIST_JOB_TOKEN=None):
        path = os.path.join(tmp, ".env")
        with open(path, "w") as f:
            f.write("GEMINI_API_KEY=x\nexport WATCHLIST_API_URL='https://api.example'  # the worker\n"
                    f"WATCHLIST_JOB_TOKEN=\"{TOKEN}\"\n")
        ai.ENV_FILE = path
        c = sync.client()
        assert c.base == "https://api.example" and c._token == TOKEN


def test_retries_and_the_token_never_printed():
    c, waits = fake_client([(503, {"error": "server"}), requests.ConnectionError(f"boom {TOKEN}"),
                            (200, {"requests": [], "watched": [{"story": "s"}]})])
    assert c.request("GET", "/api/job/work")["watched"] == [{"story": "s"}]
    assert waits == [2, 8]
    call = c.session.calls[0]
    assert call["url"] == "https://api.example/api/job/work" and call["headers"]["Authorization"] == f"Bearer {TOKEN}"
    # a 4xx is not retried
    c, waits = fake_client([(401, {"error": "unauthorized", "message": "That token was not accepted."})])
    try:
        c.request("GET", "/api/job/work")
        raise AssertionError("no error")
    except sync.ApiError as e:
        assert e.status == 401 and e.code == "unauthorized" and waits == [] and TOKEN not in str(e)
    # every try failing: an outage after the waits, and nothing says the token
    c, waits = fake_client([requests.ConnectionError(f"down {TOKEN}")] * 4)
    try:
        c.request("GET", "/api/job/work")
        raise AssertionError("no error")
    except sync.ApiError as e:
        assert waits == list(sync.RETRY_WAITS) and e.outage and TOKEN not in str(e)
    # a 2xx that is not JSON (an HTML error page) is an error, not an answer
    c, _ = fake_client([(200, b"<html>")])
    try:
        c.request("GET", "/api/job/work")
        raise AssertionError("no error")
    except sync.ApiError as e:
        assert e.code == "bad_response"


def test_the_catalog_and_the_runs_summary():
    conn = store.connect(":memory:")
    a_day(conn)
    with tempfile.TemporaryDirectory() as tmp, captured():
        markets = os.path.join(tmp, "markets.json")
        json.dump([{"name": "usiran", "slug": "us-strikes-iran"}, {"name": "x"}], open(markets, "w"))
        closed = os.path.join(tmp, "closed.json")
        pick = {"condition_id": "0xa", "slug": "m-a", "question": "Q?", "url": "https://p/a", "winner": "Yes",
                "closed": "2026-11-13T20:00:00+00:00"}
        json.dump({"generated_at": "2026-11-14T04:30:00+00:00",
                   "days": [{"day": "2026-11-13", "picks": [pick, {"condition_id": "0xb"}]},
                            {"day": "2026-11-12", "picks": [dict(pick, closed="old")]}]}, open(closed, "w"))
        opened = os.path.join(tmp, "open.json")
        card = {"id": "jane roe", "question": "Will Jane Roe leave?", "polymarket": {"url": "https://p/e1"}}
        json.dump({"days": [{"day": "2026-11-14", "cards": [card]}, {"day": "2026-11-13", "cards": [card,
                   dict(card, id="acme")]}, {"day": "2026-11-12", "cards": [dict(card, id="old")]}]}, open(opened, "w"))
        added = {"name": "market:gemini-carbon", "meta": {"entry": {"name": "gemini-carbon", "slug": "gemini-carbon-ship",
                                                                    "output": "GeminiCarbon", "correct_outcome": "Yes"}}}
        none = (404, {"error": "no_blob"})                           # Kalshi has published no list yet
        c, _ = fake_client([(200, {"blobs": [added]}), none, none, (200, {"market": 2, "closed": 1, "open": 2})])
        sync.catalog(c, closed_path=closed, open_path=opened, markets_path=markets)
        summary = sync.run_summary(conn, closed, NOW)
        # a missing file leaves its section out (the API keeps the last one)
        assert set(sync.catalog_payload(markets, os.path.join(tmp, "none.json"), opened)) == {"markets", "open"}
    calls = c.session.calls
    assert [(x["method"], x["url"].split("example")[1]) for x in calls] == [
        ("GET", "/api/job/blobs?prefix=market:"), ("GET", "/api/job/blobs/site:kalshi%2Fclosed.json"),
        ("GET", "/api/job/blobs/site:kalshi%2Fopen.json"), ("PUT", "/api/job/catalog")]
    cat = calls[-1]["json"]
    assert cat["markets"] == [{"name": "usiran", "slug": "us-strikes-iran"},
                              {"name": "gemini-carbon", "slug": "gemini-carbon-ship"}]
    assert cat["closed"] == [dict({k: pick[k] for k in ("condition_id", "slug", "question", "url", "winner",
                                                          "closed")}, day="2026-11-13")]
    assert cat["open"] == [{"story": "jane roe", "question": "Will Jane Roe leave?", "url": "https://p/e1"},
                           {"story": "acme", "question": "Will Jane Roe leave?", "url": "https://p/e1"}]
    assert summary.startswith("open list 2026-11-13: updated, 1 card(s), 1 new;") and "closed list: updated" in summary


def test_the_catalog_leaves_the_markets_out_when_the_added_ones_cannot_be_read():
    with tempfile.TemporaryDirectory() as tmp, captured() as text:
        markets = os.path.join(tmp, "markets.json")
        json.dump([{"name": "usiran", "slug": "us-strikes-iran"}], open(markets, "w"))
        api = FakeApi()
        # the API did not answer the read (after the client's waits): nothing is sent, its waits go to the report
        api.fail_next(503, "server", method="GET", path="prefix=market:")
        sync.catalog(api, markets_path=markets, closed_path=os.path.join(tmp, "x"), open_path=os.path.join(tmp, "y"))
        assert api.other == [] and "added before could not be read" in text.getvalue()
        assert "the catalog was not sent (the API did not answer)" in text.getvalue()
        # the read refused as a bad request (the job and the Worker disagree): the catalog goes without its markets
        # (the API keeps the last), and the code's problem is said
        api.fail_next(400, "bad_request", method="GET", path="prefix=market:")
        sync.catalog(api, markets_path=markets, closed_path=os.path.join(tmp, "x"), open_path=os.path.join(tmp, "y"))
        assert api.other == [("PUT", "/api/job/catalog", {})]
        assert "X the markets added before could not be read (bad_request (HTTP 400))" in text.getvalue()
        blobs.put_json(api, "market:gemini-carbon", {}, {"entry": {"name": "gemini-carbon", "slug": "g-c"}})
        sync.catalog(api, markets_path=markets, closed_path=os.path.join(tmp, "x"), open_path=os.path.join(tmp, "y"))
        assert api.other[-1][2] == {"markets": [{"name": "usiran", "slug": "us-strikes-iran"},
                                                {"name": "gemini-carbon", "slug": "g-c"}]}


def test_the_catalog_by_hand_keeps_kalshis_rows():
    with tempfile.TemporaryDirectory() as tmp, captured() as text:
        closed, opened = os.path.join(tmp, "closed.json"), os.path.join(tmp, "open.json")
        json.dump({"days": [{"day": "2026-11-13", "picks": [{"condition_id": "0xa", "slug": "a"}]}]}, open(closed, "w"))
        json.dump({"days": [{"cards": [{"id": "jane roe"}]}]}, open(opened, "w"))
        api, paths = FakeApi(), {"closed_path": closed, "open_path": opened, "markets_path": os.path.join(tmp, "no")}
        blobs.put_json(api, "site:kalshi/closed.json",
                       {"days": [{"day": "2026-11-13", "picks": [{"condition_id": "0xk", "slug": "k"}]}]}, {})
        blobs.put_json(api, "site:kalshi/open.json", {"days": [{"cards": [{"id": "kalshi:fed"}]}]}, {})
        sync.catalog(api, **paths)
        body = api.other[-1][2]
        assert [r["condition_id"] for r in body["closed"]] == ["0xa", "0xk"]
        assert [r["story"] for r in body["open"]] == ["jane roe", "kalshi:fed"]
        # Kalshi's lists not read: nothing is sent, so its rows are not dropped
        api.other.clear()
        api.fail_next(503, "server", method="GET", path="kalshi")
        sync.catalog(api, **paths)
        assert api.other == [] and "Kalshi's lists could not be read" in text.getvalue()


def test_a_client_can_wait_longer():
    """The state's commands (watchlist.state) retry for about 14 minutes, so a short outage never costs a run."""
    from watchlist import state as S
    waits = []
    answers = [requests.ConnectionError("down")] * len(S.PATIENT_WAITS) + [(200, {"ok": True})]
    c = sync.Client("https://api.example/", TOKEN, session=FakeSession(answers), sleep=waits.append,
                    retry_waits=S.PATIENT_WAITS)
    assert c.request("GET", "/api/job/blobs/state") == {"ok": True} and waits == list(S.PATIENT_WAITS)
    assert 13 * 60 <= sum(S.PATIENT_WAITS) <= 15 * 60
    with env(WATCHLIST_API_URL="https://api.example", WATCHLIST_JOB_TOKEN=TOKEN):
        assert sync.client().retry_waits == sync.RETRY_WAITS
        assert sync.client(S.PATIENT_WAITS).retry_waits == S.PATIENT_WAITS
    asked = []
    real = sync.client
    sync.client = lambda *a: asked.append(a) or None
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            for cmd in (["pull", "--db", ":memory:"], ["push", "--db", ":memory:"]):
                assert S.main(cmd) in (2, 3)
    finally:
        sync.client = real
    assert asked == [(S.PATIENT_WAITS,)] * 2


# ── the site's watchlist: a watched market that closed goes to the main page ─

def gm(cid, question, end, result=None, closed_at=None, event="e1", vol=50_000):
    """A Gamma market: open with no closed_at; once closed, result "Yes" or "No", "50-50" (resolved with no
    winner) or "pending" (closed, not resolved yet)."""
    m = {"conditionId": cid, "question": question, "slug": f"m-{cid[2:]}", "endDate": end, "volumeNum": vol,
         "outcomes": '["Yes", "No"]', "events": [{"id": event, "slug": f"ev-{event}", "title": "T"}]}
    if closed_at is None:
        return dict(m, closed=False, outcomePrices='["0.4", "0.6"]')
    prices = {"Yes": '["1", "0"]', "No": '["0", "1"]', "50-50": '["0.5", "0.5"]', "pending": '["0.97", "0.03"]'}
    return dict(m, closed=True, closedTime=closed_at, outcomePrices=prices[result],
                umaResolutionStatus="proposed" if result == "pending" else "resolved")


D13, D14, D15 = "2026-11-13 12:08:10.08+00", "2026-11-14 17:50:42.09+00", "2026-11-15 09:00:00+00"


def test_a_watched_card_sends_the_market_it_is_about():
    choose = sync.watched_choice
    ids = lambda m: m and m["conditionId"]  # noqa: E731
    # one market: its result, whichever way it went; still open, closed with no clear result (a 50-50
    # resolution, or not resolved yet): it waits
    yes = gm("0x1", "Will Acme be sold?", "2026-12-01", "Yes", D14)
    no = gm("0x1", "Will Acme be sold?", "2026-12-01", "No", D14)
    assert ids(choose([yes])) == "0x1" and ids(choose([no])) == "0x1"
    for waits in ([gm("0x1", "Will Acme be sold?", "2026-12-01")], [gm("0x1", "Q?", "2026-12-01", "50-50", D14)],
                  [gm("0x1", "Q?", "2026-12-01", "pending", D14)], []):
        assert choose(waits) is None
    # a date ladder (Lutnick, 2026-11-14): November 13 passed with nothing happening while November 30 and
    # December 31 are open, and an outcome of another event split into the story is open too: the card goes on
    lutnick = [gm("0x13", "Howard Lutnick out by November 13?", "2026-11-14", "No", D13),
               gm("0x30", "Howard Lutnick out by November 30?", "2026-12-01"),
               gm("0x31", "Howard Lutnick out by December 31?", "2027-01-01"),
               gm("0xaa", "Will Howard Lutnick leave the Trump administration before 2027?", "2027-01-01",
                  event="e2")]
    assert choose(lutnick) is None
    # ...he leaves: the dates from November 30 resolve Yes on the same news; the shortest date is the real event
    # (the closed list's ladder rule: the same pick, so its Recently closed card follows it)
    left = lutnick[:1] + [gm(m["conditionId"], m["question"], m["endDate"], "Yes", D15, m["events"][0]["id"])
                          for m in lutnick[1:3]] + lutnick[3:]
    assert ids(choose(left)) == "0x30"
    from watchlist import upsets as up
    assert [m["conditionId"] for m in up.ladder_choice(left[:3])[0]] == ["0x30"]
    # ...and the split outcome of the other event too, on the same day: the most money traded, as the closed list
    # counts markets settled by the same news once
    both = left[:3] + [gm("0xaa", lutnick[3]["question"], "2027-01-01", "Yes", D15, "e2", vol=900_000)]
    assert ids(choose(both)) == "0xaa"
    # two that came true at once: the person named, not the "No new person" market, however much more it traded
    new = [gm("0x40", "Will No new person be the next Press Secretary before 2029?", "2027-01-01", "No", D15,
              vol=900_000),
           gm("0x41", "Will Mike Waltz be the next Press Secretary before 2029?", "2027-01-01", "Yes", D15)]
    assert ids(choose(new)) == "0x41"
    # every date passed with nothing happening: once the last one has closed, its market (the card's final
    # answer); while one is still open, it waits; the last one without a clear result waits too
    nothing = [gm("0x13", "Acme deal by November 13?", "2026-11-14", "No", D13),
               gm("0x14", "Acme deal by November 14?", "2026-11-15", "No", D14)]
    assert ids(choose(nothing)) == "0x14" and choose(nothing + [gm("0x15", "Acme deal by Dec?", "2026-12-31")]) is None
    assert choose(nothing[:1] + [gm("0x14", "Acme deal by November 14?", "2026-11-15", "pending", D14)]) is None
    # "continues through": No means it happened, so the shortest date that resolved No
    truce = [gm("0x8", "US x Iran ceasefire continues through November 8?", "2026-11-09", "No", D14),
             gm("0x9", "US x Iran ceasefire continues through November 30?", "2026-12-01", "No", D14)]
    assert ids(choose(truce)) == "0x8"
    # an event where exactly one outcome wins (Eurovision Asia's jury winner, 2026-11-14): the winner, whatever
    # closed when
    jury = [gm(f"0x{i}", f"Will {c} be the jury winner?", "2026-11-15", "Yes" if c == "the Philippines" else "No",
               "2026-11-14 17:58:37+00" if c == "the Philippines" else D14) for i, c in
            enumerate(("Vietnam", "Thailand", "the Philippines", "Laos"), 1)]
    assert ids(choose(jury)) == "0x3"
    # the closed list's $10,000 floor first: a thin date that resolved Yes yields to one over it
    thin = [gm("0x1", "Acme deal by November 13?", "2026-11-14", "Yes", D14, vol=900),
            gm("0x2", "Acme deal by November 30?", "2026-12-01", "Yes", D14)]
    assert ids(choose(thin)) == "0x2" and ids(choose(thin[:1])) == "0x1"
    # what it sends: the closed pick's fields, from Polymarket's own
    req = sync.watched_request(left[1])
    assert req == {"condition_id": "0x30", "slug": "m-30", "question": "Howard Lutnick out by November 30?",
                   "url": "https://polymarket.com/event/ev-e1", "winner": "Yes", "closed": "2026-11-15T09:00:00+00:00",
                   "day": "2026-11-15"}


def test_a_watched_card_is_looked_up_by_its_events_and_split_outcomes():
    from pipeline import polymarket_api
    conn = store.connect(":memory:")
    base = {"place": "stays", "label": "listed", "listed_since": "2026-11-12"}
    store.save_open_day(conn, "2026-11-12", "updated", "2026-11-12T04:00:00Z",
                        [dict(base, id="lutnick", event_ids=["326604"], slugs=["ev-326604", "m-13", "m-30"]),
                         dict(base, id="other", event_ids=[], slugs=["solo"])])
    # the next day's card lists another outcome split into the story, and the events' own slugs again
    store.save_open_day(conn, "2026-11-13", "updated", "2026-11-13T04:00:00Z",
                        [dict(base, id="lutnick", event_ids=["326604", "404"], slugs=["ev-326604", "m-30", "leave",
                                                                                     "gone"])])
    assert store.open_story_idents(conn, "lutnick") == (["326604", "404"], ["ev-326604", "m-13", "m-30", "leave",
                                                                            "gone"])
    assert store.open_story_idents(conn, "nobody") == ([], [])
    asked = []

    def event(eid):
        asked.append(("event", eid))
        if eid == "404":
            raise polymarket_api.PolymarketAPIError("HTTP 404", status=404)
        return {"id": eid, "slug": "ev-326604", "title": "Lutnick out by...?",
                "markets": [{"conditionId": "0x13", "slug": "m-13"}, {"conditionId": "0x30", "slug": "m-30"},
                            {"conditionId": "0x31", "slug": "m-31"}]}

    def market(slug):
        asked.append(("market", slug))
        if slug == "gone":
            raise ValueError("Market not found on Gamma: gone")
        return {"conditionId": "0xaa", "slug": slug, "events": [{"id": "73897", "slug": "who-will-leave"}]}

    with captured() as text:
        got = sync.story_markets(conn, "lutnick", fetch_event=event, fetch_market=market)
    # every market of its event (December 31 too, which no card listed), the split outcome by its slug alone,
    # each event's slug on its markets (the link); an event or a market Polymarket no longer has is left out
    assert [m["conditionId"] for m in got] == ["0x13", "0x30", "0x31", "0xaa"]
    assert asked == [("event", "326604"), ("event", "404"), ("market", "leave"), ("market", "gone")]
    assert got[0]["events"] == [{"id": "326604", "slug": "ev-326604", "title": "Lutnick out by...?"}]
    assert got[3]["events"][0]["slug"] == "who-will-leave" and "no longer has its event 404" in text.getvalue()
    assert sync.story_markets(conn, "nobody", fetch_event=event, fetch_market=market) == []
    # Polymarket not answering raises (the story waits for the next run)
    def down(eid):
        raise polymarket_api.PolymarketAPIError("gave up on /events after 4 attempts", status=503)
    try:
        sync.story_markets(conn, "lutnick", fetch_event=down, fetch_market=market)
        raise AssertionError("not raised")
    except polymarket_api.PolymarketAPIError:
        pass


def test_a_market_pasted_as_a_link_is_watched_by_its_own_slug():
    conn = store.connect(":memory:")
    slug = "trump-vetoes-epstein-files-transparency-act-ii-by-december-31-2026"
    assert sync.link_slug(f"link:{slug}") == slug
    for not_link in ("lutnick", "link:", "link:Bad Slug", "link:-x", f"links:{slug}", None):
        assert sync.link_slug(not_link) is None
    asked = []

    def event(eid):
        raise AssertionError("a link story has no event to read")

    def market(s):
        asked.append(s)
        if s == "gone":
            raise ValueError("Market not found on Gamma: gone")
        return gm("0x" + "01e160b39dfd114b9a700c0df25eb5aa5a" + "0" * 30, "Trump vetoes it?", "2027-01-01")

    got = sync.story_markets(conn, f"link:{slug}", fetch_event=event, fetch_market=market)
    assert asked == [slug] and [m["question"] for m in got] == ["Trump vetoes it?"]
    # still open: it waits; Polymarket no longer has it: nothing to send, the story waits too
    assert sync.watched_choice(got) is None
    with captured() as text:
        assert sync.story_markets(conn, "link:gone", fetch_event=event, fetch_market=market) == []
    assert "no longer has its market gone" in text.getvalue()
    # closed and resolved as a v2 market resolves (resolutionStatus, no UMA record): it is sent, Yes its winner
    v2 = dict(gm("0x01e1", "Trump vetoes it?", "2027-01-01", "Yes", "2026-12-17 06:46:49.347041+00"),
              umaResolutionStatus=None, resolutionStatus="resolved", version="v2")
    assert sync.watched_choice([v2]) is v2
    req = sync.watched_request(v2)
    assert req["winner"] == "Yes" and req["day"] == "2026-12-17" and req["url"] == "https://polymarket.com/event/ev-e1"


class RequestsApi(FakeApi):
    """The fake API, also holding the requests with the Worker's rules: POST /api/job/requests records each market
    sent as approved once (one there already is left as it is) and answers with their rows."""

    def __init__(self, rows=()):
        super().__init__(now=NOW)
        self.rows = {r["condition_id"]: dict(r) for r in rows}

    def request(self, method, path, body=None):
        got = super().request(method, path, body)          # records the call, raises a fail_next
        if (method, path) == ("POST", "/api/job/requests"):
            for r in body["requests"]:
                self.rows.setdefault(r["condition_id"], dict(r, status="approved", name=None, note=None,
                                                             requested_at=self.now, decided_at=self.now, done_at=None))
            return {"requests": [copy.deepcopy(self.rows[r["condition_id"]]) for r in body["requests"]], "skipped": []}
        return got


def test_the_daily_run_sends_the_watched_markets_that_closed():
    from pipeline import polymarket_api
    closed = {"won": [gm("0xa1", "Will Acme be sold?", "2026-12-01", "Yes", D14)],
              "lost": [gm("0xb1", "Acme deal by November 13?", "2026-11-14", "No", D13),
                       gm("0xb2", "Acme deal by November 14?", "2026-11-15", "No", D14)],
              "ladder": [gm("0xc1", "Globex out by November 13?", "2026-11-14", "No", D13),
                         gm("0xc2", "Globex out by November 30?", "2026-12-01")],
              "pending": [gm("0xd1", "Will Initech merge?", "2026-11-14", "pending", D14)],
              "main": [gm("0xe1", "Will Hooli be sold?", "2026-11-14", "Yes", D14)],
              "added": [gm("0xf1", "Will Pied Piper be sold?", "2026-11-14", "Yes", D14)],
              "failed": [gm("0x01", "Will Umbrella be sold?", "2026-11-14", "Yes", D14)],
              "same": [gm("0xa1", "Will Acme be sold?", "2026-12-01", "Yes", D14)],
              # pasted markets: one Polymarket no longer has, one resolved 50-50 (never sent), one not resolved yet
              "link:gone": [], "link:even": [gm("0x02", "Q?", "2026-11-14", "50-50", D14)],
              "link:later": [gm("0x03", "Q?", "2026-11-14", "pending", D14)]}
    looked = []

    def markets_of(story):
        looked.append(story)
        if story == "down":
            raise polymarket_api.PolymarketAPIError("gave up on /events/9 after 4 attempts", status=503)
        return copy.deepcopy(closed[story])

    stories = sorted(["won", "lost", "ladder", "pending", "main", "added", "failed", "same", "down", "link:gone",
                      "link:even", "link:later"])
    # the "failed" story's market was sent before and failed: the API leaves it as it is
    api = RequestsApi([{"condition_id": "0x01", "slug": "m-01", "name": "umbrella", "winner": "Yes",
                        "status": "failed"}])
    with tempfile.TemporaryDirectory() as tmp:
        markets = os.path.join(tmp, "markets.json")
        json.dump([{"name": "hooli", "slug": "event-x/m-e1#3", "output": "Hooli"}], open(markets, "w"))
        on_main = sync.main_page_slugs([{"name": "pied", "slug": "m-f1"}], markets)
    with captured() as text:
        rows, finished = sync.send_watched(api, stories, on_main, markets_of)
    log = text.getvalue()
    # each story looked up once; sent: the one that resolved and the dated one whose last date passed (the card's
    # final answer), once each, with the closed pick's fields
    assert looked == stories
    sends = [b for m, p, b in api.log if (m, p) == ("POST", "/api/job/requests")]
    assert len(sends) == 1 and [r["condition_id"] for r in sends[0]["requests"]] == ["0x01", "0xb2", "0xa1"]
    assert sends[0]["requests"][2] == sync.watched_request(closed["won"][0])
    assert {r["condition_id"]: r["status"] for r in rows} == {"0x01": "failed", "0xb2": "approved", "0xa1": "approved"}
    # the stories done with: sent before and failed for good, on the main page already (markets.json's and
    # the added ones'), or a pasted market gone or resolved 50-50; the ones sent now (approved: an add that
    # stops part way is sent again the next day), the open ladder, the ones not resolved yet and
    # the one Polymarket did not answer for wait for the next day's look
    assert sorted(finished) == ["added", "failed", "link:even", "link:gone", "main"]
    assert "the watched market 'down' could not be looked up" in log and "looked up again next run" in log
    assert "12 watched, 3 closed with a result to send to the main page, 4 on it already or never to be sent, 3 still " \
           "open" in log
    # the API not taking them: nothing is done with, and the next daily run sends them
    api = RequestsApi()
    api.fail_next(503, "server", method="POST", path="/api/job/requests")
    with captured() as text:
        assert sync.send_watched(api, ["won"], set(), markets_of) == ([], [])
    assert "the next daily run sends them" in text.getvalue()


def km(ticker, result=None, **kw):
    """Kalshi's own market row, its event the ticker's first two parts: open, or with result "yes", "no" or "even"
    settled that way, or "pending" (closed, not settled yet)."""
    m = {"ticker": ticker, "event_ticker": "-".join(ticker.split("-")[:2]), "title": f"Will {ticker} happen?",
         "yes_sub_title": "", "status": "active", "volume_fp": "50000.00", "close_time": "2027-01-01T00:00:00Z",
         "yes_bid_dollars": "0.4000", "yes_ask_dollars": "0.6000", **kw}
    if result == "pending":
        m["status"] = "determined"
    elif result:
        m.update(status="finalized", settlement_ts="2026-11-14T17:50:42Z",
                 settlement_value_dollars={"yes": "1.0000", "no": "0.0000", "even": "0.5000"}[result])
    return m


@contextlib.contextmanager
def kalshi(markets, down=False):
    """polymarket_api.get_json answering Kalshi's addresses for these market rows; a Polymarket address fails."""
    rows = {m["ticker"]: m for m in markets}

    def get_json(url, params=None, **kw):
        assert url.startswith(kalshi_api.KALSHI_API), url
        if down:
            raise polymarket_api.PolymarketAPIError("HTTP 503", status=503)
        parts, params = url[len(kalshi_api.KALSHI_API):].strip("/").split("/"), params or {}
        if parts == ["markets"]:
            return {"markets": [m for m in rows.values() if m["event_ticker"] == params["event_ticker"]]}
        if parts == ["historical", "markets"]:
            return {"markets": []}
        if parts[0] == "markets" and parts[1] in rows:
            return {"market": rows[parts[1]]}
        if parts[0] == "events" and any(m["event_ticker"] == parts[1] for m in rows.values()):
            return {"event": {"event_ticker": parts[1], "series_ticker": "KXFOO", "title": "T",
                              "mutually_exclusive": True}}
        if parts[0] == "series":
            return {"series": {"ticker": "KXFOO", "title": "Foo", "categories": ["Politics"]}}
        raise polymarket_api.PolymarketAPIError("HTTP 404", status=404)

    orig = polymarket_api.get_json
    polymarket_api.get_json = get_json
    try:
        yield
    finally:
        polymarket_api.get_json = orig


def test_more_watched_markets_than_one_call_takes():
    api, n = RequestsApi([]), sync.SEND_MAX + 1
    closed = {f"s{i:03}": [gm(f"0x{i:x}", f"Will {i} be sold?", "2026-11-14", "Yes", D14)] for i in range(n)}
    with captured():
        rows, _ = sync.send_watched(api, sorted(closed), set(), closed.get)
    assert len(rows) == sync.SEND_MAX                               # the last one goes with the next daily run


def test_kalshis_watched_markets_are_looked_up_on_kalshi():
    assert sync.link_slug("link:kalshi:kxfoo-27jan01-t3.5") == "kxfoo-27jan01-t3.5"
    for not_link in ("link:kxfoo-27jan01-t3.5", "link:kalshi:KXFOO", "link:kalshi:", "kalshi:fed"):
        assert sync.link_slug(not_link) is None
    conn = store.connect(":memory:")
    base = {"place": "stays", "label": "listed", "listed_since": "2026-11-12"}
    store.save_open_day(conn, "2026-11-12", "updated", "2026-11-12T04:00:00Z", [
        dict(base, id="won", event_ids=["KXWON-1", "KXNONE-1"], slugs=["kxwon-1", "kxwon-1-a"]),
        dict(base, id="split", event_ids=[], slugs=["kxsplit-1-b", "kxgone-1-a"]),
        # its loser is settled, the other outcome not yet: that one may be the winner
        dict(base, id="half", event_ids=["KXHALF-1"], slugs=["kxhalf-1"])])
    rows = [km("KXWON-1-A", "no"), km("KXWON-1-B", "yes"), km("KXSPLIT-1-B", "yes"), km("KXHALF-1-A", "no"),
            km("KXHALF-1-B", "pending"), km("KXFOO-27JAN01-T3.5", "yes"), km("KXOPEN-1-A"),
            km("KXPEND-1-A", "pending"), km("KXEVEN-1-A", "even")]
    stories = ["won", "split", "half", "link:kalshi:kxfoo-27jan01-t3.5", "link:kalshi:kxopen-1-a",
               "link:kalshi:kxpend-1-a", "link:kalshi:kxeven-1-a", "link:kalshi:kxgone-1-a"]
    api = RequestsApi()
    markets_of = lambda s: sync.story_markets(conn, s, "kalshi")  # noqa: E731
    with kalshi(rows), captured() as text:
        _, finished = sync.send_watched(api, stories, set(), markets_of)
    sent = [b for m, p, b in api.log if (m, p) == ("POST", "/api/job/requests")][0]["requests"]
    assert [(r["slug"], r["winner"], r["day"]) for r in sent] == [
        ("kxwon-1-b", "Yes", "2026-11-14"), ("kxsplit-1-b", "Yes", "2026-11-14"),
        ("kxfoo-27jan01-t3.5", "Yes", "2026-11-14")]
    assert all(r["condition_id"] == kalshi_api.condition_id(r["slug"].upper())
               and r["url"].startswith("https://kalshi.com/markets/kxfoo/") for r in sent)
    # the ones sent are approved, not done with yet; a pasted market settled with no winner, or gone, is
    assert finished == ["link:kalshi:kxeven-1-a", "link:kalshi:kxgone-1-a"]
    assert "Kalshi no longer has its event KXNONE-1" in text.getvalue()
    assert "Kalshi no longer has its market kxgone-1-a" in text.getvalue() and "Polymarket" not in text.getvalue()
    for story in ("won", "split"):                                       # an outage is not a market gone
        try:
            with kalshi(rows, down=True):
                markets_of(story)
            raise AssertionError("not raised")
        except polymarket_api.PolymarketAPIError:
            pass


def test_a_number_questions_hardest_step_is_sent_once_all_have_settled():
    def step(n, result=None, kind="greater_or_equal", **kw):
        limit = {"cap_strike": n} if kind == "less" else {"floor_strike": n}
        m = km(kw.pop("ticker", f"KXAWARDS-1-{n}"), result, strike_type=kind, **limit, **kw)
        return kalshi_api.as_market(m, {"series_ticker": "KXAWARDS"}, {})

    choose = lambda ms: (sync.watched_choice(ms) or {}).get("slug")  # noqa: E731
    one, three, five = step(1, "yes", volume_fp="900000.00"), step(3, "yes"), step(5, "no")
    assert choose([one, three, five]) == "kxawards-1-3"
    # a step still open, or closed and not settled, may be the harder one that comes true
    assert choose([one, three, step(5)]) is None and choose([one, step(3, "pending"), five]) is None
    # one settled with no winner is settled; the closed list's floor comes first, as for any other market
    assert choose([one, three, step(5, "even")]) == "kxawards-1-3"
    assert choose([one, step(3, "yes", volume_fp="200.00"), five]) == "kxawards-1-1"
    # "Below 36", "Below 30": the lower the harder
    assert choose([step(36, "yes", "less"), step(30, "yes", "less"), step(25, "no", "less")]) == "kxawards-1-30"
    # a ladder of dates for one number goes by its dates, as before: the first that came true, at once
    assert choose([step(100, "yes", ticker="KXAWARDS-1-JUN"), step(100, ticker="KXAWARDS-1-DEC")]) == "kxawards-1-jun"


if __name__ == "__main__":
    run_checks(globals())
