import { useEffect, useMemo, useRef } from "react";
import type { TimelineData } from "../../types";
import { Info, Stat, StatGroup } from "../../components/ui";
import { WhoIcon } from "../../components/who";
import { announce } from "../../lib/announce";
import { fmtInt, fmtPct, fmtT, fmtUSD } from "../../lib/format";
import { useSettled, useTweened } from "./hooks";
import { computeTimelineStats } from "./stats";

/** Counts to its new value when the span changes. */
function Count({ value, format }: { value: number; format: (v: number) => string }) {
  const [v] = useTweened([value]);
  return <>{format(v)}</>;
}

/** Feb 26, 04:32 */
const moment = (t: number) => fmtT(t).replace(" · ", ", ").replace(" ET", "");

/** The figures of a span of the market, named by its first and last moment; null is the whole market. */
export function Figures({ tl, span }: { tl: TimelineData; span: { start: number; end: number } | null }) {
  const stats = useMemo(() => computeTimelineStats(tl, span), [tl, span]);
  const name = span ? `${moment(span.start)} – ${moment(span.end)}` : "Whole market";
  const threshold = fmtUSD(tl.threshold);

  // a screen reader hears the span the figures now cover, once a zoom has come to rest
  const rest = useSettled(name, 400);
  const said = useRef(rest);
  useEffect(() => {
    if (said.current === rest) return;
    said.current = rest;
    announce(rest);
  }, [rest]);

  return (
    <div className="tl-stats" role="group" aria-label="Figures">
      <StatGroup title={name}>
        <Stat label="Total volume">
          <Count value={stats.totalVolume} format={fmtUSD} />
        </Stat>
      </StatGroup>
      <StatGroup
        title={`Whales, ${threshold} and up`}
        mark={<WhoIcon who="whale" />}
        info={
          <Info title="What the figures mean">
            <dl className="ro-defs">
              <dt>Whale</dt>
              <dd>A winning bet of {threshold} or more</dd>
              <dt>Volume</dt>
              <dd>What the bets cost</dd>
              <dt>Share of volume</dt>
              <dd>Whale volume out of total volume</dd>
              <dt>Winnings</dt>
              <dd>Net profit</dd>
              <dt>Share of winnings</dt>
              <dd>Out of every winning bet’s net profit</dd>
            </dl>
          </Info>
        }
      >
        <Stat label="Volume">
          <Count value={stats.whaleVolume} format={fmtUSD} />
        </Stat>
        <Stat label="Share of volume">
          <Count value={stats.whaleSharePct} format={fmtPct} />
        </Stat>
        <Stat label="Bettors">
          <Count value={stats.whaleCount} format={fmtInt} />
        </Stat>
        <Stat label="Winnings">
          <Count value={stats.whaleWinnings} format={fmtUSD} />
        </Stat>
        <Stat label="Share of winnings">
          <Count value={stats.whaleWinPct} format={fmtPct} />
        </Stat>
      </StatGroup>
      <StatGroup title="Crowd" mark={<WhoIcon who="person" />}>
        <Stat label="Volume">
          <Count value={stats.crowdVolume} format={fmtUSD} />
        </Stat>
        <Stat label="Bettors">
          <Count value={stats.crowdCount} format={fmtInt} />
        </Stat>
        <Stat label="Average bet">
          <Count value={stats.crowdAvgBet} format={fmtUSD} />
        </Stat>
      </StatGroup>
    </div>
  );
}
