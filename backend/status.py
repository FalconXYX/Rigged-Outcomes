"""
The backend at a glance, read only (docs/DEPLOY.md): the 30-day budget, the latest runs, Open now's steps waiting
for a free model, the failed steps of the last 14 days and the latest run reports, from the Worker's GET
/api/job/status and, for each daily or catch-up run still queued or running, its gate:* results (GET
/api/job/results; watchlist.steps.Gate). It reads WATCHLIST_API_URL and WATCHLIST_JOB_TOKEN as the job does (the
environment, then ../.env). Times are Toronto's.

    python3 -m backend.status [--json]

Runs: a run whose Open now steps waited for a free model ends with the longest wait (its meta's "waited", which
open.publish sends): "(Open now waited 6 h 40 min for gemma-4-31b-it)". Waiting (only while a step waits): one line
for each step of a run still going whose model is busy now, with when its busy spell began, its checks, the last
one, the next, and when it stops waiting. Kalshi's daily runs are named daily:kalshi-<day>, and their reports start
"Kalshi: "; its failed steps and adds are marked "Kalshi".
--json prints the Worker's answer with "waiting": {run: {kind: record}}.
"""
import argparse
import json
import sys
import urllib.parse

from backend import contract as C
from watchlist import sync


def _at(epoch):
    return C.toronto(epoch).strftime("%b %d %H:%M") if epoch else "-"


def _hm(epoch):
    return C.toronto(epoch).strftime("%H:%M") if epoch else "-"


def _dur(seconds):
    """A wait as people say it: "6 h 40 min", "25 min" or "40 s"."""
    s = max(0, int(seconds or 0))
    if s >= 3600:
        h, m = divmod(s // 60, 60)
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{s // 60} min" if s >= 60 else f"{s} s"


def _waited(run):
    """"  (Open now waited 6 h 40 min for gemma-4-31b-it)": the longest wait in a run's meta, or ""."""
    meta = run.get("meta") if isinstance(run.get("meta"), dict) else {}
    waited = [v for v in (meta.get("waited") or {}).values() if isinstance(v, dict)] \
        if isinstance(meta.get("waited"), dict) else []
    best = max(waited, key=lambda v: int(v.get("waited_s") or 0), default=None)
    if best is None or int(best.get("waited_s") or 0) <= 0:
        return ""
    return f"  (Open now waited {_dur(best['waited_s'])} for {best.get('model') or 'its model'})"


def _unmatched(run):
    """What watchlist.pairs noted in a run, a line each: it goes on after the run's report is sent."""
    meta = run.get("meta") if isinstance(run.get("meta"), dict) else {}
    return [f"                  {p}" for p in meta.get("problems") or [] if str(p).startswith("matching markets:")]


def _last(last):
    """"last 10:42, HTTP 503 in 0.5 s" (or "no answer within 30 s") of a gate record's last check."""
    if not isinstance(last, dict) or not last.get("at"):
        return ""
    got = f"HTTP {last['status']} in {float(last.get('seconds') or 0):g} s" if last.get("status") is not None else \
        (last.get("why") or "no answer")
    return f"; last {_hm(last['at'])}, {got}"


def waiting_lines(waiting):
    """One line for each gate record whose model is busy now ({run: {kind: record}})."""
    lines = []
    for run_id, recs in sorted((waiting or {}).items()):
        for kind, rec in sorted((recs or {}).items()):
            if not isinstance(rec, dict) or rec.get("state") != "busy":
                continue
            lines.append(f"  {run_id} {kind}: {rec.get('model')} busy since {_hm(rec.get('busy_since'))} "
                         f"({int(rec.get('checks') or 0)} checks{_last(rec.get('last'))}); next check "
                         f"{_hm(rec.get('next_at'))}; stops waiting at {_hm(rec.get('stop_at'))}")
    return lines


def text(doc, waiting=None):
    """The status as lines of plain text. waiting: {run: {kind: gate record}} of the runs still going."""
    b, B = doc.get("budget") or {}, C.BUDGET
    used = max((b.get("cpu_ms_30d") or 0) / B["cpu_ms_month"], (b.get("gb_ms_30d") or 0) / B["gb_ms_month"],
               (b.get("invocations_30d") or 0) / B["invocations_month"])
    lines = [f"Budget: {b.get('level', 'ok')}, {used:.0%} of Vercel's 30-day allowance used "
             f"(work slows at {B['level_at']['tight']:.0%}, adds wait at {B['level_at']['low']:.0%}, "
             f"everything stops at {B['level_at']['stop']:.0%})", "", "Runs:"]
    # a Kalshi daily run's id and report say so themselves; an add's says it only by its request's link
    added = {f"add:{r.get('condition_id')}" for r in doc.get("requests") or []
             if str(r.get("url")).startswith("https://kalshi.com/")}
    for r in doc.get("runs") or []:
        lines.append(f"  {_at(r.get('created_at'))}  {r.get('state', ''):<9} {r.get('id')}{_waited(r)}"
                     + ("  (Kalshi)" if str(r.get("id")).rsplit(":", 1)[0] in added else ""))
        lines += _unmatched(r)
    lines += [] if doc.get("runs") else ["  none"]
    busy = waiting_lines(waiting)
    if busy:
        lines += ["", "Waiting:"] + busy
    lines += ["", "Failed steps (last 14 days):"]
    first = lambda e: ((e or "").splitlines() or [""])[0][:160]  # noqa: E731
    def whose(job_id):
        run = str(job_id or "").partition("|")[0]
        return "Kalshi " if C.site_of(run) == "kalshi" or run.rsplit(":", 1)[0] in added else ""
    lines += [f"  {_at(j.get('updated_at'))}  {whose(j.get('id'))}{j.get('kind')}: {first(j.get('error'))}"
              for j in doc.get("failed_jobs") or []] or ["  none"]
    lines += ["", "Reports:"]
    lines += [f"  {_at(r.get('finished_at'))}  {r.get('status')}: {r.get('summary') or ''}"
              for r in doc.get("reports") or []] or ["  none"]
    return "\n".join(lines)


def gates(c, doc):
    """{run: {kind: gate record}} of each daily or catch-up run still queued or running (its gate:* results). A run
    whose results the API does not give is left out: the rest of the status still prints."""
    out = {}
    for r in doc.get("runs") or []:
        if r.get("kind") not in ("daily", "catchup") or r.get("state") not in ("queued", "running"):
            continue
        try:
            got = c.request("GET", "/api/job/results?" + urllib.parse.urlencode({"run": r["id"], "prefix": "gate:"}))
        except sync.ApiError as e:
            if e.refused:
                raise
            print(f"{r['id']}: its waiting steps could not be read ({e})", file=sys.stderr)
            continue
        recs = {}
        for row in (got or {}).get("results") or []:
            v = row.get("value") if isinstance(row, dict) else None
            if isinstance(v, dict):
                recs[v.get("kind") or str(row.get("key", "")).split(":", 1)[-1]] = v
        if recs:
            out[r["id"]] = recs
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="The backend's runs, failed steps and budget.")
    ap.add_argument("--json", action="store_true", help="print the Worker's answer as it is, with the waiting steps")
    args = ap.parse_args(argv)
    c = sync.client()
    if c is None:
        print(sync.NO_API, file=sys.stderr)
        return 1
    doc = c.request("GET", "/api/job/status")
    waiting = gates(c, doc)
    print(json.dumps(dict(doc, waiting=waiting), indent=1) if args.json else text(doc, waiting))
    return 0


if __name__ == "__main__":
    sys.exit(main())
