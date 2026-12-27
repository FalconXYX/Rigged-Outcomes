// Changing a market's tab: each whale moves from its place on one chart to its place on the next and changes colour on
// the way. Around them the old tab fades out, then the new one fades in, so the two are never printed over each other.
//
// A view takes part by marking its main chart: `data-travel` on the <svg>, and data-w={whaleKeys(rows, size)[i]} on
// each whale's own circle. The circle under a dot is a .look-halo or a .look-ring (ui.css).
import { interpolateRgb, median, timer } from "d3";
import { duration, ease, easing } from "../lib/motion";

/** One id per whale position that every tab works out alike: the wallet, and which of its positions by size. */
export function whaleKeys<T extends { id: string }>(rows: readonly T[], size: (r: T) => number): string[] {
  const seen = new Map<string, number>();
  const out: string[] = new Array(rows.length);
  rows
    .map((r, i) => ({ r, i, id: r.id.toLowerCase() }))
    .sort((a, b) => size(b.r) - size(a.r))
    .forEach(({ i, id }) => {
      const n = seen.get(id) ?? 0;
      seen.set(id, n + 1);
      out[i] = `${id}#${n}`;
    });
  return out;
}

interface Dot {
  x: number;
  y: number;
  r: number;
  fill: string;
  edge: string;
  a: number;
}

/** The whales as a view draws them, by id; on the view that leaves, as strong as they show now (a hidden series' are not there). */
function read(view: Element, box: DOMRect, leaves: boolean): Map<string, Dot> {
  const out = new Map<string, Dot>();
  const svg = view.querySelector("svg[data-travel]");
  const shown = (el: Element): number => (el === svg ? 1 : Number(getComputedStyle(el).opacity) * shown(el.parentElement!));
  svg?.querySelectorAll<SVGCircleElement>("circle[data-w]").forEach((c) => {
    const m = c.getScreenCTM();
    if (!m) return;
    const cx = c.cx.baseVal.value;
    const cy = c.cy.baseVal.value;
    const style = getComputedStyle(c);
    out.set(c.dataset.w!, {
      x: m.a * cx + m.c * cy + m.e - box.left,
      y: m.b * cx + m.d * cy + m.f - box.top,
      r: c.r.baseVal.value * m.a,
      fill: style.fill,
      edge: style.stroke === "none" ? "transparent" : style.stroke,
      a: Number(style.fillOpacity) * (leaves ? shown(c) : 1),
    });
  });
  return out;
}

/** Lands the whales on their way; null while none are. */
let land: (() => void) | null = null;
/** This device drew them at under 50 frames a second: from then on a tab changes by the two fades alone. */
let slow = false;
let arriving = false;
/** Whether the view now mounting has its whales travelling in: its chart then doesn't draw itself on top of that. */
export const whalesArrive = () => arriving;

/** `stage` holds the view, `change` puts the other tab's in its place. */
export function travel(stage: HTMLElement, change: () => void) {
  land?.();
  const fade = duration("--ro-duration-route");
  const ms = slow ? 0 : duration("--ro-duration-chart-zoom"); // 0 under reduced motion: the fades alone
  const box = stage.getBoundingClientRect();
  const old = stage.firstElementChild as HTMLElement;
  const from = ms ? read(old, box, true) : new Map<string, Dot>();

  const ghost = old.cloneNode(true) as HTMLElement;
  ghost.classList.add("market-ghost");
  ghost.inert = true;
  ghost.querySelectorAll("[id]").forEach((el) => !el.closest("defs") && el.removeAttribute("id"));
  const strength = Number(getComputedStyle(old).opacity); // under 1 when it was itself still fading in

  arriving = from.size > 0;
  change();
  arriving = false;

  const view = stage.firstElementChild as HTMLElement;
  stage.append(ghost);
  const gone = () => ghost.remove();
  ghost.animate({ opacity: [strength, 0] }, { duration: fade, easing: easing("--motion-easing-exit"), fill: "forwards" }).finished.then(gone, gone);
  view.animate({ opacity: [0, 1] }, { duration: fade, delay: fade, fill: "backwards", easing: easing("--motion-easing-enter") });
  const to = from.size ? read(view, box, false) : from;
  if (!to.size) return; // none there to travel to (Crowd volume, no trader analysis): they fade with their tab
  ghost.querySelectorAll("svg[data-travel] :is([data-w], .look-halo, .look-ring)").forEach((c) => c.remove());

  const canvas = document.createElement("canvas");
  canvas.className = "market-travel";
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.round(box.width);
  const h = Math.min(1000, Math.max(ghost.offsetHeight, view.offsetHeight)); // every chart they leave or reach lies in it
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  const g = canvas.getContext("2d")!;
  g.scale(dpr, dpr);
  const page = getComputedStyle(document.body).backgroundColor;
  const move = ease("--motion-easing-move");
  // in the new chart's own order, each with its gap and its edge, so nothing changes as they land
  const dots = [...new Set([...to.keys(), ...from.keys()])].map((k) => {
    const a = from.get(k) ?? { ...to.get(k)!, a: 0 };
    const b = to.get(k) ?? { ...from.get(k)!, a: 0 };
    return { a, b, fill: interpolateRgb(a.fill, b.fill), edge: interpolateRgb(a.edge, b.edge) };
  });
  const draw = (e: number) => {
    g.clearRect(0, 0, w, h);
    for (const { a, b, fill, edge } of dots) {
      const disc = (more: number, colour: string) => {
        g.fillStyle = colour;
        g.beginPath();
        g.arc(a.x + (b.x - a.x) * e, a.y + (b.y - a.y) * e, a.r + (b.r - a.r) * e + more, 0, Math.PI * 2);
        g.fill();
      };
      g.globalAlpha = a.a + (b.a - a.a) * e;
      disc(1.25, page);
      disc(0, fill(e));
      g.strokeStyle = edge(e);
      g.stroke();
    }
  };
  draw(0);
  stage.append(canvas);
  stage.classList.add("is-landing");

  // nothing waits for them: a press, a key or a second tab change lands them at once
  const done = () => {
    land = null;
    clock.stop();
    canvas.remove();
    stage.classList.remove("is-landing");
    window.removeEventListener("pointerdown", done, true);
    window.removeEventListener("keydown", done, true);
  };
  land = done;
  window.addEventListener("pointerdown", done, true);
  window.addEventListener("keydown", done, true);

  let last = 0;
  const gaps: number[] = [];
  const clock = timer((elapsed) => {
    const now = performance.now();
    if (last) gaps.push(now - last);
    last = now;
    // a window left in mid-move is no slow device: it comes back long after
    if (gaps.length === 8 || (elapsed >= ms && elapsed < 2 * ms)) slow = (median(gaps) ?? ms) > 20;
    if (slow || elapsed >= ms) done();
    else draw(move(elapsed / ms));
  });
}
