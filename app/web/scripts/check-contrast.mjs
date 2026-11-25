/**
 * Every text token on every surface, in both themes, at WCAG AA (4.5:1), and the focus ring on
 * every surface at the 3:1 a part of a control needs (WCAG 1.4.11).
 *
 * Reads the colour tokens straight out of `src/styles.css`, so a token edit that drops a pair
 * under the line fails `npm test` instead of shipping. Run directly (`npm run contrast`) it
 * prints each failing pair and exits 1.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";

const MINIMUM = 4.5;
/** For what is not text: the ring round a focused field (WCAG 1.4.11). */
const NON_TEXT_MINIMUM = 3;

/** The 52 pairs that carry text, per theme. */
const TEXT = ["ink", "muted", "faint", "accent", "good", "warn", "bad", "info", "neutral"];
const SURFACES = ["app", "surface", "raised", "sunken"];

export const PAIRS = [
  ...TEXT.flatMap((fg) => SURFACES.map((bg) => [fg, bg])),
  ["good", "good-soft"],
  ["warn", "warn-soft"],
  ["bad", "bad-soft"],
  ["info", "info-soft"],
  ["accent", "accent-soft"],
  ["neutral", "neutral-soft"],
  ["accent-ink", "accent"],
  ["good-ink", "good"],
  ["warn-ink", "warn"],
  ["bad-ink", "bad"],
  ...["rail-ink", "rail-muted", "rail-accent"].flatMap((fg) => [
    [fg, "rail"],
    [fg, "rail-raised"],
  ]),
];

/** The ring round a focused field, on everything a field is drawn on. Its own colour, not the
 *  accent: a red ring round an empty field read as an error (the sign-in review's SI1). */
export const FOCUS_PAIRS = SURFACES.map((bg) => ["focus", bg]);

function channel(value) {
  const c = value / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(hex) {
  const digits = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((at) => parseInt(digits.slice(at, at + 2), 16));
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** The WCAG contrast ratio of two `#rrggbb` colours. */
export function contrast(hexA, hexB) {
  const [high, low] = [luminance(hexA), luminance(hexB)].sort((a, b) => b - a);
  return (high + 0.05) / (low + 0.05);
}

const linesOf = (cssText) => cssText.split(/\r?\n/);

/** The `--c-*` tokens of one block, starting at the line that opens it. */
function tokensFrom(lines, opener) {
  const start = lines.findIndex((line) => line.trim().startsWith(opener));
  if (start === -1) return {};
  const tokens = {};
  for (const line of lines.slice(start + 1)) {
    if (line.trim().startsWith("}")) break;
    const match = /^\s*--c-([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;/.exec(line);
    if (match) tokens[match[1]] = match[2];
  }
  return tokens;
}

/** Light and dark tokens, keyed without the `--c-` prefix. */
export function readThemes(cssText) {
  const lines = linesOf(cssText);
  // The light block opens with `:root,` and is followed by `:root[data-theme="light"] {`.
  const lightAt = lines.findIndex((line) => line.trim() === ":root,");
  const light = tokensFrom(lines.slice(lightAt + 1), ":root[data-theme=\"light\"]");
  const dark = tokensFrom(lines, ":root[data-theme=\"dark\"]");
  return { light, dark };
}

/** The tokens of the `prefers-color-scheme: dark` block, which must repeat the dark theme's. */
export function readSystemDark(cssText) {
  return tokensFrom(linesOf(cssText), ":root:not([data-theme=\"light\"]):not([data-theme=\"dark\"])");
}

/** Every pair under the line, in either theme. An empty list is a pass. */
export function check(cssText) {
  const themes = readThemes(cssText);
  const failures = [];
  for (const theme of ["light", "dark"]) {
    const tokens = themes[theme];
    for (const [pairs, minimum] of [
      [PAIRS, MINIMUM],
      [FOCUS_PAIRS, NON_TEXT_MINIMUM],
    ]) {
      for (const [fg, bg] of pairs) {
        if (!tokens[fg] || !tokens[bg]) {
          failures.push({ theme, fg, bg, ratio: 0 });
          continue;
        }
        const ratio = contrast(tokens[fg], tokens[bg]);
        if (ratio < minimum) failures.push({ theme, fg, bg, ratio: Math.round(ratio * 100) / 100 });
      }
    }
  }
  return failures;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
  const failures = check(css);
  for (const { theme, fg, bg, ratio } of failures) {
    console.log(`${theme}  ${fg} on ${bg} = ${ratio === 0 ? "missing token" : ratio}`);
  }
  console.log(
    failures.length
      ? `${failures.length} pair(s) under the line`
      : `all ${PAIRS.length} text pairs and ${FOCUS_PAIRS.length} focus pairs pass in both themes`,
  );
  process.exit(failures.length ? 1 : 0);
}
