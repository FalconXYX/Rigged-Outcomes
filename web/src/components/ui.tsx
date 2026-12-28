import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type FocusEvent, type PointerEvent, type ReactNode, type RefObject } from "react";
import { Banner, IconButton, SegmentedControl, Select as PrimerSelect, ToggleSwitch } from "@primer/react";
import { AlertFillIcon, CheckIcon, ChevronRightIcon, InfoIcon, XIcon } from "@primer/octicons-react";
import { fmtInt, fmtPct, fmtUSD } from "../lib/format";
import { cssVar, duration, easing, useExit } from "../lib/motion";
import { prefersReducedMotion } from "../lib/useSize";
import { WhoIcon } from "./who";
import "./ui.css";

/** The UI face for canvas / SVG measurement strings (`${weight} ${px}px ${fontSans()}`): brand.css's --fontStack-sansSerif. */
export const fontSans = () => cssVar("--fontStack-sansSerif");

/** Inline style carrying a series' colour as `--key`: a key's foot, a band's edge. */
export const keyStyle = (color: string | undefined): CSSProperties | undefined =>
  color ? ({ "--key": color } as CSSProperties) : undefined;

/* ── Segmented control ─────────────────────────────────────────────────── */

/** Primer's SegmentedControl, for two or three choices. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <SegmentedControl
      className="ro-segmented"
      size="small"
      aria-label={label}
      onChange={(i) => {
        const next = options[i];
        if (next && next.value !== value) onChange(next.value);
      }}
    >
      {options.map((o) => (
        <SegmentedControl.Button key={o.value} selected={o.value === value}>
          {o.label}
        </SegmentedControl.Button>
      ))}
    </SegmentedControl>
  );
}

/* ── Select (native, Primer) ───────────────────────────────────────────── */

export function Select<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <label className="ro-select">
      <span className="visually-hidden">{label}</span>
      <PrimerSelect size="small" className="ro-field" value={value} onChange={(e) => onChange(e.target.value as T)}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </PrimerSelect>
    </label>
  );
}

/* ── Key: one joined strip of marks and names, the charts' control ─────── */

export interface KeyItem {
  id: string;
  label: string;
  /** The end of the name, left out under 768 px: " users". */
  rest?: string;
  mark: ReactNode;
  /** The series' other marks and what they mean, after its name. */
  also?: ReactNode;
  /** The line along its foot while it is pointed at. */
  color: string;
  count?: string;
}

interface Series {
  hidden: ReadonlySet<string>;
  onToggle: (id: string) => void;
  /** The series to light on the charts while the rest steps back (--ro-dim-series); null: none. */
  onPoint: (id: string | null) => void;
}

/** Point to light a series, click to hide it. `size="large"` is home's: 40 px cells. */
export function Key({ items, label, size, ...series }: Series & { items: KeyItem[]; label: string; size?: "large" }) {
  return (
    <ul className={size ? "ro-key ro-key-large" : "ro-key"} aria-label={label}>
      {items.map((it) => (
        <li key={it.id}>
          <KeyButton id={it.id} all={items} color={it.color} {...series}>
            {it.mark}
            <span className="ro-key-name">
              {it.label}
              {it.rest && <span className="ro-key-rest">{it.rest}</span>}
            </span>
            {it.also && <span className="ro-key-also">{it.also}</span>}
            {it.count !== undefined && <span className="ro-key-count">{it.count}</span>}
          </KeyButton>
        </li>
      ))}
    </ul>
  );
}

/** What was faded comes back only after a wait, so crossing from key to key never flickers. One pointer, one wait. */
let back = 0;

/** One key: a cell of the strip above, or a name that stands on a chart itself (the insider score's bands). */
export function KeyButton({
  id,
  all,
  color,
  hidden,
  onToggle,
  onPoint,
  children,
}: Series & {
  id: string;
  /** Every key beside it: the last one on stays on, since an empty chart says nothing. */
  all: readonly { id: string }[];
  color?: string;
  children: ReactNode;
}) {
  const off = hidden.has(id);
  const last = !off && all.every((k) => k.id === id || hidden.has(k.id));
  const over = useRef(false);
  const lit = useRef(false);
  const point = (on: boolean) => {
    window.clearTimeout(back);
    lit.current = on;
    if (on) onPoint(id);
    else back = window.setTimeout(() => onPoint(null), duration("--ro-delay-dim"));
  };
  // a key that goes while it is pointed at takes its light along
  useEffect(() => () => void (lit.current && onPoint(null)), []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <button
      type="button"
      className="ro-key-btn"
      style={keyStyle(color)}
      data-key={id}
      aria-pressed={!off}
      aria-disabled={last || undefined}
      onClick={(e) => {
        if (last) return;
        onToggle(id);
        point(off && (over.current || e.currentTarget.matches(":focus-visible"))); // a tap lights nothing
      }}
      onPointerMove={(e) => {
        if (e.pointerType === "touch" || !moved(e)) return; // a page that scrolls under a still pointer lights nothing
        over.current = true;
        if (!off && !lit.current) point(true);
      }}
      onPointerLeave={() => {
        over.current = false;
        point(false);
      }}
      onFocus={(e) => e.currentTarget.matches(":focus-visible") && !off && point(true)}
      onBlur={() => point(false)}
    >
      {children}
    </button>
  );
}

/* ── Pop-up ────────────────────────────────────────────────────────────── */

/** px a pop-up keeps from the window's left edge. */
const EDGE = 16;

/**
 * A titled box under its button, right edges lined up; under 768 px it docks to the bottom edge. The page neither moves
 * nor dims, so it stays open through as many choices as one makes. Escape, ✕ or a click outside closes it, and that
 * click does nothing else.
 *
 *   <PopUp title="Settings" trigger={(p) => <Button size="small" className="ro-btn" {...p}>Settings</Button>}>
 *     <SwitchRow label="Event lines" checked={on} onChange={setOn} />
 *   </PopUp>
 */
export function PopUp({
  title,
  name = title,
  wide = false,
  onOpen,
  trigger,
  children,
}: {
  title: string;
  /** Its name for screen readers, where the title alone doesn't say enough. */
  name?: string;
  /** 480 px, for a form; 320 otherwise. */
  wide?: boolean;
  /** Runs as it opens: a form's fields take their first values. */
  onOpen?: () => void;
  trigger: (props: { onClick: () => void; "aria-expanded": boolean; "aria-haspopup": "dialog" }) => ReactNode;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const { shown, closing } = useExit(open);
  const anchor = useRef<HTMLSpanElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const toggle = () => {
    if (!open) onOpen?.();
    setOpen(!open);
  };
  const close = useCallback((refocus: boolean) => {
    setOpen(false);
    if (refocus) anchor.current?.querySelector<HTMLElement>("[aria-haspopup]")?.focus();
  }, []);

  useLayoutEffect(() => {
    const el = box.current;
    if (!open || !el) return;
    // it grows from the middle of its button; one near the left edge has its box moved in from there
    const button = anchor.current!.getBoundingClientRect();
    const shift = Math.max(0, EDGE + el.offsetWidth - button.right);
    el.style.setProperty("--ro-popup-shift", `${shift}px`);
    el.style.setProperty("--ro-popup-from", `${button.width / 2 + shift}px`);
    if (!el.contains(document.activeElement)) el.focus({ preventScroll: true }); // a field with autoFocus keeps it
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const outside = (e: Event) => !anchor.current?.contains(e.target as Node);
    let tabbed = false; // the last thing pressed was Tab
    // the page never hears of a press outside; its click closes the box, and a finger that goes on to scroll never clicks
    const down = (e: Event) => {
      tabbed = false;
      if (outside(e)) e.stopPropagation();
    };
    const click = (e: MouseEvent) => {
      if (!e.detail || !outside(e)) return; // no detail: a key pressed the page's own button, not the pointer
      e.preventDefault();
      e.stopPropagation();
      close(false);
    };
    const key = (e: KeyboardEvent) => {
      tabbed = e.key === "Tab";
      if (e.key !== "Escape") return;
      e.stopPropagation();
      close(true);
    };
    // Tab out of the box closes it: docked on a narrow screen, it would cover what has the focus
    const left = (e: Event) => {
      if (tabbed && !box.current?.contains(e.target as Node)) close(false);
    };
    document.addEventListener("pointerdown", down, true);
    document.addEventListener("click", click, true);
    document.addEventListener("keydown", key, true);
    document.addEventListener("focusin", left);
    return () => {
      document.removeEventListener("pointerdown", down, true);
      document.removeEventListener("click", click, true);
      document.removeEventListener("keydown", key, true);
      document.removeEventListener("focusin", left);
    };
  }, [open, close]);

  return (
    <span className="ro-popup-anchor" ref={anchor}>
      {trigger({ onClick: toggle, "aria-expanded": open, "aria-haspopup": "dialog" })}
      {shown && (
        <div ref={box} className={`ro-popup${wide ? " is-wide" : ""}${closing ? " is-closing" : ""}`} role="dialog" aria-label={name} tabIndex={-1} inert={closing || undefined}>
          <div className="ro-popup-head">
            <h2>{title}</h2>
            <IconButton icon={XIcon} variant="invisible" size="small" aria-label="Close" tooltipDirection="w" onClick={() => close(true)} />
          </div>
          {children}
        </div>
      )}
    </span>
  );
}

/** A pop-up's row with a switch. Any other control goes in a `<div className="ro-popup-row">` after its name. */
export function SwitchRow({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  const id = useId();
  return (
    <div className="ro-popup-row">
      <span id={id}>{label}</span>
      <ToggleSwitch size="small" checked={checked} onChange={onChange} aria-labelledby={id} />
    </div>
  );
}

/** A definition behind an ⓘ beside its word; its terms go in a `<dl className="ro-defs">`. */
export function Info({ title, children }: { title: string; children: ReactNode }) {
  return (
    <PopUp
      title={title}
      trigger={(p) => (
        <button type="button" className="ro-info" aria-label={title} {...p}>
          <InfoIcon size={16} />
        </button>
      )}
    >
      {children}
    </PopUp>
  );
}

/* ── The finding, the stats list, the explainer ────────────────────────── */

/**
 * What a trader tab found, in one sentence: "120 of 366 whales are flagged. They hold 36.5% of whale capital,
 * $2,649,924.", "None of the 17 whales is flagged." or "The only whale here is not flagged." `says` is the verdict on
 * one whale, on several, and on one it doesn't hold for; `children` is the ⓘ after the sentence.
 */
export function Finding({
  flagged,
  total,
  pct,
  usd,
  says,
  children,
}: {
  flagged: number;
  total: number;
  /** What the flagged ones hold: their share of whale capital, and the dollars. */
  pct: number;
  usd: number;
  says: { one: string; many: string; not: string };
  children?: ReactNode;
}) {
  const number = (text: string) => <b className="tabular">{text}</b>;
  const whale = <WhoIcon who="whale" size={20} />;
  // the ⓘ stays on the last words' line
  const end = (words: ReactNode) => (
    <span className="ro-finding-end">
      {words}. {children}
    </span>
  );
  if (total === 1) return <div className="ro-finding">{whale} The only whale here {end(flagged ? says.one : says.not)}</div>;
  if (!flagged) return <div className="ro-finding">None of the {whale} {number(fmtInt(total))} whales {end(says.one)}</div>;
  return (
    <div className="ro-finding">
      <WhoIcon who="spy" size={20} /> {number(fmtInt(flagged))} of {whale} {number(fmtInt(total))} whales {flagged === 1 ? `${says.one}. It holds` : `${says.many}. They hold`}{" "}
      {number(fmtPct(pct))} of whale capital, {end(number(fmtUSD(usd)))}
    </div>
  );
}

/** A stats list's group: its mark and name (and an ⓘ beside it) over 28 px rows. */
export function StatGroup({ title, mark, info, children }: { title: string; mark?: ReactNode; info?: ReactNode; children: ReactNode }) {
  return (
    <section className="ro-stats">
      <div className="ro-stats-head">
        {mark}
        <h3>{title}</h3>
        {info}
      </div>
      <dl>{children}</dl>
    </section>
  );
}

export function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** One closed row at the foot of a view; it unfolds, and the page scrolls to show what it holds. */
export function Explainer({ title, as: Heading = "h2", className, children }: { title: string; as?: "h2" | "h3"; className?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { shown, closing } = useExit(open);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const show = () => body.current?.scrollIntoView({ block: "nearest", behavior: prefersReducedMotion() ? "instant" : "smooth" });
    const timer = window.setTimeout(show, duration("--ro-duration-expand"));
    return () => window.clearTimeout(timer);
  }, [open]);
  return (
    <section className={className ? `ro-explainer ${className}` : "ro-explainer"}>
      <Heading>
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          <ChevronRightIcon size={16} className="ro-explainer-chevron" />
          {title}
        </button>
      </Heading>
      {shown && (
        <div ref={body} className={`ro-expand ro-explainer-body${closing ? " is-closing" : ""}`} inert={closing || undefined}>
          {children}
        </div>
      )}
    </section>
  );
}

/* ── Cards that step back ──────────────────────────────────────────────── */

/** The pointer itself moved; the browser also sends a move when the page scrolls under a still one. */
export const moved = (e: Pick<MouseEvent, "movementX" | "movementY">) => e.movementX !== 0 || e.movementY !== 0;

/** Runs `drop` when the page scrolls: what a still pointer read is gone until the pointer itself moves (`moved`). */
export function useScrollDrop(drop: () => void) {
  const latest = useRef(drop);
  latest.current = drop;
  useEffect(() => {
    const on = () => latest.current();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
}

/**
 * The card the pointer has moved on for --ro-delay-point, or the one the keyboard's focus came to: the others of its
 * list step back (ui.css). A scroll drops it at once, so reading down the page never fades a card.
 *
 *   const cards = useLitCard();
 *   <ul {...cards.list}>… <article className="card" {...cards.card(m.name)}>
 */
export function useLitCard() {
  const [lit, setLit] = useState<string | null>(null);
  const wait = useRef<{ on: string | null; timer: number }>({ on: null, timer: 0 });
  const byFocus = useRef(false);
  const point = useCallback((id: string | null, now = false) => {
    if (id === wait.current.on) return;
    window.clearTimeout(wait.current.timer);
    wait.current = { on: id, timer: 0 };
    if (id === null || now) setLit(id);
    else wait.current.timer = window.setTimeout(() => setLit(id), duration("--ro-delay-point"));
  }, []);
  useEffect(() => {
    const off = () => point(null);
    // before the list hears of the same move and lights the card under it
    const move = (e: globalThis.PointerEvent) => {
      if (!byFocus.current || !moved(e)) return;
      byFocus.current = false;
      off();
    };
    window.addEventListener("scroll", off, { passive: true });
    window.addEventListener("pointermove", move, true);
    return () => {
      off();
      window.removeEventListener("scroll", off);
      window.removeEventListener("pointermove", move, true);
    };
  }, [point]);
  return {
    list: {
      "data-cardlist": lit === null ? "" : "lit",
      onPointerMove: (e: PointerEvent<HTMLElement>) => {
        if (e.pointerType === "touch" || !moved(e)) return;
        const id = (e.target as Element).closest<HTMLElement>("[data-card]")?.dataset.card;
        if (id) point(id, lit !== null); // from one card to the next there is no second wait
      },
      onPointerLeave: () => point(null),
      onFocus: (e: FocusEvent<HTMLElement>) => {
        const at = e.target;
        const id = at.closest<HTMLElement>("[data-card]")?.dataset.card;
        if (!id || !at.matches(":focus-visible")) return;
        // a frame later: the scroll that brings the card into view drops the light
        requestAnimationFrame(() => {
          if (document.activeElement !== at) return;
          byFocus.current = true;
          point(id, true);
        });
      },
      onBlur: () => point(null),
    },
    card: (id: string) => ({ "data-card": id, "data-lit": lit === id || undefined }),
  };
}

/* ── The bar under the current tab ─────────────────────────────────────── */

/** Goes last in a `position: relative` box around text tabs: the bar under the one with aria-current, or under More when
 *  Primer has moved it in there. It slides when the tab changes and follows a new width at once. */
export function Underline() {
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const bar = ref.current!;
    const box = bar.parentElement!;
    let under: Element | null = null;
    const place = () => {
      const tab = [...box.querySelectorAll('[aria-current]:not([aria-current="false"]), [data-current="true"]')].find((el) => !el.closest('[aria-hidden="true"]'));
      if (!tab) return;
      const at = tab.getBoundingClientRect();
      const to = { left: `${at.left - box.getBoundingClientRect().left}px`, width: `${at.width}px` };
      if (under && under !== tab && !prefersReducedMotion()) {
        const { left, width } = getComputedStyle(bar);
        bar.animate([{ left, width }, to], { duration: duration("--ro-duration-route"), easing: easing("--motion-easing-move") });
      }
      Object.assign(bar.style, to);
      under = tab;
    };
    place();
    // the font coming in, a count that joins a name
    const sizes = new ResizeObserver(place);
    const watch = () => box.querySelectorAll("a, button").forEach((el) => sizes.observe(el));
    watch();
    sizes.observe(box); // a narrower window moves the tabs without changing their width
    const changes = new MutationObserver((all) => {
      if (all.some((m) => m.type === "childList")) watch();
      place();
    });
    changes.observe(box, { subtree: true, childList: true, attributeFilter: ["aria-current", "aria-hidden", "data-current"] });
    return () => {
      sizes.disconnect();
      changes.disconnect();
    };
  }, []);
  return <span ref={ref} className="ro-underline" aria-hidden />;
}

/* ── How a market resolved ─────────────────────────────────────────────── */

/** "✓ Resolved Yes", a cross for No; nothing for a market with no result. */
export function ResolvedChip({ outcome }: { outcome: string | null }) {
  if (!outcome) return null;
  const Mark = outcome === "No" ? XIcon : CheckIcon;
  return (
    <span className="resolved" title={`This market resolved ${outcome}`}>
      <Mark size={16} />
      <span>
        Resolved <b>{outcome}</b>
      </span>
    </span>
  );
}

/* ── Tooltip ───────────────────────────────────────────────────────────── */

/**
 * Floating tooltip positioned inside a `position: relative` chart container.
 * (x, y) is the anchor in container pixels; the tooltip flips to stay inside
 * the container bounds. Render children as plain JSX (React escapes text).
 */
export function Tooltip({
  x,
  y,
  visible,
  children,
  containerWidth,
  containerHeight,
}: {
  x: number;
  y: number;
  visible: boolean;
  children: ReactNode;
  containerWidth: number;
  containerHeight?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });

  useLayoutEffect(() => {
    if (!ref.current) return;
    const r = ref.current.getBoundingClientRect();
    if (Math.abs(r.width - box.w) > 0.5 || Math.abs(r.height - box.h) > 0.5) setBox({ w: r.width, h: r.height });
  });

  const gap = 14;
  let left = x + gap;
  if (left + box.w > containerWidth - 4) left = x - gap - box.w;
  left = Math.max(4, left);
  let top = y - box.h - gap;
  if (top < 4) top = y + gap;
  if (containerHeight && top + box.h > containerHeight - 4) top = Math.max(4, containerHeight - box.h - 4);

  return (
    <div
      ref={ref}
      className={visible ? "tooltip show" : "tooltip"}
      style={{ transform: `translate(${Math.round(left)}px, ${Math.round(top)}px)` }}
      role="status"
      aria-live="polite"
    >
      {children}
    </div>
  );
}

/** One readout row: the value leads, its label follows; `color` puts the series' mark before them. */
export function TipRow({ color, value, label, shape = "line" }: { color?: string; value: ReactNode; label: ReactNode; shape?: "line" | "rect" }) {
  return (
    <div className="tip-row">
      {color ? (
        <svg width="16" height="12" viewBox="0 0 16 12" aria-hidden>
          {shape === "line" ? (
            <line x1="1" x2="15" y1="6" y2="6" strokeWidth="2.5" strokeLinecap="round" style={{ stroke: color }} />
          ) : (
            <rect x="2" y="1.5" width="12" height="9" rx="2.5" style={{ fill: color }} />
          )}
        </svg>
      ) : (
        <span className="tip-nokey" />
      )}
      <span className="tip-value">{value}</span>
      <span>{label}</span>
    </div>
  );
}

/* ── Pinned cards ──────────────────────────────────────────────────────── */

/**
 * Moves focus into a pinned card, so the keyboard lands on its actions, and with `show` brings it into view. As it
 * closes, focus goes back to what opened it (the chart, a tile), not to <body>. Again for another `of`.
 */
export function useCardFocus(ref: RefObject<HTMLElement | null>, of: unknown, docked: boolean | undefined, show = true) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const prev = document.activeElement as HTMLElement | SVGElement | null;
    el.focus({ preventScroll: true });
    if (show) el.scrollIntoView({ block: "nearest", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    return () => {
      const active = document.activeElement;
      if (prev && prev !== el && prev.isConnected && (!active || active === document.body || el.contains(active))) {
        prev.focus({ preventScroll: true });
      }
    };
  }, [of, docked]); // eslint-disable-line react-hooks/exhaustive-deps
}

/* ── How to zoom ───────────────────────────────────────────────────────── */

/** The modifier that turns a scroll over a chart into a zoom: ⌘ on Apple devices, Ctrl elsewhere. */
const ZOOM_MOD = /Mac|iPhone|iPad|iPod/.test(navigator.userAgent) ? "⌘" : "Ctrl";

let hinted = false;

/** Whether "⌘ + scroll to zoom" shows, and the call for a scroll over a chart without ⌘: the first in a visit shows it
 *  for --ro-duration-hint. */
export function useZoomHint(): [shown: boolean, hint: () => void] {
  const [shown, setShown] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const hint = useCallback(() => {
    if (hinted) return;
    hinted = true;
    setShown(true);
    timer.current = window.setTimeout(() => setShown(false), duration("--ro-duration-hint"));
  }, []);
  return [shown, hint];
}

/** Over the chart's plot: `style` gives its left, width and height inside the `position: relative` chart. */
export function ZoomHint({ shown, style }: { shown: boolean; style: CSSProperties }) {
  return (
    <div className={shown ? "ro-zoom-hint show" : "ro-zoom-hint"} style={style} aria-hidden>
      <span>{ZOOM_MOD} + scroll to zoom</span>
    </div>
  );
}

/* ── Chart data, as a table ────────────────────────────────────────────── */

/**
 * What a chart draws, as a table for screen readers (visually hidden): the
 * caption says what a row is, `summary` (optional) is the chart in a sentence
 * or two above it, and each row's first cell is its header.
 */
export function DataTable({
  caption,
  summary,
  columns,
  rows,
}: {
  caption: string;
  summary?: ReactNode;
  columns: string[];
  rows: { key: string; cells: ReactNode[] }[];
}) {
  return (
    <div className="visually-hidden chart-data">
      {summary}
      <table>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              {r.cells.map((cell, i) =>
                i === 0 ? (
                  <th key={i} scope="row">
                    {cell}
                  </th>
                ) : (
                  <td key={i}>{cell}</td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ── Errors ──────────────────────────────────────────────────────────── */

/** A load or page error: Primer's critical Banner, with `children` (Retry, All markets) as its actions. */
export function ErrorNote({
  error,
  title = "Couldn’t load data.",
  children,
}: {
  error: Error;
  title?: string;
  children?: ReactNode;
}) {
  return (
    <Banner
      className="ro-error-note"
      variant="critical"
      role="alert"
      title={title}
      description={error.message}
      primaryAction={children}
    />
  );
}

/** An error under a button-only control; the control points at `id` with aria-describedby. */
export function InlineError({ id, children }: { id: string; children: ReactNode }) {
  return (
    <p id={id} className="ro-inline-error ro-result" role="alert">
      <span className="ro-inline-error-icon" aria-hidden>
        <AlertFillIcon size={12} />
      </span>
      {children}
    </p>
  );
}
