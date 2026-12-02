"""
The harness's seed lists, made from live data in a stack's workspace (tests/end-to-end/stack.mjs runs it, then
saves what it wrote to the stack's database the way the job does: `python3 -m watchlist.state push --seed` and
`python3 -m watchlist.sync catalog`, with the stack's WATCHLIST_API_URL and WATCHLIST_JOB_TOKEN).

  closed.json  real Polymarket markets that closed in the --days complete Toronto days before today
               (net.closed_markets, the closed list's own walk; a list ends on yesterday, today's closes are never
               counted), past the closed list's word rules (upsets.word_rules) with one winner and something that
               happened (upsets.nothing_happened), not on the main page, one per event, with --min to --max
               dollars traded (small, so add_market builds one in seconds; --min is the closed list's own floor,
               $5,000, by default, so a daily run in the stack counts the same markets again and keeps the picks,
               their checks being saved); --picks of them, at most 3 a list, each made with upsets.pick from a
               canned check (the model's verdict is the only stand-in; the headlines are Google News's, as the
               check reads them), each on the list of its own close day, a window list (window_days,
               window_from: upsets.WINDOW_DAYS days ending on the list's day) as the daily run makes them. Each
               check is also saved in the workspace's store
               (store.save_closed_check, as the check does), final (a daily run in the stack never checks it
               again), so the state the stack saves holds what a real one holds (a pull refuses an empty state).
               --crowd N: one list as an older count published it, with N picks closing in its own window
               (upsets.list_window), on the newest day whose window has N of them and lies in the --days walked,
               before yesterday when another has enough (the daily run makes yesterday's list again; an older
               list keeps them until upsets.make_doc cuts it to 3). --unlikely: one more market closing in
               yesterday's window, a candidate of it (one over --max when there is one), gets a final "not a
               case" check, saved in the store only (on no list); the weak picks take yesterday's window first,
               two at most so its list has room for the unlikely market, then the older days; a --crowd list is
               one before that window; and each day from the oldest list to yesterday has a list (an empty one
               where no pick closed), so the daily run makes only yesterday's again, which a list padded with
               unlikely cases would show the unlikely market on
  open.json    --cards open Polymarket events the shared vocabulary files under a kind (kinds.file_event), each
               an "Open now" card with Polymarket's own question (tidied as the open list tidies it,
               opennow.clean_question) and its Google News headlines; with --open-days-ago N, on the list of N
               days ago, also saved in the store (store.save_open_day), as an earlier daily run left it.
               --named: each card's event is also filed in the store with a person's names
               (store.save_filing, source "person", the card's story), so a daily run has step readings and
               "already out" checks to ask: every slot of its kind gets the same short name, the title's longest
               run of capitalised words (short_name). A card is kept only when the names fit its kind's sentences
               (kinds.names_for, kinds.card_text), one of its headlines of the last 7 days names them as the run
               matches headlines (kinds.names_subject on kinds.match_names; that headline is the card's) and the
               run would read it: its event is one story of the run's pool, keyed as the card is, so a named story
               on the last list is shortlisted (person_filing)

Writes both into --out (the workspace's web/public/data) and prints one JSON line last: {"picks": [...],
"cards": [...], "unlikely": {...} or null, "window_days": the closed list's upsets.WINDOW_DAYS, for the scenarios}.
Gemini is never called (the cards and verdicts are canned); E2E_STUB=1 stubs it anyway.

    python3 tests/end-to-end/seed.py --root WORKSPACE --out WORKSPACE/web/public/data [--picks 3] [--cards 2]
                                     [--open-days-ago 1] [--named]
"""
import argparse
import json
import os
import sys
import time
from collections import defaultdict


# ── --named: a person's names for a card's event ─────────────────────────────
# (the workspace's watchlist package, imported once main() has put it first on the path)

def short_name(title):
    """The name --named gives every slot of a card's kind: the title's longest run of capitalised words (the first
    of the longest), else its first three words. Question words, dates and blanks are left out first, as
    opennow.title_query leaves them for a search, so "Will" opening a title is never part of a name."""
    from watchlist import opennow
    words = opennow.title_query(title).split()
    runs, run = [], []
    for w in words + [""]:
        if w[:1].isupper():
            run.append(w)
        elif run:
            runs.append(run)
            run = []
    return " ".join(max(runs, key=len) if runs else words[:3])


def person_filing(event, kind, now):
    """A person's filing of an open Gamma event for --named ({"event", "kind", "names", "text_sha1", "match"}), or
    None when the daily run would not read its story. It reads it when the kind is one that can take a place
    (opennow.insider_kind), when the event is one story of the run's pool (opennow.walk_pool, not split by outcome:
    the filing is the whole event's; no merge of a person's), keyed as the card is, so on the last list it is
    shortlisted; and when the names (every slot of the kind short_name) fit the kind's sentences. match: the names
    as the run checks a headline against them (kinds.match_names)."""
    from watchlist import kinds, opennow
    if str(event.get("id")) in kinds.STORY_MERGES or not opennow.insider_kind(kind):
        return None
    pool, _, _ = opennow.walk_pool([event], now, {})
    if not pool:
        return None
    ev = pool[0]
    parts = opennow.split_event(ev)
    if len(parts) != 1 or parts[0] is not ev or opennow.story_key(ev["title"]) != opennow.story_key(event.get("title")):
        return None
    run_filing = kinds.file_event(ev["title"], ev["markets"][0]["question"])     # as the run's pool files it
    if run_filing is None or run_filing.how == "excluded":
        return None
    name = short_name(event.get("title"))
    if not name:
        return None
    names = {slot: name for slot in kinds.KINDS[kind].slots}
    try:
        kinds.names_for(kind, names)
        kinds.card_text(kind, names)
    except (ValueError, KeyError, IndexError):
        return None
    return {"event": ev["id"], "kind": kind, "names": names, "text_sha1": opennow.text_sha1(ev),
            "match": kinds.match_names(kind, names, opennow.story_text({"events": [ev]}))}


def names_it(headline, match, now):
    """A seeded headline the run would read for a --named story: of the last 7 days (kinds.NEWS_DAYS), no odds
    headline, naming the story's subject (kinds.names_subject on match, as opennow.on_topic checks it)."""
    from watchlist import kinds
    ts = kinds.effective_ts(headline.get("published"))
    return ts is not None and now - kinds.NEWS_DAYS * 86400 <= ts <= now and \
        not kinds.is_odds(headline.get("title") or "", headline.get("source") or "") and \
        kinds.names_subject(headline.get("title") or "", match)


def main(argv=None):
    ap = argparse.ArgumentParser(description="The harness's seed lists, from live Polymarket and Google News data.")
    ap.add_argument("--root", required=True, help="the workspace whose watchlist package is used")
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--picks", type=int, default=3)
    ap.add_argument("--cards", type=int, default=2)
    ap.add_argument("--min", type=float, default=None, help="least dollars traded for a pick (default: the closed "
                                                             "list's own floor, upsets.MIN_VOLUME)")
    ap.add_argument("--max", type=float, default=60_000, help="most dollars traded for a pick (a quick add)")
    ap.add_argument("--big", type=int, default=0, help="more picks of $150,000 to $800,000 traded (an add that "
                                                        "takes a while: whale batches)")
    ap.add_argument("--crowd", type=int, default=0, help="that many picks on one list, closing in its own window "
                                                          "and all published (a list an older count published "
                                                          "with more than 3)")
    ap.add_argument("--unlikely", action="store_true", help="one more market of yesterday's window with a final "
                                                             "\"not a case\" check, on no list (and room for it "
                                                             "there); the picks take that window first, two at most")
    ap.add_argument("--open-days-ago", type=int, default=0, help="the Open now list that many days ago, also saved "
                                                                  "in the store, as an earlier daily run left it "
                                                                  "(default 0: today's, in open.json only)")
    ap.add_argument("--named", action="store_true", help="each open card's event filed with a person's names (every "
                                                          "slot of its kind the same short name from its title), so "
                                                          "a daily run has step readings to ask; only cards whose "
                                                          "names fit, are named by a headline of the last 7 days "
                                                          "and would be read by the run are kept")
    ap.add_argument("--no-news", action="store_true", help="no Google News headlines")
    args = ap.parse_args(argv)
    if args.open_days_ago < 0:
        ap.error("--open-days-ago must be 0 or more")

    sys.path.insert(0, args.root)
    os.chdir(args.root)
    from watchlist import filters, judge, kinds, net, news, opennow, store, upsets
    from watchlist.common import DAY, day_shift, days_from, local_bounds, local_day, local_iso, now_epoch, to_epoch

    net.install()
    if args.min is None:
        args.min = upsets.MIN_VOLUME
    now = now_epoch()
    today = local_day(now)
    with open(os.path.join(args.root, "markets.json"), encoding="utf-8") as f:
        on_main = {str(m.get("slug") or "").split("#")[0].split("/")[-1] for m in json.load(f)}

    def headlines(query, before=None):
        if args.no_news:
            return []
        try:
            got = news.search(query, after=(before or now) - 21 * DAY, before=(before or now) + 2 * DAY, limit=8)
        except news.NewsError:
            return []
        return [{"title": h.get("title"), "source": h.get("source") or "", "published": h.get("published"),
                 "url": h.get("url") or ""} for h in got if h.get("title") and h.get("url")]

    # ── closed picks ──
    t0 = time.time()
    # the --days complete Toronto days before today: a list ends on yesterday, today's closes are never counted
    closed = net.closed_markets(local_bounds(day_shift(today, -args.days))[0], local_bounds(today)[0],
                                min_volume=args.min)
    seen_events, fit = set(), []
    for m in closed:
        win = filters.winning_outcome(m)
        vol = filters.volume(m)
        ev = filters.event_of(m)
        if not win or vol > max(args.max, 800_000 if args.big else 0) or not m.get("slug") or m.get("slug") in on_main:
            continue
        if not upsets.word_rules([m], None)[0]:            # the closed list's own word rules
            continue
        if upsets.nothing_happened(m.get("question"), win[1], m):
            continue
        key = str(ev.get("id") or m.get("id"))
        if key in seen_events:
            continue
        seen_events.add(key)
        fit.append(m)
    fit.sort(key=lambda m: filters.volume(m))
    day_of = lambda m: local_day(to_epoch(m.get("closedTime")))

    def take(pool, n, per_day=upsets.PER_DAY, taken=()):
        """n markets of pool, at most per_day on one day (a list shows 3 at most)."""
        out, count = [], defaultdict(int)
        for m in taken:
            count[day_of(m)] += 1
        for m in pool:
            if len(out) >= n:
                break
            if count[day_of(m)] < per_day and m not in taken:
                out.append(m)
                count[day_of(m)] += 1
        return out

    small = [m for m in fit if filters.volume(m) <= args.max]
    yesterday = day_shift(today, -1)
    window = upsets.window_from(yesterday)                  # yesterday's list's first day: the daily run makes it again
    event_key = lambda m: str(filters.event_of(m).get("id") or m.get("id"))     # noqa: E731
    odd = None
    if args.unlikely:
        # a candidate of yesterday's window (one market an event, as the run counts it, no label: the stand-in
        # answers none), closed long enough before the run to be read, chosen before the picks and kept from them:
        # one over --max when there is one, so the window keeps its small markets for the weak picks
        scan = upsets.scan_days(closed, None, upsets.window_of(yesterday))
        read_by = now - (upsets.CHECK_AFTER_HOURS + 1) * 3600
        cands = [m for m, _, _ in upsets.window_candidates(scan, yesterday, {}, None)[0]
                 if m.get("slug") not in on_main and to_epoch(m.get("closedTime")) <= read_by]
        ids = {m["conditionId"] for m in small}
        odd = next((m for m in cands if m["conditionId"] not in ids), cands[0] if cands else None)
        if odd is None:                             # the scenario that needs it says so ("unlikely": null)
            print("no market of yesterday's window for the unlikely check", file=sys.stderr)
        else:
            small = [m for m in small if event_key(m) != event_key(odd)]
    crowd, crowd_day = [], None
    if args.crowd:
        # one list holds the crowd, picks from anywhere in its own window (upsets.list_window), all of it walked: the
        # newest list day whose window holds --crowd of them; with --unlikely one before yesterday's window, so the
        # daily run never makes it again, else any but yesterday's when another has enough
        def in_window(day):
            return [m for m in small if upsets.window_from(day) <= day_of(m) <= day]
        last = day_shift(window, -1) if args.unlikely else yesterday
        full = [d for d in days_from(day_shift(today, upsets.WINDOW_DAYS - 1 - args.days), last)
                if len(in_window(d)) >= args.crowd]
        crowd_day = max(full, key=lambda d: (d != yesterday, d), default=None)
        if crowd_day is None:
            print(f"no list day of the last {args.days} day(s) has {args.crowd} market(s) in its window for the "
                  f"crowded list" + (" before yesterday's" if args.unlikely else ""), file=sys.stderr)
            return 2
        crowd = in_window(crowd_day)[:args.crowd]
    if args.unlikely:
        # yesterday's window first (its list is the one the daily run makes again: two weak picks at most there, so it
        # has room for the unlikely market), then the older days'
        mine = take([m for m in small if day_of(m) >= window], min(2, args.picks), taken=crowd)
        chosen = crowd + mine + take([m for m in small if day_of(m) < window], args.picks - len(mine),
                                     taken=crowd + mine)
    else:
        chosen = crowd + take(small, args.picks, taken=crowd)
    crowd_ids = {m["conditionId"] for m in crowd}
    big = take([m for m in fit if 150_000 <= filters.volume(m) <= 800_000 and m is not odd], args.big, taken=chosen)
    chosen += big
    if not chosen:
        print(f"no closed market between ${args.min:,.0f} and ${args.max:,.0f} in the last {args.days} day(s)",
              file=sys.stderr)
        return 2
    by_day = defaultdict(list)
    for m in chosen:
        win = filters.winning_outcome(m)[1]
        closed_at = to_epoch(m.get("closedTime"))
        heads = headlines(m.get("question"), closed_at)
        check = {
            "verdict": "weak",
            "what_happened": f"{m.get('question')} It resolved {win}.",
            "public_at": None,
            "tries": 1 + judge.RECHECKS,          # final: a daily run in the stack never checks it again
            "surprise": "somewhat",
            "who_knew_first": "the people deciding it",
            "public_signals": "unknown",
            "reason": "A small group decided the outcome, and the news does not show when it became public.",
            "headlines": heads,
        }
        store.save_closed_check(store.default_conn(), m["conditionId"], judge.PROMPT_VERSION, check)
        by_day[crowd_day if m["conditionId"] in crowd_ids else local_day(closed_at)].append(upsets.pick(m, None, [], check))
    days = {}
    for day, picks in by_day.items():
        days[day] = {"day": day, "window_days": upsets.WINDOW_DAYS, "window_from": upsets.window_from(day),
                     "closed_markets": len(closed), "candidates": len(fit), "checked": len(picks),
                     "verdicts": {"weak": len(picks)}, "dropped": {}, "picks": picks, "counted_at": local_iso(now)}
    unlikely = None
    if args.unlikely:
        # each day from the oldest list to yesterday has one (empty where no pick closed), so the run makes only
        # yesterday's again (upsets.list_days) and reads one window
        for day in days_from(min(days), yesterday) if days else []:
            days.setdefault(day, {"day": day, "window_days": upsets.WINDOW_DAYS, "window_from": upsets.window_from(day),
                                  "closed_markets": len(closed), "candidates": len(fit), "checked": 0, "verdicts": {},
                                  "dropped": {}, "picks": [], "counted_at": local_iso(now)})
    if odd is not None:                             # the candidate of yesterday's window chosen before the picks
        m = odd
        store.save_closed_check(store.default_conn(), m["conditionId"], judge.PROMPT_VERSION, {
            "verdict": "not a case", "what_happened": f"{m.get('question')} It resolved "
                                                      f"{filters.winning_outcome(m)[1]}.",
            "public_at": None, "tries": 1 + judge.RECHECKS, "surprise": "no", "who_knew_first": "nobody",
            "public_signals": "clear", "reason": "The answer built up in public.", "headlines": []})
        unlikely = {"condition_id": m["conditionId"], "slug": m.get("slug"), "question": m.get("question"),
                    "day": day_of(m)}
    os.makedirs(args.out, exist_ok=True)
    doc = upsets.make_doc(days, now)
    if args.crowd:                               # the crowded day as an older count published it: every pick
        for d in doc["days"]:
            d["picks"] = days[d["day"]]["picks"]
    upsets._write(doc, os.path.join(args.out, "closed.json"))

    # ── open cards ──
    open_day, run_at = day_shift(today, -args.open_days_ago), local_iso(now - args.open_days_ago * DAY)
    cards = []
    filings, idents = [], set()                     # --named: (card, person's filing), one story per names
    if args.cards:
        events = net.walk_open_events(min_volume=250_000)
        events.sort(key=lambda e: -float(e.get("volume24hr") or 0))
        for e in events:
            if len(cards) >= args.cards:
                break
            open_ms = [m for m in e.get("markets") or [] if not m.get("closed") and m.get("question")]
            if not open_ms:
                continue
            m = sorted(open_ms, key=lambda x: x.get("endDate") or "")[0]
            filing = kinds.file_event(e.get("title"), m.get("question"))
            if filing is None or filing.place != "any_day" or kinds.open_exclusion(e.get("title"), m.get("question")):
                continue
            kind = kinds.KINDS[filing.kind]
            person = person_filing(e, filing.kind, now) if args.named else None
            if args.named and (person is None or opennow.names_identity(filing.kind, person["names"]) in idents):
                continue                                # checked before its news search: none is made for it
            heads = headlines(e.get("title"))
            if not heads:
                continue
            if person is not None:                      # the card's headline is one the run would read for it
                first = next((i for i, h in enumerate(heads) if names_it(h, person["match"], now)), None)
                if first is None:
                    continue
                heads = [heads[first]] + heads[:first] + heads[first + 1:]
                idents.add(opennow.names_identity(filing.kind, person["names"]))
            heads = [dict(h, step=i == 0, on_card=i == 0) for i, h in enumerate(heads)]
            until = (m.get("endDate") or "")[:10] or None
            question = opennow.clean_question(m.get("question"), until)
            cards.append({
                "id": opennow.story_key(e.get("title")),
                "label": "new",
                "listed_since": open_day,
                "place": "new step",
                "kind": filing.kind,
                "group": filing.group,
                "question": question,
                "timing": {"kind": "any_day", "until": until, "reveal": None, "reveal_note": None},
                "headline": heads[0],
                "who_knows": "If it happens, the few people deciding it will know before the public does.",
                "why_watched": kind.why,
                "other_side": None,
                "polymarket": {"question": question, "other_dates": [],
                               "url": f"https://polymarket.com/event/{e.get('slug')}"},
                "headlines": heads,
                "checked_at": run_at,
                "event_ids": [str(e.get("id"))],
                "slugs": [s for s in (e.get("slug"), m.get("slug")) if s],
            })
            if person is not None:
                filings.append((cards[-1], person))
    # that day's list in the store too, as its run saved it ("entered", the day a card entered with a new step, is
    # kept in the store only, not in open.json)
    if args.open_days_ago and cards:
        store.save_open_day(store.default_conn(), open_day, "updated", run_at,
                            [dict(c, entered=open_day) for c in cards], version=opennow.PROMPT_VERSION,
                            info={"new_today": len(cards), "held_back": 0})
    # --named: each card's event filed with a person's names under the card's story, as a person files one
    for c, p in filings:
        store.save_filing(store.default_conn(), p["event"], p["kind"], p["names"], "person", story=c["id"],
                          version=opennow.NAMES_VERSION, text_sha1=p["text_sha1"])
    named = {c["id"]: p["names"] for c, p in filings}
    doc = {
        "generated_at": local_iso(now),
        "rules": {"min_volume": kinds.MIN_VOLUME, "per_day": kinds.PER_DAY, "at_least": kinds.AT_LEAST,
                  "live_days": kinds.LIVE_DAYS, "fresh_days": kinds.FRESH_DAYS,
                  "dated_days": kinds.DATED_DAYS, "held_back_days": kinds.HELD_BACK_DAYS,
                  "prompt_version": f"{opennow.PROMPT_VERSION} / {opennow.OUT_VERSION}",
                  "model": f"{kinds.STEP_MODEL} / {kinds.OPEN_MODEL}"},
        "days": [{"day": open_day, "status": "updated",
                  "run_at": run_at, "cards": cards, "new_today": len(cards), "held_back": 0}]
        if cards else [],
    }
    with open(os.path.join(args.out, "open.json"), "w") as f:
        json.dump(doc, f, separators=(",", ":"))

    big_ids = {m["conditionId"] for m in big}
    picks = [{"condition_id": p["condition_id"], "slug": p["slug"], "question": p["question"], "winner": p["winner"],
              "day": d["day"], "volume": round(filters.volume(next(m for m in chosen
                                                                  if m["conditionId"] == p["condition_id"]))),
              "big": p["condition_id"] in big_ids, "crowd": p["condition_id"] in crowd_ids}
             for d in days.values() for p in d["picks"]]
    picks.sort(key=lambda p: (p["big"], p["volume"]))
    filed = " filed with a person's names" if args.named else ""
    print(f"seed: {len(picks)} closed pick(s), {len(cards)} open card(s){filed} in {time.time() - t0:.0f} s",
          file=sys.stderr)
    out = [{"story": c["id"], "question": c["question"]} for c in cards]
    for c in out:                                   # --named: the short name every slot of the card's kind got
        if c["story"] in named:
            c["names"] = next(iter(named[c["story"]].values()))
    print(json.dumps({"picks": picks, "cards": out, "unlikely": unlikely, "window_days": upsets.WINDOW_DAYS}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
