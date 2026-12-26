// The span of time a chart shows, and how it zooms. Pure, so test/timeline.mjs runs it in plain Node: no import here.

/** Visible x-domain in exported seconds (Eastern wall clock read as UTC). */
export type Domain = readonly [number, number];

export const HOUR = 3600;

/** Clamp a domain to [MIN_SPAN, full width] and shift it inside `full`. */
export function clampDomain(d: Domain, full: Domain, minSpan = HOUR): Domain {
  const fw = full[1] - full[0];
  let w = d[1] - d[0];
  if (!isFinite(w) || w <= 0) w = fw;
  w = Math.min(Math.max(w, Math.min(minSpan, fw)), fw);
  const c = (d[0] + d[1]) / 2;
  let a = c - w / 2;
  let b = c + w / 2;
  if (a < full[0]) {
    a = full[0];
    b = a + w;
  }
  if (b > full[1]) {
    b = full[1];
    a = b - w;
  }
  return [a, b];
}

export const sameDomain = (a: Domain, b: Domain, eps = 1) =>
  Math.abs(a[0] - b[0]) <= eps && Math.abs(a[1] - b[1]) <= eps;

/**
 * `d` made `factor` times as wide: an hour at least, the whole market at most. The moment at `from` (0 to 1 across the
 * chart) then stands at `to`: under a still pointer, or between two fingers, which also move.
 */
export function zoomDomain(d: Domain, full: Domain, factor: number, from = 0.5, to = from): Domain {
  const span = d[1] - d[0];
  const next = Math.min(full[1] - full[0], Math.max(HOUR, span * factor));
  const start = d[0] + from * span - to * next;
  return clampDomain([start, start + next], full);
}
