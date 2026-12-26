import { useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { Banner, Button as PrimerButton, SegmentedControl, Select as PrimerSelect, ToggleSwitch, Tooltip as PrimerTooltip } from "@primer/react";
import { AlertFillIcon, FilterIcon } from "@primer/octicons-react";
import { cssVar, useExit } from "../lib/motion";
import "./ui.css";

/** The UI face for canvas / SVG measurement strings (`${weight} ${px}px ${fontSans()}`): brand.css's --fontStack-sansSerif. */
export const fontSans = () => cssVar("--fontStack-sansSerif");

/** Inline style carrying a key color as `--key` (keyed marks read it: rules, dots, icons, meter fills). */
export const keyStyle = (color: string | undefined): CSSProperties | undefined =>
  color ? ({ "--key": color } as CSSProperties) : undefined;

/* ── Stat tile ─────────────────────────────────────────────────────────── */

/**
 * One cell of a `.stat-strip` (a ruled row).
 * With `color` an 8px dot in that series hue sits before the label (the key);
 * surface, border and text never take the hue. Without `color` it's plain.
 */
export function StatTile({
  label,
  value,
  color,
  hint,
  icon,
  emphasis = false,
  className,
}: {
  label: string;
  value: ReactNode;
  /** CSS color (usually a var(--c-*) token) for the identity key; omit for neutral. */
  color?: string;
  hint?: string;
  /** Optional 12px line icon before the label, drawn in the key color (replaces the dot). */
  icon?: ReactNode;
  /** The one figure a set leads with: value at 600. */
  emphasis?: boolean;
  className?: string;
}) {
  const keyed = Boolean(color) && !icon;
  const cls = ["stat", keyed && "keyed", emphasis && "emph", className].filter(Boolean).join(" ");
  return (
    <div className={cls} title={hint} style={keyStyle(color)}>
      <div className="stat-label">
        {icon ? (
          <span className="stat-key stat-icon" aria-hidden>
            {icon}
          </span>
        ) : (
          keyed && (
            <span className="stat-key" aria-hidden>
              <span className="key-dot" />
            </span>
          )
        )}
        <span className="stat-label-text">{label}</span>
      </div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

/* ── Segmented control ─────────────────────────────────────────────────── */

/** Primer's SegmentedControl; `narrow="dropdown"` turns it into a menu under 768 px (the default from 4 options up). */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  narrow = options.length >= 4 ? "dropdown" : undefined,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
  narrow?: "dropdown";
}) {
  return (
    <SegmentedControl
      className="ro-segmented"
      size="small"
      aria-label={label}
      variant={narrow ? { narrow } : undefined}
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

/* ── Switch ────────────────────────────────────────────────────────────── */

export function Switch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
}) {
  const id = useId();
  return (
    <span className="ro-switch">
      {/* Not a <label>: Primer's On/Off text toggles too, so a label's forwarded click would toggle twice. */}
      <span id={id} className="ro-switch-label" onClick={() => onChange(!checked)}>
        {label}
      </span>
      <ToggleSwitch size="small" statusLabelPosition="end" checked={checked} onChange={onChange} aria-labelledby={id} />
    </span>
  );
}

/* ── Select (native, Primer) ───────────────────────────────────────────── */

export function Select<T extends string>({
  value,
  options,
  onChange,
  label,
  placeholder,
}: {
  value: T | "";
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
  placeholder?: string;
}) {
  return (
    <label className="ro-select">
      <span className="visually-hidden">{label}</span>
      <PrimerSelect size="small" className="ro-field" value={value} onChange={(e) => onChange(e.target.value as T)}>
        {placeholder && (
          <option value="" disabled>
            {placeholder}
          </option>
        )}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </PrimerSelect>
    </label>
  );
}

/* ── Toolbar: every page's sort / filter controls, collapsed behind one button ── */

/**
 * One "Sort & filter" button and, while open, the bar of controls under it. The two render as siblings with no
 * wrapper, so a page can put the button in its heading row and the bar on the next row (the bar spans a grid's
 * columns). `active` is true only when the visitor has changed something: the button in the accent with a dot,
 * and a Clear in the bar, say so. Starts open only when `active` on mount (a shared link that already carries a sort or filter),
 * or `defaultOpen`. Escape from the button or the bar closes it and puts focus back on the button.
 *
 *   <Toolbar label="Sort & filter" active={active} onClear={clear} aria-label="Sort and filter markets">
 *     <ToolbarGroup label="Sort"><Segmented … /></ToolbarGroup>
 *     <ToolbarGroup><Switch … /></ToolbarGroup>
 *   </Toolbar>
 */
export function Toolbar({
  label = "Filter",
  active = false,
  defaultOpen,
  onClear,
  children,
  "aria-label": ariaLabel,
}: {
  label?: string;
  /** A sort or filter is applied (not the default view). */
  active?: boolean;
  defaultOpen?: boolean;
  /** Resets to the default view; Clear shows while `active`. */
  onClear?: () => void;
  children: ReactNode;
  "aria-label"?: string;
}) {
  const [open, setOpen] = useState(() => defaultOpen ?? active);
  const { shown, closing } = useExit(open);
  const id = `tb${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const button = useRef<HTMLButtonElement>(null);
  // Only keys from the toolbar's own DOM: a portalled menu (the phone Sort dropdown) bubbles here through React,
  // and its Escape closes only the menu.
  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key !== "Escape" || !open || e.defaultPrevented || !e.currentTarget.contains(e.target as Node)) return;
    e.preventDefault();
    setOpen(false);
    button.current?.focus();
  };
  return (
    <>
      <PrimerButton
        ref={button}
        variant="default"
        size="small"
        leadingVisual={FilterIcon}
        className={active ? "ro-btn-key" : undefined}
        notificationIndicator={active ? "leadingVisual" : undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={onKeyDown}
      >
        {label}
        {active && <span className="visually-hidden"> (changed)</span>}
      </PrimerButton>
      {shown && (
        <div
          id={id}
          className={`toolbar-bar ro-expand${closing ? " is-closing" : ""}`}
          role="group"
          aria-label={ariaLabel ?? label}
          onKeyDown={onKeyDown}
          inert={closing || undefined}
        >
          <div className="toolbar-inner">
            {children}
            {active && onClear && (
              <PrimerButton
                variant="invisible"
                size="small"
                className="toolbar-clear"
                onClick={() => {
                  onClear();
                  button.current?.focus();
                }}
              >
                Clear
              </PrimerButton>
            )}
          </div>
        </div>
      )}
    </>
  );
}

/** One labelled control inside the bar ("Sort" + a Segmented); omit `label` for a Switch. */
export function ToolbarGroup({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <div className="toolbar-group">
      {label && <span className="toolbar-label">{label}</span>}
      {children}
    </div>
  );
}

/* ── Legend ────────────────────────────────────────────────────────────── */

export type LegendShape = "dot" | "line" | "rect" | "dash";

export interface LegendItem {
  key: string;
  label: string;
  color: string;
  shape: LegendShape;
  /** false = series hidden (rendered struck/dimmed). Omit for non-toggleable. */
  active?: boolean;
}

export function Legend({ items, onToggle }: { items: LegendItem[]; onToggle?: (key: string) => void }) {
  return (
    <ul className="legend">
      {items.map((it) => {
        const key = <LegendKey shape={it.shape} color={it.color} />;
        const off = it.active === false;
        return (
          <li key={it.key}>
            {onToggle && it.active !== undefined ? (
              <PrimerTooltip text={off ? `Show ${it.label}` : `Hide ${it.label}`} type="description">
                <button
                  type="button"
                  className={`legend-item keyed${off ? " off" : ""}`}
                  style={keyStyle(it.color)}
                  aria-pressed={!off}
                  onClick={() => onToggle(it.key)}
                >
                  {key}
                  {it.label}
                </button>
              </PrimerTooltip>
            ) : (
              <span className="legend-item">
                {key}
                {it.label}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function LegendKey({ shape, color }: { shape: LegendShape; color: string }) {
  return (
    <svg className="legend-key" width="16" height="12" viewBox="0 0 16 12" aria-hidden>
      {shape === "dot" && <circle cx="8" cy="6" r="4.5" style={{ fill: color }} />}
      {shape === "line" && <line x1="1" x2="15" y1="6" y2="6" strokeWidth="2.5" strokeLinecap="round" style={{ stroke: color }} />}
      {shape === "dash" && (
        <line x1="1" x2="15" y1="6" y2="6" strokeWidth="2" strokeDasharray="2 2.5" style={{ stroke: color }} />
      )}
      {shape === "rect" && <rect x="2" y="1.5" width="12" height="9" rx="2.5" style={{ fill: color }} />}
    </svg>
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
  accent,
}: {
  x: number;
  y: number;
  visible: boolean;
  children: ReactNode;
  containerWidth: number;
  containerHeight?: number;
  /** Optional 2px top border keyed to the hovered series: a CSS color (var(--c-*)); "brand" maps to --fgColor-accent. */
  accent?: string;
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
      className={`tooltip${visible ? " show" : ""}${accent ? " has-accent" : ""}`}
      style={{
        transform: `translate(${Math.round(left)}px, ${Math.round(top)}px)`,
        ...(accent ? ({ "--tip-accent": accent === "brand" ? "var(--fgColor-accent)" : accent } as CSSProperties) : null),
      }}
      role="status"
      aria-live="polite"
    >
      {children}
    </div>
  );
}

/** One readout row: value leads, label follows, keyed by a short stroke. */
export function TipRow({ color, value, label, shape = "line" }: { color?: string; value: ReactNode; label: ReactNode; shape?: LegendShape }) {
  return (
    <div className="tip-row">
      {color ? <LegendKey shape={shape} color={color} /> : <span className="tip-nokey" />}
      <span className="tip-value">{value}</span>
      <span className="tip-label">{label}</span>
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
