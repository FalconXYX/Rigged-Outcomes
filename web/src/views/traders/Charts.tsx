// What Flagged traders and Insider score share: the two cards side by side, and the state that links all their charts.
import { useCallback, useEffect, useLayoutEffect, useMemo, useState, type Ref } from "react";
import { Button } from "@primer/react";
import { ChevronRightIcon } from "@primer/octicons-react";
import type { RubricDisplay, TradersData } from "../../types";
import { Key } from "../../components/ui";
import { fmtInt, fmtPct, fmtUSD, fmtUSDCompact } from "../../lib/format";
import { rowsByWallet } from "./model";
import {
  buildGroupTreemap,
  countByGroup,
  restRowsByGroup,
  sameFocus,
  type ChartCard,
  type Focus,
  type FocusSource,
  type Group,
  type Grouping,
  type Pin,
  type RingGuide,
} from "./groups";
import { useEscape } from "./paint";
import { GroupKey } from "./ScoreCard";
import { Constellation } from "./Constellation";
import { Treemap } from "./Treemap";
import "./traders.css";

/** px between the cards' top and the window's edge that aren't chart: border, padding, title row, and 16 of air below. */
export const CARDS_CHROME = 90;

/** The groups hidden and the one lit, the pinned account, the treemap's open group: one state for every chart of a tab. */
export function useLinkedCharts(data: TradersData, grouping: Grouping) {
  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set());
  const [focus, setFocus] = useState<Focus>(null);
  const [pin, setPin] = useState<Pin | null>(null);
  const [zoomCat, setZoomCat] = useState<string | null>(null);

  const tree = useMemo(() => buildGroupTreemap(data, grouping, hidden), [data, grouping, hidden]);
  const restRows = useMemo(() => restRowsByGroup(tree), [tree]);
  const walletRows = useMemo(() => rowsByWallet(data), [data]);

  const onFocus = useCallback((f: Focus) => setFocus((prev) => (sameFocus(prev, f) ? prev : f)), []);
  /** Takes the light away again, but only its own: another chart may have lit something since. */
  const onLeave = useMemo(() => {
    const from = (source: FocusSource) => () => setFocus((prev) => (prev?.source === source ? null : prev));
    return { constellation: from("constellation"), treemap: from("treemap"), legend: from("legend"), spectrum: from("spectrum") };
  }, []);

  useEscape(useCallback(() => setPin(null), []));

  // a pin and a light are rows of `data`: a newer page of the market with other rows has neither
  const rows = useMemo(() => data.traders.map((t) => t.id).join(), [data]);
  useLayoutEffect(() => {
    setPin(null);
    setFocus(null);
  }, [rows]);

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

  return {
    hidden,
    focus,
    onFocus,
    onLeave,
    pin,
    onPin: setPin,
    zoomCat,
    onZoom: setZoomCat,
    tree,
    restRows,
    walletRows,
    /** For the tab's key: a click hides a group, pointing lights it. */
    onToggle: (id: string) =>
      setHidden((prev) => {
        const next = new Set(prev);
        if (!next.delete(id)) next.add(id);
        return next;
      }),
    onPoint: (id: string | null) => (id ? onFocus({ kind: "category", category: id, source: "legend" }) : onLeave.legend()),
  };
}

type Linked = ReturnType<typeof useLinkedCharts>;

/** The tab's key: every group that has whales. */
export function GroupsKey({ grouping, linked }: { grouping: Grouping; linked: Linked }) {
  const counts = countByGroup(grouping);
  const items = grouping.groups
    .filter((g) => counts.get(g.id))
    .map((g) => ({ id: g.id, label: g.short, mark: <GroupKey group={g} />, color: g.color, count: fmtInt(counts.get(g.id)) }));
  return <Key items={items} hidden={linked.hidden} onToggle={linked.onToggle} onPoint={linked.onPoint} label={`Whales by ${grouping.noun}`} />;
}

/** The two cards: a title and one reading line on one row, then the chart. */
export function Charts({
  data,
  grouping,
  guide,
  rubric,
  card,
  linked,
  totalVolume,
  constellation,
  treemap,
  keys,
  height,
  ref,
}: {
  data: TradersData;
  grouping: Grouping;
  guide: RingGuide;
  rubric?: RubricDisplay;
  card: ChartCard;
  linked: Linked;
  totalVolume: number;
  /** Each card's title and reading line. */
  constellation: [title: string, reading: string];
  treemap: [title: string, reading: string];
  /** Each row's id for the tab change, when the whales travel to the constellation. */
  keys?: string[];
  /** Tallest the charts may be (px). */
  height: number;
  ref?: Ref<HTMLDivElement>;
}) {
  const { hidden, focus, onFocus, onLeave, pin, onPin, zoomCat, onZoom, tree, restRows, walletRows } = linked;
  const group = zoomCat ? grouping.byId.get(zoomCat) : undefined;
  const open = zoomCat ? tree.children.find((c) => c.category === zoomCat) : undefined;
  const shared = { data, grouping, card, focus, onFocus, pin, onPin, walletRows, maxHeight: height };
  return (
    <div ref={ref} className="tr-charts">
      <section className="card card-pad tr-card" aria-labelledby="tr-constellation-title">
        <header className="tr-card-head">
          <h2 id="tr-constellation-title">{constellation[0]}</h2>
          <p>{constellation[1]}</p>
        </header>
        <Constellation {...shared} guide={guide} rubric={rubric} hidden={hidden} onLeave={onLeave.constellation} restRows={restRows} totalVolume={totalVolume} keys={keys} />
      </section>
      <section className="card card-pad tr-card" aria-labelledby="tr-treemap-title">
        <header className="tr-card-head">
          <h2 id="tr-treemap-title">{treemap[0]}</h2>
          {group && open ? <Crumbs group={group} value={open.value} pct={open.pctOfTotal} onBack={() => onZoom(null)} /> : <p>{treemap[1]}</p>}
        </header>
        <Treemap {...shared} tree={tree} onLeave={onLeave.treemap} zoomCat={zoomCat} onZoom={onZoom} />
      </section>
    </div>
  );
}

/** An open treemap group, where the reading line stood: the way back, the key's own name for the group, and its figures
 *  as far as they fit. */
function Crumbs({ group, value, pct, onBack }: { group: Group; value: number; pct: number; onBack: () => void }) {
  return (
    <div className="tr-crumbs-row">
      <nav className="tr-crumbs" aria-label="Treemap level">
        <Button variant="invisible" size="small" className="tr-crumb-back" onClick={onBack}>
          All whales
        </Button>
        <ChevronRightIcon size={12} className="tr-crumb-sep" />
        <span className="tr-crumb-current" aria-current="location">
          <GroupKey group={group} />
          <span className="tr-crumb-label">{group.short}</span>
        </span>
      </nav>
      <span className="tr-crumbs-meta tabular">
        <span className="tr-exact">
          {fmtUSD(value)} · {fmtPct(pct)}
        </span>
        <span className="tr-brief">{fmtUSDCompact(value)}</span>
      </span>
    </div>
  );
}
