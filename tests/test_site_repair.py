#!/usr/bin/env python3
"""
A card that disagrees with its page is never saved, and the daily run builds again the pages other code built, so a
deploy needs no migrate by hand (backend.site put_market, fingerprint, repair; watchlist.steps.daily_begin). Against
the fake Worker's blobs (tests/test_backend_fakeworker.py); no network; a few seconds.

    python3 tests/test_site_repair.py

Covers:
  - put_market refuses a card that says what its page doesn't (CardMismatch, a ValueError naming each difference)
    before it asks or saves anything, and a market saved before keeps its page, record and card;
  - the fingerprint: put_market stamps it on the record (a page kept from before carries none); each file of
    PAGE_CODE changes it;
  - repair builds again a market whose card disagrees with its page and one whose card names another version of
    its page, then those saved by code from before fingerprints and by other code (oldest first within each), and
    leaves alone the one in step; a second repair builds nothing; a market that can't be built again is named and
    keeps its card and page (python3 -m backend.site repair exits 1 naming it);
  - repair stops between two markets when its time runs short (a page is not even read), and the next run builds
    the rest;
  - daily_begin repairs after the state and the run's work: a market it could not build again is a problem line in
    the run's report (daily.end's, the run partial), the API failing mid-repair is one too and the next run mends
    what it left, and neither fails the step; it gives the repair REPAIR_S at most.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from helpers import raises, run_checks  # noqa: E402
import test_backend_fakeworker as F  # noqa: E402
import test_site_migrate as M  # noqa: E402

from pipeline import export  # noqa: E402
from backend import site  # noqa: E402
from watchlist import blobs, steps, sync  # noqa: E402

OTHER = "0123456789ab"                       # a fingerprint other code stamped
RUN = "daily:2026-11-19"                     # M.NOW is 04:00 in Toronto that day
TMP = tempfile.TemporaryDirectory(prefix="ro-repair-")      # every step's folder, removed at exit


def versions(c, name=None):
    """{blob: version}, of one market's blobs with name."""
    return {h["name"]: h["version"] for h in blobs.heads(c, "") if name is None or h["name"] in (
        site.page_blob(name), site.record_blob(name))}


def quiet():
    stack = contextlib.ExitStack()
    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
    stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
    return stack


class StepCtx:
    """What daily.begin and daily.end use of a step's context (backend.runtime.StepContext): the job, the Worker's
    clock, the time left (a number, or a function), a folder of its own, the API, checkpoints, results, run_meta."""

    kalshi = False

    def __init__(self, api, kind="daily.begin", left=250.0, run_meta=None, results=None):
        self.api, self._left = api, left
        self.job = {"id": f"{RUN}|{kind}|0", "run_id": RUN, "run_kind": "daily", "kind": kind, "part": "0",
                    "input": {}, "cursor": None, "run_meta": dict(run_meta or {}), "missing": []}
        self.tmp = tempfile.mkdtemp(prefix="step-", dir=TMP.name)
        self.saved, self._meta = dict(results or {}), {}

    def now(self):
        return M.NOW

    def left(self):
        return self._left() if callable(self._left) else self._left

    def checkpoint(self, cursor=None, results=(), news=()):
        for r in results:
            self.saved[r["key"]] = json.loads(json.dumps(r["value"]))

    def results(self, prefix, run_id=None):
        return iter(sorted((k, v) for k, v in self.saved.items() if k.startswith(prefix)))

    def meta(self, **kv):
        self._meta.update(kv)


def report_of(c, begin):
    """daily.end's report of the run, given daily.begin's context: its problems in the run's meta, as the Worker
    merges them."""
    end = StepCtx(c, "daily.end", run_meta={"problems": begin._meta.get("problems") or []}, results=begin.saved)
    with quiet():
        steps.daily_end(end)
    return [b for m, p, b in c.other if p == "/api/job/done"][-1]["run"]


# ── put_market ───────────────────────────────────────────────────────────────

def test_a_card_that_disagrees_with_its_page_is_never_saved():
    c = F.FakeWorker().blobs
    entry, index, page, data, cid = m = M.market("alpha", "a1")
    old_index, old_page = M.stale(index, page)
    whales = len(page["timeline"]["whales"])
    for card, pg in ((old_index, page), (index, old_page), (old_index, old_page)):
        e = raises(lambda: site.put_market(c, entry, card, pg, data, cid, now=M.NOW), site.CardMismatch)
        assert isinstance(e, ValueError) and str(e).startswith("alpha: its card says what its page doesn't ("), e
    assert f"traderWhales (the Timeline tab's whale bettors): card {whales + 2}, page {whales}" in str(e), e
    assert "flagged accounts" in str(e) and "preview" in str(e), e
    assert sum(c.calls.values()) == 0                    # nothing asked, nothing saved
    # a market saved before keeps its page, its record and its card
    site.put_market(c, entry, index, page, data, cid, now=M.NOW, added_at=1)
    before = versions(c)
    raises(lambda: site.put_market(c, entry, old_index, old_page, data, cid, now=M.NOW + 60), site.CardMismatch)
    assert versions(c) == before
    M.in_step(c, m)


def test_the_record_carries_the_fingerprint_of_the_code_that_built_its_page():
    c = F.FakeWorker().blobs
    entry, index, page, data, cid = M.market("alpha", "a1")
    code = site.fingerprint()
    assert len(code) == 12 and int(code, 16) >= 0
    site.put_market(c, entry, index, page, data, cid, now=M.NOW, added_at=1)
    assert blobs.head(c, site.record_blob("alpha"))["meta"]["fingerprint"] == code
    site.put_market(c, entry, index, page, data, cid, now=M.NOW + 60, built=False)     # a page kept from before
    assert "fingerprint" not in blobs.head(c, site.record_blob("alpha"))["meta"]
    tmp, saved = tempfile.mkdtemp(dir=TMP.name), site.ROOT
    try:
        for rel in site.PAGE_CODE:
            os.makedirs(os.path.join(tmp, os.path.dirname(rel)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, rel), os.path.join(tmp, rel))
        site.ROOT = tmp
        assert site.fingerprint() == code
        seen = [code]
        for rel in site.PAGE_CODE:                       # each file changes it
            with open(os.path.join(tmp, rel), "a", encoding="utf-8") as f:
                f.write("\n# changed\n")
            seen.append(site.fingerprint())
        assert len(set(seen)) == len(site.PAGE_CODE) + 1, seen
    finally:
        site.ROOT = saved


# ── repair ───────────────────────────────────────────────────────────────────

def test_repair_builds_again_what_other_code_saved_and_a_card_over_another_page():
    c = F.FakeWorker().blobs
    a, b, g, d, e = (M.market(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"), ("delta", "d4"),
                                                 ("epsilon", "e5")))
    M.put_old(c, *a, 1)                                                  # code from before fingerprints
    M.put_old(c, *b, 2, code=OTHER)                                      # other code
    M.put_old(c, g[0], *M.stale(g[1], g[2]), *g[3:], 3, code=site.fingerprint())   # a card over another page
    site.put_market(c, *d, now=M.NOW, added_at=4)                       # in step
    site.put_market(c, *e, now=M.NOW, added_at=5)
    blobs.put(c, site.page_blob("epsilon"), export.page_bytes(e[2]), {"name": "epsilon"})   # its card: another version
    assert site.check(get=M.served(c), out=lambda s: None) == 2          # gamma's card and epsilon's version
    before = versions(c, "delta")
    with quiet():
        got = site.repair(c, now=M.NOW + 60)
    # what a visitor sees wrong first (gamma's card, epsilon's version), then what other code saved; oldest first
    assert got == {"markets": 5, "rebuilt": ["gamma", "epsilon", "alpha", "beta"], "failed": {}, "left": []}, got
    for m in (a, b, g, d, e):
        M.in_step(c, m)
        assert blobs.head(c, site.record_blob(m[0]["name"]))["meta"]["fingerprint"] == site.fingerprint()
    assert versions(c, "delta") == before                                # left alone
    assert [x["name"] for x in site.read_index(c)[1]] == ["alpha", "beta", "gamma", "delta", "epsilon"]
    assert site.check(get=M.served(c), out=lambda s: None) == 0
    after = versions(c)
    with quiet():
        got = site.repair(c, now=M.NOW + 120)
    assert got["rebuilt"] == [] and got["failed"] == {} and versions(c) == after


def test_a_market_repair_cannot_build_is_named_and_kept():
    c = F.FakeWorker().blobs
    a, g = M.market("alpha", "a1"), M.market("gamma", "c3", drop_whale=True)
    M.put_old(c, *a, 1)
    M.put_old(c, *g, 2)                                                  # its data: a whale with no score
    before = versions(c, "gamma")
    with quiet():
        got = site.repair(c, now=M.NOW + 60)
    assert got["rebuilt"] == ["alpha"] and list(got["failed"]) == ["gamma"], got
    why = got["failed"]["gamma"]
    assert why.startswith("could not be built again (ValueError: gamma: 1 of its") and "no row" in why, why
    assert versions(c, "gamma") == before and site.read_index(c)[1][1] == dict(g[1], v=before[site.page_blob("gamma")])
    M.in_step(c, a)
    err, saved = io.StringIO(), sync.client
    sync.client = lambda: c
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = site.main(["repair"])
    finally:
        sync.client = saved
    assert code == 1 and "site repair: gamma: could not be built again" in err.getvalue(), err.getvalue()


def test_repair_stops_when_time_runs_short_and_the_next_run_goes_on():
    c = F.FakeWorker().blobs
    ms = [M.market(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"))]
    for i, m in enumerate(ms, 1):
        M.put_old(c, *m, i)
    built, real = [], site._build_again

    def counted(c_, h, *a, **k):
        built.append(h["name"])
        return real(c_, h, *a, **k)
    site._build_again = counted
    try:
        with quiet():
            got = site.repair(c, now=M.NOW + 60, left=lambda: 300 if not built else site.REPAIR_NEED_S - 1)
    finally:
        site._build_again = real
    assert got["rebuilt"] == ["alpha"] and got["left"] == ["beta", "gamma"] and not got["failed"], got
    M.in_step(c, ms[0])
    assert "fingerprint" not in blobs.head(c, site.record_blob("beta"))["meta"]       # nothing saved for it
    with quiet():
        got = site.repair(c, now=M.NOW + 120, left=lambda: 300)
    assert got["rebuilt"] == ["beta", "gamma"] and not got["left"] and not got["failed"], got
    for m in ms:
        M.in_step(c, m)
    reads = len(c.log)
    with quiet():                                         # too little time to build: no page is even read
        got = site.repair(c, now=M.NOW + 180, left=lambda: site.REPAIR_NEED_S - 1)
    assert got["rebuilt"] == [] and got["left"] == ["alpha", "beta", "gamma"], got
    assert not [p for _, p, _ in c.log[reads:] if p.startswith("/api/job/blobs/site:markets")]


def test_reads_leave_the_time_to_rebuild_stale_pages():
    c = F.FakeWorker().blobs
    ms = [M.market(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"))]
    for i, m in enumerate(ms, 1):
        M.put_old(c, *m, i)
    with quiet():
        site.repair(c, now=M.NOW + 60)
    stale = M.market("delta", "d4")
    M.put_old(c, *stale, 4)                              # saved by other code
    start = len(c.log)

    def left():                                          # the first page read uses the time up
        read = any(p.startswith("/api/job/blobs/site:markets") for _, p, _ in c.log[start:])
        return site.REPAIR_NEED_S + (0 if read else 30)
    todo, unread, _ = site.to_repair(c, left)
    assert [h["name"] for h, _ in todo] == ["market:delta"] and unread == ["beta", "gamma"], (todo, unread)
    assert not [p for _, p, _ in c.log[start:] if p.startswith("/api/job/blobs/site:markets%2Fdelta")]


# ── the daily run ────────────────────────────────────────────────────────────

def test_daily_begin_repairs_and_reports_what_it_could_not():
    c = F.FakeWorker().blobs
    a, g = M.market("alpha", "a1"), M.market("gamma", "c3", drop_whale=True)
    M.put_old(c, *a, 1)
    M.put_old(c, *g, 2)
    ctx = StepCtx(c)
    with quiet():
        assert steps.daily_begin(ctx) is None                           # done: the lists go on
    assert ctx.saved["daily:work"]["day"] == "2026-11-19" and ("GET", "/api/job/work", None) in c.other
    M.in_step(c, a)
    assert len(ctx._meta["problems"]) == 1
    line = ctx._meta["problems"][0]
    assert line.startswith("main page: gamma could not be rebuilt and keeps its card and page (could not be built "
                           "again (ValueError: gamma: 1 of its"), line
    run = report_of(c, ctx)
    assert run["status"] == "partial" and "main page: gamma could not be rebuilt and keeps its card and page (" in \
        run["summary"], run


def test_daily_begin_goes_on_when_the_api_fails_mid_repair():
    c = F.FakeWorker().blobs
    a, b = M.market("alpha", "a1"), M.market("beta", "b2")
    M.put_old(c, *a, 1)
    M.put_old(c, *b, 2)
    # the record's save fails (a network error, after the client's retries): alpha's page is saved, not its card
    flaky = M.Failing(c, lambda method, path: method == "POST" and path.startswith("/api/job/blobs/market:alpha/"))
    ctx = StepCtx(flaky)
    with quiet():
        assert steps.daily_begin(ctx) is None
    assert "daily:work" in ctx.saved
    assert ctx._meta["problems"] == ["main page: the repair of its markets stopped (ApiError: network: ConnectionError)"]
    run = report_of(c, ctx)
    assert run["status"] == "partial" and "main page: the repair of its markets stopped" in run["summary"], run
    # the next run: alpha's card names another version of its page; both are built again
    nxt = StepCtx(c)
    with quiet():
        assert steps.daily_begin(nxt) is None
    assert not nxt._meta.get("problems")
    M.in_step(c, a)
    M.in_step(c, b)


def test_daily_begin_gives_the_repair_its_time_at_most():
    c = F.FakeWorker().blobs
    ms = [M.market(n, x) for n, x in (("alpha", "a1"), ("beta", "b2"), ("gamma", "c3"))]
    for i, m in enumerate(ms, 1):
        M.put_old(c, *m, i)
    clock = {"spent": 0.0}
    real = site._build_again

    cost = steps.REPAIR_S - site.REPAIR_NEED_S + 1       # one market leaves the repair under REPAIR_NEED_S

    def slow(*a, **k):
        clock["spent"] += cost
        return real(*a, **k)
    site._build_again = slow
    try:
        ctx = StepCtx(c, left=lambda: 250.0 - clock["spent"])
        with quiet():
            assert steps.daily_begin(ctx) is None
    finally:
        site._build_again = real
    assert clock["spent"] == cost                         # one market, then the repair's time was up (the step's not)
    M.in_step(c, ms[0])
    assert not ctx._meta.get("problems")                                  # the rest wait: no problem
    with quiet():
        assert steps.daily_begin(StepCtx(c)) is None                      # the next run builds them
    for m in ms:
        M.in_step(c, m)


if __name__ == "__main__":
    run_checks(globals())
