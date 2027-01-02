#!/usr/bin/env python3
"""
Offline tests for the daily run's steps (watchlist.steps) against a fake step context over the fake API
(tests/fake_api.py). Polymarket, Google News and Gemini are stand-ins, and a guard fails any request that reaches the
network.

    python3 tests/test_watchlist_steps.py

In order: the state's compare-and-swap; the closed list's chain, from the scan to the publish; Open now's steps and
their caps; the steps waiting for a free model (steps.Gate); and the run's report.
"""
import contextlib
import io
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from helpers import raises, run_checks  # noqa: E402
import requests  # noqa: E402

from fake_api import FakeApi  # noqa: E402
from backend import contract as C  # noqa: E402
from backend import outcomes  # noqa: E402
from backend.outcomes import Later  # noqa: E402
from pipeline import kalshi_api  # noqa: E402
from pipeline.polymarket_api import PolymarketAPIError  # noqa: E402
from watchlist import ai, blobs, judge, kinds as K, news, opennow as O, state, steps, store, sync, upsets  # noqa: E402
import test_watchlist_opennow as TO  # noqa: E402
from watchlist.common import day_shift, days_from, local_bounds, local_day, to_epoch  # noqa: E402

_TMP = tempfile.TemporaryDirectory(prefix="ro-steps-")      # every step's folder, removed at exit
NOW = to_epoch("2026-11-19T09:05:00Z")          # 04:05 in Toronto: the daily run's start


class FakeWorker:
    """The Worker's results and news_cache rows."""

    def __init__(self):
        self.results, self.news, self.checkpoints = {}, {}, 0
        self.news_sends = []             # rows in each checkpoint that carried news


class Ctx:
    """A StepContext stand-in: the claim's job and budget, the clock, the step's time left, checkpoints and reads."""

    def __init__(self, api, worker, kind, run="daily:2026-11-19", left=250.0, now=NOW, budget=None, cursor=None,
                 run_kind="daily", tmp=None, inp=None, deadline=None, laters=0, kalshi=False):
        self.api, self.worker, self.kalshi = api, worker, kalshi
        self.job = {"id": f"{run}|{kind}|0", "run_id": run, "run_kind": run_kind, "kind": kind, "part": "0",
                    "input": inp or {}, "cursor": cursor, "attempt": 0, "laters": laters, "partials": 0,
                    "run_deadline": deadline or to_epoch("2026-11-19T14:30:00Z"), "run_meta": {}, "missing": []}
        self.budget = dict({"level": "ok"}, **(budget or C.BUDGET["caps"]["ok"]))
        self._left, self._now, self.tmp = left, now, tmp or tempfile.mkdtemp(prefix="step-", dir=_TMP.name)
        self.meta_sent, self.units_sent, self.cursor = {}, 0, cursor
        self.children = []

    def now(self):
        return self._now

    def left(self):
        return self._left() if callable(self._left) else self._left

    def checkpoint(self, cursor=None, results=(), news=()):
        self.worker.checkpoints += 1
        if news:
            self.worker.news_sends.append(len(news))
        run = self.worker.results.setdefault(self.job["run_id"], {})
        for r in results:
            k, v = (r["key"], r["value"]) if isinstance(r, dict) else r
            run[k] = json.loads(json.dumps(v))
        for n in news:
            k, b = (n["key"], n["body"]) if isinstance(n, dict) else n
            self.worker.news[k] = (self._now, json.loads(json.dumps(b)))
        if cursor is not None:
            self.cursor = cursor

    def results(self, prefix, run_id=None):
        run = self.worker.results.get(run_id or self.job["run_id"], {})
        return iter(sorted((k, v) for k, v in run.items() if k.startswith(prefix)))

    def news_get(self, keys, max_age_s):
        return {k: self.worker.news[k][1] for k in keys
                if k in self.worker.news and self._now - self.worker.news[k][0] <= max_age_s}

    def meta(self, **kv):
        self.meta_sent.update(kv)

    def units(self, n):
        self.units_sent += int(n)

    def child(self, kind, part, input=None):
        self.children.append((kind, part, input or {}))

    def partial(self, cursor, results=()):
        return ("partial", cursor)

    def done(self, results=(), stop_run=False):
        return ("done", None)


class Patch:
    """Set attributes for a block: Patch((obj, "name", value), ...)."""

    def __init__(self, *items):
        self.items = items

    def __enter__(self):
        self.saved = [(o, n, getattr(o, n)) for o, n, _ in self.items]
        for o, n, v in self.items:
            setattr(o, n, v)

    def __exit__(self, *exc):
        for o, n, v in reversed(self.saved):
            setattr(o, n, v)


def _no_gemini(*a, **k):
    """requests.Session.post in every open-step test: a seam left unpatched never reaches Gemini."""
    raise AssertionError("a request reached the network in an offline test")


# ── the handlers ─────────────────────────────────────────────────────────────

def test_every_job_kind_has_its_handler():
    for kind, row in C.JOB_KINDS.items():
        module, func = C.handler_path(kind)
        if module == "watchlist.steps":
            assert callable(getattr(steps, func)), kind
    assert C.LISTS["closed_per_day"] == upsets.PER_DAY == upsets.AT_LEAST == 3


# ── the state: compare-and-swap, merged again ───────────────────────────────

def _seed_state(api, conn=None):
    conn = conn or store.connect(":memory:")
    files = state.dump_files(conn, by="test", made_at=NOW, site_dir=tempfile.gettempdir())
    blobs.put_json(api, state.STATE, state._doc(files), json.loads(files["manifest.json"]), expect=None)
    return conn


def test_state_saved_again_onto_a_moved_one():
    api, w = FakeApi(), FakeWorker()
    _seed_state(api)
    st = steps.State(Ctx(api, w, "daily.begin")).load()
    merges = []

    def merge(conn):
        merges.append(1)
        if len(merges) == 1:                              # another job saves first, while this one merges
            other = steps.State(Ctx(api, w, "open.walk")).load()
            other.save(lambda c: store.save_filing(c, "other", None, None, "rule"))
        store.save_filing(conn, "mine", None, None, "rule")
        return "merged"
    assert st.save(merge) == "merged" and len(merges) == 2
    fresh = steps.State(Ctx(api, w, "daily.end")).load()
    assert store.get_filing(fresh.conn, "other") and store.get_filing(fresh.conn, "mine")
    # a save that keeps moving waits: Later("state_moved")
    st = steps.State(Ctx(api, w, "daily.begin")).load()

    def always_moved(conn):
        api.fail_next(409, "moved", method="POST", path="/api/job/blobs/state/")
        store.save_filing(conn, f"x{conn.total_changes}", None, None, "rule")
    e = raises(lambda: st.save(always_moved), Later)
    assert e.reason == "state_moved" and e.run_after == NOW + C.RETRY["state_moved_s"]
    # nothing changed: nothing is saved
    puts = api.calls["POST"]
    st = steps.State(Ctx(api, w, "daily.begin")).load()
    st.save(lambda conn: None)
    assert api.calls["POST"] == puts


def test_a_state_kept_in_the_process_is_read_again_only_when_it_changed():
    api, w = FakeApi(), FakeWorker()
    _seed_state(api)

    def load():
        return steps.State(Ctx(api, w, "daily.begin")).load()
    first = load()
    store.save_filing(first.conn, "unsaved", None, None, "rule")
    gets = api.calls["GET"]
    second = load()
    assert api.calls["GET"] == gets + 1                   # the head only: nothing downloaded
    assert not store.get_filing(second.conn, "unsaved")
    assert (second.version, second.shas) == (first.version, first.shas)
    second.save(lambda conn: store.save_filing(conn, "saved", None, None, "rule"))
    assert store.get_filing(load().conn, "saved")
    blobs.restore(api, state.STATE, first.version)
    assert not store.get_filing(load().conn, "saved")


def test_state_loads_where_sqlite_cannot_serialize():
    class Old(sqlite3.Connection):
        serialize = property(lambda self: self.missing)   # hasattr is False
    api, w = FakeApi(), FakeWorker()
    _seed_state(api)
    real = sqlite3.connect
    with Patch((steps, "_KEPT", None), (sqlite3, "connect", lambda *a, **k: real(*a, factory=Old, **k))):
        for _ in range(2):
            st = steps.State(Ctx(api, w, "daily.begin")).load()
            assert st.version and steps._KEPT is None


def test_rows_go_out_as_results_and_fold_into_a_later_copy():
    conn = store.connect(":memory:")
    seen = steps.Touched(conn)
    store.save_filing(conn, "e1", "casting", {"subject": "Bond"}, "rule", story="bond")
    store.save_open_answer(conn, "bond", "sha", O.OUT_VERSION, 1, {"out": None, "answered": False}, "m", NOW)
    rows = steps.row_results("open.name", seen.take())
    assert [v["table"] for _, v in rows] == ["open_filings", "open_answers"] and not seen.take()
    assert all(k.startswith("open.name:") and len(k) <= C.LIMITS["result_key_chars"] for k, _ in rows)
    api, w = FakeApi(), FakeWorker()
    ctx = Ctx(api, w, "open.name")
    ctx.checkpoint(results=rows)
    other = store.connect(":memory:")
    assert steps.fold(other, ctx, ("open.name:",)) == 2 and steps.fold(other, ctx, ("open.name:",)) == 2
    assert store.get_filing(other, "e1")["names"] == {"subject": "Bond"}
    assert store.open_answer_history(other, "bond", O.OUT_VERSION)[-1]["data"] == {"out": None, "answered": False}


# ── the closed list in steps ─────────────────────────────────────────────────

def _closed_market(i, day_ts, vol):
    return {"id": f"m{i}", "conditionId": f"0x{i:02d}" + "ab" * 31, "question": f"Will Project{i} Zeta{i} launch by December 31?",
            "slug": f"m{i}", "endDate": "2026-12-31T00:00:00Z", "closedTime": day_ts, "outcomes": '["Yes", "No"]',
            "outcomePrices": '["1", "0"]', "umaResolutionStatus": "resolved", "volumeNum": vol, "description": "rules",
            "events": [{"id": f"e{i}", "slug": f"ev{i}", "title": f"Project{i} Zeta{i} launch"}],
            "image": "x" * 500}


def _fake_labels(batch, conn=None, client=None, workers=1, today=None, **kw):
    for m in batch:
        it = ai._item(m)
        answer = {"id": it["id"], "type": "company_product", "reveal_kind": "any_day", "reveal_date": "", "quote": ""}
        ai._save(conn, it, answer, "fake", ai._label(it, answer, "fake", False, NOW, today))
    return {str(m["id"]): {} for m in batch}


QUIET = set()          # short ids whose fake check finds no report


def _fake_ask(client, prompt, items, schema, key):
    return ({x["id"]: {"id": x["id"], "what_happened": "launched" if x["id"] not in QUIET else "no report was found",
                       "public_at": "" if x["id"] in QUIET else "2026-11-18T12:00:00Z", "surprise": "yes",
                       "who_knew_first": "the team", "public_signals": "none", "verdict": "potential case",
                       "reason": "a surprise"} for x in items}, "fake")


CLOSED_KINDS = ("closed.scan", "closed.label", "closed.query", "closed.news", "closed.judge", "closed.publish")


def _closed_run(api, w, now, run, closed, search, judged=None, kinds=CLOSED_KINDS):
    """The closed list's steps of one daily run, start to end (or kinds of them), with the fakes; judged: the
    model's batches. Returns the last step's context (the run's report lines in its meta_sent)."""
    from watchlist import net

    def ask(client, prompt, items, schema, key):
        if judged is not None:
            judged.append([x["id"] for x in items])
        return _fake_ask(client, prompt, items, schema, key)
    with Patch((net, "closed_markets", lambda since, until=None, min_volume=0: list(closed)),
               (ai, "label_markets", _fake_labels), (judge, "_ask", ask),
               (judge, "write_queries", lambda ms, client, budget=None: {judge.short_id(m): m["question"][:30]
                                                                         for m in ms}),
               (news, "search", search)):
        w.results[run] = {"daily:work": {"now": now, "work": {"watched": [], "requests": [], "added": []}}}
        for kind in kinds:
            ctx = Ctx(api, w, kind, run=run, now=now, laters=3)      # its waits for a failed search are used up
            getattr(steps, kind.replace(".", "_"))(ctx)
    return ctx


def _day_of(m):
    """A market's Toronto close day."""
    return local_day(to_epoch(m["closedTime"]))


def _found(q, after=None, before=None, limit=15):
    """news.search's stand-in: one report of the launch."""
    return [{"title": f"{q} launched", "source": "Wire", "published": "2026-11-18T12:00:00Z", "url": "u"}]


def _news_down_for(*names, searched=None):
    """news.search's stand-in that fails (not a passing error) for the queries that name one of names."""
    def search(q, after=None, before=None, limit=15):
        if searched is not None:
            searched.append(q)
        if any(n in q for n in names):
            raise news.NewsError("no answer", transient=False)
        return _found(q, after, before, limit)
    return search


def _published(api):
    """{day: list} of site:closed.json."""
    return {d["day"]: d for d in blobs.get_json(api, "site:closed.json")[1]["days"]}


def test_the_closed_list_in_steps_makes_yesterdays_list():
    # the 04:05 run of Nov 19 makes Nov 18's list (upsets.list_window): the markets that closed on its Toronto day, at
    # 15:00, 23:30 and 23:59:59 (the last two on Nov 19 in UTC), each over CHECK_AFTER_HOURS past its close, so all
    # are checked. Its walk reads the LOOK_BACK_DAYS before the list's days too (upsets.scan_from), where one market
    # is only counted (look_back): never labelled, checked or listed. Today's (Nov 19's) is never counted. The
    # 23:59:59 market's check finds no report
    api, w = _fresh()
    day, run = "2026-11-18", "daily:2026-11-19"
    back = day_shift(upsets.window_from(day), -2)                   # a day the count reads before the list's own
    closed = [_closed_market(0, "2026-11-18T20:00:00Z", 50_000), _closed_market(1, "2026-11-19T04:30:00Z", 60_000),
              _closed_market(2, "2026-11-19T04:59:59Z", 61_000), _closed_market(3, "2026-11-19T15:00:00Z", 62_000),
              _closed_market(4, f"{back}T20:00:00Z", 55_000)]
    quiet, today = closed[2], closed[3]
    own, read = upsets.list_window(day), upsets.window_of(day)
    mine = [m for m in closed if _day_of(m) in own]                 # the list's markets
    assert mine == closed[:3] and {_day_of(m) for m in mine} == {day} and _day_of(today) == "2026-11-19"
    QUIET.clear()
    QUIET.add(judge.short_id(quiet))
    searched, walked = [], []

    def search(q, after=None, before=None, limit=15):
        searched.append(q)
        return _found(q, after, before, limit)
    from watchlist import net

    def walk(since, until=None, min_volume=0):
        walked.append((since, until, min_volume))
        return list(closed)
    with Patch((net, "closed_markets", walk),
               (ai, "label_markets", _fake_labels), (judge, "_ask", _fake_ask),
               (judge, "write_queries", lambda ms, client, budget=None: {judge.short_id(m): m["question"][:30]
                                                                         for m in ms}),
               (news, "search", search)):
        w.results[run] = {"daily:work": {"now": NOW, "work": {"watched": [], "requests": [], "added": []}}}
        steps.closed_scan(Ctx(api, w, "closed.scan"))
        scan = w.results[run]["closed:candidates"]
        assert scan["lists"] == [day] and scan["days"] == read and read[0] == upsets.scan_from(day)
        assert walked == [(local_bounds(upsets.scan_from(day))[0], local_bounds(day)[1], upsets.MIN_VOLUME)]
        assert scan["markets"] == sum(_day_of(m) in read for m in closed) == len(closed) - 1     # all but today's
        doc = steps.get_scratch(Ctx(api, w, "closed.label"), scan["ref"])
        assert "image" not in doc["days"][day]["markets"][0]
        steps.closed_label(Ctx(api, w, "closed.label"))
        labelled = {v["row"]["market_id"] for k, v in w.results[run].items() if k.startswith("closed.label:ai_labels:")}
        assert labelled == {m["id"] for m in mine}, labelled          # the list's own days' markets only
        steps.closed_query(Ctx(api, w, "closed.query"))
        assert len([k for k in w.results[run] if k.startswith("closed.query:")]) == len(mine)
        # the news step stops at its deadline and goes on where it stopped
        clock = iter([300] * 2 + [10] * 100)
        got = steps.closed_news(Ctx(api, w, "closed.news", left=lambda: next(clock)))
        assert got is not None and got[0] == "partial" and 0 < len(searched) < 2 * len(mine), (got, len(searched))
        steps.closed_news(Ctx(api, w, "closed.news"))
        assert len(searched) == len(w.news) == 2 * len(mine)          # two searches a market, each stored once
        assert searched.count("Project0 Zeta0 launch") == 1           # the second: the question's own words
        steps.closed_news(Ctx(api, w, "closed.news"))
        assert len(searched) == 2 * len(mine)                         # nothing searched twice
        # a model step with no time for one more request stops
        assert steps.closed_judge(Ctx(api, w, "closed.judge", left=60))[0] == "partial"
        steps.closed_judge(Ctx(api, w, "closed.judge"))
        steps.closed_publish(Ctx(api, w, "closed.publish"))
    h, pub = blobs.get_json(api, "site:closed.json")
    assert [d["day"] for d in pub["days"]] == [day]                  # no list of today's few hours
    d = pub["days"][0]
    assert d["window_days"] == upsets.WINDOW_DAYS and d["window_from"] == upsets.window_from(day) == own[0]
    assert d["counted_at"] == "2026-11-19T04:05:00-05:00" and not d["dropped"]
    assert d["closed_markets"] == d["candidates"] == d["checked"] == len(mine)
    # its 15:00, 23:30 and 23:59:59 closes: the potential cases first, the newest close first; the one with no report
    # is weak (judge.settle)
    order = sorted(mine, key=lambda m: (m is quiet, -to_epoch(m["closedTime"])))
    assert [p["condition_id"] for p in d["picks"]] == [m["conditionId"] for m in (closed[1], closed[0], quiet)] == \
        [m["conditionId"] for m in order]
    assert d["verdicts"] == {"potential case": len(mine) - 1, "weak": 1}
    assert d["rechecks"] == 1 and upsets.to_check(d) == 1            # searched once more at the next run
    assert d["look_back"] == {x: sum(_day_of(m) == x for m in closed) for x in read if x not in own}
    assert d["look_back"][back] == 1
    assert pub["rules"]["window_days"] == upsets.WINDOW_DAYS and pub["rules"]["per_day"] == 3
    assert pub["rules"]["min_volume"] == upsets.MIN_VOLUME == 5000
    assert pub["generated_at"].endswith("-05:00") and "partial_day" not in pub
    fresh = steps.State(Ctx(api, w, "daily.end")).load()
    c = store.get_closed_check(fresh.conn, closed[0]["conditionId"], judge.PROMPT_VERSION)
    assert c["verdict"] == "potential case" and c["tries"] == 1 and len(c["headlines"]) == 2
    assert judge.needs_check(store.get_closed_check(fresh.conn, quiet["conditionId"], judge.PROMPT_VERSION))
    assert all(store.get_closed_check(fresh.conn, m["conditionId"], judge.PROMPT_VERSION) is None
               for m in closed if m not in mine)

    # the next run searches the check that found no report once more; its searches fail, so it is not judged again,
    # and Nov 18's list, made again with Nov 19's, still counts it as to check
    searched.clear()
    judged = []
    _closed_run(api, w, NOW + 86400, "daily:2026-11-20", closed, _news_down_for("Project2", searched=searched), judged)
    assert w.results["daily:2026-11-20"]["closed:candidates"]["lists"] == [day, "2026-11-19"]
    assert any("Project2" in q for q in searched)
    assert {i for batch in judged for i in batch} == {judge.short_id(today)}
    d = _published(api)[day]
    assert d["counted_at"] == "2026-11-20T04:05:00-05:00" and d["rechecks"] == 1 and upsets.to_check(d) == 1
    # the run after searches and judges it once more and makes the list again, nothing left to check on it
    searched.clear()
    judged.clear()
    _closed_run(api, w, NOW + 2 * 86400, "daily:2026-11-21", closed, search, judged)
    assert day in w.results["daily:2026-11-21"]["closed:candidates"]["lists"]
    assert {i for batch in judged for i in batch} == {judge.short_id(quiet)}
    fresh = steps.State(Ctx(api, w, "daily.end", run="daily:2026-11-21")).load()
    again = store.get_closed_check(fresh.conn, quiet["conditionId"], judge.PROMPT_VERSION)
    assert again["tries"] == 2 and not judge.needs_check(again)      # once more, then never again
    d = _published(api)[day]
    assert d["counted_at"] == "2026-11-21T04:05:00-05:00" and d["rechecks"] == 0 and upsets.to_check(d) == 0
    # ... so the next run makes only yesterday's list and checks nothing again
    searched.clear()
    judged.clear()
    _closed_run(api, w, NOW + 3 * 86400, "daily:2026-11-22", closed, search, judged)
    assert w.results["daily:2026-11-22"]["closed:candidates"]["lists"] == ["2026-11-21"]
    assert judged == [] and searched == []
    QUIET.clear()


def test_a_losing_outcome_settled_on_a_lists_day_folds_under_its_winner():
    # one event: its winner's market (Yes) closed two days before the list's first day, a losing outcome's (No,
    # settled early: the GTA VI radio kind) at 11:00 on the list's day. The run's walk reads the days before the
    # list's (upsets.scan_from), so the loser is counted under its winner, another market of the same event, and never
    # stands in for it as a candidate of its own
    api, w = _fresh()
    QUIET.clear()
    day = "2026-11-18"

    def sigma(i, name, won, closed_at):
        m = _closed_market(i, closed_at, 40_000 + i)
        m.update(question=f"Will Project Sigma add {name} by December 31?",
                 outcomePrices='["1", "0"]' if won else '["0", "1"]',
                 events=[{"id": "e-sigma", "slug": "ev-sigma", "title": "Project Sigma additions"}])
        return m
    winner = sigma(20, "Alpha", True, f"{day_shift(upsets.window_from(day), -2)}T20:00:00Z")
    loser = sigma(21, "Beta", False, "2026-11-18T16:00:00Z")
    other = _closed_market(0, "2026-11-18T20:00:00Z", 50_000)
    assert upsets.settled_early(loser) and upsets.scan_from(day) <= _day_of(winner) < upsets.window_from(day)
    judged = []
    _closed_run(api, w, NOW, "daily:2026-11-19", [winner, loser, other], _found, judged)
    d = _published(api)[day]
    assert [p["condition_id"] for p in d["picks"]] == [other["conditionId"]], d["picks"]
    assert d["dropped"] == {upsets.SAME_EVENT: 1} and d["candidates"] == d["checked"] == 1 and d["closed_markets"] == 2
    assert {i for batch in judged for i in batch} == {judge.short_id(other)}      # the loser is never checked


def test_a_market_one_walk_missed_is_checked_once_a_later_walk_finds_it():
    # the 04:05 run of Nov 19 walks past one of Nov 18's markets (a row that moves while Polymarket's feed is walked,
    # net.closed_markets). The next run's walk reads Nov 18 too (a day its list's count reads, upsets.window_of) and
    # finds it, so Nov 19's list counts 2 markets on Nov 18 where Nov 18's counted 1. The run after makes Nov 18's
    # list again (upsets.grown), and every list that holds Nov 18 checks the market and shows it
    api, w = _fresh()
    QUIET.clear()
    seen = _closed_market(0, "2026-11-18T20:00:00Z", 50_000)
    missed = _closed_market(1, "2026-11-19T04:30:00Z", 60_000)        # 23:30 on Nov 18
    nov19 = _closed_market(3, "2026-11-19T15:00:00Z", 62_000)
    assert "2026-11-18" in upsets.window_of("2026-11-19")
    _closed_run(api, w, NOW, "daily:2026-11-19", [seen, nov19], _found)
    assert _published(api)["2026-11-18"]["closed_by_day"]["2026-11-18"] == 1
    _closed_run(api, w, NOW + 86400, "daily:2026-11-20", [seen, missed, nov19], _found)
    found = _published(api)["2026-11-19"]
    assert {**found["look_back"], **found["closed_by_day"]}["2026-11-18"] == 2
    _closed_run(api, w, NOW + 2 * 86400, "daily:2026-11-21", [seen, missed, nov19], _found)
    assert "2026-11-18" in w.results["daily:2026-11-21"]["closed:candidates"]["lists"]
    lists = _published(api)
    assert lists["2026-11-18"]["closed_by_day"]["2026-11-18"] == 2 and lists["2026-11-18"]["counted_at"].startswith(
        "2026-11-21")
    holding = [d for d in lists.values() if "2026-11-18" in upsets.list_window(d["day"])]
    assert holding and all(missed["conditionId"] in {p["condition_id"] for p in d["picks"]} for d in holding), holding


def test_a_closed_search_that_blips_is_asked_again_and_a_bad_answer_is_asked_at_the_next_claim():
    # one search answering 503 is asked once more (judge.NEWS_RETRY_WAIT later), so the market is checked this run
    api, w = _fresh()
    QUIET.clear()
    m = _closed_market(0, "2026-11-18T20:00:00Z", 50_000)
    blips, slept = [], []

    def search(q, after=None, before=None, limit=15):
        if not blips:
            blips.append(q)
            raise news.NewsError("news search: HTTP 503", transient=True)
        return _found(q, after, before, limit)
    with Patch((steps, "_sleep", lambda ctx, s: slept.append(s))):
        _closed_run(api, w, NOW, "daily:2026-11-19", [m], search)
    assert slept == [judge.NEWS_RETRY_WAIT] and _published(api)["2026-11-18"]["dropped"] == {}
    # an answer that is not JSON, not an object, or unusable: the step goes on and ends partial (no Later, no lane
    # pause), so the next claim asks the batch again, but only BAD_ANSWER_RETRIES times a run: the next bad answer
    # refuses the batch and the step ends
    class Lists:                                                # a model that answers a JSON list
        def generate(self, prompt, schema=None):
            return '[{"id": "x"}]', "m", None
    real = judge._ask
    for e in (ValueError("not JSON"), ai.GeminiError("m: unusable answer: empty", status=200), None):
        api, w = _fresh()

        def ask(client, prompt, items, schema, key, e=e):
            if e is None:
                return real(Lists(), prompt, items, schema, key)    # judge._ask's own check
            raise e
        with Patch((sys.modules[__name__], "_fake_ask", ask)):         # what _closed_run's judge asks: no Later
            _closed_run(api, w, NOW, "daily:2026-11-19", [m], _found)
        cursor, outs = None, []
        with Patch((judge, "_ask", ask)):
            for _ in range(steps.BAD_ANSWER_RETRIES + 1):           # the job claimed again with its cursor
                ctx = Ctx(api, w, "closed.judge", run="daily:2026-11-19", now=NOW, cursor=cursor)
                outs.append(steps.closed_judge(ctx))
                cursor = ctx.cursor
        assert [o and o[0] for o in outs] == ["partial"] * steps.BAD_ANSWER_RETRIES + [None], (e, outs)
        assert cursor["refused"] == [m["conditionId"]], (e, cursor)
    # a market the model leaves out of a good answer is asked again the same way, the others' verdicts kept
    api, w = _fresh()
    other = _closed_market(1, "2026-11-18T21:00:00Z", 50_000)

    def leaves_one_out(client, prompt, items, schema, key):
        got, model = _fake_ask(client, prompt, items, schema, key)
        return {k: v for k, v in got.items() if k != judge.short_id(m)}, model
    _closed_run(api, w, NOW, "daily:2026-11-19", [m, other], _found, kinds=CLOSED_KINDS[:4])
    cursor, outs = None, []
    with Patch((judge, "_ask", leaves_one_out)):
        for _ in range(steps.BAD_ANSWER_RETRIES + 1):
            ctx = Ctx(api, w, "closed.judge", run="daily:2026-11-19", now=NOW, cursor=cursor)
            outs.append(steps.closed_judge(ctx))
            cursor = outs[-1][1] if outs[-1] else None
    assert [o and o[0] for o in outs] == ["partial"] * steps.BAD_ANSWER_RETRIES + [None], outs
    assert [k for k in w.results["daily:2026-11-19"] if k.startswith("closed.judge:")] == \
        [f"closed.judge:{other['conditionId']}"]


def test_a_failed_closed_search_brings_the_step_back():
    api, w = _fresh()
    QUIET.clear()
    ms = [_closed_market(i, "2026-11-18T20:00:00Z", 50_000 + i) for i in range(2)]
    run, bad = "daily:2026-11-19", _news_down_for("Project0")
    _closed_run(api, w, NOW, run, ms, bad, kinds=CLOSED_KINDS[:4])
    found = f"closed.news:{ms[1]['conditionId']}"
    del w.results[run][found]
    with Patch((news, "search", bad)):
        assert raises(lambda: steps.closed_news(Ctx(api, w, "closed.news")), outcomes.Later).reason == "news_limited"
        assert found in w.results[run]                                      # the others are searched all the same
        assert steps.closed_news(Ctx(api, w, "closed.news", laters=3)) is None


def test_google_refusing_every_search_stops_after_three():
    api, w = _fresh()
    ms = [_closed_market(i, "2026-11-18T20:00:00Z", 50_000 + i) for i in range(steps.NEWS_FAILS + 3)]
    _closed_run(api, w, NOW, "daily:2026-11-19", ms, _found, kinds=CLOSED_KINDS[:3])
    searched = []
    with Patch((news, "search", _news_down_for("", searched=searched))):
        assert raises(lambda: steps.closed_news(Ctx(api, w, "closed.news")), outcomes.Later).reason == "news_limited"
    assert len(searched) == steps.NEWS_FAILS


def test_the_judge_goes_on_where_its_last_claim_stopped():
    api, w = _fresh()
    QUIET.clear()
    ms = [_closed_market(i, "2026-11-18T20:00:00Z", 50_000 + i) for i in range(judge.JUDGE_BATCH + 2)]
    _closed_run(api, w, NOW, "daily:2026-11-19", ms, _found, kinds=CLOSED_KINDS[:4])
    judged = []

    def ask(client, prompt, items, schema, key):
        judged.append([x["id"] for x in items])
        return _fake_ask(client, prompt, items, schema, key)
    with Patch((judge, "_ask", ask)):
        clock = iter([300, 10])                                     # time for one batch
        assert steps.closed_judge(Ctx(api, w, "closed.judge", left=lambda: next(clock)))[0] == "partial"
        assert steps.closed_judge(Ctx(api, w, "closed.judge")) is None
    assert [len(b) for b in judged] == [judge.JUDGE_BATCH, 2] and len({i for b in judged for i in b}) == len(ms)


def test_the_runs_report_counts_every_market_it_could_not_check():
    # the run's report counts the markets the closed list could not check over every list it made, each once: here
    # a market of Nov 18 whose news never answers, on Nov 18's list made again (to check), and one of Nov 19
    api, w = _fresh()
    QUIET.clear()
    stuck18 = _closed_market(0, "2026-11-18T20:00:00Z", 50_000)
    fine18 = _closed_market(2, "2026-11-18T21:00:00Z", 55_000)
    stuck19 = _closed_market(1, "2026-11-19T15:00:00Z", 60_000)
    ms = [stuck18, fine18, stuck19]
    line = "the closed list could not check {} market(s); their lists are made again at the next run"
    ctx = _closed_run(api, w, NOW, "daily:2026-11-19", ms, _news_down_for("Project0", "Project1"))
    assert line.format(1) in ctx.meta_sent.get("problems", []), ctx.meta_sent
    assert _published(api)["2026-11-18"]["dropped"] == {upsets.UNCHECKED: 1}
    ctx = _closed_run(api, w, NOW + 86400, "daily:2026-11-20", ms, _news_down_for("Project0", "Project1"))
    assert w.results["daily:2026-11-20"]["closed:candidates"]["lists"] == ["2026-11-18", "2026-11-19"]
    lists = _published(api)
    assert all(lists[x]["dropped"].get(upsets.UNCHECKED) for x in ("2026-11-18", "2026-11-19"))
    assert line.format(2) in ctx.meta_sent.get("problems", []), ctx.meta_sent


def test_a_batch_with_no_label_is_asked_once_more():
    api, w = _fresh()
    run = "daily:2026-11-19"
    closed = [_closed_market(i, "2026-11-18T20:00:00Z", 50_000) for i in range(3)]
    client = TO.FakeClient(down=True)
    from watchlist import net
    with Patch((net, "closed_markets", lambda since, until=None, min_volume=0: list(closed)),
               (ai, "Client", lambda: client)):
        w.results[run] = {"daily:work": {"now": NOW, "work": {"watched": [], "requests": [], "added": []}}}
        steps.closed_scan(Ctx(api, w, "closed.scan"))
        with Patch((ai, "BATCH_SIZE", 1)):
            ctx = Ctx(api, w, "closed.label")        # every batch is asked, then one wait for the model
            assert raises(lambda: steps.closed_label(ctx), Later).reason == "model_busy"
            first, before = set(re.findall(r"### Market id=(\S+)", "".join(client.prompts))), len(client.prompts)
            steps.closed_label(Ctx(api, w, "closed.label", cursor=ctx.cursor))     # asked twice: the list goes on
            again = set(re.findall(r"### Market id=(\S+)", "".join(client.prompts[before:])))
        assert first == again == {m["id"] for m in closed}, (first, again)
    with Patch((ai, "label_markets", lambda batch, **kw: {batch[0]["id"]: {}}), (ai, "Client", lambda: client)):
        steps.closed_label(Ctx(api, w, "closed.label"))                     # some labels: no wait


def test_a_spent_quota_waits_only_when_it_resets_before_the_deadline():
    api, w = FakeApi(), FakeWorker()
    ctx = Ctx(api, w, "closed.judge")
    e = ai.GeminiError("m: HTTP 429: quota per day", status=429)
    assert steps.model_later(ctx, e) is None                   # resets after the Ctx's deadline (a fixture): go on
    ctx.job["run_deadline"] = NOW + 2 * 86400
    later = steps.model_later(ctx, e)
    assert later.reason == "model_quota" and later.run_after == C.next_quota_reset(NOW) == later.pause_lane_until
    busy = steps.model_later(ctx, ai.GeminiError("m: HTTP 503: overloaded", status=503))
    assert busy.reason == "model_busy" and NOW + 300 <= busy.run_after <= NOW + 600
    assert steps.model_later(ctx, ai.GeminiError("refused", status=403)) is None


# ── Toronto days ─────────────────────────────────────────────────────────────

def test_toronto_days_across_the_changes_of_clocks():
    start, end = local_bounds("2026-11-01")                    # clocks go back: a 25-hour day
    assert end - start == 25 * 3600 and local_day(start) == "2026-11-01" and local_day(end) == "2026-11-02"
    start, end = local_bounds("2026-03-08")                    # clocks go forward: 23 hours
    assert end - start == 23 * 3600
    # 00:30 EDT and 23:30 EST on Nov 1 are both Nov 1 (the first is Nov 1, the second Nov 2 in UTC)
    ms = [{"closedTime": "2026-11-01T04:30:00Z"}, {"closedTime": "2026-11-02T04:30:00Z"}]
    assert list(upsets.by_day(ms)) == ["2026-11-01"] and len(upsets.by_day(ms)["2026-11-01"]) == 2
    # the 04:00 run after the change makes the 25-hour day's list; at 23:30 EST on it, the day is not over: the
    # newest list is the day before's
    assert upsets.list_days(None, C.toronto_at("2026-11-02", "04:00")) == ["2026-11-01"]
    assert upsets.list_days(None, to_epoch("2026-11-02T04:30:00Z")) == ["2026-10-31"]
    # the days a count reads across the change are Toronto days, one of them 25 hours
    days = upsets.window_of("2026-11-04")
    assert days == days_from(upsets.scan_from("2026-11-04"), "2026-11-04") and "2026-11-01" in days
    assert local_bounds(days[-1])[1] - local_bounds(days[0])[0] == len(days) * 86400 + 3600
    assert C.toronto_at("2026-11-19", "04:00") == to_epoch("2026-11-19T09:00:00Z")
    assert C.toronto_at("2026-07-01", "04:00") == to_epoch("2026-07-01T08:00:00Z")
    assert O.Run(store.connect(":memory:"), to_epoch("2026-11-19T04:59:00Z")).today == "2026-11-18"


# ── the lighter Open now ─────────────────────────────────────────────────────

def _story(key, group=1, names=True, days=30):
    """An any-day story of the user's kinds (us_official), its market due in `days` days (Run.due_of reads it)."""
    n = {"subject": "Jane Roe", "post": "the Widgets Department", "decider": "the President",
         "search_names": "Jane Roe", "search_event": "Jane Roe resigns"} if names else {}
    end = NOW + days * 86400
    m = {"id": f"m-{key}", "question": "Will Jane Roe resign?", "description": "", "end_ts": end,
         "until": O.named_day("Will Jane Roe resign?", end)}
    ev = {"id": key, "event_id": key, "title": "Will Jane Roe resign?", "rules": "", "markets": [m]}
    return {"key": key, "group": group, "kind": "us_official", "names": n, "place": "any_day", "events": [ev],
            "head": ev}


def test_one_search_a_story_current_cards_first_and_capped():
    assert O.story_queries(_story("a", group=1)) == ["Jane Roe resigns"]          # one search, the event's
    conn = store.connect(":memory:")
    store.save_open_day(conn, "2026-11-18", "updated", NOW - 86400, [{"id": "card", "place": "stays", "label": "listed", "listed_since": "2026-11-10"}])
    r = O.Run(conn, NOW, news_limit=2)
    # each story its own search (a query two stories share costs one search, so the cap counts searches)
    r.stories = {k: dict(_story(k, g), names={"subject": f"Jane Roe{k}", "post": "the Widgets Department",
                                              "decider": "the President", "search_names": f"Jane Roe{k}",
                                              "search_event": f"Jane Roe{k} resigns"})
                 for k, g in (("z", 3), ("b", 1), ("card", 2), ("a", 1))}
    assert [s["key"] for s in TO.news_todo(r)] == ["card", "a"]                     # the day's card first, then group
    assert [k for k, _, _ in r.news_keys()] == ["card", "a"] and all(len(r.news_keys()[0][2]) < 600 for _ in [0])
    # a story due sooner is searched first after the cards; one with no names, or of another kind, never
    r = O.Run(conn, NOW, news_limit=3)
    r.stories = {"card": _story("card", days=30), "late": dict(_story("late", days=40), names={
        "subject": "Jane Late", "post": "the Widgets Department", "decider": "the President",
        "search_names": "Jane Late"}), "soon": dict(_story("soon", days=5), names={
            "subject": "Jane Soon", "post": "the Widgets Department", "decider": "the President",
            "search_names": "Jane Soon"}), "unnamed": _story("unnamed", days=2, names=False),
        "token": dict(_story("token", days=2), kind="token_launch_or_airdrop")}
    assert [s["key"] for s in TO.news_todo(r)] == ["card", "soon", "late"]
    assert C.BUDGET["caps"]["ok"]["open_searches"] == 300 and C.LISTS["open_searches_per_story"] == 1


def test_a_step_counts_once_both_readings_agree():
    # one reading a story; its step waits ("pending") for the reverse-order second reading of the same headlines,
    # which only the stories that would take the places get. It counts when both agree, never when they differ.
    h = {"title": "Board weighs A", "source": "Wire", "published": "2026-11-18T12:00:00Z", "url": "u"}
    first = {"headlines_sha1": "s", "run": 1, "data": {"given": [h], "answered": [O._key(h)], "steps": [h]}}
    v = O.step_verdicts([first])
    assert O.STEP_READINGS == 1 and v["both"] == [] and [x["title"] for x in v["pending"]] == ["Board weighs A"]
    agree = {"headlines_sha1": "s", "run": 2, "data": {"given": [h], "answered": [O._key(h)], "steps": [h]}}
    assert [x["title"] for x in O.step_verdicts([first, agree])["both"]] == ["Board weighs A"]
    differ = {"headlines_sha1": "s", "run": 2, "data": {"given": [h], "answered": [O._key(h)], "steps": []}}
    v = O.step_verdicts([first, differ])
    assert v["both"] == v["pending"] == [] and [x["title"] for x in v["one"]] == ["Board weighs A"]
    assert O.OUT_RUNS == (1,)


def test_the_days_caps_hold_back_readings():
    conn = store.connect(":memory:")
    r = O.Run(conn, NOW, out_left=1)
    r.stories = {k: dict(_story(k), match=None) for k in ("a", "b")}
    asked = []

    class Client:
        def generate(self, prompt, schema=None):
            asked.append(prompt)
            return json.dumps({"answers": [{"id": "s0", "already_out": "none", "already_out_status": "none"}]}), \
                "fake", {}
    r.client = Client()
    with Patch((O, "sentences", lambda s, now=None: {"settles": "it"})):
        r.read([{"key": k, "sha": k, "given": [{"title": "t", "source": "s", "published": "2026-11-18T12:00:00Z"}],
                 "run": 1} for k in ("a", "b")])
    assert len(asked) == 1 and r.left["already out"] == {"b"} and r.out_left == 0


# ── answers already public: GTA VI ──────────────────────────────────────────

def test_the_gta_vi_market_leaves_the_list_once_the_game_is_out():
    gta = "will jason or lucia die in gta vi"
    assert K.released_work("Will Jason or Lucia die in GTA VI?") == "GTA VI"
    assert K.released_headline("GTA VI", [{"title": "GTA 6 trailer 3 lands before launch"},
                                           {"title": "GTA 6 delayed again"}]) is None
    out = {"title": "GTA 6 is out now and players are already finding Lucia's fate", "source": "IGN",
           "published": "2026-11-18T15:00:00Z", "url": "u"}
    too = {"title": "GTA 6 review: a triumph", "source": "The Guardian", "published": "2026-11-18T14:00:00Z",
           "url": "u2"}
    # one outlet is not enough, however many headlines it has; nor are two about a film's tickets or embargo
    assert K.released_headline("GTA VI", [out, too]) is out
    assert K.released_headline("GTA VI", [out, dict(too, source="IGN")]) is None
    assert K.released_headline("Avengers: Doomsday", [
        {"title": "Avengers: Doomsday ticket sales break records", "source": "Variety"},
        {"title": "Avengers: Doomsday tickets sold out in hours", "source": "Deadline"},
        {"title": "Avengers: Doomsday review embargo date revealed", "source": "The Direct"}]) is None
    assert K.released_work("Will Trump appear in New York?") is None
    # the full name for the initials (either way), and the signs of a work out: a review, sales, a patch, players
    for title in ("Grand Theft Auto 6 review: Vice City is a triumph", "GTA 6 review: the best Rockstar game, but not "
                  "without flaws", "GTA 6 sales top 50 million in first week", "GTA 6 patch 1.02 fixes crashes",
                  "GTA 6 players are finding Easter eggs", "GTA 6 ending explained"):
        assert K.released_headline("GTA VI", [{"title": title, "source": "Kotaku"}, out]), title
    assert K.released_headline("Grand Theft Auto VI", [{"title": "GTA 6 review: stunning", "source": "IGN"}, too])
    # still to come: anywhere in the headline, or "will", "expected", "could" next to the name
    for title in ("Will GTA 6 be delayed again?", "GTA 6 release date: everything we know", "What players want from "
                  "GTA 6 before launch", "GTA 6 expected to break sales records", "GTA 6 could top GTA 5 sales",
                  "GTA 5 review ten years on"):
        assert K.released_headline("GTA VI", [{"title": title, "source": x} for x in ("IGN", "Kotaku")]) is None, title
    conn = store.connect(":memory:")
    # yesterday's list had the GTA VI card
    store.save_open_day(conn, "2026-11-18", "updated", NOW - 86400, [{"id": gta, "place": "stays", "label": "listed",
                                                                   "listed_since": "2026-11-10"}])
    saved = []
    r = O.Run(conn, NOW, on_answer=lambda *a: saved.append(a))
    story = {"key": gta, "group": 2, "kind": "personnel_pick", "names": {"subject": "GTA VI"}, "place": "any_day",
             "head": {"title": "Will Jason or Lucia die in GTA VI?", "rules": "Rockstar's game Grand Theft Auto VI",
                      "markets": [{"question": "Will Jason or Lucia die in GTA VI?"}]},
             "headlines": [dict(h, ts=to_epoch(h["published"])) for h in (out, too)]}
    r.stories = {gta: story}
    with Patch((O, "sentences", lambda s, now=None: {"settles": "the game is out"})):
        assert r.released_works([gta]) == [gta]
    assert gta in store.open_answered(conn) and saved and saved[0][2] == O.OUT_VERSION and saved[0][5] == "rule"
    # the story is never a row of the list again, today or on a later day (the reading is kept by the prune)
    assert r.rows({}) == ([], [], [])
    later = O.Run(conn, NOW + 40 * 86400)
    later.answered = store.open_answered(conn)
    later.stories = {gta: story}
    assert later.rows({}) == ([], [], [])
    removed = state.prune(conn, NOW + 80 * 86400)
    assert removed["open_answers"] == 0 and gta in store.open_answered(conn)
    # the "already out" question now says a work being out counts
    assert "the work being out" in O.OUT_PROMPT and O.OUT_VERSION == "open-out-2"


def test_a_keynote_called_off_is_out_and_one_that_may_be_holds_the_card():
    # 2026-11-29: "Nvidia's Huang Drops Off GTC DC Keynote Lineup" was read as none for "What will Jensen Huang say
    # during his GTC keynote?", whose rules settle every market No if he does not speak: the code finds it itself
    names = {"subject": "Jensen Huang", "short": "Huang"}
    off = {"title": "Nvidia's Huang Drops Off GTC DC Keynote Lineup", "source": "Seoul Economic Daily",
           "published": "2026-11-18T08:51:00Z", "url": "u1"}
    maybe = {"title": "Huang likely to skip GTC keynote as Congress awaits", "source": "Aju Press",
             "published": "2026-11-18T09:42:00Z", "url": "u2"}
    other = {"title": "Jensen Huang faces Congress as Nvidia holds Washington GTC", "source": "TokenPost",
             "published": "2026-11-18T13:58:00Z", "url": "u3"}
    assert K.called_off_headline("scripted_words", [other, maybe, off], names) == (off, "out")     # out first
    assert K.called_off_headline("scripted_words", [other, maybe], names) == (maybe, "unclear")
    assert K.called_off_headline("scripted_words", [other], names) == (None, None)
    assert K.called_off_headline("us_official", [off], names) == (None, None)                      # that kind alone
    mullin = {"title": "Trump fires DHS secretary Kristi Noem, replaces her with Sen. Markwayne Mullin"}
    assert K.called_off_headline("scripted_words", [mullin], {"subject": "Markwayne Mullin"}) == (None, None)
    gtc = "what jensen huang say during his gtc washington d c keynote"

    def run(headlines):
        conn = store.connect(":memory:")
        r = O.Run(conn, NOW)
        q = 'Will Jensen Huang say "China" during his GTC Washington, D.C. keynote?'
        r.stories = {gtc: {"key": gtc, "group": 1, "kind": "scripted_words", "names": names, "match": names,
                           "place": "dated", "head": {"title": "What will Jensen Huang say during his GTC keynote?",
                                                      "rules": "", "markets": [{"question": q}]},
                           "headlines": [dict(h, ts=to_epoch(h["published"])) for h in headlines]}}
        with Patch((O, "sentences", lambda s, now=None: {"settles": "he says it"})):
            return conn, r, r.released_works([gtc])
    conn, r, done = run([other, maybe, off])
    assert done == [gtc] and gtc in store.open_answered(conn) and r.rows({}) == ([], [], [])
    conn, r, done = run([other, maybe])
    assert done == [gtc] and gtc not in store.open_answered(conn)
    assert O.is_held(r.history(gtc), NOW)                           # "unclear": the card is held back


def test_a_person_filed_dated_card_is_searched_and_dropped_once_the_game_is_out():
    gta = "will jason or lucia die in gta vi"
    review = {"title": "Grand Theft Auto VI review \u2013 gaming's most depraved world", "source": "The Guardian",
              "published": "2026-11-18T15:00:00Z", "url": "u"}
    conn = store.connect(":memory:")
    store.save_open_day(conn, "2026-11-18", "updated", NOW - 86400, [{"id": gta, "place": "stays", "label": "listed",
                                                                   "listed_since": "2026-11-10",
                                                                   "headlines": [review, dict(
                                                                       review, source="IGN", url="u2")]}])
    q = "Will Jason or Lucia die in GTA VI?"
    ev = {"id": "gta", "event_id": "gta", "title": q, "rules": "",
          "markets": [{"id": "m-gta", "question": q, "end_ts": NOW + 60 * 86400, "until": "2027-01-17"}]}
    story = {"key": gta, "group": 2, "kind": "finished_content", "events": [ev], "names": {"question": q},
             "place": "dated", "head": ev}
    # a filing's names give no search: the title's, and its headlines are on topic by the title's words
    assert O.story_queries(story) == ["Jason or Lucia die GTA VI"]
    assert O.on_topic("GTA 6 review: a triumph", {"question": "x"}, ["Jason or Lucia die GTA VI"])
    r = O.Run(conn, NOW, news_limit=1)
    r.stories = {gta: story, "a": _story("a", 1)}
    r.reveal = {gta: "2026-11-25"}                                     # its reveal date (the labels')
    assert [s["key"] for s in TO.news_todo(r)] == [gta]                   # the day's card is searched first
    with Patch((O, "sentences", lambda s, now=None: {"settles": "the game is out"})):
        assert r.released_works([gta]) == [gta]                        # the card's own headlines are read too
    assert gta in store.open_answered(conn)


def test_a_model_reading_of_out_is_recorded_for_good():
    conn = store.connect(":memory:")
    r = O.Run(conn, NOW)
    r.stories = {"a": dict(_story("a"), match=None)}
    h = {"title": "Jane Roe resigns", "source": "Wire", "published": "2026-11-18T12:00:00Z"}

    class Client:
        def generate(self, prompt, schema=None):
            return json.dumps({"answers": [{"id": "s0", "already_out": "Jane Roe resigns",
                                            "already_out_status": "out"}]}), "fake", {}
    r.client = Client()
    r.stories["a"]["match"] = None
    with Patch((O, "sentences", lambda s, now=None: {"settles": "it"}),
               (O, "check_out", lambda a, given, names: {"out": h, "out_status": "out", "unmatched": None})):
        r.read([{"key": "a", "sha": "x", "given": [h], "run": 1}])
    assert store.open_answered(conn) == {"a": NOW} and "a" in r.answered
    # a market that entered the pool after that reading is another story under the same name ("Next Claude Opus
    # (5.7+) released by...?" after 5.6 came out); one that was already in it stays blocked
    for entered, blocked in ((NOW - 86400, {"a"}), (NOW, {"a"}), (NOW + 40 * 86400, set())):
        r.stories = {"a": dict(_story("a"), entered_ts=entered)}
        assert r.read_as_out() == blocked, entered


# ── Open now in steps, against one run of the same day ──────────────────────

def test_open_now_in_steps_makes_the_list_one_run_makes():
    import test_watchlist_opennow as TO
    from watchlist import net
    run = "daily:" + local_day(TO.NOW)
    api, w = FakeApi(), FakeWorker()
    _seed_state(api)
    client = TO.FakeClient()
    with Patch((net, "walk_open_events", lambda min_volume=0: list(TO.EVENTS)), (news, "search", TO.fake_search),
               (O, "open_client", lambda **kw: client), (O, "make_step_client", lambda **kw: client),
               (requests.Session, "post", _no_gemini)):
        w.results[run] = {"daily:work": {"now": TO.NOW, "work": {}}}
        for kind in ("open.walk", "open.name", "open.news", "open.read", "open.out", "open.publish"):
            got = getattr(steps, kind.replace(".", "_"))(Ctx(api, w, kind, run=run, now=TO.NOW))
            assert got is None, (kind, got)
        assert len(w.news) == len({k for k in w.news})                     # each search stored once
        # the searches go out 10 to a checkpoint, none left behind
        assert len(w.news_sends) == math.ceil(len(w.news) / 10) and sum(w.news_sends) == len(w.news), w.news_sends
        searched = len(w.news)
        # a second pass of the news step searches nothing: the rows stand
        steps.open_news(Ctx(api, w, "open.news", run=run, now=TO.NOW))
        assert len(w.news) == searched
    h, doc = blobs.get_json(api, "site:open.json")
    stepped = [(c["id"], c["place"]) for c in doc["days"][0]["cards"]]
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "open.json")
        O.daily(conn=store.connect(":memory:"), now=TO.NOW, client=TO.FakeClient(), walk=lambda: TO.EVENTS,
                search=TO.fake_search, out_path=out, sleep=lambda s: None, workers=1)
        with open(out) as f:
            single = [(c["id"], c["place"]) for c in json.load(f)["days"][0]["cards"]]
    assert stepped == single and stepped, (stepped, single)
    assert doc["days"][0]["day"] == local_day(TO.NOW) and doc["generated_at"].endswith("-05:00")
    # the readings went out as results and were folded into the saved state
    assert any(k.startswith("open.read:open_answers:") for k in w.results[run])
    assert any(k.startswith("open.out:open_answers:") for k in w.results[run])
    fresh = steps.State(Ctx(api, w, "daily.end", run=run)).load()
    assert O.latest_day(fresh.conn)["day"] == local_day(TO.NOW)


def test_a_late_news_step_still_sends_every_finished_search():
    api, w = _fresh()
    client, searched = TO.FakeClient(), []
    run = _open_day(api, w, client, kinds=("open.walk", "open.name"))

    def search(q, **kw):
        searched.append(q)
        return TO.fake_search(q, **kw)
    left = lambda: 250.0 if len(searched) < 3 else 10.0                    # spent after 3 searches
    with _gated(client, search=search), Patch((steps, "NEWS_SEND", 2)):
        got = steps.open_news(Ctx(api, w, "open.news", run=run, now=TO.NOW, left=left))
    assert got is not None and got[0] == "partial" and len(w.news) == 3 and w.news_sends == [2, 1], (got, w.news_sends)


def test_open_read_goes_on_to_the_places_second_readings():
    # the step's deadline comes right after the last first reading, so the places' second readings are not made:
    # open.read goes on where it stopped (partial), and its next pass reads them; the day has its three cards.
    # When the run cannot go on, what it left reaches the day's record, so the catch-up reads it
    import test_watchlist_opennow as TO
    from watchlist import net
    run = "daily:" + local_day(TO.NOW)
    for resumed in (True, False):
        api, w = FakeApi(), FakeWorker()
        _seed_state(api)
        client = TO.FakeClient()
        with Patch((net, "walk_open_events", lambda min_volume=0: list(TO.EVENTS)), (news, "search", TO.fake_search),
                   (O, "open_client", lambda **kw: client), (O, "make_step_client", lambda **kw: client),
                   (requests.Session, "post", _no_gemini)):
            w.results[run] = {"daily:work": {"now": TO.NOW, "work": {}}}
            for kind in ("open.walk", "open.name", "open.news"):
                getattr(steps, kind.replace(".", "_"))(Ctx(api, w, kind, run=run, now=TO.NOW))
            left = lambda: 250.0 if len(client.steps_asked()) < 3 else 10.0      # spent after the 3 first readings
            got = steps.open_read(Ctx(api, w, "open.read", run=run, now=TO.NOW, left=left))
            assert got is not None and got[0] == "partial" and len(client.steps_asked()) == 3, got
            assert len(w.results[run]["open.read:left"]["left"]["steps 2"]) == 3
            if resumed:
                assert steps.open_read(Ctx(api, w, "open.read", run=run, now=TO.NOW)) is None
                assert len(client.steps_asked()) == 6                          # the three second readings
            for kind in ("open.out", "open.publish"):
                ctx = Ctx(api, w, kind, run=run, now=TO.NOW)
                getattr(steps, kind.replace(".", "_"))(ctx)
        h, doc = blobs.get_json(api, "site:open.json")
        fresh = steps.State(Ctx(api, w, "daily.end", run=run)).load()
        info = O.latest_day(fresh.conn)["info"]
        if resumed:
            assert len(doc["days"][0]["cards"]) == 3 and ctx.meta_sent["left"] == 0, doc["days"][0]["cards"]
            assert not info["left_for_next_run"]
        else:
            assert info["left_for_next_run"] == {"steps 2": 3} and ctx.meta_sent["left"] == 3, info


def test_the_carry_keeps_the_step_model_apart_from_the_checks():
    # open.read's model being down only stops the step readings (steps_down: the list is made without them);
    # open.out's means no new cards today (down)
    api, w = FakeApi(), FakeWorker()
    ctx = Ctx(api, w, "open.publish")
    ctx.checkpoint(results=[("open.read:left", {"left": {"steps 1": ["a"], "steps 2": []}, "step_failed": [],
                                                "step_failed_busy": [], "down": None,
                                                "down_busy": False, "steps_down": "step reading: refused",
                                                "steps_down_busy": False, "found": 1}),
                            ("open.out:left", {"left": {"already out": ["b"]}, "step_failed": [],
                                               "step_failed_busy": [], "down": "readings: busy", "down_busy": True,
                                               "steps_down": None, "steps_down_busy": False, "found": 2})])
    c = steps._carry(ctx)
    assert (c["steps_down"], c["steps_down_busy"], c["down"], c["down_busy"]) == ("step reading: refused", False,
                                                                                  "readings: busy", True)
    assert c["left"] == {"steps 1": ["a"], "steps 2": [], "already out": ["b"]} and c["found"] == 3
    # a day whose news was down: open.read made no step readings either (its "down"), so the step cards are kept
    ctx.checkpoint(results=[("open.read:left", {"left": {"steps 1": [], "steps 2": []}, "step_failed": [],
                                                "step_failed_busy": [], "down": O.NEWS_DOWN, "down_busy": False,
                                                "steps_down": None, "steps_down_busy": False, "found": 0})])
    assert (steps._carry(ctx)["steps_down"], steps._carry(ctx)["steps_down_busy"]) == (O.NEWS_DOWN, False)


# ── Open now waits for a free model (steps.Gate) ────────────────────────────

GATE_DAY = local_day(TO.NOW)                          # 2026-11-13; TO.NOW is 04:00 in Toronto
DEADLINE = C.toronto_at(GATE_DAY, C.CONTRACT["schedule"]["daily_deadline"])     # 23:00


class Steps(TO.FakeClient):
    """The step model for the gate's tests: TO.FakeClient's readings and probe (probe_says), and fail(prompt, n)
    for the n-th step prompt: None (answered), "busy" (503), "timeout" (no answer in 120 s), "deadline" (a busy
    answer, then the step's deadline cuts the retry wait: backend.outcomes.OutOfTime), "cut" (the deadline with
    no busy answer), "refused" (401). answered: the step prompts it answered."""

    models = ("fake-gemma",)

    def __init__(self, fail=None, **kw):
        super().__init__(**kw)
        self.fail, self.lock, self.n, self.answered = fail, threading.Lock(), 0, []

    def generate(self, prompt, schema=None):
        if "Market question:" not in prompt:
            return super().generate(prompt, schema)
        with self.lock:
            self.n += 1
            n = self.n
        how = self.fail(prompt, n) if self.fail else None
        if how is None:
            got = super().generate(prompt, schema)
            with self.lock:
                self.answered.append(prompt)
            return got
        with self.lock:
            self.prompts.append(prompt)
            self.stats["busy"] += how in ("busy", "timeout", "deadline")
        if how == "busy":
            raise ai.GeminiError("fake-gemma: HTTP 503: high demand", status=503, model="fake-gemma")
        if how == "timeout":
            raise ai.GeminiError("fake-gemma: no answer within 120 s", model="fake-gemma")
        if how == "refused":
            raise ai.GeminiError("fake-gemma: HTTP 401: API key not valid", status=401, model="fake-gemma")
        if how == "deadline":
            raise outcomes.OutOfTime("a retry of the model: a wait of 30 s does not fit in the 12 s left")
        raise outcomes.OutOfTime("a fake-gemma request: 2 s left to the step's deadline")


def _gated(client, step_client=None, search=TO.fake_search):
    """The open list's fakes for a step: the walk, the news, both clients (whatever gated says), no network."""
    from watchlist import net
    return Patch((net, "walk_open_events", lambda min_volume=0: list(TO.EVENTS)), (news, "search", search),
                 (O, "open_client", lambda **kw: client),
                 (O, "make_step_client", lambda **kw: step_client if step_client is not None else client),
                 (requests.Session, "post", _no_gemini))


class BusyAfter(TO.FakeClient):
    """The open model for the gate's tests: TO.FakeClient, whose requests of one kind (prefix: the names or the
    "already out" prompt) answer the first `ok`, then 503 (high demand) every try. answered: the prompts of that
    kind it answered."""

    def __init__(self, prefix, ok):
        super().__init__()
        self.prefix, self.ok, self.answered = prefix, ok, []

    def generate(self, prompt, schema=None):
        if prompt.startswith(self.prefix):
            if len(self.answered) >= self.ok:
                self.prompts.append(prompt)
                self.stats["busy"] += 1
                raise ai.GeminiError("fake-lite: HTTP 503: high demand", status=503, model="fake-lite")
            self.answered.append(prompt)
        return super().generate(prompt, schema)


def _tight():
    """A claim's time left that keeps the open client's wait between two busy tries (BUSY_WAIT, never longer than
    the time left) under a tenth of a second, while every request still starts."""
    return steps.MODEL_NEED + 0.05


def _readings(w, run, kind):
    """The model's readings a run's step (kind) stored as result rows, the code's own ("rule") aside."""
    return [k for k, v in w.results[run].items()
            if k.startswith(f"{kind}:open_answers:") and v["row"].get("model") != "rule"]


def _octx(api, w, kind, run, now=None, **kw):
    """A claim of a daily run's job: its clock (the run's start by default) and the run's 23:00 deadline."""
    day = C.run_day(run)
    return Ctx(api, w, kind, run=run, now=now or C.toronto_at(day, "04:00"),
               deadline=kw.pop("deadline", C.toronto_at(day, C.CONTRACT["schedule"]["daily_deadline"])), **kw)


def _open_day(api, w, client, kinds=("open.walk", "open.name", "open.news"), now=TO.NOW, search=TO.fake_search,
              slot=""):
    """A daily run's open steps (kinds) with the fakes, every one done; returns the run's id."""
    run = f"daily:{slot}{local_day(now)}"
    w.results.setdefault(run, {})["daily:work"] = {"now": now, "work": {}}
    with _gated(client, search=search):
        for kind in kinds:
            got = getattr(steps, kind.replace(".", "_"))(_octx(api, w, kind, run, now))
            assert got is None, (kind, got)
    return run


def _fresh():
    api, w = FakeApi(), FakeWorker()
    _seed_state(api)
    return api, w


def test_a_news_feed_that_refuses_keeps_the_last_cards():
    api, w = _fresh()
    client, kinds = TO.FakeClient(), ("open.read", "open.out", "open.publish")
    _open_day(api, w, client, kinds=("open.walk", "open.name", "open.news") + kinds)
    cards = [c["id"] for c in blobs.get_json(api, "site:open.json")[1]["days"][0]["cards"]]
    day2 = TO.NOW + 86400
    run = _open_day(api, w, client, kinds=("open.walk", "open.name"), now=day2)
    asked = []

    def refused(q, **kw):
        asked.append(q)
        raise news.NewsError("news search: HTTP 429", transient=True)
    with _gated(client, search=refused), Patch((steps, "_sleep", lambda ctx, s: None)):
        assert raises(lambda: steps.open_news(_octx(api, w, "open.news", run, day2)),
                      outcomes.Later).reason == "news_limited"
        assert len(asked) == O.NEWS_DOWN_AFTER * O.NEWS_TRIES
        assert steps.open_news(_octx(api, w, "open.news", run, day2, laters=3)) is None
        for kind in kinds:
            assert getattr(steps, kind.replace(".", "_"))(_octx(api, w, kind, run, day2)) is None
    day = blobs.get_json(api, "site:open.json")[1]["days"][0]
    assert day["day"] == local_day(day2) and day["status"] == O.STATUS_STALE
    assert cards and [c["id"] for c in day["cards"]] == cards


def test_one_failed_open_search_and_an_empty_walk_are_asked_again():
    from watchlist import net
    api, w = _fresh()
    client = TO.FakeClient()
    run, failed = _open_day(api, w, client, kinds=("open.walk", "open.name")), []

    def one_fails(q, **kw):
        if not failed or q == failed[0]:
            failed.append(q)
            raise news.NewsError("news search: HTTP 503", transient=True)
        return TO.fake_search(q, **kw)
    with _gated(client, search=one_fails), Patch((steps, "_sleep", lambda ctx, s: None)):
        assert raises(lambda: steps.open_news(_octx(api, w, "open.news", run)), outcomes.Later).reason == "news_limited"
        stored = len(w.news)
        assert stored and steps.open_news(_octx(api, w, "open.news", run, laters=3)) is None and len(w.news) == stored
    with Patch((net, "walk_open_events", lambda min_volume=0: [])):
        assert raises(lambda: steps.open_walk(_octx(api, w, "open.walk", run)),
                      outcomes.Later).reason == "polymarket_down"


def test_the_watchlist_look_comes_back_when_polymarket_is_down():
    from pipeline import polymarket_api
    api, w = _fresh()
    looked = []

    def down(conn, story, site):
        looked.append(story)
        raise polymarket_api.PolymarketAPIError("gave up after 4 attempts", status=503)
    run = "daily:2026-11-19"
    w.results[run] = {"daily:work": {"now": NOW, "work": {"watched": [{"story": s} for s in "abc"]}}}
    with Patch((sync, "story_markets", down)):
        assert raises(lambda: steps.watch_check(Ctx(api, w, "watch.check")), outcomes.Later).reason == "polymarket_down"
        assert looked == ["a"]
        assert steps.watch_check(Ctx(api, w, "watch.check", laters=3)) is None       # then on without them
    assert looked == ["a", "a", "b", "c"] and w.results[run]["watch:done"] == {"finished": []}


def test_each_runs_watchlist_look_asks_its_own_site():
    from pipeline import polymarket_api
    work = {"watched": [{"story": "link:some-slug"}, {"story": "link:kalshi:kxfoo-27jan01-t3.5"}]}
    for run, ours, slug in (("daily:2026-11-19", "polymarket", "some-slug"), (KRUN, "kalshi", "kxfoo-27jan01-t3.5")):
        api, w = _fresh()
        asked = []
        w.results[run] = {"daily:work": {"now": NOW, "work": work}}

        def down(site):
            def fetch_market(s):
                asked.append((site, s))
                raise PolymarketAPIError("HTTP 503", status=503)
            return fetch_market
        with Patch((polymarket_api, "fetch_market", down("polymarket")), (kalshi_api, "fetch_market", down("kalshi"))):
            e = raises(lambda: steps.watch_check(Ctx(api, w, "watch.check", run=run)), Later)
        assert e.reason == "polymarket_down" and asked == [(ours, slug)]


def test_the_readings_found_add_up_over_a_jobs_claims():
    r = O.Run(store.connect(":memory:"), NOW)
    r.found = 3
    first = steps._left_of(r, steps.READ_LEFT)
    r.found = 0
    assert first["found"] == 3 and steps._left_of(r, steps.READ_LEFT, first)["found"] == 3


def test_a_gated_step_probes_only_when_it_has_work():
    # no story has a headline to read: open.read asks nothing, so it never checks its model (no record) and ends
    # done; open.name, which has stories to name, checked its own once
    api, w = _fresh()
    client, gemma = TO.FakeClient(), Steps()
    nothing = lambda query, after=None, before=None, limit=None: []       # noqa: E731
    run = _open_day(api, w, client, search=nothing)
    with _gated(client, gemma, search=nothing):
        assert steps.open_read(_octx(api, w, "open.read", run)) is None
    assert gemma.probed == 0 and gemma.prompts == [] and "gate:open.read" not in w.results[run]
    assert client.probed == 1 and w.results[run]["gate:open.name"]["state"] == "free"


def test_a_busy_probe_sends_the_step_to_wait_without_pausing():
    api, w = _fresh()
    client, gemma = TO.FakeClient(), Steps()
    run = _open_day(api, w, client)
    gemma.probe_says = "busy"
    with _gated(client, gemma):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
    assert e.reason == "waiting" and e.run_after == TO.NOW + steps.PROBE_EVERY_S == TO.NOW + 600
    assert e.pause_lane_until is None                                     # the closed list shares the lane
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "busy" and rec["checks"] == rec["busy_checks"] == 1 and rec["busy_since"] == TO.NOW
    assert rec["spells"] == [[TO.NOW, None]] and rec["next_at"] == e.run_after and rec["model"] == K.STEP_MODEL
    assert rec["last"]["result"] == "busy" and rec["last"]["status"] == 503 and rec["last"]["at"] == TO.NOW
    # the step readings only rank: open.read waits 2 hours after its first check at most (06:00), never until 22:00
    assert rec["stop_at"] == C.toronto_at(GATE_DAY, "06:00") == TO.NOW + steps.GATE_WAIT_MAX_S["open.read"]
    assert not rec.get("wasted")                                          # not let in
    assert gemma.probed == 1 and gemma.steps_asked() == []                # no step prompt
    left = w.results[run]["open.read:left"]
    assert sorted(left["left"]["steps 1"]) == sorted([TO.ROE_K, TO.ACME_K, TO.RUR_K]) and left["down"] is None


def test_a_waiting_step_checks_before_loading_anything():
    api, w = _fresh()
    client, gemma = TO.FakeClient(), Steps()
    run = _open_day(api, w, client)
    gemma.probe_says = "busy"
    with _gated(client, gemma):
        raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
        # the next claim: the record says busy, so it probes first; busy again: no blob read (no scratch, no state)
        calls = len(api.log)
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 600)), Later)
        assert e.reason == "waiting" and e.run_after == TO.NOW + 1200 and e.pause_lane_until is None
        assert api.log[calls:] == [] and gemma.probed == 2 and gemma.steps_asked() == [], api.log[calls:]
        rec = w.results[run]["gate:open.read"]
        assert rec["checks"] == rec["busy_checks"] == 2 and rec["busy_since"] == TO.NOW and len(rec["spells"]) == 1
        # free: it reads, and ends done; the busy spell is closed
        gemma.probe_says = "free"
        got = steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 1200))
    assert got is None and gemma.probed == 3 and len(gemma.steps_asked()) == 6, (got, len(gemma.steps_asked()))
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "free" and rec["waited_s"] == (TO.NOW + 1200) - TO.NOW and rec["busy_since"] is None
    assert rec["spells"] == [[TO.NOW, TO.NOW + 1200]] and rec["checks"] == 3


def test_busy_part_way_keeps_the_readings():
    # the step model answers two readings, then turns busy: the claim stops asking, keeps both readings and waits;
    # the next claim (the model free) asks only what is missing, and the day's list is an uninterrupted run's
    api, w = _fresh()
    client, busy = TO.FakeClient(), [True]
    gemma = Steps(fail=lambda p, n: "busy" if busy[0] and n > 2 else None)
    run = _open_day(api, w, client)
    with _gated(client, gemma):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
        assert e.reason == "waiting" and e.pause_lane_until is None and e.run_after == TO.NOW + 600
        first = list(gemma.answered)
        stored = [k for k in w.results[run] if k.startswith("open.read:open_answers:")]
        assert len(first) == 2 and len(stored) == 2, (len(first), stored)
        rec = w.results[run]["gate:open.read"]
        assert rec["state"] == "busy" and rec["wasted"] == 0 and rec["checks"] == 1       # it stored something
        busy[0] = False
        assert steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 600)) is None
        again = gemma.answered[len(first):]
        # what an uninterrupted claim asks (three first readings, three second), each once in all: none asked again
        # (a story's second reading of one headline is the same prompt as its first, so the count tells)
        assert len(first) + len(again) == 6, (len(first), len(again))
        stored = {(v["row"]["story"], v["row"]["run"]) for k, v in w.results[run].items()
                  if k.startswith("open.read:open_answers:")}
        assert stored == {(k, n) for k in (TO.ROE_K, TO.ACME_K, TO.RUR_K) for n in (1, 2)}, stored
        assert w.results[run]["gate:open.read"]["checks"] == 2                # one probe a claim
        for kind in ("open.out", "open.publish"):
            assert getattr(steps, kind.replace(".", "_"))(_octx(api, w, kind, run, now=TO.NOW + 900)) is None
    h, doc = blobs.get_json(api, "site:open.json")
    stepped = [(c["id"], c["place"]) for c in doc["days"][0]["cards"]]
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        out = os.path.join(tmp, "open.json")
        O.daily(conn=store.connect(":memory:"), now=TO.NOW, client=TO.FakeClient(), walk=lambda: TO.EVENTS,
                search=TO.fake_search, out_path=out, sleep=lambda s: None, workers=1)
        with open(out) as f:
            single = [(c["id"], c["place"]) for c in json.load(f)["days"][0]["cards"]]
    assert stepped == single and len(stepped) == 3 and doc["days"][0]["status"] == "updated", (stepped, single)


def test_one_busy_failure_ends_the_claim_waiting():
    # one busy failure among the three first readings: the claim goes on (the other two, and their second
    # readings for the places, are stored), then waits for the story left, rather than ending done
    api, w = _fresh()
    client = TO.FakeClient()
    gemma = Steps(fail=lambda p, n: "busy" if TO.RUR_Q in p else None)
    run = _open_day(api, w, client)
    with _gated(client, gemma):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
    assert e.reason == "waiting" and e.run_after == TO.NOW + 600
    stored = {(v["row"]["story"], v["row"]["run"]) for k, v in w.results[run].items()
              if k.startswith("open.read:open_answers:")}
    assert stored == {(TO.ROE_K, 1), (TO.ACME_K, 1), (TO.ROE_K, 2), (TO.ACME_K, 2)}, stored
    left = w.results[run]["open.read:left"]
    assert left["left"]["steps 1"] == [TO.RUR_K] and left["down"] is None and not left["step_failed"], left


def test_claims_that_store_nothing_back_off():
    # a busy probe, then free probes each followed by readings that time out: every claim let in that stores
    # nothing doubles the wait (10, 20, 40, then 60 minutes at most); one that stores a reading brings it back
    api, w = _fresh()
    client = TO.FakeClient()
    gemma = Steps(fail=lambda p, n: "timeout")
    run = _open_day(api, w, client)
    gemma.probe_says = ["busy", "free"]
    now, waits = TO.NOW, []
    saved = dict(steps.GATE_WAIT_MAX_S)
    steps.GATE_WAIT_MAX_S.clear()      # the back-off alone (its 2-hour cap: test_waiting_stops_at_the_stop_time)
    try:
        with _gated(client, gemma):
            for _ in range(5):
                e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run, now=now)), Later)
                assert e.reason == "waiting" and e.pause_lane_until is None
                waits.append(e.run_after - now)
                now = e.run_after
            assert waits == [600, 1200, 2400, 3600, 3600], waits
            rec = w.results[run]["gate:open.read"]
            assert rec["wasted"] == rec["wasted_total"] == 4 and rec["checks"] == 5 and not gemma.answered
            assert not [k for k in w.results[run] if k.startswith("open.read:open_answers:")]
            start = gemma.n
            gemma.fail = lambda p, n: None if n == start + 1 else "busy"     # one reading stored, then busy
            e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run, now=now)), Later)
            assert e.run_after - now == 600 and len(gemma.answered) == 1
            rec = w.results[run]["gate:open.read"]
            assert rec["wasted"] == 0 and rec["wasted_total"] == 4
    finally:
        steps.GATE_WAIT_MAX_S.update(saved)


def test_the_backends_out_of_time_is_caught():
    # the step's deadline cuts a retry wait after a busy answer (backend.outcomes.OutOfTime from inside generate),
    # with nothing stored: the claim waits for a free model instead of going out partial and being claimed again
    api, w = _fresh()
    client = TO.FakeClient()
    gemma = Steps(fail=lambda p, n: "deadline")
    run = _open_day(api, w, client)
    with _gated(client, gemma):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
    assert e.reason == "waiting" and e.run_after == TO.NOW + 1200       # let in by a free probe, read nothing
    assert w.results[run]["gate:open.read"]["wasted"] == 1
    # the deadline after a stored reading, with no busy answer: partial, as today (claimed again at once)
    api, w = _fresh()
    client = TO.FakeClient()
    gemma = Steps(fail=lambda p, n: None if n == 1 else "cut")
    run = _open_day(api, w, client)
    with _gated(client, gemma):
        got = steps.open_read(_octx(api, w, "open.read", run))
    assert got is not None and got[0] == "partial", got
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "free" and not rec.get("next_at") and not rec.get("wasted")
    assert len([k for k in w.results[run] if k.startswith("open.read:open_answers:")]) == 1


def test_a_claim_that_stores_readings_starts_the_count_of_wasted_ones_again():
    # a claim let in by a free probe that stores nothing doubles the next wait (wasted); the next claim that stores
    # readings and ends done starts that count again (Gate.went_on), so a later busy spell waits 10 minutes first
    api, w = _fresh()
    client = TO.FakeClient()
    gemma = Steps(fail=lambda p, n: "timeout")
    run = _open_day(api, w, client)
    with _gated(client, gemma):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
        assert e.run_after == TO.NOW + 1200 and w.results[run]["gate:open.read"]["wasted"] == 1
        gemma.fail = None
        assert steps.open_read(_octx(api, w, "open.read", run, now=e.run_after)) is None
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "free" and rec["wasted"] == 0 and rec["wasted_total"] == 1, rec
    assert len(gemma.answered) == 6


def test_open_out_waits_for_a_busy_model():
    # the "already out" step's own wait: a busy probe before its first request sends it to wait (Later "waiting",
    # the lane never paused) with nothing asked and its stories kept for the next claim
    api, w = _fresh()
    client = TO.FakeClient()
    run = _open_day(api, w, client, kinds=("open.walk", "open.name", "open.news", "open.read"))
    client.probe_says = "busy"
    with _gated(client):
        e = raises(lambda: steps.open_out(_octx(api, w, "open.out", run)), Later)
    assert e.reason == "waiting" and e.run_after == TO.NOW + 600 and e.pause_lane_until is None
    rec = w.results[run]["gate:open.out"]
    assert rec["state"] == "busy" and rec["checks"] == rec["busy_checks"] == 1 and rec["model"] == K.OPEN_MODEL
    assert rec["stop_at"] == DEADLINE - 600 and not rec.get("wasted")       # not let in
    assert client.outs_asked() == [] and not _readings(w, run, "open.out")    # nothing asked
    left = w.results[run]["open.out:left"]
    assert left["left"]["already out"] and left["down"] is None and not left["down_busy"], left
    # busy answers after one reading was stored (one story a request here): that reading is kept and the step waits
    # (10 minutes: it stored something); the next claim, the model free, asks only the stories still missing
    api, w = _fresh()
    client = BusyAfter(O.OUT_PROMPT, 1)
    run = _open_day(api, w, client, kinds=("open.walk", "open.name", "open.news", "open.read"))
    with _gated(client), Patch((K, "STORIES_PER_REQUEST", 1)):
        e = raises(lambda: steps.open_out(_octx(api, w, "open.out", run, left=_tight)), Later)
        assert e.reason == "waiting" and e.run_after == TO.NOW + 600 and e.pause_lane_until is None
        assert len(client.answered) == len(_readings(w, run, "open.out")) == 1
        assert len(client.outs_asked()) == 1 + O.GATED_OPEN_BUSY_TRIES          # the busy request: its two tries
        rec = w.results[run]["gate:open.out"]
        assert rec["state"] == "busy" and rec["checks"] == 1 and rec["wasted"] == 0, rec
        left = w.results[run]["open.out:left"]
        assert left["left"]["already out"] and left["down"] is None and not left["down_busy"], left
        client.ok = 99
        assert steps.open_out(_octx(api, w, "open.out", run, now=TO.NOW + 600)) is None
    assert len(client.answered) == len(set(client.answered)) == len(_readings(w, run, "open.out")) > 1, \
        client.answered                                                       # none asked twice
    rec = w.results[run]["gate:open.out"]
    assert rec["state"] == "free" and rec["checks"] == 2 and rec["waited_s"] == 600, rec
    assert not w.results[run]["open.out:left"]["left"]["already out"]


def test_open_name_waits_for_a_busy_model():
    # naming's own wait: a busy probe sends open.name to wait before any names or reveal-date request; names stored
    # before busy answers are kept (the wait 10 minutes: it stored something), and the next claim, the model free,
    # names only the stories still unnamed, then reads the reveal dates
    api, w = _fresh()
    client = TO.FakeClient()
    run = _open_day(api, w, client, kinds=("open.walk",))
    client.probe_says = "busy"
    with _gated(client):
        e = raises(lambda: steps.open_name(_octx(api, w, "open.name", run)), Later)
        assert e.reason == "waiting" and e.run_after == TO.NOW + 600 and e.pause_lane_until is None
        rec = w.results[run]["gate:open.name"]
        assert rec["state"] == "busy" and rec["checks"] == 1 and rec["stop_at"] == DEADLINE - 3600, rec
        assert client.prompts == [] and not [k for k in w.results[run] if k.startswith("open.name:")]
        client.probe_says = "free"
        assert steps.open_name(_octx(api, w, "open.name", run, now=TO.NOW + 600)) is None
    assert any(p.startswith("You fill in names") for p in client.prompts)
    assert any(p.startswith("You label prediction markets") for p in client.prompts)     # none while it waited
    api, w = _fresh()
    client = BusyAfter("You fill in names", 1)
    run = _open_day(api, w, client, kinds=("open.walk",))
    with _gated(client), Patch((O, "NAMES_PER_REQUEST", 1)):
        e = raises(lambda: steps.open_name(_octx(api, w, "open.name", run, left=_tight)), Later)
        assert e.reason == "waiting" and e.run_after == TO.NOW + 600 and e.pause_lane_until is None
        rec = w.results[run]["gate:open.name"]
        assert rec["state"] == "busy" and rec["wasted"] == 0 and len(client.answered) == 1, rec
        assert [k for k in w.results[run] if k.startswith("open.name:open_filings:")]        # its names kept
        assert not [p for p in client.prompts if p.startswith("You label prediction markets")]
        client.ok = 99
        assert steps.open_name(_octx(api, w, "open.name", run, now=TO.NOW + 600)) is None
    assert len(client.answered) == len(set(client.answered)) > 1, client.answered    # each story named once
    assert w.results[run]["gate:open.name"]["state"] == "free"


def test_waiting_stops_at_the_stop_time():
    api, w = _fresh()
    client, gemma = TO.FakeClient(), Steps()
    run = _open_day(api, w, client)
    gemma.probe_says = "busy"
    # the step readings only rank, so open.read stops waiting 2 hours after its first check (04:00), long before the
    # run's deadline less GATE_STOP_S (22:00): a busy Gemma never holds the day's list back
    stop = TO.NOW + steps.GATE_WAIT_MAX_S["open.read"]
    assert stop == C.toronto_at(GATE_DAY, "06:00") < DEADLINE - steps.GATE_STOP_S["open.read"]
    with _gated(client, gemma):
        raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)                   # 04:00: busy
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run, now=stop - 300)), Later)
        assert e.run_after == stop                                        # never past the stop time
        ctx = _octx(api, w, "open.read", run, now=stop)
        assert steps.open_read(ctx) is None                               # busy at the stop time: done
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "gave_up" and rec["gave_up_at"] == stop and rec["checks"] == 3, rec
    assert rec["waited_s"] == stop - TO.NOW and rec["spells"] == [[TO.NOW, stop]] and rec["busy_since"] is None
    # the step readings only rank: open.read's row says its step model gave up (steps_down), not that the day has
    # no list ("down" is the "already out" step's)
    left = w.results[run]["open.read:left"]
    assert left["steps_down"] == O.WAITED_OUT and left["steps_down_busy"] is True and left["down"] is None
    assert sorted(left["left"]["steps 1"]) == sorted([TO.ROE_K, TO.ACME_K, TO.RUR_K])    # what it left, kept
    # the note says what happened to the readings at the give-up, not the list's outcome (open.out and open.publish
    # have not run yet)
    note = (f"Open now: {K.STEP_MODEL} stayed busy from 04:00 to 06:00 (3 checks); its step readings stopped; the "
            f"list is made without them")
    assert note in ctx.meta_sent["problems"], ctx.meta_sent
    assert gemma.steps_asked() == []
    # open.out waits until 22:50
    stop_out = DEADLINE - 600
    w.results[run]["gate:open.out"] = {"kind": "open.out", "model": K.OPEN_MODEL, "state": "busy", "checks": 2,
                                       "busy_checks": 2, "first_at": TO.NOW, "busy_since": TO.NOW + 3600,
                                       "spells": [[TO.NOW + 3600, None]], "waited_s": 0}
    client.probe_says = "busy"
    with _gated(client, gemma):
        e = raises(lambda: steps.open_out(_octx(api, w, "open.out", run, now=stop_out - 60)), Later)
        assert e.run_after == stop_out and e.pause_lane_until is None
        ctx = _octx(api, w, "open.out", run, now=stop_out)
        assert steps.open_out(ctx) is None
    assert w.results[run]["gate:open.out"]["state"] == "gave_up"
    assert w.results[run]["open.out:left"]["down"] == O.WAITED_OUT and not client.outs_asked()
    assert any(p.endswith("the list kept its last cards") for p in ctx.meta_sent["problems"])
    # open.name stops waiting at 22:00 too, names nothing more, and the run goes on to its publish
    w.results[run]["gate:open.name"] = dict(w.results[run]["gate:open.out"], kind="open.name", state="busy",
                                            busy_since=TO.NOW, spells=[[TO.NOW, None]])
    names = len(client.prompts)
    with _gated(client, gemma):
        ctx = _octx(api, w, "open.name", run, now=DEADLINE - 3600)
        assert steps.open_name(ctx) is None
        assert w.results[run]["gate:open.name"]["state"] == "gave_up" and "open.name:left" not in w.results[run]
        assert any(p.endswith("unnamed stories wait for the next run") for p in ctx.meta_sent["problems"])
        assert len(client.prompts) == names                                # nothing asked
        assert steps.open_publish(_octx(api, w, "open.publish", run, now=DEADLINE - 300)) is None
    day = O.latest_day(steps.State(_octx(api, w, "daily.end", run)).load().conn)
    assert day["day"] == GATE_DAY and day["status"] == "not updated today" and day["cards"] == []


def test_unavailable_probes_go_on():
    # a probe that finds the quota spent, the key refused, the model gone or the request refused: no wait; the step
    # runs as today and meets the same answer itself (a refused key: the model down for the day, so the publish
    # gives "not updated today"), and the record says why
    statuses = {"quota": 429, "refused": 403, "gone": 404, "error": 400}
    for said, status in statuses.items():
        api, w = _fresh()
        client = TO.FakeClient()
        gemma = Steps(fail=(lambda p, n: "refused") if said == "refused" else None)
        gemma.probe_says = said
        run = _open_day(api, w, client)
        with _gated(client, gemma):
            assert steps.open_read(_octx(api, w, "open.read", run)) is None, said          # no Later
            rec = w.results[run]["gate:open.read"]
            assert rec["state"] == "unavailable" and gemma.probed == 1, (said, rec)
            assert rec["unavailable"] == {"result": said, "status": status, "why": f"fake {said}"}, rec
            if said == "refused":
                # the step model's key refused: its readings stop, and the day's list is made without them
                left = w.results[run]["open.read:left"]
                assert left["steps_down"].startswith("step reading: the key was refused") and not left["steps_down_busy"]
                assert left["down"] is None
                for kind in ("open.out", "open.publish"):
                    ctx = _octx(api, w, kind, run)
                    assert getattr(steps, kind.replace(".", "_"))(ctx) is None
                day = O.latest_day(steps.State(_octx(api, w, "daily.end", run)).load().conn)
                assert day["status"] == "updated" and len(day["cards"]) == 3, day["status"]
                assert all(c["place"] in ("deadline", "dated") for c in day["cards"]), day["cards"]
                assert any(p.startswith("Open now: the step readings stopped (step reading: the key was refused") and
                           p.endswith("the list was made without them") for p in ctx.meta_sent["problems"])
            else:
                assert len(gemma.steps_asked()) == 6 and not w.results[run]["open.read:left"]["down"], said
            # a later claim of the same job does not probe again: the record says the model answers
            assert steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 60)) is None
            assert gemma.probed == 1
    # a step waiting for a busy model whose next check finds its quota spent: the wait ends there (the spell
    # closed), and the step goes on as today
    api, w = _fresh()
    client, gemma = TO.FakeClient(), Steps()
    run = _open_day(api, w, client)
    gemma.probe_says = ["busy", "quota"]
    with _gated(client, gemma):
        raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
        assert steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 600)) is None
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "unavailable" and rec["busy_since"] is None and rec["waited_s"] == 600, rec
    assert rec["spells"] == [[TO.NOW, TO.NOW + 600]] and len(gemma.steps_asked()) == 6


class Chain(Steps):
    """The step reading's client with its fallback (opennow.make_step_client, 2026-12-04): fake-gemma, then
    fake-flash. says {model: "free" | "busy" | "quota"} (shared, so a test can change it between claims) answers
    probe(model) and the step prompts: a step prompt goes to the first model of chain() (a model passed over goes
    after the other) that says free, else it is busy (503). by: the model that answered each step prompt;
    probes: the models probed, in order."""

    models = ("fake-gemma", "fake-flash")

    def __init__(self, says):
        super().__init__()
        self.says, self.passed, self.by, self.probes = says, {}, [], []

    def pass_over(self, model, seconds=None):
        self.passed[model] = seconds is None or seconds > 0

    def chain(self):
        live = [m for m in self.models if m not in self.skip]
        return [m for m in live if not self.passed.get(m)] + [m for m in live if self.passed.get(m)]

    def probe(self, model=None):
        model = model or self.models[0]
        self.probed += 1
        self.probes.append(model)
        says = self.says[model]
        return {"model": model, "result": says, "status": {"free": 200, "busy": 503, "quota": 429}[says],
                "seconds": 0.5, "retry_after": 30 if says == "busy" else None,
                "why": None if says == "free" else f"fake {says}"}

    def generate(self, prompt, schema=None):
        if "Market question:" not in prompt:
            return super().generate(prompt, schema)
        for m in self.chain():
            if self.says[m] == "free":
                text, _, payload = super().generate(prompt, schema)
                with self.lock:
                    self.by.append(m)
                return text, m, payload
        with self.lock:
            self.prompts.append(prompt)
            self.stats["busy"] += 1
        raise ai.GeminiError("fake: HTTP 503: high demand", status=503, model=self.chain()[-1])


def _stored_models(w, run):
    """The models that made the step readings a run's open.read stored (the code's own "rule" ones aside)."""
    return {v["row"]["model"] for k, v in w.results[run].items()
            if k.startswith("open.read:open_answers:") and v["row"].get("model") != "rule"}


def test_a_busy_gemma_hands_the_step_readings_to_its_fallback():
    # Gemma busy at the claim's check and its fallback free: the claim reads on the fallback from its first request,
    # with no wait and no step prompt to Gemma; the record says so (state "fallback", Gemma's busy check kept as its
    # last) and the run's report names the fallback. The next claim with work checks Gemma first again
    api, w = _fresh()
    client = TO.FakeClient()
    says = {"fake-gemma": "busy", "fake-flash": "free"}
    step = Chain(says)
    run = _open_day(api, w, client)
    with _gated(client, step):
        assert steps.open_read(_octx(api, w, "open.read", run)) is None
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "fallback" and rec["last"]["result"] == "busy" and rec["last"]["status"] == 503, rec
    assert rec["fallback"]["model"] == "fake-flash" and rec["fallback"]["uses"] == 1, rec["fallback"]
    assert rec["fallback"]["first_at"] == TO.NOW and rec["checks"] == rec["busy_checks"] == 1
    assert not rec.get("busy_since") and not rec.get("spells") and step.probes == ["fake-gemma", "fake-flash"]
    assert step.passed == {"fake-gemma": True} and len(step.by) == 6 and set(step.by) == {"fake-flash"}, step.by
    assert _stored_models(w, run) == {"fake-flash"}
    assert steps._fallback_lines(_octx(api, w, "daily.end", run)) == [
        f"Open now's step readings ran on fake-flash while {K.STEP_MODEL} was busy (from 04:00)"]
    # the next claim with work: Gemma is free again, so it reads on Gemma (one probe, no look at the fallback)
    says["fake-gemma"] = "free"
    gate = steps.Gate(_octx(api, w, "open.read", run, now=TO.NOW + 600), "open.read", K.STEP_MODEL)
    again = Chain(says)
    assert gate.ready(again) and again.probes == ["fake-gemma"] and again.passed == {}
    assert w.results[run]["gate:open.read"]["state"] == "free"


def test_a_busy_gemma_with_no_free_fallback_waits_as_before():
    # the fallback's day spent (or busy) too: the step waits for Gemma as it did, its record Gemma's busy check
    api, w = _fresh()
    client = TO.FakeClient()
    step = Chain({"fake-gemma": "busy", "fake-flash": "quota"})
    run = _open_day(api, w, client)
    with _gated(client, step):
        e = raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
    assert e.reason == "waiting" and e.run_after == TO.NOW + 600 and e.pause_lane_until is None
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "busy" and rec["last"]["status"] == 503 and rec["last"]["retry_after"] == 30, rec
    assert rec["fallback"]["last"]["result"] == "quota" and not rec["fallback"].get("uses")
    assert step.by == [] and step.passed == {} and step.probes == ["fake-gemma", "fake-flash"]
    assert steps._fallback_lines(_octx(api, w, "daily.end", run)) == []


def test_a_waiting_step_reads_on_the_fallback_once_it_is_free():
    # both busy: the step waits; ten minutes on Gemma is still busy but the fallback is free: the claim's first
    # check (before anything is loaded, on a client of its own) sends it to the fallback, and the run's own client
    # passes Gemma over too, so no step prompt goes to Gemma; the busy spell ends there
    api, w = _fresh()
    client = TO.FakeClient()
    says, made = {"fake-gemma": "busy", "fake-flash": "busy"}, []

    def make(**kw):
        made.append(Chain(says))
        return made[-1]
    run = _open_day(api, w, client)
    with _gated(client, TO.FakeClient()), Patch((O, "make_step_client", make)):
        raises(lambda: steps.open_read(_octx(api, w, "open.read", run)), Later)
        says["fake-flash"] = "free"
        assert steps.open_read(_octx(api, w, "open.read", run, now=TO.NOW + 600)) is None
    first, run_client = made[-2], made[-1]                  # the second claim's check, then its run's client
    assert first.probes == ["fake-gemma", "fake-flash"] and run_client.probes == []
    assert run_client.passed == {"fake-gemma": True} and len(run_client.by) == 6 and set(run_client.by) == {"fake-flash"}
    rec = w.results[run]["gate:open.read"]
    assert rec["state"] == "fallback" and rec["waited_s"] == 600 and rec["spells"] == [[TO.NOW, TO.NOW + 600]], rec
    assert _stored_models(w, run) == {"fake-flash"}


def test_the_next_check_counts_from_the_busy_check_however_long_the_fallback_took():
    # wait.mjs's "later" on the stack (2026-12-04): Gemma's check answers 503 at once, and the look at its fallback (the
    # stand-in's 429 "per day") comes after the step client's 4.2 s spacing; the next check must still be
    # PROBE_EVERY_S after Gemma's check, not after the fallback's (it was 604 s). The check before the stop is still
    # set for the stop, the stop still gives up, and a claim let in still counts from its end
    api, w = _fresh()
    client = TO.FakeClient()
    says = {"fake-gemma": "busy", "fake-flash": "quota"}
    run = _open_day(api, w, client)

    class SlowFallback(Chain):
        """Chain whose look at the fallback takes 5 s on the claim's clock (the spacing and the answer)."""

        def __init__(self, ctx):
            super().__init__(says)
            self.ctx = ctx

        def probe(self, model=None):
            if model == "fake-flash":
                self.ctx._now += 5
            return super().probe(model)

    ctx = _octx(api, w, "open.read", run)
    with _gated(client, SlowFallback(ctx)):
        e = raises(lambda: steps.open_read(ctx), Later)
    rec = w.results[run]["gate:open.read"]
    assert rec["last"]["at"] == TO.NOW and ctx.now() == TO.NOW + 5 and rec["state"] == "busy", rec
    assert e.reason == "waiting" and e.run_after == rec["next_at"] == TO.NOW + steps.PROBE_EVERY_S, (e.run_after, rec)
    # five minutes before the stop (allday's clock move): that claim's next check is the stop itself
    stop = rec["stop_at"]
    ctx2 = _octx(api, w, "open.read", run, now=stop - 300)
    with _gated(client, SlowFallback(ctx2)):
        e2 = raises(lambda: steps.open_read(ctx2), Later)
    assert e2.run_after == w.results[run]["gate:open.read"]["next_at"] == stop, (e2.run_after, stop)
    # at the stop it gives up, as before
    ctx3 = _octx(api, w, "open.read", run, now=stop)
    with _gated(client, SlowFallback(ctx3)):
        assert steps.open_read(ctx3) is None
    assert w.results[run]["gate:open.read"]["state"] == "gave_up"
    # a claim let in (it read, then met a busy model) counts its next check from its end, as before
    api, w = _fresh()
    run = _open_day(api, w, client)
    ctx4 = _octx(api, w, "open.read", run)

    class Ticking(Steps):
        def generate(self, prompt, schema=None):
            if "Market question:" in prompt:
                ctx4._now += 30
            return super().generate(prompt, schema)
    with _gated(client, Ticking(fail=lambda p, n: "busy" if n > 2 else None)):
        e4 = raises(lambda: steps.open_read(ctx4), Later)
    rec4 = w.results[run]["gate:open.read"]
    assert rec4["last"]["at"] == TO.NOW and ctx4.now() > TO.NOW and rec4["wasted"] == 0, rec4
    assert e4.run_after == rec4["next_at"] == ctx4.now() + steps.PROBE_EVERY_S, (e4.run_after, ctx4.now())


def test_open_publish_keeps_the_last_cards_only_when_the_checks_did_not_finish():
    # day 1 makes three cards; on day 2 the readings do not finish. The "already out" checks are what a card needs:
    # open.out cancelled at the deadline keeps the last list's cards that still stand ("not updated today"), never
    # a list made from part of the checks. The step readings only rank (a busy Gemma never empties the list):
    # open.read giving up at the stop time, or failing, leaves the list to be made without them ("updated"). A job
    # cancelled for the budget is neither
    day2 = TO.NOW + 86400
    run2 = "daily:" + local_day(day2)
    deadline2 = C.toronto_at(local_day(day2), "23:00")

    def day(case):
        api, w = _fresh()
        client, gemma = TO.FakeClient(), Steps()
        _open_day(api, w, client, kinds=("open.walk", "open.name", "open.news", "open.read", "open.out",
                                         "open.publish"))
        h, doc = blobs.get_json(api, "site:open.json")
        cards1 = [c["id"] for c in doc["days"][0]["cards"]]
        assert len(cards1) == 3 and doc["days"][0]["status"] == "updated"
        _open_day(api, w, client, now=day2)
        missing = []
        with _gated(client, gemma):
            if case == "gave up":
                w.results[run2]["gate:open.read"] = {"kind": "open.read", "model": K.STEP_MODEL, "state": "busy",
                                                     "checks": 107, "busy_checks": 107, "first_at": day2,
                                                     "busy_since": day2, "spells": [[day2, None]], "waited_s": 0}
                gemma.probe_says = "busy"
                assert steps.open_read(_octx(api, w, "open.read", run2, now=deadline2 - 3600)) is None
                assert steps.open_out(_octx(api, w, "open.out", run2, now=deadline2 - 3000)) is None
            elif case == "open.out cancelled":
                assert steps.open_read(_octx(api, w, "open.read", run2, now=day2 + 600)) is None
                missing = [{"kind": "open.out", "part": "0", "state": "cancelled", "error": "run deadline"}]
                # a wait under a minute is not one the run's meta keeps
                w.results[run2]["gate:open.out"] = {"kind": "open.out", "model": K.OPEN_MODEL, "state": "free",
                                                    "checks": 2, "busy_checks": 1, "first_at": day2,
                                                    "busy_since": None, "spells": [[day2, day2 + 40]],
                                                    "waited_s": 40}
            elif case == "both failed":
                missing = [{"kind": "open.read", "part": "0", "state": "failed", "error": "no end in sight"},
                           {"kind": "open.out", "part": "0", "state": "cancelled", "error": "run deadline"}]
            elif case == "open.read failed":
                assert steps.open_out(_octx(api, w, "open.out", run2, now=day2 + 600)) is None
                missing = [{"kind": "open.read", "part": "0", "state": "failed", "error": "no end in sight"}]
            else:                                                         # the budget: open.read cancelled
                assert steps.open_out(_octx(api, w, "open.out", run2, now=day2 + 600)) is None
                missing = [{"kind": "open.read", "part": "0", "state": "cancelled", "error": "budget"}]
            ctx = _octx(api, w, "open.publish", run2, now=deadline2 - 600)
            ctx.job["missing"] = missing
            assert steps.open_publish(ctx) is None
        h, doc = blobs.get_json(api, "site:open.json")
        info = O.latest_day(steps.State(_octx(api, w, "daily.end", run2)).load().conn)["info"]
        return doc["days"][0], cards1, ctx, info

    for case in ("open.out cancelled", "both failed"):
        d, cards1, ctx, info = day(case)
        assert d["day"] == local_day(day2) and d["status"] == "not updated today", (case, d["status"])
        assert [c["id"] for c in d["cards"]] == cards1 and d["new_today"] == 0, (case, d["cards"])
        assert "waited" not in ctx.meta_sent, ctx.meta_sent
    for case in ("gave up", "open.read failed", "budget"):
        d, cards1, ctx, info = day(case)
        assert d["day"] == local_day(day2) and d["status"] == "updated", (case, d["status"])
        assert [c["id"] for c in d["cards"]] == cards1 and d["new_today"] == 0, (case, d["cards"])
        # each card's time left counts from when open.publish wrote it (22:50), not from the run's 04:00, to its
        # market's end, or a dated card's to its reveal day's start
        assert all(c["timing"]["written_at"] == O.local_iso(deadline2 - 600) and c["timing"]["left_s"] == max(
            0, to_epoch(c["timing"]["reveal_at"] or c["timing"]["ends_at"]) - (deadline2 - 600))
            for c in d["cards"]), (case, [c["timing"] for c in d["cards"]])
        assert any(c["timing"]["reveal_at"] for c in d["cards"]), (case, d["cards"])
        if case == "gave up":
            waited = ctx.meta_sent["waited"]["open.read"]
            assert waited["state"] == "gave_up" and waited["model"] == K.STEP_MODEL and waited["checks"] == 108
            assert waited["waited_s"] == deadline2 - 3600 - day2 and waited["spells"] == [[day2, deadline2 - 3600]]
            assert info["steps_down"] == O.WAITED_OUT and info["steps_down_busy"] and not info["model_down"]
        elif case == "open.read failed":
            assert info["steps_down"] == O.NOT_FINISHED and not info["model_down"], info
            assert any(p == f"Open now: the step readings stopped ({O.NOT_FINISHED}); the list was made without them"
                       for p in ctx.meta_sent["problems"]), ctx.meta_sent
        else:
            assert not info["steps_down"] and not info["model_down"], info


def _claimed(api, w, kind, run, start, client, gemma, search=TO.fake_search, **kw):
    """A gated Open now step claimed as the Worker claims it: again at each Later("waiting")'s run_after, never
    sooner than waiting_min_s after the claim, until it ends (None). Returns (the claims' times on the Worker's
    clock, the last claim's context)."""
    t, times = start, []
    with _gated(client, gemma, search=search):
        for _ in range(300):
            times.append(t)
            ctx = _octx(api, w, kind, run, now=t, **kw)
            try:
                got = getattr(steps, kind.replace(".", "_"))(ctx)
            except Later as e:
                assert e.reason == "waiting" and e.pause_lane_until is None, (e.reason, e.pause_lane_until)
                t = max(int(e.run_after), t + C.RETRY["waiting_min_s"])
                continue
            assert got is None, (kind, got)
            return times, ctx
    raise AssertionError(f"{kind} never ended")


def test_a_busy_gemma_publishes_in_the_morning_and_the_catch_up_reads_the_steps():
    # Gemma busy all day (Nov 29 and 30): open.read checks it from 04:00 every 10 minutes and gives up at 06:00, 2
    # hours after its first check (GATE_WAIT_MAX_S, Gate.stop_at); open.out runs on flash-lite and open.publish makes
    # the day's list at 06:02, before 07:00, with no step reading ("updated", no card's place a step), each card's
    # time left counted from then. Its meta's "left" (opennow.left_unread: the step readings left, the step model
    # given up busy) is what the Worker reads to start the catch-up between catchup_from and catchup_until once the
    # day's run is finished (worker/src/cron.ts); daily.end then finishes the run. The catch-up is its own run
    # (run_kind "catchup", input catch_up and from_run, a deadline catchup_run_s on), reading the day's run's walk,
    # searches and readings, and searching nothing: with Gemma free at 10:00 its open.read reads the steps the day's
    # run left, and its open.publish makes the list again with them; with Gemma still busy its open.read gives up at
    # 12:00, inside the catch-up's deadline (13:00), and the morning's list stays as it was
    sched, retry = C.CONTRACT["schedule"], C.CONTRACT["retry"]
    at = lambda hhmm: C.toronto_at(GATE_DAY, hhmm)                       # noqa: E731
    daily, cu = f"daily:{GATE_DAY}", f"catchup:{GATE_DAY}"
    cu_from = at(sched["catchup_from"])
    cu_deadline = cu_from + sched["catchup_run_s"]
    as_cu = dict(run_kind="catchup", inp={"catch_up": True, "from_run": daily}, deadline=cu_deadline)

    def no_search(query, after=None, before=None, limit=None):
        raise AssertionError(f"the catch-up searched the news ({query!r})")

    def morning():
        api, w = _fresh()
        client, gemma = TO.FakeClient(), Steps()
        gemma.probe_says = "busy"
        _open_day(api, w, client)                                         # the walk, names and news at 04:00
        times, read = _claimed(api, w, "open.read", daily, at("04:00"), client, gemma)
        assert times[0] == at("04:00") and times[-1] == at("04:00") + steps.GATE_WAIT_MAX_S["open.read"] == at("06:00")
        assert all(b - a == steps.PROBE_EVERY_S >= retry["waiting_min_s"] for a, b in zip(times, times[1:]))
        assert len(times) == 13 and gemma.steps_asked() == [], times
        rec = w.results[daily]["gate:open.read"]
        assert rec["state"] == "gave_up" and rec["gave_up_at"] == at("06:00") and rec["checks"] == 13, rec
        with _gated(client, gemma):
            assert steps.open_out(_octx(api, w, "open.out", daily, now=at("06:01"))) is None
            pub = _octx(api, w, "open.publish", daily, now=at("06:02"))
            assert steps.open_publish(pub) is None
            assert steps.daily_end(_octx(api, w, "daily.end", daily, now=at("06:03"))) is None
        h, doc = blobs.get_json(api, "site:open.json")
        return api, w, client, gemma, read, pub, doc

    api, w, client, gemma, read, pub, doc = morning()
    d = doc["days"][0]
    assert d["day"] == GATE_DAY and d["status"] == "updated" and 1 <= len(d["cards"]) <= 3, d
    assert all(c["place"] in ("deadline", "dated") for c in d["cards"]), [(c["id"], c["place"]) for c in d["cards"]]
    assert {c["timing"]["written_at"] for c in d["cards"]} == {O.local_iso(at("06:02"))}
    # what starts the catch-up: the day's run finished (daily.end reported it) with a meta "left" over 0, before the
    # catch-up's window opens
    assert pub.meta_sent["left"] >= 1 and at("06:03") < cu_from < at(sched["catchup_until"]), pub.meta_sent
    assert [p for p in api.other if p[1] == "/api/job/done"], "daily.end never reported the run"
    note = (f"Open now: {K.STEP_MODEL} stayed busy from 04:00 to 06:00 (13 checks); its step readings stopped; the "
            f"list is made without them")
    assert note in read.meta_sent["problems"], read.meta_sent
    info = O.latest_day(steps.State(_octx(api, w, "daily.end", daily)).load().conn)["info"]
    assert info["steps_down"] == O.WAITED_OUT and info["steps_down_busy"] and not info["model_down"], info

    # the catch-up, Gemma free at 10:00: the steps are read and the list is made again with them
    gemma.probe_says = "free"
    times, _ = _claimed(api, w, "open.read", cu, cu_from, client, gemma, search=no_search, **as_cu)
    assert times == [cu_from] and gemma.steps_asked(), (times, len(gemma.steps_asked()))
    assert _readings(w, cu, "open.read") and not _readings(w, daily, "open.read")
    with _gated(client, gemma, search=no_search):
        assert steps.open_out(_octx(api, w, "open.out", cu, now=cu_from + 300, **as_cu)) is None
        assert steps.open_publish(_octx(api, w, "open.publish", cu, now=cu_from + 360, **as_cu)) is None
    h, again = blobs.get_json(api, "site:open.json")
    d2 = again["days"][0]
    assert d2["day"] == GATE_DAY and d2["status"] == "updated" and len(d2["cards"]) == 3, d2
    assert any(c["place"] == "new step" for c in d2["cards"]), [(c["id"], c["place"]) for c in d2["cards"]]
    assert {c["timing"]["written_at"] for c in d2["cards"]} == {O.local_iso(cu_from + 360)}

    # the catch-up, Gemma still busy: its open.read gives up 2 hours after its first check, inside its deadline, and
    # the morning's list stays as it was
    api, w, client, gemma, read, pub, doc = morning()
    times, _ = _claimed(api, w, "open.read", cu, cu_from, client, gemma, search=no_search, **as_cu)
    assert times[-1] == cu_from + steps.GATE_WAIT_MAX_S["open.read"] == at("12:00") < cu_deadline, times
    assert w.results[cu]["gate:open.read"]["state"] == "gave_up" and gemma.steps_asked() == []
    with _gated(client, gemma, search=no_search):
        assert steps.open_out(_octx(api, w, "open.out", cu, now=at("12:01"), **as_cu)) is None
        assert steps.open_publish(_octx(api, w, "open.publish", cu, now=at("12:02"), **as_cu)) is None
    h, after = blobs.get_json(api, "site:open.json")
    assert after == doc, "the morning's list changed"


def _kalshi_events():
    """TO.EVENTS as kalshi_api.open_events gives them: each event and market with its site and kalshi.com link."""
    out = []
    for e in TO.EVENTS:
        ours = {"source": "kalshi", "url": f"https://kalshi.com/markets/kx/w/{e['slug']}"}
        out.append(dict(e, **ours, markets=[dict(m, **ours) for m in e["markets"]]))
    return out


def test_a_kalshi_day_of_open_now_goes_from_walk_to_publish():
    from watchlist import net
    api, w = _fresh()
    kinds = ("open.walk", "open.name", "open.news", "open.read", "open.out", "open.publish")
    _open_day(api, w, TO.FakeClient(), kinds)                             # Polymarket's list of the day
    poly = blobs.head(api, "state")["version"], blobs.head(api, "site:open.json")["version"]
    _, theirs = blobs.get_json(api, "site:open.json")
    theirs = {c["id"] for c in theirs["days"][0]["cards"]}

    def not_polymarket(min_volume=0):
        raise AssertionError("a Kalshi run walked Polymarket")
    reader = Patch((kalshi_api, "open_events", lambda min_volume=0: _kalshi_events()))
    with reader, Patch((net, "walk_open_events", not_polymarket)):
        client, slot = TO.FakeClient(), C.CONTRACT["kalshi"]["slot"]
        run = _open_day(api, w, client, kinds, slot=slot)

    def published():
        return blobs.get_json(api, "site:kalshi/open.json")[1]
    doc = published()
    cards = doc["days"][0]["cards"]
    assert cards and doc["rules"]["per_day"] == C.CONTRACT["kalshi"]["open_per_day"], doc["rules"]
    for c in cards:
        assert c["id"].startswith("kalshi:") and c["source"] == "kalshi" and c["rank"], c
        assert c["polymarket"]["url"].startswith("https://kalshi.com/markets/"), c["polymarket"]
        assert c["same_story"] == c["id"].removeprefix("kalshi:") and c["same_story"] in theirs, c
    assert (blobs.head(api, "state")["version"], blobs.head(api, "site:open.json")["version"]) == poly
    assert _names(api, "site:") == {"site:open.json", "site:kalshi/open.json"}
    conn = steps.State(_octx(api, w, "daily.end", run)).load().conn
    stored = [c["id"] for c in O.latest_day(conn)["cards"]]
    assert stored == [c["id"].removeprefix("kalshi:") for c in cards] and not any("kalshi:" in i for i in stored)

    api.other.clear()
    steps.daily_end(_octx(api, w, "daily.end", run))
    rows = [b for m, p, b in api.other if p == "/api/job/catalog"][0]["open"]
    assert {r["story"] for r in rows} == theirs | {c["id"] for c in cards}, rows

    def again(run=run, **kw):
        with _gated(client):
            assert steps.open_publish(_octx(api, w, "open.publish", run, now=TO.NOW, **kw)) is None
        return published()["days"][0]["cards"]
    # another id on Polymarket's side: matched by its names and kind, else not at all
    twin = {"id": "their-turner", "question": "Will Sam Artist be named at the Turner Prize?", "kind": "jury_prize"}
    blobs.put_json(api, "site:open.json", {"days": [{"cards": [twin]}]}, {})
    got = {c["id"]: c.get("same_story") for c in again()}
    assert sorted(x for x in got.values() if x) == ["their-turner"], got
    blobs.put(api, "site:open.json", b"not json", {})
    assert not any("same_story" in c for c in again())
    # the catch-up reads the day's Kalshi run: its pool, searches and readings
    catchup = f"catchup:{slot}{local_day(TO.NOW)}"
    assert [c["id"] for c in again(catchup, run_kind="catchup", inp={"catch_up": True, "from_run": run})] \
        == [c["id"] for c in cards]


def test_kalshi_not_answering_publishes_no_open_list():
    api, w = _fresh()
    run = f"daily:{C.CONTRACT['kalshi']['slot']}{local_day(TO.NOW)}"
    w.results[run] = {"daily:work": {"now": TO.NOW, "work": {}}}

    def down(min_volume=0):
        raise PolymarketAPIError("gave up on /events", status=503)
    for reader in (down, lambda min_volume=0: []):
        with Patch((kalshi_api, "open_events", reader)):
            e = raises(lambda: steps.open_walk(_octx(api, w, "open.walk", run, now=TO.NOW)), Later)
        assert e.reason == "polymarket_down" and not _names(api, "site:"), e


def test_only_polymarkets_daily_run_starts_the_pairs():
    polymarket = "daily:2026-11-19"
    for run, on, kw, want in ((polymarket, True, {}, [("pairs.find", "0", {})]), (polymarket, False, {}, []),
                              (KRUN, True, {}, []),
                              ("catchup:2026-11-19", True, {"run_kind": "catchup", "inp": {"catch_up": True}}, [])):
        ctx = Ctx(FakeApi(), FakeWorker(), "daily.end", run=run, kalshi=on, **kw)
        with contextlib.redirect_stdout(io.StringIO()):
            steps.daily_end(ctx)
        assert ctx.children == want, (run, ctx.children)


def test_closed_publish_sends_its_picks_to_the_catalog():
    # the closed list's picks go to the catalog when it publishes, so "Add to main page" works while Open now
    # waits; the catalog not answering costs nothing (daily.end sends it), a refused token is not swallowed
    closed = [_closed_market(i, "2026-11-18T20:00:00Z", 50_000 + i) for i in range(4)]

    def search(q, after=None, before=None, limit=15):
        return [{"title": f"{q} launched", "source": "Wire", "published": "2026-11-18T12:00:00Z", "url": "u"}]
    QUIET.clear()
    api, w = _fresh()
    _closed_run(api, w, NOW, "daily:2026-11-19", closed, search)
    puts = [(m, b) for m, p, b in api.other if p == "/api/job/catalog"]
    assert len(puts) == 1 and puts[0][0] == "PUT" and set(puts[0][1]) == {"closed"}, puts
    h, pub = blobs.get_json(api, "site:closed.json")
    picks = {p["condition_id"] for d in pub["days"] for p in d["picks"]}
    assert {r["condition_id"] for r in puts[0][1]["closed"]} == picks and len(picks) == 3
    api, w = _fresh()
    api.fail_next(503, "server", path="/catalog")
    _closed_run(api, w, NOW, "daily:2026-11-19", closed, search)
    h, pub = blobs.get_json(api, "site:closed.json")
    assert len(pub["days"][0]["picks"]) == 3 and not [x for x in api.other if x[1] == "/api/job/catalog"]
    api, w = _fresh()
    api.fail_next(401, "unauthorized", path="/catalog")
    raises(lambda: _closed_run(api, w, NOW, "daily:2026-11-19", closed, search), steps.sync.ApiError)


KRUN = "daily:kalshi-2026-11-19"


def _names(api, prefix):
    return {h["name"] for h in blobs.heads(api, prefix)}


def test_a_kalshi_run_keeps_to_its_own_state_and_files():
    QUIET.clear()
    api, w = _fresh()
    old = store.connect(":memory:")
    store.save_closed_check(old, "c1", judge.PROMPT_VERSION, {"verdict": "expected"})
    old.execute("UPDATE closed_checks SET created_at = ?", (NOW - 100 * 86400,))
    old.commit()
    blobs.put_json(api, "state:kalshi", state._doc(state.dump_files(old)), {})
    before, poly = blobs.head(api, "state:kalshi")["version"], blobs.head(api, "state")["version"]

    def repair(*a, **k):
        raise AssertionError("a Kalshi run repaired the main page")
    with Patch((steps, "repair_pages", repair)):
        steps.daily_begin(Ctx(api, w, "daily.begin", run=KRUN))
    assert blobs.head(api, "state:kalshi")["version"] != before and blobs.head(api, "state")["version"] == poly
    assert _names(api, "site:") == {"site:kalshi/index.json"}
    assert blobs.get_json(api, "site:kalshi/index.json")[1]["markets"] == []
    version = blobs.head(api, "site:kalshi/index.json")["version"]
    steps.daily_begin(Ctx(api, w, "daily.begin", run=KRUN))
    assert blobs.head(api, "site:kalshi/index.json")["version"] == version       # an index there is kept
    ctx = Ctx(api, w, "daily.end", run=KRUN, deadline=C.toronto_at("2026-11-19", "23:00"))
    with Patch((kalshi_api, "closed_markets", _kalshi_reader([], []))):
        steps.closed_scan(ctx)
    steps.open_walk(ctx)
    steps.daily_end(ctx)
    done = [b for m, p, b in api.other if p == "/api/job/done"][-1]["run"]
    assert done["summary"].startswith("Kalshi: closed list: none yet") and done["status"] == "success", done
    assert C.run_day(KRUN) == "2026-11-19" and C.site_of("catchup:kalshi-2026-11-19") == "kalshi"
    assert C.site_of("daily:2026-11-19") == "polymarket"


def _kalshi_market(i, closed_at, vol):
    url = f"https://kalshi.com/markets/kxp{i}/project/kxp{i}-26"
    m = _closed_market(i, closed_at, vol)
    m.update(source="kalshi", url=url)
    m["events"][0].update(source="kalshi", url=url)
    return m


def _kalshi_reader(markets, read, down=()):
    """kalshi_api.closed_markets' stand-in: the day's markets and one left out as sports; read collects the days."""
    def closed_markets(since, until=None, min_volume=0, tally=None):
        day = local_day(since)
        assert (since, until) == local_bounds(day) and min_volume == upsets.MIN_VOLUME
        if day in down:
            raise PolymarketAPIError("gave up on /markets")
        read.append(day)
        tally.update({"read": 4, "not final": 1, "too small": 1, "sports": 1})
        return [m for m in markets if since <= to_epoch(m["closedTime"]) < until]
    return closed_markets


def test_a_kalshi_days_markets_go_from_scan_to_publish():
    QUIET.clear()
    api, w = _fresh()
    day = "2026-11-18"
    market = _kalshi_market(0, "2026-11-18T20:00:00Z", 50_000)
    poly = blobs.head(api, "state")
    read, prompts = [], []

    def ask(client, prompt, items, schema, key, real=_fake_ask):
        prompts.append(prompt)
        return real(client, prompt, items, schema, key)
    with Patch((kalshi_api, "closed_markets", _kalshi_reader([market], read)),
               (sys.modules[__name__], "_fake_ask", ask)):
        _closed_run(api, w, NOW, KRUN, [], _found)
        assert read == upsets.window_of(day) and prompts == [judge.prompt("kalshi")]
        assert _names(api, "site:") == {"site:kalshi/closed.json"} and blobs.head(api, "state") == poly
        d = blobs.get_json(api, "site:kalshi/closed.json")[1]["days"][0]
        own = len(upsets.list_window(day))
        assert d["dropped"] == {"sports": own} and d["checked"] == 1 and d["closed_markets"] == 1 + own
        [p] = d["picks"]
        assert p["url"] == market["url"] and p["source"] == "kalshi" and "same_story" not in p
        # the next day's run reads its new day only; Polymarket's published pick of the story marks Kalshi's
        read.clear()
        blobs.put_json(api, "site:closed.json", {"days": [{"day": day, "picks": [
            {"condition_id": "0xpoly", "question": market["question"], "closed": market["closedTime"],
             "kind": p["kind"]}]}]}, {})
        published = blobs.head(api, "site:closed.json")["version"]
        _closed_run(api, w, NOW + 86400, "daily:kalshi-2026-11-20", [], _found)
        assert read == ["2026-11-19"] and blobs.head(api, "site:closed.json")["version"] == published

        def picks():
            doc = blobs.get_json(api, "site:kalshi/closed.json")[1]
            return [p for d in doc["days"] for p in d["picks"]]
        assert [p["same_story"] for p in picks()] == ["0xpoly"]
        # ... and no longer once Polymarket's file cannot be read
        blobs.put(api, "site:closed.json", b"not json", {})
        _closed_run(api, w, NOW + 2 * 86400, "daily:kalshi-2026-11-21", [], _found)
        assert picks() and not any("same_story" in p for p in picks())
    prompts.clear()
    with Patch((sys.modules[__name__], "_fake_ask", ask)):
        _closed_run(api, w, NOW, "daily:2026-11-19", [_closed_market(1, "2026-11-18T20:00:00Z", 50_000)], _found)
    assert prompts == [judge.JUDGE_PROMPT]


def test_a_kalshi_scan_keeps_the_days_it_read():
    api, w = _fresh()
    days, read = upsets.window_of("2026-11-18"), []
    w.results[KRUN] = {"daily:work": {"now": NOW, "work": {}}}

    def scan(left=250.0, down=()):
        with Patch((kalshi_api, "closed_markets", _kalshi_reader([], read, down))):
            return steps.closed_scan(Ctx(api, w, "closed.scan", run=KRUN, left=left))
    assert scan(left=100) == ("partial", {"left": len(days) - 1}) and read == days[:1]
    assert scan(left=100) == ("partial", {"left": len(days) - 2}) and read == days[:2]
    e = raises(lambda: scan(down={days[3]}), Later)
    assert read == days[:3] and "closed:candidates" not in w.results[KRUN] and not _names(api, "site:"), e
    scan()
    assert read == days and w.results[KRUN]["closed:candidates"]["days"] == days


def test_each_run_takes_its_own_sites_watched_stories():
    api, w = _fresh()
    mixed = ["gta", "link:some-slug", "kalshi:fed", "link:kalshi:KXFOO-27JAN01-T3.5"]
    work = {"watched": [{"story": s} for s in mixed]}
    poly, kal = Ctx(api, w, "watch.check"), Ctx(api, w, "watch.check", run=KRUN)
    assert steps.watched_of(poly, work) == {"gta", "link:some-slug"}
    assert steps.watched_of(kal, work) == {"fed", "link:kalshi:KXFOO-27JAN01-T3.5"}
    back = {steps.published_story(c, s) for c in (poly, kal) for s in steps.watched_of(c, work)}
    assert back == set(mixed)


def test_the_catalog_holds_both_sites_from_either_run():
    api, w = _fresh()

    def seed(prefix, key):
        blobs.put_json(api, f"site:{prefix}closed.json",
                       {"days": [{"day": "2026-11-18", "picks": [{"condition_id": key, "slug": key}]}]}, {})
        blobs.put_json(api, f"site:{prefix}open.json", {"days": [{"cards": [{"id": f"{key}-story"}]}]}, {})
        blobs.put_json(api, f"site:{prefix}index.json", {"markets": [{"name": key, "slug": key}]}, {})

    def sent(run):
        api.other.clear()
        steps._catalog(Ctx(api, w, "daily.end", run=run))
        return [b for m, p, b in api.other if p == "/api/job/catalog"][0]
    seed("", "poly")
    assert [r["condition_id"] for r in sent(KRUN)["closed"]] == ["poly"]        # never published: adds nothing
    seed("kalshi/", "kal")
    for run in ("daily:2026-11-19", KRUN):
        body = sent(run)
        assert [r["condition_id"] for r in body["closed"]] == ["poly", "kal"], body
        assert [r["story"] for r in body["open"]] == ["poly-story", "kal-story"], body
        assert body["markets"][-1]["name"] == ("kal" if run == KRUN else "poly"), body
    blobs.put(api, "site:kalshi/closed.json", b"not json", {})
    assert [r["condition_id"] for r in sent("daily:2026-11-19")["closed"]] == ["poly"]     # never held up by Kalshi's
    blobs.put(api, "site:closed.json", b"not json", {})
    assert set(sent(KRUN)) == {"markets", "open"}                               # the API keeps the last picks


def test_the_days_caps_are_halved_for_kalshi_only():
    api, w = _fresh()
    for name in ("open_searches", "open_reads", "open_out"):
        full = C.BUDGET["caps"]["ok"][name]
        assert steps.cap(Ctx(api, w, "open.read"), name) == full
        assert steps.cap(Ctx(api, w, "open.read", run=KRUN), name) == full // 2


def test_the_report_says_how_long_open_now_waited():
    run = "daily:2026-11-30"

    def t(hhmm):
        return C.toronto_at("2026-11-30", hhmm)

    def report(gates, found=(), deadline="23:00"):
        api, w = _fresh()
        w.results[run] = dict({f"gate:{g['kind']}": g for g in gates}, **{"daily:work": {"now": t("04:00"),
                                                                                           "work": {}}})
        ctx = Ctx(api, w, "daily.end", run=run, now=t("23:01"), deadline=t(deadline))
        ctx.job["run_meta"] = {"problems": list(found)}
        steps.daily_end(ctx)
        done = [b for m, p, b in api.other if p == "/api/job/done"]
        assert len(done) == 1
        return done[0]["run"]
    rec = {"kind": "open.read", "model": "gemma-4-31b-it", "state": "free", "checks": 41, "busy_checks": 40,
           "first_at": t("04:05"), "busy_since": None, "waited_s": t("10:52") - t("04:12"),
           "spells": [[t("04:12"), t("10:52")]], "wasted": 0, "wasted_total": 0}
    got = report([rec])
    assert got["status"] == "success", got
    assert "; Open now's step readings waited 6 h 40 min for gemma-4-31b-it (busy 04:12–10:52, 41 checks)" in \
        got["summary"], got["summary"]
    two = dict(rec, spells=[[t("04:12"), t("06:30")], [t("09:10"), t("10:52")]], wasted_total=2,
               waited_s=t("06:30") - t("04:12") + t("10:52") - t("09:10"))
    got = report([two])
    assert "waited 4 h for gemma-4-31b-it (busy 04:12–06:30 and 09:10–10:52, 41 checks, 2 claims read nothing " \
           "after a free check)" in got["summary"] and got["status"] == "success", got["summary"]
    # a wait under a minute, a record with no check: no line
    got = report([dict(rec, waited_s=40, spells=[[t("04:12"), t("04:12") + 40]]),
                  {"kind": "open.out", "model": "m", "state": "busy", "checks": 0}])
    assert "waited" not in got["summary"] and got["status"] == "success", got["summary"]
    # the give-up note (in the run's problems): partial
    gave = dict(rec, state="gave_up", checks=108, waited_s=t("22:00") - t("04:12"), spells=[[t("04:12"), t("22:00")]])
    got = report([gave], ["Open now: gemma-4-31b-it stayed busy from 04:12 to 22:00 (108 checks); the list kept "
                          "its last cards"])
    assert got["status"] == "partial" and "stayed busy from 04:12 to 22:00 (108 checks)" in got["summary"]
    assert "waited 17 h 48 min for gemma-4-31b-it" in got["summary"], got["summary"]
    # a refused probe adds its problem line
    refused = {"kind": "open.read", "model": "gemma-4-31b-it", "state": "unavailable", "checks": 1,
               "waited_s": 0, "unavailable": {"result": "refused", "status": 403,
                                              "why": "API key not valid. Please pass a valid API key."}}
    got = report([refused])
    assert "Open now's step readings: gemma-4-31b-it could not be used (probe: HTTP 403: API key not valid. " \
           "Please pass a valid API key.)" in got["summary"] and got["status"] == "partial", got
    # the Python deployed before the Worker: the old Worker's 09:30 deadline is a problem the report names
    assert "deadline was" not in report([rec])["summary"]
    got = report([], deadline="09:30")
    assert got["status"] == "partial" and "the daily run's deadline was 09:30, not 23:00: the Worker runs an older " \
        "contract, so Open now could not wait for its model (deploy the Worker)" in got["summary"], got


if __name__ == "__main__":
    run_checks(globals())
