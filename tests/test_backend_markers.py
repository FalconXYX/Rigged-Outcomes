#!/usr/bin/env python3
"""
backend.markers, offline: no network, a fake API client.

    python3 tests/test_backend_markers.py

Covers the list's text (each marker's id, its time as the timeline shows it, its label and when it was added; a
market not on the main page said so), the routes main asks with the job's client (the market in the query, a marker's
id in any case sent as the Worker keeps it), a name or an id that can't be one refused before any request, the
Worker's refusal printed with its reason, and no API configured.
"""
import contextlib
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from backend import contract as C, markers  # noqa: E402
from watchlist import sync  # noqa: E402

ID = "6f1c0c9e-2b7a-4c1e-9a52-0d3e8f7b1a24"
ADDED = C.toronto_at("2026-11-20", "14:02")
DOC = {"market": "usiran", "listed": True, "markers": [
    {"id": ID, "t": 1772240100, "label": "Strikes hit", "source": "manual", "created_at": ADDED},
    {"id": "0" * 8 + "-0000-4000-8000-" + "0" * 12, "t": 1772326500, "label": "👩‍🔬 lab result",
     "source": "manual", "created_at": None}]}


class FakeClient:
    """sync.Client's request(): `answers` by (method, path), an ApiError raised as it is; records what was asked."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def request(self, method, path, body=None):
        self.asked.append((method, path))
        got = self.answers[(method, path)]
        if isinstance(got, Exception):
            raise got
        return got


def run(argv, client):
    """main(argv) with sync.client() giving `client`: (exit code, stdout, stderr)."""
    old = sync.client
    sync.client = lambda *a, **k: client
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = markers.main(argv)
    finally:
        sync.client = old
    return code, out.getvalue(), err.getvalue()


def test_the_list_shows_each_marker_with_its_id():
    lines = markers.lines(DOC)
    assert lines[0] == "usiran: 2 markers", lines
    assert lines[1] == f'  {ID}  Feb 28 2026 00:55 ET  "Strikes hit"  (added Nov 20 14:02)', lines[1]
    assert lines[2].endswith('Mar 01 2026 00:55 ET  "👩‍🔬 lab result"  (added -)'), lines[2]
    assert markers.lines({"market": "gone", "listed": False, "markers": []}) == [
        "gone: 0 markers (not a market on the main page)"]
    assert markers.lines({"market": "one", "listed": True, "markers": DOC["markers"][:1]})[0] == "one: 1 marker"


def test_main_lists_through_the_job_route():
    fake = FakeClient({("GET", "/api/job/markers?market=usiran"): DOC})
    code, out, err = run(["list", "usiran"], fake)
    assert code == 0 and not err and out.splitlines() == markers.lines(DOC), (code, out, err)
    assert fake.asked == [("GET", "/api/job/markers?market=usiran")], fake.asked


def test_main_deletes_one_marker_for_everyone():
    fake = FakeClient({("DELETE", f"/api/job/markers/{ID}"): {
        "marker": {"id": ID, "market": "usiran", "t": 1772240100, "label": "Strikes hit"}}})
    code, out, err = run(["delete", f" {ID.upper()} "], fake)
    assert code == 0 and not err, (code, out, err)
    assert out.strip() == 'Removed "Strikes hit" (Feb 28 2026 00:55 ET) from usiran\'s timeline, for everyone.', out
    assert fake.asked == [("DELETE", f"/api/job/markers/{ID}")], fake.asked


def test_a_name_or_id_that_cant_be_one_asks_nothing():
    fake = FakeClient({})
    for argv in (["list", "Bad Name"], ["list", "../job/status"], ["delete", "nope"], ["delete", f"{ID}/x"]):
        code, out, err = run(argv, fake)
        assert code == 2 and not out and ("is not a market's name" in err or "is not a marker's id" in err), (argv, err)
    assert fake.asked == [], fake.asked


def test_a_refusal_is_printed_with_its_reason():
    gone = sync.ApiError(404, "not_found", "No marker with that id is on a timeline.")
    code, out, err = run(["delete", ID], FakeClient({("DELETE", f"/api/job/markers/{ID}"): gone}))
    assert code == 1 and not out, (code, out)
    assert err.strip() == "markers delete: not_found (HTTP 404): No marker with that id is on a timeline.", err
    locked = sync.ApiError(401, "unauthorized", "That token was not accepted.")
    code, out, err = run(["list", "usiran"], FakeClient({("GET", "/api/job/markers?market=usiran"): locked}))
    assert code == 1 and "unauthorized (HTTP 401)" in err, (code, err)


def test_no_api_configured():
    code, out, err = run(["list", "usiran"], None)
    assert code == 1 and not out and err.strip() == sync.NO_API, (code, out, err)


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
