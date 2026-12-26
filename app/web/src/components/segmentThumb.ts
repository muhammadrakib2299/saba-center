/** Where `Segmented`'s pill is drawn, and whether it glides there. */
export type Thumb = { left: number; width: number; slides: boolean };

/**
 * The slide says *you went from here to there*, so it is a person's: `pressed` is that somebody
 * chose since the pill last moved. Everything else that moves it (a choice the page makes as an
 * answer comes in, a count growing a digit, the window) puts it straight under its button. It slid
 * for those too, and a dialog that opened while its answers came in had the pill half over two
 * choices (AF4).
 */
export function nextThumb(was: Thumb | null, to: { left: number; width: number }, pressed: boolean): Thumb {
  // The same place is the same state, so an unchanged measure re-renders nothing.
  if (was && was.left === to.left && was.width === to.width) return was;
  return { ...to, slides: was !== null && pressed };
}
