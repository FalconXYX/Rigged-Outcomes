// Category names and chart helpers for the trader tabs (port of VisualizeInsiders.py).
//
// This module must stay runnable under Node's type stripping: type-only
// imports, no enums / namespaces / parameter properties, no runtime imports.

import type { Trader, TraderCategory, TradersData } from "../../types";

/** Draw / legend / treemap order — the Dash app's `cat_colors` dict order. */
export const CATEGORY_ORDER: readonly TraderCategory[] = ["normal", "newAccount", "concentration", "critical"];

/** Wallets shown per category in the treemap (`cat_df.nlargest(15, ...)`). */
export const TOP_N = 15;

/* ── Summary (the finding) ──────────────────────────────────────────── */

export interface TraderSummary {
  totalVolume: number;
  suspiciousVolume: number;
  /** Percent 0–100. */
  pctSuspicious: number;
  totalWhales: number;
  flaggedAccounts: number;
}

/* ── Category names ─────────────────────────────────────────────────── */

export interface CategoryName {
  /** Legend / pinned-card label, e.g. "New account (≤10 prior trades)". */
  label: string;
  /** Compact label for tight treemap headers, e.g. "New account". */
  short: string;
}

/** 80 → "80", 80.5 → "80.5" */
export function fmtThreshold(v: number): string {
  return Number.isInteger(v) ? String(v) : String(Number(v.toFixed(2)));
}

/** Labels derived from the exported thresholds (is_first_x: ≤ firstX; Is_percent: ≥ percentVolume). */
export function categoryNames(th: TradersData["thresholds"]): Record<TraderCategory, CategoryName> {
  return {
    normal: { label: "Normal whale", short: "Normal" },
    newAccount: { label: `New account (≤${fmtThreshold(th.firstX)} prior trades)`, short: "New account" },
    concentration: {
      label: `Concentration (≥${fmtThreshold(th.percentVolume)}% of earlier trades)`,
      short: "Concentration",
    },
    critical: { label: "Both flags (critical)", short: "Critical" },
  };
}

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});

/** $12,345 */
export function formatUSD(v: number): string {
  return usd.format(v);
}

/** pandas nlargest(n, col) with keep="first": stable sort by value desc. Returns row indices. */
export function topByPosition(traders: readonly Trader[], rows: readonly number[], n: number): number[] {
  return [...rows].sort((a, b) => traders[b].position - traders[a].position || a - b).slice(0, n);
}

/** Every row index per wallet address (a wallet can hold several whale positions). */
export function rowsByWallet(t: TradersData): Map<string, number[]> {
  const out = new Map<string, number[]>();
  t.traders.forEach((tr, i) => {
    const list = out.get(tr.id);
    if (list) list.push(i);
    else out.set(tr.id, [i]);
  });
  return out;
}

/* ── Constellation helpers (fig_threat_constellation) ──────────────── */

/** Marker diameter in px: 8 + 40·√(position / max), with the 40 optionally scaled to the chart. */
export function markerDiameter(position: number, maxPosition: number, spread = 40): number {
  const f = maxPosition > 0 ? Math.sqrt(Math.max(0, position) / maxPosition) : 0;
  return 8 + spread * f;
}

/** Guide-ring radius (data units) for a risk score: base_radius = 110 − risk_score. */
export const ringRadius = (risk: number) => 110 - risk;

/* ── Pinned wallet (shared by the charts) ──────────────────────────── */

export interface Pin {
  /** Row index into TradersData.traders. */
  row: number;
  source: "constellation" | "treemap";
}
