// Keeps phone keyboards off the field being typed in, and off the button that sends it (spec rule 26).

/** how long to wait for the keyboard's resize before scrolling anyway */
const KEYBOARD_WAIT_MS = 300;

const TEXT_FIELD =
  'input:not([type="checkbox"], [type="radio"], [type="range"], [type="button"], [type="submit"], [type="reset"], [type="file"], [type="color"], [type="hidden"]), textarea, [contenteditable=""], [contenteditable="true"]';

/** The submit button of the field's form, when it has one. */
function sendButton(field: Element): HTMLElement | null {
  const form = (field as HTMLInputElement).form;
  if (!form) return null;
  for (const el of form.elements) {
    if ((el instanceof HTMLButtonElement || el instanceof HTMLInputElement) && el.type === "submit") return el;
  }
  return null;
}

/** Sets --ro-keyboard-inset on <html> (the keyboard's height over the layout viewport) and scrolls focused fields clear of it. */
export function initKeyboardSafety(): void {
  const vv = window.visualViewport;
  if (!vv) return;
  const root = document.documentElement;
  const setInset = () =>
    root.style.setProperty("--ro-keyboard-inset", `${Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop))}px`);
  setInset();
  vv.addEventListener("resize", setInset);
  vv.addEventListener("scroll", setInset);

  const coarse = window.matchMedia("(pointer: coarse)");
  document.addEventListener("focusin", (e) => {
    const field = e.target;
    if (!coarse.matches || !(field instanceof HTMLElement) || !field.matches(TEXT_FIELD)) return;
    const reveal = () => {
      vv.removeEventListener("resize", reveal);
      window.clearTimeout(timer);
      if (document.activeElement !== field) return;
      const send = sendButton(field);
      const below = send !== null && send.getBoundingClientRect().top > field.getBoundingClientRect().top;
      (below ? send : field).scrollIntoView({ block: "nearest" });
    };
    vv.addEventListener("resize", reveal);
    const timer = window.setTimeout(reveal, KEYBOARD_WAIT_MS);
  });
}
