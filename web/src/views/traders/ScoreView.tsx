import { useMemo, useRef, type CSSProperties } from "react";
import type { MarketData, RubricBand, RubricDisplay, TraderCategory, TradersData } from "../../types";
import { DataTable, Explainer, Finding, keyStyle } from "../../components/ui";
import { fmtInt, fmtPct, fmtUSD } from "../../lib/format";
import { useRoom, useViewportHeight } from "../../lib/useSize";
import { useMedia } from "../timeline/hooks";
import { whaleKeys } from "../travel";
import { computeGroupSummary, groupOf, type ChartCard } from "./groups";
import { bandColor, bandGrouping, countedQuestions, flaggedFrom, hasSpectrum, spectrumData, spectrumGuide, startingBands } from "./spectrum";
import { PinCard, WalletTipBody, scoreText } from "./ScoreCard";
import { CategoryKey } from "./TraderCard";
import { CARDS_CHROME, Charts, GroupsKey, useLinkedCharts } from "./Charts";
import { SpectrumStrip } from "./SpectrumStrip";
import "./traders.css";
import "./score.css";

/**
 * The Insider score tab: every scored whale placed by the wallet rubric's
 * score. What it found, the score strip, the score constellation (rings at the
 * band cut-offs), the band treemap and, at the foot, how the score is made;
 * every label, band, colour and question comes from the page's `traders.rubric`.
 */
export function ScoreView({ market }: { market: MarketData }) {
  const t = market.traders;
  if (!hasSpectrum(t)) return null;
  // Fresh view state (hidden bands, pins, zoom) per market.
  return <ScoreBody key={market.name} data={t} />;
}

/** px, at least and at most, of the strip and of the cards' charts, which share what the first screen leaves them. */
const STRIP = [122, 215];
const CHARTS = [260, 560];

function ScoreBody({ data }: { data: TradersData & { rubric: RubricDisplay } }) {
  const rubric = data.rubric;
  const view = useMemo(() => spectrumData(data), [data]);
  const grouping = useMemo(() => bandGrouping(rubric, view.traders), [rubric, view]);
  const summary = useMemo(() => computeGroupSummary(view, grouping), [view, grouping]);
  const guide = useMemo(() => spectrumGuide(rubric), [rubric]);
  const card = useMemo<ChartCard>(
    () => ({
      TipBody: (p) => <WalletTipBody {...p} rubric={rubric} />,
      PinCard: (p) => <PinCard {...p} rubric={rubric} />,
    }),
    [rubric],
  );
  const linked = useLinkedCharts(view, grouping);
  const keys = useMemo(() => whaleKeys(view.traders, (t) => t.position), [view]);
  const from = flaggedFrom(rubric);

  const wide = useMedia("(min-width: 1012px)"); // the cards stand side by side, and the scale's row holds the band names
  const strip = useRef<HTMLDivElement>(null);
  const room = useRoom(strip, 16 + CARDS_CHROME, STRIP[0] + CHARTS[0], STRIP[1] + CHARTS[1]);
  const stripHeight = Math.min(STRIP[1], Math.round(room * 0.32));
  const stacked = Math.min(CHARTS[1], Math.max(360, useViewportHeight() - 354)); // one card on a screen, as on Flagged traders

  // The three charts for screen readers: every scored account as a row, highest score first.
  const dataTable = useMemo(() => {
    const total = summary.totalVolume;
    const rows = view.traders
      .map((t, row) => ({ t, band: groupOf(grouping, row).label }))
      .sort((a, b) => (b.t.spectrum?.score ?? 0) - (a.t.spectrum?.score ?? 0) || b.t.position - a.t.position)
      .map(({ t, band }) => ({
        key: t.id,
        cells: [t.id, band, t.spectrum ? scoreText(t.spectrum.score) : "—", fmtUSD(t.position), fmtPct(total > 0 ? (t.position / total) * 100 : 0)],
      }));
    return (
      <DataTable
        caption={`Whale accounts, highest ${rubric.name} first (${fmtInt(rows.length)})`}
        columns={["Account", "Band", `${rubric.name} out of ${rubric.scale[1]}`, "Position", "Share of whale stake"]}
        rows={rows}
      />
    );
  }, [view, grouping, summary, rubric]);

  return (
    <div className="traders">
      <div className="ro-toolbar">
        <Finding
          flagged={summary.flaggedAccounts}
          total={summary.totalWhales}
          pct={summary.pctSuspicious}
          usd={summary.suspiciousVolume}
          says={{ one: `scores ${from} or more`, many: `score ${from} or more`, not: `scores under ${from}` }}
        />
        {!wide && <GroupsKey grouping={grouping} linked={linked} />}
      </div>
      <div ref={strip}>
        <SpectrumStrip
          data={view}
          rubric={rubric}
          grouping={grouping}
          hidden={linked.hidden}
          focus={linked.focus}
          onFocus={linked.onFocus}
          onLeave={linked.onLeave.spectrum}
          pin={linked.pin}
          onPin={linked.onPin}
          restRows={linked.restRows}
          walletRows={linked.walletRows}
          keys={keys}
          height={wide ? stripHeight : undefined}
          onToggle={linked.onToggle}
          onPoint={linked.onPoint}
        />
      </div>
      <Charts
        data={view}
        grouping={grouping}
        guide={guide}
        rubric={rubric}
        card={card}
        linked={linked}
        totalVolume={summary.totalVolume}
        constellation={["Score constellation", "Nearer the core scores higher"]}
        treemap={["Capital by band", "Area is the size of the bet"]}
        height={wide ? room - stripHeight : stacked}
      />
      {dataTable}
      {rubric.about && <About rubric={rubric} title={rubric.about.heading} />}
    </div>
  );
}

/** How the score is made, last on the tab: what raises it, what it means, where an account starts. */
function About({ rubric, title }: { rubric: RubricDisplay; title: string }) {
  const asked = countedQuestions(rubric);
  const starts = startingBands(rubric);
  return (
    <Explainer title={title} className="tr-about">
      <p>Gemini, an AI, reads each whale’s record for signs of insider trading and answers these questions.</p>
      <div className="tr-about-cols">
        <section>
          <h3>What raises the score</h3>
          <ul className="tr-weights">
            {asked.map((q, i) => (
              <li key={q.id}>
                <span className="tr-weight-name">{q.label}</span>
                <span className="tr-weight-bar" style={{ width: `${(q.weight / asked[0].weight) * 100}%`, "--i": i } as CSSProperties} />
                <span className="tr-weight-n tabular">{fmtPct(q.weight * 100, 0)}</span>
                {q.levels && (
                  <span className="tr-weight-ends">
                    {q.levels[0]} <span role="img" aria-label="to">→</span> {q.levels[q.levels.length - 1].replace(" the news", " it")}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h3>What a score means</h3>
          <ul className="tr-scale">
            {rubric.bands.map((b) => (
              <li key={b.id} style={keyStyle(bandColor(b))}>
                <span className="tabular">
                  {b.min}–{b.max}
                </span>
                <b>{b.label}</b>
              </li>
            ))}
          </ul>
        </section>
        {starts && (
          <section>
            <h3>Where an account starts</h3>
            <ul className="tr-starts">
              <Start mark="normal" label="No flag" band={rubric.bands[0]} />
              <Start mark="newAccount" label="One flag" names="New account or Concentration" band={starts[0]} />
              <Start mark="critical" label="Both flags" names="Critical" band={starts[1]} />
            </ul>
            <p>A flag counts here once the account’s full history confirms it.</p>
          </section>
        )}
      </div>
    </Explainer>
  );
}

function Start({ mark, label, names, band }: { mark: TraderCategory; label: string; names?: string; band: RubricBand }) {
  return (
    <li>
      <CategoryKey category={mark} />
      <span>
        {label}
        {names && <small>{names}</small>}
      </span>
      <span className="tr-starts-at" style={keyStyle(bandColor(band))}>
        <span className="tabular">{band.min}</span> <b>{band.label}</b>
      </span>
    </li>
  );
}
