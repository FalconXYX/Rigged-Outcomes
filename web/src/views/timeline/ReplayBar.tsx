import { useRef, type CSSProperties, type FormEvent } from "react";
import { Button, Tooltip } from "@primer/react";
import { PauseIcon, PlayIcon } from "@primer/octicons-react";
import { Segmented } from "../../components/ui";
import { fmtT } from "../../lib/format";
import { SCRUB_STEPS, SPEEDS, useReplayFrames, useReplaySnapshot, type ReplayEngine, type Speed } from "./replay";

/**
 * Transport for the market replay: play / pause, speed, a scrubber across the
 * visible domain, the playhead clock and a way out. The scrubber and clock
 * follow the playhead through DOM writes (no React render per frame).
 */
export function ReplayBar({ engine }: { engine: ReplayEngine }) {
  const r = useReplaySnapshot(engine);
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

  const onScrub = (e: FormEvent<HTMLInputElement>) => {
    const [d0, d1] = engine.domain;
    engine.seek(d0 + (Number(e.currentTarget.value) / SCRUB_STEPS) * (d1 - d0), true);
  };

  return (
    <div className={`tl-transport${r.active ? " on" : ""}${r.playing ? " playing" : ""}`} role="group" aria-label="Market replay">
      <Tooltip text="Space plays and pauses" type="description">
        <Button
          variant={r.playing ? "primary" : "default"}
          size="small"
          className="tl-play"
          leadingVisual={r.playing ? PauseIcon : PlayIcon}
          onClick={() => engine.toggle()}
          aria-label={r.playing ? "Pause replay" : "Play replay"}
        >
          {r.playing ? "Pause" : "Play"}
        </Button>
      </Tooltip>
      <div className="tl-speed">
        <Segmented<Speed> value={r.speed} options={SPEEDS} onChange={(s) => engine.setSpeed(s)} label="Replay speed" />
      </div>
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
      <span ref={time} className="tl-transport-time tabular">
        {fmtT(engine.t)}
      </span>
      <Button variant="invisible" size="small" className="tl-transport-reset" onClick={() => engine.reset()} disabled={!r.active}>
        Reset
      </Button>
    </div>
  );
}
