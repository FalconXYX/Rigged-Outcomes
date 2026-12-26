import { useCallback, useLayoutEffect, useRef } from "react";
import { duration, easing } from "../../lib/motion";

/*
 * FLIP reorder for a keyed list. Call `snapshot()` right before the state change that reorders the items (it
 * records where every item is now); after React commits the new order, the layout effect measures again and slides
 * each item from its old spot to its new one with the Web Animations API, so nothing lingers in inline styles.
 * Items new to the list fade in. Reduced motion zeroes the reorder token, so items then appear in place.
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
    const move = { duration: duration("--ro-duration-reorder"), easing: easing("--motion-easing-move") };
    const enter = { duration: duration("--ro-duration-enter"), easing: easing("--motion-easing-enter") };
    nodes.current.forEach((el, k) => {
      const o = prev.get(k);
      if (!o) {
        if (enter.duration > 0) el.animate([{ opacity: 0 }, { opacity: 1 }], enter);
        return;
      }
      if (move.duration <= 0) return;
      const n = el.getBoundingClientRect();
      const dx = o.left - n.left;
      const dy = o.top - n.top;
      if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
      el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], move);
    });
  }, [orderKey]);

  return { register, snapshot };
}
