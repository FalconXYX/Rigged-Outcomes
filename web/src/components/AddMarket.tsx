import { Suspense, lazy, useCallback, useEffect, useId, useRef, useState } from "react";
import "./add-market.css";

// "+ Add a market" in the home page's header: a box under it where a Polymarket link is pasted, its market looked
// up and added to the main page (or watched until it closes). The box is its own chunk
// (views/home/AddMarketBox.tsx), fetched on the first click, so the landing page ships only this button. Escape,
// the box's close button or a click outside it closes it.

const Box = lazy(() => import("../views/home/AddMarketBox"));

/** The "+" of "+ Add a market" (and of "+ Add to main page", views/watchlist/controls.tsx). */
export const PlusGlyph = () => (
  <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden>
    <path d="M6 2v8M2 6h8" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
  </svg>
);

export function AddMarket() {
  const [open, setOpen] = useState(false);
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const close = useCallback((refocus = true) => {
    setOpen(false);
    if (refocus) button.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close();
      }
    };
    // the bot check may show its own box at the page's corner: a click there keeps this one open
    const onDown = (e: PointerEvent) => {
      const t = e.target;
      if (!(t instanceof Node) || box.current?.contains(t) || button.current?.contains(t)) return;
      if (t instanceof Element && t.closest("iframe")) return;
      close(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [open, close]);

  return (
    <div className="am">
      <button
        ref={button}
        type="button"
        className="am-trigger"
        aria-label="Add a market"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
      >
        <PlusGlyph />
        <span>
          Add<span className="am-wide"> a market</span>
        </span>
      </button>
      {open && (
        <div ref={box} id={id} className="am-pop" role="dialog" aria-label="Add a market">
          <Suspense fallback={<p className="am-loading">Loading…</p>}>
            <Box onClose={() => close()} />
          </Suspense>
        </div>
      )}
    </div>
  );
}
