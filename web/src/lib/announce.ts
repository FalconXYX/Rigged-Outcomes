/** The id of the page's one polite live region (App renders it, empty and visually hidden). */
export const ANNOUNCER_ID = "announcer";

let clear = 0;

/**
 * Says `text` to screen readers without moving focus: the result of an action
 * that changed the page somewhere else (a new sort order, a market now
 * watched). The region is emptied first so the same words are read again, and
 * again a few seconds later so they are not found by a reader passing through.
 */
export function announce(text: string) {
  const el = document.getElementById(ANNOUNCER_ID);
  if (!el) return;
  window.clearTimeout(clear);
  el.textContent = "";
  clear = window.setTimeout(() => {
    el.textContent = text;
    clear = window.setTimeout(() => {
      el.textContent = "";
    }, 6000);
  }, 60);
}
