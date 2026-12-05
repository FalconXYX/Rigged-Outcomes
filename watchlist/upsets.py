"""
The closed list: closed markets worth a person's look as a possible insider
case (someone knew the answer before the public and bet on it). A light
first filter, by the user's design (2026-11-12): market text, how it
resolved and the news, no prices, trades or wallets. The trade data is the
next stage, for the markets people add to the main page (add_market).

Each list is the best 3 checked markets that closed on its own Toronto day
(America/Toronto, like every day the backend keeps; WINDOW_DAYS is 1): the
04:00 run on day R makes the list for R-1 from the markets that closed on
R-1, so from the moment it publishes (about 04:05, later when the model is
busy) to midnight the page's newest list holds the last day's closes (the
user, 2026-11-30: "three that have finished in the last 24 hours"; the 7-day
windows of 2026-11-26 showed week-old markets). From midnight until that
publish the newest list is still R-2's: R-1's cannot be made before R-1 is
over and its last markets are CHECK_AFTER_HOURS closed. A list is never
padded: a day with fewer good cases shows fewer. Today's closes are never
counted.

1. The pool, by fixed text rules (no model): closedTime on the list's day,
   volumeNum >= $5k, one winner. Left out, because nobody knows them early or
   the answer builds up in public: games, price markets and weather
   (filters.exclusion; a jury's award, the MVP or the Ballon d'Or, is kept
   although it carries a sports tag, and so is a decision about a team or a
   person: a punishment, a sanction, a ban or a suspension, a coach or
   manager fired or hired, a player traded, transferred, signed or joining
   another club, sports_decision; either still goes through the price and
   weather rules, past_the_game); the shared closed rules
   (kinds.closed_exclusion: elections, embargoed releases, public counts,
   among them approval ratings, review and benchmark scores and a streamer
   playing a game through, mention markets, nature); the open pool's
   left-out reasons (live votes, ground taken in a war, jokes and speeches,
   public counts and rankings, prices and valuations, nature and disease,
   games but a jury's award or such a decision); and the closed list's own: pageants and shows
   judged or voted on live, front-line captures, polls, currency pairs and
   odds, and live trivia (a handshake, a hug, who joins a trip). A market
   that was ever on an "Open now" card skips these word
   rules, but for weather and the embargo. Then the AI type label: games,
   prices, weather, elections and official statistics or counts are left
   out. Each Polymarket event is checked once a close day, its markets of
   the LOOK_BACK_DAYS before the list's day taken with the day's own
   (window_candidates): on each day, the shortest-dated market whose answer
   means it happened, with the event's markets that did not happen folded
   under it whatever their day (a losing actor's market of a Bond event,
   settled after midnight; GTA VI radio songs that missed the list, settled
   days after the ones that made it), on the list of the winner's day; else
   one that settled more than a day before its own end date and before the
   day its question names (something settled the event early: "no new
   NVIDIA CEO by 2028" resolved Yes the day Huang was reinstated; an end date
   after "by November 15" is only time to resolve it); else the event is
   "nothing happened" and left out whole, open card or not. Only the list's
   own day's markets are candidates and counted on it.
   Markets of one close day settled by the same news (sharing a name such as
   "Gemini Carbon") count once, under the one with the most money traded.
2. The check (watchlist.judge), once a market is CHECK_AFTER_HOURS past its
   close, so the 04:00 run checks every market of the day before (the last
   closed 4 hours earlier, 3 on the night the clocks go forward; of Nov 16-28's
   checks, 20 of 22 timed first reports were out before the close and the
   other 2 within 3 hours of it): two Google News searches, and Gemini says
   what happened, when it became public, who could have known first and a
   verdict: potential case, weak, or not a case. A check that found no report
   is made once more on the next run, which makes its list again (list_days).
   A market whose answer was public more
   than three days before it closed, whatever its end date, is old news and
   left out (judge.settled_late, in code), unless it was sent to the main
   page or is watched.
3. The list: at most 3, never padded. First a market sent to the main page,
   then a watched one, whatever their verdicts; then potential cases and
   weak ones, by the bigger surprise (an unknown one last), the fewer public
   signs, who holds the answer (the shared vocabulary's group: a few people,
   a formal process, nobody), then the newest close. One card a story: markets that share
   a Polymarket event, a name that is not a common one ("Huang", "Astra",
   "Bilytske") or the open list's story or decider keys (a bare role, "the
   board", counts by the story's subject; the President and the US join no
   two stories, as no common name does). A pick whose
   market was ever on an "Open now" card carries the first day it was
   (on_open_list_from) and that card's "who would know first" sentence; with
   --watched, a pick whose card is on the site's watchlist is marked
   ("watched": true).
4. What a count keeps of an earlier version of a list: a pick whose market is
   still a candidate this count could not check (the model or the news did
   not answer, the time ran out) stays in the list of its close day, as it
   was, and so does one whose card is on the site's watchlist; a market sent
   to the main page keeps its place first in the list of its close day. A
   pick whose market the rules now leave out is not kept, and a pick is never
   carried into the list of another day.

The daily run (watchlist.steps) makes the lists in steps and publishes them
to the site's data (site:closed.json); the CLI writes closed.json locally.
Both keep the last KEEP_DAYS lists, all made under these rules: a list from
before windows, or of another window's length (the 7-day lists), is not kept.
A run also makes again, within the last CATCH_UP_DAYS: a list with markets
still to check (to_check: one not checked, one closed under CHECK_AFTER_HOURS
before the count, a check that found no report and is searched once more), a
day no run made since the oldest kept list, a day whose list was made under
other rules, and a list that counted fewer closed markets on a day it holds than
a later run's walk found there (grown: each list records how many markets closed
on each day its count read, its own, closed_by_day, and the ones before them,
look_back), so a market one walk missed is not lost with that run. The checks
already made are cached, so only the markets not checked yet cost requests. So
no market of a day is lost: a
market that closed at 23:00 is checked by the 04:00 run 5 hours later and
shows on that day's list, the page's newest from that run on; when its check
found no report, the next 04:00 run searches it once more and makes that
day's list again. Each list says when it was counted (counted_at).

When Polymarket does not answer, the walk is asked again for about 7.5
minutes (net.patiently); then the run stops and closed.json stays as it was.
What went wrong is recorded for the run's report (watchlist.problems).

    python3 -m watchlist.upsets [--days 7 | --since 2026-10-30] [--out PATH] [--watched work.json]
"""
import argparse
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from backend.contract import LISTS
from watchlist import ai, filters, judge, kinds, net, news, problems, store
from watchlist.common import (DAY, day_shift, days_from, iso, local_bounds, local_day, local_iso, log, now_epoch,
                              to_epoch)
# The word rules both lists share live in watchlist.kinds (one vocabulary for the closed and the open
# list, 2026-11-13): the embargo, public counts, mention markets, nature, the election keyword,
# "continues through". candidates() applies them through kinds.closed_exclusion; the old names stay
# importable from here, unchanged.
from watchlist.kinds import CONTINUES, ELECTION, MENTION, NATURE, NEGATED, PUBLIC_COUNT, happened_side  # noqa: F401

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(REPO, "web", "public", "data", "closed.json")

MIN_VOLUME = 5_000        # $5k adds about half a clearly good case a day over $10k; $1k only borderline ones
PER_DAY = LISTS["closed_per_day"]          # 3 a list, never more
AT_LEAST = LISTS["closed_at_least"]        # ... and the page says so when fewer qualify (never padded)
WINDOW_DAYS = 1           # a list covers its own Toronto day: the markets that closed on it
LOOK_BACK_DAYS = 6        # ... and its count reads the 6 days before it, for the events whose markets closed on them
KEEP_DAYS = 14            # lists kept
CATCH_UP_DAYS = 7         # a list of the last week with markets still to check, or never made, is made again
CHECK_AFTER_HOURS = 3     # a market is checked once it is this long past its close: the 04:00 run checks all of yesterday
TYPE_REASONS = {"game_sport": "game or sport", "price_level": "price market", "weather": "weather",
                "election_vote": "election or vote", "data_release": "official statistic, count or ranking"}
NOTHING = "nothing happened"
SAME_EVENT = "another market of the same event"
WAITING = f"closed under {CHECK_AFTER_HOURS} hours before the count (checked at the next one)"
UNCHECKED = "could not be checked"
OLD_NEWS = "settled late: its answer was old news"
# A deadline bound to an event that ends before Polymarket's end date ("at APEC", "during the summit", "by the end
# of the trip"): such a market settles once the event is over, which is not early (settled_early).
_MONTH = (r"(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|"
          r"nov(ember)?|dec(ember)?)")
_EVENT = (r"(apec|g7|g20|summit|meeting|visit|trip|tour|talks|ceremony|parade|rally|debate|conference|convention|"
          r"address|state of the union|inauguration|wedding|funeral|coronation|hearing|game|match|show|concert|"
          r"festival|olympics|world cup|super bowl|premiere|keynote|general assembly|unga|davos|session)")
EVENT_DEADLINE = re.compile(r"\bby\s+(the\s+)?end\s+of\s+(the\s+|his\s+|her\s+|their\s+|its\s+)?([\w'’-]+\s+){0,3}?"
                            + _EVENT + r"\b|\b(at|during)\s+(the\s+|his\s+|her\s+|their\s+)?([\w'’-]+\s+){0,3}?" + _EVENT
                            + r"\b", re.I)
# The day a question's deadline names ("by November 15", "on October 4", "before Dec 1, 2026"): a market that closed
# on or after it ended on its deadline, whatever later end date Polymarket gave it for resolving (settled_early)
_MONTH_NUM = {m: i for i, names in enumerate(
    (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",), ("jun", "june"),
     ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
     ("dec", "december")), 1) for m in names}
NAMED_DATE = re.compile(r"\b(by|before|on)\s+(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) +
                        r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s*(20\d\d)\b)?", re.I)
# Names that mark two of a day's markets as the same news (Gemini Carbon, Susie Wiles), not these.
_NAME = re.compile(r"\b([A-Z][\w.+-]*(?:\s+[A-Z0-9][\w.+-]*)+)")
COMMON_NAMES = frozenset({"donald trump", "white house", "united states", "us x", "x iran", "will the", "will donald"})

# ── the closed list's own word rules (the user's view of what gets insider-traded, 2026-11-26) ──
# Approval ratings, review scores, benchmark and leaderboard scores and a streamer playing a game through are
# the shared kinds.PUBLIC_COUNT's (kinds.closed_exclusion); live public votes (Dancing With the Stars,
# Eurovision) are kinds.LIVE_VOTE's (OPEN_LEFT_OUT). These are the closed list's alone:
# Pageants and shows judged or voted on live: decided while viewers watch. A jury's vote cast before the show is
# not one (kinds.JURY; the dated place's jury_prize).
LIVE_SHOW = re.compile(r"\bmiss (universe|world|usa|america|earth|international|supranational|grand international|"
                       r"teen usa)\b|\bmr\.? (universe|world|olympia)\b|\bpageants?\b|\bgot talent\b|\bx factor\b|"
                       r"\bmasked singer\b|\bbig brother\b|\bstrictly come dancing\b|\bso you think you can dance\b|"
                       r"\bsanremo\b|\bmelodifestivalen\b|\beating contest\b|\bspelling bee\b", re.I)
# Ground taken in a war: who holds a town is mapped in public and builds up over days (the Bilytske kind; the
# open list's "builds up in public" has Russia's). A person or a ship taken is not ground.
FRONT_LINE = re.compile(r"\b(russia|russian forces|ukraine|ukrainian forces|rsf|m23|houthis|hamas|hezbollah|taliban|"
                        r"jnim|al-shabaab|rebels|insurgents|junta)\b.{0,20}?\b(capture|captures|recapture|recaptures|"
                        r"retake|retakes|liberate|liberates|take control of|takes control of|fully control)\b"
                        r"(?!.{0,25}\b(soldiers?|hostages?|leader|commander|president|people|civilians?|journalists?|"
                        r"ships?|vessels?|tankers?)\b)|\bcapture all of\b|\bfull control of\b|"
                        r"\bwhich (cities|towns|villages|regions|oblasts) will\b|\bfront ?lines?\b", re.I)
# A poll or a polling gap ("Will Keisha Lance Bottoms run 3 to 6 points behind Jon Ossoff?"): built up in public.
POLL = re.compile(r"\bpoints? (behind|ahead)\b|\b(polls?|polling)\b|\bpolling average\b", re.I)
# A market about a price that names no dollar sum (filters.exclusion has those): a currency pair, a market's own
# odds ("Democratic 2028 presidential odds 66-68% on November 20?").
ODDS_OR_RATE = re.compile(r"\bodds\b|\bimplied (probability|chance)\b|\bexchange rates?\b|"
                          r"\b(usd|eur|gbp|jpy|cny|brl|krw|inr|cad|aud|chf|mxn|try|rub|zar)\s?/\s?"
                          r"(usd|eur|gbp|jpy|cny|brl|krw|inr|cad|aud|chf|mxn|try|rub|zar)\b", re.I)
CLOSED_ONLY = (
    ("a pageant or a show judged or voted on live", LIVE_SHOW),
    ("ground taken in a war (it builds up in public)", FRONT_LINE),
    ("a poll (it builds up in public)", POLL),
    ("price or valuation", ODDS_OR_RATE),
)
# Live trivia: something seen on camera or a guest list (a handshake's length, a hug or a kiss, who joins a
# trip), unless it is part of a show planned in advance (the dated place's setlists, kinds.DATED_RULES). Who
# joins is a person joining a leader somewhere or joining the trip itself, never a country or a company joining
# an accord, a bloc or an alliance at a visit or a summit ("Will Saudi Arabia join the Abraham Accords during
# Trump's visit?" is a government's decision); "Hugging Face" is a company, not a hug.
TRIVIA = re.compile(r"\bhandshakes?\b|\bshake hands\b|\bhugs?\b|\bhugging\b(?!\s+face)|\bkiss(es|ing)?\b|"
                    r"\bhold hands\b|\bhigh[- ]fives?\b|\bfist[- ]bumps?\b|\bphoto[- ]?ops?\b|\bbe photographed\b|"
                    r"\bwear(s|ing)? (a|an|the|his|her)\b|\btie colou?r\b|\bcolou?r of (his|her) tie\b|"
                    r"\b(cry|cries|crying|tears up)\b|\bfalls? asleep\b|"
                    r"\b(join|joins|accompan(y|ies))\s+(trump|biden|putin|xi( jinping)?|modi|netanyahu|zelensk[yi]y?|"
                    r"the president|the pope|him|her)\s+(at|in|on|for|during|to)\b|"
                    r"\b(join|joins|accompan(y|ies))\s+(the|his|her|their|[\w.-]+['’]s)\s+([\w'’-]+\s+){0,2}?"
                    r"(trip|visit|delegation|tour|entourage|motorcade|state dinner)\b", re.I)
TRIVIA_REASON = "live trivia (a handshake, a hug, who joins a trip)"
# The open pool's left-out reasons the closed list applies too (kinds.open_exclusion): live votes, ground taken
# in a war, jokes and speeches, public counts and rankings, prices and valuations, nature and disease; and its
# games ("Will Miami Dolphins win the 2026 AFC East"), but for a jury's award (GAME below). Elections have the
# closed list's own rule (kinds.ELECTION), the embargo is kinds.closed_exclusion's.
OPEN_LEFT_OUT = frozenset({why for why, _, _ in kinds.OPEN_EXCLUDE if why not in ("game or sport", "election or vote")}
                          | {"public speech or joke market", "settled by a live public vote"})
GAME = "game or sport"
# A jury's prize in sports or games, voted before it is announced (the Oscars' kind): kept although the market
# carries a sports tag. A game's own MVP is voted while viewers watch: not one.
JURY_AWARD = re.compile(r"\b(mvp|most valuable player|cy young|heisman|ballon d'?or|golden ball|(rookie|coach|manager|"
                        r"defender|defensive player|offensive player|sixth man|most improved player|comeback player|"
                        r"player|goalkeeper|young player) of the year|hart (memorial )?trophy|vezina|norris trophy|"
                        r"calder (memorial )?trophy|gold(en)? gloves?|silver sluggers?|game awards?|game of the year|"
                        r"goty)\b", re.I)
GAME_MVP = re.compile(r"\b(super bowl|world series|finals?|all-star( game)?|bowl game|championship game|game \d+|"
                      r"match)\s+mvp\b|\bmvp\b.{0,15}\b(super bowl|world series|finals?|all-star|bowl game|"
                      r"championship game)\b", re.I)
# A decision a few people take about a team or a person in sports, announced any day: kept although the market
# carries a sports tag (a ruling or a personnel decision is the closed list's kind of case, 2026-11-30;
# "Manchester City punishment announced by November 20?" was left out as a game). A club's, a league's, a governing
# body's or an owner's punishment, sanction, points deduction, ban or suspension ("UEFA ban Chelsea from", "a doping
# ban", "UEFA vote to suspend"); a coach or manager fired, sacked, hired or named ("the Giants fire Brian Daboll",
# "be sacked", "head coaches fired"); a player traded, transferred, signed or joining or leaving a club ("Mbappe
# join Liverpool", an esports "Next Team" market). A verb before a name counts only in lower case before a capital
# ("fire Brian", not "Chicago Fire FC" or "fire 10 threes"). Never a game, a prop, a score, a stat, a standing, a
# fan vote or a season's outcome (SPORTS_PLAY, and a game's own marks: sports_decision).
_WORD = r"[\w.'’-]+\s+"
_COACH = r"(head\s+)?(coach|coaches|manager|managers)\b"
SPORTS_DECISION = re.compile(
    r"\bpunish(ment|ments|ed)?\b|\bsanction(s|ed)?\b|\bpoints?[- ]deduct(ion|ions|ed)\b|"
    r"\bdeduct(s|ed)?\b.{0,20}\bpoints\b|\b(banned|fined|expelled)\b|"
    rf"\bbans?\s+({_WORD}){{0,4}}?(on|for|from)\b|\b(a|an|the|his|her|their|its)\s+({_WORD}){{0,2}}?ban\b|"
    r"\bsuspen(d|ds|ded|sion|sions)\b|\bstripped of\b|"
    rf"\b(fire|fires|fired|sack|sacks|sacked|axed|dismissed|hired|named|appointed|promoted|replaced)\s+(as\s+)?"
    rf"(the\s+)?({_WORD}){{0,3}}?{_COACH}|"
    rf"\bout\s+as\s+(the\s+)?({_WORD}){{0,3}}?{_COACH}|"
    rf"\b(next|new)\s+(permanent\s+)?({_WORD}){{0,3}}?{_COACH}|"
    r"\b(coach|coaches|manager|managers)\b.{0,40}\b(fired|sacked|axed|dismissed|hired|appointed|replaced)\b|"
    r"\bbe\s+(fired|sacked|axed|dismissed)\b|"
    r"(?-i:\b(fire|fires|sack|sacks|hire|hires|appoint|appoints|name|names|join|joins|leave|leaves)\s+[A-Z])|"
    r"\b(traded|transferred)\b|\btrades?\s+(for|away|to)\b|\btransfers?\s+to\b|\bsigns?\s+(with|for)\b|"
    rf"\bwill\s+({_WORD}){{1,4}}?sign\b|\bre-?sign(s|ed)?\b|\bnext\s+(team|club)\b", re.I)
# What makes such words a game's: a result, a score or a stat; play stopped or a draft's picks and bans; a fan's or
# the public's vote (a governing body's vote to suspend is its decision); a standing or a season's outcome
# (relegated, promoted, a finish, the playoffs, qualifying, champions; "promoted to head coach" and a ban from the
# Champions League are decisions)
SPORTS_PLAY = re.compile(
    r"\b(win|wins|won|beat|beats|draw|score[sd]?|goals?|touchdowns?|yards|assists|rebounds|mvp|o/u|over/under|"
    r"spread|handicap)\b|"
    r"\b(match|game|play|race|fight|bout)\s+((be|is|was|get|gets|got)\s+)?(suspended|banned|halted)\b|"
    r"\bsuspend(s|ed|ing)?\s+(the\s+)?(play|match|game|race|fight|bout)\b|"
    r"\b(banned|picked|ban|pick)\s+(in|during)\s+(the\s+)?(game|map|match)\s*\d+\b|\b(most|first)\s+(banned|picked)\b|"
    r"\bpick(ed|s)?\s+(or|and)\s+ban(ned|s)?\b|\bleaves?\s+(the\s+)?(game|match|map|field|court|pitch)\b|"
    r"\b\d+(\.\d+)?\+?\s+(times|sacks|tackles|interceptions|strikeouts|hits|steals|blocks|threes|aces|kills)\b|"
    r"\b(fans?|public|viewers?|audience)['’]?\s+vot(e|es|ed|ing)\b|"
    r"\bvot(e|es|ed|ing)\s+(in\s+)?by\s+(the\s+)?(fans|public|viewers)\b|\ball-?star\s+(vote|voting|ballot)\b|"
    r"\brelegat\w*|\bpromot(ed|ion)\b(?!\s+to\s+([\w.'’-]+\s+){0,2}?(head\s+)?(coach|manager))|"
    r"\bfinish(es|ed|ing)?\s+(the\s+season\s+)?(in\s+)?(the\s+)?(top|bottom|first|second|third|last|above|below|"
    r"ahead|\d+(st|nd|rd|th)?)\b|\bin\s+the\s+top[- ]?\d+\b|\btop[- ]?\d+\s+(finish|spot|place|position)\b|"
    r"\bmake\s+the\s+top[- ]?\d+\b|\b(make|makes|made|reach|reaches|reached|miss|misses|missed)\s+(the\s+)?"
    r"([\w-]+\s+)?play-?offs?\b|\bplay-?off\s+(spot|berth|place|seed)\b|"
    r"\bqualif(y|ies|ied|ying|ication)\b(?!\s+offer)|"
    r"\bstandings?\b|\bleague\s+table\b|\bclinch\w*|\bseeded\b|"
    r"\b(be|are|become|becomes|crowned)\s+(the\s+)?([\w-]+\s+)?champions\b(?!\s+league)|\bundefeated\b|\bunbeaten\b|"
    r"\bperfect\s+season\b", re.I)

# Words that are capitalised without naming one story: question words, months, titles, bodies, and the people,
# countries and bodies so many separate stories name that sharing them says nothing (story_keys).
COMMON_WORDS = frozenset("""
    will would who whom whose which what when where why how is are was were be been being do does did has have had
    can could may might must shall should the a an and or but nor of in on at by to for from with without as before
    after between through until till during over under above below into onto off out up down about against among per
    via vs versus than then this that these those there here it its his her their our your any all each every both
    either neither no not yes none some more most less least other another such same own new next first second third
    last final latest early late top best major big end ends ended get gets got make makes made take takes
    january february march april may june july august september october november december jan feb mar apr jun jul
    aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday spring summer fall autumn winter
    president presidents presidential prime minister ministers chancellor secretary chair chairman chairwoman chief
    ceo cfo cto coo founder director head leader leaders king queen prince princess pope governor mayor senator rep
    representative speaker general admiral commander judge justice justices attorney envoy ambassador spokesperson
    press official officials government administration cabinet congress senate house parliament court supreme federal
    state states national international united nations union republic democratic republican republicans democrats
    democrat party gop department ministry agency office army military navy forces force air central bank reserve fed
    white us u.s usa america american americans uk u.k eu un nato g7 g20 d.c trump donald biden joe kamala harris vance
    jd annual
    model models ai award awards prize prizes album albums song songs single film films movie movies show shows season
    seasons episode episodes series game games day days week weeks month months year years quarter q1 q2 q3 q4
    release releases released launch launches launched announce announces announced announcement deal deals talks
    summit meeting meetings visit visits trip war wars ceasefire peace treaty act bill law laws order orders executive
    strike strikes attack attacks index list number record version edition update phone app browser agent chip chips
    stock stocks shares ipo token tokens coin crypto network company companies city country countries world global
    north south east west middle gulf sea strait island islands region border capital people person man men woman
    women team teams club league cup championship tournament grand prix open race news report reports public live
    official tv radio one two three four five six seven eight nine ten hundred thousand million billion project
    winner winners actor actress picture artist category nominee nominees nomination nominations champion round
    title name named word host hosts performer guest guests ceremony river rivers lake ocean bay mount mountain
    valley park airport station bridge street square palace tower hall center centre flight flights test tests
""".split())
# Countries and regions that host many separate stories ("Trump and Putin meet in China" and "US imposes new
# sanctions on China" are two): such a name marks one story only with the pick's kind, so a week's strikes by
# Iran are one card and a meeting in China and sanctions on China are two (story_keys).
HUB_NAMES = frozenset("""
    china chinese russia russian ukraine ukrainian iran iranian israel israeli gaza lebanon syria yemen iraq saudi
    arabia qatar uae emirates egypt turkey turkish venezuela cuba mexico canada brazil argentina colombia india
    pakistan japan japanese korea korean taiwan philippines vietnam europe european britain british france french
    germany german italy spain poland greenland panama africa asia
""".split())


# ── pure parts (tested offline) ──────────────────────────────────────────────

def happened(market):
    """True when a resolved market's answer means its event happened: Yes, or No on "X continues through" and "will
    there be no X" (kinds.happened_side), or a named answer (a market whose outcomes are not Yes and No)."""
    w = (filters.winning_outcome(market) or (None, ""))[1].strip().lower()
    if w not in ("yes", "no"):
        return bool(w)
    return w == happened_side(market.get("question"))


def deadline_day(question, end_ts):
    """The last day a question's deadline names (NAMED_DATE: "by November 15" and "on November 15" are Nov 15,
    "before November 15" is Nov 14), YYYY-MM-DD: its year as written, else the one that puts it nearest the
    market's end date. None when the question names no day."""
    m = NAMED_DATE.search(str(question or ""))
    if m is None or end_ts is None:
        return None
    end = datetime.fromtimestamp(int(end_ts), timezone.utc)
    month, day = _MONTH_NUM[m.group(2).lower()], int(m.group(3))
    days = []
    for y in ([int(m.group(4))] if m.group(4) else [end.year - 1, end.year, end.year + 1]):
        try:
            days.append(datetime(y, month, day, tzinfo=timezone.utc))
        except ValueError:
            continue
    if not days:
        return None
    d = min(days, key=lambda d: abs((d - end).total_seconds()))
    return (d - timedelta(days=1 if m.group(1).lower() == "before" else 0)).strftime("%Y-%m-%d")


def settled_early(market):
    """True when a market settled more than a day before its own end date: something settled its event early ("no
    new NVIDIA CEO by 2028" resolved Yes the day Huang was reinstated). A question bound to an event ("at APEC",
    "during the summit", "by the end of the trip", EVENT_DEADLINE) settles once the event is over, which is not
    early, whatever Polymarket's end date says; nor is a market that closed on or after the day its question
    names (deadline_day: "Will it snow in Detroit by November 15?" closed Nov 16, its end date Nov 19 only leaves
    time to resolve it)."""
    closed, end = to_epoch(market.get("closedTime")), to_epoch(market.get("endDate"))
    q = str(market.get("question") or "")
    if closed is None or end is None or EVENT_DEADLINE.search(q):
        return False
    named = deadline_day(q, end)
    if named is not None and local_day(closed) >= named:
        return False
    return closed < end - DAY


def ladder_choice(markets):
    """(kept, folded, how): one closed event's markets (of a day, or of a list's whole window), checked once a close
    day. If any resolved the way that means the event happened (happened), keep on each Toronto close day the
    shortest-dated of those (in a date ladder that is the real event; later dates resolved on the same news; an
    event's outcomes that happened on different days are different news) and fold the rest under them
    ("happened"), a market that did not happen with them, whatever its day (the losing actor's market of a James
    Bond event, settled after midnight, under the winner's); otherwise, if any settled more than a day before its
    own end date (settled_early), keep the most traded of those and fold the rest ("early"); otherwise nothing
    happened: none is kept, all are folded ("nothing")."""
    markets = list(markets)
    hit = [m for m in markets if happened(m)]
    if hit:
        days = defaultdict(list)
        for m in hit:
            days[_close_day(m) or ""].append(m)
        kept = [min(ms, key=lambda m: (to_epoch(m.get("endDate")) or 0, -filters.volume(m)))
                for _, ms in sorted(days.items())]
        return kept, [m for m in markets if not any(m is k for k in kept)], "happened"
    early = [m for m in markets if settled_early(m)]
    if early:
        first = max(early, key=filters.volume)
        return [first], [m for m in markets if m is not first], "early"
    return [], markets, "nothing"


def counted_under(kept, folded):
    """[(kept market, the folded markets counted under it)] of ladder_choice: each folded market under the kept one
    of its own close day, else under the first kept, so every closed market is counted once."""
    home = {_close_day(m): m for m in kept}
    under = {id(m): [] for m in kept}
    for f in folded:
        under[id(home.get(_close_day(f), kept[0]))].append(f)
    return [(m, under[id(m)]) for m in kept]


def nothing_happened(question, winner, market=None):
    """True when a market's answer means nothing happened: the "did not happen" side of a Yes or No question (No on
    "will X happen", Yes on "X continues through <date>" or "will there be no X"), with or without deadline
    words ("Will Elon Musk join Trump at APEC in China?" No), unless the market settled more than a day before its
    own end date (settled_early; market: the Gamma market, for its times). A named answer is never nothing."""
    w = str(winner or "").strip().lower()
    if w not in ("yes", "no") or w == happened_side(question):
        return False
    return not (market is not None and settled_early(market))


def names(text):
    """Proper names of two or more words in a question ("Gemini Carbon",
    "Susie Wiles"), lower-cased; the leading "Will" is not part of one."""
    out = set()
    for m in _NAME.finditer(str(text or "")):
        words = m.group(1).split()
        if words[0].lower() == "will":
            words = words[1:]
        for a, b in zip(words, words[1:]):
            pair = f"{a} {b}".lower()
            if pair not in COMMON_NAMES and not re.fullmatch(_MONTH + r" \d+,?", pair, re.I):
                out.add(pair)
    return out


def _close_day(m):
    ts = to_epoch(m.get("closedTime"))
    return local_day(ts) if ts is not None else None


def fold_same_news(markets):
    """Markets in priority order -> (kept, {kept conditionId: [folded
    markets]}). A market is folded into an earlier one of the same day (its
    Toronto close day) when they share a name: one piece of news (Gemini
    Carbon released) can settle several separate events; over a week a name
    ("Jensen Huang") is often two stories."""
    kept, folded = [], {}
    for m in markets:
        mine, day = names(m.get("question")), _close_day(m)
        home = next((k for k in kept if mine & names(k.get("question")) and _close_day(k) == day), None)
        if home is None:
            kept.append(m)
        else:
            folded.setdefault(home["conditionId"], []).append(m)
    return kept, folded


def open_idents(markets):
    """The event ids, event slugs and market slugs of markets, the way the
    open list records its cards (store.open_listed): what the closed list
    matches to find when a market was first on an "Open now" card."""
    out = set()
    for m in markets:
        ev = filters.event_of(m)
        out.update(str(x) for x in (ev.get("id"), ev.get("slug"), m.get("slug")) if x not in (None, ""))
    return sorted(out)


_TOKEN = re.compile(r"[A-Za-z0-9][\w'’.&+-]*")


def _title_case(toks):
    """True for a text written in Title Case ("Oscars 2026: Best Actor Winner"), whose capitals name nothing."""
    words = [t for t in toks if len(t) >= 4 and t[0].isalpha()]
    return len(words) >= 3 and sum(t[0].isupper() for t in words) / len(words) > 0.7


def proper_nouns(text, title=False):
    """The names in a question or title that can mark one story, lower-cased: its capitalised words ("Huang",
    "Astra", "Bilytske", "NVIDIA"; the first word only when it is an acronym, has a capital inside or a name goes
    on after it), a possessive cut, a plural also without its "s" ("Oscars", "Oscar"), the COMMON_WORDS left out.
    title: an event's title, read only when it is not in Title Case."""
    toks = _TOKEN.findall(str(text or ""))
    if title and _title_case(toks):
        return set()
    out = set()
    for i, t in enumerate(toks):
        if not t[0].isupper():
            continue
        if i == 0 and not ((t.isupper() and len(t) > 1) or any(c.isupper() for c in t[1:])
                           or (len(toks) > 1 and toks[1][:1].isupper())):
            continue
        w = re.sub(r"['’]s$", "", t).strip(".'’-+&").lower()
        if len(w) < 3 or w in COMMON_WORDS or w.isdigit():
            continue
        out.add(w)
        if len(w) >= 5 and w.endswith("s") and not w.endswith(("ss", "us", "is", "as", "os")) and \
                w[:-1] not in COMMON_WORDS:
            out.add(w[:-1])
    return out


def name_key(word, kind=None):
    """A name as a story key: "w:<name>", a country's (HUB_NAMES) only with the pick's kind; None for a word that
    marks no story (COMMON_WORDS: question words, titles, bodies, the US and its President, who join nearly every
    market; kinds.GENERIC_NAMES)."""
    w = str(word or "").strip().lower()
    if len(w) < 3 or w in COMMON_WORDS or w in kinds.GENERIC_NAMES:
        return None
    return f"w:{w}|{kind or ''}" if w in HUB_NAMES else f"w:{w}"


def story_keys(p, conn=None, extra=()):
    """The keys that mark a pick's story, for one card a story in a list: its Polymarket event (the event slug in
    its url), the names in its question and its event's title (proper_nouns; a country's, HUB_NAMES, with the
    pick's kind: name_key), the "Open now" card its market was on (its story key), and extra (market_keys: the
    open list's story and decider keys of its events)."""
    keys = set(extra or ())
    url = str(p.get("url") or "")
    ev = url.rstrip("/").rsplit("/", 1)[-1] if "/event/" in url else ""
    if ev:
        keys.add(f"event:{ev}")
    for w in proper_nouns(p.get("question")) | proper_nouns(p.get("event_title"), title=True):
        k = name_key(w, p.get("kind"))
        if k:
            keys.add(k)
    if conn is not None:
        card = store.open_listed_card(conn, pick_idents(p))
        if card and card.get("id"):
            keys.add(f"story:{card['id']}")
    return frozenset(keys)


def _first(p, requested):
    """0 for a pick of a market sent to the main page, 1 for a watched one, 2 for the rest."""
    return 0 if str(p.get("condition_id") or "").lower() in requested else 1 if p.get("watched") else 2


def rank_key(p, requested=frozenset()):
    """A pick's place in its list: sent to the main page, watched, the rest; then the verdict (potential case,
    weak); the bigger surprise (yes, somewhat, no, unknown last); the fewer public signs (none, some, unknown,
    clear) (judge.sort_key); who holds the answer (its kind's group: 1 a few people decide, 2 a formal process, 3
    nobody; unknown counts as 2); then the newest close. The strength of the case comes before its age: newest
    first let a week's weak cases (an expected, signalled outcome) push out the strong ones from earlier in the
    window. A pick from an older vocabulary goes after the rest."""
    try:
        v, s, g = judge.sort_key(p)
    except (KeyError, ValueError):
        v, s, g = len(judge.VERDICTS), len(judge.SURPRISE_RANK), len(judge.SIGNALS_RANK)
    group = p.get("group") if p.get("group") in (1, 2, 3) else kinds.UNFILED_GROUP
    return (_first(p, requested), v, s, g, group, -(to_epoch(p.get("closed")) or 0))


def choose(picks, per_day=PER_DAY, requested=frozenset(), keys=None, conn=None):
    """A list's picks, never more than per_day and never padded: first the picks of markets sent to the main page
    (requested: condition ids, lower case), then watched ones, whatever their verdict; then potential cases and weak
    ones (never "not a case"), in rank_key order; one card a story (story_keys; keys: {condition id: keys} already
    made): a pick that shares a key with one already in the list is left out, a sent or watched one never is."""
    shown, taken = [], set()
    for p in sorted(picks, key=lambda p: rank_key(p, requested)):
        if len(shown) >= per_day:
            break
        first = _first(p, requested) < 2
        if not first and p.get("verdict") not in ("potential case", "weak"):
            continue
        k = (keys or {}).get(str(p.get("condition_id") or "")) or story_keys(p, conn)
        if not first and k & taken:
            continue
        shown.append(p)
        taken |= k
    return shown


def _closed_day(p):
    ts = to_epoch(p.get("closed"))
    return local_day(ts) if ts is not None else None


def kept_picks(before, picks, could_not, requested=frozenset(), window=None, watched=frozenset()):
    """The earlier picks that stay in the running although this count did not make them (before: earlier lists'
    picks, earlier_picks, or a list as it was): one whose market is still a candidate of this window that this
    count could not check (could_not: those candidates' condition ids, each with the ones counted under it) stays
    as it was, and so does one whose card is on the site's watchlist (watched: condition ids); one of a market
    sent to the main page (requested: condition ids, approved or added) stays whatever the count found, as its new
    pick when this count made one (picks: every pick it made), else as it was. Any other pick whose market the
    rules now leave out (a label of game_sport the next day) or that a check went through for is not kept, so it
    never shows on a list that counts its market as dropped. window: (first day, last day): a pick whose market
    closed outside it is never kept (it belongs to other lists). choose() then takes the list's 3 from these and
    the new picks."""
    earlier = (before or {}).get("picks") if isinstance(before, dict) else before
    have = {str(p["condition_id"]).lower() for p in picks}
    out = []
    for p in earlier or []:
        cid = str(p.get("condition_id") or "").lower()
        if not cid or cid in have:
            continue
        if window is not None and not (window[0] <= (_closed_day(p) or "") <= window[1]):
            continue
        if cid in requested or cid in could_not or cid in watched:
            out.append(p)
        have.add(cid)
    return out


def pick_idents(p):
    """The event slug (in its url) and market slug of a published pick, the way the open list records its cards."""
    url = str(p.get("url") or "")
    ev = url.rstrip("/").rsplit("/", 1)[-1] if "/event/" in url else ""
    return [x for x in (ev, p.get("slug")) if x]


# ── the pool ─────────────────────────────────────────────────────────────────

def _jury(t):
    return bool(JURY_AWARD.search(t)) and not GAME_MVP.search(t)


def jury_award(market):
    """True when a market asks about a jury's prize in sports or games (an MVP, the Cy Young, the Heisman, the
    Ballon d'Or, The Game Awards), not a game's own MVP."""
    return _jury(kinds.event_text(filters.event_of(market).get("title"), market.get("question")))


def _sports_decision(t):
    return bool(SPORTS_DECISION.search(t)) and not SPORTS_PLAY.search(t) and \
        not any(p.search(t) for p in filters.GAME_PATTERNS)


def sports_decision(market):
    """True when a market asks about a decision about a team or a person in sports (SPORTS_DECISION: a punishment,
    a sanction, a ban or a suspension; a coach or manager fired or hired; a player traded, transferred, signed or
    joining a club), with no game in its words (SPORTS_PLAY: a result, a stat, a fan vote, a standing or a season's
    outcome; filters.GAME_PATTERNS: " vs ", "O/U", "Spread:") and none of a game's own marks (a gameId, a
    sportsMarketType)."""
    ev = filters.event_of(market)
    if market.get("sportsMarketType") or filters._real_game_id(ev.get("gameId")) or \
            filters._real_game_id(market.get("gameId")):
        return False
    return _sports_decision(kinds.event_text(ev.get("title"), market.get("question")))


def _no_game_marks(obj, drop):
    out = {k: v for k, v in obj.items() if k not in drop}
    if isinstance(obj.get("tags"), list):
        out["tags"] = [t for t in obj["tags"] if not filters.tag_slugs({"tags": [t]}) & filters.GAME_TAGS]
    return out


def past_the_game(market):
    """filters.exclusion's price or weather reason for a market whose game is excused (a jury's award, a decision
    about a team or a person), or None: exclusion stops at the game, so it is read again on the market without a
    game's marks (the sports tags, the event's sport and gameId, a sportsMarketType). "Will Mbappe transfer to Real
    Madrid for above $200m?" is a price market with a sports tag or without one."""
    ev = filters.event_of(market)
    m = _no_game_marks(market, ("gameId", "sportsMarketType", "events"))
    if ev:
        m["events"] = [_no_game_marks(ev, ("sport", "gameId"))]
    ex = filters.exclusion(m)
    return ex if ex and ex[0] != "game" else None


def _dated(t):
    """True when the dated place's word rules or a small body's pick take the text (kinds.DATED_RULES, kinds.PICK)."""
    return bool(kinds.PICK.search(t)) or any(rx.search(t) for _, rx in kinds.DATED_RULES)


def closed_reason(question, title=""):
    """Why the closed list leaves a market out by its words, or None: the shared closed rules
    (kinds.closed_exclusion), the closed list's own (CLOSED_ONLY: pageants and live shows, front lines, polls,
    currency pairs and odds; a jury's vote at a show is not a live one), the open pool's left-out reasons
    (OPEN_LEFT_OUT, kinds.open_exclusion) and its games but a jury's award or a decision about a team or a person
    (SPORTS_DECISION), and live trivia, unless the dated place takes the market (a halftime show's moves are
    planned)."""
    why = kinds.closed_exclusion(question, title)
    if why:
        return why
    t = kinds.event_text(title, question)
    for why, rx in CLOSED_ONLY:
        if rx.search(t) and not (rx is LIVE_SHOW and kinds.JURY.search(t)):
            return why
    why = kinds.open_exclusion(title, question)
    if why in OPEN_LEFT_OUT or (why == GAME and not (_jury(t) or _sports_decision(t))):
        return why
    if TRIVIA.search(t) and not _dated(t):
        return TRIVIA_REASON
    return None


def word_rules(markets, conn):
    """(kept markets, dropped Counter): one day's closed markets through the rules that cost no model request:
    resolved, not a game (a jury's award is not one, nor is a decision about a team or a person: sports_decision), a
    price or weather (past_the_game, for those two), then the word rules (closed_reason; a market that was on an
    "Open now" card is kept unless it is weather or an embargoed release)."""
    dropped = Counter()
    kept = []
    for m in markets:
        win = filters.winning_outcome(m)
        if not win:
            dropped["no single winner"] += 1
            continue
        ex = filters.exclusion(m)
        if ex and ex[0] == "game" and (jury_award(m) or sports_decision(m)):
            ex = past_the_game(m)
        if ex:
            dropped[{"game": "game or sport", "price": "price market", "weather": "weather"}[ex[0]]] += 1
            continue
        why = closed_reason(m.get("question"), filters.event_of(m).get("title"))
        if why and (why in (kinds.EMBARGO_REASON, "weather") or not was_open_listed(conn, [m])):
            dropped[why] += 1
            continue
        kept.append(m)
    return kept, dropped


def ask_labels(kept, conn, budget=None):
    """The AI labels of the kept markets (ai.label_markets: cached ones, the rest asked); {} when the model is
    unavailable."""
    if not kept:
        return {}
    try:
        labels = ai.label_markets(kept, conn=conn, budget=budget)
    except ai.GeminiError as e:
        problems.note(f"the closed list's AI labels were unavailable ({e}); the election keyword check still "
                      f"applied", problems.classify(e))
        return {}
    # label_markets leaves out the markets it could not label (the model busy, or the time spent): they go on to
    # the check unlabelled, and are labelled at the next run
    missing = len({str(m.get("id")) for m in kept} - set(labels))
    if missing:
        problems.note(f"{missing} market(s) of the closed list got no AI label (the model did not answer, or the "
                      f"time ran out); the election keyword check still applied")
    return labels


def cached_labels(kept, conn, today=None):
    """{market id: label} of the kept markets the store has a label for (no request)."""
    out = {}
    for m in kept:
        it = ai._item(m)
        hit = ai._from_cache(conn, it, today)
        if hit:
            out[it["id"]] = hit
    return out


def after_labels(kept, labels, conn, dropped, days=None):
    """(candidates [(market, label, folded markets)], dropped): the kept markets (word_rules) with their AI
    labels: one market an event a close day (ladder_choice; an event where nothing happened is left out whole),
    the excluded types left out (an election or an official statistic or count is checked when it was on an "Open
    now" card, a jury's sports award whatever its label), one per piece of news, the most traded first. days: the
    list's own close days (None: every kept market's); the markets of the other days (window_candidates: the days
    before the list's) only decide an event's ladder: a market of the list's days folded under one of theirs (a
    losing outcome settled after the winner's day) is counted as the same event, and theirs are neither candidates
    nor counted here."""
    def own(m):
        return days is None or _close_day(m) in days
    dropped = Counter(dropped)
    chosen_all = []
    for g in filters.group_by_event(kept):
        chosen, folded, how = ladder_choice(g["markets"])
        if how == "nothing":
            n = sum(1 for m in folded if own(m))
            if n:
                dropped[NOTHING] += n
            continue
        for m, under in counted_under(chosen, folded):
            mine = sum(1 for x in under if own(x))           # the markets under it this list counts
            if not own(m):                                   # another day's: a candidate of that day's list
                if mine:
                    dropped[SAME_EVENT] += mine
                continue
            lab = labels.get(str(m.get("id")))
            t = (lab or {}).get("type")
            listed = was_open_listed(conn, [m] + under)      # an open card's market gets its verdict
            text = kinds.event_text(filters.event_of(m).get("title"), m.get("question"))
            # a dropped market takes the markets folded under it along, under the same reason, so every closed
            # market is counted once
            if (t == "election_vote" and not listed) or (t == "data_release" and not listed
                                                         and not kinds.COMPANY_LIST.search(text)):
                dropped[TYPE_REASONS[t]] += 1 + mine
                continue
            if t in ai.EXCLUDED_TYPES and not (t == "game_sport" and jury_award(m)):
                dropped[TYPE_REASONS[t]] += 1 + mine
                continue
            chosen_all.append((m, lab, under))
            if mine:
                dropped[SAME_EVENT] += mine
    chosen_all.sort(key=lambda x: -filters.volume(x[0]))
    kept_news, news_folded = fold_same_news([m for m, _, _ in chosen_all])
    keep_ids = {m["conditionId"] for m in kept_news}
    out = []
    for m, lab, folded in chosen_all:
        if m["conditionId"] in keep_ids:
            out.append((m, lab, folded + news_folded.get(m["conditionId"], [])))
        else:
            dropped["same news as another market"] += 1
    return out, dropped


def candidates(markets, conn, budget=None, labels=None):
    """(candidates [(market, label, folded markets)], dropped Counter) for
    one day's closed markets: resolved, not excluded, one an event and one
    per piece of news. A market that was on an "Open now" card skips the word
    rules unless it is weather or an embargoed release. budget: the run's time
    (no label request starts once spent). labels: {market id: label} already
    made (none: ask_labels)."""
    kept, dropped = word_rules(markets, conn)
    labels = ask_labels(kept, conn, budget) if labels is None else labels
    return after_labels(kept, labels, conn, dropped)


def was_open_listed(conn, markets):
    """Whether any of these markets was ever on an "Open now" card."""
    return bool(conn is not None and store.open_listed_since(conn, open_idents(markets)))


def vocabulary(market, conn=None, folded=()):
    """The shared vocabulary's words for a closed market (watchlist.kinds):
    {"kind", "group"} from its event's title and its question (None when the
    open list's rules leave such a market out or cannot place it), plus
    "who_knows": the sentence its "Open now" card carried, when it was on
    one (so the two lists say the same thing)."""
    ev = filters.event_of(market)
    f = kinds.file_event(ev.get("title") or market.get("question"), market.get("question"))
    kind = f.kind if f.how == "rule" else None
    out = {"kind": kind, "group": kinds.KINDS[kind].group if kind else None}
    card = store.open_listed_card(conn, open_idents([market] + list(folded))) if conn is not None else None
    if card and card.get("who_knows"):
        out["who_knows"] = card["who_knows"]
    return out


def market_keys(market, folded=(), conn=None, kind=None):
    """The open list's story keys for a market and the ones counted under it, for one card a story: each event's
    story (kinds.STORY_MERGES, its filing's story key, the "Open now" card it was on) and who decides it (its
    filing's decider, as opennow.decider_keys counts it: "Nvidia's board" is "nvidia"; as the open list's caps
    count it, a bare role, "the board", "the authorities", "the court", is no one in particular, so the subject
    counts instead: opennow.Run.deciders_of). A decider's keys are names (name_key: kind, the pick's kind, for a
    country's), so the President or the US, who decide much of what closes in a week, join no two stories."""
    from watchlist import opennow
    out = set()
    group = [market] + list(folded or ())
    for m in group:
        ev = filters.event_of(m)
        if ev.get("slug") or m.get("slug"):
            out.add(f"event:{ev.get('slug') or m.get('slug')}")
        eid = str(ev.get("id") or "")
        if not eid:
            continue
        if eid in kinds.STORY_MERGES:
            out.add(f"story:{kinds.STORY_MERGES[eid]}")
        f = store.get_filing(conn, eid) if conn is not None else None
        if f:
            if f.get("story"):
                out.add(f"story:{f['story']}")
            names_ = f.get("names") or {}
            who, subject = (x if isinstance(x, str) else "" for x in (names_.get("decider"), names_.get("subject")))
            if not (who.strip() and opennow.named_decider(who)):
                who = subject
            if who.strip():
                out |= {k for k in (name_key(w, kind) for w in opennow.decider_keys(who)) if k}
    card = store.open_listed_card(conn, open_idents(group)) if conn is not None else None
    if card and card.get("id"):
        out.add(f"story:{card['id']}")
    return out


def pick(market, label, folded, check, open_since=None, words=None, watched=False):
    """One shown market as closed.json has it. folded: the markets counted
    under it (later dates, same news), listed by question. open_since: the
    first day its market was on an "Open now" card, or None (the key is
    then left out). words: vocabulary() (kind, group, who_knows).
    watched: its open card is on the site's watchlist (left out when not).
    public_at is the first report's own stamp (judge.first_report: a
    date-only one stays date-only, so the page counts it in days)."""
    ev = filters.event_of(market)
    out = {
        "condition_id": market["conditionId"],
        "question": market.get("question"),
        "event_title": ev.get("title") or market.get("question"),
        "url": f"https://polymarket.com/event/{ev.get('slug') or market.get('slug')}",
        "slug": market.get("slug"),                        # the market's own slug (markets.json takes it)
        "type": (label or {}).get("type"),
        "winner": filters.winning_outcome(market)[1],
        "closed": iso(to_epoch(market.get("closedTime"))),
        "verdict": check["verdict"],
        "what_happened": check["what_happened"],
        "public_at": judge.first_report(check)[0],
        "surprise": check["surprise"],
        "who_knew_first": check["who_knew_first"],
        "public_signals": check["public_signals"],
        "reason": check["reason"],
        # all the check read, each link only when it is an https:// one (news.https_url)
        "headlines": sorted((dict(h, url=news.https_url(h.get("url"))) for h in check.get("headlines") or []),
                            key=lambda h: h.get("published") or ""),
        "same_event": [x.get("question") for x in folded],
    }
    if open_since:
        out["on_open_list_from"] = open_since
    for k, v in (words or {}).items():
        if v is not None:
            out[k] = v
    if watched:
        out["watched"] = True
    return out


def on_watchlist(conn, idents, watched):
    """Whether the "Open now" card these markets were last on is on the
    site's watchlist (watched: the card ids on it, from the job's
    work.json)."""
    if not watched or conn is None:
        return False
    card = store.open_listed_card(conn, idents)
    return bool(card) and card["id"] in watched


def load_watched(path):
    """The open card ids on the site's watchlist, from the job's work.json ({"watched": [{"story"}]}); an
    empty set when the file is missing or unreadable (the API was not configured or did not answer)."""
    try:
        with open(path) as f:
            rows = json.load(f).get("watched") or []
    except (OSError, ValueError, AttributeError) as e:
        log(f"  ! no watchlist ({path}: {type(e).__name__}); no pick is marked watched")
        return set()
    return {str(r["story"]) for r in rows if isinstance(r, dict) and r.get("story")}


def load_requested(path):
    """The condition ids of the markets sent to the main page, from the job's work.json: the ones waiting to be
    added ("requests", approved) and the ones added ("added"); an empty set when the file is missing or
    unreadable."""
    try:
        with open(path) as f:
            work = json.load(f)
        rows = list(work.get("requests") or []) + list(work.get("added") or [])
    except (OSError, ValueError, AttributeError, TypeError) as e:
        log(f"  ! no list of the markets sent to the main page ({path}: {type(e).__name__}); only the checks decide "
            f"which picks stay")
        return frozenset()
    return frozenset(str(r["condition_id"]).lower() for r in rows if isinstance(r, dict) and r.get("condition_id"))


# ── one list ─────────────────────────────────────────────────────────────────

def list_window(day):
    """The Toronto days whose closes a list holds, oldest first: [day] (WINDOW_DAYS 1). The list publishes the first
    as its window_from and their number as its window_days."""
    return days_from(window_from(day), day)


def window_from(day):
    """The first day a list holds, its published window_from: the day itself (WINDOW_DAYS 1). Not the first day its
    count reads: that is scan_from."""
    return day_shift(day, -(WINDOW_DAYS - 1))


def scan_from(day):
    """The first day a list's count reads: LOOK_BACK_DAYS before the first day it holds, so an event's markets of the
    days before decide its ladder (window_candidates). A walk for the list starts here (build; the daily run's
    closed.scan)."""
    return day_shift(window_from(day), -LOOK_BACK_DAYS)


def window_of(day):
    """The Toronto days a list's count reads, oldest first: the LOOK_BACK_DAYS before it and its own (list_window),
    scan_from(day) to day."""
    return days_from(scan_from(day), day)


def due(market, now):
    """True when a market is CHECK_AFTER_HOURS past its close at now (the count's time; None: every market is). At
    the 04:00 run every market of the day before is: the last of them closed at least 3 hours earlier."""
    if now is None:
        return True
    closed = to_epoch(market.get("closedTime"))
    return closed is not None and closed <= int(now) - CHECK_AFTER_HOURS * 3600


def scan_days(markets, conn, days):
    """{day: {"markets", "dropped", "closed_markets"}}: the closed markets of the days (each on the Toronto day of
    its closedTime; the rest left out) through word_rules, as the daily run's closed.scan keeps them."""
    grouped = by_day(markets or [])
    out = {}
    for d in days:
        ms = grouped.get(d, [])
        kept, dropped = word_rules(ms, conn)
        out[d] = {"markets": kept, "dropped": dict(dropped), "closed_markets": len(ms)}
    return out


def window_candidates(scanned, day, labels, conn):
    """(candidates [(market, label, folded markets)], dropped Counter, closed markets) of one list: the markets
    that closed on its days (list_window; scanned: scan_days's {day: {"markets", "dropped", "closed_markets"}}),
    after their labels (after_labels), each Polymarket event's markets taken together over the days its count
    reads (window_of: the LOOK_BACK_DAYS before too, as far as scanned holds them; ladder_choice): an event whose
    markets closed on either side of a midnight is one candidate, its winner's market, on the winner's day's list
    (a losing outcome settled on a later day is counted there under it), while two of its outcomes that happened on
    two days stay two, each on its own day's list. The counts are the list's own days'."""
    own = list_window(day)
    kept = [m for d in window_of(day) for m in (scanned.get(d) or {}).get("markets") or []]
    dropped = Counter()
    for d in own:
        dropped.update((scanned.get(d) or {}).get("dropped") or {})
    cands, dropped = after_labels(kept, labels, conn, dropped, days=set(own))
    return cands, dropped, sum(int((scanned.get(d) or {}).get("closed_markets") or 0) for d in own)


def run_day(day, markets, conn, client=None, watched=None, budget=None, before=None, requested=frozenset(),
            labels=None, checks=None, scanned=None, now=None):
    """The list of one Toronto day ("YYYY-MM-DD", or epoch seconds in it): the best checked markets that closed on
    it (list_window). markets: the closed markets (each counted on the Toronto day of its closedTime; the ones
    outside the days the count reads, window_of, are left out), or scanned: {day: {"markets", "dropped",
    "closed_markets"}}, those days through word_rules already (the daily run's closed.scan). watched: the open card
    ids on the site's watchlist (load_watched). budget: the run's time (a common.Budget, or None). before: the
    earlier picks (earlier_picks, or a list as it was) and requested: the markets sent to the main page
    (load_requested), for the picks that stay (kept_picks). labels / checks: {market id: label} and {condition id:
    check} already made (the daily run's steps: no model request or news search here); none: asked here (labels for
    the list's own day's markets only). now: the count's time: a market closed under CHECK_AFTER_HOURS before it
    waits for the next count (none: every market is checked). The counts are the list's own days': checked + dropped
    = closed_markets; "rechecks" counts the checked markets whose check found no report, searched once more at the
    next run (to_check); "closed_by_day" is {day: closed markets} of the list's own days and "look_back" the same of
    the days the count read before them, so a later run makes again a list that counted fewer on a day it holds
    (grown)."""
    day = day if isinstance(day, str) else local_day(day)
    own = list_window(day)
    if scanned is None:
        scanned = scan_days(markets, conn, window_of(day))
    kept_all = [m for d in own for m in (scanned.get(d) or {}).get("markets") or []]
    labels = ask_labels(kept_all, conn, budget) if labels is None else labels
    cands, dropped, n_closed = window_candidates(scanned, day, labels, conn)
    if checks is None:
        todo = [m for m, _, _ in cands if due(m, now)]
        within = {"budget": budget} if budget is not None else {}
        checks = judge.check_markets(todo, conn, client, **within) if todo else {}
    picks, could_not, keys, rechecks = [], set(), {}, 0
    for m, lab, folded in cands:
        cid = m["conditionId"]
        c = checks.get(cid) if due(m, now) else None
        if c is None:                                   # a candidate this count could not check: its picks stay
            dropped[UNCHECKED if due(m, now) else WAITING] += 1
            could_not.update(str(x["conditionId"]).lower() for x in [m] + folded)
            continue
        if judge.needs_check(c):                        # no report found: searched once more, the list made again
            rechecks += 1
        # on an open card if this market or one counted under it was (same event, same news)
        idents = open_idents([m] + folded)
        mark = on_watchlist(conn, idents, watched)
        if judge.settled_late(c, m) and cid.lower() not in requested and not mark:
            dropped[OLD_NEWS] += 1
            continue
        p = pick(m, lab, folded, c, store.open_listed_since(conn, idents), vocabulary(m, conn, folded), mark)
        picks.append(p)
        keys[cid] = story_keys(p, conn, market_keys(m, folded, conn, p.get("kind")))
    earlier = (before or {}).get("picks") if isinstance(before, dict) else before
    marked = {str(p.get("condition_id") or "").lower() for p in earlier or []
              if on_watchlist(conn, pick_idents(p), watched)}
    kept_ = kept_picks(before, picks, could_not, requested, (own[0], day), marked)
    shown = choose(picks + kept_, requested=requested, keys=keys, conn=conn)
    verdicts = Counter(p["verdict"] for p in picks)
    stay = sum(1 for p in shown if p in kept_)
    log(f"  {day}" + (f" ({own[0]} to {day})" if own[0] != day else "") + f": {n_closed} closed, "
        f"{len(cands)} candidates, {len(picks)} checked, {verdicts['potential case']} potential, {verdicts['weak']} "
        f"weak, showing {len(shown)}" + (f", {stay} of them kept from earlier versions" if stay else "")
        + (f"; {rechecks} with no report, searched again at the next run" if rechecks else ""))
    read = {d: int((scanned.get(d) or {}).get("closed_markets") or 0) for d in window_of(day) if d in scanned}
    return {"day": day, "window_days": WINDOW_DAYS, "window_from": own[0], "closed_markets": n_closed,
            "candidates": len(cands), "checked": len(picks), "verdicts": dict(verdicts),
            "dropped": dict(dropped.most_common()), "rechecks": rechecks,
            "closed_by_day": {d: n for d, n in read.items() if d in own},
            "look_back": {d: n for d, n in read.items() if d not in own}, "picks": shown}


# ── the lists over time ──────────────────────────────────────────────────────

def _is_day(d):
    return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", str(d or "")))


def is_window_list(d):
    """True for a list made under these rules: a day with a window of WINDOW_DAYS. A list from before windows
    (counted on its own day, topped up with "not a case" picks) or of another window's length (the 7-day lists of
    2026-11-26) was made under other rules: it is not kept, and list_days makes its day again within CATCH_UP_DAYS."""
    return isinstance(d, dict) and _is_day(d.get("day")) and "checked" in d and d.get("window_days") == WINDOW_DAYS


def window_lists(doc):
    """The window lists of a published list (closed.json), newest first."""
    return sorted((d for d in (doc or {}).get("days") or [] if is_window_list(d)), key=lambda d: d["day"],
                  reverse=True)


def unchecked(day):
    """How many of a list's markets could not be checked (the model or the news did not answer, or the time ran
    out): the list is made again, within CATCH_UP_DAYS."""
    return int((day.get("dropped") or {}).get(UNCHECKED) or 0)


def to_check(day):
    """How many of a list's markets a later run checks, so the list is made again within CATCH_UP_DAYS: the ones
    that could not be checked (unchecked), the ones closed under CHECK_AFTER_HOURS before the count (WAITING), and
    the checks that found no report, searched and judged once more ("rechecks", judge.needs_check)."""
    dropped = day.get("dropped") or {}
    return unchecked(day) + int(dropped.get(WAITING) or 0) + int(day.get("rechecks") or 0)


def held_counts(d):
    """{day: closed markets} of the days a list holds, as its count found them (closed_by_day; a list made before
    that record holds one day when WINDOW_DAYS is 1: its closed_markets; else {})."""
    own = d.get("closed_by_day")
    if isinstance(own, dict):
        return own
    return {d["day"]: d.get("closed_markets")} if list_window(d["day"]) == [d["day"]] else {}


def grown(lists):
    """The days of lists ({day: window list}) that counted fewer closed markets on a day they hold (held_counts) than
    a later run's walk found there: every day the list counted last (the newest of its run's) read, its own and the
    days before them (look_back), against each list counted before it. A day's markets are candidates only on the
    lists that hold it, so a market one run's walk missed (net.closed_markets) would otherwise never be checked
    there."""
    def at(v):
        return to_epoch(v.get("counted_at")) or 0
    if not lists:
        return set()
    latest = max(lists.values(), key=lambda v: (at(v), v["day"]))
    found = {**(latest.get("look_back") or {}), **held_counts(latest)}
    return {d for d, v in lists.items() if at(v) < at(latest)
            and any(x in found and int(found[x] or 0) > int(n or 0) for x, n in held_counts(v).items())}


def earlier_picks(doc):
    """The picks of a published list's window lists, the newest list's first, each market once (kept_picks)."""
    seen, out = set(), []
    for d in window_lists(doc):
        for p in d.get("picks") or []:
            cid = str(p.get("condition_id") or "").lower()
            if cid and cid not in seen:
                seen.add(cid)
                out.append(p)
    return out


def list_days(prev, now, days=1):
    """The list days a count makes, oldest first: the last `days` complete Toronto days (yesterday the newest;
    today's closes are never counted), and, within the last CATCH_UP_DAYS, a kept list with markets still to check
    (to_check), a list day no run made since the oldest kept list, the day of a list made under other rules
    (is_window_list: before windows, or the 7-day lists), made again under these, and a kept list that counted
    fewer closed markets than a later walk found on a day it holds (grown). prev: the list as published."""
    last = day_shift(local_day(now), -1)
    want = set(days_from(day_shift(last, -(max(1, int(days)) - 1)), last))
    kept = {d["day"]: d for d in window_lists(prev)}
    recent = day_shift(last, -(CATCH_UP_DAYS - 1))
    again = {d for d, v in kept.items() if recent <= d <= last and to_check(v)}
    if kept:
        again |= {d for d in days_from(max(min(kept), recent), last) if d not in kept}
    again |= {d["day"] for d in (prev or {}).get("days") or [] if isinstance(d, dict) and _is_day(d.get("day"))
              and recent <= d["day"] <= last and d["day"] not in kept}
    again |= {d for d in grown(kept) if recent <= d <= last}
    if again - want:
        log(f"closed list: making again {', '.join(sorted(again - want))} (markets still to check, never made, made "
            f"under other rules, or more markets found on a day it holds)")
    return sorted(want | again)


def by_day(closed):
    """{Toronto day: [markets]} of closed markets, by their closedTime."""
    out = defaultdict(list)
    for m in closed:
        ts = to_epoch(m.get("closedTime"))
        if ts is not None:
            out[local_day(ts)].append(m)
    return out


def build(days=1, now=None, conn=None, out_path=OUT_PATH, keep_days=KEEP_DAYS, client=None, watched=None,
          budget=None, sleep=time.sleep, requested=frozenset()):
    """Make the lists of the last `days` complete Toronto days (and any list_days makes again) and merge them into
    out_path, keeping the last keep_days lists (the CLI; the daily run makes them in steps, watchlist.steps).
    watched: the open card ids on the site's watchlist, for the picks. requested: the markets sent to the main page
    (load_requested), whose picks stay. Every list's markets are checked together, once a run. Raises
    PolymarketAPIError when Polymarket does not answer the walk (out_path is then left as it was)."""
    now = now or now_epoch()
    conn = conn or store.default_conn()
    net.install()
    prev = None
    if os.path.exists(out_path):
        with open(out_path) as f:
            prev = json.load(f)
    old = {d["day"]: d for d in window_lists(prev)}
    lists = list_days(prev, now, days)
    first, last = scan_from(lists[0]), lists[-1]
    since, until = local_bounds(first)[0], local_bounds(last)[1]
    t0 = time.time()
    closed = net.patiently(lambda: net.closed_markets(since, until, min_volume=MIN_VOLUME), "closed list", sleep=sleep)
    log(f"closed list: {len(closed)} markets of ${MIN_VOLUME:,}+ closed {first} to {last}")
    scanned = scan_days(closed, conn, days_from(first, last))
    # labels for the lists' own days (the days before them only decide an event's ladder, with no label)
    own = sorted({d for day in lists for d in list_window(day)})
    labels = ask_labels([m for d in own for m in scanned[d]["markets"]], conn, budget)
    todo = list({m["conditionId"]: m for day in lists for m, _, _ in window_candidates(scanned, day, labels, conn)[0]
                 if due(m, now)}.values())
    within = {"budget": budget} if budget is not None else {}
    checks = judge.check_markets(todo, conn, client, **within) if todo else {}
    earlier = earlier_picks(prev)
    # the markets the lists count as not checked, each once (a window of more days than one holds a market on
    # several lists)
    missed = sum(1 for m in todo if m["conditionId"] not in checks)
    doc = None
    for day in lists:                               # oldest first, written after every list
        d = run_day(day, None, conn, client, watched, before=earlier, requested=requested, labels=labels,
                    checks=checks, scanned={x: scanned[x] for x in window_of(day)}, now=now)
        d["counted_at"] = local_iso(now)
        old[d["day"]] = d
        doc = make_doc(old, now, keep_days)
        _write(doc, out_path)
    if missed:
        problems.note(f"the closed list could not check {missed} market(s) (the model or Google News did not "
                      f"answer, or its time ran out); their lists are made again at the next run")
    log(f"closed list -> {out_path} ({time.time() - t0:.0f} s)")
    return doc


def make_doc(days, now, keep_days=KEEP_DAYS):
    """The published list (closed.json) from {day: list}, newest list first, the last keep_days window lists, each
    with at most PER_DAY picks (a list an older count published with more keeps its first ones, in choose()
    order); lists made under other rules (is_window_list) are dropped."""
    lists = sorted((d for d in days.values() if is_window_list(d)), key=lambda d: d["day"], reverse=True)[:keep_days]
    return {
        "generated_at": local_iso(now),
        "rules": {"min_volume": MIN_VOLUME, "per_day": PER_DAY, "at_least": AT_LEAST, "window_days": WINDOW_DAYS,
                  "news_days_before": judge.NEWS_BEFORE_DAYS, "prompt_version": judge.PROMPT_VERSION},
        "days": [dict(d, picks=d["picks"][:PER_DAY]) if len(d.get("picks") or []) > PER_DAY else d for d in lists],
    }


def dumps(doc):
    """The list's bytes, as published."""
    return json.dumps(doc, separators=(",", ":")).encode("utf-8")


def _write(doc, out_path):
    tmp = out_path + ".tmp"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(tmp, "wb") as f:
        f.write(dumps(doc))
    os.replace(tmp, out_path)
    return doc


def days_since(day, now):
    """How many list days from day (YYYY-MM-DD) to yesterday, now's last complete Toronto day, both included
    (build's `days`), or None when day is unreadable or not before now's day."""
    last = day_shift(local_day(now), -1)
    if not _is_day(day) or day > last:
        return None
    return len(days_from(day, last))


def main(argv=None):
    ap = argparse.ArgumentParser(description="The closed list: closed markets worth a look as insider cases.")
    ap.add_argument("--days", type=int, default=1, help="lists to make, ending with yesterday's (default 1)")
    ap.add_argument("--since", metavar="YYYY-MM-DD",
                    help="make every list from this day to yesterday instead (the file keeps them all)")
    ap.add_argument("--out", default=OUT_PATH)
    ap.add_argument("--keep-days", type=int, default=KEEP_DAYS, help=f"lists kept in the file (default {KEEP_DAYS})")
    ap.add_argument("--watched", metavar="PATH", default=None,
                    help="the daily job's work.json: picks whose open card is on the site's watchlist are marked, "
                         "and the picks of markets sent to the main page stay")
    args = ap.parse_args(argv)
    now, days, keep_days = now_epoch(), args.days, args.keep_days
    if args.since:
        days = days_since(args.since, now)
        if days is None:
            ap.error(f"--since {args.since!r}: not a YYYY-MM-DD day before today")
        keep_days = max(keep_days, days)
    build(days=days, now=now, out_path=args.out, keep_days=keep_days,
          watched=load_watched(args.watched) if args.watched else None,
          requested=load_requested(args.watched) if args.watched else frozenset())


if __name__ == "__main__":
    raise SystemExit(problems.guard("closed", main))
