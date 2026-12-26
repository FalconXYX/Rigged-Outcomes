import { useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";

/** Tracks an element's content-box size with ResizeObserver. */
export function useSize<T extends HTMLElement = HTMLDivElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      setSize((s) =>
        Math.round(s.width) === Math.round(r.width) && Math.round(s.height) === Math.round(r.height)
          ? s
          : { width: Math.round(r.width), height: Math.round(r.height) },
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return [ref, size] as const;
}

function subscribeResize(cb: () => void) {
  window.addEventListener("resize", cb);
  return () => window.removeEventListener("resize", cb);
}

/** The window's inner height, re-read on resize. */
export const useViewportHeight = () => useSyncExternalStore(subscribeResize, () => window.innerHeight, () => 900);

/** px from the page's top to where an element is laid out: one that is still sliding in counts as arrived. */
const topOf = (el: HTMLElement | null): number => (el ? el.offsetTop + topOf(el.offsetParent as HTMLElement | null) : 0);

/**
 * The height the window leaves a chart, so it ends on the first screen: from the top of the box `ref` is on down to
 * `below` px above the window's edge, `least` px at least and `most` at most.
 */
export function useRoom(ref: RefObject<HTMLElement | null>, below: number, least: number, most = 560): number {
  const vh = useViewportHeight();
  const [top, setTop] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setTop(topOf(el));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(document.body);
    ro.observe(el.parentElement!); // a line that wraps above the box needn't change the page's height
    return () => ro.disconnect();
  }, [ref, vh]);
  return Math.min(most, Math.max(least, vh - top - below));
}

/** True when the user asked for reduced motion. */
export const prefersReducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
