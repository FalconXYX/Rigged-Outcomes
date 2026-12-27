import { TriangleRightIcon } from "@primer/octicons-react";

/* What the Timeline draws beside the site's three icons (components/who.tsx). */

/** A key's mark: a line, 16 × 12. */
export const LineMark = ({ color }: { color: string }) => (
  <svg width="16" height="12" viewBox="0 0 16 12" aria-hidden>
    <path d="M1 9.5 5 6l3 2.2L15 2" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ stroke: color }} />
  </svg>
);

/** A key's mark: the hours, pale as on the chart. */
export const BarsMark = ({ color }: { color: string }) => (
  <svg width="16" height="12" viewBox="0 0 16 12" aria-hidden style={{ fill: `color-mix(in oklab, ${color} 38%, transparent)` }}>
    <rect x="1" y="6" width="3" height="5" />
    <rect x="6.5" y="2" width="3" height="9" />
    <rect x="12" y="4" width="3" height="7" />
  </svg>
);

/* Play and Pause, at the size a 40 px button needs. */
export const PlayGlyph = () => <TriangleRightIcon size={32} />;
export const PauseGlyph = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden>
    <rect x="3.5" y="3" width="3" height="10" rx="1" />
    <rect x="9.5" y="3" width="3" height="10" rx="1" />
  </svg>
);
