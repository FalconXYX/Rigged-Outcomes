import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { duration, easing } from "../../lib/motion";

/*
 * FLIP reorder for a keyed list. Call `snapshot()` right before the state change that reorders the items (it
 * records where every item is now); after React commits the new order, the layout effect measures again and slides
 * each item from its old spot to its new one with the Web Animations API, so nothing lingers in inline styles.
 * Items new to the list fade in, and so does one that comes from over a screen away: a list that gets shorter can
 * scroll the window past many of them. Reduced motion zeroes the reorder token, and every item that moved fades in.
 */

export function useFlip(orderKey: string) {
  const nodes = useRef(new Map<string, HTMLElement>());
  const callbacks = useRef(new Map<string, (el: HTMLElement | null) => void>());
  const before = useRef<Map<string, DOMRect> | null>(null);

  /** Stable ref callback per key (so React doesn't re-attach every render). */
  const register = useCallback((key: string) => {
    let cb = callbacks.current.get(key);
    if (!cb) {
      cb = (el) => {
        if (el) nodes.current.set(key, el);
        else nodes.current.delete(key);
      };
      callbacks.current.set(key, cb);
    }
    return cb;
  }, []);

  const snapshot = useCallback(() => {
    const m = new Map<string, DOMRect>();
    nodes.current.forEach((el, k) => m.set(k, el.getBoundingClientRect()));
    before.current = m;
  }, []);

  useLayoutEffect(() => {
    const prev = before.current;
    before.current = null;
    if (!prev || typeof HTMLElement === "undefined" || !("animate" in HTMLElement.prototype)) return;
    const move = { id: "ro-slide", duration: duration("--ro-duration-reorder"), easing: easing("--motion-easing-move") };
    const enter = { duration: duration("--ro-duration-enter"), easing: easing("--motion-easing-enter") };
    nodes.current.forEach((el, k) => {
      const o = prev.get(k);
      el.getAnimations().forEach((a) => a.id === move.id && a.cancel()); // `prev` has it where that slide had brought it
      const n = el.getBoundingClientRect();
      const dx = o ? o.left - n.left : 0;
      const dy = o ? o.top - n.top : Infinity;
      if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
      // zIndex: over the ones that fade in, so no two are ever printed on each other
      if (move.duration > 0 && Math.abs(dy) < window.innerHeight)
        el.animate([{ transform: `translate(${dx}px, ${dy}px)`, zIndex: 1 }, { transform: "none", zIndex: 1 }], move);
      else el.animate([{ opacity: 0 }, { opacity: 1 }], enter);
    });
  }, [orderKey]);

  return { register, snapshot, nodes };
}

/**
 * What to render of a list on its way to `target` (`settled`: it is there): the items that leave fade out first, then
 * the rest slide and the new ones fade in. A change on the way starts from where things are. What else `target` holds
 * changes with its keys.
 */
export function useFlipList<T extends { keys: string[] }>(target: T) {
  const [shown, setShown] = useState(target);
  const { register, snapshot, nodes } = useFlip(JSON.stringify(shown));
  const next = JSON.stringify(target);
  const settled = next === JSON.stringify(shown);
  useLayoutEffect(() => {
    if (settled) return;
    const fade = { duration: duration("--ro-duration-hover"), easing: easing("--motion-easing-exit"), fill: "forwards" } as const;
    const leaving = shown.keys.filter((k) => !target.keys.includes(k)).map((k) => nodes.current.get(k)?.animate({ opacity: 0 }, fade));
    const commit = () => {
      snapshot();
      setShown(target);
    };
    if (!leaving.length) return commit();
    const timer = window.setTimeout(commit, fade.duration);
    return () => {
      window.clearTimeout(timer);
      leaving.forEach((f) => f?.cancel());
    };
  }, [next]); // eslint-disable-line react-hooks/exhaustive-deps
  return { shown, settled, register };
}
