/*
 * Page zoom on the keyboard (2026-11-25, install review, second pass).
 *
 * The window has no menu (D240), and Electron's zoom keys were its menu's: Ctrl+Plus, Ctrl+Minus
 * and Ctrl+0 went with it, and a person who needs larger text had no way to it (Ctrl and the
 * wheel do not zoom a page by themselves). The keys are the window's own now, doing what the
 * menu's roles did: half a step of Chromium's zoom level each, and Ctrl+0 back to the size the
 * page was made for. Nothing else of the menu comes back: no *Reload*, no developer tools.
 *
 * Within Chromium's own limits on page zoom, a quarter of the size to five times it. A level is
 * a power of 1.2, so those are about -7.6 and 8.8.
 *
 * No Electron in here, so `node --test` can hold it (`zoom.test.cjs`).
 */

/** What one press changes the level by, as the menu's *Zoom In* and *Zoom Out* did. */
const STEP = 0.5;
const SMALLEST = Math.log(0.25) / Math.log(1.2);
const LARGEST = Math.log(5) / Math.log(1.2);

/**
 * The zoom level a key asks for, from the page's `level`, or null for a key that is not a zoom
 * key. `input` is Electron's, from `before-input-event`: the key as typed, which follows the
 * keyboard's layout, and the key's place (`code`) for the number pad and the 0 above the
 * letters, which some layouts type as another character.
 */
function zoomFor(input, level) {
  if (input.type !== "keyDown" || !input.control || input.alt || input.meta) return null;
  if (input.key === "+" || input.key === "=" || input.code === "NumpadAdd") {
    return Math.min(LARGEST, level + STEP);
  }
  if (input.key === "-" || input.key === "_" || input.code === "NumpadSubtract") {
    return Math.max(SMALLEST, level - STEP);
  }
  // The number pad's 0 is `key` "0" with NumLock on. Off, it is Insert, and Ctrl+Insert is Copy.
  if (input.key === "0" || input.code === "Digit0") return 0;
  return null;
}

module.exports = { LARGEST, SMALLEST, STEP, zoomFor };
