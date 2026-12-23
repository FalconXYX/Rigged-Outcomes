// npm test: src/lib/retry.ts (when the Watchlist's controls ask the API again, and what becomes of a timeline
// marker kept in this browser), in plain Node, which strips the file's types. Runs in well under a second.
import { test } from "node:test";
import assert from "node:assert/strict";
import { BACKOFF_MS, FRESH_MS, QUICK_MS, TICK_MS, askWait, merged, pace, sitePace, unsent } from "../src/lib/retry.ts";

const ago = (s) => Date.now() / 1000 - s;

test("askWait: every, then twice FRESH_MS per missed ask, up to BACKOFF_MS", () => {
  assert.equal(askWait(0), FRESH_MS);
  assert.equal(askWait(0, 15_000), 15_000);
  assert.equal(askWait(1), 2 * FRESH_MS);
  assert.equal(askWait(1, 10 * 60_000), 10 * 60_000); // never sooner than `every`
  assert.equal(askWait(3), 8 * FRESH_MS);
  assert.equal(askWait(9), BACKOFF_MS);
});

test("pace: 3 s for two minutes after the click, 15 s to ten minutes, then a minute, then 10 minutes after an hour", () => {
  assert.equal(pace(null), 15_000); // no click to count from
  assert.equal(pace(ago(100)), QUICK_MS);
  assert.equal(QUICK_MS, 3_000);
  assert.equal(pace(ago(200)), 15_000);
  assert.equal(pace(ago(1000)), FRESH_MS);
  assert.equal(pace(ago(4000)), 10 * 60_000);
  assert.equal(sitePace(ago(100)), TICK_MS);
  assert.equal(sitePace(ago(1000)), FRESH_MS);
  assert.equal(sitePace(undefined), pace(undefined));
});

test("unsent: a refusal for good drops the marker, a daily limit waits a day, anything else waits", () => {
  for (const c of ["duplicate", "bad_label", "bad_time", "bad_request", "full", "unknown_market", "too_large"]) assert.equal(unsent(c), "drop", c);
  for (const c of ["limit", "busy", "timeline_busy"]) assert.equal(unsent(c), "tomorrow", c);
  for (const c of ["network", "server", "other", "off", "bot_check", null]) assert.equal(unsent(c), "later", String(c));
});

test("merged: the API's markers and the waiting ones it doesn't have yet, by time", () => {
  const api = [{ id: "m1", t: 1000, label: "Strikes", source: "manual", created_at: 1 }];
  const mine = [
    { id: "ev_a", t: 1030, label: "strikes", source: "manual", after: "2026-12-24" }, // the API has it: once
    { id: "ev_b", t: 1100, label: "Strikes", source: "manual" }, // over a minute apart: its own
    { id: "ev_c", t: 900, label: "Talks", source: "manual", after: "2026-12-24" },
  ];
  assert.deepEqual(merged(api, mine).map((e) => e.id), ["ev_c", "m1", "ev_b"]);
  assert.equal("after" in merged(api, mine)[0], false); // a waiting marker shows without its send day
  assert.deepEqual(merged([], []), []);
});
