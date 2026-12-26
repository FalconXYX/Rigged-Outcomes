import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type Ref } from "react";
import { IconButton, Link } from "@primer/react";
import { LinkExternalIcon, XIcon } from "@primer/octicons-react";
import type { Whale } from "../../types";
import { TipRow } from "../../components/ui";
import { WhoIcon } from "../../components/who";
import { fmtInt, fmtOdds, fmtT, fmtUSD, polymarketProfile, shortAddr } from "../../lib/format";
import { prefersReducedMotion } from "../../lib/useSize";
import { useExit } from "../../lib/motion";

/** A bet's mark in its dot's colour: a whale, or the hat and glasses when its account has a flag or two. */
const BetMark = ({ flags }: { flags: number }) => <WhoIcon who={flags ? "spy" : "whale"} color={flags === 1 ? "var(--look-flag)" : undefined} />;

/** Hover tooltip body for one whale position (same fields as the Dash hover). */
export function WhaleTip({ w, flags, hint = "click to pin" }: { w: Whale; flags: number; hint?: string }) {
  return (
    <>
      <div className="tip-title tl-tip-title">
        <BetMark flags={flags} />
        {/* mono: the UI font's contextual alternates would draw "0x" as "0×" */}
        {w.label ? <span>{w.label}</span> : <span className="mono tl-tip-addr">{shortAddr(w.id)}</span>}
      </div>
      <TipRow value={fmtUSD(w.dollar)} label="Bet" />
      <TipRow value={fmtOdds(w.odds * 100)} label="Odds" />
      <TipRow value={fmtUSD(w.profit)} label="Net profit" />
      <TipRow value={w.outcome} label="Outcome" />
      {w.hedged && <TipRow value={`${fmtInt(w.contracts)} contracts`} label="fully hedged" />}
      <div className="tip-sub">
        {fmtT(w.t)} · <span className="tl-tip-hint">{hint}</span>
      </div>
    </>
  );
}

/**
 * Details card for a pinned whale dot: floats over the chart (`style` places
 * it) or, `docked`, sits in flow below it on narrow screens. Label (or the
 * short address), the full address, four figures, the Polymarket link.
 * The close button and Escape play the exit before `onClose` unmounts it.
 */
export function PinnedWhale({
  w,
  flags,
  onClose,
  style,
  docked = false,
  ref,
}: {
  w: Whale;
  flags: number;
  onClose: () => void;
  style?: CSSProperties;
  docked?: boolean;
  ref?: Ref<HTMLDivElement>;
}) {
  const own = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(true);
  const { shown, closing } = useExit(open);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  // A new pin reuses the card, so it opens again.
  useEffect(() => setOpen(true), [w]);
  useEffect(() => {
    if (!shown) closeRef.current();
  }, [shown]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Focus moves into the card so keyboard users land on its actions (as in the
  // traders view); a docked card is brought into view. Closing returns focus
  // to whatever opened it (the chart), not <body>.
  useLayoutEffect(() => {
    const el = own.current;
    if (!el) return;
    const prev = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    el.focus({ preventScroll: true });
    if (docked) el.scrollIntoView({ block: "nearest", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    return () => {
      const activeEl = document.activeElement;
      if (prev && prev !== el && prev.isConnected && (!activeEl || activeEl === document.body || el.contains(activeEl))) {
        prev.focus({ preventScroll: true });
      }
    };
  }, [w, docked]);

  const setRefs = (el: HTMLDivElement | null) => {
    own.current = el;
    if (typeof ref === "function") ref(el);
    else if (ref) ref.current = el;
  };

  return (
    <div
      ref={setRefs}
      className={`tl-pin ro-pop${docked ? " docked" : ""}${closing ? " is-closing" : ""}`}
      style={style}
      tabIndex={-1}
      role="dialog"
      aria-label={`Position details for ${w.label ?? w.id}`}
      onPointerDown={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="tl-pin-head">
        <BetMark flags={flags} />
        {/* mono for the short address: the UI font's alternates would draw "0x" as "0×" */}
        <div className="tl-pin-name">{w.label ?? <span className="mono">{shortAddr(w.id)}</span>}</div>
        <IconButton variant="invisible" size="small" className="tl-pin-close" icon={XIcon} onClick={() => setOpen(false)} aria-label="Close details" description="Esc" />
      </div>
      <code className="mono tl-pin-addr">{w.id}</code>

      <dl className="tl-pin-grid">
        <div>
          <dt>Bet</dt>
          <dd className="tabular">{fmtUSD(w.dollar)}</dd>
        </div>
        <div>
          <dt>Odds</dt>
          <dd className="tabular">{fmtOdds(w.odds * 100)}</dd>
        </div>
        <div>
          <dt>Net profit</dt>
          <dd className="tabular">{fmtUSD(w.profit)}</dd>
        </div>
        <div>
          <dt>Outcome</dt>
          <dd>
            {w.outcome}
            {w.hedged && <span className="tl-pin-note"> · hedged</span>}
          </dd>
        </div>
      </dl>

      <Link className="tl-pin-link" href={polymarketProfile(w.id)} target="_blank" rel="noopener noreferrer">
        Polymarket
        <LinkExternalIcon size={12} />
        <span className="visually-hidden"> (opens in a new tab)</span>
      </Link>
    </div>
  );
}
