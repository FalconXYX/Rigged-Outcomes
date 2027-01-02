"""
The daily run as steps on Vercel (docs/BACKEND.md):
one handler per job kind of backend.contract's job_kinds under
watchlist.steps. The Worker queues the jobs in D1 and the step function
(backend.runtime) claims one, calls its handler with a StepContext (ctx),
and reports what it returns. Every handler works to the step's deadline and
stops before it: a step that cannot finish its next request returns
partial (its cursor), and the job is claimed again.

  daily.begin     the state pruned and saved; the run's work and time
                  (result daily:work); then the main page's markets built
                  again where other code built their page, their card
                  disagrees with it or they have no topic yet
                  (backend.site.repair, within REPAIR_S)
  watch.check     each watched card's markets on the run's site, once a day: one
                  that closed with a result goes to the main page
                  (POST /api/job/requests; the Worker starts its add run)
  closed.scan     the lists to make (yesterday's, and any to make again),
                  the closed markets of the days their counts read (each
                  list's own Toronto day, upsets.list_window, and the 6 days
                  before it, LOOK_BACK_DAYS, which only fold an event's
                  losing markets under its winner and are counted for
                  upsets.grown: from upsets.scan_from) through the word
                  rules (result closed:candidates, the markets in a scratch
                  blob)
  closed.label    AI labels for the markets of the lists' own days the state
                  has none for (the days before need none)
  closed.query    a news query for each market left to check (3 hours past
                  its close, upsets.CHECK_AFTER_HOURS, so the 04:00 run
                  checks all of yesterday; a check that found no report, once
                  more at the next run, which makes its list again)
  closed.news     two Google News searches each (news_cache rows), merged
  closed.judge    the check, five markets to a request
  closed.publish  labels and checks into the state, each list's 3 picks at
                  most, site:closed.json, the picks to the catalog
  open.walk       the open pool (first-entry 99c checks into the state), its
                  events in a scratch blob (result open:stories)
  open.name       names for unnamed stories, reveal dates
  open.news       one search per story, up to the day's cap
  open.read       one step reading per shortlisted story, up to the cap
  open.out        one "already out" reading per story: the current cards
                  every day, then the candidates, up to the cap
  open.publish    the readings into the state, the day's list, site:open.json
  daily.end       the catalog, the run's report; with KALSHI on, Polymarket's daily run then starts pairs.find

open.name, open.read and open.out wait for a free model (Gate): before a
claim's first request a 5-word probe checks the model, and while it is busy
the job leaves the queue (Later "waiting", every PROBE_EVERY_S, doubled after
claims that stored nothing, never pausing the lane), keeping every reading
stored; its next claim probes before it loads anything and asks only what is
still missing. open.read reads on kinds.STEP_FALLBACK_MODEL while Gemma is
busy (its gate checks Gemma first each claim, then the fallback), so it
waits only while both are busy. Waiting stops GATE_STOP_S before the run's
deadline (22:00 and 22:50), and open.read's GATE_WAIT_MAX_S (2 hours) after
its first check at most. The step readings only rank (a story needs none to take a
place), so open.read giving up, failing or not finishing leaves the list to
be made without its missing readings, and a busy Gemma never holds the day's
list back (the day's record says what it left: the catch-up from 10:00
reads it if the model is free then); open.out's "already out" checks are
what a card needs, so when they gave up or did not finish the day keeps the
last list's cards ("not updated today"), never a list made from part of
them. The waits go into the run's report, never onto the page.

A Kalshi run (contract.site_of) has the same jobs, with its own state (state:kalshi) and published files
(site:kalshi/...); only the catalog holds both sites.

The state (the state blob, watchlist.state's format 1) is read by any job
into its own memory and saved only by main-lane jobs, with the
version it loaded as expect: a save another job moved first is merged again
onto the fresh state, up to state_save_tries times, then Later
("state_moved"). The other lanes write results, never the state: every row
a step adds to the state's tables (a label, a filing, a reading) goes out as
a result {"table", "row"} in a checkpoint as it is made, and the later jobs
of the run fold those rows into their copy (fold), so each sees what the
earlier ones found and the publish job saves it.
"""
import hashlib
import json
import os
import random
import threading
from collections import Counter

from backend import contract as C
from backend import outcomes
from backend.outcomes import Later, OutOfTime
from watchlist import ai, blobs, filters, judge, kinds as K, news, opennow, problems, state, store, sync, upsets
from watchlist.common import Budget, day_shift, days_from, local_bounds, local_day, local_iso, log

STEP_TRIES = C.STEP["state_save_tries"]
MODEL_NEED = C.JOB_KINDS["closed.judge"]["need_s"]      # a model request: up to 120 s, and room to report
NEWS_NEED = 40                                          # a search: its 30 s timeout and its retry wait
NEWS_FRESH_S = opennow.NEWS_MAX_AGE_HOURS * 3600        # a search this recent is not made again
NEWS_STORED_S = opennow.STORED_NEWS_HOURS * 3600        # the searches the later steps read
NEWS_FAILS = 3                                          # searches in a row Google refused: the lane waits
NEWS_SEND = 10                                          # searches a checkpoint: each one is a call to the Worker
BAD_ANSWER_RETRIES = 2                                   # a check batch answered badly: asked again, then refused
TRACKED = {t: state.TABLES[t] for t in ("ai_labels", "closed_checks", "open_filings", "open_answers")}
READ_LEFT = ("steps 1", "steps 2")                      # what open.read can leave: first and second step readings
OUT_LEFT = ("already out",)                             # what open.out can leave
PROBE_EVERY_S = 600                                     # a busy model is checked again this long after the last check
PROBE_BACKOFF_MAX_S = 3600                              # ... doubled after each claim in a row that read nothing, to this
GATE_STOP_S = {"open.name": 3600, "open.read": 3600, "open.out": 600}   # waiting stops this long before the deadline
# ... and the step readings' at most this long after the step's first check of its model (Gate.stop_at): they only
# rank, so the list is made without them rather than wait for Gemma until 22:00 (it stayed busy for hours on Nov 29
# and 30); what they left is read by the day's catch-up (from 10:00), or the next day's run
GATE_WAIT_MAX_S = {"open.read": 2 * 3600}
GATE_LABEL = {"open.name": "Open now's names", "open.read": "Open now's step readings",
              "open.out": "Open now's \"already out\" checks"}
# the most daily.begin spends building the main page's markets again (repair_pages): the lists start at most this
# much later, and only on a day with pages to build again (a deploy that changed the page code, a market with no topic
# yet); what is left waits for the next run
REPAIR_S = 150


# ── the context ──────────────────────────────────────────────────────────────

def _get(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def job(ctx, name, default=None):
    """A field of the claimed job (ctx.job)."""
    v = _get(ctx.job, name, default)
    return default if v is None else v


def cap(ctx, name):
    """A cap of the claim's budget (ctx.budget), or None when the claim has none."""
    v = _get(ctx.budget, name)
    if v is None:
        return None
    return int(v * C.CONTRACT["kalshi"]["caps_share"]) if site_of(ctx) == "kalshi" else int(v)


def run_id(ctx):
    return job(ctx, "run_id")


def site_of(ctx):
    return C.site_of(run_id(ctx))


def from_run(ctx):
    """The daily run a catch-up reads (its input's from_run), or this run."""
    return (job(ctx, "input", {}) or {}).get("from_run") or run_id(ctx)


def catching_up(ctx):
    return bool((job(ctx, "input", {}) or {}).get("catch_up")) or job(ctx, "run_kind") == "catchup"


def results(ctx, prefix, run=None):
    """{key: value} of a run's results under prefix (this run by default)."""
    return dict(ctx.results(prefix, run_id=run) if run else ctx.results(prefix))


def result(ctx, key, run=None):
    return results(ctx, key, run).get(key)


class _Out:
    """One job's checkpoints, safe from its threads: results sent as they are made, news rows as RowNews gives them."""

    def __init__(self, ctx):
        self.ctx, self.lock, self.units = ctx, threading.Lock(), 0

    def send(self, results=(), news=(), cursor=None):
        res = [{"key": k, "value": v} for k, v in results]
        rows = [{"key": k, "body": b} for k, b in news]
        if not (res or rows or cursor is not None):
            return
        with self.lock:
            kw = {"results": res, "news": rows}
            if cursor is not None:
                kw["cursor"] = cursor
            self.ctx.checkpoint(**kw)

    def unit(self, n=1):
        with self.lock:
            self.units += n


class StepBudget:
    """common.Budget's face on the step's deadline: left() is the time to it less need seconds (what a request
    must have to end in time), so the lists' code stops starting requests in time."""

    def __init__(self, ctx, need=0.0):
        self.ctx, self.need, self.seconds = ctx, float(need), None

    def left(self):
        return max(0.0, float(self.ctx.left()) - self.need)

    def expired(self, reserve=0.0):
        return self.left() <= reserve


def _short(ctx, need):
    """Fewer than need seconds left in the step."""
    return float(ctx.left()) < need


# ── the state ────────────────────────────────────────────────────────────────

# the last state loaded in this process: (version, the store's image, shas). Never changed, only replaced whole;
# each job gets its own copy, so calls sharing the process share nothing they can change
_KEPT = None


class State:
    """The state blob in an in-memory SQLite copy. load() reads it (an empty store when there is none yet);
    save(merge) applies merge(conn) and saves with expect=<the version loaded>, merging again onto a fresh copy
    when another job saved first. Returns merge's value."""

    def __init__(self, ctx):
        self.ctx, self.api = ctx, ctx.api
        self.name = state.blob_name(site_of(ctx))
        self.conn, self.version, self.shas = None, None, None

    def load(self):
        if self.conn is not None:
            self.conn.close()
        self.conn = store.connect(":memory:")
        global _KEPT
        h, kept = blobs.head(self.api, self.name), _KEPT
        if h and kept and kept[0] == h["version"]:
            self.conn.deserialize(kept[1])
            self.version, _, self.shas = kept
            return self
        _KEPT = kept = None                                      # frees the old image before the download
        h, doc = blobs.get_json(self.api, self.name, h)
        if h is None:
            self.version, self.shas = None, {t: blobs.sha256(b"") for t in state.TABLES}
            return self
        files = state._doc_files(doc)
        state.load_files(self.conn, files, allow_empty=True)
        self.version, self.shas = h["version"], self._shas(files)
        if hasattr(self.conn, "serialize"):                      # an older sqlite3 loads in full every time
            _KEPT = self.version, self.conn.serialize(), self.shas
        return self

    @staticmethod
    def _shas(files):
        """{table: sha256} of a state's files, by their manifest."""
        tables = json.loads(files["manifest.json"])["tables"]
        return {t: tables[t]["sha256"] for t in state.TABLES}

    def save(self, merge):
        for attempt in range(STEP_TRIES):
            if attempt:
                self.load()
            got = merge(self.conn)
            files = state.dump_files(self.conn, by="vercel", made_at=self.ctx.now(), site_dir=self.ctx.tmp)
            shas = self._shas(files)
            if shas == self.shas:
                return got                                       # nothing changed: nothing to save
            try:
                h = blobs.put_json(self.api, self.name, state._doc(files), json.loads(files["manifest.json"]),
                                   expect=self.version)
            except sync.ApiError as e:
                if e.code == "moved":
                    log(f"  state: saved by another job meanwhile; merging again ({attempt + 1}/{STEP_TRIES})")
                    continue
                raise
            self.version, self.shas = h["version"], shas
            log(f"  state saved: version {h['version'][:8]} ({h['bytes'] / 1e6:.1f} MB)")
            return got
        raise Later(self.ctx.now() + C.RETRY["state_moved_s"], "state_moved")


class Touched:
    """The rows a step adds or replaces in the state's tracked tables (temporary triggers on its own copy):
    take() returns [(table, row)] since the last take."""

    def __init__(self, conn):
        self.conn = conn
        with store.LOCK:
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS _touched (tbl TEXT, rid INTEGER, PRIMARY KEY (tbl, rid))")
            for t in TRACKED:
                for ev in ("INSERT", "UPDATE"):
                    conn.execute(f"CREATE TEMP TRIGGER IF NOT EXISTS _t_{t}_{ev.lower()} AFTER {ev} ON main.{t} "
                                 f"BEGIN INSERT OR IGNORE INTO _touched VALUES ('{t}', NEW.rowid); END")
            conn.commit()

    def take(self):
        out = []
        with store.LOCK:
            for t, rid in self.conn.execute("SELECT tbl, rid FROM _touched ORDER BY rowid").fetchall():
                cur = self.conn.execute(f"SELECT * FROM {t} WHERE rowid = ?", (rid,))
                cols = [d[0] for d in cur.description]
                row = cur.fetchone()
                if row is not None:
                    out.append((t, dict(zip(cols, row))))
            self.conn.execute("DELETE FROM _touched")
            self.conn.commit()
        return out


def row_key(kind, table, row):
    pk = json.dumps([row.get(c) for c in TRACKED[table]], ensure_ascii=False)
    return f"{kind}:{table}:{hashlib.sha1(pk.encode('utf-8')).hexdigest()[:24]}"


def row_results(kind, rows):
    return [(row_key(kind, t, r), {"table": t, "row": r}) for t, r in rows]


def fold(conn, ctx, prefixes, run=None):
    """The rows earlier jobs of the run wrote as results (row_results) into this copy of the state; returns how
    many. Replaying a row is harmless: each replaces itself."""
    n = 0
    with store.transaction(conn):
        for prefix in prefixes:
            for _, v in sorted(results(ctx, prefix, run).items()):
                if not (isinstance(v, dict) and v.get("table") in TRACKED and isinstance(v.get("row"), dict)):
                    continue
                cols = sorted(v["row"])
                conn.execute(f"INSERT OR REPLACE INTO {v['table']} ({', '.join(cols)}) "
                             f"VALUES ({', '.join('?' * len(cols))})", [v["row"][c] for c in cols])
                n += 1
    return n


# ── scratch blobs and the published files ───────────────────────────────────

def scratch_name(run, name):
    return f"scratch:{hashlib.sha1(run.encode('utf-8')).hexdigest()[:16]}:{name}"


def put_scratch(ctx, name, doc):
    """A run's document over a result's 200 KB: a scratch blob (pruned after 3 days); returns its reference."""
    bname = scratch_name(run_id(ctx), name)
    h = blobs.put_json(ctx.api, bname, doc, {"run": run_id(ctx), "made_at": local_iso(ctx.now())})
    return {"blob": bname, "version": h["version"]}


def get_scratch(ctx, ref):
    """The document a reference points at, or None when it is gone."""
    if not isinstance(ref, dict) or not ref.get("blob"):
        return None
    try:
        h, doc = blobs.get_json(ctx.api, ref["blob"])
    except blobs.BlobError as e:
        log(f"  ! {ref['blob']}: {e}")
        return None
    return doc if h is not None else None


def _published(site, name):
    """The published name of a site's file: "closed", or "kalshi/closed"."""
    return name if site == "polymarket" else f"{site}/{name}"


def get_site(ctx, name, site=None):
    """A published file (closed, open or index) of the run's own site, or of the one given, parsed, or None."""
    blob = f"site:{_published(site or site_of(ctx), name)}.json"
    try:
        h, doc = blobs.get_json(ctx.api, blob)
    except blobs.BlobError as e:
        log(f"  ! {blob} is damaged ({e}); counted as none")
        return None
    return doc if h is not None else None


def put_site(ctx, name, data):
    """Publish a list: site:closed.json or site:open.json, byte for byte (the Worker serves it at /api/data/)."""
    from watchlist import publish
    return publish.put_list(ctx.api, _published(site_of(ctx), name), data, made_at=ctx.now())


def added_entries(ctx):
    """The added markets' index entries (site:index.json), for the main page's slugs."""
    doc = get_site(ctx, "index") or {}
    return [m for m in doc.get("markets") or [] if isinstance(m, dict)]


# ── the run's work and time ──────────────────────────────────────────────────

def work_of(ctx):
    """daily.begin's daily:work result for this run (a catch-up: its day's run), or a fresh one."""
    w = result(ctx, "daily:work", from_run(ctx))
    if isinstance(w, dict):
        return w
    return {"now": int(ctx.now()), "work": {}}


def run_now(ctx):
    """The daily run's own time: every step of it builds the lists as at this moment (news windows, days)."""
    return int(work_of(ctx).get("now") or ctx.now())


def fresh_work(ctx, fallback):
    """GET /api/job/work now (the markets sent to the main page since the run began), else fallback."""
    try:
        return ctx.api.request("GET", "/api/job/work") or fallback
    except sync.ApiError as e:
        if e.refused:
            raise
        return fallback


def requested_of(work):
    rows = list(work.get("requests") or []) + list(work.get("added") or [])
    return frozenset(str(r["condition_id"]).lower() for r in rows if isinstance(r, dict) and r.get("condition_id"))


def watched_of(ctx, work):
    """The watched stories of the run's own site. Kalshi's are kalshi:<story> (given without the prefix) and
    link:kalshi:<ticker> (given whole)."""
    kalshi, out = site_of(ctx) == "kalshi", set()
    for w in work.get("watched") or []:
        story = str(w.get("story") or "") if isinstance(w, dict) else ""
        if story and story.startswith(("kalshi:", "link:kalshi:")) == kalshi:
            out.add(story.removeprefix("kalshi:"))
    return out


def published_story(ctx, story):
    """A story of watched_of as the watchlist holds it."""
    return f"kalshi:{story}" if site_of(ctx) == "kalshi" and not story.startswith("link:") else story


def note(ctx, message):
    """One line for the run's report (run_meta problems), once a run: two jobs hitting the same wall say it once."""
    problems.note(message)
    got = list((getattr(ctx, "_meta", None) or {}).get("problems") or job(ctx, "run_meta", {}).get("problems") or [])
    line = problems._one_line(message)
    if line not in got:
        ctx.meta(problems=(got + [line])[-10:])


# ── what a failed model or news request means for the job ───────────────────

def model_later(ctx, e, client=None):
    """A model request that failed: Later for a busy model (5-10 minutes, the lane paused) or a spent daily quota
    (until it resets, the lane paused), when that comes before the run's deadline; None (go on without it) for a
    refused key, a refused request, or a reset after the deadline."""
    now = int(ctx.now())
    spent = client is not None and judge._all_spent(client)
    if getattr(e, "config", False) or getattr(e, "status", None) in (401, 403):
        note(ctx, f"the Gemini key was refused ({ai._scrub(str(e))[:120]})")
        return None
    if spent or (getattr(e, "status", None) == 429 and ai._DAILY_QUOTA.search(str(e))):
        reset = C.next_quota_reset(now)
        if reset >= int(job(ctx, "run_deadline", 0) or 0):
            note(ctx, "the model's daily allowance is spent; the rest waits for the next run")
            return None
        return Later(reset, "model_quota", pause_lane_until=reset)
    if ai.is_busy(e):
        wait = now + random.randint(*C.RETRY["model_busy_s"])
        return Later(wait, "model_busy", pause_lane_until=wait)
    return None


def news_later(ctx):
    wait = int(ctx.now()) + C.RETRY["news_limited_s"]
    return Later(wait, "news_limited", pause_lane_until=wait)


def polymarket_later(ctx, e):
    if problems.classify(e) == problems.OUTSIDE:
        return Later(int(ctx.now()) + C.RETRY["polymarket_down_s"], "polymarket_down")
    return None


# ── Open now's model steps wait for a free model (the user: "run a proper run when its not [busy]") ──

def _hm(epoch):
    """HH:MM in Toronto."""
    return C.toronto(epoch).strftime("%H:%M")


def _dur(seconds):
    """A wait as people say it: "6 h 40 min", "25 min" or "40 s"."""
    s = max(0, int(seconds))
    if s >= 3600:
        h, m = divmod(s // 60, 60)
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{s // 60} min" if s >= 60 else f"{s} s"


def _busy_seen(client):
    """Whether the client met a busy answer this claim (ai.Client.stats["busy"])."""
    return int((getattr(client, "stats", None) or {}).get("busy", 0)) > 0


def _said(p):
    """What a probe got, short: "HTTP 503 in 0.5 s, Retry-After 30", or "no answer within 30 s" (its why)."""
    if p.get("status") is None:
        return p.get("why") or "no answer"
    ra = p.get("retry_after")
    return f"HTTP {p['status']} in {float(p.get('seconds') or 0):g} s" + (f", Retry-After {ra:g}" if ra is not None
                                                                        else "")


def _status_why(p):
    """"HTTP 403: API key not valid…" (the why alone with no status)."""
    why = problems._one_line(p.get("why") or "", 80)
    return f"HTTP {p['status']}: {why}" if p.get("status") is not None else why


class Gate:
    """A gated Open now step's check of its model (open.name, open.read, open.out): no request of the step's goes
    to a busy model. One record per job, the run's result gate:<kind>, checkpointed at every check and change (a
    later keeps it; open.publish, daily.end and backend.status read it):

      {"kind", "model", "state": "free" | "busy" | "fallback" | "unavailable" | "gave_up" (no record: nothing
       checked yet), "checks", "busy_checks", "first_at", "busy_since" (the busy spell going on, else None),
       "waited_s" (busy spells already ended), "spells" (the last 5 busy spells, [from, to]), "wasted" (claims in a
       row let in that stored nothing and ended waiting), "wasted_total", "next_at" (the waiting later's
       run_after), "stop_at", "unavailable" ({"result", "status", "why"} of a quota / refused / gone / error
       probe), "last" (the last probe of the step's model: at, result, status, seconds, retry_after, why),
       "fallback" (the step client's next model, looked at while the step's model was busy: {"model",
       "first_at" (the first claim it read for), "uses" (the claims it read for), "last" (its last probe)}),
       "gave_up_at"}

    A step whose client has a next model in its chain (open.read: Gemma, then kinds.STEP_FALLBACK_MODEL) looks at
    it when the probe finds the step's model busy: free, the claim reads on it (state "fallback", the busy model
    passed over in the claim's client, ai.Client.pass_over), and the next claim checks the step's model first
    again; busy or unavailable too, the step waits as before.

    first(make_client): a claim of a job whose record says busy probes before it loads anything (Later "waiting",
    or "stop" at the stop time); ready(client), through opennow.Run.gate_ok: a claim probes just before its first
    request (none when the record says the model answers, one a claim at most: "no work, no look"); wait(stored):
    the end of a claim that met a busy model, Later("waiting") PROBE_EVERY_S on (doubled after each claim in a row
    that was let in and stored nothing, up to PROBE_BACKOFF_MAX_S), never past stop_at and never pausing the lane
    (the closed list shares it); give_up(whats): at the stop time (stop_at: GATE_STOP_S before the run's deadline,
    and for open.read GATE_WAIT_MAX_S after its first check at most) the job
    ends done, its left row saying opennow.WAITED_OUT: open.read's as "steps_down" (the list is made without its
    missing step readings), open.out's as "down" (the day keeps its last cards). Times are the Worker's clock
    (ctx.now())."""

    def __init__(self, ctx, kind, model):
        self.ctx, self.kind, self.model = ctx, kind, model
        got = result(ctx, f"gate:{kind}")
        self.rec = dict(got) if isinstance(got, dict) else {}
        self.checked = None          # this claim's probe answer (the fallback's, when the claim reads on it)
        self.why = None              # why the probe found the model busy (opennow.Run.wait)
        self.passed = None           # the busy model this claim passes over for its client's next one

    @property
    def stop_at(self):
        """When waiting stops: GATE_STOP_S before the run's deadline, and GATE_WAIT_MAX_S after the record's first
        check when the kind has one (open.read: 2 hours)."""
        at = int(job(self.ctx, "run_deadline", 0) or 0) - GATE_STOP_S[self.kind]
        most, first = GATE_WAIT_MAX_S.get(self.kind), self.rec.get("first_at")
        return at if most is None or not first else min(at, int(first) + most)

    def first(self, make_client):
        """Before anything is loaded: a job whose record says busy probes now (Later("waiting") while busy, "stop"
        at the stop time); None to go on."""
        if self.rec.get("state") != "busy":
            return None
        p = self.check(make_client())
        if p["result"] == "busy":
            return self.wait()
        return None

    def ready(self, client):
        """Whether the run may ask its model now: this claim's probe, else none when the record says it answers (the
        step's model itself: a claim after one that read on the fallback checks the step's model again)."""
        if self.checked is not None:
            if self.passed and hasattr(client, "pass_over"):
                client.pass_over(self.passed)            # first()'s probe sent this claim to the fallback
            return self.checked["result"] != "busy"
        if self.rec.get("state") in ("free", "unavailable"):
            return True
        return self.check(client)["result"] != "busy"

    @staticmethod
    def _next_model(client, model):
        """The model after `model` in the client's chain (not skipped) that a claim may read on while `model` is
        busy, or None: a client of one model, or one that cannot pass a model over."""
        models = list(getattr(client, "models", None) or ())
        if model not in models or not hasattr(client, "pass_over"):
            return None
        skip = set(getattr(client, "skip", None) or ())
        return next((m for m in models[models.index(model) + 1:] if m not in skip), None)

    def check(self, client):
        """One probe (ai.Client.probe) of the step's model, into the record; when it is busy and the client has a
        next model, a probe of that one too: free, the claim reads on it. Returns the answer the claim goes by
        (the fallback's when it reads on it)."""
        p = client.probe()
        now, rec = int(self.ctx.now()), self.rec
        rec.setdefault("first_at", now)                         # before stop_at, which may count from it
        rec.update(kind=self.kind, model=self.model, stop_at=self.stop_at)
        rec["checks"] = rec.get("checks", 0) + 1
        rec["last"] = dict(at=now, **{k: p.get(k) for k in ("result", "status", "seconds", "retry_after", "why")})
        ended, fb = None, None
        other = self._next_model(client, p.get("model")) if p["result"] == "busy" else None
        if other is not None:
            f = client.probe(model=other)
            got = dict(rec.get("fallback") or {}, model=other)
            got["last"] = dict(at=now, **{k: f.get(k) for k in ("result", "status", "seconds", "retry_after", "why")})
            if f["result"] == "free":
                fb = f
                got.setdefault("first_at", now)
                got["uses"] = int(got.get("uses") or 0) + 1
                client.pass_over(p["model"])                    # this claim reads on the fallback from its first request
                self.passed = p["model"]
            rec["fallback"] = got
        if p["result"] == "busy":
            rec["busy_checks"] = rec.get("busy_checks", 0) + 1
        if p["result"] == "busy" and fb is None:
            self.why = f"the probe found {self.model} busy ({_said(p)})"
        else:
            if rec.get("state") == "busy" and rec.get("busy_since"):          # the busy spell ends: no more waiting
                ended = now - rec["busy_since"]
                rec["waited_s"] = rec.get("waited_s", 0) + ended
                if rec.get("spells"):
                    rec["spells"][-1][1] = now
                rec["busy_since"] = None
            if fb is not None:
                rec["state"] = "fallback"
            elif p["result"] == "free":
                rec["state"] = "free"
            else:
                rec["state"] = "unavailable"
                rec["unavailable"] = {"result": p["result"], "status": p.get("status"), "why": p.get("why")}
        self.checked = fb or p
        self.save()
        doing = "naming" if self.kind == "open.name" else "reading"
        if fb is not None:
            log(f"gate {self.kind}: {self.model} busy ({_said(p)}); {fb['model']} free ({_said(fb)})"
                + (f" after {_dur(ended)} of waiting" if ended is not None else "") + f"; {doing} on it")
        elif p["result"] == "free":
            log(f"gate {self.kind}: {self.model} free ({_said(p)})"
                + (f" after {_dur(ended)} of waiting" if ended is not None else "") + f"; {doing}")
        elif p["result"] != "busy":                                           # the busy line comes with the wait
            log(f"gate {self.kind}: {self.model} unavailable ({_status_why(p)}); going on as today")
        return self.checked

    def wait(self, stored=0):
        """The end of a claim that met a busy model (and first()'s busy probe): the busy spell (a new one unless one
        is going on), the claims that stored nothing counted, then Later("waiting") at the next check, or "stop"
        once it is the stop time. A claim that only checked (never let in) sets its next check PROBE_EVERY_S after
        that check's own time (rec["last"]["at"]), however long the look at the fallback took since; one let in,
        after now. stored: what this claim stored (readings, stories named)."""
        now, rec = int(self.ctx.now()), self.rec
        rec.update(kind=self.kind, model=self.model, stop_at=self.stop_at)
        if rec.get("state") != "busy":                                        # a new busy spell
            rec.update(state="busy", busy_since=now)
            rec["spells"] = ((rec.get("spells") or []) + [[now, None]])[-5:]
        let_in = not (self.checked and self.checked["result"] == "busy")     # the claim asked the model
        if let_in:
            if stored:
                rec["wasted"] = 0
            else:
                rec["wasted"] = rec.get("wasted", 0) + 1
                rec["wasted_total"] = rec.get("wasted_total", 0) + 1
        if now >= self.stop_at:
            self.save()
            return "stop"
        # a claim that only checked counts from its check: the probe of the client's next model (the fallback, through
        # the client's request spacing) may have taken seconds since, and the next check stays PROBE_EVERY_S after it
        base = now if let_in else int((rec.get("last") or {}).get("at") or now)
        nxt = min(base + min(PROBE_EVERY_S * 2 ** min(rec.get("wasted", 0), 12), PROBE_BACKOFF_MAX_S), self.stop_at)
        rec["next_at"] = nxt
        self.save()
        if let_in:
            what = (f"stor{'y' if stored == 1 else 'ies'} named" if self.kind == "open.name" else
                    f"reading{'' if stored == 1 else 's'} stored")
            log(f"gate {self.kind}: {self.model} busy part way ({stored} {what} this claim); next check {_hm(nxt)}")
        else:
            p = self.checked
            why = "" if p.get("status") is None else f": {problems._one_line(p.get('why') or '', 80)}"
            log(f"gate {self.kind}: {self.model} busy ({_said(p)}{why}); busy since {_hm(rec['busy_since'])}, "
                f"check {rec.get('checks', 0)}; next check {_hm(nxt)}")
        raise Later(nxt, "waiting")                                          # never pause_lane_until

    def went_on(self, stored):
        """The end of a claim that did not wait: one that stored something starts the count of wasted claims again."""
        if stored > 0 and self.rec.get("wasted"):
            self.rec["wasted"] = 0
            self.save()

    def give_up(self, whats):
        """The stop time with the model still busy: the job ends done. open.read's left row (what it left, kept)
        says its step model gave up (steps_down: opennow.WAITED_OUT), so open.publish makes the list without the
        missing step readings; open.out's says the model is down (down: WAITED_OUT), so open.publish keeps the
        last list's cards; open.name names nothing more and the run goes on. A note for the run's report."""
        now, rec = int(self.ctx.now()), self.rec
        since = (rec.get("spells") or [[rec.get("busy_since") or now]])[0][0]    # the oldest busy spell kept
        if rec.get("busy_since"):
            rec["waited_s"] = rec.get("waited_s", 0) + now - rec["busy_since"]
            if rec.get("spells"):
                rec["spells"][-1][1] = now
        rec.update(kind=self.kind, model=self.model, state="gave_up", gave_up_at=now, busy_since=None)
        self.save()
        if self.kind in ("open.read", "open.out"):
            prev = result(self.ctx, f"{self.kind}:left") or {}
            down = "steps_down" if self.kind == "open.read" else "down"
            row = {"left": prev.get("left") or {w: [] for w in whats}, "step_failed": prev.get("step_failed") or [],
                   "step_failed_busy": prev.get("step_failed_busy") or [], "down": None, "down_busy": False,
                   "steps_down": None, "steps_down_busy": False, "found": int(prev.get("found") or 0)}
            row.update({down: opennow.WAITED_OUT, f"{down}_busy": True})
            self.ctx.checkpoint(results=[{"key": f"{self.kind}:left", "value": row}])
        # open.read's says what happened to its readings, not the list's outcome: open.out and open.publish have not
        # run yet, and the publish's own note says what the list became
        tail = {"open.name": "unnamed stories wait for the next run",
                "open.read": "its step readings stopped; the list is made without them"}.get(
            self.kind, "the list kept its last cards")
        log(f"gate {self.kind}: {self.model} still busy at {_hm(now)} (check {rec.get('checks', 0)}); no more "
            f"waiting: {tail}")
        note(self.ctx, f"Open now: {self.model} stayed busy from {_hm(since)} to {_hm(now)} "
                       f"({rec.get('checks', 0)} checks); {tail}")
        return None

    def save(self):
        self.ctx.checkpoint(results=[{"key": f"gate:{self.kind}", "value": self.rec}])


# ── daily.begin, watch.check ─────────────────────────────────────────────────

def daily_begin(ctx):
    now = int(ctx.now())
    work = ctx.api.request("GET", "/api/job/work") or {}
    work = {k: list(work.get(k) or []) for k in ("requests", "watched", "added")}
    st = State(ctx).load()
    st.save(lambda conn: state.prune(conn, now))
    ctx.checkpoint(results=[{"key": "daily:work", "value": {"now": now, "day": local_day(now), "work": work}}])
    log(f"daily run {local_day(now)}: {len(watched_of(ctx, work))} watched card(s)")
    if site_of(ctx) == "polymarket":
        repair_pages(ctx)
        return
    index = f"site:{_published(site_of(ctx), 'index')}.json"      # the site's pages load it before the first add
    if blobs.head(ctx.api, index) is None:
        blobs.put_json(ctx.api, index, {"markets": [], "updated_at": C.toronto_iso(now)},
                       {"by": "vercel", "markets": 0}, expect=None)


def repair_pages(ctx):
    """The main page's markets built again where other code built their page, their card disagrees with it or they
    have no topic yet (backend.site.repair), for REPAIR_S of the step at most. Each market it could not build again is
    a line of the run's report; nothing here fails the step, so the lists never wait on it longer. Returns repair's
    answer (None when it failed)."""
    from backend import site
    start = float(ctx.left())

    def left():
        return min(float(ctx.left()), REPAIR_S - (start - float(ctx.left())))
    try:
        got = site.repair(ctx.api, now=int(ctx.now()), left=left)
    except Exception as e:                                   # the lists go on whatever happened here
        note(ctx, f"main page: the repair of its markets stopped ({type(e).__name__}: {e})")
        return None
    for name, why in got["failed"].items():
        note(ctx, f"main page: {name} could not be rebuilt and keeps its card and page ({why})")
    log(f"main page: {got['markets']} market(s), {len(got['rebuilt'])} built again"
        + (f", {len(got['failed'])} could not be" if got["failed"] else "")
        + (f", {len(got['left'])} left for the next run" if got["left"] else ""))
    return got


def watch_check(ctx):
    from pipeline import polymarket_api
    work = work_of(ctx)["work"]
    stories = sorted(watched_of(ctx, work))
    if not stories:
        ctx.checkpoint(results=[{"key": "watch:done", "value": {"finished": []}}])
        return
    st = State(ctx).load()
    on_main = sync.main_page_slugs(added_entries(ctx))

    def markets_of(story):
        try:
            return sync.story_markets(st.conn, story, site_of(ctx))
        except (polymarket_api.PolymarketAPIError, OutOfTime) as e:
            down = isinstance(e, OutOfTime) or problems.classify(e) == problems.OUTSIDE
            if down and int(job(ctx, "laters", 0)) < 3:
                raise Later(int(ctx.now()) + C.RETRY["polymarket_down_s"], "polymarket_down") from e
            raise

    _, finished = sync.send_watched(ctx.api, stories, on_main, markets_of)
    ctx.checkpoint(results=[{"key": "watch:done", "value": {"finished": sorted({published_story(ctx, s) for s in finished})}}])


# ── the closed list ──────────────────────────────────────────────────────────

def _kalshi_days(ctx, days):
    """({day: {"markets", "left_out"}}, days still unread): Kalshi's closed markets of the days, read a Toronto day
    at a time and saved after each (a day takes over a minute). The days this run, or the newest daily run of the last
    3, has saved are not read again."""
    from pipeline import kalshi_api
    today = C.run_day(run_id(ctx))
    runs = [run_id(ctx)] + [f"daily:{C.CONTRACT['kalshi']['slot']}{day_shift(today, -i)}" for i in (1, 2, 3)]
    have = {}
    for run in runs:
        doc = get_scratch(ctx, {"blob": scratch_name(run, "closed-days")})
        if doc is not None:
            have = {d: doc[d] for d in days if d in doc}
            break
    missing = [d for d in days if d not in have]
    for i, d in enumerate(missing):
        # the first is always read: the job is claimed again at once, so a claim with no progress would only
        # use up its partials
        if i and _short(ctx, 120):
            return have, len(missing) - i
        tally = Counter()
        got = kalshi_api.closed_markets(*local_bounds(d), min_volume=upsets.MIN_VOLUME, tally=tally)
        # "markets closed" counts what Polymarket's does: not the unsettled or the too small
        have[d] = {"markets": [filters.slim_market(m) for m in got],
                   "left_out": {k: n for k, n in tally.items() if k not in ("read", "not final", "too small")}}
        put_scratch(ctx, "closed-days", have)
    return have, 0


def closed_scan(ctx):
    from pipeline import polymarket_api
    from watchlist import net
    now = run_now(ctx)
    st = State(ctx).load()
    prev = get_site(ctx, "closed")
    lists = upsets.list_days(prev, now)                 # yesterday's list, and any to make again
    # every day the lists' counts read: their own days and the LOOK_BACK_DAYS before them, whose markets decide an
    # event's ladder (a losing outcome settled on a list's day folds under its winner) and are counted for grown
    days = days_from(upsets.scan_from(lists[0]), lists[-1])
    since, until = local_bounds(days[0])[0], local_bounds(days[-1])[1]
    try:
        if site_of(ctx) == "kalshi":
            read, left = _kalshi_days(ctx, days)
            if left:
                return ctx.partial({"left": left})
            closed = [m for d in days for m in read[d]["markets"]]
        else:
            read = {}
            closed = net.closed_markets(since, until, min_volume=upsets.MIN_VOLUME)
    except polymarket_api.PolymarketAPIError as e:
        later = polymarket_later(ctx, e)
        if later is None:
            raise
        raise later
    out = upsets.scan_days([filters.slim_market(m) for m in closed], st.conn, days)
    for d, got in read.items():                         # what Kalshi's reader left out counts as closed and dropped
        out[d]["dropped"] = dict(Counter(out[d]["dropped"]) + Counter(got["left_out"]))
        out[d]["closed_markets"] += sum(got["left_out"].values())
    n = sum(len(d["markets"]) for d in out.values())
    ref = put_scratch(ctx, "closed-scan", {"now": now, "lists": lists, "days": out})
    ctx.checkpoint(results=[{"key": "closed:candidates", "value": {"ref": ref, "days": days, "lists": lists,
                                                                   "markets": n}}])
    log(f"closed list: {len(closed)} closed {days[0]} to {days[-1]}, {n} through the word rules (lists "
        f"{', '.join(lists)})")


def _scan(ctx):
    """closed.scan's days ({day: {markets, dropped, closed_markets}}), or None when it did not finish."""
    got = result(ctx, "closed:candidates")
    doc = get_scratch(ctx, (got or {}).get("ref"))
    return (doc or {}).get("days") if isinstance(doc, dict) else None


def _lists(ctx):
    """The list days closed.scan chose."""
    return sorted(result(ctx, "closed:candidates")["lists"])


def _own_markets(scan, lists):
    """The scanned markets of the days the lists hold (upsets.list_window), the only ones whose labels are read: a
    list's candidates are its own days' markets (upsets.after_labels); the days before them only decide an event's
    ladder, with no label."""
    own = sorted({d for day in lists for d in upsets.list_window(day)} & set(scan))
    return [m for d in own for m in scan[d]["markets"]]


def _closed_state(ctx):
    st = State(ctx).load()
    fold(st.conn, ctx, ("closed.label:",))
    return st


def _checks_done(ctx):
    return results(ctx, "closed.judge:")


def _candidates(scan, conn, today, lists):
    """[(list day, market, label, folded)] of the lists' windows (upsets.window_candidates: each Polymarket event
    once a window), with the labels the state (and this run) holds; a market in several windows once."""
    labels = upsets.cached_labels(_own_markets(scan, lists), conn, today)
    out, seen = [], set()
    for day in lists:
        for m, lab, folded in upsets.window_candidates(scan, day, labels, conn)[0]:
            if m["conditionId"] not in seen:
                seen.add(m["conditionId"])
                out.append((day, m, lab, folded))
    return out


def _unchecked(ctx, conn, cands):
    """The candidates to check this run: CHECK_AFTER_HOURS past their close at the run's time, with no check in the
    state or one that found no report and is due its one more search and judgement (judge.needs_check), and not
    judged by this run."""
    done, now = _checks_done(ctx), run_now(ctx)
    return [m for _, m, _, _ in cands if upsets.due(m, now)
            and judge.needs_check(store.get_closed_check(conn, m["conditionId"], judge.PROMPT_VERSION))
            and f"closed.judge:{m['conditionId']}" not in done]


def _news_key(query, after, before):
    """A search's news_cache key: its query and its window's after: / before: operators."""
    return f"{query}|{news.build_query('', after, before).strip()}"


def closed_label(ctx):
    scan = _scan(ctx)
    if not scan:
        return
    st = _closed_state(ctx)
    today = local_day(run_now(ctx))
    cursor = dict(job(ctx, "cursor", {}) or {})
    tried = dict(cursor.get("tried") or {})
    kept = _own_markets(scan, _lists(ctx))              # the lists' own days only: the days before need no label
    have = upsets.cached_labels(kept, st.conn, today)
    todo = [m for m in kept if str(m.get("id")) not in have and tried.get(str(m.get("id")), 0) < 2]
    if not todo:
        return
    out, client, seen = _Out(ctx), ai.Client(), Touched(st.conn)
    ask_again = False
    for i in range(0, len(todo), ai.BATCH_SIZE):
        if _short(ctx, MODEL_NEED):
            return ctx.partial({"tried": tried})
        batch = todo[i:i + ai.BATCH_SIZE]
        try:
            got = ai.label_markets(batch, conn=st.conn, client=client, workers=1, today=today)
        except ai.GeminiError as e:
            out.send(row_results("closed.label", seen.take()))
            later = model_later(ctx, e, client)
            if later is not None:
                raise later
            return
        for m in batch:
            tried[str(m.get("id"))] = tried.get(str(m.get("id")), 0) + 1
        out.send(row_results("closed.label", seen.take()), cursor={"tried": tried})
        out.unit()
        if not got:             # label_markets leaves out a busy or failed batch: it is asked once more later
            if judge._all_spent(client):
                later = model_later(ctx, ai.GeminiError("no model left today", status=429), client)
                if later is not None:
                    raise later
                return
            ask_again = ask_again or any(tried[str(m.get("id"))] < 2 for m in batch)
    if ask_again:                                           # one wait for all of them
        later = model_later(ctx, ai.GeminiError("no label from the model", status=503), client)
        if later is not None:
            raise later


def closed_query(ctx):
    scan = _scan(ctx)
    if not scan:
        return
    st = _closed_state(ctx)
    cands = _candidates(scan, st.conn, local_day(run_now(ctx)), _lists(ctx))
    done = results(ctx, "closed.query:")
    todo = [m for m in _unchecked(ctx, st.conn, cands) if f"closed.query:{m['conditionId']}" not in done]
    out, client = _Out(ctx), ai.Client()
    for i in range(0, len(todo), judge.QUERY_BATCH):
        if _short(ctx, MODEL_NEED):
            return ctx.partial({"left": len(todo) - i})
        batch = todo[i:i + judge.QUERY_BATCH]
        queries = judge.write_queries(batch, client)         # the question itself stands in for a missing one
        out.send([(f"closed.query:{m['conditionId']}", {"query": queries[judge.short_id(m)]}) for m in batch])
        out.unit()


def closed_news(ctx):
    scan = _scan(ctx)
    if not scan:
        return
    st = _closed_state(ctx)
    cands = _candidates(scan, st.conn, local_day(run_now(ctx)), _lists(ctx))
    queries, found = results(ctx, "closed.query:"), results(ctx, "closed.news:")
    todo = []
    for m in _unchecked(ctx, st.conn, cands):
        cid = m["conditionId"]
        q = (queries.get(f"closed.query:{cid}") or {}).get("query") or judge.fallback_query(m)
        if f"closed.news:{cid}" not in found:
            todo.append((m, q, [(sq, a, b, _news_key(sq, a, b)) for sq, a, b in judge.searches(m, q)]))
    if not todo:
        return
    stored = {}
    keys = sorted({k for _, _, ss in todo for _, _, _, k in ss})
    for i in range(0, len(keys), C.LIMITS["news_get_keys"]):
        stored.update(_news_bodies(ctx.news_get(keys[i:i + C.LIMITS["news_get_keys"]], NEWS_FRESH_S)))
    news.SPACING.set(news.Spacer())
    out, fails, missed = _Out(ctx), 0, False
    try:
        for m, q, ss in todo:
            raws = []
            for sq, after, before, key in ss:          # the model's query over the news window, the question's
                raw = stored.get(key)                   # own words around the close (judge.searches)
                if raw is None:
                    if _short(ctx, NEWS_NEED):
                        return ctx.partial({"left": len(todo)})
                    try:
                        try:
                            raw = news.search(sq, after=after, before=before)
                        except news.NewsError as e:                  # one that blipped: once more, 5 s later
                            if not e.transient:
                                raise
                            log(f"  ! {m.get('question')}: {e}; asking again in {judge.NEWS_RETRY_WAIT} s")
                            _sleep(ctx, judge.NEWS_RETRY_WAIT)
                            raw = news.search(sq, after=after, before=before)
                    except news.NewsError as e:
                        log(f"  ! {m.get('question')}: {e}")
                        fails += 1
                        if fails >= NEWS_FAILS:
                            raise news_later(ctx)
                        missed = True
                        break                           # this market waits for the next pass, its searches kept
                    fails = 0
                    out.unit()
                    stored[key] = raw
                    out.send(news=[(key, raw)])
                raws.append(raw)
            if len(raws) == len(ss):
                out.send([(f"closed.news:{m['conditionId']}",
                           {"query": q, "headlines": judge.merge_headlines(m, q, raws)})])
        if missed and int(job(ctx, "laters", 0)) < 3:       # back in two minutes for the ones that failed
            raise news_later(ctx)
    finally:
        ctx.units(out.units)


def _news_bodies(got):
    """{key: headlines} from ctx.news_get's answer ({key: headlines}, or the Worker's {key: {day, fetched_at,
    body}})."""
    out = {}
    for k, v in (got or {}).items():
        body = v.get("body") if isinstance(v, dict) else v
        if isinstance(body, list):
            out[k] = body
    return out


def closed_judge(ctx):
    scan = _scan(ctx)
    if not scan:
        return
    st = _closed_state(ctx)
    cands = _candidates(scan, st.conn, local_day(run_now(ctx)), _lists(ctx))
    found = results(ctx, "closed.news:")
    cursor = dict(job(ctx, "cursor", {}) or {})
    refused = set(cursor.get("refused") or [])
    bad = dict(cursor.get("bad") or {})                     # {conditionId: bad answers this run}
    todo = []
    for m in _unchecked(ctx, st.conn, cands):
        n = found.get(f"closed.news:{m['conditionId']}")
        if isinstance(n, dict) and isinstance(n.get("headlines"), list) and m["conditionId"] not in refused:
            todo.append((m, n["query"], n["headlines"]))
    out = _Out(ctx)
    client = ai.Client(models=judge.JUDGE_MODELS, retries=judge.JUDGE_RETRIES)
    again = False                                           # a batch answered badly: asked again at the next claim
    for i in range(0, len(todo), judge.JUDGE_BATCH):
        if _short(ctx, MODEL_NEED):
            return ctx.partial({"refused": sorted(refused), "bad": bad})
        batch = todo[i:i + judge.JUDGE_BATCH]
        try:
            got, model = judge._ask(client, judge.prompt(site_of(ctx)), [judge.card(m, h) for m, _, h in batch],
                                    judge.CHECK_SCHEMA, "checks")
        except (ai.GeminiError, ValueError) as e:
            ids = {m["conditionId"] for m, _, _ in batch}
            unusable = not isinstance(e, ai.GeminiError) or e.status == 200     # not JSON, or unusable (HTTP 200)
            tries = max(bad.get(c, 0) for c in ids)
            if (isinstance(e, ai.GeminiError) and e.refused) or (unusable and tries >= BAD_ANSWER_RETRIES):
                refused |= ids                                  # the same request is refused the same way
                out.send(cursor={"refused": sorted(refused), "bad": bad})
                continue
            if unusable:                                        # the model answered: no wait, no lane pause
                bad.update(dict.fromkeys(ids, tries + 1))
                out.send(cursor={"refused": sorted(refused), "bad": bad})
                again = True
                continue
            later = model_later(ctx, e, client)
            if later is not None:
                raise later
            return
        rows = []
        for m, q, h in batch:
            c, cid = judge.normalise(got.get(judge.short_id(m)) or {}), m["conditionId"]
            if c is None:                                       # left out, or no verdict: a bad answer for this one
                bad[cid] = bad.get(cid, 0) + 1
                if bad[cid] > BAD_ANSWER_RETRIES:
                    refused.add(cid)
                else:
                    again = True
            else:
                made = judge.tries(store.get_closed_check(st.conn, m["conditionId"], judge.PROMPT_VERSION))
                c.update(query=q, headlines=h, model=model, tries=made + 1)    # a check made again counts its tries
                rows.append((f"closed.judge:{m['conditionId']}", c))
        out.send(rows)
        out.unit()
    if again:
        return ctx.partial({"refused": sorted(refused), "bad": bad})


def closed_publish(ctx):
    scan = _scan(ctx)
    if not scan:
        note(ctx, "the closed list's scan did not finish; the list keeps its last version")
        return
    now = run_now(ctx)
    base = work_of(ctx)["work"]
    work = fresh_work(ctx, base)
    requested, watched = requested_of(work), watched_of(ctx, base)
    prev = get_site(ctx, "closed") or {}
    checks = _checks_done(ctx)
    st = State(ctx).load()

    lists = _lists(ctx)
    kalshi = site_of(ctx) == "kalshi"
    per_day = C.CONTRACT["kalshi"]["closed_per_day"] if kalshi else upsets.PER_DAY

    def merge(conn):
        fold(conn, ctx, ("closed.label:",))
        for key, c in sorted(checks.items()):
            if isinstance(c, dict) and c.get("verdict"):
                store.save_closed_check(conn, key.split(":", 1)[1], judge.PROMPT_VERSION, c)
        old = {d["day"]: d for d in upsets.window_lists(prev)}
        earlier = upsets.earlier_picks(prev)
        today = local_day(now)
        labels = upsets.cached_labels(_own_markets(scan, lists), conn, today)
        have = {}
        cands = _candidates(scan, conn, today, lists)              # the lists' candidates, each market once
        for _, m, _, _ in cands:
            c = store.get_closed_check(conn, m["conditionId"], judge.PROMPT_VERSION)
            if c:
                have[m["conditionId"]] = judge.settle(c)
        for day in lists:
            window = {d: scan[d] for d in upsets.window_of(day) if d in scan}
            got = upsets.run_day(day, None, conn, watched=watched, before=earlier, requested=requested,
                                 labels=labels, checks=have, scanned=window, now=now, per_day=per_day)
            got["counted_at"] = local_iso(now)
            old[day] = got
        # the markets the lists counted as not checked (upsets.UNCHECKED), each once: the sum of the lists' counts,
        # as a market is on its own close day's list only (a window of more days would put it on several)
        missed = sum(1 for _, m, _, _ in cands if upsets.due(m, now) and m["conditionId"] not in have)
        return upsets.make_doc(old, now, per_day=per_day), missed

    doc, missed = st.save(merge)
    if kalshi:
        theirs = upsets.earlier_picks(get_site(ctx, "closed", "polymarket"))
        for p in (p for d in doc["days"] for p in d.get("picks") or []):
            match = upsets.same_story(p, theirs)
            if match:
                p["same_story"] = match["condition_id"]
            else:
                p.pop("same_story", None)
    put_site(ctx, "closed", upsets.dumps(doc))
    if missed:
        note(ctx, f"the closed list could not check {missed} market(s); their lists are made again at the next run")
    made = [d for d in doc["days"] if d["day"] in lists]
    log(f"closed list published: {sum(len(d['picks']) for d in made)} pick(s) on {len(made)} list(s) "
        f"({', '.join(lists)})")
    # the picks go to the catalog now, so "Add to main page" works on them while Open now still waits for its model
    # (daily.end, which sends the whole catalog, comes after open.publish)
    try:
        _catalog(ctx, kinds=("closed",))
        log("catalog: the closed list's picks sent")
    except sync.ApiError as e:
        if e.refused:
            raise
        log(f"  ! catalog not sent ({e}); daily.end sends it")     # the publish itself stands


# ── the open list ────────────────────────────────────────────────────────────

def slim_event(e):
    """A pool event (opennow.pool_event) as the later steps read it: of Polymarket's own fields ("gamma"), only
    those they use."""
    g = e["gamma"]
    theirs = {k: g[k] for k in ("url", "source") if k in g}              # Kalshi's: the cards' link and site
    tags = [{"label": t.get("label")} if isinstance(t, dict) else t for t in g.get("tags") or []]
    return dict(e, gamma={"id": g.get("id"), "title": g.get("title"), "tags": tags, **theirs},
                markets=[dict(m, gamma={k: m["gamma"].get(k) for k in ("id", "question", "description", "endDate")})
                         for m in e["markets"]])


def _pool(ctx):
    """The day's pool as open.walk made it ({"counts", "events"}: opennow.Run's pool), or None."""
    got = result(ctx, "open:stories", from_run(ctx))
    doc = get_scratch(ctx, (got or {}).get("ref"))
    if not isinstance(doc, dict) or "counts" not in doc:
        return None
    for e in doc["events"]:
        e["filing"] = K.Filing(*e["filing"])
    return doc


class RowNews:
    """opennow.NewsCache's face on the news_cache rows: prefetch(keys) loads the stored searches (fetched within
    max_age_s), get() reads them, put() holds a new one and checkpoints every NEWS_SEND, flush() the rest."""

    def __init__(self, ctx, max_age_s, out=None):
        self.ctx, self.max_age_s, self.out, self.data = ctx, int(max_age_s), out, {}
        self.unsent = []

    def prefetch(self, keys):
        todo = sorted({k for k in keys if k not in self.data and len(k) <= C.LIMITS["news_key_chars"]})
        step = C.LIMITS["news_get_keys"]
        for i in range(0, len(todo), step):
            self.data.update(_news_bodies(self.ctx.news_get(todo[i:i + step], self.max_age_s)))

    def get(self, key, now):
        return self.data.get(key)

    def put(self, key, headlines, now):
        self.data[key] = headlines
        if self.out is not None:
            self.out.unit()
            self.unsent.append((key, headlines))
            if len(self.unsent) >= NEWS_SEND:
                self.flush()

    def flush(self):
        if self.unsent:
            self.out.send(news=self.unsent)
            self.unsent = []


def _open_state(ctx, prefixes=("open.name:",)):
    st = State(ctx).load()
    fold(st.conn, ctx, prefixes)
    return st


def _no_events(ctx):
    note(ctx, "the open list's walk did not finish; the list keeps its last version")


def open_walk(ctx):
    from pipeline import kalshi_api, polymarket_api
    from watchlist import net
    now = run_now(ctx)
    walk = kalshi_api.open_events if site_of(ctx) == "kalshi" else net.walk_open_events
    try:
        events = walk(min_volume=K.MIN_VOLUME)
        if not events:
            raise polymarket_api.PolymarketAPIError("the open walk came back empty", status=503)
    except polymarket_api.PolymarketAPIError as e:
        later = polymarket_later(ctx, e)
        if later is None:
            raise
        raise later
    st = State(ctx).load()

    def merge(conn):
        r = opennow.Run(conn, now, walk=lambda: events)
        r.build_pool()                                           # first-entry 99c checks recorded, never again
        return r

    r = st.save(merge)
    ref = put_scratch(ctx, "open-pool", {"counts": r.counts, "events": [slim_event(e) for e in r.events]})
    ctx.checkpoint(results=[{"key": "open:stories", "value": {"ref": ref, "events": len(r.events)}}])
    log(f"open list: {len(r.events)} events in the pool")


def open_name(ctx):
    if result(ctx, "open:stories", from_run(ctx)) is None:      # the walk did not finish (as _pool None)
        return
    gate = Gate(ctx, "open.name", K.OPEN_MODEL)
    if gate.first(lambda: opennow.open_client(gated=True)) == "stop":
        return gate.give_up(("names",))
    pool = _pool(ctx)
    if pool is None:
        return
    now = run_now(ctx)
    st = _open_state(ctx)
    out, seen = _Out(ctx), Touched(st.conn)
    r = opennow.Run(st.conn, now, client=opennow.open_client(gated=True), pool=pool,
                    budget=StepBudget(ctx, MODEL_NEED), catch_up=catching_up(ctx), gate=gate)
    cut = False
    try:
        r.build_pool()
        r.build_stories()
        r.name_stories()
        if not r.wait:
            r.reveal_dates()
    except OutOfTime:                     # backend.outcomes': the step's deadline cut a request or a retry wait
        cut = True
    finally:
        out.send(row_results("open.name", seen.take()))
        ctx.units(sum(r.requests.values()))
    work_left = cut or (bool(r.left.get("names")) and r.spent())
    if r.wait or (work_left and r.named == 0 and _busy_seen(r.client)):
        if gate.wait(stored=r.named) == "stop":
            return gate.give_up(("names",))
    gate.went_on(r.named)
    if r.left.get("names") or cut:
        return ctx.partial({"left": len(r.left.get("names") or ())})
    if r.names_down:
        note(ctx, f"Open now: naming stopped ({ai._scrub(r.names_down)[:120]}); unnamed stories wait for the next run")


def _open_per_day(ctx):
    return C.CONTRACT["kalshi"]["open_per_day"] if site_of(ctx) == "kalshi" else K.PER_DAY


def _open_run(ctx, st, pool, now, cache, **knobs):
    """A Run of the day's open list on this job's state copy, its news from the stored searches (cache)."""
    return opennow.make_run(st.conn, now, pool=pool, news_cache=cache,
                            before_news=lambda r: cache.prefetch([k for _, _, k in r.news_keys()]),
                            naming=False, label_cache_only=True, catch_up=catching_up(ctx), per_day=_open_per_day(ctx),
                            **knobs)


def open_news(ctx):
    pool = _pool(ctx)
    if pool is None:
        return
    now = run_now(ctx)
    st = _open_state(ctx)
    out = _Out(ctx)
    cache = RowNews(ctx, NEWS_FRESH_S, out)
    news.SPACING.set(news.Spacer())
    searched = []

    def search(q, **kw):
        searched.append(q)
        return news.search(q, **kw)

    r = None
    try:
        r = _open_run(ctx, st, pool, now, cache, cached_news=False, search=search, client=None,
                      news_limit=cap(ctx, "open_searches"), budget=StepBudget(ctx, NEWS_NEED),
                      sleep=lambda s: _sleep(ctx, s))
    except opennow.NotStored:
        return
    finally:
        cache.flush()
        ctx.units(out.units)
    if r.down == opennow.NEWS_LATE:
        return ctx.partial({"searched": len(r.searched)})
    if (r.news_down or r.counts["news searches failed"]) and int(job(ctx, "laters", 0)) < 3:
        raise news_later(ctx)
    if r.news_down:
        note(ctx, f"{opennow.NEWS_DOWN}: the open list is made from the searches stored")
    log(f"open list: news for {len(r.searched)} stories ({len(searched)} new searches)")


def _sleep(ctx, seconds):
    outcomes.sleep(seconds, "a news retry")


def _answers_hook(ctx, out, kind):
    """on_answer for a Run: each reading stored goes out at once as a result row."""
    def hook(story, sha, version, run, data, model):
        row = {"story": story, "headlines_sha1": sha, "version": version, "run": int(run),
               "data": json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), "model": model,
               "created_at": run_now(ctx)}
        out.send(row_results(kind, [("open_answers", row)]))
        if model != "rule":
            out.unit()
    return hook


def _done_today(ctx, prefix):
    """Readings this day's runs made under prefix (the daily run's and, for a catch-up, its own)."""
    n = len(results(ctx, prefix))
    if catching_up(ctx) and from_run(ctx) != run_id(ctx):
        n += len(results(ctx, prefix, from_run(ctx)))
    return n


def _left_of(r, whats, before=None):
    """What a step's Run left for the next run, for the day's record (_carry): {"left": {what: [story]}} of whats
    (Run.left), the failed readings, the model down (no new cards today), the step model down (its readings
    stopped; the list is made without them), and the useful readings found, with those of the job's earlier claims
    (before: what they wrote)."""
    return {"left": {w: sorted(r.left.get(w) or ()) for w in whats}, "step_failed": sorted(r.step_failed),
            "step_failed_busy": sorted(r.step_failed_busy), "down": r.down, "down_busy": r.down_busy,
            "steps_down": r.steps_down, "steps_down_busy": r.steps_down_busy,
            "found": r.found + int((before or {}).get("found") or 0)}


def open_read(ctx):
    if result(ctx, "open:stories", from_run(ctx)) is None:      # the walk did not finish (as _pool None)
        return
    gate = Gate(ctx, "open.read", K.STEP_MODEL)
    if gate.first(lambda: opennow.make_step_client(gated=True)) == "stop":
        return gate.give_up(READ_LEFT)
    pool = _pool(ctx)
    if pool is None:
        return
    now = run_now(ctx)
    st = _open_state(ctx, ("open.name:", "open.read:"))
    out = _Out(ctx)
    limit = cap(ctx, "open_reads")
    left = None if limit is None else max(0, limit - _done_today(ctx, "open.read:open_answers:"))
    r, cut = None, False
    try:
        r = _open_run(ctx, st, pool, now, RowNews(ctx, NEWS_STORED_S), cached_news=True, client=None,
                      workers=C.LISTS["open_read_workers"], reads_left=left, out_reserve_minutes=0,
                      budget=StepBudget(ctx, MODEL_NEED), on_answer=_answers_hook(ctx, out, "open.read"), gate=gate)
        prev = store.previous_open_day(st.conn, r.today)
        prev_updated = store.previous_open_day(st.conn, r.today, status=opennow.STATUS_UPDATED)
        r.shortlist(prev_updated if prev_updated is not None else prev)
        r.read_all_steps()
    except opennow.NotStored:
        return
    except OutOfTime:                     # backend.outcomes': the step's deadline cut a request or a retry wait
        if r is None:
            raise
        cut = True
    finally:
        ctx.units(out.units)
        if r is not None:
            out.send([("open.read:left", _left_of(r, READ_LEFT, result(ctx, "open.read:left")))])
    # out of time with first or second readings left (the places' second readings come after the last first one):
    # the job goes on where it stopped, the readings made already stored. A busy model (the probe, a story left
    # busy, or the deadline cutting a claim that stored nothing after busy answers): it waits outside, the readings
    # kept, and its next claim asks only what is still missing
    work_left = cut or (any(r.left.get(w) for w in READ_LEFT) and r.steps_spent())
    if r.wait or r.busy_left or (work_left and out.units == 0 and _busy_seen(r.step_client)):
        if gate.wait(stored=out.units) == "stop":
            return gate.give_up(READ_LEFT)
    gate.went_on(out.units)
    if work_left:
        return ctx.partial({"read": r.step_stats.get("reading 1: stories read", 0)})


def open_out(ctx):
    if result(ctx, "open:stories", from_run(ctx)) is None:      # the walk did not finish (as _pool None)
        return
    gate = Gate(ctx, "open.out", K.OPEN_MODEL)
    if gate.first(lambda: opennow.open_client(gated=True)) == "stop":
        return gate.give_up(OUT_LEFT)
    pool = _pool(ctx)
    if pool is None:
        return
    now = run_now(ctx)
    st = _open_state(ctx, ("open.name:", "open.read:", "open.out:"))
    out = _Out(ctx)
    limit = cap(ctx, "open_out")
    left = None if limit is None else max(0, limit - _done_today(ctx, "open.out:open_answers:"))
    r, cut = None, False
    try:
        r = _open_run(ctx, st, pool, now, RowNews(ctx, NEWS_STORED_S), cached_news=True, client=None,
                      read_steps=False, out_left=left, out_reserve_minutes=0, budget=StepBudget(ctx, MODEL_NEED),
                      on_answer=_answers_hook(ctx, out, "open.out"), gate=gate)
        prev = store.previous_open_day(st.conn, r.today)
        prev_updated = store.previous_open_day(st.conn, r.today, status=opennow.STATUS_UPDATED)
        r.found_before = int((result(ctx, "open.out:left") or {}).get("found") or 0)
        r.build(prev, prev_updated)
    except opennow.NotStored:
        return
    except OutOfTime:                     # backend.outcomes': the step's deadline cut a request or a retry wait
        if r is None:
            raise
        cut = True
    finally:
        ctx.units(out.units)
        if r is not None:
            out.send([("open.out:left", _left_of(r, OUT_LEFT, result(ctx, "open.out:left")))])
    work_left = cut or (bool(r.left.get("already out")) and r.spent())
    if r.wait or r.busy_left or (work_left and out.units == 0 and _busy_seen(r.client)):
        if gate.wait(stored=out.units) == "stop":
            return gate.give_up(OUT_LEFT)
    gate.went_on(out.units)
    if work_left:
        return ctx.partial({"found": r.found})


def _carry(ctx):
    """What open.read and open.out left, for the day's record (opennow.daily's carry). open.read's model or news being
    down only stops the step readings ("steps_down"); open.out's means no new cards today ("down")."""
    read, out = (result(ctx, k) or {} for k in ("open.read:left", "open.out:left"))
    got = [v for v in (read, out) if v]
    return {"left": {w: list(ks) for v in got for w, ks in v["left"].items()},
            "step_failed": sorted({k for g in got for k in g["step_failed"]}),
            "step_failed_busy": sorted({k for g in got for k in g["step_failed_busy"]}),
            "down": out.get("down"), "down_busy": bool(out.get("down_busy")),
            "steps_down": read.get("steps_down") or read.get("down"),
            "steps_down_busy": bool(read.get("steps_down_busy")),
            "found": sum(g["found"] for g in got)}


def open_publish(ctx):
    pool = _pool(ctx)
    if pool is None:
        _no_events(ctx)
        return
    now = run_now(ctx)
    carry = _carry(ctx)
    # "already out" checks left unfinished (open.out cancelled at the run's deadline, or failed): no list is made
    # from part of them, so the day keeps the last list's cards ("not updated today"). Step readings left unfinished
    # (open.read cancelled or failed) only rank: the list is made without them. A job cancelled for the budget is
    # neither (the day is made from what is stored by design)
    missing = [m for m in job(ctx, "missing", []) or [] if isinstance(m, dict) and m.get("error") != "budget"]
    if any(m.get("kind") == "open.out" for m in missing) and not carry.get("down"):
        carry["down"], carry["down_busy"] = opennow.NOT_FINISHED, True
    if any(m.get("kind") == "open.read" for m in missing) and not carry.get("steps_down"):
        carry["steps_down"], carry["steps_down_busy"] = opennow.NOT_FINISHED, True
    if carry.get("steps_down") and carry["steps_down"] != opennow.WAITED_OUT and not carry.get("down"):
        note(ctx, f"Open now: the step readings stopped ({ai._scrub(str(carry['steps_down']))[:120]}); the list was "
                  f"made without them")
    st = State(ctx).load()
    per_day = _open_per_day(ctx)

    def merge(conn):
        fold(conn, ctx, ("open.name:", "open.read:", "open.out:"))
        cache = RowNews(ctx, NEWS_STORED_S)
        try:
            # the cards' time left counts from now, when they are written (the run's time is hours earlier on a day
            # a model was busy)
            return opennow.daily(conn=conn, now=now, pool=pool, out_path=None, news_cache=cache,
                                 before_news=lambda r: cache.prefetch([k for _, _, k in r.news_keys()]),
                                 cached_news=True, naming=False, label_cache_only=True, read_steps=False,
                                 budget=Budget(0), catch_up=catching_up(ctx), carry=carry,
                                 written_at=int(ctx.now()), per_day=per_day)
        except opennow.NotStored as e:
            note(ctx, f"the catch-up changed nothing: the day's news searches are not all stored ({e})")
            return None

    summary = st.save(merge)
    if summary is None:
        return
    doc = opennow.open_doc(st.conn, now, per_day=per_day, site=site_of(ctx))
    if site_of(ctx) == "kalshi":
        _kalshi_cards(ctx, doc)
    put_site(ctx, "open", _open_bytes(doc))
    day = opennow.latest_day(st.conn)
    waited = _waits(ctx)
    ctx.meta(left=opennow.left_unread(day), **({"waited": waited} if waited else {}))
    log(f"open list published: {summary['day']} {summary['status']}, {len(summary['picks'])} card(s)")


def _kalshi_cards(ctx, doc):
    """Kalshi's open.json as published: each card's same_story (Polymarket's published card on the same story: the
    same id, else upsets.same_story) and its id as the watchlist holds it."""
    theirs = {}
    for d in (get_site(ctx, "open", "polymarket") or {}).get("days") or []:     # newest first
        for c in d.get("cards") or []:
            theirs.setdefault(c["id"], c)
    for c in (c for d in doc["days"] for c in d["cards"]):
        match = theirs.get(c["id"]) or upsets.same_story(c, theirs.values())
        if match:
            c["same_story"] = match["id"]
        c["id"] = published_story(ctx, c["id"])


def _gates(ctx):
    """{kind: record} of this run's gate records (Gate) that made a check."""
    out = {}
    for key, rec in sorted(results(ctx, "gate:").items()):
        if isinstance(rec, dict) and int(rec.get("checks") or 0) > 0:
            out[rec.get("kind") or key.split(":", 1)[1]] = rec
    return out


def _waited_s(rec, now):
    """The seconds a gate record's model was busy: its ended spells, and the one going on until now."""
    since = rec.get("busy_since")
    return int(rec.get("waited_s") or 0) + (max(0, int(now) - int(since)) if since else 0)


def _waits(ctx):
    """The run meta's "waited": {kind: {"model", "state", "waited_s", "checks", "spells"}} of the gates that waited a
    minute or more, or gave up (backend.status shows the longest)."""
    now = int(ctx.now())
    return {kind: {"model": rec.get("model"), "state": rec.get("state"), "waited_s": _waited_s(rec, now),
                   "checks": int(rec.get("checks") or 0), "spells": rec.get("spells") or []}
            for kind, rec in _gates(ctx).items()
            if _waited_s(rec, now) >= 60 or rec.get("state") == "gave_up"}


def _open_bytes(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# ── daily.end ───────────────────────────────────────────────────────────────

def _catalog(ctx, kinds=("markets", "closed", "open")):
    """PUT /api/job/catalog: the main page's markets, the closed list's picks, the open list's cards (kinds: the
    sections to send; the API keeps the others as they were). A section sent replaces the last one whole, so it holds
    both sites' rows; one with no readable file of Polymarket's is not sent, whatever Kalshi has."""
    body = {}
    for site in ("polymarket", "kalshi"):
        paths = {}
        for name in ("closed", "open"):
            doc = get_site(ctx, name, site) if name in kinds else None
            if doc is not None:                             # the run's own closed.json is what _report reads
                own = "" if site == site_of(ctx) else f"{site}-"
                paths[f"{name}_path"] = os.path.join(ctx.tmp, f"{own}{name}.json")
                with open(paths[f"{name}_path"], "w") as f:
                    json.dump(doc, f)
            else:
                paths[f"{name}_path"] = os.path.join(ctx.tmp, f"no-{name}.json")
        if "markets" in kinds and site == "polymarket":     # the API adds every added market's record itself
            body = sync.catalog_payload(markets_path=sync.MARKETS_FILE, added=added_entries(ctx), **paths)
            continue
        got = sync.catalog_payload(markets_path=os.path.join(ctx.tmp, "no-markets.json"), added=None, **paths)
        for kind, rows in got.items():
            if site == "polymarket":
                body[kind] = rows
            elif kind in body:
                body[kind] += rows
    if body:
        ctx.api.request("PUT", "/api/job/catalog", body)


def _spells(rec, now):
    """"04:12–06:30 and 09:10–10:52": a gate record's busy spells (one going on: until now)."""
    spells = [s for s in rec.get("spells") or [] if isinstance(s, list) and s]
    parts = [f"{_hm(s[0])}–{_hm(s[1] if len(s) > 1 and s[1] else now)}" for s in spells]
    return ", ".join(parts[:-1]) + f" and {parts[-1]}" if len(parts) > 1 else "".join(parts)


def _wait_lines(ctx):
    """One line of the run's report a gated Open now step that waited a minute or more ("Open now's step readings
    waited 6 h 40 min for gemma-4-31b-it (busy 04:12–10:52, 41 checks)"): not a problem, the list came later."""
    now, lines = int(ctx.now()), []
    for kind, rec in _gates(ctx).items():
        waited = _waited_s(rec, now)
        if waited < 60:
            continue
        spells = _spells(rec, now)
        wasted = int(rec.get("wasted_total") or 0)
        lines.append(f"{GATE_LABEL.get(kind, kind)} waited {_dur(waited)} for {rec.get('model')} ("
                     + (f"busy {spells}, " if spells else "") + f"{int(rec.get('checks') or 0)} checks"
                     + (f", {wasted} claim{'s' if wasted != 1 else ''} read nothing after a free check"
                        if wasted else "") + ")")
    return lines


def _fallback_lines(ctx):
    """One line of the run's report a gated Open now step that read on its client's next model while its own was
    busy ("Open now's step readings ran on gemini-3.1-flash-lite while gemma-4-31b-it was busy (from 04:09)"): not
    a problem, the readings were made."""
    lines = []
    for kind, rec in _gates(ctx).items():
        fb = rec.get("fallback") or {}
        if int(fb.get("uses") or 0) > 0 and fb.get("first_at"):
            lines.append(f"{GATE_LABEL.get(kind, kind)} ran on {fb.get('model')} while {rec.get('model')} was busy "
                         f"(from {_hm(fb['first_at'])})")
    return lines


def _probe_problems(ctx):
    """One line a gated step whose probe found its model could not be used (a refused key, a gone model)."""
    lines = []
    for kind, rec in _gates(ctx).items():
        u = rec.get("unavailable") or {}
        if u.get("result") in ("refused", "gone"):
            lines.append(f"{GATE_LABEL.get(kind, kind)}: {rec.get('model')} could not be used (probe: "
                         f"{_status_why(u)})")
    return lines


def _deadline_problem(ctx):
    """One line when the Worker gave the daily run an earlier deadline than this contract's daily_deadline: it runs
    an older contract than the step function (the Python deployed before the Worker, docs/DEPLOY.md), so Open now
    could not wait for its model through the day."""
    rid, want_at = str(run_id(ctx) or ""), C.CONTRACT["schedule"]["daily_deadline"]
    if job(ctx, "run_kind") != "daily" or not rid.startswith("daily:"):
        return []
    got = int(job(ctx, "run_deadline", 0) or 0)
    if not got or got >= C.toronto_at(C.run_day(rid), want_at):
        return []
    return [f"the daily run's deadline was {_hm(got)}, not {want_at}: the Worker runs an older contract, so Open now "
            f"could not wait for its model (deploy the Worker)"]


def _report(ctx, conn, mode, watched=()):
    meta = job(ctx, "run_meta", {}) or {}
    found = list(meta.get("problems") or [])
    missing = [m for m in job(ctx, "missing", []) or [] if isinstance(m, dict)]
    found += [f"{m.get('kind')} {m.get('state')}" + (f": {m.get('error')}" if m.get("error") else "") for m in missing]
    found += _probe_problems(ctx) + _deadline_problem(ctx)
    # not problems: the list came later, as it should on a busy day, or the fallback model read the steps
    waits = _wait_lines(ctx) + _fallback_lines(ctx)
    closed_path = os.path.join(ctx.tmp, "closed.json")
    summary = sync.run_summary(conn, closed_path if os.path.exists(closed_path) else os.path.join(ctx.tmp, "none"),
                               started_at=run_now(ctx))
    if site_of(ctx) == "kalshi":
        summary = f"Kalshi: {summary}"
    status = "partial" if found else "success"
    body = {"requests": [], "watched": sorted(watched),
            "run": {"mode": mode, "status": status, "started_at": run_now(ctx), "finished_at": int(ctx.now()),
                    "summary": "; ".join([summary] + waits + [problems._one_line(p, 160) for p in found])[:500],
                    "url": None}}
    ctx.api.request("POST", "/api/job/done", body)
    log(f"reported ({status}): {summary}")


def daily_end(ctx):
    _catalog(ctx)
    if catching_up(ctx):
        log("catch-up: the catalog sent")
        return
    watched = (result(ctx, "watch:done") or {}).get("finished") or []
    _report(ctx, State(ctx).load().conn, "full", watched)
    if ctx.kalshi and site_of(ctx) == "polymarket":         # it looks up both sites' markets
        ctx.child("pairs.find", "0")


__all__ = ["daily_begin", "watch_check", "closed_scan", "closed_label", "closed_query", "closed_news", "closed_judge",
           "closed_publish", "open_walk", "open_name", "open_news", "open_read", "open_out", "open_publish",
           "daily_end", "OutOfTime"]
