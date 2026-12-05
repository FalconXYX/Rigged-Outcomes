#!/usr/bin/env python3
"""
The job's own client (watchlist/blobs.py, watchlist/state.py, watchlist/sync.py)
against a real local Worker, where the offline tests use a stand-in
(tests/fake_api.py): its HTTP, its JSON, the ":" kept in a blob's path (and an
added market's page, whose "/" goes as %2F), a save in many parts, expect, and
the state's seed, push, pull, kept versions and restore; and a watched market
from a visitor's Watch to its add run, the market added and the story off the
watchlist. test/run.mjs runs it on its throwaway database, after the smoke
test (SKIP_CLIENT=1 leaves it out). Exits 1 on any failed check.

    python3 test/client.py http://127.0.0.1:8799
"""
import contextlib
import io
import os
import secrets
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import requests  # noqa: E402

from test_watchlist_state import NOW, filled, rows  # noqa: E402
from watchlist import blobs, state as S, store, sync  # noqa: E402

SITE_LISTS = ("site:closed.json", "site:open.json")

passed, failed = 0, []


def check(name, ok, detail=""):
    global passed
    if ok:
        passed += 1
    else:
        failed.append(name)
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""), flush=True)


def main(base):
    c = sync.Client(base, "dev-job-token", retry_waits=())
    sent = []
    real = c.request

    def counted(method, path, body=None):
        sent.append((method, path))
        return real(method, path, body)
    c.request = counted

    # a document in many parts, through the real Worker
    name = f"market:py-{secrets.token_hex(4)}"
    data = os.urandom(30_000) + "é ✓".encode() * 1000
    old, blobs.PART_CHARS = blobs.PART_CHARS, 4_000
    try:
        h = blobs.put(c, name, data, {"entry": {"name": name[7:]}}, expect=None)
    finally:
        blobs.PART_CHARS = old
    check("client: a save in many parts", h["parts"] > 5 and h["bytes"] == len(data), h)
    check("client: the name keeps its ':' in the path", all(f"/{name}" in p for _, p in sent), sent[:2])
    check("client: it reads back whole", blobs.get(c, name) == (h, data))
    check("client: listed under its prefix", any(x["name"] == name for x in blobs.heads(c, "market:")))
    try:
        blobs.put(c, name, b"again", {}, expect=None)
        check("client: expect None over a saved blob is refused", False)
    except sync.ApiError as e:
        check("client: expect None over a saved blob is 409 moved", e.status == 409 and e.code == "moved", e)
    check("client: a market keeps no versions", blobs.versions(c, name) == [])
    check("client: removed", blobs.delete(c, name) and blobs.head(c, name) is None and not blobs.delete(c, name))

    # an added market's page: its name holds a "/", sent as %2F
    page = f"site:markets/py-{secrets.token_hex(4)}.json"
    h = blobs.put(c, page, b'{"name": "py"}\n', {}, expect=None)
    check("client: a page under site:markets/ saves and reads back", h["name"] == page and blobs.get(c, page)[1] == b'{"name": "py"}\n', h)
    check("client: ...and goes", blobs.delete(c, page) and blobs.head(c, page) is None)

    # the state: seed, a fresh runner's pull, an unchanged push sending nothing, a save, a restore
    if blobs.head(c, S.STATE) is not None:
        check("client: the state checks need a database with no state (npm test's)", False)
        return
    for name in SITE_LISTS:                         # the smoke test leaves made-up lists, not gzip: real ones over them
        blobs.put(c, name, b'{"days": []}\n', {"by": "client"})
    # lists but no state: a used database that lost its state, never a fresh start (the real
    # Worker's listing of every blob and the state's kept versions, which it answers for a state never saved)
    refusal = None
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        place = {k: os.path.join(tmp, k) for k in ("site_dir", "job_dir")}
        for d in place.values():
            os.makedirs(d)
        try:
            S.pull(store.connect(":memory:"), c, db_path=":memory:", now=NOW, **place)
        except S.StateError as e:
            refusal = e
    check("state: lists without a state are refused as the setup's (exit 2)", refusal is not None and
          refusal.code == 2 and refusal.kind == "config" and "but no saved state" in str(refusal), repr(refusal))
    check("state: a state never saved keeps no versions", blobs.versions(c, S.STATE) == [], blobs.versions(c, S.STATE))
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        place = {k: os.path.join(tmp, k) for k in ("site_dir", "job_dir")}
        for d in place.values():
            os.makedirs(d)
        src = filled()
        first = S.push(src, c, seed=True, by="local", now=NOW, **place)
        conn = store.connect(":memory:")
        S.pull(conn, c, db_path=":memory:", now=NOW + 1, **place)
        check("state: a fresh store pulls every row", all(rows(conn, t) == rows(src, t) for t in S.TABLES))
        del sent[:]
        again = S.push(conn, c, now=NOW + 2, **place)
        check("state: an unchanged push saves nothing", not again["changed"] and not [m for m, _ in sent if m != "GET"],
              sent)
        store.save_filing(conn, "acme", None, None, "rule")
        second = S.push(conn, c, now=NOW + 4, **place)
        kept = blobs.versions(c, S.STATE)
        check("state: a changed push saves a new version and keeps the one before",
              second["changed"] and [v["version"] for v in kept] == [first["version"]], kept)
        try:
            S.push(src, c, seed=True, now=NOW + 5, **place)
            check("state: seeding over a saved state is refused", False)
        except S.StateError as e:
            check("state: seeding over a saved state is refused (exit 3)", e.code == 3, e)
        back = blobs.restore(c, S.STATE, first["version"])
        fresh = store.connect(":memory:")
        S.pull(fresh, c, db_path=":memory:", now=NOW + 6, **place)
        check("state: a restore makes the first save live again",
              back["version"] == first["version"] and all(rows(fresh, t) == rows(src, t) for t in S.TABLES))
        check("state: ...and keeps the one it replaced", [v["version"] for v in blobs.versions(c, S.STATE)] ==
              [second["version"]])


def watched(base):
    """A visitor watches an open card; the daily run's watch.check finds its market closed with a result and sends
    it (POST /api/job/requests), which makes its add run at once; the add reports it added, and the story leaves
    the watchlist once Open now no longer lists it."""
    c = sync.Client(base, "dev-job-token", retry_waits=())
    tag = secrets.token_hex(4)
    story, cid = f"client watched {tag}", "0x" + secrets.token_hex(32)
    visitor = {"x-test-visitor": f"client-{tag}", "x-test-day": f"client-{tag}"}
    c.request("PUT", "/api/job/catalog", {"open": [{"story": story, "question": "Will Acme be sold?",
                                                    "url": "https://polymarket.com/event/acme"}]})
    r = requests.post(f"{base}/api/watch", json={"story": story, "token": "XXXX.DUMMY.TOKEN.XXXX"}, headers=visitor,
                      timeout=20)
    check("watched: a visitor puts it on the site's watchlist", r.status_code == 200 and r.json()["watching"], r.text)
    pick = {"condition_id": cid, "slug": f"acme-{tag}", "question": "Will Acme be sold?",
            "url": f"https://polymarket.com/event/acme-{tag}", "winner": "Yes", "closed": "2026-11-14T17:58:37+00:00",
            "day": "2026-11-14"}
    sent = c.request("POST", "/api/job/requests", {"requests": [pick]})["requests"]
    run_id = sent[0].get("run_id") if sent else None
    check("watched: sent, it is approved with its own add run", [x["status"] for x in sent] == ["approved"] and
          (run_id or "").startswith(f"add:{cid}:"), sent)
    run = c.request("GET", f"/api/job/run?id={run_id}")
    check("watched: ...whose add.fetch is queued", any(j["kind"] == "add.fetch" and j["state"] == "queued"
                                                       for j in run["jobs"]), run)
    c.request("POST", "/api/job/done", {"requests": [{"condition_id": cid, "status": "added", "name": f"acme-{tag}",
                                                      "note": None}]})
    on = requests.get(f"{base}/api/request", params={"cid": cid}, timeout=20).json()["request"]
    check("watched: the add's report marks it added, under its page name", on["status"] == "added" and
          on["name"] == f"acme-{tag}", on)
    c.request("PUT", "/api/job/catalog", {"open": []})            # its card is no longer on Open now
    c.request("POST", "/api/job/done", {"watched": [story]})
    left = requests.get(f"{base}/api/watch", params={"story": story}, timeout=20).json()
    check("watched: ...and the story leaves the watchlist", left["watching"] is False, left)


def status(base):
    """python3 -m backend.status's reading of GET /api/job/status."""
    from backend import status as B
    doc = sync.Client(base, "dev-job-token", retry_waits=()).request("GET", "/api/job/status")
    out = B.text(doc)
    check("status: the budget, runs, failed steps and reports", out.startswith("Budget: ") and "\nRuns:\n" in out and
          "\nFailed steps (last 14 days):\n" in out and "\nReports:\n" in out, out[:300])


def markers(base):
    """python3 -m backend.markers against the real Worker: a visitor's marker listed with its id, then removed by
    the owner, so it leaves the timeline for everyone."""
    from backend import markers as M
    c = sync.Client(base, "dev-job-token", retry_waits=())
    tag = secrets.token_hex(4)
    name = f"client-{tag}"
    c.request("PUT", "/api/job/catalog", {"markets": [{"name": name, "slug": f"client-slug-{tag}"}]})
    visitor = {"x-test-visitor": f"client-{tag}", "x-test-day": f"client-{tag}"}
    r = requests.post(f"{base}/api/markers", json={"market": name, "t": 1772240100, "label": "Client marker",
                                                   "token": "XXXX.DUMMY.TOKEN.XXXX"}, headers=visitor, timeout=20)
    mid = r.json().get("marker", {}).get("id") if r.status_code == 201 else None
    check("markers: a visitor's marker", mid is not None, r.text)

    def run(*argv):
        out, err, old = io.StringIO(), io.StringIO(), sync.client
        sync.client = lambda *a, **k: c
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = M.main(list(argv))
        finally:
            sync.client = old
        return code, out.getvalue(), err.getvalue()
    code, out, _ = run("list", name)
    check("markers: listed with its id",
          code == 0 and f'  {mid}  Feb 28 2026 00:55 ET  "Client marker"  (added ' in out, out)
    code, out, _ = run("delete", mid)
    check("markers: the owner removes it", code == 0 and out.startswith('Removed "Client marker"'), out)
    left = requests.get(f"{base}/api/markers", params={"market": name}, timeout=20).json()
    check("markers: ...so it leaves the timeline for everyone", left["listed"] and not left["markers"], left)
    code, _, err = run("delete", mid)
    check("markers: removing it again says why", code == 1 and "not_found (HTTP 404)" in err, err)


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8788")
        watched(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8788")
        status(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8788")
        markers(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8788")
    except Exception as e:                                        # noqa: BLE001
        import traceback
        traceback.print_exc()
        failed.append(f"threw: {e}")
    print(f"{passed}/{passed + len(failed)} checks passed (the job's client)")
    sys.exit(1 if failed else 0)
