import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import * as d3 from "d3";
import { duration, ease } from "../../lib/motion";
import { sameDomain, zoomDomain, type Domain } from "./domain";

/**
 * Animates a small vector of numbers toward `target` over the duration token, on the move easing. The token is
 * 0ms under reduced motion, so the change is then instant. The first value is the first target.
 */
export function useTweened(target: readonly number[], token = "--ro-duration-chart"): number[] {
  const [value, setValue] = useState<number[]>(() => [...target]);
  const cur = useRef<number[]>([...target]);
  const key = target.map((v) => (isFinite(v) ? v.toFixed(4) : String(v))).join(",");

  useEffect(() => {
    const from = cur.current;
    const to = [...target];
    if (from.length === to.length && from.every((v, i) => Math.abs(v - to[i]) < 1e-9)) return;
    const ms = duration(token);
    if (ms <= 0 || from.length !== to.length) {
      cur.current = to;
      setValue(to);
      return;
    }
    const curve = ease("--motion-easing-move");
    const timer = d3.timer((elapsed) => {
      const p = Math.min(1, elapsed / ms);
      const e = curve(p);
      const v = to.map((t, i) => from[i] + (t - from[i]) * e);
      cur.current = v;
      setValue(v);
      if (p >= 1) timer.stop();
    });
    return () => timer.stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, token]);

  return value;
}

/** Returns `value` once it has stopped changing for `delay` ms. */
export function useSettled<T>(value: T, delay: number, equal: (a: T, b: T) => boolean = Object.is): T {
  const [settled, setSettled] = useState(value);
  const latest = useRef(value);
  latest.current = value;
  useEffect(() => {
    if (equal(settled, value)) return;
    const id = window.setTimeout(() => setSettled(latest.current), delay);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, delay]);
  return settled;
}

/** matchMedia as state. */
export function useMedia(query: string): boolean {
  const [match, setMatch] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setMatch(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return match;
}

/** Follows `value`, but updates at most once every `ms` (leading + trailing). */
export function useThrottled<T>(value: T, ms: number, equal: (a: T, b: T) => boolean = Object.is): T {
  const [out, setOut] = useState(value);
  const last = useRef(0);
  const latest = useRef(value);
  latest.current = value;
  useEffect(() => {
    if (equal(out, value)) return;
    const now = performance.now();
    const wait = Math.max(0, last.current + ms - now);
    const id = window.setTimeout(() => {
      last.current = performance.now();
      setOut(latest.current);
    }, wait);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, ms]);
  return out;
}

/** The span on screen: `put` where a drag or a zoom has it, or gliding there over a duration token. `heading` is where it ends up. */
export function useSpan(first: Domain) {
  const [domain, setDomain] = useState(first);
  const [target, setTarget] = useState<Domain | null>(null);
  const live = useRef(domain);
  live.current = domain;
  const glide = useRef<d3.Timer | null>(null);
  useEffect(() => () => glide.current?.stop(), []);

  const put = useCallback((d: Domain) => {
    glide.current?.stop();
    setTarget(null);
    setDomain(d);
  }, []);

  const glideTo = useCallback(
    (to: Domain, token: string) => {
      const from = live.current;
      const ms = duration(token);
      if (ms <= 0 || sameDomain(from, to, 0)) {
        put(to);
        return;
      }
      glide.current?.stop();
      setTarget(to);
      const curve = ease("--motion-easing-move");
      const c0 = (from[0] + from[1]) / 2;
      const c1 = (to[0] + to[1]) / 2;
      // the width goes by its logarithm, so a zoom from a month to an hour keeps one pace
      const w0 = Math.log(from[1] - from[0]);
      const w1 = Math.log(to[1] - to[0]);
      const timer = d3.timer((elapsed) => {
        if (elapsed >= ms) {
          put(to);
          return;
        }
        const e = curve(elapsed / ms);
        const c = c0 + (c1 - c0) * e;
        const w = Math.exp(w0 + (w1 - w0) * e);
        setDomain([c - w / 2, c + w / 2]);
      });
      glide.current = timer;
    },
    [put],
  );

  return { domain, heading: target ?? domain, put, glideTo };
}

/** Runs `drop` when the page scrolls: what a still pointer read is gone until the pointer itself moves (ui.tsx's `moved`). */
export function useScrollDrop(drop: () => void) {
  const latest = useRef(drop);
  latest.current = drop;
  useEffect(() => {
    const on = () => latest.current();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
}

/** Two fingers on `ref`, whose first `width` px show `domain`, zoom it around their middle. */
export function usePinch(
  ref: RefObject<HTMLElement | null>,
  chart: { domain: Domain; full: Domain; width: number; onStart: () => void; onDomain: (d: Domain) => void },
) {
  const live = useRef(chart);
  live.current = chart;
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let from: { domain: Domain; mid: number; gap: number } | null = null;
    const grip = (e: TouchEvent) => {
      const on = [...e.touches].filter((t) => el.contains(t.target as Node));
      if (on.length !== 2) return null;
      const [a, b] = on;
      return {
        mid: ((a.clientX + b.clientX) / 2 - el.getBoundingClientRect().left) / live.current.width,
        gap: Math.max(1, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY)),
      };
    };
    // else the browser scrolls the page meanwhile
    const hold = (e: TouchEvent) => e.cancelable && e.preventDefault();
    const start = (e: TouchEvent) => {
      const at = grip(e);
      from = at && { domain: live.current.domain, ...at };
      if (!at) return;
      hold(e);
      live.current.onStart();
    };
    const move = (e: TouchEvent) => {
      const at = from && grip(e);
      if (!from || !at) return;
      hold(e);
      live.current.onDomain(zoomDomain(from.domain, live.current.full, from.gap / at.gap, from.mid, at.mid));
    };
    const end = () => (from = null);
    // not through React, whose touch listeners are passive and can't hold the page
    el.addEventListener("touchstart", start, { passive: false });
    el.addEventListener("touchmove", move, { passive: false });
    el.addEventListener("touchend", end);
    el.addEventListener("touchcancel", end);
    return () => {
      el.removeEventListener("touchstart", start);
      el.removeEventListener("touchmove", move);
      el.removeEventListener("touchend", end);
      el.removeEventListener("touchcancel", end);
    };
  }, [ref]);
}
