import "./ui.css";

/*
 * The site's three marks: a person for regular people, a whale's tail for whales, a hat and glasses for suspicious
 * accounts. The disc behind a mark carries its colour. The hero's canvas draws the same paths (views/home/heroStage.ts).
 */
export type Who = "person" | "whale" | "spy";

export const PERSON =
  "M4.243 4.757a3.757 3.757 0 1 1 5.851 3.119 6.006 6.006 0 0 1 3.9 5.339.75.75 0 0 1-.715.784H2.721a.75.75 0 0 1-.714-.784 6.006 6.006 0 0 1 3.9-5.34 3.753 3.753 0 0 1-1.664-3.118Z"; // 16 × 16
export const WHALE =
  "M12 7.600C11 5.700 8.600 4.200 5.200 3.900c-1.600-.1-3 .2-4 .9 1.400.3 2.400 1.100 3.200 2.300 1.400 2.300 3.400 3.600 6 4 .3 2.300-.1 4.400-1.300 6.300h5.800c-1.200-1.900-1.600-4-1.300-6.300 2.600-.4 4.600-1.700 6-4 .8-1.200 1.800-2 3.200-2.300-1-.7-2.400-1-4-.9-3.400.3-5.800 1.800-6.800 3.700Z"; // 24 × 24, as are the rest
export const SEA = "M4.600 20.300c1.250-1.100 2.450-1.100 3.700 0s2.450 1.100 3.700 0 2.450-1.100 3.700 0 2.450 1.100 3.700 0";
export const SPY =
  "M7.1 9.6 8.3 5c.3-1 1.3-1.5 2.2-1.1l1.5.6 1.5-.6c.9-.4 1.9.1 2.2 1.1l1.2 4.6ZM4.4 10.6h15.2a.95.95 0 0 1 0 1.9H4.4a.95.95 0 0 1 0-1.9ZM8 13.7a3.3 3.3 0 0 1 3.2 2.5c.5-.2 1.1-.2 1.6 0a3.3 3.3 0 1 1-.1 1.7c-.4-.3-1-.3-1.4 0A3.3 3.3 0 1 1 8 13.700Zm0 1.700a1.600 1.600 0 1 0 0 3.200 1.600 1.600 0 0 0 0-3.200Zm8 0a1.600 1.600 0 1 0 0 3.200 1.600 1.600 0 0 0 0-3.200Z";

/** The mark in its disc, for a key, a label or a line of text. */
export function WhoIcon({ who, size = 16 }: { who: Who; size?: number }) {
  const r = size / 2;
  return (
    <svg className={`who is-${who}`} width={size} height={size} viewBox={`${-r} ${-r} ${size} ${size}`} aria-hidden>
      {who === "person" ? (
        <>
          <circle r={r - 0.6} />
          <path d={PERSON} transform={`scale(${(r * 1.12) / 16}) translate(-8 -8.4)`} />
        </>
      ) : (
        <>
          <circle r={r} />
          <g transform={`scale(${(r * 1.42) / 24}) translate(-12 ${who === "whale" ? -12.4 : -12.3})`}>
            <path d={who === "whale" ? WHALE : SPY} fillRule="evenodd" />
            {who === "whale" && <path className="who-sea" d={SEA} />}
          </g>
        </>
      )}
    </svg>
  );
}
