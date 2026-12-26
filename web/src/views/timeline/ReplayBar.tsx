import { useLayoutEffect, useRef, type CSSProperties, type FormEvent, type RefObject } from "react";
import { IconButton } from "@primer/react";
import { XIcon } from "@primer/octicons-react";
import { Segmented } from "../../components/ui";
import { fmtT } from "../../lib/format";
import { PauseGlyph, PlayGlyph } from "./marks";
import { Overview, type OverviewProps } from "./Overview";
import { SCRUB_STEPS, SPEEDS, useReplayFrames, useReplaySnapshot, type ReplayEngine, type Speed } from "./replay";

/**
 * The row under the chart, as a video player has it: Play, then the strip of the whole span. While the market plays,
 * the scrubber, the clock, the speeds and the way out stand in the strip's place. `right` is the chart's right edge.
 */
export function ReplayBar({ engine, right, ...strip }: OverviewProps & { engine: ReplayEngine; right: number }) {
  const r = useReplaySnapshot(engine);
  const on = r.active && !r.drawing;
  const play = useRef<HTMLButtonElement>(null);
  return (
    <div className="tl-transport">
      <IconButton
        ref={play}
        icon={on && r.playing ? PauseGlyph : PlayGlyph}
        size="large"
        className="ro-btn tl-play"
        aria-label={on && r.playing ? "Pause replay" : "Play the market"}
        tooltipDirection="n"
        onClick={() => engine.toggle()}
      />
      {on ? <Player engine={engine} style={{ left: strip.left, width: right - strip.left }} back={play} /> : <Overview {...strip} />}
    </div>
  );
}

/** The scrubber and the clock follow the playhead through DOM writes (no React render per frame). */
function Player({ engine, style, back }: { engine: ReplayEngine; style: CSSProperties; back: RefObject<HTMLButtonElement | null> }) {
  const r = useReplaySnapshot(engine);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const time = useRef<HTMLSpanElement>(null);

  useReplayFrames(
    engine,
    (t) => {
      const p = engine.progress;
      const el = input.current;
      if (el) {
        el.value = String(Math.round(p * SCRUB_STEPS));
        el.style.setProperty("--p", `${(p * 100).toFixed(2)}%`);
        el.setAttribute("aria-valuetext", fmtT(t));
      }
      if (time.current) time.current.textContent = fmtT(t);
    },
    [engine],
  );

  // it goes at the end of the replay too: focus in it returns to Play
  useLayoutEffect(() => {
    const el = box.current;
    return () => {
      if (el?.contains(document.activeElement)) back.current?.focus();
    };
  }, [back]);

  const onScrub = (e: FormEvent<HTMLInputElement>) => {
    const [d0, d1] = engine.domain;
    engine.seek(d0 + (Number(e.currentTarget.value) / SCRUB_STEPS) * (d1 - d0), true);
  };

  return (
    <div ref={box} className="tl-player" style={style} role="group" aria-label="Market replay">
      <input
        ref={input}
        type="range"
        className="tl-scrub"
        min={0}
        max={SCRUB_STEPS}
        step={1}
        defaultValue={Math.round(engine.progress * SCRUB_STEPS)}
        onInput={onScrub}
        aria-label="Replay position"
        aria-valuetext={fmtT(engine.t)}
        style={{ "--p": `${(engine.progress * 100).toFixed(2)}%` } as CSSProperties}
      />
      {/* No live region: the slider speaks its own time, and the chart's arrow-key nudge announces it. */}
      <span ref={time} className="tl-clock tabular" />
      <Segmented<Speed> value={r.speed} options={SPEEDS} onChange={(s) => engine.setSpeed(s)} label="Replay speed" />
      <IconButton icon={XIcon} variant="invisible" size="small" aria-label="Close replay" tooltipDirection="w" onClick={() => engine.reset()} />
    </div>
  );
}
