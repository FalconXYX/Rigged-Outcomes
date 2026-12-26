import * as d3 from "d3";
import { PERSON, SEA, SPY, WHALE } from "../../components/who";
import { cssVar, duration } from "../../lib/motion";
import { THEME_EVENT, resolveTheme } from "../../lib/theme";
import { prefersReducedMotion } from "../../lib/useSize";
import { font } from "../traders/paint";
import { clamp, createScene, lerp, smooth, type Env } from "./heroScene";

/*
 * Runs the hero's scene (heroScene.ts) on its canvas: size, colours, the clock, replays, pause, reduced motion, the
 * pointer and the step labels. It asks for a frame only while the picture is in view and something in it moves.
 *
 * Under 1012 px the canvas is a window on a wider scene. It glides along with the story and rests on the chart; a step
 * that is tapped or focused brings it there, and then it goes back.
 */

/** The story's second and the visitor's pause, kept for the visit: opening home again goes on from there. */
export const visit = { t: 0, paused: false };

/** Seconds the window takes to a step, and back. */
const OUT = 0.9;
const BACK = 1.5;
/** How much faster the story runs to its end when a step is asked for before that. */
const RUSH = 6;
/** The step whose text is the picture's key. */
const KEY = 2;

const BLUES = ["--look-blue-1", "--look-blue-2", "--look-blue-3", "--look-blue-4"];
const triple = (css: string) => d3.rgb(css).formatRgb().slice(4, -1); // "r, g, b"

export type Stage = NonNullable<ReturnType<typeof openStage>>;

/**
 * Null when the canvas can't draw: the text and the four steps then stand on their own. `onPlaying` hears whether the
 * picture is moving, or stands still because it is paused or, on a phone, has nothing left to show.
 */
export function openStage(hero: HTMLElement, onPlaying: (playing: boolean) => void) {
  const canvas = hero.querySelector("canvas")!;
  const copy = hero.querySelector(".hero-copy")!;
  const foot = hero.querySelector(".hero-foot")!;
  const steps = hero.querySelector<HTMLElement>(".hero-steps")!;
  const labels = [...steps.children] as HTMLElement[];
  const texts = [...hero.querySelector(".hero-said")!.children];
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  hero.dataset.live = ""; // the steps come in with the story from here on

  const scene = createScene({ person: new Path2D(PERSON), whale: new Path2D(WHALE), sea: new Path2D(SEA), spy: new Path2D(SPY) });
  const end = scene.begins[4];
  const settled = end + 1; // the last dots have come up
  const small = matchMedia("(max-width: 1011.98px)"); // as in hero.css
  const header = document.querySelector<HTMLElement>(".site-header")!.offsetHeight; // it covers the window's top
  const colours = new Map<string, string>();
  let blues: string[] = [];
  const env: Env = {
    ctx,
    W: 0,
    H: 0,
    foot: 0,
    narrow: false,
    copy: { x: 0, bottom: 0 },
    t: visit.paused ? Math.max(visit.t, scene.rest) : visit.t,
    dt: 0,
    dark: false,
    pointer: { x: 0, y: 0, inside: false, touch: false },
    fade: [1, 1, 1, 1],
    since: [Infinity, Infinity, Infinity, Infinity],
    rgba(token, a = 1) {
      let c = colours.get(token);
      if (!c) colours.set(token, (c = triple(cssVar(token))));
      return `rgba(${c}, ${a})`;
    },
    ramp: (t, a = 1) => `rgba(${blues[Math.round(clamp(t) * 90)]}, ${a})`,
    font,
  };
  let still = false; // reduced motion
  let step = -1; // the step pointed at, focused or, in a narrow window, visited
  let asked = false; // for a step or, with Play, for the story, since the visitor paused
  let idle = 0; // seconds since the visitor last did something
  let seen = false;
  let scale = 0; // canvas pixels per CSS pixel
  let frame = 0;
  let last = 0;
  let mouse: PointerEvent | null = null; // its last move, while it is on the picture

  // the window on the scene: its left edge, where its glide began and how many seconds ago, and whether it stays at its step
  let laid: ReturnType<typeof scene.layout>;
  let cam = 0;
  let from = 0;
  let gone = Infinity;
  let held = true;

  const density = () => Math.min(devicePixelRatio, 2);
  /** Step i's part is being played again, or will be when the window is there. */
  const replays = (i: number) => env.since[i] < (env.narrow ? scene.stay : scene.replay)[i];
  const replaying = () => env.since.some((_, i) => replays(i));
  /** Step i has the keyboard's focus. */
  const keyed = (i: number) => labels[i].querySelector(":focus-visible") != null;
  const gliding = () => gone < (step < 0 ? BACK : OUT);
  /** The story is told and nothing that drifts is in the window: a phone's picture has come to rest. */
  const over = () => env.t > settled && step < 0 && !gliding() && cam > laid.clear;

  /** Reads the boxes and the colours again and lays the scene out in them. The story goes on where it is. */
  function fit() {
    const box = canvas.getBoundingClientRect();
    if (!box.width) return;
    const text = copy.getBoundingClientRect();
    scale = density();
    canvas.width = Math.round(box.width * scale);
    canvas.height = Math.round(box.height * scale);
    env.W = box.width;
    env.H = box.height;
    env.foot = Math.max(0, box.bottom - foot.getBoundingClientRect().top);
    if (env.narrow !== small.matches) {
      // the mouse on a step, or a visit to one: the other layout wouldn't hear it end
      env.narrow = small.matches;
      gone = Infinity;
      held = true;
      if (step >= 0 && !keyed(step)) step = -1;
    }
    env.copy = { x: text.left - box.left, bottom: text.bottom - box.top };
    colours.clear();
    blues = d3.quantize(d3.piecewise(d3.interpolateRgb, BLUES.map(cssVar)), 91).map(triple);
    env.dark = resolveTheme() === "dark";
    still = prefersReducedMotion();
    if (still) {
      env.t = Math.max(env.t, scene.rest);
      env.since.fill(Infinity);
      gone = Infinity;
    }
    laid = scene.layout(env);
    steps.style.setProperty("--hero-columns", `${d3.pairs(laid.starts, (a, b) => `${b - a}px`).join(" ")} 1fr`);
    glide(0);
    paint();
    wake();
  }

  function paint() {
    if (scale !== density()) return fit(); // the window went to a screen of another density
    ctx!.setTransform(scale, 0, 0, scale, 0, 0);
    ctx!.clearRect(0, 0, env.W, env.H);
    if (mouse) Object.assign(env.pointer, spot(mouse)); // the window glides under a mouse at rest
    const left = -cam * scale;
    ctx!.save();
    // at rest on whole canvas pixels, so that the scene can show its kept picture
    ctx!.setTransform(scale, 0, 0, scale, env.t < end || gliding() ? left : Math.round(left), 0);
    scene.draw(env);
    ctx!.restore();
    follow();
  }

  /**
   * The steps go with the picture. In a narrow window each one's line fills as the story passes it, and one line of text
   * goes with the step on show; once the story is told that is the key.
   */
  function follow() {
    const { begins, labelAt, stay } = scene;
    const on = step >= 0 ? step : env.narrow && env.t < end ? d3.bisectRight(begins, env.t) - 1 : -1;
    labels.forEach((li, i) => {
      li.toggleAttribute("data-in", visit.paused || env.t >= labelAt[i]);
      li.toggleAttribute("data-on", i === on);
      if (!env.narrow) return;
      const done = i === step && replays(i) ? env.since[i] / stay[i] : (env.t - begins[i]) / (begins[i + 1] - begins[i]);
      li.style.setProperty("--done", clamp(done).toFixed(3));
    });
    texts.forEach((text, i) => text.toggleAttribute("data-on", i === (on < 0 ? KEY : on)));
    onPlaying(!visit.paused && !over());
  }

  /** Moves the clocks on and eases each part's strength to where it should be; at once when dt is 0. */
  function pass(dt: number) {
    env.dt = dt;
    const waits = env.narrow ? step >= 0 : env.since.some((s) => s < 0); // a step asked for waits for the end of the story
    if (waits && env.t < settled) env.t += dt * RUSH;
    else if (!visit.paused) env.t += dt;
    const k = dt > 0 ? 1 - Math.exp(-dt * 9) : 1;
    for (let i = 0; i < 4; i++) {
      env.since[i] += dt;
      const cut = i === 2 && step === 0 && env.W < laid.clear; // a phone's edge would halve the icons while Fetch is on show
      env.fade[i] += ((step < 0 || step === i ? 1 : cut ? 0 : 0.25) - env.fade[i]) * k;
    }
    glide(dt);
  }

  /** Moves the window on, to its step or along with the story. */
  function glide(dt: number) {
    if (step >= 0 && !held && !replays(step)) goTo(-1);
    gone += dt;
    cam = lerp(from, step < 0 ? scene.pan(env.t) : laid.stops[step], smooth(gone / (step < 0 ? BACK : OUT)));
  }

  /**
   * Sends the window to step i, or back to the story (-1). It stays there; with `plays` the step's part starts again as the
   * window arrives, and it stays until that is over.
   */
  function goTo(i: number, plays = false) {
    asked = true;
    from = cam;
    gone = still ? Infinity : 0;
    step = i;
    held = !plays || still;
    if (i < 0) return;
    if (visit.paused) env.t = Math.max(env.t, scene.rest); // as in play()
    const way = Math.abs(laid.stops[i] - cam) > 8 ? OUT * 0.75 : 0;
    env.since[i] = held ? Infinity : -Math.max(0.25, way, (settled - env.t) / RUSH);
  }

  function tick(now: number) {
    frame = 0;
    // the picture has settled a second after the last touch: 30 frames a second are plenty for the slow drift that is left
    if (env.t < scene.rest || idle < 1 || replaying() || gliding() || now - last > 30) {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      idle += dt;
      pass(dt);
      paint();
    }
    wake();
  }

  /** Asks for the next frame while something moves; paused, that is only a step asked for again. A hidden tab gets none. */
  function wake() {
    if (frame || !seen || still) return;
    if (visit.paused ? asked && (replaying() || gliding()) : !over() || idle < 1) frame = requestAnimationFrame(tick);
  }

  /**
   * Is the picture in view? Nothing in it moves behind a wide window's steps. In a narrow one the story waits until half of
   * it is on the screen, or a screenful; what the visitor asks for doesn't wait.
   */
  function see() {
    const { top, bottom, height } = canvas.getBoundingClientRect();
    const shows = Math.min(bottom - env.foot, innerHeight) - Math.max(top, header);
    seen = shows > (seen || asked || !env.narrow ? 0 : Math.min(height, innerHeight - header) / 2);
    wake();
  }

  /** Shows a change: in the next frames, or in one picture while none run. */
  function show() {
    if (!scale) return; // not laid out yet
    idle = 0;
    see();
    if (frame) return;
    pass(0);
    paint();
  }

  /**
   * Plays step i's part again once the story has been told. A press doesn't wait for that but runs the rest of it first, and a
   * story paused halfway is finished at once.
   */
  function play(i: number, pressed = false) {
    asked = true;
    if (visit.paused) env.t = Math.max(env.t, scene.rest);
    if (still || replays(i)) return;
    if (env.t >= end) env.since[i] = 0;
    else if (pressed) env.since[i] = -(settled - env.t) / RUSH;
  }

  /** Lights step i's part, or with -1 all of them again. */
  function point(i: number) {
    step = i;
    if (i >= 0 && !visit.paused) play(i);
    show();
  }

  function pointer(e: PointerEvent, inside: boolean) {
    if (!inside && !env.pointer.inside) return;
    env.pointer = { ...spot(e), inside, touch: e.pointerType === "touch" };
    mouse = inside && !env.pointer.touch ? e : null;
    show();
  }

  /** Where in the scene the pointer is. */
  function spot(e: PointerEvent) {
    const box = canvas.getBoundingClientRect();
    return { x: e.clientX - box.left + cam, y: e.clientY - box.top };
  }

  const open = new AbortController();
  const { signal } = open;
  // a mouse follows; a finger taps, and what it tapped stays lit until the next tap, wherever that is
  const on = (e: PointerEvent) => (env.narrow ? canvas : hero).contains(e.target as Node);
  hero.addEventListener("pointermove", (e) => e.pointerType !== "touch" && pointer(e, on(e)), { signal });
  hero.addEventListener("pointerleave", (e) => e.pointerType !== "touch" && pointer(e, false), { signal });
  document.addEventListener("pointerup", (e) => e.pointerType === "touch" && pointer(e, env.t > end && on(e)), { signal });
  window.addEventListener("scroll", () => mouse && show(), { signal }); // the page goes on under a mouse at rest
  window.addEventListener(THEME_EVENT, fit, { signal });
  matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", fit, { signal });
  document.fonts.addEventListener("loadingdone", show, { signal }); // "News breaks" is drawn, not text on the page
  canvas.addEventListener("contextrestored", fit, { signal }); // emptied when the graphics card restarts
  // the window goes to a screen of another density while nothing is drawn
  const sharpen = () =>
    matchMedia(`(resolution: ${devicePixelRatio}dppx)`).addEventListener("change", () => (fit(), sharpen()), { once: true, signal });
  sharpen();
  const sizes = new ResizeObserver(fit); // calls once as it starts, before the first paint
  for (const el of [canvas, copy, foot]) sizes.observe(el);
  const view = new IntersectionObserver(see, { rootMargin: `-${header}px 0px 0px`, threshold: d3.range(0, 1, 0.05) });
  view.observe(canvas);

  return {
    /** The mouse comes to step i, or leaves it. */
    enter: (i: number) => env.narrow || point(i),
    leave: (i: number) => env.narrow || (step === i && point(-1)),
    /** The keyboard comes to step i, or leaves it: a narrow window stays there that long. */
    focus(i: number) {
      if (!env.narrow) return point(i);
      goTo(i);
      show();
    },
    blur(i: number) {
      if (step !== i || !held) return;
      if (!env.narrow) return point(-1);
      goTo(-1);
      show();
    },
    /** Step i is tapped, clicked or entered. */
    press(i: number) {
      if (!env.narrow) play(i, true);
      else if (still && step === i && !keyed(i)) goTo(-1); // nothing glides: the step is simply on show, until it is tapped again
      else {
        goTo(i, true);
        held ||= keyed(i);
      }
      show();
    },
    /** Pauses, plays on, or tells the story again when a phone's picture has come to rest. */
    toggle() {
      asked = visit.paused || over(); // Play asks for the story, and Pause holds a step's part too
      if (!over()) {
        visit.paused = !visit.paused;
        return show();
      }
      // a short fade, not a cut, from the end back to the beginning
      canvas.animate({ opacity: [1, 0] }, duration("--ro-duration-close")).onfinish = () => {
        visit.paused = false;
        env.t = 0;
        env.pointer.inside = false;
        scene.reset();
        show();
      };
    },
    close() {
      visit.t = env.t;
      seen = false;
      cancelAnimationFrame(frame);
      open.abort();
      sizes.disconnect();
      view.disconnect();
    },
  };
}
