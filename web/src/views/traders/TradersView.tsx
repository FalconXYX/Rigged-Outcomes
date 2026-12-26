import { useCallback, useEffect, useMemo, useState, type CSSProperties } from "react";
import { Button, Tooltip } from "@primer/react";
import { ChevronRightIcon } from "@primer/octicons-react";
import type { MarketData, TraderCategory, TradersData } from "../../types";
import { DataTable, StatTile } from "../../components/ui";
import { fmtInt, fmtPct, fmtUSD } from "../../lib/format";
import { CATEGORY_ORDER, TOP_N, categoryNames, fmtThreshold, rowsByWallet, type CategoryName } from "./model";
import {
  buildGroupTreemap,
  categoryGrouping,
  categoryGuide,
  computeGroupSummary,
  countByGroup,
  restRowsByGroup,
  sameFocus,
  type ChartCard,
  type Focus,
  type FocusSource,
  type Group,
  type Pin,
} from "./groups";
import { useViewportHeight } from "../../lib/useSize";
import { ZOOM_MOD, useEscape } from "./paint";
import { CategoryKey, PinCard, WalletTipBody } from "./TraderCard";
import { GroupKey } from "./ScoreCard";
import { Constellation } from "./Constellation";
import { Treemap } from "./Treemap";
import "./traders.css";

export function TradersView({ market }: { market: MarketData }) {
  if (!market.traders || market.traders.traders.length === 0) {
    return (
      <div className="traders">
        <div className="card tr-empty">
          <svg width="40" height="40" viewBox="0 0 40 40" aria-hidden>
            <circle cx="20" cy="20" r="17" className="tr-empty-ring" />
            <circle cx="20" cy="20" r="9" className="tr-empty-ring" />
            <circle cx="20" cy="20" r="2.5" className="tr-empty-dot" />
          </svg>
          <h2>No trader analysis for this market yet</h2>
          <p>No wallet bet enough on the winning side to count as a whale, so there are no traders to score.</p>
        </div>
      </div>
    );
  }
  // Fresh view state (hidden categories, pins, zoom) per market.
  return <TradersBody key={market.name} data={market.traders} />;
}

/** The one chrome hue on this view: flagged keys and the pull-quote rule. */
const CRITICAL = "var(--c-critical)";
const keyed = (color: string) => ({ "--key": color }) as CSSProperties;

/**
 * Everything on screen besides the chart itself when the view is scrolled to
 * the stat strip: sticky header, stats, summary, card chrome and a little air.
 * The charts take the rest, so the whole view fits one screen. Measured on usiran at 1440×900: 387 px of chrome
 * with the stat strip under the header, plus 25 px of air below the cards.
 */
const CHROME_H = 412;
const CHART_MIN = 360;
const CHART_MAX = 560;

function TradersBody({ data }: { data: TradersData }) {
  const names = useMemo(() => categoryNames(data.thresholds), [data]);
  const grouping = useMemo(() => categoryGrouping(names, data.traders), [names, data]);
  const summary = useMemo(() => computeGroupSummary(data, grouping), [data, grouping]);
  const counts = useMemo(() => countByGroup(grouping), [grouping]);
  const card = useMemo<ChartCard>(
    () => ({
      TipBody: (p) => <WalletTipBody {...p} names={names} />,
      PinCard: (p) => <PinCard {...p} names={names} />,
    }),
    [names],
  );

  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set());
  const [focus, setFocus] = useState<Focus>(null);
  const [pin, setPin] = useState<Pin | null>(null);
  const [zoomCat, setZoomCat] = useState<string | null>(null);
  const viewportH = useViewportHeight();

  const tree = useMemo(() => buildGroupTreemap(data, grouping, hidden), [data, grouping, hidden]);
  const restRows = useMemo(() => restRowsByGroup(tree), [tree]);
  const walletRows = useMemo(() => rowsByWallet(data), [data]);

  const updateFocus = useCallback((f: Focus) => setFocus((prev) => (sameFocus(prev, f) ? prev : f)), []);
  const leaveFrom = useCallback((src: FocusSource) => setFocus((prev) => (prev?.source === src ? null : prev)), []);
  const leaveConstellation = useCallback(() => leaveFrom("constellation"), [leaveFrom]);
  const leaveTreemap = useCallback(() => leaveFrom("treemap"), [leaveFrom]);
  const leaveLegend = useCallback(() => leaveFrom("legend"), [leaveFrom]);

  useEscape(useCallback(() => setPin(null), []));

  // A pinned card is a popover: a click anywhere outside it and the chart
  // canvases closes it. (Clicks on a chart are handled there — a mark
  // toggles its pin, empty space clears it.) "click", not "pointerdown", so
  // a touch that scrolls the page leaves a docked card open.
  useEffect(() => {
    if (!pin) return;
    const onClick = (e: MouseEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      if (el?.closest(".tr-pin, .ro-pop, .tr-svg, .tr-zoom")) return;
      setPin(null);
    };
    document.addEventListener("click", onClick);
    return () => document.removeEventListener("click", onClick);
  }, [pin]);

  const toggle = (c: TraderCategory) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(c)) next.delete(c);
      else next.add(c);
      return next;
    });

  // Both charts for screen readers: every whale wallet as a row.
  const dataTable = useMemo(() => {
    const total = summary.totalVolume;
    const rows = [...data.traders]
      .sort((a, b) => b.position - a.position)
      .map((t) => ({
        key: t.id,
        cells: [
          t.id,
          names[t.category].label,
          fmtUSD(t.position),
          fmtPct(total > 0 ? (t.position / total) * 100 : 0),
          fmtInt(t.priorBets),
          fmtPct(t.concentration),
          t.riskScore.toFixed(1),
        ],
      }));
    return (
      <DataTable
        caption={`Whale wallets, largest position first (${fmtInt(rows.length)})`}
        columns={["Wallet", "Category", "Position", "Share of whale stake", "Prior bets", "Portfolio concentration", "Risk score out of 100"]}
        rows={rows}
      />
    );
  }, [data, names, summary]);

  const firstX = fmtThreshold(data.thresholds.firstX);
  const pctVol = fmtThreshold(data.thresholds.percentVolume);
  const zoomed = zoomCat ? tree.children.find((c) => c.category === zoomCat) : undefined;
  const zoomGroup = zoomCat ? grouping.byId.get(zoomCat) : undefined;
  const chartH = Math.round(Math.min(CHART_MAX, Math.max(CHART_MIN, viewportH - CHROME_H)));

  return (
    <div className="traders">
      <div className="stat-strip">
        <StatTile label="Whale volume" value={fmtUSD(summary.totalVolume)} hint="Sum of every whale's position in this market" />
        <StatTile label="Flagged volume" value={fmtUSD(summary.suspiciousVolume)} color={CRITICAL} hint="Volume held by flagged accounts" />
        <StatTile
          label="Flagged capital"
          value={fmtPct(summary.pctSuspicious)}
          color={CRITICAL}
          emphasis
          hint="Share of whale capital held by flagged accounts (flagged volume ÷ whale volume)"
        />
        <StatTile label="Whales" value={fmtInt(summary.totalWhales)} />
        <StatTile label="Flagged accounts" value={fmtInt(summary.flaggedAccounts)} color={CRITICAL} hint="Wallets matching one or both flags" />
      </div>

      <section className="tr-narrative" aria-label="Summary">
        {summary.flaggedAccounts === 0 ? (
          <p className="tr-lead">
            {summary.totalWhales === 1 ? (
              <>The only whale here doesn’t match either flag.</>
            ) : (
              <>
                None of the <span className="tabular">{fmtInt(summary.totalWhales)}</span> whales here match either flag.
              </>
            )}
          </p>
        ) : summary.pctSuspicious < 10 ? (
          <p className="tr-lead">
            <span className="tabular">{fmtPct(summary.pctSuspicious)}</span> of whale capital (
            <span className="tabular">{fmtUSD(summary.suspiciousVolume)}</span>) sits with flagged
            accounts.
          </p>
        ) : (
          <>
            <p className="tr-lead">
              A large share of the whale capital sits with flagged accounts.
            </p>
            {/* the flag rule in words (scrape_insiders.analyze_whale): at most firstX trades before the account's first
                trade here, or this position at least pctVol% of everything it had staked by then */}
            <p className="tr-callout rule-key" style={keyed(CRITICAL)}>
              <strong className="tabular">{fmtPct(summary.pctSuspicious)}</strong> of whale capital (
              <strong className="tabular">{fmtUSD(summary.suspiciousVolume)}</strong>) is held by accounts that had made{" "}
              <span className="tabular">{firstX}</span> or fewer trades before their first bet here, or that put{" "}
              <span className="tabular">{pctVol}%</span> or more of their money into this market.
            </p>
          </>
        )}
        {/* The rule in one line, beside the category key both charts share; the thresholds come from the export. */}
        <div className="tr-keyrow">
          <p className="tr-def">
            Flagged: <span className="tabular">≤{firstX}</span> prior trades, or <span className="tabular">≥{pctVol}%</span> of
            lifetime volume in this market.
          </p>
          <CategoryLegend
            noun={grouping.noun}
            names={names}
            counts={counts}
            hidden={hidden}
            onToggle={toggle}
            onHover={(c) => (c ? updateFocus({ kind: "category", category: c, source: "legend" }) : leaveLegend())}
          />
        </div>
      </section>

      <div className="tr-charts">
        <section className="card card-pad tr-card" aria-labelledby="tr-constellation-title">
          <header className="tr-card-head">
            <div className="tr-card-title">
              <h2 id="tr-constellation-title">Threat constellation</h2>
              <p className="tr-hint">
                <span className="tr-hint-fine">{ZOOM_MOD} + scroll to zoom · drag to pan · click to pin</span>
                <span className="tr-hint-coarse">Pinch to zoom · tap to pin</span>
              </p>
            </div>
            <p className="tr-card-desc">Nearer the core is riskier · size is position · colour is category</p>
          </header>
          <Constellation
            data={data}
            grouping={grouping}
            guide={categoryGuide}
            card={card}
            hidden={hidden}
            focus={focus}
            onFocus={updateFocus}
            onLeave={leaveConstellation}
            pin={pin}
            onPin={setPin}
            restRows={restRows}
            walletRows={walletRows}
            totalVolume={summary.totalVolume}
            maxHeight={chartH}
          />
        </section>

        <section className="card card-pad tr-card" aria-labelledby="tr-treemap-title">
          <header className="tr-card-head">
            <div className="tr-card-title">
              <h2 id="tr-treemap-title">Capital concentration</h2>
              {/* Zoomed into a category, the hint gives way to the breadcrumb back out. */}
              {zoomGroup && zoomed ? (
                <TreemapCrumbs group={zoomGroup} value={zoomed.value} pct={zoomed.pctOfTotal} onBack={() => setZoomCat(null)} />
              ) : (
                <p className="tr-hint">
                  <span className="tr-hint-fine">Click a category to zoom · click a wallet to pin</span>
                  <span className="tr-hint-coarse">Tap a category to zoom · tap a wallet to pin</span>
                </p>
              )}
            </div>
            <p className="tr-card-desc">
              Area is position · colour is category · the top <span className="tabular">{TOP_N}</span> per category named
            </p>
          </header>
          <Treemap
            data={data}
            tree={tree}
            grouping={grouping}
            card={card}
            focus={focus}
            onFocus={updateFocus}
            onLeave={leaveTreemap}
            pin={pin}
            onPin={setPin}
            zoomCat={zoomCat}
            onZoom={setZoomCat}
            walletRows={walletRows}
            maxHeight={chartH}
          />
        </section>
      </div>
      {dataTable}
    </div>
  );
}

/**
 * The treemap's way back once zoomed: "All whales", the current level and its share.
 */
export function TreemapCrumbs({ group, value, pct, onBack }: { group: Group; value: number; pct: number; onBack: () => void }) {
  return (
    <div className="tr-crumbs-row">
      <nav className="tr-crumbs" aria-label="Treemap level">
        <Button variant="invisible" size="small" className="tr-crumb-back" onClick={onBack}>
          All whales
        </Button>
        <ChevronRightIcon size={12} className="tr-crumb-sep" />
        <span className="tr-crumb-current" aria-current="location">
          <GroupKey group={group} />
          <span className="tr-crumb-label">{group.label}</span>
        </span>
      </nav>
      <span className="tr-crumbs-meta tabular">
        {fmtUSD(value)} · {fmtPct(pct)} of stake
      </span>
    </div>
  );
}

/** Category toggles under their label: the key dot, the short name and a count; hovering lights both charts. */
function CategoryLegend({
  noun,
  names,
  counts,
  hidden,
  onToggle,
  onHover,
}: {
  noun: string;
  names: Record<TraderCategory, CategoryName>;
  counts: ReadonlyMap<string, number>;
  hidden: ReadonlySet<string>;
  onToggle: (c: TraderCategory) => void;
  onHover: (c: TraderCategory | null) => void;
}) {
  const present = CATEGORY_ORDER.filter((c) => (counts.get(c) ?? 0) > 0);
  return (
    <div className="tr-legend-group">
      <span className="tr-legend-label" id="tr-legend-label">
        Wallets per {noun}
      </span>
      <ul className="legend tr-legend" aria-labelledby="tr-legend-label">
        {present.map((c) => {
          const off = hidden.has(c);
          return (
            <li key={c}>
              <Tooltip text={off ? `Show ${names[c].label}` : `Hide ${names[c].label}`} type="description">
                <button
                  type="button"
                  className={`legend-item keyed${off ? " off" : ""}`}
                  aria-pressed={!off}
                  onClick={() => {
                    onToggle(c);
                    onHover(off ? c : null);
                  }}
                  onPointerEnter={() => !off && onHover(c)}
                  onPointerLeave={() => onHover(null)}
                  onFocus={() => !off && onHover(c)}
                  onBlur={() => onHover(null)}
                >
                  <CategoryKey category={c} />
                  {names[c].short}
                  <span className="tr-legend-count tabular">{fmtInt(counts.get(c) ?? 0)}</span>
                </button>
              </Tooltip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
