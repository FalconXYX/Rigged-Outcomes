#!/usr/bin/env python3
"""
Re-exporting the markets on the site (python3 -m backend.site migrate) and checking them (python3 -m backend.site
check): a market's card on the main page and its page are saved together, so a run stopped part way never leaves
a card over a page it doesn't match, and a run that leaves a market out says so. Against the fake Worker's blobs
(tests/test_backend_fakeworker.py); no network; a few seconds.

    python3 tests/test_site_migrate.py

Covers:
  - migrate builds every market again from its record and saves its page, its record and its index entry before
    the next one starts (the markets saved by code from before the card check, each card over a page it doesn't
    match): an API outage on the second market's record leaves the first market's card and page in step, check
    names the second (its entry names another page version), and a second run serves both;
  - a market whose page can't be built (a whale with no score) is named and the command exits 1, its card and
    page left as they were, the other market served; a record saved by another job while its page was built is
    not overwritten, and named;
  - check: OK for a card and page built together; each difference named for a card over a page it doesn't match
    (the main page's whale count against the Timeline tab's, as on the site before the one whale set), from the
    Worker or from downloaded copies.
"""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from helpers import run_checks  # noqa: E402
import test_backend_fakeworker as F  # noqa: E402
import test_export_whale_set as W  # noqa: E402
import requests  # noqa: E402

from pipeline import add_market as A  # noqa: E402
from pipeline import export  # noqa: E402
from backend import site  # noqa: E402
from watchlist import blobs, sync  # noqa: E402

NOW = 1_795_078_800


KALSHI = {"source": "kalshi", "url": "https://kalshi.com/markets/kxfixture"}


def market(name, cid_byte, drop_whale=False, **more):
    """(entry, index, page, data, condition id) of the whale-set fixture market under another name; drop_whale:
    its insiders file misses one whale, so its page can't be built (export.scored_rows). more: further entry fields; with
    KALSHI the insiders file is its header only, as a Kalshi add writes it."""
    entry = dict(W.ENTRY, name=name, slug=f"will-{name}-happen", output=name.capitalize(), **more)
    clean = W.fixture_clean()
    cid = "0x" + cid_byte * 32
    clean["market_id"] = cid
    clean_csv = clean.to_csv(index=False)
    insiders = A.score(entry, clean, W.totals_for)
    text = A.insiders_text(insiders)
    if entry.get("source") == "kalshi":
        text = text.splitlines()[0] + "\n"
    index, page, data = A.build(entry, clean_csv, text)
    if drop_whale:
        short = insiders[insiders["user_id"] != W.wallet(W.WHALES[0])]
        data = dict(data, **{f"{entry['output']}_insiders.csv": A.insiders_text(short)})
    return entry, json.loads(json.dumps(index)), page, data, cid


def stale(index, page):
    """The card and the page as an older export left them: two more rows on the Flagged traders tab than the
    timeline has whales (the SELL exits it once scored), and the card counting them."""
    page = copy.deepcopy(page)
    page["traders"]["traders"] += copy.deepcopy(page["traders"]["traders"][:2])
    page["traders"]["totalWhales"] += 2
    return dict(index, traderWhales=index["traderWhales"] + 2), page


def put_old(c, entry, index, page, data, cid, added_at, code=None):
    """A market as code from before the check saved it: put_market's page, record and index entry with no look at
    the card against the page, and a record whose meta carries no fingerprint (code: the one it carries)."""
    name = entry["name"]
    v = blobs.put(c, site.page_blob(name), export.page_bytes(page), {"name": name, "condition_id": cid, "at": NOW})["version"]
    meta = dict({"entry": entry, "condition_id": cid, "added_at": added_at, "by": "vercel", "v": v},
                **({"fingerprint": code} if code else {}))
    blobs.put_json(c, site.record_blob(name), {"entry": entry, "index": index, "data": data}, meta)
    site.update_index(c, site._upsert(dict(index, v=v)), NOW)


def put_stale(c, m, added_at):
    entry, index, page, data, cid = m
    put_old(c, entry, *stale(index, page), data, cid, added_at)


class Failing:
    """The fake Worker's blob API, with a network error (sync.Client's, after its retries) the first time
    when(method, path) holds."""

    def __init__(self, c, when):
        self.c, self.when, self.failed = c, when, False

    def request(self, method, path, body=None):
        if not self.failed and self.when(method, path):
            self.failed = True
            raise sync.ApiError(None, "network", "ConnectionError")
        return self.c.request(method, path, body)


def served(c):
    """check()'s get over the fake Worker's blobs: (the file, the version served), as the Worker serves
    /api/data/<path> (any ?v=: the live version)."""
    def get(api, path):
        h, doc = blobs.get_json(c, "site:" + path.split("?")[0])
        if h is None:
            missing = requests.Response()
            missing.status_code = 404
            raise requests.HTTPError(path, response=missing)
        return doc, h["version"]
    return get


def entry_of(c, name, blob=site.INDEX):
    return next(e for e in site.read_index(c, blob)[1] if e["name"] == name)


def page_of(c, name):
    return blobs.get_json(c, site.page_blob(name))


def in_step(c, m):
    """The market's index entry is the one built with its page, naming the page's version, and its card shows what
    its page shows."""
    entry, index, page, _, _ = m
    h, got = page_of(c, entry["name"])
    assert got == page, entry["name"]
    card = entry_of(c, entry["name"], site.index_blob(entry))
    added_at = blobs.head(c, site.record_blob(entry["name"]))["meta"]["added_at"]
    assert card == dict(index, added_at=added_at, v=h["version"]), entry["name"]
    assert export.card_problems(card, got) == []


@contextlib.contextmanager
def quiet():
    with contextlib.redirect_stdout(io.StringIO()):
        yield


def test_a_stop_part_way_leaves_no_card_over_another_page():
    c = F.FakeWorker().blobs
    a, b = market("alpha", "a1"), market("beta", "b2")
    put_stale(c, a, 1)
    put_stale(c, b, 2)
    assert site.check(get=served(c), out=lambda s: None) == 2          # the cards over pages they don't match
    flaky = Failing(c, lambda method, path: method == "POST" and path.startswith("/api/job/blobs/market:beta/"))
    with quiet():
        try:
            site.migrate(flaky, now=NOW + 60)
            raise AssertionError("migrate went on past an outage")
        except sync.ApiError as e:
            assert e.outage
    in_step(c, a)                                   # saved whole before beta started
    lines = []
    assert site.check(get=served(c), out=lines.append) == 1
    assert lines[0].split() == ["alpha", "OK"], lines[0]
    assert lines[1].startswith("beta") and "its entry names page version" in lines[1], lines[1]
    with quiet():
        assert site.migrate(c, now=NOW + 120) == ["alpha", "beta"]
    in_step(c, a)
    in_step(c, b)
    assert [e["name"] for e in site.read_index(c)[1]] == ["alpha", "beta"]
    assert site.check(get=served(c), out=lambda s: None) == 0


def test_a_market_that_cannot_be_built_is_named():
    c = F.FakeWorker().blobs
    a, g = market("alpha", "a1"), market("gamma", "c3", drop_whale=True)
    put_stale(c, a, 1)
    put_stale(c, g, 2)
    before = page_of(c, "gamma")[0]["version"], entry_of(c, "gamma")
    err = io.StringIO()
    saved = sync.client
    sync.client = lambda: c
    try:
        with quiet(), contextlib.redirect_stderr(err):
            code = site.main(["migrate"])
    finally:
        sync.client = saved
    assert code == 1 and "gamma" in err.getvalue() and "1 of 2" in err.getvalue(), (code, err.getvalue())
    in_step(c, a)
    assert (page_of(c, "gamma")[0]["version"], entry_of(c, "gamma")) == before        # left as it was


def test_a_record_saved_meanwhile_is_not_overwritten():
    c = F.FakeWorker().blobs
    a = market("alpha", "a1")
    put_stale(c, a, 1)
    real = A.build

    def build_while_saved(entry, *args, **kw):            # the record saved by another job while the page is built
        h, record = blobs.get_json(c, "market:alpha")
        blobs.put_json(c, "market:alpha", dict(record, note="saved meanwhile"), h["meta"], expect=h["version"])
        return real(entry, *args, **kw)
    A.build = build_while_saved
    try:
        with quiet():
            try:
                site.migrate(c, now=NOW + 60)
                raise AssertionError("migrate overwrote a record saved meanwhile")
            except RuntimeError as e:
                assert "alpha" in str(e), e
    finally:
        A.build = real
    assert blobs.get_json(c, "market:alpha")[1]["note"] == "saved meanwhile"


def test_each_site_keeps_its_own_index():
    c = F.FakeWorker().blobs
    a, k = market("alpha", "a1"), market("kappa", "c4", **KALSHI)
    site.put_market(c, *a, now=NOW, added_at=1)
    site.put_market(c, *k, now=NOW, added_at=2)

    def apart():
        for blob, m, added_at in ((site.INDEX, a, 1), (site.KALSHI_INDEX, k, 2)):
            assert [(e["name"], e["added_at"]) for e in site.read_index(c, blob)[1]] == [(m[0]["name"], added_at)]
            in_step(c, m)
    apart()
    with quiet():
        site.rebuild_index(c, now=NOW + 60)
        apart()
        site.migrate(c, now=NOW + 120)
        apart()
        assert site.repair(c, now=NOW + 180)["rebuilt"] == []
        apart()
        for name in ("alpha", "kappa"):                                  # saved by other code
            h, record = blobs.get_json(c, site.record_blob(name))
            blobs.put_json(c, h["name"], record, dict(h["meta"], fingerprint="0" * 12), expect=h["version"])
        assert site.repair(c, now=NOW + 240)["rebuilt"] == ["alpha", "kappa"]
    apart()
    lines = []
    assert site.check(get=served(c), out=lines.append) == 0 and lines[-1].startswith("2 of 2"), lines
    site.update_index(c, lambda es: [dict(es[0], largePurchases=1)], NOW, blob=site.KALSHI_INDEX)
    assert site.check(get=served(c), out=lambda s: None) == 1
    assert site.remove_market(c, "kappa")
    assert site.read_index(c, site.KALSHI_INDEX)[1] == [] and [e["name"] for e in site.read_index(c)[1]] == ["alpha"]
    assert site.remove_market(c, "alpha") and site.read_index(c)[1] == []


def test_check_names_each_difference():
    a, b = market("alpha", "a1"), market("beta", "b2")
    assert export.card_problems(a[1], a[2]) == []
    old_index, old_page = stale(b[1], b[2])
    problems = export.card_problems(old_index, old_page)
    whales = len(old_page["timeline"]["whales"])
    assert f"traderWhales (the Timeline tab's whale bettors): card {whales + 2}, page {whales}" in problems, problems
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "markets"))
        with open(os.path.join(tmp, "index.json"), "w") as f:
            json.dump({"markets": [dict(a[1], v="1" * 32), dict(old_index, v="2" * 32)]}, f)
        with open(os.path.join(tmp, "markets", "alpha.json"), "w") as f:      # the API's layout
            json.dump(a[2], f)
        with open(os.path.join(tmp, "beta.json"), "w") as f:                  # or side by side
            json.dump(old_page, f)
        lines = []
        assert site.check(folder=tmp, out=lines.append) == 1
        assert lines[0].split() == ["alpha", "OK"] and lines[1].startswith("beta") and "traderWhales" in lines[1], lines
        with quiet(), contextlib.redirect_stderr(io.StringIO()):
            assert site.main(["check", "--dir", tmp]) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run_checks(globals())
