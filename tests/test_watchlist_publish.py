#!/usr/bin/env python3
"""
Offline tests for the lists' publish to the site's data (watchlist.publish),
against the fake API (tests/fake_api.py). No network.

    python3 tests/test_watchlist_publish.py

Covers a list saved byte for byte as site:<name>.json (what the Worker
serves at /api/data/), its kept versions, a name that is not a list
refused.
"""
import contextlib
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_api import FakeApi  # noqa: E402
from helpers import run_checks  # noqa: E402
from watchlist import blobs, publish as P  # noqa: E402


def test_a_list_is_saved_byte_for_byte():
    api = FakeApi()
    data = json.dumps({"generated_at": "2026-11-19T04:12:00-05:00", "days": [{"day": "2026-11-18", "picks": []}]},
                      separators=(",", ":")).encode()
    with contextlib.redirect_stdout(io.StringIO()):
        h = P.put_list(api, "closed", data, made_at=1_795_078_800)
        assert blobs.get(api, "site:closed.json")[1] == data and h["bytes"] == len(data)
        assert blobs.head(api, "site:closed.json")["meta"]["made_at"] == "2026-11-19T04:00:00-05:00"
        P.put_list(api, "closed", data + b" ")
    assert [v["bytes"] for v in blobs.versions(api, "site:closed.json")] == [len(data)]     # the last one kept
    assert blobs.head(api, "site:open.json") is None


def test_only_the_two_lists():
    api = FakeApi()
    try:
        P.put_list(api, "index", b"{}")
        raise AssertionError("published index.json as a list")
    except ValueError as e:
        assert "closed or open" in str(e)


if __name__ == "__main__":
    run_checks(globals())
