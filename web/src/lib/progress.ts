import { useSyncExternalStore } from "react";

// Loads a visitor is waiting on (a cold route chunk, a page's first data), counted for the top progress bar and
// <main>'s aria-busy. Background reads never go through here.

let pending = 0;
const subs = new Set<() => void>();

// Deferred: React.lazy starts its load during a render, where a synchronous store update is not allowed.
const emit = () => queueMicrotask(() => subs.forEach((f) => f()));

/** Counts `p` as a pending load until it settles, either way; returns `p` itself. */
export function trackLoad<T>(p: Promise<T>): Promise<T> {
  pending++;
  emit();
  const done = () => {
    pending--;
    emit();
  };
  p.then(done, done);
  return p;
}

const subscribe = (f: () => void) => {
  subs.add(f);
  return () => {
    subs.delete(f);
  };
};

/** True while any tracked load is pending. */
export const useLoading = (): boolean => useSyncExternalStore(subscribe, () => pending > 0, () => false);
