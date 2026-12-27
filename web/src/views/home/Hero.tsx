import { useLayoutEffect, useRef, useState } from "react";
import { Button, IconButton } from "@primer/react";
import { ArrowDownIcon, PauseIcon, PlayIcon } from "@primer/octicons-react";
import { WhoIcon } from "../../components/who";
import { prefersReducedMotion } from "../../lib/useSize";
import { openStage, visit, type Stage } from "./heroStage";
import "./hero.css";

const STEPS = [
  { name: "Fetch", text: "Every bet on the market" },
  { name: "Clean", text: "Sorted by who placed them" },
  {
    name: "Identify",
    text: (
      <>
        <span>
          <WhoIcon who="whale" size={18} /> Whales
        </span>{" "}
        <span>
          <WhoIcon who="spy" size={18} /> Suspicious accounts
        </span>
      </>
    ),
  },
  { name: "Visualize", text: "See how it all played out" },
];

/** Scrolls to the Markets section and parks focus on its title. */
function exploreMarkets() {
  const section = document.getElementById("markets");
  if (!section) return;
  section.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  document.getElementById("markets-title")?.focus({ preventScroll: true });
}

/** The text and a picture of how the site works, told in four steps. Pointing at a step, or pressing it, plays its part again. */
export function Hero() {
  const hero = useRef<HTMLElement>(null);
  const stage = useRef<Stage | null>(null);
  const [playing, setPlaying] = useState(!visit.paused);

  useLayoutEffect(() => {
    stage.current = openStage(hero.current!, setPlaying);
    return () => stage.current?.close();
  }, []);

  return (
    <section ref={hero} className="hero" aria-labelledby="hero-title">
      <div className="container">
        <div className="hero-copy">
          <p className="hero-kicker">Insider trading and whale winnings</p>
          <h1 id="hero-title" className="hero-title">
            Rigged Outcomes
          </h1>
          <p className="hero-lede lede">
            Who really wins on prediction markets: the few who knew first, and the few who bet big.
          </p>
          <Button variant="primary" size="large" className="hero-cta" trailingVisual={ArrowDownIcon} onClick={exploreMarkets}>
            Explore markets
          </Button>
        </div>
      </div>
      <canvas
        className="hero-canvas"
        role="img"
        aria-label="Bets line up by account, a magnifying glass picks out the whales and the suspicious accounts, and a chart shows their big bets under the odds, most of the suspicious ones just before the news breaks and the odds jump."
      />
      <div className="container hero-foot">
        {/* role: without its numbers, Safari no longer reads it as a list */}
        <ol className="hero-steps" role="list" aria-label="How it works">
          {STEPS.map((s, i) => (
            <li key={s.name}>
              <button
                type="button"
                onPointerEnter={() => stage.current?.enter(i)}
                onPointerLeave={() => stage.current?.leave(i)}
                onFocus={(e) => e.currentTarget.matches(":focus-visible") && stage.current?.focus(i)}
                onBlur={() => stage.current?.blur(i)}
                onClick={() => stage.current?.press(i)}
              >
                <b>{s.name}</b>
                <span className="hero-step-text">{s.text}</span>
              </button>
            </li>
          ))}
        </ol>
        {/* a narrow window has no room for four texts: it shows the one of the step on show */}
        <p className="hero-said" aria-hidden>
          {STEPS.map((s) => (
            <span key={s.name} className="hero-step-text">
              {s.text}
            </span>
          ))}
        </p>
        <IconButton
          className="hero-pause"
          variant="invisible"
          size="small"
          icon={playing ? PauseIcon : PlayIcon}
          aria-label={playing ? "Pause the animation" : "Play the animation"}
          tooltipDirection="n"
          onClick={() => stage.current?.toggle()}
        />
      </div>
    </section>
  );
}
