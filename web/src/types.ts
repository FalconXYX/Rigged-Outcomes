// Data contract produced by ../pipeline/export.py. Keep in sync with that script.
//
// TIME CONVENTION: every `t` / `start` / `end` is integer epoch SECONDS of the
// US/Eastern wall clock read as if it were UTC. Build Dates with
// `new Date(t * 1000)` and format/scale them with UTC APIs (d3.scaleUtc,
// d3.utcFormat) so every viewer sees Eastern time regardless of their locale.

export interface MarketEvent {
  t: number;
  label: string;
  /** Added on the page (AddedEvent): its label stands only where the market's own leave room. */
  added?: boolean;
}

/**
 * A timeline marker added on the page: by a visitor ("manual"), or later by a
 * model ("ai"). Kept by the site's API (lib/api.ts) and shown to everyone; with
 * no API, the local dev server keeps them in memory until the page reloads.
 * `t` follows the time convention above. Markers from markets.json
 * `importantDates` arrive in timeline.events.
 */
export interface AddedEvent {
  id: string;
  t: number;
  label: string;
  source: "manual" | "ai";
  /** when it was added (epoch seconds); absent on the dev server's in-memory markers */
  created_at?: number;
}

/** A market's subject on the main page, from Polymarket's tags (watchlist/filters.py). */
export type Topic = "world" | "politics" | "business" | "tech" | "culture";

export interface MarketIndexEntry {
  name: string; // route key, e.g. "usiran"
  title: string;
  slug: string;
  /** null when no topic fits; absent until the entry's first rebuild with topics */
  topic?: Topic | null;
  correctOutcome: string | null;
  start: number; // first trade
  end: number; // last trade
  totalVolume: number;
  positions: number; // aggregated user/outcome/side rows in the clean CSV
  /** Timeline whale count (after the IQR time-outlier filter), as in "Whale bettors". */
  whaleCount: number;
  /** Whales scored on the Traders tab (= traders.totalWhales); flaggedAccounts and pctSuspicious use this set. */
  traderWhales: number | null;
  flaggedAccounts: number | null;
  pctSuspicious: number | null;
  events: MarketEvent[];
  preview: MarketPreview;

  // ── Ranking fields ("how suspicious does this market look") ──────────────
  /**
   * Σ net profit (USD) of the timeline whales (the dots on the chart, after the
   * IQR filter) whose wallet is flagged (is_suspicious on ANY of its rows) in
   * this market's insiders set. Null without insider data.
   */
  flaggedWinnings: number | null;
  /**
   * flaggedWinnings / timeline.totalMarketWinnings × 100 — "flagged wallets took
   * X% of the winnings". Null without insider data or when winnings are 0.
   */
  flaggedWinningsPct: number | null;
  /** Share (%) of whale capital (market_position) held by flagged accounts. Same number as pctSuspicious. */
  flaggedWhaleCapitalPct: number | null;
  /** Number of named wallets (markets.json highlightedUsers), 0 when none. */
  namedWallets: number;
  /** Present when the market's whales are scored by the wallet rubric. */
  spectrum?: IndexSpectrum | null;
}

/** A bet on a home card. `odds` and `flag` are absent until the entry's first rebuild with them. */
export interface PreviewBet {
  t: number;
  v: number;
  hi: boolean;
  /** what the bet paid, in percent, unrounded: the page's own Whale.odds × 100 */
  odds?: number;
  /** how many flags its account has, by the rule the Timeline uses */
  flag?: 0 | 1 | 2;
}

/** Downsampled series for the home-page card preview (display only, never for stats). */
export interface MarketPreview {
  /** [t, odds %] — median per equal-width time bin over [start, end]; the two ends are the page's own first and last odds. */
  odds: [number, number][];
  /** [binStart, crowd USD] — crowd hourly volume summed per bin. */
  crowd: [number, number][];
  /** Biggest whale positions + every highlighted user; sorted small → big. */
  whales: PreviewBet[];
  /** Whale capital (USD) per trader category on the Traders tab; null without insider data. */
  flagMix: Record<TraderCategory, number> | null;
}

/**
 * A scored market's band split for its home card (export.py, from the page's traders.rubric and the scored
 * whales): the card's bar, its Flagged accounts and Flagged capital, and the home ranking read it when present.
 */
export interface IndexSpectrum {
  /** The rubric's name and version ("Insider score"). */
  name: string;
  version: string;
  /** The rubric's bands, lowest first, with the scored whales' count and stake (USD) in each. */
  bands: { id: string; label: string; color: string; flagged: boolean; count: number; stake: number }[];
  /** Σ net profit of the timeline whales whose wallet sits in a flagged band (like flaggedWinnings); optional. */
  flaggedWinnings?: number | null;
  flaggedWinningsPct?: number | null;
}

export interface MarketIndex {
  markets: MarketIndexEntry[];
}

export interface Whale {
  id: string; // wallet address
  label: string | null; // name from markets.json highlightedUsers
  t: number; // first_trade
  dollar: number; // dollar_amount (net cost)
  display: number; // y position + size basis (contracts*odds for fully hedged highlighted users)
  odds: number; // avg_odds (0–1)
  profit: number; // net profit if this position won, else 0
  contracts: number;
  outcome: string;
  hedged: boolean;
}

export interface TimeRange {
  label: string;
  start: number;
  end: number;
}

export interface TimelineData {
  threshold: number; // whale threshold in USD
  totalVolume: number; // sum of every position's dollar_amount (unfiltered stat)
  totalMarketWinnings: number; // sum of net profit over every winning position
  whales: Whale[];
  /** Crowd (non-whale) volume per hour; avg = 6-row centered rolling mean. */
  crowdHourly: { t: number[]; vol: number[]; avg: number[] };
  /** Event probability in percent (0–100), per minute, rolling median. */
  odds: { t: number[]; pct: number[] };
  events: MarketEvent[];
  timeRanges: TimeRange[];
  defaultRange: string | null;
  /** Every crowd position (first_trade, dollar_amount) — for range-filtered stats. */
  crowdRows: { t: number[]; d: number[] };
  /** Every winning position (first_trade, net profit) — for range-filtered stats. */
  winnerRows: { t: number[]; p: number[] };
  span: { start: number; end: number };
  positions: number;
}

export type TraderCategory = "normal" | "newAccount" | "concentration" | "critical";

export interface Trader {
  id: string;
  position: number; // market_position (USD)
  lifetime: number; // lifetime_portfolio (USD)
  priorBets: number;
  concentration: number; // portfolio_concentration, percent 0–100
  isFirstX: boolean; // priorBets <= thresholds.firstX
  isPercent: boolean; // concentration >= thresholds.percentVolume
  suspicious: boolean;
  category: TraderCategory;
  riskScore: number; // 0–100
  /** Constellation coordinates in data units, both within [-130, 130]. */
  x: number;
  y: number;
  /** The rubric's result (backend/rubric/pipeline.trader_fields); absent when the market is not scored. */
  spectrum?: TraderSpectrum;
}

/* ── Wallet rubric (rubric/wallet_rubric.toml → backend/rubric) ──────────── */

/** One band of the insider score: [min, max), the last one closed. color is a --c-* token name. */
export interface RubricBand {
  id: string;
  label: string;
  min: number;
  max: number;
  color: string;
  flagged: boolean;
}

export interface RubricQuestion {
  id: string;
  type: "score" | "noul" | "choice";
  label: string;
  /** 0 = shown, not counted in the score. */
  weight: number;
  /** score questions: level labels, lowest first (a trader's p uses this order). */
  levels?: string[];
  /** choice questions. */
  options?: { id: string; label: string }[];
}

export type RubricFormat = "usd" | "percent" | "probability" | "count" | "hours" | "days" | "x" | "flag";

export interface RubricFactor {
  id: string;
  label: string;
  format: RubricFormat;
  description: string;
}

/** The rubric's display part (backend/rubric/spec.display), carried by each scored market page. */
export interface RubricDisplay {
  version: string;
  name: string;
  scale: [number, number];
  bands: RubricBand[];
  questions: RubricQuestion[];
  factors: RubricFactor[];
  /** The rubric file's [about], its {names} filled in: `heading` titles the row at the foot of the Insider score tab, and `text`
   *  names the two bands a flagged account starts in (startingBands). */
  about?: { heading: string; text: string };
}

export type SpectrumAnswer =
  | { p: number[]; level: number } // score: one probability per level
  | { p: number } // noul: probability of yes
  | { choice: string; p: number }; // choice: the likeliest option and its probability

export interface TraderSpectrum {
  score: number;
  band: string;
  q: Record<string, SpectrumAnswer>;
  facts: Record<string, number | boolean | null>;
}

export interface TradersData {
  totalVolume: number;
  suspiciousVolume: number;
  pctSuspicious: number;
  totalWhales: number;
  flaggedAccounts: number;
  thresholds: { firstX: number; percentVolume: number };
  traders: Trader[];
  /** Present when the market's whales are scored by the wallet rubric. */
  rubric?: RubricDisplay;
}

export interface MarketData {
  name: string;
  title: string;
  slug: string;
  correctOutcome: string | null;
  timeline: TimelineData;
  traders: TradersData | null;
}

/* ── Closed list (watchlist/upsets.py → data/closed.json) ─────────────────── */

export interface ClosedHeadline {
  title: string;
  source: string;
  published: string | null;
  url: string;
}

/** One closed market on the Watchlist page (watchlist/upsets.py): checked by a model from its text and the news, no trading data. */
export interface ClosedPick {
  condition_id: string;
  question: string;
  event_title: string;
  url: string;
  /** the market's own slug, as markets.json takes it */
  slug: string;
  type: string | null;
  winner: string;
  closed: string;
  verdict: "potential case" | "weak" | "not a case";
  what_happened: string;
  public_at: string | null;
  surprise: "yes" | "somewhat" | "unknown" | "no";
  who_knew_first: string;
  public_signals: "none" | "some" | "unknown" | "clear";
  reason: string;
  headlines: ClosedHeadline[];
  same_event: string[];
  /** YYYY-MM-DD the market was first on an open card ("On the open list from Nov 9"); absent when it never was */
  on_open_list_from?: string;
  /** the shared vocabulary (watchlist/kinds.py): the market's kind and its "who decides" group; absent when the open
   * list's rules leave such a market out or cannot place it */
  kind?: string;
  group?: 1 | 2 | 3;
  /** the "who would know first" sentence of the open card the market was on, when it was on one */
  who_knows?: string;
  /** true when its open card is on the site's watchlist (as of the run that last checked the day); absent otherwise */
  watched?: true;
}

/**
 * One list: the best markets that closed in the window_days Toronto days from window_from to `day`, its last
 * complete day. The counts cover the whole window. A list from before windows (no window_from) covers its day alone.
 */
export interface ClosedDay {
  /** YYYY-MM-DD: the list's day, the last of its window */
  day: string;
  /** the window's first day (YYYY-MM-DD); absent in lists from before windows */
  window_from?: string;
  /** the window's length in days (rules.window_days); absent in lists from before windows */
  window_days?: number;
  /** when the list was counted (ISO 8601 with Toronto's offset; older files: the zero offset), after its last day
   * ended. A day of a list from before windows counted on the day itself was partial ("so far", "by 04:17"). Absent
   * in files from before it was kept: the file's generated_at stands in */
  counted_at?: string;
  closed_markets: number;
  /** left after the filters (games, prices, weather, elections, public counts, nothing happened, ladders, same news) */
  candidates: number;
  /** of those, the ones the model checked */
  checked: number;
  verdicts: Partial<Record<ClosedPick["verdict"], number>>;
  /** why the rest were left out, by reason ("could not be checked" is one): checked + these = closed_markets */
  dropped: Record<string, number>;
  /** at most rules.per_day, never padded; "not a case" only for a market sent to the main page or watched */
  picks: ClosedPick[];
}

export interface ClosedData {
  generated_at: string;
  /** lists from before windows only: the day the run counted before it was over */
  partial_day?: string;
  rules: {
    min_volume: number;
    per_day: number;
    at_least: number;
    /** the days a list covers; absent in lists from before windows (one day each) */
    window_days?: number;
    news_days_before: number;
    prompt_version: string;
  };
  /** newest first */
  days: ClosedDay[];
}

/* ── Open list ("Open now": watchlist/kinds.py vocabulary → data/open.json) ── */
// Markets still open where a few people will know the answer before the public, and this week's
// news shows them moving toward it. No prices, odds, volumes, trades or wallets anywhere in it.
// Dates are Toronto calendar days (YYYY-MM-DD); times are ISO 8601 with an offset (the backend's own stamps carry
// Toronto's), and the site shows every one on Toronto's clock.

/** A headline as Google News gave it. A report its source dated but did not time is stamped midnight Pacific exactly. */
export interface OpenHeadline {
  title: string;
  source: string;
  published: string | null;
  url: string;
  /** a step: the step reading marked it */
  step: boolean;
  /** the step on the card face (Details labels it "On the card") */
  on_card: boolean;
}

/** The card's timing: "Could happen any day until Dec 31", or "Answer comes out Nov 14, at the Grand Final". */
export interface OpenTiming {
  kind: "any_day" | "dated";
  /** any-day: the nearest deadline Polymarket asks about, as its question words it */
  until: string | null;
  /** lists from before Open now had 3 places: a gone-quiet card's latest step day; else null (unused on the page) */
  last_step?: string | null;
  /** dated: the day the answer comes out */
  reveal: string | null;
  /** dated: where or how it comes out ("at the Grand Final"), when known */
  reveal_note: string | null;
}

/** "Polymarket asks" in Details. */
export interface OpenPolymarket {
  /** Polymarket's own question for the nearest date */
  question: string;
  /** the other dates the same question is asked for, soonest first ("It also asks about Jan 31, Feb 28 ...") */
  other_dates: string[];
  /** the event's page */
  url: string;
  /** the slug of the market the card's question names; null for a whole event (its title is the question), absent
   * in lists from before it was kept: the card then links to the event's page */
  slug?: string | null;
}

export interface OpenCard {
  /** the story key: the same from day to day */
  id: string;
  /** the small label: "New today", "Listed <listed_since>", "Back on the list" */
  label: "new" | "listed" | "back";
  /** the day the current stay on the list began ("On the list since Nov 13") */
  listed_since: string;
  /** why it holds its place: a step the news backs up, or an answer decided in advance that comes out within
   * rules.dated_days (lists from before Open now had 3 places also said "stays" and "gone quiet"; the page never
   * reads it) */
  place: "new step" | "dated";
  /** watchlist/kinds.py KINDS key, e.g. "us_official", "jury_prize" */
  kind: string;
  /** who decides: 1 a few people who choose the moment, 2 a formal process or several sides, 3 nobody the news can show */
  group: 1 | 2 | 3;
  /** Polymarket's own question (the market's, or the event's title for a whole-event story), tidied, deadline kept */
  question: string;
  timing: OpenTiming;
  /** the step on the card face; null on a dated card with no news worth showing */
  headline: OpenHeadline | null;
  /** one complete sentence: who will know first (never who might bet) */
  who_knows: string;
  /** "Why this kind is watched": the kind's fixed sentence naming a documented case */
  why_watched: string;
  /** "The other side": a headline that denies or plays down the step, if one was copied (null while a person approves
   * the steps: the model is not asked for one) */
  other_side: OpenHeadline | null;
  polymarket: OpenPolymarket;
  /** Details' right column: the last 14 days, newest first, up to 10 plus every step */
  headlines: OpenHeadline[];
  /** when the "already out" check last ran ("No report yet that it has happened (checked Nov 13)"): the day's
   * run, for every card shown. Null only in older lists, when there was nothing to read */
  checked_at: string | null;
  /** the Polymarket events in the card's story, and their event and market slugs (the closed list matches on these) */
  event_ids: string[];
  slugs: string[];
}

export interface OpenDay {
  day: string;
  /** "not updated today": the run failed, yesterday's live cards stay and none are added */
  status: "updated" | "not updated today";
  /** when the list was made */
  run_at: string;
  /** best first, at most rules.per_day (3); fewer when fewer qualify (never padded) */
  cards: OpenCard[];
  /** cards that were not on the day before's list ("3 NEW TODAY") */
  new_today: number;
  /** markets with a new step held back because a headline from the last 7 days may mean the answer is out */
  held_back: number;
}

export interface OpenData {
  generated_at: string;
  rules: {
    min_volume: number;
    per_day: number;
    at_least: number;
    /** a step this many days old or newer can take a place */
    live_days: number;
    fresh_days: number;
    /** lists from before Open now had 3 places only */
    stay_days?: number;
    /** a dated answer takes a place when it comes out within this many days */
    dated_days: number;
    held_back_days: number;
    prompt_version: string;
    model: string;
  };
  /** newest first; days[0] is the latest list. Empty until a list has its first card */
  days: OpenDay[];
}
