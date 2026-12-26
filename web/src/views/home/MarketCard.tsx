import { useEffect, useState, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import { SkeletonBox } from "@primer/react";
import { BriefcaseIcon, CpuIcon, DeviceCameraVideoIcon, GlobeIcon, LawIcon, type Icon } from "@primer/octicons-react";
import * as d3 from "d3";
import type { MarketIndexEntry, Topic } from "../../types";
import { ResolvedChip, moved } from "../../components/ui";
import { RingMark, WhoIcon, type Who } from "../../components/who";
import { fmtInt, fmtOdds, fmtPct, fmtSpan, fmtUSDCompact, smartQuotes } from "../../lib/format";
import { href } from "../../lib/router";
import { FlagMix } from "./FlagMix";
import { MiniChart, atOdds, bold, onNo } from "./MiniChart";
import { TOPICS } from "./ranking";
import type { Series } from "./reading";

const TOPIC_ICON: Record<Topic, Icon> = {
  world: GlobeIcon,
  politics: LawIcon,
  business: BriefcaseIcon,
  tech: CpuIcon,
  culture: DeviceCameraVideoIcon,
};

/* ── What a card answers to a key ─────────────────────────────────────── */

const biggest = (m: MarketIndexEntry) => d3.greatest(m.preview.whales, (w) => w.v);

/** The answer, with its figures between asterisks; null where the market has none. */
function answer(m: MarketIndexEntry, s: Series): string | null {
  const { whales, odds, crowd } = m.preview;
  switch (s) {
    case "whale": {
      const top = biggest(m);
      return top ? `Biggest bet *${fmtUSDCompact(top.v)}*${onNo(m)}${atOdds(top)}` : null;
    }
    case "odds":
      // the line's ends are the market's own from the same rebuild that gives its bets their odds
      if (!odds.length || whales.some((w) => w.odds === undefined)) return null;
      return `*${fmtOdds(odds[0][1])}* to *${fmtOdds(odds[odds.length - 1][1])}*`;
    case "crowd":
      return `*${fmtUSDCompact(d3.sum(crowd, (c) => c[1]))}* from the crowd`;
    case "hi": {
      const n = whales.filter((w) => w.hi).length;
      return n ? `*${n}* highlighted ${n === 1 ? "user" : "users"}` : null;
    }
  }
}

/** The mark before an answer: the biggest bet's own, in its dot's colour, or the key's. */
function AnswerMark({ m, s }: { m: MarketIndexEntry; s: Series }) {
  switch (s) {
    case "whale": {
      const flag = biggest(m)?.flag;
      return <WhoIcon who={flag ? "spy" : "whale"} color={flag === 1 ? "var(--look-flag)" : undefined} />;
    }
    case "odds":
      return (
        <svg width="14" height="12" viewBox="0 0 14 12" aria-hidden>
          <path className="mt-odds" d="M1.500 9.500L12.500 2.500" />
        </svg>
      );
    case "crowd":
      return <WhoIcon who="person" />;
    case "hi":
      return <RingMark />;
  }
}

/** The chart in words, for screen readers: its dates, what the card answers to each key, its events. */
function describe(m: MarketIndexEntry) {
  const odds = answer(m, "odds");
  const events = m.events.filter((e) => e.t >= m.start && e.t <= m.end).map((e) => e.label);
  const parts = [answer(m, "whale"), odds && `Odds ${odds}`, answer(m, "crowd"), answer(m, "hi"), ...events];
  return `Timeline preview, ${fmtSpan(m.start, m.end)}: ${parts.filter(Boolean).join("; ").replaceAll("*", "")}.`;
}

/* ── The card ─────────────────────────────────────────────────────────── */

function Figure({ label, value, who }: { label: string; value: ReactNode; who?: Who }) {
  return (
    <div className="mc-fig">
      <dt className="label">
        {who && <WhoIcon who={who} />}
        {label}
      </dt>
      <dd className="tabular">{value}</dd>
    </div>
  );
}

/** A plain left click names the title for the view transition, so it glides into the market page's h1. */
function glideTitle(e: MouseEvent<HTMLAnchorElement>) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.currentTarget.style.viewTransitionName = "ro-title";
}

/** The whole card opens the market through the title link's stretched ::after; only the topic sits above it. */
export function MarketCard({
  m,
  hover,
  spot,
  hidden,
  onTopic,
  itemRef,
}: {
  m: MarketIndexEntry;
  /** useLitCard's attributes for this card. */
  hover: object;
  /** The series the card answers for: its key is pointed at. */
  spot: Series | null;
  hidden: ReadonlySet<string>;
  onTopic: (t: Topic) => void;
  itemRef: (el: HTMLLIElement | null) => void;
}) {
  const [pointer, setPointer] = useState<[number, number] | null>(null);
  const title = smartQuotes(m.title);
  const topic = TOPICS.find((t) => t.id === m.topic);
  const TopicIcon = topic && TOPIC_ICON[topic.id];
  const words = spot && answer(m, spot);

  // the page moving under a still pointer is no reading
  useEffect(() => {
    if (!pointer) return;
    const drop = () => setPointer(null);
    window.addEventListener("scroll", drop, { passive: true, once: true });
    return () => window.removeEventListener("scroll", drop);
  }, [pointer]);

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType === "touch" || !moved(e)) return;
    const { left, top } = e.currentTarget.querySelector(".mt")!.getBoundingClientRect();
    setPointer([e.clientX - left, e.clientY - top]);
  };

  return (
    <li ref={itemRef} className="mc-item">
      <article
        className="card market-card"
        aria-labelledby={`mc-${m.name}-title`}
        onPointerMove={onPointerMove}
        onPointerLeave={() => setPointer(null)}
        {...hover}
      >
        <div className="mc-top label">
          {/* the tabs above do the same, so it is no stop of its own for the keyboard */}
          {topic && TopicIcon && (
            <button type="button" className="mc-topic" tabIndex={-1} onClick={() => onTopic(topic.id)}>
              <TopicIcon size={16} />
              {topic.label}
              <span className="visually-hidden"> markets</span>
            </button>
          )}
          <ResolvedChip outcome={m.correctOutcome} />
          {spot && words && (
            <span className="mc-answer tabular">
              <AnswerMark m={m} s={spot} />
              <span>{bold(words)}</span>
            </span>
          )}
        </div>
        <h3 className="mc-title" id={`mc-${m.name}-title`}>
          {/* the browser's own tip gives a cut title in full; over the chart it would cover the answer to the pointer */}
          <a className="mc-link ro-card-title" href={href.market(m.name)} title={pointer && pointer[1] > 0 ? undefined : title} onClick={glideTitle}>
            {title}
          </a>
        </h3>
        <MiniChart m={m} label={describe(m)} pointer={pointer} hidden={hidden} />
        <FlagMix mix={m.preview.flagMix} />
        <dl className="mc-figs">
          <Figure label="Volume" value={fmtUSDCompact(m.totalVolume)} />
          {/* The Traders tab's whale set: Flagged accounts and Flagged capital are computed over it. */}
          <Figure label="Whales" value={fmtInt(m.traderWhales ?? m.whaleCount)} who="whale" />
          <Figure label="Flagged accounts" value={fmtInt(m.flaggedAccounts)} who="spy" />
          {/* Same metric and label as the Traders tab's (export: flaggedWhaleCapitalPct). */}
          <Figure label="Flagged capital" value={fmtPct(m.pctSuspicious)} who="spy" />
        </dl>
      </article>
    </li>
  );
}

/* ── While the markets load ───────────────────────────────────────────── */

/** A skeleton bar in a box that already holds the line's final height, so nothing shifts when the bar shows. */
function Bone({ line, width = "100%", height = "100%" }: { line: string; width?: string; height?: string }) {
  return (
    <div className={`mc-bone mc-bone-${line}`}>
      <SkeletonBox delay="short" width={width} height={height} />
    </div>
  );
}

/** The card's anatomy at the card's heights. */
export function SkeletonCard() {
  return (
    <li className="mc-item" aria-hidden>
      <div className="card market-card is-skeleton">
        <Bone line="top" width="160px" height="12px" />
        <Bone line="title" width="80%" height="16px" />
        <Bone line="preview" />
        <div className="fm">
          <Bone line="label" width="136px" height="12px" />
          <Bone line="bar" />
          <Bone line="legend" width="60%" height="12px" />
        </div>
        <div className="mc-figs">
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="mc-fig">
              <Bone line="label" width="64px" height="12px" />
              <Bone line="value" width="56px" height="20px" />
            </div>
          ))}
        </div>
      </div>
    </li>
  );
}
