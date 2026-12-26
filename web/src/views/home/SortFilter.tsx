import { ActionList, Button } from "@primer/react";
import { FilterIcon } from "@primer/octicons-react";
import { PopUp, Segmented, SwitchRow } from "../../components/ui";
import { RESOLVED_OPTIONS, SORT_OPTIONS, isDefaultView, type HomeView } from "./ranking";

/** The Sort & filter button and its pop-up. The cards change behind it with each choice. */
export function SortFilter({
  view,
  count,
  onChange,
  onClear,
}: {
  view: HomeView;
  /** "13 of 22 markets" */
  count: string;
  onChange: (v: Partial<HomeView>) => void;
  onClear: () => void;
}) {
  const active = !isDefaultView(view.sort, view);
  return (
    <PopUp
      title="Sort & filter"
      name="Sort and filter markets"
      trigger={(p) => (
        <Button size="small" leadingVisual={FilterIcon} className={active ? "ro-btn ro-btn-key mk-sort is-active" : "ro-btn mk-sort"} {...p}>
          Sort &amp; filter
          {active && <span className="visually-hidden"> (changed)</span>}
        </Button>
      )}
    >
      <ActionList className="mk-pop-sort" selectionVariant="single" role="listbox" aria-label="Sort" variant="full">
        {SORT_OPTIONS.map((o) => (
          <ActionList.Item key={o.value} selected={o.value === view.sort} onSelect={() => onChange({ sort: o.value })}>
            {o.label}
          </ActionList.Item>
        ))}
      </ActionList>
      <div className="ro-popup-row">
        <span>Resolved</span>
        <Segmented value={view.resolved} options={RESOLVED_OPTIONS} onChange={(resolved) => onChange({ resolved })} label="Resolved outcome" />
      </div>
      <SwitchRow label="Flagged only" checked={view.flagged} onChange={(flagged) => onChange({ flagged })} />
      <div className="mk-pop-foot">
        <span className="tabular">{count}</span>
        {active && (
          <Button
            size="small"
            className="ro-btn"
            onClick={(e) => {
              e.currentTarget.closest<HTMLElement>("[role=dialog]")?.focus(); // the button goes, the pop-up stays
              onClear();
            }}
          >
            Clear
          </Button>
        )}
      </div>
    </PopUp>
  );
}
