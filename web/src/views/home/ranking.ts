import type { MarketIndexEntry } from "../../types";
import type { Query } from "../../lib/router";

/*
 * Home ordering and filters. Both live in the route query so a sorted or
 * filtered home is a shareable link:
 *   #/?sort=volume        rank by a metric (absent = Newest: the latest end date first)
 *   #/?resolved=yes|no    only markets that resolved that way
 *   #/?flagged=1          only markets with at least one flagged wallet
 * The default view (Newest, no filter) writes no keys at all, keeping `#/` clean.
 * Each change is also saved in this browser ("ro-home-view"): a key the address
 * lacks comes from that saved choice, else the default; Clear forgets it.
 */

export type SortKey = "newest" | "suspicious" | "winnings" | "accounts" | "volume" | "added";

export const DEFAULT_SORT: SortKey = "newest";

export const SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "suspicious", label: "Most suspicious" },
  { value: "winnings", label: "Flagged winnings" },
  { value: "accounts", label: "Flagged accounts" },
  { value: "volume", label: "Volume" },
  { value: "added", label: "Order added" },
];

const SORT_KEYS = new Set<string>(SORT_OPTIONS.map((o) => o.value));

const isSortKey = (s: unknown): s is SortKey => typeof s === "string" && SORT_KEYS.has(s);

/** `?sort=` → a sort key; absent or unknown is the default (Newest). */
export const parseSort = (s: string | undefined): SortKey => (isSortKey(s) ? s : DEFAULT_SORT);

/* ── Filters ─────────────────────────────────────────────────────────────── */

export type ResolvedFilter = "any" | "yes" | "no";

export interface MarketFilters {
  resolved: ResolvedFilter;
  /** Only markets with at least one flagged wallet. */
  flagged: boolean;
}

export const RESOLVED_OPTIONS: { value: ResolvedFilter; label: string }[] = [
  { value: "any", label: "Any" },
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
];

export const parseResolved = (s: string | undefined): ResolvedFilter => (s === "yes" || s === "no" ? s : "any");

export const parseFlagged = (s: string | undefined): boolean => s === "1";

const hasFlagged = (m: MarketIndexEntry) => (m.flaggedAccounts ?? 0) > 0;

export function filterMarkets(markets: MarketIndexEntry[], f: MarketFilters): MarketIndexEntry[] {
  return markets.filter((m) => {
    if (f.resolved !== "any" && (m.correctOutcome ?? "").toLowerCase() !== f.resolved) return false;
    if (f.flagged && !hasFlagged(m)) return false;
    return true;
  });
}

/** True when neither a sort nor a filter is active (the plain home). */
export const isDefaultView = (sort: SortKey, f: MarketFilters) => sort === DEFAULT_SORT && f.resolved === "any" && !f.flagged;

/* ── Sort ────────────────────────────────────────────────────────────────── */

/** "How suspicious": the Flagged capital figure the cards show (flagged accounts' share of whale capital). */
const suspicion = (m: MarketIndexEntry): number | null => m.pctSuspicious;

/** The number a market is ranked by under `key`; null sorts last (and never under Order added). */
function sortValue(m: MarketIndexEntry, key: SortKey): number | null {
  switch (key) {
    case "added":
      return null;
    case "suspicious":
      return suspicion(m);
    case "winnings":
      return m.flaggedWinnings;
    case "accounts":
      return m.flaggedAccounts;
    case "volume":
      return m.totalVolume;
    case "newest":
      return m.end;
  }
}

/** Descending by the sort value; nulls last; ties keep the index's order, the order added (Array.sort is stable). */
export function sortMarkets(markets: MarketIndexEntry[], key: SortKey): MarketIndexEntry[] {
  if (key === "added") return [...markets];
  return [...markets].sort((a, b) => {
    const va = sortValue(a, key);
    const vb = sortValue(b, key);
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    return vb - va;
  });
}

/* ── The view shown: the address, else the saved choice, else the default ── */

/** The home's whole view: its sort and both filters. */
export interface HomeView extends MarketFilters {
  sort: SortKey;
}

export const DEFAULT_VIEW: HomeView = { sort: DEFAULT_SORT, resolved: "any", flagged: false };

const VIEW_KEY = "ro-home-view";

/** The choice last saved in this visit; stands in while storage is blocked. */
let lastSaved: HomeView | null = null;

/** The visitor's saved choice in this browser; null when there is none. */
export function readSavedView(): HomeView | null {
  try {
    const raw = window.localStorage.getItem(VIEW_KEY);
    if (!raw) return lastSaved; // nothing saved, or a browser that reads but refuses to save: this visit's choice
    const v = JSON.parse(raw) as Partial<HomeView>;
    return { sort: parseSort(v.sort), resolved: parseResolved(v.resolved), flagged: v.flagged === true };
  } catch {
    /* storage blocked (or a copy that no longer reads): this visit's choice, if any */
  }
  return lastSaved;
}

/** Saves `v` as the visitor's choice and returns it; the default view forgets the saved choice instead (null). */
export function saveView(v: HomeView): HomeView | null {
  lastSaved = isDefaultView(v.sort, v) ? null : v;
  try {
    if (lastSaved) window.localStorage.setItem(VIEW_KEY, JSON.stringify(lastSaved));
    else window.localStorage.removeItem(VIEW_KEY);
  } catch {
    /* storage blocked: the choice lasts for this visit only */
  }
  return lastSaved;
}

/** Each of the three from the address when it carries that key, else from the saved choice, else the default. */
export function viewFrom(query: Query, saved: HomeView | null): HomeView {
  const base = saved ?? DEFAULT_VIEW;
  return {
    sort: query.sort != null ? parseSort(query.sort) : base.sort,
    resolved: query.resolved != null ? parseResolved(query.resolved) : base.resolved,
    flagged: query.flagged != null ? parseFlagged(query.flagged) : base.flagged,
  };
}

/** The address keys for a view: its non-default values; the defaults' keys are removed (the default view is `#/`). */
export const viewQuery = (v: HomeView) => ({
  sort: v.sort === DEFAULT_SORT ? null : v.sort,
  resolved: v.resolved === "any" ? null : v.resolved,
  flagged: v.flagged ? "1" : null,
});
