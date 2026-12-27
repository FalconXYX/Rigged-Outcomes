import { Component, Suspense, lazy, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { AnchoredOverlay, Button, SkeletonBox } from "@primer/react";
import { PlusIcon } from "@primer/octicons-react";
import { useDelayed, useExit } from "../lib/motion";
import { ErrorNote } from "./ui";
import "./add-market.css";

// "Add a market" in the home page's header: a box under it where a Polymarket link is pasted, its market looked
// up and added to the main page (or watched until it closes). The box is its own chunk
// (views/home/AddMarketBox.tsx), preloaded when the pointer or focus reaches the button.

const load = () => import("../views/home/AddMarketBox");
// a failed preload would trip App's stale-chunk reload, so offline hovers skip it and failures stay quiet
const preload = () => {
  if (navigator.onLine) load().catch(() => {});
};

/** Shown only when the chunk is still loading after the pending delay. */
function BoxSkeleton() {
  if (!useDelayed(true)) return null;
  return (
    <div className="am-box">
      <SkeletonBox height="var(--base-size-12)" width="40%" />
      <SkeletonBox height="var(--base-size-32)" />
    </div>
  );
}

class ChunkBoundary extends Component<{ retry: () => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="am-box">
        <ErrorNote error={new Error("Check the connection, then retry.")} title="Couldn’t open this box.">
          <Button size="small" onClick={this.props.retry}>
            Retry
          </Button>
        </ErrorNote>
      </div>
    );
  }
}

// Turnstile's corner box sits outside the overlay: a press there keeps the box open.
const corner: RefObject<HTMLElement | null> = {
  get current() {
    return document.querySelector<HTMLElement>(".ts-corner");
  },
};

export function AddMarket() {
  const [open, setOpen] = useState(false);
  const [outside, setOutside] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const { shown, closing } = useExit(open);
  const anchor = useRef<HTMLButtonElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const Box = useMemo(() => lazy(load), [attempt]);

  const close = (gesture: string) => {
    if (!open) return; // already fading out
    setOutside(gesture === "click-outside"); // focus stays where the visitor clicked
    setOpen(false);
  };

  return (
    <AnchoredOverlay
      open={shown}
      onOpen={() => {
        setOutside(false);
        setOpen(true);
      }}
      onClose={close}
      anchorRef={anchor}
      renderAnchor={(props) => (
        <Button
          {...props}
          ref={anchor}
          aria-haspopup="dialog"
          aria-label="Add a market"
          size="small"
          leadingVisual={PlusIcon}
          className="ro-btn-key"
          onPointerEnter={preload}
          onFocus={preload}
        >
          Add<span className="am-wide"> a market</span>
        </Button>
      )}
      align="end"
      width="large"
      className={closing ? "ro-overlay am-overlay is-closing" : "ro-overlay am-overlay"}
      focusTrapSettings={closing ? { disabled: true } : { initialFocusRef: field }}
      focusZoneSettings={{ disabled: true }}
      overlayProps={{
        role: "dialog",
        "aria-label": "Add a market",
        initialFocusRef: field,
        preventFocusOnClose: outside,
        ignoreClickRefs: [anchor, corner],
      }}
    >
      <ChunkBoundary key={attempt} retry={() => setAttempt((a) => a + 1)}>
        <Suspense fallback={<BoxSkeleton />}>
          <Box onClose={() => close("close")} field={field} />
        </Suspense>
      </ChunkBoundary>
    </AnchoredOverlay>
  );
}
