#!/usr/bin/env python3
"""
Offline tests for how the daily job lives through what goes wrong outside its
code (watchlist.problems, and the retries and fallbacks it uses): no
network, fake services, fake sleeps.

    python3 tests/test_watchlist_problems.py

Covers what each error means (outside, the setup's or the code's), a model
the code names gone (said once), the model busy (the queries fall back to
the questions, the open list keeps its last cards), Google News errors that
pass or not, Polymarket answering 429s and timing out or refusing a walk,
the site's API down or a locked token, a failed add's exception, and the
open list's day for a run started hours late.
"""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests  # noqa: E402

from pipeline import polymarket_api  # noqa: E402
from watchlist import ai, judge, net, news, opennow as O, problems as P, store, sync  # noqa: E402
from watchlist.common import DAY, to_epoch  # noqa: E402

NOW = to_epoch("2026-11-16T04:17:00Z")
REAL_CLIENT = ai.Client
TOKEN = "job-token-that-must-never-be-printed"
KEY = "gemini-key-that-must-never-be-printed"


@contextlib.contextmanager
def captured():
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        yield out


os.environ["GEMINI_API_KEY"] = KEY            # a fake key: no test reaches Gemini


class swap:
    """Set module attributes for a block and put them back: swap((module, "name", value), ...)."""

    def __init__(self, *swaps):
        self.swaps = swaps

    def __enter__(self):
        self.saved = [(m, n, getattr(m, n)) for m, n, _ in self.swaps]
        for m, n, v in self.swaps:
            setattr(m, n, v)

    def __exit__(self, *exc):
        for m, n, v in reversed(self.saved):
            setattr(m, n, v)


def market(cid, question="Will Jane Roe resign as Secretary of Widgets by November 30?"):
    return {"id": cid, "conditionId": cid, "question": question, "slug": f"m-{cid}",
            "endDate": "2026-11-30T00:00:00Z", "closedTime": "2026-11-15T20:00:00Z", "outcomes": '["Yes", "No"]',
            "outcomePrices": '["1", "0"]', "umaResolutionStatus": "resolved", "volumeNum": 50_000,
            "events": [{"id": f"e-{cid}", "slug": f"ev-{cid}", "title": question}]}


class BusyModel:
    """Every model request answers 503 (a whole run's "high demand")."""

    models = ("fake",)

    def __init__(self, status=503):
        self.status, self.prompts, self.skip = status, [], set()

    def generate(self, prompt, schema=None):
        self.prompts.append(prompt)
        raise ai.GeminiError(f"fake: HTTP {self.status}: busy", status=self.status, model="fake")


# ── what a problem means ─────────────────────────────────────────────────────

def test_note_logs_one_line():
    with captured() as out:
        assert P.note("the news\ndid not answer") == "the news did not answer"
        P.note("the key was refused", P.CONFIG)
    assert out.getvalue() == "  ! the news did not answer\n  X the key was refused\n"


def test_what_each_error_means():
    for e in (news.NewsError("news search: HTTP 503", transient=True), requests.ConnectionError("reset"),
              ai.GeminiError("fake: HTTP 503", status=503), sync.ApiError(503, "server"),
              sync.ApiError(None, "network")):
        assert P.classify(e) == "outside", e
    for e in (KeyError("x"), polymarket_api.RetiredEndpointError("410 retired"), sync.ApiError(400, "bad_request")):
        assert P.classify(e) == "crash", e
    for e in (ai.GeminiError("fake: HTTP 403", status=403), ai.GeminiError("not set", config=True),
              sync.ApiError(401, "unauthorized"), sync.ApiError(429, "locked")):
        assert P.classify(e) == "config", e
    PE = polymarket_api.PolymarketAPIError
    # Polymarket: retries spent, busy or turning the machine away now -> outside; a request it calls wrong, an
    # error payload or an answer the code cannot read -> the code
    for e in (PE("gave up on https://gamma-api.polymarket.com after 5 attempts: timed out"),
              PE("gave up on https://x after 5 attempts: https://x answered with non-JSON: <html>", status=200),
              PE("HTTP 503", status=503), PE("HTTP 429", status=429), PE("HTTP 403 (Cloudflare)", status=403)):
        assert P.classify(e) == "outside", e
    for e in (PE("HTTP 400 from https://x: bad param", status=400), PE("HTTP 404 from https://x", status=404),
              PE("https://x answered with an error payload: nope", status=200),
              PE("/v2/trades: unexpected response shape: []"), polymarket_api.RetiredEndpointError("410", status=410)):
        assert P.classify(e) == "crash", e
    # the network: a connection or a timeout -> outside; a URL or an answer the code reads wrong -> the code
    for e in (requests.ConnectionError("reset"), requests.Timeout("slow"), requests.exceptions.SSLError("eof"),
              requests.exceptions.ChunkedEncodingError("cut")):
        assert P.classify(e) == "outside", e
    for e in (requests.exceptions.InvalidURL("x"), requests.exceptions.MissingSchema("x"),
              requests.exceptions.JSONDecodeError("Expecting value", "<html>", 0)):
        assert P.classify(e) == "crash", e
    # the model: busy -> outside; a request it refused (a plain 400) -> the code; the key -> the setup
    assert P.classify(ai.GeminiError("fake: HTTP 503", status=503)) == "outside"
    assert P.classify(ai.GeminiError("fake: HTTP 400: Unknown parameter", status=400, refused=True)) == "crash"
    # an error raised from another (a step that wraps what failed under it) is read as the one it wraps
    for cause, kind in ((PE("gave up on https://x after 5 attempts: HTTP 502", status=502), "outside"),
                        (KeyError("price"), "crash")):
        try:
            try:
                raise cause
            except Exception as c:
                raise RuntimeError("prior history of 0xabc could not be fetched") from c
        except RuntimeError as e:
            assert P.classify(e) == kind, (cause, kind)
    # a walk is not asked again when Polymarket says the request is wrong (waiting will not change that)
    calls, sleeps = [], []

    def wrong():
        calls.append(1)
        raise PE("HTTP 404 from https://gamma-api.polymarket.com/markets/keyset", status=404)
    with captured():
        try:
            net.patiently(wrong, sleep=sleeps.append)
            raise AssertionError("no error")
        except PE:
            pass
    assert calls == [1] and sleeps == []


def test_a_gone_model_is_the_codes_problem_and_said_once():
    class Gone:
        def __init__(self, status, message):
            self.status, self.message, self.calls = status, message, []

        def post(self, url, json=None, headers=None, timeout=None):
            self.calls.append(json["model"])
            status, message = self.status, self.message

            class R:
                status_code, headers, text = status, {}, message

                def json(self):
                    return {"error": {"message": message}}
            return R()
    found = []
    with captured(), swap((ai, "_GONE", set()), (P, "note", lambda msg, kind=P.OUTSIDE: found.append((kind, msg)))):
        for _ in range(2):                   # two clients in one step: said once
            c = REAL_CLIENT(models=("gemini-retired",), session=Gone(404, "models/gemini-retired is not found"),
                            sleep=lambda s: None, min_interval=0)
            try:
                c.generate("hello")
            except ai.GeminiError:
                pass
        # a spent day's quota is no fault of the code
        c = REAL_CLIENT(models=("gemini-busy",), session=Gone(429, "Quota exceeded: requests per day"),
                        sleep=lambda s: None, min_interval=0)
        try:
            c.generate("hello")
        except ai.GeminiError:
            pass
        assert c.skip == {"gemini-busy"}
    assert [(kind, msg[:32]) for kind, msg in found] == [("crash", "the model gemini-retired is gone")]


def test_a_busy_models_queries_fall_back_to_the_questions():
    ms = [market(f"0x{i:064x}") for i in range(2)]
    with captured():
        assert judge.write_queries(ms, BusyModel()) == {judge.short_id(m): judge.fallback_query(m) for m in ms}


def test_the_open_list_down_for_the_model_keeps_its_last_cards():
    import test_watchlist_opennow as T
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        with captured():
            first = T._run(conn, T.NOW, T.FakeClient(), out)
            s = T._run(conn, T.NOW + DAY, T.FakeClient(down=True), out)          # the next day, the model busy
        assert first["status"] == O.STATUS_UPDATED and s["status"] == O.STATUS_STALE
        assert json.load(open(out))["days"][0]["status"] == O.STATUS_STALE       # yesterday's live cards, kept


# ── Google News down ─────────────────────────────────────────────────────────

class Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text


def test_news_errors_say_whether_they_pass():
    class Session:
        def __init__(self, answer):
            self.answer = answer

        def get(self, url, params=None, timeout=None):
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer
    with swap((news, "MIN_INTERVAL", 0)):
        for answer, transient in ((Resp(503), True), (Resp(429), True), (requests.Timeout("slow"), True),
                                  (Resp(404), False), (Resp(200, "<html>consent</html>"), False)):
            try:
                news.search("q", session=Session(answer))
                raise AssertionError("no error")
            except news.NewsError as e:
                assert e.transient is transient, (answer, e)


# ── Polymarket 429s and timeouts ─────────────────────────────────────────────

def test_polymarket_get_json_waits_out_429s_and_timeouts():
    class Session:
        def __init__(self, answers):
            self.answers = list(answers)

        def get(self, url, params=None, timeout=None):
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a

    class R:
        def __init__(self, status, body, headers=None):
            self.status_code, self._body, self.headers = status, body, headers or {}
            self.ok, self.text = status < 400, json.dumps(body)

        def json(self):
            return self._body

    sleeps = []
    with swap((polymarket_api, "SESSION", Session([requests.Timeout("slow"), R(429, {"error": "rate limited"},
                                                                              {"Retry-After": "3"}),
                                                  R(503, {"error": "busy"}), R(200, {"markets": []})])),
              (polymarket_api.time, "sleep", sleeps.append)):
        assert polymarket_api.get_json("https://gamma-api.polymarket.com/markets") == {"markets": []}
    assert sleeps[1] == 3.0 and len(sleeps) == 3


def test_a_walk_polymarket_keeps_refusing_leaves_the_list_as_it_was():
    sleeps, calls = [], []

    def refusing():
        calls.append(1)
        raise polymarket_api.PolymarketAPIError("gave up after 5 attempts: HTTP 429", status=429)
    with captured():
        try:
            net.patiently(refusing, "closed list", waits=(30, 120, 300), sleep=sleeps.append)
            raise AssertionError("no error")
        except polymarket_api.PolymarketAPIError:
            pass
    assert len(calls) == 4 and sleeps == [30, 120, 300]
    # it comes back on the third try: the walk goes on
    answers = [polymarket_api.PolymarketAPIError("timeout"), polymarket_api.PolymarketAPIError("503"), ["ok"]]

    def flaky():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    sleeps.clear()
    with captured():
        assert net.patiently(flaky, sleep=sleeps.append) == ["ok"] and sleeps == list(net.WALK_WAITS[:2])
    # an endpoint Polymarket retired raises at once (a code change, not an outage)
    with captured():
        try:
            net.patiently(lambda: (_ for _ in ()).throw(polymarket_api.RetiredEndpointError("410")),
                          sleep=sleeps.append)
            raise AssertionError("no error")
        except polymarket_api.RetiredEndpointError:
            pass
    # the open list: Run's walk asks again, and a walk that never answers changes nothing
    events = [{"id": "1"}]
    tries = [polymarket_api.PolymarketAPIError("HTTP 500"), events]

    def walk(min_volume=None):
        a = tries.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    waited = []
    with swap((net, "install", lambda: None), (net, "walk_open_events", walk)), captured():
        assert O.Run(store.connect(":memory:"), NOW, sleep=waited.append)._walk_gamma() == events
    assert waited == [net.WALK_WAITS[0]]
    conn = store.connect(":memory:")
    with tempfile.TemporaryDirectory() as tmp, captured():
        out = os.path.join(tmp, "open.json")
        with open(out, "w") as f:
            f.write('{"days": ["last good"]}')
        try:
            O.daily(conn=conn, now=NOW, client=BusyModel(), walk=refusing, out_path=out, news_cache_path=None,
                    sleep=lambda s: None)
            raise AssertionError("no error")
        except polymarket_api.PolymarketAPIError as e:
            assert P.classify(e) == "outside"
        assert open(out).read() == '{"days": ["last good"]}' and not store.open_days(conn)


# ── the site's API down ──────────────────────────────────────────────────────

def test_the_api_down_or_a_locked_token():
    # the client waits RETRY_WAITS for each call before giving up, and a refused token is never retried
    waits = []

    class S503:
        status_code, content = 503, b'{"error": "server"}'

        def json(self):
            return {"error": "server"}

    class Locked:
        status_code, content = 429, b'{"error": "locked"}'

        def json(self):
            return {"error": "locked"}

    class Session:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def request(self, *a, **k):
            self.calls += 1
            return self.answer
    c = sync.Client("https://api.example", TOKEN, session=Session(S503()), sleep=waits.append)
    try:
        c.request("GET", "/api/job/work")
    except sync.ApiError as e:
        assert e.outage and not e.refused
    assert waits == list(sync.RETRY_WAITS) and c.session.calls == len(sync.RETRY_WAITS) + 1
    c = sync.Client("https://api.example", TOKEN, session=Session(Locked()), sleep=waits.append)
    try:
        c.request("GET", "/api/job/work")
    except sync.ApiError as e:
        assert e.refused and not e.outage and c.session.calls == 1


# ── a failed add ─────────────────────────────────────────────────────────────

def test_a_failed_add_hands_over_its_exception():
    from pipeline import add_market
    down = polymarket_api.PolymarketAPIError("gave up on https://data-api.polymarket.com/v2/trades after 5 "
                                             "attempts: HTTP 503", status=503)
    # add_market.add itself hands its catch-all failures over with their exception and traceback
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "markets.json"), "w") as f:
            f.write("[]")
        got = add_market.add("0x" + "1" * 64, "s", "gemini-carbon", "Yes", root=tmp,
                             steps={"gamma": lambda slug: (_ for _ in ()).throw(down)})
        assert got["status"] == "failed" and got["error"] is down and "Traceback" in got["traceback"]
        assert P.classify(got["error"]) == "outside"


# ── a run started hours late ─────────────────────────────────────────────────

def test_a_late_runs_open_list_day():
    # the open list's day is the Toronto day the run is in, whatever the hour
    for at, day in (("2026-11-16T13:17:00Z", "2026-11-16"), ("2026-11-17T04:59:00Z", "2026-11-16"),
                    ("2026-11-17T05:01:00Z", "2026-11-17")):
        assert O.Run(store.connect(":memory:"), to_epoch(at)).today == day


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
