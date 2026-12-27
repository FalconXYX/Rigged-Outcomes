import "./ui.css";

/*
 * The site's three marks: a person for regular people, a whale's tail for whales, a hat and glasses for suspicious
 * accounts. The disc behind a mark carries its colour. They stand in keys, headings and beside figures, never in a
 * chart's dots: there the colour works alone. The hero's canvas draws the same paths (views/home/heroStage.ts).
 */
export type Who = "person" | "whale" | "spy";

export const PERSON =
  "M4.243 4.757a3.757 3.757 0 1 1 5.851 3.119 6.006 6.006 0 0 1 3.9 5.339.75.75 0 0 1-.715.784H2.721a.75.75 0 0 1-.714-.784 6.006 6.006 0 0 1 3.9-5.34 3.753 3.753 0 0 1-1.664-3.118Z"; // 16 × 16
export const WHALE =
  "M12 7.600C11 5.700 8.600 4.200 5.200 3.900c-1.600-.1-3 .2-4 .9 1.400.3 2.400 1.100 3.200 2.300 1.400 2.300 3.400 3.600 6 4 .3 2.300-.1 4.400-1.300 6.300h5.800c-1.200-1.900-1.600-4-1.300-6.300 2.600-.4 4.600-1.700 6-4 .8-1.200 1.800-2 3.200-2.300-1-.7-2.400-1-4-.9-3.400.3-5.800 1.800-6.800 3.700Z"; // 24 × 24, as are the rest
export const SEA = "M4.600 20.300c1.250-1.100 2.450-1.100 3.700 0s2.450 1.100 3.700 0 2.450-1.100 3.700 0 2.450 1.100 3.700 0";
export const SPY =
  "M7.1 9.6 8.3 5c.3-1 1.3-1.5 2.2-1.1l1.5.6 1.5-.6c.9-.4 1.9.1 2.2 1.1l1.2 4.6ZM4.4 10.6h15.2a.95.95 0 0 1 0 1.9H4.4a.95.95 0 0 1 0-1.9ZM8 13.7a3.3 3.3 0 0 1 3.2 2.5c.5-.2 1.1-.2 1.6 0a3.3 3.3 0 1 1-.1 1.7c-.4-.3-1-.3-1.4 0A3.3 3.3 0 1 1 8 13.700Zm0 1.700a1.600 1.600 0 1 0 0 3.200 1.600 1.600 0 0 0 0-3.200Zm8 0a1.600 1.600 0 1 0 0 3.200 1.600 1.600 0 0 0 0-3.200Z";

/** The mark alone, for a disc of radius r already drawn at x, y in an SVG: a treemap's heading. */
export function Glyph({ who, r, x = 0, y = 0 }: { who: Who; r: number; x?: number; y?: number }) {
  const at = `translate(${x} ${y})`;
  if (who === "person") return <path className="who-person" d={PERSON} transform={`${at} scale(${(r * 1.12) / 16}) translate(-8 -8.4)`} />;
  return (
    <g className={`who-${who}`} transform={`${at} scale(${(r * 1.42) / 24}) translate(-12 ${who === "whale" ? -12.4 : -12.3})`}>
      <path d={who === "whale" ? WHALE : SPY} fillRule="evenodd" />
      {who === "whale" && <path className="who-sea" d={SEA} />}
    </g>
  );
}

/** The mark in its disc, for a key, a label or a line of text. `color` sets the disc: the hat and glasses in a
 *  category's or a band's colour. */
export function WhoIcon({ who, size = 16, color }: { who: Who; size?: number; color?: string }) {
  const r = size / 2;
  return (
    <svg className={`who is-${who}`} width={size} height={size} viewBox={`${-r} ${-r} ${size} ${size}`} aria-hidden>
      <circle r={who === "person" ? r - 0.6 : r} style={color ? { fill: color } : undefined} />
      <Glyph who={who} r={r} />
    </svg>
  );
}

/** A highlighted user's mark: a bet inside the ring its dot has on the charts. */
export function RingMark({ size = 16 }: { size?: number }) {
  return (
    <svg className="who" width={size} height={size} viewBox="-8 -8 16 16" aria-hidden>
      <circle r="7" className="look-ring" />
      <circle r="4" style={{ fill: "var(--c-critical)" }} />
    </svg>
  );
}

/** A bet's mark in its dot's colour: a whale, or the hat and glasses when its account has a flag or two. */
export const BetMark = ({ flags }: { flags: number }) => <WhoIcon who={flags ? "spy" : "whale"} color={flags === 1 ? "var(--look-flag)" : undefined} />;

/** The order a chart draws its bets in. The more flags the later, so red is never under yellow; within a colour big underneath, small on top. Highlighted users over all. */
export const byLayer = <D extends { hi: boolean; r: number }>(flags: (d: D) => number) => {
  const layer = (d: D) => (d.hi ? 3 : flags(d));
  return (a: D, b: D) => layer(a) - layer(b) || b.r - a.r;
};

/** px between two of the crowd's dots: on a laptop's charts, and on a phone's and in the Timeline's strip. */
export const CROWD_PITCH = 6;
export const CROWD_PITCH_SMALL = 4;

/** The crowd as dots under its own line, one path: whole dots on a grid of `pitch` px, the top one of a column scaled to
 *  what is left under the line. `height` is the line's height above `base` at x. */
export function crowdDots(height: (x: number) => number, width: number, base: number, pitch: number): string {
  let d = "";
  for (let x = pitch / 2; x < width; x += pitch)
    for (let up = 0, h = height(x); h - up > pitch * 0.1; up += pitch) {
      const left = Math.min(pitch, h - up);
      const r = +(pitch * 0.3 * Math.sqrt(left / pitch)).toFixed(2);
      d += `M${+(x - r).toFixed(2)},${+(base - up - left / 2).toFixed(2)}a${r},${r} 0 1,0 ${2 * r},0a${r},${r} 0 1,0 ${-2 * r},0`;
    }
  return d;
}
