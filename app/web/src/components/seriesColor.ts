/** The series palette. Flat tokens, ordered so neighbouring series stay distinguishable
 *  for the common kinds of colour blindness. */
export const SERIES = [
  "var(--c-accent)",
  "var(--c-good)",
  "var(--c-warn)",
  "var(--c-info)",
  "var(--c-bad)",
  "var(--c-neutral)",
];

/** The colour of the series at `index`. There are six tokens, and since 2026-12-26 seven buyers:
 *  the seventh had the first one's red. The second six are the same hues drawn halfway to the ink,
 *  which stands out from the ground more than the hue does, in both themes. */
export function seriesColor(index: number): string {
  const token = SERIES[index % SERIES.length];
  return Math.floor(index / SERIES.length) % 2 === 0
    ? token
    : `color-mix(in oklab, ${token} 50%, var(--c-ink))`;
}
