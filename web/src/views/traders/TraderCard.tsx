import { useLayoutEffect, type RefObject } from "react";
import type { TraderCategory } from "../../types";
import { WhoIcon } from "../../components/who";
import { CAT_COLOR } from "./paint";
import { duration } from "../../lib/motion";
import "./cards.css";

/** A category's key: a whale for Normal, the hat and glasses for the flagged ones, in the category's colour. */
export const CategoryKey = ({ category }: { category: TraderCategory }) => <WhoIcon who={category === "normal" ? "whale" : "spy"} color={CAT_COLOR[category]} />;

/* ── Pinned details card ───────────────────────────────────────────── */

/**
 * The charts unmount a pinned card the moment its pin clears (close button, Escape, an outside click, a
 * toggle, a zoom), so useExit inside the card can't outlive it: its exit plays on an inert copy left in its
 * place, removed once the .ro-pop close animation ends.
 */
export function useExitCopy(ref: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    return () => {
      const parent = el.parentNode;
      if (!parent) return;
      const next = el.nextSibling;
      const copy = el.cloneNode(true) as HTMLElement;
      queueMicrotask(() => {
        // StrictMode's rehearsal unmount leaves the card in place; a chart that unmounted whole takes its parent.
        if (el.isConnected || !parent.isConnected) return;
        copy.classList.add("is-closing");
        copy.setAttribute("aria-hidden", "true");
        copy.inert = true;
        parent.insertBefore(copy, next?.parentNode === parent ? next : null);
        window.setTimeout(() => copy.remove(), duration("--ro-duration-close"));
      });
    };
  }, [ref]);
}
