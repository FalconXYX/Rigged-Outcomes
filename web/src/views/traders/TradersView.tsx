import { useMemo, useRef } from "react";
import type { MarketData, TradersData } from "../../types";
import { DataTable, Finding, Info } from "../../components/ui";
import { fmtInt, fmtPct, fmtUSD } from "../../lib/format";
import { useRoom } from "../../lib/useSize";
import { whaleKeys } from "../travel";
import { categoryNames, fmtThreshold } from "./model";
import { categoryGrouping, categoryGuide, computeGroupSummary, type ChartCard } from "./groups";
import { CategoryKey, PinCard, WalletTipBody } from "./TraderCard";
import { CARDS_CHROME, Charts, GroupsKey, useLinkedCharts } from "./Charts";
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

/** The Flagged traders tab: what it found and the key both charts share, then the charts. */
function TradersBody({ data }: { data: TradersData }) {
  const names = useMemo(() => categoryNames(data.thresholds), [data]);
  const grouping = useMemo(() => categoryGrouping(names, data.traders), [names, data]);
  const summary = useMemo(() => computeGroupSummary(data, grouping), [data, grouping]);
  const card = useMemo<ChartCard>(
    () => ({
      TipBody: (p) => <WalletTipBody {...p} names={names} />,
      PinCard: (p) => <PinCard {...p} names={names} />,
    }),
    [names],
  );
  const linked = useLinkedCharts(data, grouping);
  const keys = useMemo(() => whaleKeys(data.traders, (t) => t.position), [data]);
  const charts = useRef<HTMLDivElement>(null);
  const height = useRoom(charts, CARDS_CHROME, 360);

  // Both charts for screen readers: every whale account as a row.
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
        caption={`Whale accounts, largest position first (${fmtInt(rows.length)})`}
        columns={["Account", "Category", "Position", "Share of whale stake", "Prior bets", "Portfolio concentration", "Risk score out of 100"]}
        rows={rows}
      />
    );
  }, [data, names, summary]);

  return (
    <div className="traders">
      <div className="ro-toolbar">
        <Finding
          flagged={summary.flaggedAccounts}
          total={summary.totalWhales}
          pct={summary.pctSuspicious}
          usd={summary.suspiciousVolume}
          says={{ one: "is flagged", many: "are flagged", not: "is not flagged" }}
        >
          <Info title="What flagged means">
            <dl className="ro-defs">
              <dt>
                <CategoryKey category="newAccount" />
                New account
              </dt>
              <dd>{fmtThreshold(data.thresholds.firstX)} or fewer trades before the first bet here</dd>
              <dt>
                <CategoryKey category="concentration" />
                Concentration
              </dt>
              <dd>{fmtThreshold(data.thresholds.percentVolume)}% or more of lifetime volume in this market</dd>
              <dt>
                <CategoryKey category="critical" />
                Critical
              </dt>
              <dd>Both</dd>
            </dl>
          </Info>
        </Finding>
        <GroupsKey grouping={grouping} linked={linked} />
      </div>
      <Charts
        ref={charts}
        data={data}
        grouping={grouping}
        guide={categoryGuide}
        card={card}
        linked={linked}
        totalVolume={summary.totalVolume}
        constellation={["Threat constellation", "Nearer the core is riskier"]}
        treemap={["Capital concentration", "Area is the size of the bet"]}
        keys={keys}
        height={height}
      />
      {dataTable}
    </div>
  );
}
