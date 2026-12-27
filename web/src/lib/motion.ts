import { useEffect, useState } from "react";
import { cubicBezier } from "./bezier";
import { prefersReducedMotion } from "./useSize";

// JS reads motion.css's tokens here, so a d3 transition, a timer or the Web Animations API moves with the same
// timing as the CSS. Reduced motion is already in the tokens' values.

/** A custom property's live value on <html>. */
export const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** A duration token in ms ("300ms" → 300, "0.3s" → 300). */
export function duration(name: string): number {
  const v = cssVar(name);
  const n = parseFloat(v);
  if (!Number.isFinite(n)) return 0;
  return v.endsWith("ms") ? n : v.endsWith("s") ? n * 1000 : n;
}

/** An easing token's CSS timing function, for the Web Animations API. */
export const easing = (name: string) => cssVar(name) || "linear";

const curves = new Map<string, (t: number) => number>();

/** An easing token as a function of t, for d3 and timers. */
export function ease(name: string): (t: number) => number {
  const css = easing(name);
  let curve = curves.get(css);
  if (!curve) {
    const p = /cubic-bezier\(([^)]*)\)/.exec(css)?.[1].split(",").map(Number) ?? [];
    curve = p.length === 4 && p.every(Number.isFinite) ? cubicBezier(p[0], p[1], p[2], p[3]) : (t: number) => t;
    curves.set(css, curve);
  }
  return curve;
}

/** True once `on` has stayed true for the delay token (a spinner only for waits that outlast it). */
export function useDelayed(on: boolean, name = "--ro-delay-pending"): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!on) return;
    const timer = window.setTimeout(() => setLate(true), duration(name));
    return () => {
      window.clearTimeout(timer);
      setLate(false);
    };
  }, [on, name]);
  return on && late;
}

/** Keeps something mounted for --ro-duration-close after `open` turns false, so it can play its exit. */
export function useExit(open: boolean): { shown: boolean; closing: boolean } {
  const [shown, setShown] = useState(open);
  useEffect(() => {
    if (open) {
      setShown(true);
      return;
    }
    const timer = window.setTimeout(() => setShown(false), duration("--ro-duration-close"));
    return () => window.clearTimeout(timer);
  }, [open]);
  return { shown: open || shown, closing: !open && shown };
}

/** Runs `update` inside a view transition, or directly (returning null) without the API, under reduced motion or in a hidden tab. */
export function viewTransition(update: () => void): ViewTransition | null {
  if (typeof document.startViewTransition !== "function" || prefersReducedMotion() || document.visibilityState === "hidden") {
    update();
    return null;
  }
  return document.startViewTransition(update);
}
