#!/usr/bin/env python3
"""
watchlist.pairs, offline: stand-in exchange answers and a stand-in Gemini client.

    python3 tests/test_pairs.py
"""
import contextlib
import io
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_backend_fakeworker as F  # noqa: E402
from helpers import run_checks  # noqa: E402
from pipeline import kalshi_api, polymarket_api  # noqa: E402
from backend import site  # noqa: E402
from watchlist import ai, blobs, pairs, sync  # noqa: E402


class Client:
    """Picks the series whose titles are in `series`, then `choice`: a candidate's question, or a number."""

    def __init__(self, choice, series=(), same_event=True):
        self.choice, self.series, self.same, self.prompts = choice, series, same_event, []

    def generate(self, prompt, schema=None):
        self.prompts.append(prompt)
        numbered = dict(line.split(". ", 1)[::-1] for line in prompt.splitlines() if line[:1].isdigit())
        if "series" in schema["properties"]:
            answer = {"series": [int(numbered[t]) for t in self.series]}
        else:
            n = int(numbered[self.choice]) if isinstance(self.choice, str) else self.choice
            answer = {"choice": n, "same_event": self.same, "difference": "other fine print"}
        return json.dumps(answer), "stand-in", {}


def series(**titles):
    titles["KXZ"] = "Something else"          # a word in every title weighs nothing: never one series alone
    return {t: {"title": title, "categories": ["Politics"], "frequency": "custom"} for t, title in titles.items()}


def kmarket(ticker, question, result=None, close="2026-12-01T15:00:00Z", **kw):
    m = {"ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "title": question, "rules_primary": "Rules.",
         "status": "finalized" if result else "active", "result": result or "", "close_time": close,
         "volume_fp": "100", "yes_bid_dollars": "0.3700", "yes_ask_dollars": "0.3900", "last_price_dollars": "0.3800"}
    if result:
        m.update(settlement_value_dollars="1.0000" if result == "yes" else "0.0000", settlement_ts=close)
    return dict(m, **kw)


def pmarket(slug, question, result=None, end="2026-11-12T23:00:00Z", **kw):
    m = {"slug": slug, "conditionId": f"0x{slug}", "question": question, "description": "Rules.", "endDate": end,
         "outcomes": '["Yes", "No"]', "outcomePrices": '["0.37", "0.63"]', "volumeNum": 5}
    if result:
        m.update(outcomePrices='["1", "0"]' if result == "yes" else '["0", "1"]', umaResolutionStatus="resolved")
    return dict(m, **kw)


@contextlib.contextmanager
def exchanges(kalshi=(), poly=()):
    """Every series has the `kalshi` markets, every search finds the `poly` ones; yields the requests made."""
    calls, real = [], (kalshi_api.get, polymarket_api.get_json)

    def get(path, params=None, cost=100):
        calls.append(params)
        events = {m["event_ticker"]: [] for m in kalshi}
        for m in kalshi:
            events[m["event_ticker"]].append(m)
        return {"events": [{"event_ticker": e, "series_ticker": params["series_ticker"], "title": "", "markets": ms}
                           for e, ms in events.items() if e.startswith(params["series_ticker"] + "-")]}

    def get_json(url, params=None, **_):
        calls.append(params)
        return {"events": [{"id": "9", "slug": "the-event", "title": "The event", "markets": list(poly)}]}

    kalshi_api.get, polymarket_api.get_json = get, get_json
    try:
        yield calls
    finally:
        kalshi_api.get, polymarket_api.get_json = real


def test_words():
    assert pairs.words("Will OpenAI's GPT 6.3 release in June 2027?") == {"openai", "gpt", "6.3", "release"}
    assert pairs.words("Fed decrease 25 bps?") != pairs.words("Fed decrease 50 bps?")
    assert "2" in pairs.words("Will GDP decline 2 percent?")
    assert pairs.words("Out by Nov 12, 2026?") == pairs.words("Out by December 31?") == {"out"}


def test_series_named_by_the_rules():
    known = series(KXA="Jensen Huang leaves Nvidia", KXB="Who will be the next Pope?")
    market = pmarket("pope", "Will Pizzaballa lead the Church?", description="Resolves on the next Pope.")
    client = Client("Who will the next Pope be?", series=["Who will be the next Pope?"])
    with exchanges(kalshi=[kmarket("KXB-27-P", "Who will the next Pope be?")]):
        found, difference = pairs.counterpart(market, known, client)
    assert (found["ticker"], difference) == ("KXB-27-P", "other fine print")


def test_no_match():
    known, market = series(KXX="X leaves"), pmarket("x", "Will X leave?")
    for client in (Client(0), Client(2), Client(1, same_event=False)):
        with exchanges(kalshi=[kmarket("KXX-27-A", "Will X leave?")]):
            assert pairs.counterpart(market, known, client) is None
    with exchanges():
        client = Client(1)
        assert pairs.counterpart(market, known, client) is None and len(client.prompts) == 1   # nothing to judge


def test_negated_question_agrees():
    market = pmarket("x", "Will there be no new Pope by May?", result="no")
    with exchanges(kalshi=[kmarket("KXX-27-A", "Will a new Pope be named by May?", result="yes")]):
        found, _ = pairs.counterpart(market, series(KXX="New Pope"), Client("Will a new Pope be named by May?"))
    assert pairs.happened(found) is True and pairs.happened(market) is True
    assert pairs.happened(pmarket("o", "Will X leave?")) is None


def ask(day):
    return f"Will X leave before {day}, 2026?"


def swapped(steps, pick, **kw):
    market = pmarket("x", "Will X leave by November 12?", result="yes")
    markets = [kmarket(f"KXX-26-{i}", q, result, **kw) for i, (q, result) in enumerate(steps)]
    with exchanges(kalshi=markets):
        got = pairs.counterpart(market, series(KXX="X leaves"), Client(pick))
    assert got is None or got[1] == ("other fine print" if got[0]["question"] == pick else "")
    return got and got[0]["question"]


def test_one_question_several_dates():
    steps = [(ask("Dec 1"), "yes"), (ask("Nov 12"), "no"), (ask("Nov 13"), "yes")]
    assert swapped(steps, ask("Nov 12")) == ask("Nov 13")                # the same endDate on all three
    assert swapped(steps[1:2], ask("Nov 12")) is None                    # no step agrees
    assert swapped([(ask("Nov 12"), None), steps[2]], ask("Nov 12")) == ask("Nov 12")      # still open
    ladder = [("Will X be above 20?", "no"), ("Will X be above 10?", "yes")]
    assert swapped(ladder, ladder[0][0]) is None
    numbered = [(ask("Nov 12"), "no"), (ask("Nov 13"), "yes")]
    assert swapped(numbered, ask("Nov 12"), strike_type="greater", floor_strike=20) is None


def test_kalshis_ways_to_name_a_date():
    tariffs = "Will Trump's 10% tariffs on all Chinese goods end before {}?: Before {}"
    for a, b in ((tariffs.format("Mar 2025", "March"), tariffs.format("Jun 2025", "June")),
                 ("Will Ali Khamenei leave office before 2026-03-01T15:00:00.000Z?: Before March 1, 2026",
                  "Will Ali Khamenei leave office before 2026-09-01T15:00:00.000Z?: Before September 1, 2026"),
                 ("Will a deal be made this year?: Before Dec 1, 2026", "Will a deal be made before Feb 1, 2027?")):
        assert pairs._same_question({"question": a}) == pairs._same_question({"question": b}), (a, b)
    assert swapped([(tariffs.format("Mar 2025", "March"), "no"), (tariffs.format("Jun 2025", "June"), "yes")],
                   tariffs.format("Mar 2025", "March")) == tariffs.format("Jun 2025", "June")
    for a, b in (("Will X win?: Jordan", "Will X win?: Pitt"), ("Above 20 by May 1?", "Above 30 by May 1?")):
        assert pairs._same_question({"question": a}) != pairs._same_question({"question": b})


def test_a_closer_date_not_settled_yet_waits():
    late = kmarket("KXX-26-1", ask("Nov 13"), status="determined", result="yes")
    with exchanges(kalshi=[kmarket("KXX-26-0", ask("Nov 12"), "no"), late]):
        got, _ = pairs.counterpart(pmarket("x", "Will X leave by November 12?", "yes"), series(KXX="X leaves"),
                                   Client(ask("Nov 12")))
    assert got["question"] == ask("Nov 13") and pairs.happened(got) is None


def test_polymarket_steps_that_share_an_end_date():
    market = {"source": "kalshi", "question": "Will X leave before May 1, 2026?", "description": "", "endDate": "2026-05-01",
              "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]', "resolutionStatus": "resolved"}
    steps = [pmarket(d, f"X out by {d}?", r, end="2026-03-31T23:00:00Z")
             for d, r in (("March 31", "no"), ("June 30", "yes"), ("April 30", "yes"))]
    for found in (steps, steps[::-1]):
        with exchanges(poly=found):
            got, _ = pairs.counterpart(market, series(KXX="X leaves"), Client("X out by March 31?"))
        assert got["question"] == "X out by April 30?"


def test_questions_between_two_names_have_no_match():
    fight = pmarket("f", "Who will win: Jones or Gane?", "yes", outcomes='["Jones", "Gane"]')
    client = Client(1, series=["X leaves"])
    with exchanges(kalshi=[kmarket("KXX-27-A", "Will Jones win?", "yes")]):
        assert pairs.counterpart(fight, series(KXX="Jones fights"), client) is None and not client.prompts
    kalshi = {"source": "kalshi", "question": "Will Jones win?", "endDate": "2026-05-01", "outcomes": '["Yes", "No"]'}
    with exchanges(poly=[fight]):
        assert pairs.counterpart(kalshi, series(KXX="X leaves"), client) is None and not client.prompts


def test_deadline():
    m = {"source": "kalshi", "question": ask("Nov 13"), "endDate": "2026-12-01T15:00:00Z"}
    assert pairs.deadline(m) == date(2026, 11, 13)
    assert pairs.deadline(dict(m, question="Will X leave?", description="If X leaves before Jan 5, 2027, then Yes."
                               )) == date(2027, 1, 5)
    assert pairs.deadline(dict(m, question="Will X leave?")) == date(2026, 12, 1)
    assert pairs.deadline(pmarket("p", "Will X leave?")) == date(2026, 11, 12)
    assert pairs.deadline(pmarket("p", "X out by December 31?", end="2027-01-01T04:59:00Z")) == date(2026, 12, 31)
    assert pairs.deadline(pmarket("p", "Will X rule by May 45?")) == date(2026, 11, 12)
    assert pairs.deadline({}) is None


def test_polymarket_side_and_searches():
    market = {"source": "kalshi", "question": "Will Kristi Noem resign or be fired as Secretary before Apr 1, 2026?",
              "description": "Rules.", "endDate": "2026-04-01T14:00:00Z", "outcomes": '["Yes", "No"]'}
    found = [pmarket("noem", "Noem out by March 31?"), pmarket("", "Noem out?"), pmarket("q", ""),
             pmarket("c", "Noem fired?", conditionId=None)]
    client = Client("Noem out by March 31?")
    with exchanges(poly=found) as calls:
        got, _ = pairs.counterpart(market, series(KXN="Noem out"), client)
    assert len(calls) <= 5 and len(client.prompts) == 1
    assert client.prompts[0].count("Deadline:") == 2                     # the market's and the one whole candidate's
    assert pairs.side(got) == {"slug": "noem", "condition_id": "0xnoem", "question": "Noem out by March 31?",
                               "url": "https://polymarket.com/event/the-event"}
    assert pairs.side({"slug": "kxa-1", "conditionId": "0x1", "question": "Q", "source": "kalshi",
                       "url": "https://kalshi.com/markets/kxa"})["url"] == "https://kalshi.com/markets/kxa"


def test_the_name_after_the_question_mark_is_searched():
    asked = pairs._queries("Who will win the next presidential election?: Gavin Newsom", len)
    assert "Gavin Newsom" in asked and any("presidential" in q and "Gavin" in q and len(q) < 30 for q in asked), asked
    assert len(asked) <= 5


def test_prompts_hold_no_result_or_price():
    market = pmarket("x", "Will X leave?", result="yes", volumeNum=987654)
    client = Client("Will X leave soon?", series=["X leaves"])
    with exchanges(kalshi=[kmarket("KXX-27-A", "Will X leave soon?", "yes", volume_fp="876543")]):
        assert pairs.counterpart(market, series(KXX="X leaves"), client)
    assert len(client.prompts) == 2
    for prompt in client.prompts:
        for secret in ("987654", "876543", "outcomePrices", "resolved", "finalized", "[\"1\"", "1.0000"):
            assert secret not in prompt, secret


# ── the step ─────────────────────────────────────────────────────────────────

ASKED = "Will X leave soon?"


class Worker(F.FakeWorker):
    """POST /api/job/requests as well: the markets asked for are kept, each row answered with `status`."""

    def __init__(self):
        super().__init__()
        self.asked, self.status, self.kalshi = [], "approved", True
        self.decided = None                             # when an earlier request was made, for a row already there

    def request(self, method, path, body=None):
        if path == "/api/job/requests" and not self.fail.get(path):
            self.asked += body["requests"]
            if self.status == "skipped":
                return {"requests": [], "skipped": ["requests[0].url must be an https:// link."]}
            rows = [{"condition_id": r["condition_id"], "status": self.status, "decided_at": self.decided or self.now()}
                    for r in body["requests"]]
            return {"requests": rows, "skipped": []}
        return super().request(method, path, body)

    def page(self, name, m, slug=None):
        entry = {"name": name, "slug": slug or m.get("slug") or m["ticker"].lower()}
        if "ticker" in m:
            entry["source"] = "kalshi"
        cid = m.get("conditionId") or kalshi_api.condition_id(m["ticker"])
        blobs.put_json(self.blobs, f"market:{name}", {}, {"entry": entry, "condition_id": cid})
        return cid

    def pairs(self):
        f = pairs.File(self)
        return {"pairs": f.pairs, "checked": f.checked}


@contextlib.contextmanager
def world(client, poly=(), kalshi=(), down=()):
    """Both exchanges holding these markets (yields the two dicts, to change them), and `client` as Gemini's."""
    p, k = {m["slug"]: m for m in poly}, {m["ticker"]: m for m in kalshi}

    def read(found, key):
        if key in down:
            raise polymarket_api.PolymarketAPIError("HTTP 503", status=503)
        if key not in found:
            raise ValueError(f"no market {key!r}")
        return found[key]

    real = ai.Client, kalshi_api.load_series, kalshi_api.fetch_market, polymarket_api.fetch_market
    ai.Client = lambda **_: client
    kalshi_api.load_series = lambda ticker=None: series(KXX="X leaves")
    kalshi_api.fetch_market = lambda t: kalshi_api.as_market(read(k, t.upper()), {"series_ticker": "KXX"}, {})
    polymarket_api.fetch_market = lambda slug: read(p, slug)
    try:
        with exchanges(kalshi=list(k.values()), poly=list(p.values())), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            yield p, k
    finally:
        ai.Client, kalshi_api.load_series, kalshi_api.fetch_market, polymarket_api.fetch_market = real


def find(w, name=None, late_s=0):
    """One pairs.find job, from an add (name) or from the daily run: what its first claim sent."""
    rid = w.add_run("add", f"c:{len(w.runs)}")
    for j in w.jobs.values():
        if j["run_id"] == rid:
            j["state"] = "done"
    w._insert(rid, "pairs.find", "0", {"name": name} if name else {}, [])
    before = len(w.completes)
    F.serve(w, "model", late_s=late_s)
    return w.completes[before]


P = pmarket("x", "Will X leave?", result="yes")
K = kmarket("KXX-27-A", ASKED, "yes")
PCID, KCID = "0xx", kalshi_api.condition_id("KXX-27-A")


def test_a_settled_match_is_sent_once():
    w, client = Worker(), Client(ASKED, series=["X leaves"])
    w.page("xp", P)
    with world(client, [P], [K]):
        assert find(w, "xp")["outcome"] == "done"
        [pair] = w.pairs()["pairs"]
        assert (pair["kalshi"]["slug"], pair["kalshi"]["condition_id"]) == ("kxx-27-a", KCID)
        assert pair == {"polymarket": pairs.side(P), "kalshi": pair["kalshi"], "match": "kalshi",
                        "happened": True, "difference": "other fine print", "waiting": True, "added": True}
        assert [(r["condition_id"], r["winner"], r["slug"]) for r in w.asked] == [(KCID, "Yes", "kxx-27-a")]
        w.page("xk", K)
        asked = len(client.prompts)
        got = find(w, "xk")                                           # the match's own add
        assert got["outcome"] == "done" and not got["children"]
        assert "waiting" not in w.pairs()["pairs"][0] and len(client.prompts) == asked and len(w.asked) == 1
        assert find(w)["outcome"] == "done" and len(w.asked) == 1


def test_an_open_match_waits():
    for result, sent in (("yes", 1), ("no", 0)):
        w = Worker()
        w.page("xp", P)
        open_ = kmarket("KXX-27-A", ASKED)
        with world(Client(ASKED, series=["X leaves"]), [P], [open_]) as (_, k):
            find(w, "xp")
            k["KXX-27-A"] = dict(open_, status="determined", result=result)
            find(w)
            assert w.pairs()["pairs"][0]["waiting"] and not w.asked
            k["KXX-27-A"] = kmarket("KXX-27-A", ASKED, result)
            find(w)
        doc = w.pairs()
        assert (len(w.asked), len(doc["pairs"])) == (sent, sent)
        assert doc["checked"] == ([] if sent else [PCID])


def test_a_pair_that_goes():
    def waiting(k=kmarket("KXX-27-A", ASKED)):
        w = Worker()
        w.page("xp", P)
        with world(Client(ASKED, series=["X leaves"]), [P], [k]):
            find(w, "xp")
        return w

    # a visitor adds the match after it closed with the other result
    w = waiting()
    w.page("xk", K)
    with world(Client(0), [P], [kmarket("KXX-27-A", ASKED, "no")]):
        find(w, "xk")
    assert w.pairs()["pairs"] == [] and sorted(w.pairs()["checked"]) == sorted([PCID, KCID]) and not w.asked
    # the first market taken off while its match is open: nothing is sent, even once it has closed
    w = waiting()
    blobs.delete(w.blobs, "market:xp")
    with world(Client(0), [P], [K]):
        find(w)
    assert w.pairs()["pairs"] == [] and sorted(w.pairs()["checked"]) == sorted([PCID, KCID]) and not w.asked
    # the match gone from its site, or paid out 50-50
    for now in ([], [kmarket("KXX-27-A", ASKED, "scalar", settlement_value_dollars="0.5000")]):
        w = waiting()
        with world(Client(0), [P], now):
            find(w)
        assert w.pairs()["pairs"] == [] and w.pairs()["checked"] == [PCID] and not w.asked, now


def test_a_step_stopped_before_the_send():
    w = Worker()
    w.page("xp", P)
    w.fail["/api/job/requests"] = [sync.ApiError(400, "bad_request")]      # one the client does not send again
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        assert find(w, "xp")["outcome"] == "error"
        assert w.pairs()["pairs"][0]["waiting"] and not w.asked
        find(w)
    assert len(w.asked) == 1 and w.pairs()["pairs"][0]["added"]


def test_a_failed_add_is_not_sent_again():
    w = Worker()
    w.status = "failed"
    w.page("xp", P)
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        find(w, "xp")
        find(w)
    assert len(w.asked) == 1 and not {"waiting", "added"} & set(w.pairs()["pairs"][0])
    # approved first, as the Super Bowl song is: too large, known only to its own add
    w = Worker()
    w.page("xp", P)
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        find(w, "xp")
        assert w.pairs()["pairs"][0]["added"]
        w.status, w.decided = "failed", 1
        find(w)
    assert not {"waiting", "added"} & set(w.pairs()["pairs"][0])


def test_a_visitors_own_add_is_not_the_pairs():
    w = Worker()
    w.page("xp", P)
    w.decided = 1                                                   # the match's request was there before
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        find(w, "xp")
    assert w.pairs()["pairs"][0]["waiting"] and "added" not in w.pairs()["pairs"][0]


def test_an_add_still_on_its_way_the_next_day_stays_the_pairs():
    w = Worker()
    w.page("xp", P)
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        find(w, "xp")
        w.decided = 1                                               # the row now answers with yesterday's time
        find(w)
    assert w.pairs()["pairs"][0]["added"] and w.pairs()["pairs"][0]["waiting"]


def test_a_match_the_api_refuses_is_noted():
    w = Worker()
    w.status = "skipped"
    w.page("xp", P)
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        assert "refused the match" in find(w)["run_meta"]["problems"][0]
    assert w.pairs()["pairs"][0]["waiting"] and "added" not in w.pairs()["pairs"][0]


def test_an_rm_during_the_step_stops_the_send():
    w = Worker()
    w.page("xp", P)
    with world(Client(ASKED, series=["X leaves"]), [P], [kmarket("KXX-27-A", ASKED)]) as (_, k):
        find(w)                                                     # open: the pair waits
        k["KXX-27-A"] = K
        real = kalshi_api.fetch_market

        def meanwhile(ticker):
            kalshi_api.fetch_market = real
            assert command(w, "rm", "x")[0] == 0
            return real(ticker)
        kalshi_api.fetch_market = meanwhile
        got = find(w)
    assert (got["outcome"], got["reason"]) == ("later", "state_moved") and not w.asked and not w.pairs()["pairs"]


class Fails:
    """A Gemini client that raises `error` on its first request, then picks nothing."""

    def __init__(self, error):
        self.error, self.calls = error, 0

    def generate(self, prompt, schema=None):
        self.calls += 1
        if self.calls == 1 and self.error:
            raise self.error
        return json.dumps({"series": []} if "series" in schema["properties"] else
                          {"choice": 0, "same_event": False, "difference": ""}), "stand-in", {}


def test_errors():
    a, b = pmarket("a", "Will X leave?", "yes"), pmarket("b", "Will X leave now?", "yes")
    stops = (ai.GeminiError("refused key", status=403), ai.GeminiError("no key", config=True),
             ai.GeminiError("quota: requests per day", status=429))
    own = (ai.GeminiError("bad prompt", status=400, refused=True), ValueError("not JSON"), KeyError("choice"))
    later = ((ai.GeminiError("busy", status=503), (), "model_busy"), (None, ("a",), "polymarket_down"))

    def run(error, down=(), name=None):
        w = Worker()
        w.page("xa", a)
        w.page("xb", b)
        client = Fails(error)
        with world(client, [a, b], [K], down=down):
            got = find(w, name)
        assert got["pause_lane_until"] is None
        return got, w.pairs()["checked"]

    for error, down, reason in later:
        got, checked = run(error, down, "xa")
        assert (got["outcome"], got["reason"], checked) == ("later", reason, []), got
        got, checked = run(error, down)                          # noted, and the other market goes on
        assert (got["outcome"], checked) == ("done", ["0xb"]) and got["run_meta"]["problems"], got
    for name, left in (("xa", []), (None, [])):
        for error in stops:
            got, checked = run(error, name=name)
            assert (got["outcome"], checked) == ("done", left), (error, got)
    for error in own:
        assert run(error, name="xa")[0]["outcome"] == "done"
    assert run(None, name="xa")[1] == ["0xa"]                    # from an add: its own market only
    for error in own:
        got, checked = run(error)
        assert (got["outcome"], checked) == ("done", ["0xb"]) and got["run_meta"]["problems"], (error, got)
    got, checked = run(None, down=("gone",))
    assert checked == ["0xa", "0xb"]


class Step:
    """A step context with `left` seconds at each look."""

    kalshi = True

    def __init__(self, api, *left, cursor=None):
        self.api, self.job, self.cursor, self.left = api, {"input": {}}, cursor, iter(left).__next__

    def now(self):
        return 1_800_000_000

    def meta(self, **kv):
        pass

    def partial(self, cursor):
        return "partial", cursor

    def done(self):
        return "done", None


def test_nothing_is_looked_up_with_kalshi_off():
    w = Worker()
    w.kalshi = False
    w.page("xp", P)
    client = Client(ASKED, series=["X leaves"])
    with world(client, [P], [K]):
        assert find(w, "xp")["outcome"] == "done" == find(w)["outcome"]
    assert not client.prompts and not w.asked and blobs.head(w.blobs, pairs.FILE) is None


def test_gemini_sees_the_date_a_question_names():
    client = Client(ask("Nov 13"), series=["X leaves"])            # both with the same endDate, as Kalshi settles them
    steps = [kmarket(f"KXX-26-{i}", ask(day), "yes") for i, day in enumerate(("Nov 13", "Dec 1"))]
    with exchanges(kalshi=steps):
        pairs.counterpart(pmarket("x", "Will X leave by November 12?", "yes"), series(KXX="X leaves"), client)
    short = client.prompts[1].split("CANDIDATES")[1]
    assert [line.strip() for line in short.splitlines() if "Deadline" in line] == ["Deadline: 2026-11-13",
                                                                                  "Deadline: 2026-12-01"]


def test_a_step_out_of_time_goes_on_next_claim():
    w = Worker()
    w.page("xa", pmarket("a", "Will X leave?", "yes"))
    w.page("xb", pmarket("b", "Will X leave now?", "yes"))
    markets = [pmarket("a", "Will X leave?", "yes"), pmarket("b", "Will X leave now?", "yes")]
    with world(Fails(ValueError("not JSON")), markets, [K]):
        outcome, cursor = pairs.find(Step(w, 200, 129))            # the first market fails, no time for the second
        assert (outcome, cursor, w.pairs()["checked"]) == ("partial", {"seen": ["0xa"]}, [])
        assert pairs.find(Step(w, 200, cursor=cursor))[0] == "done"     # the failed one is not asked again
    assert w.pairs()["checked"] == ["0xb"]


def test_three_in_a_row_down_end_the_day():
    w, names = Worker(), "abcde"
    markets = [pmarket(n, "Will X leave?", "yes") for n in names]
    for m in markets:
        w.page(f"x{m['slug']}", m)
    with world(Fails(None), markets, [K], down=("a", "b", "c")):
        assert find(w)["outcome"] == "done" and w.pairs()["checked"] == []
    with world(Fails(None), markets, [K], down=("a", "c", "d")):
        find(w)
    assert w.pairs()["checked"] == ["0xb", "0xe"]


def test_a_new_pair_is_kept_when_its_match_cannot_be_read():
    w, client = Worker(), Client(ASKED, series=["X leaves"])
    w.page("xp", P)
    with world(client, [P], [K], down=("KXX-27-A",)):
        assert find(w, "xp")["reason"] == "polymarket_down" and w.pairs()["pairs"][0]["waiting"]
    asked = len(client.prompts)
    with world(client, [P], [K]):
        find(w)
    assert len(w.asked) == 1 and len(client.prompts) == asked          # sent, with no new question to Gemini


def test_a_side_holds_its_cards_slug():
    w = Worker()
    long = "oscars-2026-best-actor-winner/x#qFhj5vcG"
    w.page("oscars", P, slug=long)
    with world(Client(ASKED, series=["X leaves"]), [P], [K]):
        find(w)
    assert w.pairs()["pairs"][0]["polymarket"]["slug"] == long


def command(w, *argv):
    real, sync.client = sync.client, lambda: w
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            return pairs.main(list(argv)), out.getvalue()
    finally:
        sync.client = real


def test_rm_and_retry():
    w = Worker()
    w.page("xp", P)
    w.page("yp", pmarket("y", "Will Y leave?", "yes"))
    removed, real = [], site.remove_market
    one = {"polymarket": {"slug": "x", "condition_id": PCID}, "kalshi": {"slug": "kxx-27-a", "condition_id": KCID},
           "match": "kalshi", "added": True}
    two = dict(one, polymarket={"slug": "y", "condition_id": "0xy"})
    f = pairs.File(w)
    f.pairs += [one, two]
    f.save(w.now())
    w.page("xk", K)
    site.remove_market = lambda c, name: removed.append(name)
    try:
        code, out = command(w, "rm", "kxx-27-a")
        assert code == 1 and "x " in out and "y " in out and len(w.pairs()["pairs"]) == 2
        assert command(w, "rm", "x")[0] == 0 and not removed            # the other pair holds the Kalshi market
        assert sorted(w.pairs()["checked"]) == sorted([PCID, KCID])
        assert command(w, "rm", "y")[0] == 0 and removed == ["xk"] and w.pairs()["pairs"] == []
    finally:
        site.remove_market = real
    assert command(w, "retry", "x")[0] == 0 and PCID not in w.pairs()["checked"]
    assert command(w, "retry", "x")[0] == 1
    assert "2 market(s) with no match" in command(w, "list")[1]


if __name__ == "__main__":
    run_checks(globals())
