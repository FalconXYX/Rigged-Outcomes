#!/usr/bin/env python3
"""
backend.status, offline: no network, a fake API client.

    python3 tests/test_backend_status.py

Covers the status text: a run line ending with the longest wait of its Open now steps for a free model (its meta's
"waited"), the "Waiting" section (one line for each step of a run still going whose model is busy now: since when,
its checks, the last one, the next and when it stops waiting), and no section when nothing waits; and main reading
the gate:* results of the daily and catch-up runs still queued or running only, and --json carrying them.
"""
import contextlib
import io
import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from helpers import run_checks  # noqa: E402
from backend import contract as C, status  # noqa: E402
from watchlist import sync  # noqa: E402


def t(hhmm, day="2026-11-30"):
    return C.toronto_at(day, hhmm)


RUN = "daily:2026-11-30"
BUSY = {"kind": "open.read", "model": "gemma-4-31b-it", "state": "busy", "checks": 37, "busy_checks": 36,
        "first_at": t("04:05"), "busy_since": t("04:12"), "waited_s": 0, "spells": [[t("04:12"), None]],
        "next_at": t("10:52"), "stop_at": t("22:00"), "wasted": 0,
        "last": {"at": t("10:42"), "result": "busy", "status": 503, "seconds": 0.5, "retry_after": 30,
                 "why": "gemma-4-31b-it is currently experiencing high demand"}}


def doc(runs=None):
    return {"now": t("10:45"), "budget": {"level": "ok"}, "lanes": [],
            "runs": runs if runs is not None else [
                {"id": RUN, "kind": "daily", "state": "running", "created_at": t("04:00"), "meta": {}},
                {"id": "daily:2026-11-29", "kind": "daily", "state": "done", "created_at": t("04:00", "2026-11-29"),
                 "meta": {"left": 0, "waited": {
                     "open.read": {"model": "gemma-4-31b-it", "state": "free", "waited_s": 24000, "checks": 41,
                                   "spells": [[t("04:12", "2026-11-29"), t("10:52", "2026-11-29")]]},
                     "open.out": {"model": "gemini-3.5-flash-lite", "state": "free", "waited_s": 600, "checks": 2,
                                  "spells": []}}}},
                {"id": "add:x", "kind": "add", "state": "running", "created_at": t("09:00"), "meta": {}}],
            "failed_jobs": [], "requests": [], "reports": []}


def test_the_text_shows_the_waits_and_what_waits_now():
    lines = status.text(doc(), {RUN: {"open.read": BUSY}}).splitlines()
    assert "  Nov 29 04:00  done      daily:2026-11-29  (Open now waited 6 h 40 min for gemma-4-31b-it)" in lines, \
        lines
    assert f"  Nov 30 04:00  running   {RUN}" in lines                     # no wait yet: no suffix
    i = lines.index("Waiting:")
    assert lines[i - 1] == "" and lines.index("Runs:") < i < lines.index("Failed steps (last 14 days):")
    assert lines[i + 1] == ("  daily:2026-11-30 open.read: gemma-4-31b-it busy since 04:12 (37 checks; last 10:42, "
                            "HTTP 503 in 0.5 s); next check 10:52; stops waiting at 22:00"), lines[i + 1]
    # a check with no answer within 30 s
    slow = dict(BUSY, last={"at": t("11:02"), "result": "busy", "status": None, "seconds": 30.0, "retry_after": None,
                            "why": "no answer within 30 s"}, next_at=t("11:12"))
    assert "(37 checks; last 11:02, no answer within 30 s); next check 11:12" in status.text(doc(), {RUN: {
        "open.read": slow}})
    # the durations
    assert [status._dur(s) for s in (40, 1500, 3600, 24000)] == ["40 s", "25 min", "1 h", "6 h 40 min"]


def test_what_matching_noted_is_under_its_run():
    runs = [{"id": RUN, "kind": "daily", "state": "done", "created_at": t("04:00"),
             "meta": {"problems": ["matching markets: KeyError: 'choice'", "in the run's own report"]}}]
    lines = status.text(doc(runs)).splitlines()
    assert lines[lines.index("Runs:") + 2].strip() == "matching markets: KeyError: 'choice'"
    assert not any("own report" in line for line in lines)


def test_no_section_when_nothing_waits():
    for waiting in (None, {}, {RUN: {"open.read": dict(BUSY, state="free", busy_since=None)}},
                    {RUN: {"open.name": dict(BUSY, kind="open.name", state="unavailable")}}):
        out = status.text(doc(), waiting)
        assert "Waiting:" not in out, (waiting, out)
    out = status.text(doc(runs=[]), None)
    assert "Runs:\n  none" in out and "Waiting:" not in out
    # a run that waited under a minute, or not at all, gets no suffix
    quiet = [{"id": "daily:2026-11-28", "kind": "daily", "state": "done", "created_at": t("04:00", "2026-11-28"),
              "meta": {"waited": {"open.read": {"model": "m", "waited_s": 0}}}},
             {"id": "daily:2026-11-27", "kind": "daily", "state": "done", "created_at": t("04:00", "2026-11-27"),
              "meta": "not a dict"}]
    assert "waited" not in status.text(doc(runs=quiet))


def test_kalshis_failed_steps_and_adds_are_marked():
    d = doc(runs=[{"id": "add:0xk:1", "kind": "add", "state": "failed", "created_at": t("09:00"), "meta": {}},
                  {"id": "add:0xp:1", "kind": "add", "state": "done", "created_at": t("09:00"), "meta": {}}])
    d["requests"] = [{"condition_id": "0xk", "url": "https://kalshi.com/markets/kxfoo"},
                     {"condition_id": "0xp", "url": "https://polymarket.com/event/x"}]
    d["failed_jobs"] = [{"id": f"{run}|{kind}|0", "kind": kind, "error": "boom", "updated_at": t("09:05")}
                        for run, kind in (("daily:kalshi-2026-11-30", "closed.scan"), ("add:0xk:1", "add.fetch"),
                                          ("add:0xp:1", "add.page"), (RUN, "open.walk"))]
    lines = status.text(d).splitlines()
    assert "  Nov 30 09:00  failed    add:0xk:1  (Kalshi)" in lines, lines
    assert "  Nov 30 09:00  done      add:0xp:1" in lines
    assert [x.split("  ", 2)[2] for x in lines if x.endswith(": boom")] == [
        "Kalshi closed.scan: boom", "Kalshi add.fetch: boom", "add.page: boom", "open.walk: boom"], lines


class FakeClient:
    """sync.Client's request() over a status answer and each run's gate:* results; records the paths asked."""

    def __init__(self, status_doc, results):
        self.doc, self.results, self.paths = status_doc, results, []

    def request(self, method, path, body=None):
        self.paths.append((method, path))
        if path == "/api/job/status":
            return self.doc
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        assert urllib.parse.urlsplit(path).path == "/api/job/results" and q["prefix"] == ["gate:"], path
        run = q["run"][0]
        if run == "broken":
            raise sync.ApiError(503, "server")
        return {"results": [{"key": f"gate:{k}", "job_id": f"{run}|{k}|0", "value": v}
                            for k, v in sorted(self.results.get(run, {}).items())], "next": None}


def test_main_reads_the_gates_of_the_runs_still_going():
    runs = doc()["runs"] + [{"id": "catchup:2026-11-30", "kind": "catchup", "state": "queued", "created_at": t("10:00"),
                             "meta": {}},
                            {"id": "broken", "kind": "daily", "state": "running", "created_at": t("04:00"), "meta": {}}]
    fake = FakeClient(doc(runs=runs), {RUN: {"open.read": BUSY}})
    old = sync.client
    sync.client = lambda *a, **k: fake
    try:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert status.main(["--json"]) == 0
        got = json.loads(out.getvalue())
        assert got["waiting"] == {RUN: {"open.read": BUSY}} and got["runs"] == runs
        asked = sorted(urllib.parse.parse_qs(urllib.parse.urlsplit(p).query)["run"][0] for m, p in fake.paths
                       if p != "/api/job/status")
        assert asked == ["broken", "catchup:2026-11-30", RUN], asked     # never the done daily run, nor the add run
        assert "broken: its waiting steps could not be read" in err.getvalue()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            assert status.main([]) == 0
        assert "Waiting:\n  daily:2026-11-30 open.read: gemma-4-31b-it busy since 04:12" in out.getvalue()
    finally:
        sync.client = old


if __name__ == "__main__":
    run_checks(globals())
